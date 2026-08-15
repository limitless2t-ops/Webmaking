"""Capturing a spoken turn.

Push-to-talk: hold a key, speak, release. You never have to guess when someone
started or finished talking, which removes a whole class of "is it listening?"
bugs. Keep this until everything else is solid.

While Survel is speaking it is not capturing -- push-to-talk sidesteps the
"assistant answers its own voice" problem entirely. Remember that before ever
moving to an open mic.
"""

from __future__ import annotations

import queue
import sys
import threading
from typing import Protocol, runtime_checkable

SAMPLE_RATE = 16_000
CHANNELS = 1


class AudioError(RuntimeError):
    """No microphone, or capture failed."""


@runtime_checkable
class TurnCapture(Protocol):
    """Something that can produce one spoken turn's worth of audio."""

    sample_rate: int

    def wait_for_turn(self) -> bytes | None:
        """Block until a turn is captured. Return None when the owner quits."""
        ...

    def pressed_since(self) -> bool:
        """True if the talk key was pressed since the last check.

        This is how interruption works: while Survel is speaking, the session
        polls this, and a press means "stop talking and listen to me".
        """
        ...


class PushToTalkMic(TurnCapture):
    """Hold a key to record. Falls back to Enter-to-toggle without pynput."""

    def __init__(self, *, key: str = "space", sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self.key_name = key
        self._pressed = threading.Event()
        self._quit = threading.Event()
        self._listener = None
        self._start_key_listener()

    # -- key handling ----------------------------------------------------

    def _start_key_listener(self) -> None:
        try:
            from pynput import keyboard
        except ImportError:
            self._listener = None
            return

        target = getattr(keyboard.Key, self.key_name, None)

        def on_press(key):
            if key == target:
                self._pressed.set()
            elif key == keyboard.Key.esc:
                self._quit.set()

        def on_release(key):
            if key == target:
                self._pressed.clear()

        self._listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._listener.daemon = True
        self._listener.start()

    @property
    def has_key_listener(self) -> bool:
        return self._listener is not None

    def pressed_since(self) -> bool:
        return self._pressed.is_set()

    # -- capture ---------------------------------------------------------

    def wait_for_turn(self) -> bytes | None:
        if self._quit.is_set():
            return None
        if self._listener is None:
            return self._enter_toggle_turn()
        return self._hold_key_turn()

    def _hold_key_turn(self) -> bytes | None:
        print(f"  (hold {self.key_name} and speak; esc to quit)", flush=True)
        while not self._pressed.is_set():
            if self._quit.is_set():
                return None
            threading.Event().wait(0.02)
        print("  \U0001f3a4 listening...", flush=True)
        audio = self._record(while_held=True)
        print("  ⏹  got it.", flush=True)
        return audio

    def _enter_toggle_turn(self) -> bytes | None:
        """No pynput available: Enter starts, Enter stops.

        Less elegant than holding a key, but it keeps the property that
        matters -- Survel is never guessing when you began or finished.
        """
        try:
            line = input("  (Enter to start speaking, or 'q' to quit) ")
        except (EOFError, KeyboardInterrupt):
            return None
        if line.strip().lower() in {"q", "quit", "exit"}:
            return None

        print("  \U0001f3a4 listening -- press Enter when done.", flush=True)
        stop = threading.Event()

        def wait_for_enter() -> None:
            try:
                sys.stdin.readline()
            except Exception:
                pass
            stop.set()

        threading.Thread(target=wait_for_enter, daemon=True).start()
        audio = self._record(stop_event=stop)
        print("  ⏹  got it.", flush=True)
        return audio

    def _record(
        self, *, while_held: bool = False, stop_event: threading.Event | None = None
    ) -> bytes:
        try:
            import sounddevice as sd
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise AudioError(
                "The 'sounddevice' package is not installed. Run: pip install sounddevice"
            ) from exc

        frames: queue.Queue = queue.Queue()

        def callback(indata, _frames, _time, status):
            if status:  # overflow etc -- keep going, note it once
                pass
            frames.put(bytes(indata))

        try:
            with sd.RawInputStream(
                samplerate=self.sample_rate,
                channels=CHANNELS,
                dtype="int16",
                callback=callback,
            ):
                while True:
                    if while_held and not self._pressed.is_set():
                        break
                    if stop_event is not None and stop_event.is_set():
                        break
                    threading.Event().wait(0.01)
        except Exception as exc:
            raise AudioError(f"Could not record audio: {exc}") from exc

        chunks: list[bytes] = []
        while not frames.empty():
            chunks.append(frames.get())
        return b"".join(chunks)


class ScriptedMic(TurnCapture):
    """Hands back canned audio. Lets the voice loop be tested without a mic."""

    sample_rate = SAMPLE_RATE

    def __init__(self, turns: int = 1, *, interrupt_on: set[int] | None = None) -> None:
        self.remaining = turns
        self.interrupt_on = interrupt_on or set()
        self.turn_index = 0

    def wait_for_turn(self) -> bytes | None:
        if self.remaining <= 0:
            return None
        self.remaining -= 1
        self.turn_index += 1
        return b"\x00\x01" * 800  # a plausible little buffer

    def pressed_since(self) -> bool:
        return self.turn_index in self.interrupt_on
