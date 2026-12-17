"""Local-only JSONL log of timings and events. Nothing ever leaves the machine.

One file per session under `runs/`. Each line is a JSON object with `t`
(session seconds), `type` and fields. Frames are not stored, only their
sizes and timestamps. Typed text is stored, so treat runs/ as private.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from codecs import BOM_UTF8
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .clock import ActionTiming, SessionClock


class Telemetry:
    def __init__(self, runs_dir: str | Path, clock: SessionClock, session_id: str | None = None, enabled: bool = True):
        self.clock = clock
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.enabled = enabled
        self.path: Path | None = None
        self._fh = None
        if enabled:
            d = Path(runs_dir)
            # Typed text lands here: a new runs dir and every log are owner-only.
            # An existing dir keeps the mode its owner gave it.
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.path = d / f"{self.session_id}.jsonl"
            fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            self._fh = os.fdopen(fd, "a", encoding="utf-8")

    def event(self, type_: str, **fields: Any) -> None:
        if not self._fh:
            return
        rec = {"t": round(self.clock.now(), 4), "type": type_, **fields}
        self._fh.write(json.dumps(rec, default=str) + "\n")
        self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None


class RunRecordError(ValueError):
    def __init__(self, line: int, message: str, *, unterminated: bool = False) -> None:
        super().__init__(f"line {line}: {message}")
        self.unterminated = unterminated


_TIMESTAMPS = tuple(key for key in ActionTiming.__dataclass_fields__ if key.endswith("_t"))


def _check_record(record: dict, line: int) -> None:
    """Validate fields used by replay. Leave unknown event types and extra fields alone."""
    kind = record["type"]

    def require(key: str, expected: type) -> None:
        if type(record.get(key)) is not expected:
            raise RunRecordError(line, f"missing or invalid {kind}.{key}")

    def timestamp(key: str) -> None:
        value = record.get(key)
        # Leave room for differences and conversion to milliseconds. This also
        # rejects NaN, infinities, booleans and integers too large for floats.
        if type(value) not in (int, float) or not -1e300 < value < 1e300:
            raise RunRecordError(line, f"missing or invalid {kind}.{key}")

    if kind in ("turn", "run_done"):
        timestamp("t")
    if kind == "turn":
        require("turn", int)
        require("frame_seq", int)
    elif kind == "turn_done" and record.get("text") is not None:
        require("text", str)
    elif kind == "run_done":
        require("status", str)
    elif kind == "timing":
        require("turn", int)
        require("index", int)
        require("command", str)
        for key in _TIMESTAMPS:
            if record.get(key) is not None:
                timestamp(key)


def iter_run(path: str | Path) -> Iterator[dict[str, Any]]:
    """Read events in order, identifying a possibly interrupted final write."""
    path = Path(path)
    if path.exists() and not path.is_file():
        # A device such as /dev/zero, or a FIFO: reading it never ends, so it
        # is not a run log. Reported like any other unreadable record.
        raise RunRecordError(0, "not a regular file")
    with path.open("rb") as fh:
        for lineno, row in enumerate(fh, 1):
            # Windows PowerShell may prepend a BOM to the file, never to each record.
            if lineno == 1:
                row = row.removeprefix(BOM_UTF8)
            if not row.strip():
                continue
            unterminated = not row.endswith(b"\n")
            # Decode each record separately so a partial UTF-8 sequence at EOF
            # does not prevent earlier records from being read.
            try:
                line = row.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise RunRecordError(
                    lineno,
                    "invalid UTF-8",
                    unterminated=unterminated and exc.reason == "unexpected end of data",
                ) from None
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                raise RunRecordError(lineno, "invalid JSON record", unterminated=unterminated) from None
            except (ValueError, RecursionError):
                raise RunRecordError(lineno, "JSON record exceeds parser limits") from None
            if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                raise RunRecordError(lineno, "expected an event object with a string type")
            _check_record(record, lineno)
            yield record


def read_run(path: str | Path) -> list[dict[str, Any]]:
    return list(iter_run(path))
