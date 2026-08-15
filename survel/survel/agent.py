"""The brain.

One conversation loop. A typed turn, a spoken turn, and a turn the heartbeat
decides to start all arrive at ``Agent.send`` -- there is exactly one place
where thinking happens, and voice and proactivity are adapters on its edges.

If you ever find yourself writing this logic a second time, stop and unify.
"""

from __future__ import annotations

from typing import Any, Callable

from .config import Config
from .llm import Provider, ProviderError, Turn

TextSink = Callable[[str], None]
EventSink = Callable[[str], None]


class Agent:
    def __init__(self, cfg: Config, provider: Provider) -> None:
        self.cfg = cfg
        self.provider = provider
        self.messages: list[dict[str, Any]] = []
        self.max_turns: int = cfg.get("history.max_turns", 40)

    # -- the system prompt -----------------------------------------------

    def system_prompt(self) -> str:
        """Who Survel is. Assembled fresh each turn so later tiers can add to it."""
        a = self.cfg.section("assistant")
        name = a.get("name", "Survel")
        owner = a.get("owner", "the user")
        purpose = a.get("purpose", "a personal assistant")
        persona = a.get("persona", "")
        return "\n\n".join(
            part
            for part in [
                f"You are {name}, {purpose}. You are talking with {owner}.",
                persona,
                (
                    "If you do not know something, say so plainly rather than "
                    "guessing. If a request is ambiguous in a way that would change "
                    "what you do, ask one short question instead of assuming."
                ),
            ]
            if part
        )

    # -- the single entry point ------------------------------------------

    def send(
        self,
        user_text: str,
        *,
        on_text: TextSink | None = None,
        on_event: EventSink | None = None,
    ) -> str:
        """Take one turn of input, think, produce a reply.

        Returns the assistant's visible reply. Never raises for the ordinary
        failures -- a slow or unreachable model produces a plain sentence and a
        clean prompt for the next turn, not a stack trace.
        """
        self.messages.append({"role": "user", "content": user_text})
        try:
            turn = self._run_turn(on_text=on_text, on_event=on_event)
        except ProviderError as exc:
            # Drop the user turn we just appended so the conversation is not
            # left with a question that has no answer after it.
            self.messages.pop()
            return f"(I couldn't reach my brain just then: {exc})"

        return self._finish(turn)

    def _run_turn(
        self, *, on_text: TextSink | None, on_event: EventSink | None
    ) -> Turn:
        return self.provider.stream_turn(
            system=self.system_prompt(),
            messages=self.messages,
            on_text=on_text,
            on_event=on_event,
        )

    def _finish(self, turn: Turn) -> str:
        if turn.refusal:
            return (
                "I'm not able to help with that one "
                f"({turn.refusal}). Ask me something else and I'll pick straight back up."
            )
        self.messages.append({"role": "assistant", "content": turn.content})
        self._trim()
        return turn.text

    # -- short-term memory -------------------------------------------------

    def _trim(self) -> None:
        """Keep the conversation bounded.

        This is short-term memory only. Durable facts are Tier 4's job; losing
        the top of a long conversation should not lose what Survel knows.
        """
        if len(self.messages) <= self.max_turns:
            return
        # Trim from the front, but never start the history on a non-user turn:
        # the API requires the first message to be from the user.
        excess = len(self.messages) - self.max_turns
        while excess < len(self.messages) and self.messages[excess]["role"] != "user":
            excess += 1
        self.messages = self.messages[excess:]

    def reset(self) -> None:
        self.messages.clear()
