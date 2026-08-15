"""The provider seam.

One small surface: "send this conversation, get back a reply -- or a request to
use a tool." Everything else in Survel calls through here and never touches a
model SDK directly. That is what makes it possible to swap models, add retries,
or log cost in exactly one place.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Protocol, runtime_checkable


@dataclass(frozen=True)
class ToolCall:
    """A request from the model to run one tool."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


@dataclass
class Turn:
    """One assistant turn.

    ``content`` is the raw assistant content, in whatever shape the provider
    needs it appended back into the conversation. The agent treats it as opaque.
    """

    text: str = ""
    content: Any = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str | None = None
    usage: Usage = field(default_factory=Usage)
    refusal: str | None = None

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class ProviderError(RuntimeError):
    """The provider could not produce a reply. Recoverable: show it and move on."""


@runtime_checkable
class Provider(Protocol):
    """What the brain needs from a model. Nothing more."""

    name: str

    def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: Iterable[dict[str, Any]] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_event: Callable[[str], None] | None = None,
    ) -> Turn:
        """Run one turn.

        ``on_text`` receives visible text as it is generated, so callers can
        print it or start speaking before the model has finished thinking.
        ``on_event`` receives coarse lifecycle hints ("thinking", "tool:name")
        so a UI can show that something is happening during a silence.
        """
        ...
