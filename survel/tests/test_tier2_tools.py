"""Tier 2: the assistant can actually do something, and survives tools that fail."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from survel.agent import Agent
from survel.config import Config, DEFAULTS
from survel.llm import MockProvider
from survel.tools import Registry, ToolContext, ToolError, build_registry, validate_arguments


def make(tmp: Path, script=None, modules=("reminders", "notes", "web")):
    values = {
        **DEFAULTS,
        "paths": {"data_dir": str(tmp / "data")},
        "notes": {"dir": str(tmp / "notes")},
    }
    cfg = Config(values, tmp / "config.toml")
    registry = build_registry(cfg, modules)
    ctx = ToolContext(cfg=cfg)
    agent = Agent(cfg, MockProvider(script), registry, ctx)
    return agent, registry, ctx


# -- the registry itself -------------------------------------------------


def test_tools_are_offered_to_the_model_every_turn() -> None:
    with tempfile.TemporaryDirectory() as d:
        agent, registry, _ = make(Path(d), ["hi"])
        agent.send("hello")
        offered = agent.provider.calls[0]["tool_names"]
        assert set(offered) == {t.name for t in registry.all()}
        assert "add_reminder" in offered


def test_a_new_capability_is_one_file_and_a_registration() -> None:
    """Adding a tool must never mean editing the agent loop."""
    registry = Registry()

    @registry.tool(
        "count_beans", "Count beans.", {"type": "object", "properties": {}, "required": []}
    )
    def count_beans(ctx):
        return "seven"

    cfg = Config(DEFAULTS, None)
    agent = Agent(cfg, MockProvider([[("count_beans", {})], "There are seven."]), registry)
    assert agent.send("how many beans?") == "There are seven."


# -- input validation ----------------------------------------------------


def test_validation_rejects_wrong_types_and_unknown_fields() -> None:
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}, "n": {"type": "integer"}},
        "required": ["text"],
    }
    assert validate_arguments(schema, {"text": "hi"}) is None
    assert "missing required" in validate_arguments(schema, {})
    assert "should be a string" in validate_arguments(schema, {"text": 3})
    assert "unexpected field" in validate_arguments(schema, {"text": "hi", "zzz": 1})
    assert "boolean" in validate_arguments(schema, {"text": "hi", "n": True})


def test_enum_is_enforced() -> None:
    schema = {
        "type": "object",
        "properties": {"scope": {"type": "string", "enum": ["open", "all"]}},
        "required": [],
    }
    assert validate_arguments(schema, {"scope": "open"}) is None
    assert "must be one of" in validate_arguments(schema, {"scope": "sideways"})


# -- real tools ----------------------------------------------------------


def test_reminders_round_trip() -> None:
    with tempfile.TemporaryDirectory() as d:
        _, registry, ctx = make(Path(d))
        added = registry.run("add_reminder", {"text": "call the supplier"}, ctx)
        assert not added.is_error

        listed = registry.run("list_reminders", {}, ctx)
        assert "call the supplier" in listed.content

        short_id = added.content.split()[2].rstrip(":")
        done = registry.run("complete_reminder", {"id": short_id}, ctx)
        assert "Marked done" in done.content
        assert "Nothing open" in registry.run("list_reminders", {}, ctx).content


def test_reminders_survive_a_restart() -> None:
    with tempfile.TemporaryDirectory() as d:
        _, registry_a, ctx_a = make(Path(d))
        registry_a.run("add_reminder", {"text": "renew the licence", "due": "today"}, ctx_a)
        _, registry_b, ctx_b = make(Path(d))  # a fresh "process"
        assert "renew the licence" in registry_b.run("list_reminders", {}, ctx_b).content


def test_notes_search_finds_a_passage_and_cites_the_file() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "notes").mkdir()
        (tmp / "notes" / "suppliers.md").write_text(
            "# Suppliers\n\nAlmaty oud costs 40 per unit.\nShipping is slow in winter.\n",
            encoding="utf-8",
        )
        _, registry, ctx = make(tmp)
        result = registry.run("search_notes", {"query": "oud costs"}, ctx)
        assert "40 per unit" in result.content
        assert "suppliers.md" in result.content
        assert result.untrusted, "note content must be marked as untrusted"


# -- failure is a first-class result -------------------------------------


def test_a_failing_tool_returns_an_explanation_not_a_crash() -> None:
    with tempfile.TemporaryDirectory() as d:
        # No notes folder configured at all.
        cfg = Config({**DEFAULTS, "paths": {"data_dir": str(Path(d) / "data")}}, Path(d) / "c.toml")
        registry = build_registry(cfg, ("notes",))
        result = registry.run("search_notes", {"query": "anything"}, ToolContext(cfg=cfg))
        assert result.is_error
        assert "No notes folder is configured" in result.content


def test_an_exploding_tool_is_caught() -> None:
    registry = Registry()

    @registry.tool("boom", "Explodes.", {"type": "object", "properties": {}, "required": []})
    def boom(ctx):
        raise RuntimeError("disk on fire")

    result = registry.run("boom", {}, ToolContext(cfg=Config(DEFAULTS, None)))
    assert result.is_error
    assert "disk on fire" in result.content


def test_the_model_gets_the_error_and_can_explain_it() -> None:
    """The agent reasoning over a failed tool result is the point."""
    registry = Registry()

    @registry.tool("boom", "Explodes.", {"type": "object", "properties": {}, "required": []})
    def boom(ctx):
        raise ToolError("the supplier list is missing")

    cfg = Config(DEFAULTS, None)
    agent = Agent(
        cfg,
        MockProvider([[("boom", {})], "I couldn't check -- the supplier list is missing."]),
        registry,
    )
    reply = agent.send("check the suppliers")
    assert "supplier list is missing" in reply

    # The error really did travel back to the model as a tool result.
    handed_back = agent.provider.calls[1]["messages"][-1]["content"][0]
    assert handed_back["type"] == "tool_result"
    assert handed_back["is_error"] is True
    assert "supplier list is missing" in handed_back["content"]


def test_an_unknown_tool_name_is_reported_not_raised() -> None:
    registry = Registry()
    result = registry.run("no_such_tool", {}, ToolContext(cfg=Config(DEFAULTS, None)))
    assert result.is_error
    assert "no tool called" in result.content


# -- multi-step and loop safety ------------------------------------------


def test_several_tools_in_a_row_before_answering() -> None:
    with tempfile.TemporaryDirectory() as d:
        agent, _, _ = make(
            Path(d),
            [
                [("add_reminder", {"text": "order boxes"})],
                [("add_reminder", {"text": "pay the courier"})],
                [("list_reminders", {})],
                "Two things now: order boxes, and pay the courier.",
            ],
        )
        reply = agent.send("add two things then read them back")
        assert "order boxes" in reply
        assert len(agent.provider.calls) == 4


def test_parallel_tool_calls_return_in_one_message() -> None:
    with tempfile.TemporaryDirectory() as d:
        agent, _, _ = make(
            Path(d),
            [
                [("add_reminder", {"text": "a"}), ("add_reminder", {"text": "b"})],
                "Both saved.",
            ],
        )
        agent.send("save a and b")
        results_message = agent.provider.calls[1]["messages"][-1]
        assert results_message["role"] == "user"
        assert len(results_message["content"]) == 2, "results must go back together"


def test_a_tool_loop_gives_up_instead_of_spinning() -> None:
    registry = Registry()

    @registry.tool("again", "Loops.", {"type": "object", "properties": {}, "required": []})
    def again(ctx):
        return "keep going"

    cfg = Config({**DEFAULTS, "tools": {"max_rounds": 3}}, None)
    agent = Agent(cfg, MockProvider([[("again", {})]] * 20), registry)
    reply = agent.send("go")
    assert "stuck in a loop" in reply
    assert len(agent.provider.calls) == 3


def test_trimming_never_splits_a_tool_call_from_its_result() -> None:
    registry = Registry()

    @registry.tool("ping", "Pings.", {"type": "object", "properties": {}, "required": []})
    def ping(ctx):
        return "pong"

    cfg = Config({**DEFAULTS, "history": {"max_turns": 3}}, None)
    agent = Agent(cfg, MockProvider([[("ping", {})], "done"] * 10), registry)
    for _ in range(5):
        agent.send("ping please")
    first = agent.messages[0]
    assert first["role"] == "user"
    assert isinstance(first["content"], str), "history must start on a real user turn"


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok   {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  FAIL {name}: {exc}")
            except Exception as exc:
                failures += 1
                print(f"  ERROR {name}: {type(exc).__name__}: {exc}")
    print(f"\n{'all tier 2 checks passed' if not failures else f'{failures} failed'}")
    sys.exit(1 if failures else 0)
