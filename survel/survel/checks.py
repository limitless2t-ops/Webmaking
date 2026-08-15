"""Scheduled checks.

Each check is its own small unit: when it should run, what it looks at, and how
it decides whether the outcome is worth surfacing. Most checks return None most
of the time -- that is the design working, not a bug.

Adding a check is one function and a registration, exactly like a tool. What to
check and how often lives in config, never here, because you will tune those
constantly and editing a threshold should not mean editing a program.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

from .config import Config
from .notices import QUIET, URGENT, Notice
from .store import JsonStore


@dataclass
class CheckContext:
    cfg: Config
    settings: dict[str, Any] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)

    def setting(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, default)


#: A check returns a Notice worth surfacing, or None for "nothing to say".
CheckFn = Callable[[CheckContext], Notice | None]


@dataclass
class Check:
    name: str
    description: str
    fn: CheckFn
    #: Default cadence in seconds. Config overrides this per check.
    interval_seconds: int = 3600
    enabled: bool = True


class CheckRegistry:
    def __init__(self) -> None:
        self._checks: dict[str, Check] = {}

    def register(self, check: Check) -> Check:
        if check.name in self._checks:
            raise ValueError(f"a check named {check.name!r} is already registered")
        self._checks[check.name] = check
        return check

    def check(
        self, name: str, description: str, *, interval_seconds: int = 3600
    ) -> Callable[[CheckFn], CheckFn]:
        def decorator(fn: CheckFn) -> CheckFn:
            self.register(
                Check(
                    name=name,
                    description=description,
                    fn=fn,
                    interval_seconds=interval_seconds,
                )
            )
            return fn

        return decorator

    def get(self, name: str) -> Check | None:
        return self._checks.get(name)

    def all(self) -> list[Check]:
        return list(self._checks.values())

    def __len__(self) -> int:
        return len(self._checks)


# -- the built-in checks -------------------------------------------------


def register_builtin(registry: CheckRegistry) -> None:
    @registry.check(
        "due_reminders",
        "Look for reminders that are due today or overdue.",
        interval_seconds=1800,
    )
    def due_reminders(ctx: CheckContext) -> Notice | None:
        store = JsonStore(ctx.cfg.data_dir / "reminders.json", default=[])
        today = date.today().isoformat()
        due = [
            item
            for item in store.read()
            if isinstance(item, dict)
            and not item.get("done")
            and item.get("due")
            and item["due"] <= today
        ]
        if not due:
            return None  # the usual outcome, and the right one

        overdue = [i for i in due if i["due"] < today]
        # Being overdue is what earns the interruption. Merely due today goes
        # in the log for you to glance at.
        level = URGENT if len(overdue) >= ctx.setting("overdue_threshold", 1) else QUIET
        lines = "\n      ".join(
            f"{i['text']}" + (f"  (due {i['due']})" if i["due"] < today else "")
            for i in due[:10]
        )
        title = (
            f"{len(overdue)} overdue reminder{'s' if len(overdue) != 1 else ''}"
            if overdue
            else f"{len(due)} reminder{'s' if len(due) != 1 else ''} due today"
        )
        return Notice(title=title, body=lines, level=level, source="due_reminders")

    @registry.check(
        "heartbeat_alive",
        "A no-op check you can point at to confirm the loop is really running.",
        interval_seconds=86400,
    )
    def heartbeat_alive(ctx: CheckContext) -> Notice | None:
        if not ctx.setting("announce", False):
            return None
        return Notice(
            title="Heartbeat is running.",
            body=f"Checked at {datetime.now():%Y-%m-%d %H:%M}.",
            level=QUIET,
            source="heartbeat_alive",
        )


def build_check_registry(cfg: Config) -> CheckRegistry:
    registry = CheckRegistry()
    register_builtin(registry)
    return registry
