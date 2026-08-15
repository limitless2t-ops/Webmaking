"""Configuration.

Everything tunable lives in a TOML file, not in code. Thresholds, intervals,
quiet hours, the model name, which tools need confirmation -- you will change
these often, and changing one should never mean editing a source file.

Lookup order for the config file:
    1. $SURVEL_CONFIG
    2. ./config.toml
    3. ~/.survel/config.toml
    4. built-in defaults (below)

Secrets never live here. They come from the environment (or a git-ignored
.env sitting next to the config).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

# Built-in defaults. A user config is merged on top of this, key by key, so a
# config file only has to mention what it wants to change.
DEFAULTS: dict[str, Any] = {
    "assistant": {
        "name": "Survel",
        "owner": "limitless2t",
        "purpose": "a voice-first personal assistant that helps run my business",
        "persona": (
            "You are warm, plain-spoken, and brief. You talk like a capable "
            "colleague, not a customer-service script. You say what you did and "
            "what you need. You do not pad, flatter, or narrate routine actions. "
            "You are being spoken to out loud as often as typed, so keep replies "
            "short enough to listen to: lead with the answer, then detail only if "
            "it changes what the person would do next."
        ),
    },
    "model": {
        # The brain. Swapping this is the only edit needed to change models.
        "name": "claude-opus-5",
        "max_tokens": 8192,
        # low | medium | high | xhigh | max. Lower means faster and cheaper,
        # which matters a lot when a human is waiting to hear a reply.
        "effort": "medium",
        # "omitted" streams empty thinking blocks (you see a pause);
        # "summarized" streams a readable summary of the reasoning.
        "thinking_display": "omitted",
        # Retries on connection errors / 429 / 5xx before giving up.
        "max_retries": 2,
        "timeout_seconds": 120.0,
    },
    "paths": {
        # Everything durable Survel owns. Relative paths resolve against the
        # config file's directory.
        "data_dir": "data",
    },
    "history": {
        # How many prior turns to keep in the in-session conversation.
        # Short-term memory only; long-term memory is Tier 4.
        "max_turns": 40,
    },
}


class Config:
    """Loaded configuration, with dotted-path access and resolved paths."""

    def __init__(self, values: dict[str, Any], source: Path | None) -> None:
        self._values = values
        self.source = source
        self.root = source.parent if source else Path.cwd()

    # -- access ----------------------------------------------------------

    def get(self, dotted: str, default: Any = None) -> Any:
        """Read a value by dotted path, e.g. cfg.get("model.name")."""
        node: Any = self._values
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict[str, Any]:
        value = self._values.get(name, {})
        return value if isinstance(value, dict) else {}

    def path(self, dotted: str, default: str | None = None) -> Path:
        """Read a path value, resolved against the config file's directory."""
        raw = self.get(dotted, default)
        if raw is None:
            raise KeyError(f"no path configured at {dotted!r}")
        p = Path(str(raw)).expanduser()
        return p if p.is_absolute() else (self.root / p)

    @property
    def data_dir(self) -> Path:
        d = self.path("paths.data_dir", "data")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def as_dict(self) -> dict[str, Any]:
        return self._values


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def find_config_file(explicit: str | os.PathLike[str] | None = None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if env := os.environ.get("SURVEL_CONFIG"):
        candidates.append(Path(env))
    candidates.append(Path.cwd() / "config.toml")
    candidates.append(Path.home() / ".survel" / "config.toml")
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def load_config(explicit: str | os.PathLike[str] | None = None) -> Config:
    """Load config from disk, merged over the built-in defaults."""
    path = find_config_file(explicit)
    values = DEFAULTS
    if path is not None:
        with path.open("rb") as fh:
            values = _deep_merge(DEFAULTS, tomllib.load(fh))
    return Config(values, path)


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=value lines from a .env file into os.environ.

    Deliberately tiny -- no dependency, no interpolation. Existing environment
    variables always win, so an exported key beats the file.
    """
    env_path = path or (Path.cwd() / ".env")
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'\"")
        os.environ.setdefault(key, value)
