"""Tier 5: it acts without being spoken to -- quietly, and without losing anything."""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from datetime import datetime, time as clock, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from survel.checks import Check, CheckContext, CheckRegistry, build_check_registry
from survel.config import Config, DEFAULTS
from survel.heartbeat import Heartbeat
from survel.notices import CRITICAL, QUIET, URGENT, Notice, Notices, in_quiet_hours
from survel.store import JsonStore


def boot(tmp: Path, registry: CheckRegistry | None = None, overrides: dict | None = None):
    values = {**DEFAULTS, "paths": {"data_dir": str(tmp / "data")}, **(overrides or {})}
    cfg = Config(values, tmp / "config.toml")
    notices = Notices(cfg.data_dir / "notices.json")
    heartbeat = Heartbeat(cfg, registry or build_check_registry(cfg), notices)
    return heartbeat, notices, cfg


def registry_returning(notice_or_none, name="probe", interval=60) -> CheckRegistry:
    registry = CheckRegistry()
    registry.register(
        Check(
            name=name,
            description="test probe",
            fn=lambda ctx: notice_or_none,
            interval_seconds=interval,
        )
    )
    return registry


# -- quiet by default ----------------------------------------------------


def test_most_checks_say_nothing_most_of_the_time() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(Path(d), registry_returning(None))
        assert heartbeat.tick() == []
        assert notices.all() == []


def test_a_quiet_notice_never_interrupts() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(
            Path(d), registry_returning(Notice(title="FYI", level=QUIET))
        )
        heartbeat.tick()
        assert len(notices.open()) == 1, "it should still be in the calm log"
        assert notices.pending_interruptions() == [], "but it must not interrupt"


def test_an_urgent_notice_interrupts_during_waking_hours() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(
            Path(d), registry_returning(Notice(title="Overdue", level=URGENT))
        )
        heartbeat.tick()
        window = (clock(22, 0), clock(7, 0))
        midday = datetime(2026, 8, 15, 13, 0)
        assert len(notices.pending_interruptions(midday, quiet_window=window)) == 1


def test_quiet_hours_hold_an_urgent_notice_but_do_not_lose_it() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(
            Path(d), registry_returning(Notice(title="Overdue", level=URGENT))
        )
        heartbeat.tick()
        window = (clock(22, 0), clock(7, 0))
        night = datetime(2026, 8, 15, 2, 30)
        assert notices.pending_interruptions(night, quiet_window=window) == []
        # Held, not dropped -- it is waiting in the morning.
        morning = datetime(2026, 8, 15, 9, 0)
        assert len(notices.pending_interruptions(morning, quiet_window=window)) == 1


def test_only_critical_earns_a_late_night_interruption() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(
            Path(d), registry_returning(Notice(title="Server on fire", level=CRITICAL))
        )
        heartbeat.tick()
        night = datetime(2026, 8, 15, 3, 0)
        assert len(notices.pending_interruptions(night, quiet_window=(clock(22, 0), clock(7, 0)))) == 1


def test_quiet_window_wraps_midnight() -> None:
    window = (clock(22, 0), clock(7, 0))
    assert in_quiet_hours(datetime(2026, 8, 15, 23, 30), *window)
    assert in_quiet_hours(datetime(2026, 8, 15, 3, 0), *window)
    assert not in_quiet_hours(datetime(2026, 8, 15, 12, 0), *window)


# -- nothing gets dropped ------------------------------------------------


def test_a_notice_raised_while_nobody_was_looking_is_held_for_me() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        # Interface closed: nobody is registered to receive notices.
        heartbeat, _, _ = boot(tmp, registry_returning(Notice(title="Courier called")))
        heartbeat.tick()

        # Interface reopens -- a whole new process.
        heartbeat_b, notices_b, _ = boot(tmp, registry_returning(None))
        held = heartbeat_b.catch_up()
        assert [n.title for n in held] == ["Courier called"]

        # And it is not shown a second time on the next open.
        assert heartbeat_b.catch_up() == []
        # But it is still in the inbox until dismissed.
        assert len(notices_b.open()) == 1


def test_a_failing_delivery_does_not_lose_the_notice() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        values = {**DEFAULTS, "paths": {"data_dir": str(tmp / "data")}}
        cfg = Config(values, tmp / "config.toml")
        notices = Notices(cfg.data_dir / "notices.json")

        def explode(notice):
            raise RuntimeError("the notification bus is down")

        heartbeat = Heartbeat(
            cfg, registry_returning(Notice(title="Still matters")), notices, on_notice=explode
        )
        heartbeat.tick()
        assert [n.title for n in notices.undelivered()] == ["Still matters"]


def test_a_crashing_check_becomes_a_notice_not_a_dead_loop() -> None:
    registry = CheckRegistry()

    def boom(ctx):
        raise ValueError("the reminder file is unreadable")

    registry.register(Check(name="boom", description="fails", fn=boom, interval_seconds=60))
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(Path(d), registry)
        produced = heartbeat.tick()
        assert len(produced) == 1
        assert "failed" in produced[0].title
        assert "unreadable" in produced[0].body
        assert produced[0].level == QUIET, "a broken check must not interrupt"


# -- dismissal -----------------------------------------------------------


def test_every_surfaced_item_can_be_cleared() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(Path(d), registry_returning(Notice(title="Something")))
        heartbeat.tick()
        notice = notices.open()[0]
        assert notices.dismiss(notice.id[:6]) is not None
        assert notices.open() == []


def test_dismiss_all_empties_the_inbox() -> None:
    with tempfile.TemporaryDirectory() as d:
        _, notices, _ = boot(Path(d))
        for i in range(4):
            notices.add(Notice(title=f"Item {i}"))
        assert notices.dismiss_all() == 4
        assert notices.open() == []


# -- the schedule survives restarts --------------------------------------


def test_restarting_does_not_refire_everything() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        heartbeat, notices, _ = boot(
            tmp, registry_returning(Notice(title="tick"), interval=3600)
        )
        heartbeat.prime()
        assert heartbeat.tick() == [], "priming should defer the first run"

        # Force it due, run once.
        heartbeat.schedule.write({"probe": {"next_due": "2000-01-01T00:00:00"}})
        assert len(heartbeat.tick()) == 1

        # Restart: the schedule is read from disk, so it does not fire again.
        heartbeat_b, _, _ = boot(tmp, registry_returning(Notice(title="tick"), interval=3600))
        heartbeat_b.prime()
        assert heartbeat_b.tick() == []
        assert len(notices.all()) == 1


def test_the_next_due_time_is_written_to_disk() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        heartbeat, _, _ = boot(tmp, registry_returning(None, interval=900))
        now = datetime(2026, 8, 15, 12, 0, 0)
        heartbeat.tick(now)
        state = JsonStore(tmp / "data" / "schedule.json", default={}).read()
        assert state["probe"]["next_due"] == (now + timedelta(seconds=900)).isoformat(
            timespec="seconds"
        )


def test_a_new_check_does_not_fire_the_instant_it_is_added() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, _, _ = boot(Path(d), registry_returning(Notice(title="new"), interval=600))
        heartbeat.prime()
        assert heartbeat.tick() == []


# -- slow checks do not stack --------------------------------------------


def test_a_still_running_check_is_skipped_not_stacked() -> None:
    started = threading.Event()
    release = threading.Event()
    runs = []

    def slow(ctx):
        runs.append(1)
        started.set()
        release.wait(5)
        return None

    registry = CheckRegistry()
    registry.register(Check(name="slow", description="slow", fn=slow, interval_seconds=0))

    with tempfile.TemporaryDirectory() as d:
        heartbeat, _, _ = boot(Path(d))
        heartbeat.registry = registry
        # Kick off a run that will not finish.
        heartbeat.tick(wait=False)
        assert started.wait(2)
        # It is due again immediately (interval 0), but must be skipped.
        heartbeat.tick(wait=False)
        heartbeat.tick(wait=False)
        release.set()
        time.sleep(0.2)
        assert len(runs) == 1, f"the slow check stacked up: ran {len(runs)} times"


# -- the kill switch -----------------------------------------------------


def test_pausing_stops_all_proactive_work() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, notices, _ = boot(Path(d), registry_returning(Notice(title="tick")))
        heartbeat.pause("testing")
        assert heartbeat.paused()
        assert heartbeat.tick() == []
        assert notices.all() == []

        heartbeat.resume()
        assert not heartbeat.paused()
        assert len(heartbeat.tick()) == 1


def test_the_kill_switch_survives_a_restart() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        heartbeat, _, _ = boot(tmp)
        heartbeat.pause("do not disturb")
        heartbeat_b, _, _ = boot(tmp)
        assert heartbeat_b.paused(), "a pause must outlive the process"


# -- config, not code ----------------------------------------------------


def test_intervals_and_thresholds_come_from_config() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, _, _ = boot(
            Path(d),
            registry_returning(None, interval=3600),
            overrides={"checks": {"probe": {"interval_seconds": 30}}},
        )
        assert heartbeat.interval_for(heartbeat.registry.get("probe")) == 30


def test_a_check_can_be_switched_off_in_config() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, _, _ = boot(
            Path(d),
            registry_returning(Notice(title="noisy")),
            overrides={"checks": {"probe": {"enabled": False}}},
        )
        assert heartbeat.tick() == []


# -- the real check ------------------------------------------------------


def test_overdue_reminders_are_surfaced_and_merely_due_ones_are_not_loud() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        heartbeat, _, cfg = boot(tmp)
        reminders = JsonStore(cfg.data_dir / "reminders.json", default=[])
        today = datetime.now().date().isoformat()
        yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()

        reminders.write([{"id": "a", "text": "pay the courier", "due": today, "done": False}])
        heartbeat.schedule.write({})
        notice = heartbeat.tick()[0]
        assert notice.level == QUIET, "merely due today should not interrupt"

        reminders.write([{"id": "b", "text": "renew licence", "due": yesterday, "done": False}])
        heartbeat.schedule.write({})
        notice = heartbeat.tick()[0]
        assert notice.level == URGENT
        assert "renew licence" in notice.body


def test_a_completed_reminder_is_not_surfaced() -> None:
    with tempfile.TemporaryDirectory() as d:
        heartbeat, _, cfg = boot(Path(d))
        yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()
        JsonStore(cfg.data_dir / "reminders.json", default=[]).write(
            [{"id": "a", "text": "done thing", "due": yesterday, "done": True}]
        )
        heartbeat.schedule.write({})
        assert [n for n in heartbeat.tick() if n.source == "due_reminders"] == []


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok   {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  FAIL {name}: {exc}")
            except Exception as exc:
                failures += 1
                print(f"  ERROR {name}: {type(exc).__name__}: {exc}")
    print(f"\n{'all tier 5 checks passed' if not failures else f'{failures} failed'}")
    sys.exit(1 if failures else 0)
