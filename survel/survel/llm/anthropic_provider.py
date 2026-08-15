"""Claude, behind the provider seam.

The only file in Survel that imports the Anthropic SDK. Streaming is not
optional here: the text path feeds the terminal, and in Tier 3 it feeds the
speech synthesiser, which is what lets Survel start talking before it has
finished thinking.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from .base import Provider, ProviderError, ToolCall, Turn, Usage


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(
        self,
        *,
        model: str = "claude-opus-5",
        max_tokens: int = 8192,
        effort: str = "medium",
        thinking_display: str = "omitted",
        max_retries: int = 2,
        timeout_seconds: float = 120.0,
        api_key: str | None = None,
    ) -> None:
        try:
            import anthropic  # imported lazily so the rest of Survel runs without it
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ProviderError(
                "The 'anthropic' package is not installed. Run: pip install anthropic"
            ) from exc

        self._anthropic = anthropic
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self.thinking_display = thinking_display
        # A bare constructor resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN,
        # or an `ant auth login` profile. Passing api_key=None keeps that intact.
        kwargs: dict[str, Any] = {
            "max_retries": max_retries,
            "timeout": timeout_seconds,
        }
        if api_key:
            kwargs["api_key"] = api_key
        self._client = anthropic.Anthropic(**kwargs)

    # -- the one method the rest of Survel calls -------------------------

    def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: Iterable[dict[str, Any]] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_event: Callable[[str], None] | None = None,
    ) -> Turn:
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": self.effort},
            "thinking": {"type": "adaptive", "display": self.thinking_display},
        }
        tool_list = list(tools or [])
        if tool_list:
            request["tools"] = tool_list

        text_parts: list[str] = []
        try:
            with self._client.messages.stream(**request) as stream:
                for event in stream:
                    if event.type == "content_block_start":
                        block = event.content_block
                        if block.type == "thinking" and on_event:
                            on_event("thinking")
                        elif block.type == "tool_use" and on_event:
                            on_event(f"tool:{block.name}")
                    elif event.type == "content_block_delta":
                        delta = event.delta
                        if delta.type == "text_delta":
                            text_parts.append(delta.text)
                            if on_text:
                                on_text(delta.text)
                message = stream.get_final_message()
        except self._anthropic.APIStatusError as exc:
            raise ProviderError(self._describe_status_error(exc)) from exc
        except self._anthropic.APIConnectionError as exc:
            raise ProviderError(
                "Could not reach the model (network problem). Your message was not lost."
            ) from exc

        # A refusal is a successful HTTP 200 with empty or partial content.
        # Check it before reading content, or the reply looks mysteriously blank.
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            return Turn(
                text="",
                content=list(message.content),
                stop_reason="refusal",
                usage=self._usage(message),
                refusal=category or "unspecified",
            )

        tool_calls = [
            ToolCall(id=block.id, name=block.name, arguments=dict(block.input or {}))
            for block in message.content
            if block.type == "tool_use"
        ]

        return Turn(
            text="".join(text_parts),
            content=list(message.content),
            tool_calls=tool_calls,
            stop_reason=message.stop_reason,
            usage=self._usage(message),
        )

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _usage(message: Any) -> Usage:
        u = getattr(message, "usage", None)
        if u is None:
            return Usage()
        return Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )

    def _describe_status_error(self, exc: Any) -> str:
        status = getattr(exc, "status_code", None)
        if status == 401:
            return "The model rejected the API key. Check ANTHROPIC_API_KEY."
        if status == 404:
            return f"Model {self.model!r} was not found. Check model.name in config.toml."
        if status == 429:
            retry = getattr(exc, "response", None)
            after = retry.headers.get("retry-after") if retry is not None else None
            return f"Rate limited. Try again{f' in {after}s' if after else ''}."
        if status is not None and status >= 500:
            return f"The model service is having trouble ({status}). Worth retrying."
        return f"The model rejected the request ({status}): {getattr(exc, 'message', exc)}"
