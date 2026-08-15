"""The ears.

One job: give me audio, get back text. Deepgram is the reference implementation
because it is fast, accurate, and streams -- which is what keeps the gap short
between releasing the key and Survel understanding you.

The seam matters more than the vendor. Swapping transcribers should be one
config line, not a rewrite.
"""

from __future__ import annotations

import os
from typing import Protocol, runtime_checkable

from ..config import Config


class TranscriptionError(RuntimeError):
    """Could not turn audio into text. Recoverable: say so and let them retry."""


@runtime_checkable
class Transcriber(Protocol):
    name: str

    def transcribe(self, audio: bytes, *, sample_rate: int, channels: int = 1) -> str:
        """Take raw 16-bit PCM audio, return what was said."""
        ...


class DeepgramTranscriber(Transcriber):
    name = "deepgram"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = "nova-3",
        language: str = "en",
        smart_format: bool = True,
    ) -> None:
        self.api_key = api_key or os.environ.get("DEEPGRAM_API_KEY")
        if not self.api_key:
            raise TranscriptionError(
                "DEEPGRAM_API_KEY is not set. Put it in your environment or .env "
                "(never in a source file)."
            )
        self.model = model
        self.language = language
        self.smart_format = smart_format

    def transcribe(self, audio: bytes, *, sample_rate: int, channels: int = 1) -> str:
        try:
            from deepgram import DeepgramClient, PrerecordedOptions
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise TranscriptionError(
                "The 'deepgram-sdk' package is not installed. Run: pip install deepgram-sdk"
            ) from exc

        client = DeepgramClient(self.api_key)
        options = PrerecordedOptions(
            model=self.model,
            language=self.language,
            smart_format=self.smart_format,
            encoding="linear16",
            sample_rate=sample_rate,
            channels=channels,
        )
        try:
            response = client.listen.rest.v("1").transcribe_file(
                {"buffer": audio}, options
            )
            alternatives = response.results.channels[0].alternatives
        except Exception as exc:  # network, auth, or an empty result shape
            raise TranscriptionError(f"Deepgram could not transcribe that: {exc}") from exc

        return (alternatives[0].transcript if alternatives else "").strip()


class ScriptedTranscriber(Transcriber):
    """Returns canned transcripts. Lets the voice loop be tested without a mic."""

    name = "scripted"

    def __init__(self, transcripts: list[str] | None = None) -> None:
        self.transcripts = list(transcripts or [])
        self.received: list[int] = []

    def transcribe(self, audio: bytes, *, sample_rate: int, channels: int = 1) -> str:
        self.received.append(len(audio))
        return self.transcripts.pop(0) if self.transcripts else ""


def build_transcriber(cfg: Config) -> Transcriber:
    kind = os.environ.get("SURVEL_STT") or cfg.get("voice.stt", "deepgram")
    if kind == "scripted":
        return ScriptedTranscriber()
    if kind == "deepgram":
        return DeepgramTranscriber(
            model=cfg.get("voice.deepgram_model", "nova-3"),
            language=cfg.get("voice.language", "en"),
        )
    raise TranscriptionError(f"Unknown transcriber {kind!r}")
