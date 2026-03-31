from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, TextIO


class EventLogger:
    """Write newline-delimited JSON events to stdout and an optional file."""

    def __init__(self, path: str | None = None, stream: TextIO | None = sys.stdout) -> None:
        self._path = Path(path) if path else None
        self._stream = stream
        self._lock = threading.Lock()
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        record = {"ts": time.time(), "event": event, **fields}
        line = json.dumps(record, sort_keys=True)
        with self._lock:
            if self._stream is not None:
                print(line, file=self._stream, flush=True)
            if self._path:
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        return record

