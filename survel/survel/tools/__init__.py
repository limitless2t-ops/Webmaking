"""The tool registry.

A tool is a name, a description written for a reader, a typed input schema, and
a function. The model is handed the whole registry each turn and decides when to
use something; the harness looks it up, runs it, and feeds the result back.

This registry is the thing you extend forever. Adding a capability means writing
one self-contained tool file and registering it -- never editing the agent loop.
That single rule is what lets Survel grow without becoming tangled.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import Config


@dataclass
class ToolContext:
    """What a tool is handed besides its own arguments."""

    cfg: Config
    extras: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.extras.get(key, default)


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    # True when the content came from outside Survel's own storage -- a web
    # page, an email, a file someone else wrote. Tier 6 wraps these so the
    # model treats them as data rather than instructions.
    untrusted: bool = False


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    fn: Callable[..., Any]
    #: Does this send, spend, delete, or change a setting? If so it must not
    #: run on its own -- Tier 6's gate stops it until the owner says yes.
    consequential: bool = False
    #: Does its output contain text Survel did not write?
    returns_untrusted: bool = False
    #: A one-line statement of intent shown at the confirmation prompt,
    #: formatted with the call's arguments.
    confirm_template: str | None = None

    def spec(self) -> dict[str, Any]:
        """The shape the model sees."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema,
        }

    def describe_call(self, args: dict[str, Any]) -> str:
        if self.confirm_template:
            try:
                return self.confirm_template.format(**args)
            except (KeyError, IndexError):
                pass
        pretty = ", ".join(f"{k}={v!r}" for k, v in args.items())
        return f"{self.name}({pretty})"


class ToolError(Exception):
    """Raised inside a tool to report a clean, explainable failure."""


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    # -- registration ----------------------------------------------------

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"a tool named {tool.name!r} is already registered")
        self._tools[tool.name] = tool
        return tool

    def tool(
        self,
        name: str,
        description: str,
        schema: dict[str, Any],
        *,
        consequential: bool = False,
        returns_untrusted: bool = False,
        confirm_template: str | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register(
                Tool(
                    name=name,
                    description=description,
                    schema=schema,
                    fn=fn,
                    consequential=consequential,
                    returns_untrusted=returns_untrusted,
                    confirm_template=confirm_template,
                )
            )
            return fn

        return decorator

    # -- lookup ----------------------------------------------------------

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self._tools.values()]

    # -- running ---------------------------------------------------------

    def run(self, name: str, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Run one tool. Never raises.

        A tool will fail -- a bad input, a network hiccup, a missing file. When
        it does, the error goes back to the model in plain language so it can
        recover or explain the problem. The model reasoning over a failed tool
        result is a feature, not a bug.
        """
        tool = self._tools.get(name)
        if tool is None:
            known = ", ".join(sorted(self._tools)) or "none"
            return ToolResult(
                f"There is no tool called {name!r}. Available tools: {known}.",
                is_error=True,
            )

        problem = validate_arguments(tool.schema, args)
        if problem:
            return ToolResult(f"Bad input for {name}: {problem}", is_error=True)

        try:
            output = tool.fn(ctx, **args)
        except ToolError as exc:
            return ToolResult(str(exc), is_error=True)
        except Exception as exc:  # a tool must never take the session down
            return ToolResult(
                f"{name} failed: {type(exc).__name__}: {exc}", is_error=True
            )

        if isinstance(output, ToolResult):
            output.untrusted = output.untrusted or tool.returns_untrusted
            return output
        return ToolResult(str(output), untrusted=tool.returns_untrusted)


# -- input validation ----------------------------------------------------
#
# Typed, named inputs mean fewer wrong calls and far easier debugging. This is
# a deliberately small validator -- the subset of JSON Schema the tools here
# actually use -- rather than a dependency.

_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate_arguments(schema: dict[str, Any], args: dict[str, Any]) -> str | None:
    """Return a human-readable problem, or None if the arguments are fine."""
    props: dict[str, Any] = schema.get("properties", {})
    required: list[str] = schema.get("required", [])

    for key in required:
        if key not in args or args[key] is None:
            return f"missing required field {key!r}"

    unknown = set(args) - set(props)
    if unknown:
        return f"unexpected field(s): {', '.join(sorted(unknown))}"

    for key, value in args.items():
        spec = props.get(key, {})
        expected = spec.get("type")
        if expected and expected in _TYPES:
            # bool is a subclass of int in Python; don't let True pass as 1.
            if expected in ("integer", "number") and isinstance(value, bool):
                return f"{key!r} should be a {expected}, got a boolean"
            if not isinstance(value, _TYPES[expected]):
                got = type(value).__name__
                return f"{key!r} should be a {expected}, got {got}"
        if "enum" in spec and value not in spec["enum"]:
            allowed = ", ".join(repr(v) for v in spec["enum"])
            return f"{key!r} must be one of: {allowed}"
    return None


# -- assembly ------------------------------------------------------------

#: Tool modules loaded by default, in the order the interview asked for them.
DEFAULT_MODULES = ("reminders", "notes", "web", "memory_tools")


def build_registry(cfg: Config, modules: tuple[str, ...] | None = None) -> Registry:
    """Load tool modules and return a populated registry.

    Each module exposes ``register(registry)``. That is the entire contract for
    adding a capability.
    """
    registry = Registry()
    names = modules if modules is not None else cfg.get("tools.modules", DEFAULT_MODULES)
    for module_name in names:
        module = importlib.import_module(f".{module_name}", __package__)
        module.register(registry)
    return registry
