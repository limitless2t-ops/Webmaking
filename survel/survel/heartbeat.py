"""The heartbeat.

A background loop, separate from the conversation loop, that lets Survel do
something useful without being spoken to. It wakes on an interval, runs
whatever checks are due, and routes anything noteworthy into the inbox.

This is where a careless build becomes annoying, so the hard-won rules are
structural rather than aspirational:

  - Quiet by default. A check returning None is the normal case, and only
    urgent or critical notices ever interrupt.
  - Nothing is dropped. Notices are persisted before anyone tries to show
    them, so something noticed while you were away is waiting when you return.
  - The schedule is durable. Restarting does not reset every timer or fire
    everything at once on boot.
  - Slow checks do not stack. If one is still working when its next turn comes
    due, the new run is skipped rather than queued behind it.
  - It never blocks on a human. A check that wants to do something
    consequential leaves a note asking, and does nothing else.
  - One kill switch stops all of it while conversation keeps working.

It also does not care which machine it is on. Moving this to an always-on host
later should be a relocation, not a rewrite.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as clock, timedelta
from typing import Any, Callable

from .checks import Check, CheckContext, CheckRegistry
from .config import Config
from .notices import QUIET, Notice, Notices, parse_hhmm
from .store import JsonStore

#: How long a check may run before the loop stops waiting on it and moves on.
DEFAULT_CHECK_TIMEOUT = 120.0


class Heartbeat:
    def __init__(
        self,
        cfg: Config,
        registry: CheckRegistry,
        notices: Notices,
        *,
        extras: dict[str, Any] | None = None,
        on_notice: Callable[[Notice], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.registry = registry
        self.notices = notices
        self.extras = extras or {}
        # Called after a notice is safely persisted. If nobody is listening,
        # nothing is lost -- the notice simply waits in the inbox.
        self.on_notice = on_notice

        self.schedule = JsonStore(cfg.data_dir / "schedule.json", default={})
        self.interval = float(cfg.get("heartbeat.tick_seconds", 60))
        self.check_timeout = float(cfg.get("heartbeat.check_timeout_seconds", DEFAULT_CHECK_TIMEOUT))

        self._in_flight: set[str] = set()
        self._in_flight_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(
            max_workers=int(cfg.get("heartbeat.max_parallel_checks", 4)),
            thread_name_prefix="survel-check",
        )

    # -- the kill switch -------------------------------------------------

    @property
    def kill_switch_path(self):
        return self.cfg.data_dir / "PAUSED"

    def paused(self) -> bool:
        """One obvious way to stop all proactive behaviour at once.

        A file on disk rather than a flag in memory, so it survives a restart
        and can be flipped by hand when the program is not even running.
        """
        return self.kill_switch_path.exists()

    def pause(self, reason: str = "") -> None:
        stamp = datetime.now().isoformat(timespec="seconds")
        self.kill_switch_path.write_text(f"{stamp}\n{reason}\n", encoding="utf-8")

    def resume(self) -> None:
        self.kill_switch_path.unlink(missing_ok=True)

    # -- scheduling ------------------------------------------------------

    def interval_for(self, check: Check) -> float:
        return float(
            self.cfg.get(f"checks.{check.name}.interval_seconds", check.interval_seconds)
        )

    def is_enabled(self, check: Check) -> bool:
        return bool(self.cfg.get(f"checks.{check.name}.enabled", check.enabled))

    def settings_for(self, check: Check) -> dict[str, Any]:
        section = self.cfg.get(f"checks.{check.name}", {})
        return section if isinstance(section, dict) else {}

    def due_checks(self, now: datetime) -> list[Check]:
        state = self.schedule.read()
        due = []
        for check in self.registry.all():
            if not self.is_enabled(check):
                continue
            next_due = state.get(check.name, {}).get("next_due")
            if next_due is None or now.isoformat() >= next_due:
                due.append(check)
        return due

    def _reschedule(self, check: Check, now: datetime) -> None:
        nxt = (now + timedelta(seconds=self.interval_for(check))).isoformat(timespec="seconds")

        def apply(state: dict[str, Any]) -> None:
            row = state.setdefault(check.name, {})
            row["last_run"] = now.isoformat(timespec="seconds")
            row["next_due"] = nxt

        self.schedule.update(apply)

    def prime(self, now: datetime | None = None) -> None:
        """Give every unknown check a first due time.

        Called on boot so a restart does not fire everything at once, and so a
        brand-new check does not go off the instant it is added.
        """
        now = now or datetime.now()

        def apply(state: dict[str, Any]) -> None:
            for check in self.registry.all():
                if check.name not in state:
                    nxt = now + timedelta(seconds=self.interval_for(check))
                    state[check.name] = {
                        "last_run": None,
                        "next_due": nxt.isoformat(timespec="seconds"),
                    }

        self.schedule.update(apply)

    # -- running ---------------------------------------------------------

    def tick(self, now: datetime | None = None, *, wait: bool = True) -> list[Notice]:
        """Run everything currently due. The testable core of the loop."""
        now = now or datetime.now()
        if self.paused():
            return []

        produced: list[Notice] = []
        futures = []

        for check in self.due_checks(now):
            with self._in_flight_lock:
                if check.name in self._in_flight:
                    # Still working from last time. Skip rather than stack --
                    # a slow check must not snowball.
                    continue
                self._in_flight.add(check.name)
            # Reschedule up front, so a check that hangs or crashes still gets
            # its next slot rather than retrying in a tight loop.
            self._reschedule(check, now)
            futures.append((check, self._pool.submit(self._run_check, check)))

        if not wait:
            return []

        for check, future in futures:
            try:
                notice = future.result(timeout=self.check_timeout)
            except Exception as exc:
                notice = Notice(
                    title=f"Check '{check.name}' failed",
                    body=f"{type(exc).__name__}: {exc}",
                    level=QUIET,
                    source=check.name,
                )
            if notice is not None:
                produced.append(self._surface(notice))

        return produced

    def _run_check(self, check: Check) -> Notice | None:
        try:
            ctx = CheckContext(
                cfg=self.cfg, settings=self.settings_for(check), extras=self.extras
            )
            return check.fn(ctx)
        finally:
            with self._in_flight_lock:
                self._in_flight.discard(check.name)

    def _surface(self, notice: Notice) -> Notice:
        """Persist first, notify second. Never the other way round."""
        self.notices.add(notice)
        if self.on_notice is not None:
            try:
                self.on_notice(notice)
            except Exception:
                # A failed delivery must not lose the notice -- it is already
                # on disk and stays undelivered until someone reads the inbox.
                pass
        return notice

    # -- the loop itself -------------------------------------------------

    def run_forever(self) -> None:
        self.prime()
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                # The loop outlives any single failure. A heartbeat that dies
                # quietly is worse than one that misses a beat.
                pass
            self._stop.wait(self.interval)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self.run_forever, name="survel-heartbeat", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self._pool.shutdown(wait=False)

    # -- what the interface asks on the way in ---------------------------

    def quiet_window(self):
        start = parse_hhmm(self.cfg.get("heartbeat.quiet_start", "22:00"), clock(22, 0))
        end = parse_hhmm(self.cfg.get("heartbeat.quiet_end", "07:00"), clock(7, 0))
        return (start, end)

    def catch_up(self, now: datetime | None = None) -> list[Notice]:
        """What was noticed while you were away.

        Called when an interface opens. Everything undelivered comes back --
        held, not lost -- and is marked delivered only once it has actually
        been shown to you.
        """
        pending = self.notices.undelivered()
        if pending:
            self.notices.mark_delivered([n.id for n in pending])
        return pending
