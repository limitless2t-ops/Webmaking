"""Tier 3: voice is a layer on the brain, not a second brain."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from survel.agent import Agent
from survel.config import Config, DEFAULTS
from survel.llm import MockProvider
from survel.tools import Registry, ToolContext, build_registry
from survel.voice import ScriptedMic, SentenceBuffer, SpeechPipeline, VoiceSession
from survel.voice.stt import ScriptedTranscriber
from survel.voice.tts import PrintSpeaker


# -- the sentence buffer: where responsiveness is won --------------------


def test_sentences_are_released_as_soon_as_they_close() -> None:
    buf = SentenceBuffer()
    assert buf.feed("You have three ") == []
    assert buf.feed("things today. ") == ["You have three things today."]
    # The next sentence is still being written -- nothing released yet.
    assert buf.feed("The first is") == []
    assert buf.flush() == "The first is"


def test_a_decimal_point_is_not_a_sentence_end() -> None:
    buf = SentenceBuffer()
    out = buf.feed("The margin is 12.5 percent this quarter. Next?")
    assert out == ["The margin is 12.5 percent this quarter."]


def test_an_abbreviation_is_not_a_sentence_end() -> None:
    buf = SentenceBuffer()
    out = buf.feed("Ask Dr. Aliyev about the shipment tomorrow. Then call.")
    assert out == ["Ask Dr. Aliyev about the shipment tomorrow."]


def test_tiny_fragments_ride_along_instead_of_being_spoken_alone() -> None:
    buf = SentenceBuffer()
    assert buf.feed("Ok. ") == []
    assert buf.feed("Here is the full answer for you. ") == [
        "Ok. Here is the full answer for you."
    ]


def test_newlines_break_cleanly() -> None:
    buf = SentenceBuffer()
    assert buf.feed("Three things on your list\nand one overdue\n") == [
        "Three things on your list",
        "and one overdue",
    ]


# -- the speech pipeline -------------------------------------------------


def test_speaking_starts_before_the_reply_is_finished() -> None:
    speaker = PrintSpeaker(prefix="")
    pipeline = SpeechPipeline(speaker)
    pipeline.start()
    pipeline.feed("Your first meeting is at nine. ")
    # Give the worker a moment; the first sentence should already be out
    # while we are still feeding the rest.
    for _ in range(50):
        if speaker.spoken:
            break
        time.sleep(0.01)
    assert speaker.spoken == ["Your first meeting is at nine."]
    pipeline.feed("The second is at eleven.")
    pipeline.finish(timeout=5)
    assert speaker.spoken == [
        "Your first meeting is at nine.",
        "The second is at eleven.",
    ]


def test_interrupting_drops_what_was_still_queued() -> None:
    speaker = PrintSpeaker(prefix="")
    pipeline = SpeechPipeline(speaker)
    pipeline.start()
    pipeline.interrupt()
    pipeline.feed("This should never be spoken at all, not one word of it. ")
    pipeline.finish(timeout=5)
    assert speaker.spoken == []
    assert pipeline.interrupted
    assert speaker.stopped, "the speaker itself must be told to stop"


def test_a_speech_failure_does_not_take_the_turn_down() -> None:
    class BrokenSpeaker(PrintSpeaker):
        def say(self, text: str) -> None:
            raise RuntimeError("soundcard vanished")

    pipeline = SpeechPipeline(BrokenSpeaker())
    pipeline.start()
    pipeline.feed("Anything at all here please. ")
    pipeline.finish(timeout=5)
    assert pipeline.errors and "soundcard" in str(pipeline.errors[0])


# -- the voice session uses the same brain -------------------------------


def build_voice(tmp: Path, script, transcripts, *, interrupt_on=None):
    values = {
        **DEFAULTS,
        "paths": {"data_dir": str(tmp / "data")},
        "notes": {"dir": str(tmp / "notes")},
    }
    cfg = Config(values, tmp / "config.toml")
    registry = build_registry(cfg, ("reminders",))
    agent = Agent(cfg, MockProvider(script), registry, ToolContext(cfg=cfg))
    mic = ScriptedMic(turns=len(transcripts), interrupt_on=interrupt_on)
    speaker = PrintSpeaker(prefix="")
    session = VoiceSession(agent, mic, ScriptedTranscriber(transcripts), speaker)
    return session, agent, speaker


def test_a_spoken_turn_uses_a_tool_and_is_spoken_back() -> None:
    with tempfile.TemporaryDirectory() as d:
        session, agent, speaker = build_voice(
            Path(d),
            [
                [("add_reminder", {"text": "order more bottles"})],
                "Saved. Order more bottles is on your list now.",
            ],
            ["remind me to order more bottles"],
        )
        session.run()
        assert speaker.spoken, "the reply was never spoken"
        assert "order more bottles" in " ".join(speaker.spoken).lower()
        # The same agent core handled it -- the tool really ran.
        assert any(
            m["role"] == "user"
            and isinstance(m["content"], list)
            and m["content"][0]["type"] == "tool_result"
            for m in agent.messages
        )


def test_voice_and_text_share_one_conversation() -> None:
    """A typed turn and a spoken turn land in the same history."""
    with tempfile.TemporaryDirectory() as d:
        session, agent, _ = build_voice(
            Path(d), ["spoken answer", "typed answer"], ["what is on my list"]
        )
        session.run()
        agent.send("and anything else?")
        user_turns = [m for m in agent.messages if m["role"] == "user"]
        assert len(user_turns) == 2
        assert user_turns[0]["content"] == "what is on my list"
        assert user_turns[1]["content"] == "and anything else?"


def test_an_empty_transcript_is_handled_kindly() -> None:
    with tempfile.TemporaryDirectory() as d:
        session, agent, speaker = build_voice(Path(d), ["never used"], [""])
        session.run()
        assert speaker.spoken == []
        assert agent.messages == [], "an empty transcript must not reach the model"


def test_pressing_the_key_mid_reply_stops_the_speech() -> None:
    with tempfile.TemporaryDirectory() as d:
        session, _, speaker = build_voice(
            Path(d),
            ["This is a long answer that should get cut off partway through it."],
            ["tell me everything"],
            interrupt_on={1},  # the key is "held" during turn 1
        )
        session.run()
        assert speaker.stopped, "speech should have been stopped"


def test_a_transcription_failure_never_reaches_the_model() -> None:
    from survel.voice.stt import TranscriptionError

    class BrokenEars(ScriptedTranscriber):
        def transcribe(self, audio, *, sample_rate, channels=1):
            raise TranscriptionError("deepgram is down")

    with tempfile.TemporaryDirectory() as d:
        session, agent, _ = build_voice(Path(d), ["unused"], ["anything"])
        session.transcriber = BrokenEars()
        session.run()
        assert agent.messages == []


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
    print(f"\n{'all tier 3 checks passed' if not failures else f'{failures} failed'}")
    sys.exit(1 if failures else 0)
