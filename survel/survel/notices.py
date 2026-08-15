"""The inbox.

Everything Survel decides is worth your attention lands here first and is
delivered second. That order is the whole point: if it notices something while
your interface is closed or you are asleep, the notice is *held* and shown when
you come back. Catch-up-on-return, never deliver-once-and-lose-it. That is the
most common way a proactive feature fails silently.

Three levels, because "quiet by default" needs teeth:

  quiet     -- goes in the log. Never interrupts. This is where most things go.
  urgent    -- interrupts during waking hours; waits out quiet hours.
  critical  -- interrupts whatever the hour. Reserve this.

Everything here is dismissible. An inbox you cannot empty becomes clutter you
start ignoring, and an ignored assistant is a useless one.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import Any

from .store import JsonStore

QUIET = "quiet"
URGENT = "urgent"
CRITICAL = "critical"
LEVELS = (QUIET, URGENT, CRITICAL)


@dataclass
class Notice:
    title: str
    body: str = ""
    level: str = QUIET
    source: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    delivered: str | None = None
    dismissed: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Notice":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def format(self) -> str:
        mark = {QUIET: "-", URGENT: "!", CRITICAL: "!!"}.get(self.level, "-")
        head = f"[{mark}] {self.id[:6]}  {self.title}"
        return f"{head}\n      {self.body}" if self.body else head


def parse_hhmm(value: str, fallback: time) -> time:
    try:
        hour, _, minute = value.partition(":")
        return time(int(hour), int(minute or 0))
    except (ValueError, TypeError):
        return fallback


def in_quiet_hours(now: datetime, start: time, end: time) -> bool:
    """True if `now` falls inside the quiet window (which may wrap midnight)."""
    current = now.time()
    if start == end:
        return False
    if start < end:
        return start <= current < end
    return current >= start or current < end


class Notices:
    def __init__(self, path: Path, *, keep: int = 500) -> None:
        self.store = JsonStore(path, default=[])
        self.keep = keep

    # -- writing ---------------------------------------------------------

    def add(self, notice: Notice) -> Notice:
        """Record a notice. Always persists before anyone tries to show it."""

        def apply(data: list[dict[str, Any]]) -> None:
            data.append(notice.to_dict())
            if len(data) > self.keep:
                del data[: len(data) - self.keep]

        self.store.update(apply)
        return notice

    def mark_delivered(self, ids: list[str]) -> None:
        stamp = datetime.now().isoformat(timespec="seconds")
        wanted = set(ids)

        def apply(data: list[dict[str, Any]]) -> None:
            for row in data:
                if row.get("id") in wanted and not row.get("delivered"):
                    row["delivered"] = stamp

        self.store.update(apply)

    def dismiss(self, id_prefix: str) -> Notice | None:
        prefix = id_prefix.strip().lower()
        stamp = datetime.now().isoformat(timespec="seconds")

        def apply(data: list[dict[str, Any]]) -> dict[str, Any] | None:
            for row in data:
                if row.get("id", "").startswith(prefix) and not row.get("dismissed"):
                    row["dismissed"] = stamp
                    return row
            return None

        row = self.store.update(apply)
        return Notice.from_dict(row) if row else None

    def dismiss_all(self) -> int:
        stamp = datetime.now().isoformat(timespec="seconds")

        def apply(data: list[dict[str, Any]]) -> int:
            count = 0
            for row in data:
                if not row.get("dismissed"):
                    row["dismissed"] = stamp
                    count += 1
            return count

        return self.store.update(apply)

    # -- reading ---------------------------------------------------------

    def all(self) -> list[Notice]:
        return [Notice.from_dict(r) for r in self.store.read() if isinstance(r, dict)]

    def open(self) -> list[Notice]:
        """Everything not yet dismissed, oldest first."""
        return [n for n in self.all() if not n.dismissed]

    def undelivered(self) -> list[Notice]:
        """What was noticed while nobody was watching."""
        return [n for n in self.all() if not n.delivered and not n.dismissed]

    def pending_interruptions(self, now: datetime | None = None, *, quiet_window=None) -> list[Notice]:
        """Notices that have earned the right to interrupt, right now.

        A quiet notice never qualifies. An urgent one waits out quiet hours --
        it is not lost, just held until a civilised time. Critical goes through.
        """
        now = now or datetime.now()
        quiet = bool(quiet_window) and in_quiet_hours(now, *quiet_window)
        out = []
        for notice in self.undelivered():
            if notice.level == CRITICAL:
                out.append(notice)
            elif notice.level == URGENT and not quiet:
                out.append(notice)
        return out
