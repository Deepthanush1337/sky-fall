"""Headless Windows workspace and shared CLI regressions. No real input, capture or network."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from skyfall import cli
from skyfall.capture import backends, displays
from skyfall.config import Config, ConfigError, load_config
from skyfall.desktop.session import DEMO, Session, dictate
from skyfall.types import DisplayGeometry


@pytest.mark.parametrize(
    "key,value",
    [
        ("fps", 0),
        ("risk_threshold", float("nan")),
        ("max_seconds", float("inf")),
        ("max_edge", 0),
        ("display", -1),
        ("risk_threshold", 1.1),
        ("jpeg_quality", 101),
    ],
)
def test_invalid_config_rejected_before_capture(key, value):
    with pytest.raises(ConfigError, match=key):
        load_config(overrides={key: value})


def test_unicode_batches_respect_utf16_limits_and_crlf():
    from skyfall.act.events import HeldState, plan_events

    text = "a" * 19 + "\r\n" + "\U0001f30c" * 21
    cmd = SimpleNamespace(verb="type", args={"text": text})
    parts = [e.text for e in plan_events(cmd, None, HeldState())]
    assert "".join(parts) == text
    assert all(len(p.encode("utf-16-le")) <= 40 and not p.endswith("\r") for p in parts)


def test_bad_boolean_does_not_turn_off_confirmations(monkeypatch):
    monkeypatch.setenv("SKYFALL_CONFIRMATIONS", "treu")
    with pytest.raises(ConfigError, match="SKYFALL_CONFIRMATIONS"):
        load_config()


def test_demo_uses_real_engine_without_accessing_desktop(monkeypatch, tmp_path):
    monkeypatch.setattr(displays, "pick_display", lambda index: pytest.fail("captured a display"))
    monkeypatch.setattr(backends, "make_backend", lambda *args: pytest.fail("started capture"))
    events = []
    session = Session(Config(data_dir=str(tmp_path), runs_dir=str(tmp_path)), DEMO, "", 1, False, events.append)
    assert asyncio.run(session.run()) == 0
    assert session.result.status == "done"
    assert any("hello from Skyfall" in line for line in events)
    assert not list(tmp_path.iterdir())


def test_guardrails(monkeypatch):
    cfg = Config(confirmations=False, risk_check="off")
    for provider, text, live in [
        (DEMO, "task", True),
        ("fake:file", "task", False),
        ("ollama:model", " ", True),
        ("ollama:", "task", True),
    ]:
        with pytest.raises(ValueError):
            Session(cfg, provider, text, 1, live, print)
    monkeypatch.setenv("SKYFALL_OLLAMA_BASE_URL", "https://example.org:8080/v1")
    session = Session(cfg, "ollama:test", "draft", 1, True, print)
    assert session.destination == "https://example.org:8080"
    assert session.cfg.confirmations and session.cfg.risk_check == "mutating"
    assert not asyncio.run(session.confirm(None, SimpleNamespace(reason="payment")))
    assert session.stop.stopped
    assert asyncio.run(session.run()) == 1


def test_selection_never_falls_back_to_another_display(monkeypatch):
    screen = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    monkeypatch.setattr(displays, "list_displays", lambda: [screen])
    with pytest.raises(ValueError, match="unavailable"):
        displays.pick_display(2)
    session = Session(Config(), "ollama:test", "task", 1, False, print)
    session.select_screen(DisplayGeometry(2, 0, 0, 1280, 720, 1))
    with pytest.raises(ValueError, match="changed"):
        session.capture()


@pytest.mark.parametrize("during_grab", [True, False])
def test_screen_change_stops_capture_and_discards_frame(monkeypatch, during_grab):
    approved = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    replacement = DisplayGeometry(2, 0, 0, 1280, 720, 1)
    current = [approved]
    reads = []

    def grab(display, edge):
        reads.append(display)
        current[0] = replacement
        return object()

    monkeypatch.setattr(displays, "list_displays", lambda: current)
    monkeypatch.setattr(backends, "make_backend", lambda *args: SimpleNamespace(name="test", grab=grab))
    session = Session(Config(), "ollama:test", "task", 1, False, print)
    session.select_screen(approved)
    display, source = session.capture()
    if not during_grab:
        current[0] = replacement
    with pytest.raises(ValueError, match="changed"):
        source.grab(display, 1280)
    assert session.stop.stopped
    assert reads == ([approved] if during_grab else [])


@pytest.mark.parametrize("discard", [True, False])
def test_local_draft_or_discard(discard):
    closed = []
    cancelled = threading.Event()

    async def audio(rate):
        try:
            yield b"ab", rate
        finally:
            closed.append(True)

    class Model:
        async def transcribe(self, pcm, rate):
            assert pcm == b"ab" and rate == 16000
            if discard:
                cancelled.set()
            return "  editable draft  "

    value = asyncio.run(dictate(threading.Event(), cancelled, "", sources=audio, transcriber=Model()))
    assert value == ("" if discard else "editable draft")
    assert closed


def test_bad_provider_closes_log(monkeypatch, tmp_path):
    from skyfall.telemetry import Telemetry

    closed = []
    close = Telemetry.close

    def track(self):
        close(self)
        closed.append(self.path)

    monkeypatch.setattr(Telemetry, "close", track)
    assert cli.main(["run", "--text", "hello", "--provider", "unknown:nothing", "--runs-dir", str(tmp_path)]) == 2
    assert len(closed) == 1


def test_selected_display_preview_through_provider(monkeypatch):
    """Real planner flow up to the transport, with synthetic pixels and no OS hooks."""
    import json
    import httpx
    from skyfall.providers import _http
    from skyfall.act import interrupt
    from test_voice_local import _fake_capture

    _fake_capture(monkeypatch)
    monkeypatch.setenv("SKYFALL_OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    monitor = SimpleNamespace(error=None, idle_for=lambda: 100, stop=lambda: None)
    monkeypatch.setattr(interrupt.UserInputMonitor, "start", lambda _: monitor)
    seen = []

    def reply(request):
        seen.append(request)
        data = {"choices": [{"delta": {"content": 'say "Here is the plan"\ndone "ready"\n'}}]}
        return httpx.Response(
            200,
            content=f"data: {json.dumps(data)}\n\ndata: [DONE]\n\n".encode(),
            headers={"content-type": "text/event-stream"},
        )

    async def preview():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            monkeypatch.setattr(_http, "client", lambda base_url="": client)
            session = Session(Config(), "ollama:local-test", "describe this", 1, False, print)
            session.select_screen(displays.pick_display(1))
            assert await session.run() == 0
            assert session.result.status in ("done", "asked")
            assert str(seen[0].url) == session.destination + "/v1/chat/completions"
            assert b"data:image/jpeg;base64," in seen[0].content
            assert b"describe this" in seen[0].content

    asyncio.run(preview())


def test_workspace_navigation_and_run(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from skyfall.desktop import window
    from PySide6.QtCore import QEventLoop, QTimer

    monkeypatch.setattr(window, "list_displays", lambda: [DisplayGeometry(1, 0, 0, 1280, 720, 1)])
    app = window.QApplication.instance() or window.QApplication([])
    widget = window.Workspace()
    widget.show()
    app.processEvents()
    assert widget.spec() == DEMO
    assert widget.editor.isReadOnly() and not widget.mode.isEnabled()

    def wait():
        loop = QEventLoop()
        widget.worker.finished.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        assert widget.worker is None

    widget.go.click()
    wait()
    assert "Preview complete" in widget.log.toPlainText()
    widget.nav[1].click()
    assert widget.history.count() == 1
    widget.reuse.click()
    widget.custom.click()
    widget.provider.setCurrentText("Ollama")
    widget.model.setText("custom")
    widget.editor.setPlainText("draft")
    widget.mode.setCurrentIndex(1)
    assert widget.go.text() == "Review drive"
    widget.provider.setCurrentIndex(0)
    widget.provider.setCurrentText("Ollama")
    assert widget.mode.currentIndex() == 0
    assert widget.spec() == "ollama:custom"
    assert widget.editor.toPlainText() == "draft"
    monkeypatch.setattr(window.QMessageBox, "exec", lambda box: None)
    widget.submit()
    assert widget.worker is None
    widget.nav[2].click()
    monkeypatch.setattr(window.local_speech, "problem", lambda spec: None)
    monkeypatch.setattr(window, "find_spec", lambda _: True)

    async def voice(*args):
        return "hello"

    monkeypatch.setattr(window, "dictate", voice)
    widget.record()
    wait()
    assert widget.editor.toPlainText() == "draft\nhello"
    widget.log.setPlainText("Old plan")
    widget.editor.setPlainText("New task")
    assert widget.state.text() == "Previous activity"
    first = widget.display.currentData()
    second = DisplayGeometry(2, 1280, 0, 1280, 720, 1)
    monkeypatch.setattr(window, "list_displays", lambda: [first, second])
    widget.refresh_displays()
    widget.display.setCurrentIndex(1)
    monkeypatch.setattr(window, "list_displays", lambda: [second, first])
    widget.refresh_displays()
    assert widget.display.currentData() == second
    monkeypatch.setattr(window, "list_displays", lambda: [first])
    widget.refresh_displays()
    assert widget.display.currentIndex() == -1
    widget.clear()
    assert not widget.records
    widget.close()
