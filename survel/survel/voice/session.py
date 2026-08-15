"""The voice loop.

This wraps the brain. It does not reimplement it. Input arrives as transcribed
speech instead of typed text, and output gets spoken as well as printed --
that is the entire difference. A spoken turn goes through the same
``Agent.send`` a typed turn does, which means every tool, every memory, and
every safety rail applies identically.

If adding voice ever tempts you to fork the agent logic, you have taken a
wrong turn.
"""

from __future__ import annotations

import threading
import time

from ..agent import Agent
from .mic import TurnCapture
from .pipeline import SpeechPipeline
from .stt import Transcriber, TranscriptionError
from .tts import Speaker


class VoiceSession:
    def __init__(
        self,
        agent: Agent,
        mic: TurnCapture,
        transcriber: Transcriber,
        speaker: Speaker,
        *,
        show_transcript: bool = True,
    ) -> None:
        self.agent = agent
        self.mic = mic
        self.transcriber = transcriber
        self.speaker = speaker
        # Print what it *thought* you said next to its reply. When it answers
        # the wrong question you need to see whether the ears or the brain was
        # at fault. Keep this on while building.
        self.show_transcript = show_transcript

    def run(self) -> int:
        while True:
            audio = self.mic.wait_for_turn()
            if audio is None:
                print("bye.")
                return 0
            if not audio:
                print("  (heard nothing -- try again)\n")
                continue
            self.take_turn(audio)

    def take_turn(self, audio: bytes) -> str:
        """One spoken turn: transcribe, think, speak. Returns the reply text."""
        # Say something the instant the key is released, so silence never
        # reads as "it broke".
        print("  ...", flush=True)

        try:
            transcript = self.transcriber.transcribe(
                audio, sample_rate=self.mic.sample_rate
            )
        except TranscriptionError as exc:
            print(f"  (I couldn't make that out: {exc})\n")
            return ""

        if not transcript.strip():
            print("  (that came through empty -- say again?)\n")
            return ""

        if self.show_transcript:
            print(f'  heard: "{transcript}"', flush=True)

        pipeline = SpeechPipeline(self.speaker)
        pipeline.start()
        watcher = self._watch_for_interruption(pipeline)

        try:
            reply = self.agent.send(
                transcript,
                on_text=pipeline.feed,
                on_event=lambda event: self._on_event(event),
            )
            pipeline.finish(timeout=120)
        finally:
            watcher.set()

        if pipeline.interrupted:
            print("  (stopped -- go ahead)\n")
        elif pipeline.errors:
            # Speech failed; the text path is still the source of truth.
            print(f"  (couldn't speak that: {pipeline.errors[0]})")
            print(f"  {reply}\n")
        else:
            print()
        return reply

    # -- interruption ----------------------------------------------------

    def _watch_for_interruption(self, pipeline: SpeechPipeline) -> threading.Event:
        """Stop talking the moment the owner starts a new turn."""
        stop = threading.Event()

        def watch() -> None:
            while not stop.is_set():
                if self.mic.pressed_since():
                    pipeline.interrupt()
                    return
                time.sleep(0.05)

        threading.Thread(target=watch, daemon=True).start()
        return stop

    @staticmethod
    def _on_event(event: str) -> None:
        if event.startswith("running:"):
            print(f"  [{event.split(':', 1)[1]}]", flush=True)
