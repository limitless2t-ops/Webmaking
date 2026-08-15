"""Reminders and tasks.

Capability #1 from the interview, and the first thing the Tier 5 heartbeat has
an opinion about. Stored as a plain JSON list you can open and edit by hand.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from ..store import JsonStore
from . import Registry, ToolContext, ToolError

# Understood shorthands for `due`. Anything else is taken as a literal
# YYYY-MM-DD, and anything unparseable is rejected with an explanation rather
# than being silently stored wrong.
_RELATIVE = {"today": 0, "tomorrow": 1, "next week": 7}


def store_for(ctx: ToolContext) -> JsonStore:
    return JsonStore(ctx.cfg.data_dir / "reminders.json", default=[])


def _parse_due(value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().lower()
    if key in _RELATIVE:
        return (date.today() + timedelta(days=_RELATIVE[key])).isoformat()
    try:
        return datetime.strptime(key, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ToolError(
            f"I couldn't read {value!r} as a date. Use YYYY-MM-DD, or one of: "
            + ", ".join(sorted(_RELATIVE))
        ) from None


def _format(item: dict[str, Any]) -> str:
    mark = "x" if item.get("done") else " "
    due = f"  (due {item['due']})" if item.get("due") else ""
    return f"[{mark}] {item['id'][:6]}  {item['text']}{due}"


def register(registry: Registry) -> None:
    @registry.tool(
        "add_reminder",
        "Use this to record something the owner wants to remember or do later. "
        "Give it the reminder in the owner's own words. Optionally set a due "
        "date as YYYY-MM-DD, or say 'today', 'tomorrow', or 'next week'.",
        {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "What to remember, phrased the way the owner said it.",
                },
                "due": {
                    "type": "string",
                    "description": "Optional due date: YYYY-MM-DD, today, tomorrow, or next week.",
                },
            },
            "required": ["text"],
        },
    )
    def add_reminder(ctx: ToolContext, text: str, due: str | None = None) -> str:
        text = text.strip()
        if not text:
            raise ToolError("A reminder needs some text.")
        parsed = _parse_due(due)
        item = {
            "id": uuid.uuid4().hex,
            "text": text,
            "due": parsed,
            "done": False,
            "created": datetime.now().isoformat(timespec="seconds"),
        }
        store_for(ctx).update(lambda data: data.append(item))
        when = f" due {parsed}" if parsed else ""
        return f"Saved reminder {item['id'][:6]}: {text}{when}"

    @registry.tool(
        "list_reminders",
        "Use this to see what is on the owner's list. Returns open reminders by "
        "default; pass scope='today' for what is due today or overdue, or "
        "scope='all' to include completed ones.",
        {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["open", "today", "all"],
                    "description": "Which reminders to return. Defaults to open.",
                }
            },
            "required": [],
        },
    )
    def list_reminders(ctx: ToolContext, scope: str = "open") -> str:
        items: list[dict[str, Any]] = store_for(ctx).read()
        today = date.today().isoformat()

        if scope == "all":
            chosen = items
        elif scope == "today":
            chosen = [
                i for i in items if not i.get("done") and i.get("due") and i["due"] <= today
            ]
        else:
            chosen = [i for i in items if not i.get("done")]

        if not chosen:
            return {
                "today": "Nothing due today.",
                "all": "The list is empty.",
                "open": "Nothing open.",
            }[scope]

        chosen.sort(key=lambda i: (i.get("due") or "9999-99-99", i.get("created", "")))
        return "\n".join(_format(i) for i in chosen)

    @registry.tool(
        "complete_reminder",
        "Use this to mark a reminder as done. Takes the short id shown by "
        "list_reminders. This does not delete anything -- completed reminders "
        "stay in the file.",
        {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "The reminder's id, or its first few characters.",
                }
            },
            "required": ["id"],
        },
    )
    def complete_reminder(ctx: ToolContext, id: str) -> str:
        prefix = id.strip().lower()
        store = store_for(ctx)

        def apply(data: list[dict[str, Any]]) -> dict[str, Any] | None:
            matches = [i for i in data if i["id"].startswith(prefix)]
            if not matches:
                return None
            if len(matches) > 1:
                raise ToolError(
                    f"{prefix!r} matches {len(matches)} reminders. Use more characters."
                )
            matches[0]["done"] = True
            matches[0]["completed"] = datetime.now().isoformat(timespec="seconds")
            return matches[0]

        item = store.update(apply)
        if item is None:
            raise ToolError(f"No reminder starts with {prefix!r}. Try list_reminders.")
        return f"Marked done: {item['text']}"
