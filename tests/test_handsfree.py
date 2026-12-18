"""End-to-end voice control with generated frames, speech and recorded input."""

import asyncio
from importlib import import_module
from types import SimpleNamespace

import pytest
from brain_host import as_brain_host

from skyfall.act import backend
from skyfall.act.quartz import DryRunBackend
from skyfall.config import Config
from skyfall.desktop import handsfree as hf
from skyfall.desktop.session import Session
from skyfall.types import DisplayGeometry

SILENCE = bytes(960)
VOICE = b"\x00\x10" * 480
SCREEN = DisplayGeometry(1, 0, 0, 320, 200, 1)


class Monitor:
    error = None
    on_user_input = None
    stopped = False

    def __init__(self, stop):
        self.signal = stop

    def start(self):
        return self

    def idle_for(self):
        return 100

    def stop(self):
        self.stopped = True


class Speech:
    def __init__(self, *requests):
        self.requests = iter(requests)
        self.open = False

    async def source(self, rate):
        assert not self.open
        self.open = True
        try:
            for chunk in [SILENCE] * 8 + [VOICE] * 14 + [SILENCE] * 29:
                yield chunk, rate
        finally:
            self.open = False

    async def transcribe(self, data, rate):
        assert not self.open and VOICE in data
        return next(self.requests)


def approved(emit=lambda line: None):
    s = Session(Config(app_response_timeout_s=0.05), "ollama:test", "Voice Drive", 1, True, emit)
    s.select_screen(SCREEN)
    return s


def run(s, speech, phases, monitor=Monitor):
    asyncio.run(hf.drive(s, phases.append, sources=speech.source, transcriber=speech, monitor_factory=monitor))


def test_sequential_actions_go_through_real_brain_and_stop_locally(monkeypatch):
    providers = import_module("skyfall.providers")
    from test_voice_local import _fake_capture

    as_brain_host(monkeypatch, "windows")
    _fake_capture(monkeypatch)
    events, phases = [], []
    s = approved(events.append)
    recorder = DryRunBackend()
    monkeypatch.setattr(backend, "live_backend", lambda: recorder)
    monkeypatch.setattr(providers, "get_provider", lambda *a: pytest.fail("local command sent to model"))
    monitor = Monitor(s.stop)
    run(s, Speech("Scroll down.", "Zoom in.", "Stop."), phases, lambda _: monitor)
    assert phases.count("Working") == 2, events
    assert phases.count("Listening") == 3
    assert [l for l in events if l.startswith("voice request:")] == [
        "voice request: Scroll down.",
        "voice request: Zoom in.",
    ]
    assert s.stop.reason == "Voice Drive ended by voice."
    assert monitor.stopped and monitor.on_user_input is None
    assert s.voice_monitor is None
    assert any(e.kind == "scroll" for e in recorder.posted), events
    assert any(e.kind == "key_down" for e in recorder.posted), events
    assert all(e.kind != "unicode" for e in recorder.posted)


def test_voice_task_goes_through_vision_planner_and_executor(monkeypatch):
    import json

    import httpx
    from skyfall.providers import _http
    from test_voice_local import _fake_capture

    as_brain_host(monkeypatch, "windows")
    _fake_capture(monkeypatch)
    monkeypatch.setenv("SKYFALL_OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    recorder = DryRunBackend()
    monkeypatch.setattr(backend, "live_backend", lambda: recorder)
    events, seen, phases = [], [], []
    s = approved(events.append)
    speech = Speech("Open a blank tab.", "Stop.")

    def reply(request):
        assert not speech.open
        seen.append(request)
        plan = 'press control+t\ndone "Opened tab"\n' if len(seen) == 1 else 'done "Opened tab"\n'
        data = {"choices": [{"delta": {"content": plan}}]}
        return httpx.Response(
            200,
            content=f"data: {json.dumps(data)}\n\ndata: [DONE]\n\n".encode(),
            headers={"content-type": "text/event-stream"},
        )

    async def start():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            monkeypatch.setattr(_http, "client", lambda base_url="": client)
            await hf.drive(s, phases.append, sources=speech.source, transcriber=speech, monitor_factory=Monitor)

    asyncio.run(start())
    assert seen, events
    assert str(seen[0].url) == s.destination + "/v1/chat/completions"
    assert b"data:image/jpeg;base64," in seen[0].content
    assert b"Open a blank tab." in seen[0].content
    assert [e.key for e in recorder.posted if e.kind == "key_down"] == ["control", "t"], events
    assert phases.count("Working") == 1, events
    assert s.stop.reason == "Voice Drive ended by voice.", events


def test_general_request_only_runs_after_speech_ends(monkeypatch):
    s = approved()
    seen = []

    async def run_task():
        assert s.voice_monitor is not None
        seen.append(s.task)
        s.result = SimpleNamespace(status="done")
        return 0

    monkeypatch.setattr(s, "run", run_task)
    run(s, Speech("[BLANK_AUDIO]", "Thank you.", "Show today's meetings.", "Open the calendar.", "Stop listening."), [])
    assert seen == ["Show today's meetings.", "Open the calendar."]


def test_cancel_during_speech_recognition_never_acts(monkeypatch):
    s = approved()

    class Cancel(Speech):
        async def transcribe(self, data, rate):
            s.stop.trigger("Esc pressed twice")
            return "Scroll down"

    monkeypatch.setattr(s, "run", lambda: pytest.fail("acted after stop"))
    run(s, Cancel(), [])
    assert s.stop.reason == "Esc pressed twice"


def test_protected_step_ends_voice_session(monkeypatch):
    s = approved()

    async def denied():
        assert not await s.confirm(None, SimpleNamespace(reason="purchase"))
        return 1

    monkeypatch.setattr(s, "run", denied)
    phases = []
    run(s, Speech("Buy this.", "Next tab"), phases)
    assert phases.count("Listening") == 1
    assert "purchase" in s.stop.reason


def test_no_input_hook_means_no_audio_or_action():
    s = approved()
    monitor = Monitor(s.stop)
    monitor.error = "hook unavailable"
    with pytest.raises(RuntimeError, match="emergency stop"):
        run(s, Speech(), [], lambda _: monitor)
    assert monitor.stopped


@pytest.mark.parametrize("case", ["silence", "cutoff", "too long", "display", "preview", "timeout"])
def test_no_accidental_dispatch(case, monkeypatch):
    s = approved()
    phases = []

    class Stream(Speech):
        async def source(self, rate):
            if case == "timeout":
                await asyncio.sleep(1)
            for _ in range(1100 if case == "too long" else 15):
                yield SILENCE if case == "silence" else VOICE, rate

        async def transcribe(self, data, rate):
            pytest.fail("transcribed a partial or empty command")

    if case == "display":
        s.screen = None
    if case == "preview":
        s.live = False
    if case in ("display", "preview"):
        with pytest.raises(ValueError):
            run(s, Stream(), phases)
        return
    if case == "timeout":
        monkeypatch.setattr(hf, "SESSION_SECONDS", 0.01)
    run(s, Stream(), phases)
    assert s.stop.stopped and "Working" not in phases


def test_silence_expires_without_ever_transcribing(monkeypatch):
    s = approved()
    phases = []
    monkeypatch.setattr(hf, "IDLE_SECONDS", 0)
    run(s, Speech(), phases)
    assert phases == ["Listening"]
    assert s.stop.reason == "No speech for one minute."


def test_no_generic_input_commands_in_navigation():
    for text in (
        "open example.com",
        "type hello",
        "click",
        "press enter",
        "press control+w",
        "scroll down and send a message",
    ):
        assert hf.Navigation.match(text) is None


def test_cold_start_finishes_before_microphone_watchdog(monkeypatch):
    session = approved()
    session.voice_stop = True
    phases = []

    def load(name, package):
        assert (name, package) == (".wire", "skyfall.desktop")
        phases.append("server ready")

    monkeypatch.setattr(hf, "import_module", load)
    run(session, Speech("Stop"), phases)
    assert phases.index("server ready") < phases.index("Listening")
    assert session.stop.reason == "Voice Drive ended by voice."


def test_voice_stop_while_working(monkeypatch):
    session = approved()
    session.voice_stop = True
    seen = []

    async def running():
        seen.append(session.task)
        async with asyncio.timeout(2):
            while not session.stop.stopped:
                await asyncio.sleep(0.01)
        return 1

    class Interrupt(Speech):
        async def transcribe(self, data, rate):
            return next(self.requests)

    monkeypatch.setattr(session, "run", running)
    run(session, Interrupt("Open the calendar", "Stop."), [])
    assert seen == ["Open the calendar"]
    assert session.stop.reason == "Voice Drive ended by voice."


def test_pause_discards_active_plan_and_requires_explicit_resume(monkeypatch):
    s = approved()
    s.voice_stop = True
    seen = []
    phases = []

    async def running():
        seen.append(s.task)
        if len(seen) == 1:
            s.input_started = True
            await asyncio.Event().wait()
        s.stop.trigger("finished")
        return 1

    class Interrupt(Speech):
        async def transcribe(self, data, rate):
            return next(self.requests)

    monkeypatch.setattr(s, "run", running)
    run(
        s, Interrupt("Find books", "Pause", "Resume", "Ignore me", "Change task to find maps", "Resume", "Stop"), phases
    )
    assert seen == ["Find books", "find maps"]
    assert any(p.startswith("Paused") for p in phases)


def test_voice_drive_resolves_approval_prompt_by_voice(monkeypatch):
    assert hf.approval_choice("Yes.") is True
    assert hf.approval_choice("Allow") is True
    assert hf.approval_choice("now") is True
    assert hf.approval_choice("Cancel") is False
    assert hf.approval_choice("No.") is False
    assert hf.approval_choice("scroll down") is None

    s = approved()
    s.voice_stop = True
    decisions = []

    class ContinuousSpeech(Speech):
        async def source(self, rate):
            assert not self.open
            self.open = True
            try:
                while not s.stop.stopped:
                    for chunk in [SILENCE] * 8 + [VOICE] * 14 + [SILENCE] * 29:
                        yield chunk, rate
                    await asyncio.sleep(0.01)
            finally:
                self.open = False

        async def transcribe(self, data, rate):
            return next(self.requests)

    async def ask_twice():
        for _ in range(2):
            done = asyncio.Event()
            chosen = []

            def decide(ok, done=done, chosen=chosen):
                chosen.append(ok)
                done.set()

            s.resolve_approval = decide
            try:
                async with asyncio.timeout(2):
                    await done.wait()
            finally:
                s.resolve_approval = None
            decisions.append(chosen[0])
        s.result = SimpleNamespace(status="done")
        return 0

    monkeypatch.setattr(s, "run", ask_twice)
    run(s, ContinuousSpeech("Close window", "Scroll past", "Yes", "Cancel", "Stop"), [])
    assert decisions == [True, False]
    assert s.stop.reason == "Voice Drive ended by voice."


def test_voice_drive_continues_after_asked_question(monkeypatch):
    s = approved()
    s.voice_stop = True
    tasks = []
    phases = []

    class ContinuousSpeech(Speech):
        async def source(self, rate):
            assert not self.open
            self.open = True
            try:
                while not s.stop.stopped:
                    for chunk in [SILENCE] * 8 + [VOICE] * 14 + [SILENCE] * 29:
                        yield chunk, rate
                        await asyncio.sleep(0)
            finally:
                self.open = False

        async def transcribe(self, data, rate):
            return next(self.requests)

    async def ask_then_finish():
        tasks.append(s.task)
        if len(tasks) == 1:
            s.result = SimpleNamespace(status="asked", summary="Work or Personal?")
        else:
            s.result = SimpleNamespace(status="done")
        return 0

    monkeypatch.setattr(s, "run", ask_then_finish)
    run(s, ContinuousSpeech("Send email", "Work", "Stop"), phases)
    assert tasks == [
        "Send email",
        "Send email\nQuestion asked: Work or Personal?\nUser answer: Work",
    ]
    assert "Answer question" in phases


def test_song_answer_stays_on_youtube_and_no_resets(monkeypatch):
    s = approved()
    tasks = []

    async def ask():
        tasks.append(s.task)
        s.result = SimpleNamespace(status="asked", summary="Which song and artist?")
        return 0

    monkeypatch.setattr(s, "run", ask)
    run(
        s,
        Speech("Play Loo on YouTube", "my password", "Open Gmail", "Hello by Adele.", "No", "Open Calculator", "Stop"),
        [],
    )
    assert tasks == ["Play Loo on YouTube", "Play Hello by Adele on YouTube", "Open Calculator"]


def test_late_yes_cannot_approve_a_different_prompt(monkeypatch):
    s = approved()
    decisions = []
    s.resolve_approval = decisions.append

    class LateAnswer(Speech):
        async def transcribe(self, data, rate):
            s.resolve_approval = lambda ok: decisions.append(("new", ok))
            return "Yes"

    async def wait_for_answer():
        await asyncio.sleep(1)

    monkeypatch.setattr(s, "run", wait_for_answer)
    speech = LateAnswer()
    asyncio.run(hf.run_with_stop(s, speech, speech.source))
    assert not decisions
