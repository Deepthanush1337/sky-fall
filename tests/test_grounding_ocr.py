"""Offline tests for local OCR/AX label grounding, voice withdrawals, and shortcuts."""

from __future__ import annotations

import asyncio
import json
import subprocess
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from brain_host import as_brain_host
from skyfall import instant
from skyfall.commands import Command, parse_line
from skyfall.config import CWD_CONFIG_UNTRUSTED, Config, ConfigError, load_config
from skyfall.elements import parse_table
from skyfall.grounding.ocr import (
    AmbiguousLabelError,
    LabelNotFoundError,
    OcrReader,
    TextBox,
    ax_boxes,
    merge_boxes,
    read_tesseract_tsv,
    recognize_local_ocr,
    resolve_label,
    validate_language,
)
from skyfall.server import Hub
from skyfall.server.session import HEADER
from ws_test_server import APP_OWNER_TOKEN, owner_fields, socket_dir, ws_connection


def _sample_jpeg(size=(400, 240)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, "#162033").save(buf, "JPEG")
    return buf.getvalue()


async def _send(ws, kind, **data):
    await ws.send(json.dumps(dict(type=kind, id="m", session="", ts=0.0, data=data)))


async def _until(ws, kind, **want):
    seen = []
    async with asyncio.timeout(5):
        while True:
            raw = await ws.recv()
            if isinstance(raw, bytes):
                continue
            msg = json.loads(raw)
            seen.append(msg)
            d = msg["data"]
            if msg["type"] == kind and all(d.get(k) == v for k, v in want.items()):
                return msg, seen


def test_validate_language_and_cwd_config_trust(tmp_path, monkeypatch):
    assert validate_language(" eng ") == "eng"
    assert validate_language("eng+fra") == "eng+fra"
    for bad in ("", "-psm 3", "eng fra", "../eng", "eng;rm", "x" * 40):
        with pytest.raises(ValueError):
            validate_language(bad)

    assert "local_ocr" in CWD_CONFIG_UNTRUSTED
    assert "ocr_language" in CWD_CONFIG_UNTRUSTED

    monkeypatch.chdir(tmp_path)
    (tmp_path / "skyfall.toml").write_text('local_ocr = true\nocr_language = "spa"\n', encoding="utf-8")
    cfg = load_config()
    assert cfg.local_ocr is False
    assert cfg.ocr_language == "eng"

    with pytest.raises(ConfigError):
        load_config(overrides={"ocr_language": "bad lang"})


def test_tesseract_tsv_parsing_and_sparse_page_merge():
    tsv = "\n".join(
        [
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
            "5\t1\t1\t1\t1\t1\t20\t30\t60\t22\t94\tSave",
            "5\t1\t1\t1\t1\t2\t85\t30\t40\t22\t92\tAs",
            "5\t1\t2\t1\t1\t1\t12\t15\t20\t10\t12\tnoise",
            "5\t1\t3\t1\t1\t1\t990\t10\t20\t10\t90\toffscreen",
        ]
    )
    boxes = read_tesseract_tsv(tsv, width=400, height=240)
    assert any(b.text == "Save As" and b.x == 20 and b.width == 105 for b in boxes)
    assert not any(b.text == "noise" for b in boxes)
    assert not any(b.text == "offscreen" for b in boxes)

    sparse = [TextBox("Submit", 100, 100, 80, 30, source="tesseract:11")]
    page = [
        TextBox("Submit", 102, 101, 78, 28, source="tesseract:3"),
        TextBox("Cancel", 200, 100, 70, 30, source="tesseract:3"),
    ]
    merged = merge_boxes(sparse, page)
    assert [b.text for b in merged] == ["Submit", "Cancel"]


def test_ocr_reader_cache_ttl_and_clear():
    calls = []
    now = [10.0]

    def fake_ocr(image, lang):
        calls.append((len(image), lang))
        return [TextBox("Continue", 120, 60, 80, 24)]

    reader = OcrReader(fake_ocr, ttl_s=3.5, clock=lambda: now[0])
    img1 = _sample_jpeg()
    img2 = _sample_jpeg((420, 240))

    async def go():
        a = await reader.scan(img1, "eng")
        b = await reader.scan(img1, "eng")
        assert a == b and len(calls) == 1
        now[0] += 4.0
        await reader.scan(img1, "eng")
        assert len(calls) == 2
        reader.clear()
        await reader.scan(img2, "eng")
        assert len(calls) == 3

    asyncio.run(go())


def test_winrt_fallback_when_tesseract_absent(monkeypatch):
    monkeypatch.setattr("skyfall.grounding.ocr.shutil.which", lambda cmd: "powershell" if "powershell" in cmd else None)
    monkeypatch.setattr("skyfall.grounding.ocr.sys.platform", "win32")

    def fake_run(argv, **kwargs):
        assert kwargs.get("shell") is False
        assert Path(kwargs["env"]["SKYFALL_OCR_IMAGE"]).exists()
        assert kwargs["env"]["SKYFALL_OCR_LANG"] == "en-US"
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout=b'[{"text":"Submit","x":40,"y":50,"width":90,"height":24}]',
            stderr=b"",
        )

    monkeypatch.setattr("skyfall.grounding.ocr.subprocess.run", fake_run)
    boxes = recognize_local_ocr(_sample_jpeg(), "eng")
    assert boxes == [TextBox("Submit", 40, 50, 90, 24, source="winrt")]


def test_resolve_label_ax_first_fail_closed_and_parseable():
    table = parse_table(
        {
            "table": "t1",
            "frame_seq": 1,
            "frame": [400, 240],
            "elements": [
                {"n": 1, "role": "AXButton", "title": "Export", "x": 100, "y": 50, "w": 80, "h": 30},
            ],
        }
    )
    ax = ax_boxes(table)
    assert len(ax) == 1

    # Unique AX hit beats duplicate OCR hits.
    lines = resolve_label(
        "export",
        "click",
        ax=ax,
        ocr=[TextBox("Export", 10, 10, 40, 20), TextBox("Export", 300, 200, 40, 20)],
        width=400,
        height=240,
    )
    assert lines == ["click 140 65"]
    assert isinstance(parse_line(lines[0], width=400, height=240), Command)

    # All annotation gestures produce valid lines even without "draw" capability extensions.
    for gesture in ("double", "right", "circle", "mark", "highlight", "point"):
        cmds = resolve_label("Export", gesture, ax=ax, width=400, height=240)
        assert all(isinstance(parse_line(line, width=400, height=240), Command) for line in cmds)

    with pytest.raises(LabelNotFoundError):
        resolve_label("Missing", "click", ax=ax, ocr=[], width=400, height=240)

    with pytest.raises(AmbiguousLabelError):
        resolve_label(
            "Save",
            "click",
            ax=[],
            ocr=[TextBox("Save", 20, 20, 40, 20), TextBox("Save", 200, 180, 40, 20)],
            width=400,
            height=240,
        )


def test_instant_withdrawals_shortcuts_and_ocr_gating():
    assert instant.withdrawn("open Chrome, never mind")
    assert instant.withdrawn("click Submit, scratch that!")
    assert instant.withdrawn("Wait no")
    assert not instant.withdrawn('click "Cancel that"')
    assert not instant.withdrawn("open Chrome")
    assert instant.match("open Safari, never mind") is None

    assert instant.match("scroll to top", platform="macos") == instant.Intent("press", keys=("cmd", "up"))
    assert instant.match("scroll to top", platform="windows") == instant.Intent("press", keys=("control", "home"))
    assert instant.match("scroll to bottom", platform="windows") == instant.Intent("press", keys=("control", "end"))
    assert instant.match("select all", platform="windows") == instant.Intent("press", keys=("control", "a"))
    assert instant.match("make bold", platform="windows") == instant.Intent("press", keys=("control", "b"))
    assert instant.match("make italic", platform="windows") == instant.Intent("press", keys=("control", "i"))
    assert instant.match("underline that", platform="windows") == instant.Intent("press", keys=("control", "u"))
    assert instant.match("clear marks") == instant.Intent("clear")
    assert instant.match("reopen closed tab", platform="windows", app="chrome") == instant.Intent(
        "press", keys=("control", "shift", "t")
    )
    assert instant.match("reopen closed tab", platform="windows", app="notepad") is None

    # Default ocr=False preserves existing model-bound behavior.
    assert instant.match("click the Send button") is None
    assert instant.match('click "Submit"', ocr=True) == instant.Intent("locate", text="Submit", button="click")
    assert instant.match("circle Export", ocr=True) == instant.Intent("locate", text="Export", button="circle")
    assert instant.match("mark Settings", ocr=True) == instant.Intent("locate", text="Settings", button="mark")
    assert instant.match('find "Search" then type "cats"', ocr=True) == instant.Intent(
        "locate_type", text="Search", value="cats"
    )


def test_session_withdrawn_and_ocr_run_instant_fail_closed_and_gated(monkeypatch):
    as_brain_host(monkeypatch, "windows")
    monkeypatch.setattr("skyfall.server.session.get_provider", lambda *a, **kw: pytest.fail("model called"))

    async def go():
        cfg = Config(local_ocr=True, provider="openai:gpt-6-luna", decider="openai:gpt-6-luna", stt="fake:search")
        hub = Hub(cfg, owner_token=APP_OWNER_TOKEN)
        with socket_dir() as tmp:
            async with ws_connection(hub.websocket, tmp + "/ws") as ws:
                await _send(
                    ws,
                    "session.create",
                    mode="dry-run",
                    modes=["dry-run", "guide", "drive"],
                    drive_consent=True,
                    **owner_fields(),
                    displays=[dict(id=1, width_pt=400, height_pt=240, scale=1, origin=[0, 0])],
                )
                await _until(ws, "computer.label.updated", label="Listening")
                await ws.send(HEADER.pack(1, 1.0, 1) + _sample_jpeg())
                await _send(ws, "media.frame.meta", seq=1, display=1)
                s = next(iter(hub.sessions))
                await s.ring.wait_first()

                # Withdrawal cancels before any task starts or model is built.
                await _send(ws, "input.text.append", text="click Submit, never mind")
                err, _ = await _until(ws, "error", code="withdrawn")
                assert "withdrawn" in err["data"]["message"].lower()

                with patch(
                    "skyfall.grounding.ocr.recognize_local_ocr",
                    return_value=[
                        TextBox("Export", 80, 40, 80, 30),
                        TextBox("Dup", 10, 10, 20, 15),
                        TextBox("Dup", 200, 10, 20, 15),
                    ],
                ):
                    await _send(ws, "input.text.append", text='click "Export"')
                    cmd_evt, _ = await _until(ws, "computer.commands")
                    assert cmd_evt["data"]["cmds"][0]["line"] == "click 120 55"
                    await _send(
                        ws,
                        "computer.command.results",
                        results=[dict(cmd_id=cmd_evt["data"]["cmds"][0]["cmd_id"], at=1, ok=True)],
                    )
                    await _until(ws, "computer.label.updated", label="Listening")

                    # Ambiguous label fails closed.
                    await _send(ws, "input.text.append", text='click "Dup"')
                    err_dup, _ = await _until(ws, "error", code="instant")
                    assert "multiple" in err_dup["data"]["message"].lower()
                    await _until(ws, "task.updated", state="stopped")

                    # Guide mode still refuses OCR-resolved clicks, while allowing OCR marks.
                    s.mode = "guide"
                    await _send(ws, "input.text.append", text='click "Export"')
                    err_guide, _ = await _until(ws, "error", code="instant")
                    assert "guide" in err_guide["data"]["message"].lower()
                    await _until(ws, "task.updated", state="stopped")

                    await _send(ws, "input.text.append", text='mark "Export"')
                    mark_evt, _ = await _until(ws, "computer.commands")
                    assert mark_evt["data"]["cmds"][0]["line"].startswith("circle 120 55")
                    for c in mark_evt["data"]["cmds"]:
                        await _send(
                            ws,
                            "computer.command.results",
                            results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                        )
                    point_evt, _ = await _until(ws, "computer.commands")
                    assert point_evt["data"]["cmds"][0]["line"] == 'point 120 55 "Export"'
                    for c in point_evt["data"]["cmds"]:
                        await _send(
                            ws,
                            "computer.command.results",
                            results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)],
                        )
                    await _until(ws, "computer.label.updated", label="Listening")

                    # Chained local OCR locate + type runs in dry-run without calling a model.
                    s.mode = "dry-run"
                    await _send(ws, "input.text.append", text='find "Export" then type "hello"')
                    click_evt, _ = await _until(ws, "computer.commands")
                    assert click_evt["data"]["cmds"][0]["line"] == "click 120 55"
                    await _send(
                        ws,
                        "computer.command.results",
                        results=[dict(cmd_id=click_evt["data"]["cmds"][0]["cmd_id"], at=1, ok=True)],
                    )
                    type_evt, _ = await _until(ws, "computer.commands")
                    assert type_evt["data"]["cmds"][0]["line"] == 'type "hello"'
                    await _send(
                        ws,
                        "computer.command.results",
                        results=[dict(cmd_id=type_evt["data"]["cmds"][0]["cmd_id"], at=1, ok=True)],
                    )
                    await _until(ws, "computer.label.updated", label="Listening")

    asyncio.run(go())
