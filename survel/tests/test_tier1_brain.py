"""Tier 1: the brain remembers the conversation, streams, and shrugs off failure."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from survel.agent import Agent
from survel.config import Config, DEFAULTS
from survel.llm import MockProvider
from survel.llm.base import Provider, ProviderError, Turn


def make_agent(script=None) -> tuple[Agent, MockProvider]:
    cfg = Config(DEFAULTS, None)
    provider = MockProvider(script)
    return Agent(cfg, provider), provider


def test_history_is_passed_back() -> None:
    """The whole conversation goes to the model every turn, not just the last line."""
    agent, provider = make_agent()
    agent.send("my name is Sam")
    agent.send("I run a perfume shop")
    reply = agent.send("what did I say first?")

    # The mock reports what it was handed. Three user turns must be visible.
    assert "3 of your messages" in reply
    assert "my name is Sam" in reply
    # And the provider really did receive the growing list.
    assert len(provider.calls[-1]["messages"]) == 5  # 3 user + 2 assistant


def test_assistant_turns_are_recorded() -> None:
    agent, _ = make_agent(["first answer", "second answer"])
    agent.send("one")
    agent.send("two")
    roles = [m["role"] for m in agent.messages]
    assert roles == ["user", "assistant", "user", "assistant"]


def test_streaming_emits_chunks_before_the_reply_is_returned() -> None:
    chunks: list[str] = []
    agent, _ = make_agent(["Morning. Three things on your list today."])
    reply = agent.send("what's up?", on_text=chunks.append)
    assert len(chunks) > 1, "reply arrived in one lump; streaming is not wired up"
    assert "".join(chunks) == reply


def test_system_prompt_carries_identity_and_persona() -> None:
    agent, provider = make_agent(["ok"])
    agent.send("hi")
    system = provider.calls[0]["system"]
    assert "Survel" in system
    assert "limitless2t" in system
    assert "warm, plain-spoken" in system


def test_reset_forgets() -> None:
    agent, _ = make_agent(["a", "b"])
    agent.send("remember this")
    agent.reset()
    assert agent.messages == []


def test_a_broken_model_does_not_crash_the_session() -> None:
    class BrokenProvider(Provider):
        name = "broken"

        def stream_turn(self, **kwargs) -> Turn:
            raise ProviderError("the network fell over")

    cfg = Config(DEFAULTS, None)
    agent = Agent(cfg, BrokenProvider())
    reply = agent.send("hello?")
    assert "couldn't reach my brain" in reply
    assert "the network fell over" in reply
    # The dangling user turn is removed, so the next turn starts clean.
    assert agent.messages == []


def test_history_trim_never_starts_on_an_assistant_turn() -> None:
    cfg = Config({**DEFAULTS, "history": {"max_turns": 4}}, None)
    agent = Agent(cfg, MockProvider(["x"] * 10))
    for i in range(6):
        agent.send(f"message {i}")
    assert len(agent.messages) <= 5
    assert agent.messages[0]["role"] == "user"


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
    print(f"\n{'all tier 1 checks passed' if not failures else f'{failures} failed'}")
    sys.exit(1 if failures else 0)
