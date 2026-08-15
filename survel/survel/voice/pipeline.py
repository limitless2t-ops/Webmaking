"""Speaking while still thinking.

The brain streams text; this hands complete sentences to the speaker on a
background thread, so the first sentence is already being said while the rest
is still being written. It is also where interruption lives: the owner starting
a new turn must stop the speech immediately, not at the end of the paragraph.
"""

from __future__ import annotations

import queue
import threading

from .sentences import SentenceBuffer
from .tts import Speaker

_DONE = object()


class SpeechPipeline:
    """Feed it streamed text; it speaks whole sentences as they complete."""

    def __init__(self, speaker: Speaker) -> None:
        self.speaker = speaker
        self._buffer = SentenceBuffer()
        self._queue: queue.Queue = queue.Queue()
        self._interrupted = threading.Event()
        self._worker: threading.Thread | None = None
        self.errors: list[Exception] = []

    # -- lifecycle -------------------------------------------------------

    def start(self) -> None:
        self._buffer = SentenceBuffer()
        self._interrupted.clear()
        self.errors.clear()
        self._queue = queue.Queue()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def feed(self, chunk: str) -> None:
        """Called for each streamed chunk of the reply."""
        if self._interrupted.is_set():
            return
        for sentence in self._buffer.feed(chunk):
            self._queue.put(sentence)

    def finish(self, timeout: float | None = None) -> None:
        """Flush the tail and wait for everything queued to be spoken."""
        if not self._interrupted.is_set():
            tail = self._buffer.flush()
            if tail:
                self._queue.put(tail)
        self._queue.put(_DONE)
        if self._worker:
            self._worker.join(timeout)

    def interrupt(self) -> None:
        """The owner started talking. Stop mid-sentence and drop the rest."""
        self._interrupted.set()
        self.speaker.stop()
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        self._queue.put(_DONE)

    @property
    def interrupted(self) -> bool:
        return self._interrupted.is_set()

    # -- worker ----------------------------------------------------------

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _DONE:
                return
            if self._interrupted.is_set():
                continue
            try:
                self.speaker.say(str(item))
            except Exception as exc:
                # A speech failure must not take the conversation down. Record
                # it; the session falls back to printing.
                self.errors.append(exc)
