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


def test_guide_mode_accepts_point_element_draw_and_note(monkeypatch):
    from skyfall.desktop.native import parse_firewall
    from skyfall.elements import parse_table

    as_brain_host(monkeypatch, "windows")
    drawn = []
    s = Session(
        Config(), "ollama:test", "guide me", 1, False, lambda _: None, mode="guide", draw=lambda c, f: drawn.append(c)
    )
    s.screen = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    c = wire.DesktopClient(s, None)
    c.real = False
    c.frames[1] = Frame(b"", 1280, 720, 0, 1, s.screen)
    tbl = {
        "table": "t_1",
        "frame_seq": 1,
        "frame": [1280, 720],
        "elements": [{"n": 1, "role": "AXButton", "title": "Send", "x": 100, "y": 120, "w": 80, "h": 30}],
    }
    c.last_table = tbl
    c.tables["t_1"] = tbl
    for idx, (line, el) in enumerate(
        [
            ('point 200 200 "Click here"', None),
            ('point #1 "Send it"', {"table": "t_1", "n": 1}),
            ('box #1 "Target"', {"table": "t_1", "n": 1}),
            ('note "Remember to check"', None),
        ],
        1,
    ):
        item = {"cmd_id": f"c_{idx}", "line": line, "mode": "guide", "frame_seq": 1}
        if el:
            item["element"] = el
        res = asyncio.run(c.post(item))
        assert res == {"via": "noop"}
    assert [cmd.verb for cmd in drawn] == ["point_at", "el_point", "el_box"]
    assert parse_table(tbl).get(1)["title"] == "Send"
    assert parse_firewall("10,20,30,40", "Notes.exe, 1password", True) == {
        "SKYFALL_NEVER_SHARE": "notes.exe,1password",
        "SKYFALL_REDACT_RECTS": "10,20,30,40",
        "SKYFALL_SCAN_TEXT": "1",
    }
    for bad in (("", "bad/app", False), ("10,20,0,40", "", False), ("10,20,30", "", False)):
        with pytest.raises(ValueError):
            parse_firewall(*bad)


def test_local_speech_error_is_concise_and_ui_privacy_validates(monkeypatch):
    from skyfall.audio.local_speech import LocalSpeechError
    from skyfall.desktop.session import transcribe

    class BrokenSTT:
        async def transcribe(self, pcm, rate):
            raise LocalSpeechError("Missing Whisper model sk-secret-value-1234567890" + "x" * 200)

    with pytest.raises(RuntimeError) as exc:
        asyncio.run(transcribe(BrokenSTT(), b"\x00\x01", 16000))
    msg = str(exc.value)
    assert "sk-secret" not in msg and len(msg) <= 160 and "Missing Whisper model" in msg

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from skyfall.desktop import window
    from skyfall.desktop.overlay import Overlay, ScreenAccessFrame
    from skyfall.commands import parse_line
    from skyfall.elements import parse_table

    monkeypatch.setattr(window, "list_displays", lambda: [DisplayGeometry(1, 0, 0, 1280, 720, 1)])
    app = window.QApplication.instance() or window.QApplication([])
    bar = window.Workspace()
    bar.never_share.setText("bad/path")
    bar.save_privacy()
    assert "expected executable names" in bar.privacy_notice.text()
    bar.never_share.setText("keepassxc")
    bar.redact_rects.setText("10,20,100,40")
    bar.scan_secrets.setChecked(True)
    bar.save_privacy()
    assert bar.privacy_policy() == {
        "SKYFALL_NEVER_SHARE": "keepassxc",
        "SKYFALL_REDACT_RECTS": "10,20,100,40",
        "SKYFALL_SCAN_TEXT": "1",
    }

    overlay = Overlay()
    screen = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    f = Frame(b"", 1280, 720, 0, display=screen)
    tbl = parse_table(
        {
            "table": "t_1",
            "frame_seq": 1,
            "frame": [1280, 720],
            "elements": [{"n": 1, "role": "AXButton", "title": "Go", "x": 100, "y": 100, "w": 60, "h": 28}],
        }
    )
    for line in [
        'box #1 "El" @keepbox keep',
        'point #1 "Click"',
        "stroke 10 10 40 30 70 20",
        "pen 50 50 10 10 15 0",
        "marker 60 80 30 0",
        'card 300 100 "Line 1\\nLine 2"',
    ]:
        overlay.add(parse_line(line, width=1280, height=720, elements=tbl), f, screen)
    assert len(overlay.marks) == 6
    overlay._expire()
    assert len(overlay.marks) == 1 and overlay.marks[0][1].get("id") == "keepbox"
    overlay.add(parse_line("erase @keepbox", width=1280, height=720), f, screen)
    assert not overlay.marks
    overlay.close()

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    access = ScreenAccessFrame()
    assert bool(access.windowFlags() & Qt.WindowType.WindowTransparentForInput)
    assert access.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    access.start(screen, state="drive")
    app.processEvents()
    assert access.isVisible() and access.state == "drive" and access._timer.isActive()
    img = QImage(access.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    access.render(img)
    assert img.pixelColor(access.width() // 2, 1).alpha() > 80
    assert img.pixelColor(access.width() // 2, access.height() // 2).alpha() == 0
    access.set_state("listening")
    assert access.state == "listening"
    access.set_state("paused")
    assert access.state == "paused"
    access.start(screen, state="background", area=(100, 100, 300, 200))
    assert access._area_box is not None and round(access._area_box.width()) == round(
        300 * access.width() / screen.width_pt
    )
    access.stop()
    assert not access.isVisible() and not access._timer.isActive()
    access.close()
    bar.close()
    app.processEvents()


@pytest.mark.parametrize(
    "task,expected",
    [
        ("Open YouTube, please.", "https://www.youtube.com/"),
        (
            "Play the Loo song serbun on YouTube please.",
            "https://www.youtube.com/results?search_query=the+Loo+song+serbun",
        ),
        ("Halo, can you open YouTube?", "https://www.youtube.com/"),
        ("Launch Calculator.", "Calculator"),
        (
            "Hello, could you open You Tube and search for red roses?",
            "https://www.youtube.com/results?search_query=red+roses",
        ),
        (
            "Halo, can you open YouTube and play the Loo song serbun?",
            "https://www.youtube.com/results?search_query=the+Loo+song+serbun",
        ),
    ],
)
def test_windows_launch_without_start_menu(monkeypatch, task, expected):
    from skyfall.providers.fake import FakeProvider
    from skyfall.server import session

    as_brain_host(monkeypatch, "windows")
    _fake_capture(monkeypatch)
    recorder = DryRunBackend()
    monkeypatch.setattr(backend, "live_backend", lambda: recorder)
    calls = []
    model = FakeProvider(script=['say "Which result?"\n'])
    monkeypatch.setattr(session, "get_provider", lambda *_: model)

    async def no_match(url):
        assert url == expected
        return None

    monkeypatch.setattr("skyfall.youtube.resolve", no_match)
    messages = []
    s = approved(messages.append)
    s.voice_monitor = Monitor(s.stop)
    s.task = task

    async def launch(name, stop):
        calls.append(name)
        return 101, "chrome"

    monkeypatch.setattr(wire.native, "launch", launch)
    monkeypatch.setattr(wire.native, "foreground", lambda: (101, Path("chrome.exe")))
    assert asyncio.run(s.run()) == 0, messages
    assert calls == [expected] and not recorder.posted
    assert not model.calls
    if "play" in task.lower():
        assert any("Which song" in line for line in messages)
        assert s.result.status == "asked"


@pytest.mark.parametrize("inherited,selected", [("1", False), ("0", True), ("1", True)])
def test_native_capture_merges_privacy_rules_without_inheriting_secrets(monkeypatch, inherited, selected):
    from skyfall.desktop import native

    monkeypatch.setenv("SKYFALL_NEVER_SHARE", "bank.exe")
    monkeypatch.setenv("SKYFALL_REDACT_RECTS", "-20,0,10,12")
    monkeypatch.setenv("SKYFALL_SCAN_TEXT", inherited)
    monkeypatch.setenv("SKYFALL_OWNER_TOKEN", "do-not-forward")
    rules = native.parse_firewall("0,5,8,9", "Notes", selected)
    env = native.surface_environment(rules)
    assert env["SKYFALL_NEVER_SHARE"] == "bank.exe,notes"
    assert env["SKYFALL_REDACT_RECTS"] == "-20,0,10,12;0,5,8,9"
    assert env["SKYFALL_SCAN_TEXT"] == "1"
    assert "SKYFALL_OWNER_TOKEN" not in env
    assert native.surface_environment(None)["SKYFALL_NEVER_SHARE"] == "bank.exe"


def test_workspace_does_not_hide_invalid_inherited_scan_flags(monkeypatch):
    from skyfall.desktop import native

    monkeypatch.setenv("SKYFALL_SCAN_TEXT", "typo")
    with pytest.raises(ValueError, match="scan"):
        native.surface_environment({"SKYFALL_SCAN_TEXT": "1"})
    with pytest.raises(ValueError, match="Unknown"):
        native.surface_environment({"PYTHONPATH": "unexpected"})
