"""Turning a stream of text chunks into speakable sentences.

This little class is what makes voice feel responsive instead of laggy. The
brain streams text a few characters at a time; a speech synthesiser wants whole
sentences. Buffer until a sentence closes, hand that off to be spoken, and keep
collecting -- so Survel starts talking while it is still writing the rest.

Latency is the whole experience, and this is where most of it is won or lost.
"""

from __future__ import annotations

import re

# Don't break after these -- "Dr. Smith" and "e.g. this" are not sentence ends.
ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st",
    "e.g", "i.e", "etc", "vs", "approx", "no", "fig",
}

_BOUNDARY = re.compile(r"([.!?])(\s|$)")


class SentenceBuffer:
    """Accumulates streamed text and releases complete sentences."""

    def __init__(self, *, min_chars: int = 12) -> None:
        # Below this, a "sentence" is usually a fragment like "Ok." -- speaking
        # those alone sounds clipped, so let them ride along with the next one.
        self.min_chars = min_chars
        self._buffer = ""

    def feed(self, chunk: str) -> list[str]:
        """Add streamed text; return any sentences that are now complete."""
        self._buffer += chunk
        out: list[str] = []

        while True:
            sentence = self._take_sentence()
            if sentence is None:
                break
            out.append(sentence)
        return out

    def flush(self) -> str:
        """Return whatever is left. Call this when the stream ends."""
        rest, self._buffer = self._buffer.strip(), ""
        return rest

    # -- internals -------------------------------------------------------

    def _take_sentence(self) -> str | None:
        # A newline is always a safe place to break.
        newline = self._buffer.find("\n")
        if newline != -1:
            candidate = self._buffer[:newline].strip()
            if len(candidate) >= self.min_chars:
                self._buffer = self._buffer[newline + 1 :]
                return candidate

        for match in _BOUNDARY.finditer(self._buffer):
            end = match.end(1)
            candidate = self._buffer[:end].strip()
            if len(candidate) < self.min_chars:
                continue
            if self._ends_in_abbreviation(candidate):
                continue
            if self._is_decimal_point(end):
                continue
            self._buffer = self._buffer[match.end() :]
            return candidate
        return None

    @staticmethod
    def _ends_in_abbreviation(candidate: str) -> bool:
        tail = candidate[:-1].split()[-1].lower() if candidate[:-1].split() else ""
        return tail.strip(".") in ABBREVIATIONS or tail in ABBREVIATIONS

    def _is_decimal_point(self, index: int) -> bool:
        """True for the dot in '3.5' -- digit before, digit after."""
        before = self._buffer[index - 2] if index >= 2 else ""
        after = self._buffer[index] if index < len(self._buffer) else ""
        return before.isdigit() and after.isdigit()
