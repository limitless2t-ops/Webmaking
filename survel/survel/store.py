"""Small durable JSON stores.

Everything Survel keeps -- reminders, memories, the heartbeat schedule, the
notice inbox -- lives in a plain JSON file you can open, read, correct, and
delete by hand. Memory you cannot inspect is memory you cannot trust, and the
same goes for a schedule that decides when to interrupt you.

Writes are atomic: write a temp file next to the target, then rename. A crash
mid-write leaves the previous good file, never a truncated one.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any


class JsonStore:
    """A list-of-records JSON file with atomic writes."""

    def __init__(self, path: Path, *, default: Any = None) -> None:
        self.path = Path(path)
        self._default = default if default is not None else []
        self._lock = threading.RLock()

    def read(self) -> Any:
        with self._lock:
            if not self.path.is_file():
                return json.loads(json.dumps(self._default))  # fresh copy
            try:
                with self.path.open("r", encoding="utf-8") as fh:
                    return json.load(fh)
            except json.JSONDecodeError:
                # A hand-edit went wrong. Don't destroy it -- move it aside so
                # the user can recover it, and carry on with a clean slate.
                broken = self.path.with_suffix(self.path.suffix + ".broken")
                self.path.replace(broken)
                return json.loads(json.dumps(self._default))

    def write(self, data: Any) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
                    fh.write("\n")
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

    def update(self, fn) -> Any:
        """Read, transform, write -- under one lock."""
        with self._lock:
            data = self.read()
            result = fn(data)
            self.write(data)
            return result
