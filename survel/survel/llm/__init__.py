"""Model providers. Pick one here; the rest of Survel does not care which."""

from __future__ import annotations

import os

from ..config import Config
from .base import Provider, ProviderError, ToolCall, Turn, Usage
from .mock import MockProvider

__all__ = [
    "Provider",
    "ProviderError",
    "ToolCall",
    "Turn",
    "Usage",
    "MockProvider",
    "build_provider",
]


def build_provider(cfg: Config) -> Provider:
    """Build the provider named in config.

    Set SURVEL_PROVIDER=mock to run the whole assistant with no API key and no
    network -- which is how the automated tests exercise every tier.
    """
    kind = os.environ.get("SURVEL_PROVIDER") or cfg.get("model.provider", "anthropic")
    if kind == "mock":
        return MockProvider()
    if kind == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            model=cfg.get("model.name", "claude-opus-5"),
            max_tokens=cfg.get("model.max_tokens", 8192),
            effort=cfg.get("model.effort", "medium"),
            thinking_display=cfg.get("model.thinking_display", "omitted"),
            max_retries=cfg.get("model.max_retries", 2),
            timeout_seconds=cfg.get("model.timeout_seconds", 120.0),
        )
    raise ProviderError(f"Unknown model provider {kind!r} (expected 'anthropic' or 'mock')")
