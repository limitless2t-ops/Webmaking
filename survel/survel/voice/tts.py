"""The mouth.

One job: give me text, play it aloud. ElevenLabs is the reference because its
voices are natural enough that Survel feels like a presence rather than a robot
reading, and because it streams -- so playback starts before the whole sentence
is synthesised.

Which voice to use lives in config, not in code. Change it without touching
this file.
"""

from __future__ import annotations

import os
import threading
from typing import Protocol, runtime_checkable

from ..config import Config


class SpeechError(RuntimeError):
    """Could not speak. Recoverable: fall back to printing."""


@runtime_checkable
class Speaker(Protocol):
    name: str

    def say(self, text: str) -> None:
        """Speak one sentence, blocking until it has been played."""
        ...

    def stop(self) -> None:
        """Stop immediately. Called when the owner starts talking over it."""
        ...


class ElevenLabsSpeaker(Speaker):
    name = "elevenlabs"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        voice_id: str = "",
        model: str = "eleven_turbo_v2_5",
    ) -> None:
        self.api_key = api_key or os.environ.get("ELEVENLABS_API_KEY")
        if not self.api_key:
            raise SpeechError(
                "ELEVENLABS_API_KEY is not set. Put it in your environment or .env."
            )
        if not voice_id:
            raise SpeechError(
                "No ElevenLabs voice is configured. Set voice.elevenlabs_voice_id in "
                "config.toml -- pick one from https://elevenlabs.io/app/voice-library"
            )
        self.voice_id = voice_id
        self.model = model
        self._stop = threading.Event()
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from elevenlabs.client import ElevenLabs
            except ImportError as exc:  # pragma: no cover - depends on environment
                raise SpeechError(
                    "The 'elevenlabs' package is not installed. Run: pip install elevenlabs"
                ) from exc
            self._client = ElevenLabs(api_key=self.api_key)
        return self._client

    def say(self, text: str) -> None:
        if not text.strip():
            return
        self._stop.clear()
        client = self._get_client()
        try:
            from elevenlabs import play, stream
        except ImportError as exc:  # pragma: no cover
            raise SpeechError("The 'elevenlabs' package is not installed.") from exc

        try:
            audio = client.text_to_speech.stream(
                text=text,
                voice_id=self.voice_id,
                model_id=self.model,
                output_format="mp3_44100_128",
            )
            # Stop between chunks rather than mid-chunk, so an interruption
            # cuts off cleanly instead of clipping a syllable.
            stream(self._interruptible(audio))
        except SpeechError:
            raise
        except Exception as exc:
            raise SpeechError(f"ElevenLabs could not speak that: {exc}") from exc

    def _interruptible(self, chunks):
        for chunk in chunks:
            if self._stop.is_set():
                return
            yield chunk

    def stop(self) -> None:
        self._stop.set()


class PrintSpeaker(Speaker):
    """Writes what it would have said. The fallback when audio misbehaves.

    Also what the tests use, so the voice loop is verifiable without a
    soundcard.
    """

    name = "print"

    def __init__(self, prefix: str = "  \U0001f50a ") -> None:
        self.prefix = prefix
        self.spoken: list[str] = []
        self.stopped = False

    def say(self, text: str) -> None:
        if self.stopped or not text.strip():
            return
        self.spoken.append(text)
        print(f"{self.prefix}{text}", flush=True)

    def stop(self) -> None:
        self.stopped = True


def build_speaker(cfg: Config) -> Speaker:
    kind = os.environ.get("SURVEL_TTS") or cfg.get("voice.tts", "elevenlabs")
    if kind in ("print", "none"):
        return PrintSpeaker()
    if kind == "elevenlabs":
        return ElevenLabsSpeaker(
            voice_id=cfg.get("voice.elevenlabs_voice_id", ""),
            model=cfg.get("voice.elevenlabs_model", "eleven_turbo_v2_5"),
        )
    raise SpeechError(f"Unknown speaker {kind!r}")
