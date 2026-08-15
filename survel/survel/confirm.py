"""The confirmation gate.

Any tool that sends, spends, deletes, or changes a setting stops here and gets
an explicit yes before it runs, stating plainly what it is about to do.

Three properties this is built to guarantee:

  - It sits between the model *choosing* a tool and the tool *running*, so it
    covers typed, spoken, and heartbeat-initiated actions identically. There is
    no second path around it.
  - Approval is per-action and does not generalise. Saying yes to one send does
    not pre-authorise the next. Slightly more friction; the whole reason it is
    safe to leave running.
  - It never blocks forever on a human. A background action that nobody is
    there to approve times out into the safe default -- do nothing, leave a
    note -- so the loop keeps beating. A proactive system that deadlocks on a
    person it cannot reach stops working silently, and you find out weeks later.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Callable, Protocol, runtime_checkable

TYPED = "typed"
VOICE = "voice"
HEARTBEAT = "heartbeat"


@dataclass
class ConfirmRequest:
    tool_name: str
    intent: str
    arguments: dict
    #: Where the action came from. Heartbeat-initiated actions are unattended
    #: by definition and must never wait on someone who is not there.
    origin: str = TYPED


@dataclass
class Decision:
    allowed: bool
    reason: str = ""

    @classmethod
    def yes(cls, reason: str = "confirmed by the owner") -> "Decision":
        return cls(True, reason)

    @classmethod
    def no(cls, reason: str) -> "Decision":
        return cls(False, reason)


@runtime_checkable
class Confirmer(Protocol):
    def confirm(self, request: ConfirmRequest) -> Decision: ...


class AlwaysAllow(Confirmer):
    """For tests only. Never wire this into a real session."""

    def __init__(self) -> None:
        self.seen: list[ConfirmRequest] = []

    def confirm(self, request: ConfirmRequest) -> Decision:
        self.seen.append(request)
        return Decision.yes("auto-allowed (test harness)")


class AutoDeny(Confirmer):
    """The safe default when nobody is there to ask.

    Used for heartbeat-initiated actions: do nothing, and leave a note so the
    owner can decide later. Never blocks, never hangs.
    """

    def __init__(self, note_sink: Callable[[ConfirmRequest], None] | None = None) -> None:
        self.note_sink = note_sink
        self.seen: list[ConfirmRequest] = []

    def confirm(self, request: ConfirmRequest) -> Decision:
        self.seen.append(request)
        if self.note_sink:
            self.note_sink(request)
        return Decision.no(
            "nobody was available to approve this, so I did nothing and left you a note"
        )


class ConsoleConfirmer(Confirmer):
    """Ask the owner, out loud if they are listening, and wait -- but not forever."""

    def __init__(
        self,
        *,
        timeout_seconds: float | None = None,
        speak: Callable[[str], None] | None = None,
        prompt_fn: Callable[[str], str] = input,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        # In a voice session the ask should be heard, not just printed.
        self.speak = speak
        self.prompt_fn = prompt_fn

    def confirm(self, request: ConfirmRequest) -> Decision:
        if request.origin == HEARTBEAT:
            # Unattended by definition. Do not even try to prompt.
            return Decision.no(
                "this came from a background check with nobody watching, so I did nothing"
            )

        question = f"I want to {request.intent}. Shall I?"
        print(f"\n  ⚠  {question}")
        if self.speak:
            try:
                self.speak(question)
            except Exception:
                pass  # a silent ask is still an ask

        answer = self._ask("     [y/N] ")
        if answer is None:
            return Decision.no("you didn't answer in time, so I left it alone")
        if answer.strip().lower() in {"y", "yes"}:
            return Decision.yes()
        return Decision.no("you said no")

    def _ask(self, prompt: str) -> str | None:
        if self.timeout_seconds is None:
            try:
                return self.prompt_fn(prompt)
            except (EOFError, KeyboardInterrupt):
                return None

        result: queue.Queue = queue.Queue(maxsize=1)

        def read() -> None:
            try:
                result.put(self.prompt_fn(prompt))
            except (EOFError, KeyboardInterrupt):
                result.put(None)

        threading.Thread(target=read, daemon=True).start()
        try:
            return result.get(timeout=self.timeout_seconds)
        except queue.Empty:
            print("\n     (no answer -- leaving it alone)")
            return None


def build_confirmer(cfg, *, speak=None, unattended: bool = False) -> Confirmer:
    if unattended:
        return AutoDeny()
    timeout = cfg.get("safety.confirm_timeout_seconds")
    return ConsoleConfirmer(
        timeout_seconds=float(timeout) if timeout else None, speak=speak
    )
