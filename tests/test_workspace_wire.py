"""No desktop access. Windows hardware smoke is separate in scripts/windows_fixture.py."""

import asyncio
from types import SimpleNamespace
from pathlib import Path

import pytest
from brain_host import as_brain_host

from skyfall.desktop import wire
from skyfall.desktop.session import Session
from skyfall.config import Config
from skyfall.types import DisplayGeometry, Frame
from skyfall.server import owner_proof, OWNER_APP_ROLE, OWNER_BRAIN_ROLE
from skyfall.act.quartz import DryRunBackend
from skyfall.act import backend
from test_handsfree import Monitor, approved
from test_voice_local import _fake_capture


def test_proof_requires_peer_role_and_fresh_nonce():
    token = "a" * 64
    nonce = "b" * 64

    def check(role, n):
        return wire.proof_ok(token, nonce, {"owner_proof": owner_proof(token, role, n)})

    assert check(OWNER_BRAIN_ROLE, nonce)
    assert not check(OWNER_APP_ROLE, nonce)
    assert not check(OWNER_BRAIN_ROLE, "c" * 64)
    assert not wire.proof_ok(token, nonce, {})


@pytest.mark.parametrize("case", ["success", "wrong-window", "busy-document", "unchanged", "chrome", "not-found"])
def test_local_app_requests_need_evidence(monkeypatch, case):
    as_brain_host(monkeypatch, "windows")
    _fake_capture(monkeypatch)
    recorder = DryRunBackend()
    monkeypatch.setattr(backend, "live_backend", lambda: recorder)
    s = approved()
    s.voice_monitor = Monitor(s.stop)
    s.task = "Open Chrome" if case in ("chrome", "not-found") else "Open Notepad and type Hello."

    async def launch(name, stop):
        if case == "not-found":
            raise RuntimeError("app not found")
        return 101, name

    monkeypatch.setattr(wire.native, "launch", launch)
    monkeypatch.setattr(
        wire.native, "foreground", lambda: (102 if case == "wrong-window" else 101, Path("notepad.exe"))
    )
    monkeypatch.setattr(
        wire.native,
        "editor_text",
        lambda _: (
            "existing"
            if case == "busy-document"
            else "".join(e.text for e in recorder.posted if e.kind == "unicode")
            if case == "success"
            else ""
        ),
    )
    code = asyncio.run(s.run())
    assert (code == 0) == (case in ("success", "chrome"))
    assert (s.result.status == "done") == (code == 0)
    assert "".join(e.text for e in recorder.posted if e.kind == "unicode") == (
        "Hello" if case in ("success", "unchanged") else ""
    )


@pytest.mark.parametrize("choice,refocus,allowed", [(False, True, False), (True, False, False), (True, True, True)])
def test_approval_binds_the_exact_foreground_window(monkeypatch, choice, refocus, allowed):
    async def confirm(_):
        return choice

    s = approved()
    s.prompt = confirm
    c = wire.DesktopClient(s, None)
    c.real = True
    original = (321 << 32) | 123
    front = SimpleNamespace(front_pid=lambda: original)
    monkeypatch.setattr(wire, "WindowsFrontApp", lambda: front)

    def restore(app, token):
        assert token == original and app is front
        return refocus

    monkeypatch.setattr(wire, "bring_to_front", restore)
    assert asyncio.run(c.confirm({"summary": "A protected step"})) == allowed


def test_no_blind_background_or_drive():
    with pytest.raises(ValueError):
        Session(Config(), "ollama:q", "Do", 1, True, print, mode="background")
    with pytest.raises(ValueError):
        Session(Config(), "ollama:q", "Do", 1, False, print, mode="drive")


def test_overlay_geometry_and_expiry(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from skyfall.desktop.overlay import Approval, Overlay, project, QApplication, Qt, Pill
    from skyfall.commands import parse_line

    app = QApplication.instance() or QApplication([])
    screen = DisplayGeometry(1, -1600, 0, 1600, 1200, 1)
    f = Frame(b"", 800, 600, 0, display=DisplayGeometry(1, -1500, 20, 800, 600, 1))
    a = project({"x": 100, "y": 80, "r": 20}, f, (screen.x, screen.y), 2)
    assert a == {"x": 100, "y": 50, "r": 10}
    overlay = Overlay()
    assert overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    screen.x = 0
    f.display = screen
    for line in [
        "box 2 4 100 45",
        "circle 60 80 20",
        "step 1 50 10",
        "arrow 30 20 90 75",
        'label 40 2 "Hello"',
        'answer "**Try** this"',
    ]:
        overlay.add(parse_line(line, width=800, height=600), f, screen)
    app.processEvents()
    assert len(overlay.marks) == 6
    overlay.grab()
    overlay.close()
    pill = Pill()
    request = Approval("Example")
    pill.show_request(request)
    request.expires = 0
    pill.tick()
    assert request.ready.is_set() and not request.allow
    pill.close()


def test_secret_bound_to_endpoint():
    from skyfall.desktop.store import key_name

    a = Config()
    b = Config()
    b.base_urls = dict(b.base_urls, example="https://other.test")
    assert key_name(a, "example") != key_name(b, "example")
