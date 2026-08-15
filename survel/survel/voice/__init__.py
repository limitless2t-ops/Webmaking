"""Voice: adapters on the edges of the brain, never a second brain."""

from .mic import PushToTalkMic, ScriptedMic, TurnCapture
from .pipeline import SpeechPipeline
from .sentences import SentenceBuffer
from .session import VoiceSession
from .stt import Transcriber, TranscriptionError, build_transcriber
from .tts import Speaker, SpeechError, build_speaker

__all__ = [
    "PushToTalkMic",
    "ScriptedMic",
    "TurnCapture",
    "SpeechPipeline",
    "SentenceBuffer",
    "VoiceSession",
    "Transcriber",
    "TranscriptionError",
    "build_transcriber",
    "Speaker",
    "SpeechError",
    "build_speaker",
]
