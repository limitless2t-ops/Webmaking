"""The audit trail.

A plain log of what Survel did and why: which tools ran, what the heartbeat
surfaced, what it asked you to confirm and what you said. When something
surprises you, this is how you find out what actually happened.

It also keeps a running tally of model cost, so a runaway loop is visible
immediately rather than at the end of the month.

One line of JSON per event -- greppable with ordinary tools, and no database.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .safety import redact_secrets

# Per million tokens. In config so you can correct it without touching code.
DEFAULT_PRICES = {"input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_write": 6.25}


class Audit:
    def __init__(
        self,
        path: Path,
        *,
        prices: dict[str, float] | None = None,
        max_field_chars: int = 800,
    ) -> None:
        self.path = Path(path)
        self.prices = {**DEFAULT_PRICES, **(prices or {})}
        self.max_field_chars = max_field_chars
        self._lock = threading.Lock()
        self.session_cost = 0.0
        self.session_tokens = {"input": 0, "output": 0}

    # -- writing ---------------------------------------------------------

    def record(self, kind: str, **fields: Any) -> dict[str, Any]:
        event = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            **{k: self._clean(v) for k, v in fields.items()},
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            trimmed = value[: self.max_field_chars]
            if len(value) > self.max_field_chars:
                trimmed += f"... [{len(value) - self.max_field_chars} more chars]"
            return redact_secrets(trimmed)
        if isinstance(value, dict):
            return {k: self._clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._clean(v) for v in value[:20]]
        return value

    # -- the events that matter ------------------------------------------

    def tool_ran(self, name: str, args: dict, result: str, *, is_error: bool, origin: str) -> None:
        self.record(
            "tool", tool=name, args=args, origin=origin, error=is_error, result=result
        )

    def confirmation(self, name: str, intent: str, *, allowed: bool, reason: str, origin: str) -> None:
        self.record(
            "confirm",
            tool=name,
            intent=intent,
            origin=origin,
            allowed=allowed,
            reason=reason,
        )

    def blocked_injection(self, source: str, samples: list[str]) -> None:
        self.record("injection_flagged", source=source, samples=samples)

    def notice_surfaced(self, title: str, level: str, source: str) -> None:
        self.record("notice", title=title, level=level, source=source)

    def model_turn(self, usage: Any, *, model: str, origin: str) -> float:
        cost = self.price(usage)
        self.session_cost += cost
        self.session_tokens["input"] += getattr(usage, "input_tokens", 0)
        self.session_tokens["output"] += getattr(usage, "output_tokens", 0)
        self.record(
            "model",
            model=model,
            origin=origin,
            input_tokens=getattr(usage, "input_tokens", 0),
            output_tokens=getattr(usage, "output_tokens", 0),
            cache_read_tokens=getattr(usage, "cache_read_tokens", 0),
            cost_usd=round(cost, 6),
            session_cost_usd=round(self.session_cost, 4),
        )
        return cost

    def price(self, usage: Any) -> float:
        m = 1_000_000
        return (
            getattr(usage, "input_tokens", 0) * self.prices["input"]
            + getattr(usage, "output_tokens", 0) * self.prices["output"]
            + getattr(usage, "cache_read_tokens", 0) * self.prices["cache_read"]
            + getattr(usage, "cache_write_tokens", 0) * self.prices["cache_write"]
        ) / m

    # -- reading ---------------------------------------------------------

    def tail(self, count: int = 40, kind: str | None = None) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        rows = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if kind is None or row.get("kind") == kind:
                    rows.append(row)
        return rows[-count:]

    def total_cost(self) -> float:
        return sum(row.get("cost_usd", 0.0) for row in self.tail(10**9, kind="model"))


def format_event(event: dict[str, Any]) -> str:
    at = event.get("at", "")
    kind = event.get("kind", "?")
    if kind == "tool":
        flag = "ERROR" if event.get("error") else "ok"
        return f"{at}  tool     {event.get('tool')} [{flag}, {event.get('origin')}]"
    if kind == "confirm":
        verdict = "ALLOWED" if event.get("allowed") else "refused"
        return f"{at}  confirm  {event.get('tool')} -> {verdict} ({event.get('reason')})"
    if kind == "injection_flagged":
        return f"{at}  FLAGGED  instruction-like text from {event.get('source')}"
    if kind == "notice":
        return f"{at}  notice   [{event.get('level')}] {event.get('title')}"
    if kind == "model":
        return (
            f"{at}  model    {event.get('input_tokens')}in/{event.get('output_tokens')}out"
            f"  ${event.get('cost_usd', 0):.4f}  (session ${event.get('session_cost_usd', 0):.4f})"
        )
    return f"{at}  {kind}  {json.dumps({k: v for k, v in event.items() if k not in ('at', 'kind')})}"
