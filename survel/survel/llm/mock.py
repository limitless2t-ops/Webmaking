"""A provider that never touches the network.

This exists so every tier can be verified without an API key, a microphone, or
a bill -- and so the harness itself can be tested rather than the model. The
default behaviour deliberately reports what conversation it was handed, because
"did the history actually get passed back?" is the single most common Tier 1 bug.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from .base import Provider, ToolCall, Turn, Usage

# A scripted reply is either literal text, or a list of (tool_name, args) pairs
# to request, or a callable taking the message list and returning one of those.
Scripted = str | list[tuple[str, dict[str, Any]]] | Callable[[list[dict[str, Any]]], Any]


class MockProvider(Provider):
    name = "mock"

    def __init__(self, script: list[Scripted] | None = None) -> None:
        self.script = list(script or [])
        self.calls: list[dict[str, Any]] = []

    def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: Iterable[dict[str, Any]] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_event: Callable[[str], None] | None = None,
    ) -> Turn:
        tool_list = list(tools or [])
        self.calls.append(
            {
                "system": system,
                "messages": list(messages),
                "tool_names": [t.get("name") for t in tool_list],
            }
        )

        reply: Any = self.script.pop(0) if self.script else self._default_reply(messages)
        if callable(reply):
            reply = reply(messages)

        if isinstance(reply, list):
            calls = [
                ToolCall(id=f"mock_tool_{i}", name=name, arguments=args)
                for i, (name, args) in enumerate(reply)
            ]
            if on_event:
                for c in calls:
                    on_event(f"tool:{c.name}")
            content = [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in calls
            ]
            return Turn(
                text="",
                content=content,
                tool_calls=calls,
                stop_reason="tool_use",
                usage=Usage(input_tokens=10, output_tokens=5),
            )

        text = str(reply)
        if on_text:
            # Stream it in chunks so callers exercise their streaming path.
            for i in range(0, len(text), 12):
                on_text(text[i : i + 12])
        return Turn(
            text=text,
            content=[{"type": "text", "text": text}],
            tool_calls=[],
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=len(text) // 4),
        )

    @staticmethod
    def _default_reply(messages: list[dict[str, Any]]) -> str:
        """Report back what history the harness handed over.

        If the conversation list is not being passed back in, this reply will
        say "1 message" forever -- which is exactly the Tier 1 failure the
        brief warns about, made visible.
        """
        user_texts: list[str] = []
        for m in messages:
            if m.get("role") != "user":
                continue
            content = m.get("content")
            if isinstance(content, str):
                user_texts.append(content)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        user_texts.append(block.get("text", ""))
        first = user_texts[0] if user_texts else "(nothing)"
        return (
            f"[mock] I can see {len(user_texts)} of your messages this session. "
            f"The first one was: {first!r}"
        )
