import asyncio
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, TextIOWrapper

import pytest

from skyfall.cli import main
from skyfall.telemetry import read_run
from test_routines import app


def test_replay_instant_commands_without_their_arguments(tmp_path, monkeypatch, capsys):
    async def run():
        async with app(tmp_path, monkeypatch) as client:
            await client.ask("type private words")
            client.reply = {"ok": False, "error": "private failure"}
            await client.ask("scroll down")
            return client.session.telemetry.path, client.data("clock.report")

    path, reports = asyncio.run(run())
    events = read_run(path)
    timings = [e for e in events if e["type"] == "timing"]
    assert [e["command"] for e in timings] == ["type", "scroll"]
    assert [e["clocks"]["dispatch"] for e in timings] == [r["disp"] for r in reports]
    assert all(e["clocks"][k] is None for e in timings for k in ("transport", "inference", "line"))
    assert "private" not in path.read_text(encoding="utf-8")
    assert main(["replay", str(path)]) == 0
    output = capsys.readouterr().out
    assert "done: type" in output and "stopped: scroll" in output and "disp" in output


def test_replay_selects_latest_app_session_by_modification_time(tmp_path, capsys):
    old = tmp_path / "z-older.jsonl"
    new = tmp_path / "a-newer.jsonl"
    for path, summary, mtime_ns in (
        (old, "old run", 1_700_000_000_000_000_000),
        (new, "new run", 1_700_000_001_000_000_000),
    ):
        path.write_text(
            json.dumps({"type": "run_done", "t": 1.0, "status": "done", "summary": summary}) + "\n", encoding="utf-8"
        )
        os.utime(path, ns=(mtime_ns, mtime_ns))
    assert main(["replay", str(tmp_path)]) == 0
    assert "new run" in capsys.readouterr().out


def test_replay_ignores_directories_with_jsonl_suffix(tmp_path, capsys):
    (tmp_path / "archive.jsonl").mkdir()
    assert main(["replay", str(tmp_path)]) == 1
    assert "no runs" in capsys.readouterr().out


@pytest.mark.parametrize(
    "encoding, expected",
    [
        ("cp1252", "café " + r"\u4f60\u597d \U0001f600"),
        ("utf-8", "café 你好 😀"),
    ],
)
def test_replay_redirected_output(tmp_path, encoding, expected):
    path = tmp_path / "run.jsonl"
    text = "café 你好 😀"
    events = [
        {"type": "turn_done", "text": f'say "{text}"'},
        {"type": "timing", "turn": 1, "index": 1, "command": f'say "{text}"'},
        {"type": "run_done", "t": 1, "status": "done", "summary": text},
    ]
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    buf = BytesIO()
    with TextIOWrapper(buf, encoding=encoding, write_through=True) as out, redirect_stdout(out):
        assert main(["replay", str(path)]) == 0
        assert out.encoding == encoding and out.errors == "strict"
        output = buf.getvalue().decode(encoding)
    assert output.count(f'say "{expected}"') == 2
    assert f"done: {expected}" in output


def test_replay_error_with_unencodable_path(tmp_path):
    path = tmp_path / "你好.jsonl"
    path.write_bytes(b"invalid\n")
    buf = BytesIO()
    with TextIOWrapper(buf, encoding="cp1252", write_through=True) as err, redirect_stderr(err):
        assert main(["replay", str(path)]) == 1
        message = buf.getvalue().decode("cp1252")
    assert r"\u4f60\u597d.jsonl" in message and "line 1" in message


@pytest.mark.parametrize(
    "record,field",
    [
        ({"type": "turn", "t": 1, "turn": 2}, "frame_seq"),
        ({"type": "run_done", "t": True, "status": "done"}, "t"),
        ({"type": "run_done", "t": 1}, "status"),
        ({"type": "turn_done", "text": 42}, "text"),
        ({"type": "timing", "turn": 1, "index": 1, "command": []}, "command"),
        ({"type": "timing", "turn": 1, "index": 1, "command": "go", "frame_t": float("nan")}, "frame_t"),
        ({"type": "timing", "turn": 1, "index": 1, "command": "go", "frame_t": 10**500}, "frame_t"),
    ],
)
def test_replay_diagnoses_invalid_event_fields(tmp_path, capsys, record, field):
    path = tmp_path / "private.jsonl"
    path.write_text('\n{"type":"session"}\n' + json.dumps(record), encoding="utf-8")
    assert main(["replay", "--summary", str(path)]) == 1
    result = capsys.readouterr()
    assert not result.out and "private" not in result.err
    assert "line 3" in result.err and f"{record['type']}.{field}" in result.err


def test_replay_summary_omits_content_and_counts_only_measured_intervals(tmp_path, capsys):
    path = tmp_path / "private.jsonl"
    events = [
        {"type": "session", "provider": "private"},
        {"type": "turn_done", "text": "private"},
        {"type": "timing", "turn": 1, "index": 1, "command": "private", "frame_t": 0, "dispatched_t": 0.4},
        {"type": "timing", "turn": 1, "index": 2, "command": "private", "frame_t": 1, "dispatched_t": 1.2},
        {"type": "timing", "turn": 1, "index": 3, "command": "private"},
        {"type": "run_done", "status": "private", "summary": "private", "t": 2},
    ]
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    assert main(["replay", "--summary", str(tmp_path)]) == 0
    output = " ".join(capsys.readouterr().out.split())
    assert "private" not in output and "Actions: 3" in output
    assert "total 2 300.0" in output and "transport" not in output


def test_replay_escapes_terminal_controls(tmp_path, capsys):
    path = tmp_path / "control.jsonl"
    path.write_text(json.dumps({"type": "turn_done", "text": "note\x1b[2J"}), encoding="utf-8")
    assert main(["replay", str(path)]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and r"note\x1b[2J" in out
