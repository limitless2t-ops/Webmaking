"""The brain.

One conversation loop. A typed turn, a spoken turn, and a turn the heartbeat
decides to start all arrive at ``Agent.send`` -- there is exactly one place
where thinking happens, and voice and proactivity are adapters on its edges.

If you ever find yourself writing this logic a second time, stop and unify.
"""

from __future__ import annotations

from typing import Any, Callable

from .config import Config
from .llm import Provider, ProviderError, ToolCall, Turn
from .memory import Memory
from .tools import Registry, ToolContext, ToolResult

TextSink = Callable[[str], None]
EventSink = Callable[[str], None]


class Agent:
    def __init__(
        self,
        cfg: Config,
        provider: Provider,
        registry: Registry | None = None,
        tool_context: ToolContext | None = None,
        memory: Memory | None = None,
    ) -> None:
        self.cfg = cfg
        self.provider = provider
        self.registry = registry or Registry()
        self.ctx = tool_context or ToolContext(cfg=cfg)
        self.memory = memory
        if memory is not None:
            # Tools reach memory through the same instance the prompt uses, so
            # a fact recorded mid-conversation is visible on the next turn.
            self.ctx.extras.setdefault("memory", memory)
        self.messages: list[dict[str, Any]] = []
        self.max_turns: int = cfg.get("history.max_turns", 40)
        # The model may want several tools in a row before it is ready to
        # answer. Allow that naturally, but not forever.
        self.max_tool_rounds: int = cfg.get("tools.max_rounds", 8)

    # -- the system prompt -----------------------------------------------

    def system_prompt(self, hint: str | None = None) -> str:
        """Who Survel is, and what it already knows.

        Assembled fresh each turn. ``hint`` is the current user turn, used to
        pick which memories are worth loading once the store outgrows the
        prompt.
        """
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
                self._memory_block(hint),
            ]
            if part
        )

    def _memory_block(self, hint: str | None) -> str:
        if self.memory is None:
            return ""
        return self.memory.render(self.memory.relevant(hint))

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
        mark = len(self.messages)
        self.messages.append({"role": "user", "content": user_text})
        try:
            return self._converse(mark, user_text, on_text=on_text, on_event=on_event)
        except ProviderError as exc:
            # Roll back to before this turn so the conversation is not left
            # with a question that has no answer after it, or with tool calls
            # that never got results.
            del self.messages[mark:]
            return f"(I couldn't reach my brain just then: {exc})"

    def _converse(
        self,
        mark: int,
        hint: str,
        *,
        on_text: TextSink | None,
        on_event: EventSink | None,
    ) -> str:
        """Think, run whatever tools were asked for, think again, until done."""
        for _ in range(self.max_tool_rounds):
            turn = self.provider.stream_turn(
                system=self.system_prompt(hint),
                messages=self.messages,
                tools=self.registry.specs() or None,
                on_text=on_text,
                on_event=on_event,
            )

            if turn.refusal:
                # Unwind the whole exchange -- a half-finished tool round left
                # in the history would break the next turn.
                del self.messages[mark:]
                return (
                    f"I'm not able to help with that one ({turn.refusal}). "
                    "Ask me something else and I'll pick straight back up."
                )

            self.messages.append({"role": "assistant", "content": turn.content})

            if not turn.wants_tools:
                self._trim()
                return turn.text

            # All results from one assistant turn go back in a single user
            # message. Splitting them teaches the model to stop asking for
            # tools in parallel.
            results = [self._run_tool(call, on_event=on_event) for call in turn.tool_calls]
            self.messages.append({"role": "user", "content": results})

        self._trim()
        return (
            "I got stuck in a loop reaching for tools and stopped myself. "
            "Try asking in a narrower way."
        )

    def _run_tool(self, call: ToolCall, *, on_event: EventSink | None) -> dict[str, Any]:
        """Run one tool call and shape the result for the conversation."""
        if on_event:
            on_event(f"running:{call.name}")
        result = self.registry.run(call.name, call.arguments, self.ctx)
        return self._tool_result_block(call, result)

    def _tool_result_block(self, call: ToolCall, result: ToolResult) -> dict[str, Any]:
        return {
            "type": "tool_result",
            "tool_use_id": call.id,
            "content": result.content,
            "is_error": result.is_error,
        }

    # -- short-term memory -------------------------------------------------

    @staticmethod
    def _is_spoken_turn(message: dict[str, Any]) -> bool:
        """True for a real user turn, false for a bundle of tool results.

        Both have role "user", but only one is a valid place to start a
        conversation. Cutting between a tool_use and its tool_result leaves the
        model holding a request that was never answered.
        """
        return message["role"] == "user" and isinstance(message.get("content"), str)

    def _trim(self) -> None:
        """Keep the conversation bounded.

        This is short-term memory only. Durable facts are Tier 4's job; losing
        the top of a long conversation should not lose what Survel knows.
        """
        if len(self.messages) <= self.max_turns:
            return
        cut = len(self.messages) - self.max_turns
        while cut < len(self.messages) and not self._is_spoken_turn(self.messages[cut]):
            cut += 1
        if cut < len(self.messages):
            self.messages = self.messages[cut:]

    def reset(self) -> None:
        self.messages.clear()
