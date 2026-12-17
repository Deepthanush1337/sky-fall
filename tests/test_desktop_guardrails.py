"""Synthetic changes only. No hardware or provider needed."""

import asyncio
import json
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from skyfall.desktop import teach, verify, wire
from skyfall.server.routines import locate
from skyfall.tasks.routines import Step
from skyfall.types import Frame
from test_routine_steps import table, BUTTON, FIELD


def shot(value, spot=(25, 25)):
    image = Image.new("RGB", (400, 200), "white")
    image.paste(value, box=(*spot, spot[0] + 10, spot[1] + 10))
    buf = BytesIO()
    image.save(buf, "JPEG")
    return Frame(buf.getvalue(), 400, 200, 0)


def test_changes_are_local_and_focus_drift_overrides_changed_pixels():
    def sample(image, text=None):
        item = dict(target=dict(x=25, y=25), element=dict(n=1))
        data = {"elements": [dict(FIELD, value=text)]}
        return verify.checkpoint(image, item, 123, 3, (), data)

    before = sample(shot("white"))
    assert not before.changed(sample(shot("black", (300, 100))), "click")
    after = sample(shot("black"))
    assert before.changed(after, "click")
    with pytest.raises(RuntimeError, match="window"):
        before.changed(replace(after, window=10), "press")
    with pytest.raises(RuntimeError, match="field"):
        before.changed(replace(after, focus=7), "type")
    assert not sample(shot("white"), "abc").changed(sample(shot("black"), "abc"), "type")
    assert sample(shot("white"), "abc").changed(sample(shot("white"), "xyz"), "type")


def test_no_blind_retry_after_failed_postcondition(monkeypatch):
    calls = []
    s = SimpleNamespace(live=True, recipe=None, target=True, prompt=None)
    c = wire.DesktopClient(s, None)
    c.real = True

    async def sample(*_):
        return verify.Checkpoint(1, 1, (), (), None, b"a", ())

    async def post(item):
        calls.append(item)

    monkeypatch.setattr(c, "post", post)
    monkeypatch.setattr(c, "sample", sample)
    item = dict(line="press #2")
    with pytest.raises(verify.Unchanged):
        asyncio.run(c.apply(item))
    with pytest.raises(RuntimeError, match="unverified"):
        asyncio.run(c.apply(item))
    assert calls == [item]


def test_teach_search_rebinds_without_saving_what_was_typed():
    r = teach.Recorder("Example.exe")
    field = dict(FIELD, role="field", id="query")
    button = dict(BUTTON, role="button")
    r.click(table(field), 10, 14)
    r.observe(table(dict(field, value="privateword")))
    r.click(table(button), 100, 14)
    entry = r.finish("Lookup")
    assert "privateword" not in json.dumps(entry)
    assert entry["controls"][0]["automation_id"] == "query"
    plan = teach.materialize(entry, "pear")["plan"]
    assert plan["steps"][0]["word"] == 2
    assert plan["request"] == "Search pear"
    for term in ("Sunset Ridge", "2026", "alex@example.com"):
        plan = teach.materialize(entry, term)["plan"]
        step = teach.Step.read(plan["steps"][0], plan["request"])
        assert step.resolve(table(field), plan["request"]).args["text"] == term
    for term in ("123456", "sk-example", "two\nwords", "password"):
        with pytest.raises(ValueError):
            teach.materialize(entry, term)
    with pytest.raises(ValueError):
        r.click(table(dict(field, placeholder="Account PIN")), 10, 14)
    with pytest.raises(ValueError):
        r.click(table(button, dict(button, n=3)), 100, 14)


@pytest.mark.parametrize("reply,accepted", [("2", True), ("2\npress #1", False), ("1", False), ("0", False)])
def test_single_step_vision_resolver_can_only_select_a_matching_role(reply, accepted):
    class Model:
        async def stream(self, *args, **kwargs):
            yield reply

    step = Step("press", "AXButton", "Find")
    cmd = asyncio.run(locate(Model(), step, shot("black"), table(FIELD, BUTTON), "Lookup"))
    assert (cmd.raw if cmd else None) == ("press #2" if accepted else None)


def test_win32_numeric_control_id_allowed_with_visible_search_label():
    from skyfall.tasks.routines import _search_field

    assert _search_field({"role": "field", "id": "102", "label": "Search"})
    assert not _search_field({"role": "field", "id": "102", "label": "Password"})
    assert not _search_field({"role": "field", "id": "102", "label": "Name"})


def test_windows_editor_routine_escalates_on_unexpected_modal_when_model_is_configured(tmp_path, monkeypatch):
    from skyfall.providers.fake import FakeProvider
    from skyfall.tasks.routines import Routine
    from test_routines import app

    async def run():
        async with app(tmp_path, monkeypatch, mode="background") as client:
            await client.register()
            client.session.capabilities.add("windows.editor")
            client.session.routines["lookup"] = Routine.read(
                {
                    "request": "Search Jev",
                    "target": "FixtureApp",
                    "steps": [{"action": "type", "role": "AXTextField", "label": "Search", "word": 2}],
                }
            )
            client.frame(dict(BUTTON, n=9, title="OK", dialog="Unexpected dialog"))
            client.after = lambda a: a.frame(dict(FIELD, label="Search"))
            monkeypatch.setattr("skyfall.cli._vendor_has_key", lambda *_: True)
            monkeypatch.setattr("skyfall.server.session.scripted", lambda *_: False)
            planner = FakeProvider(script=["press #9\n"])
            monkeypatch.setattr("skyfall.server.session.get_provider", lambda *_: planner)
            client.session.cfg = replace(client.session.cfg, provider="openai:gpt-test", decider="fake")
            done = await client.ask("run lookup", routine_only=True)
            assert done["state"] == "done" and planner.calls
            assert "0 of 1 actions already completed" in planner.calls[0]["messages"][1].content
            assert 'button "OK"' in planner.calls[0]["messages"][1].content
            assert client.lines == ["press #9"]

    asyncio.run(run())


def test_windows_editor_routine_refuses_escalation_without_key(tmp_path, monkeypatch):
    from skyfall.tasks.routines import Routine
    from test_routines import app

    async def run():
        async with app(tmp_path, monkeypatch, mode="background") as client:
            await client.register()
            client.session.capabilities.add("windows.editor")
            client.session.routines["lookup"] = Routine.read(
                {
                    "request": "Search Jev",
                    "target": "FixtureApp",
                    "steps": [{"action": "type", "role": "AXTextField", "label": "Search", "word": 2}],
                }
            )
            client.frame(dict(BUTTON, n=9, title="OK", dialog="Unexpected dialog"))
            monkeypatch.setattr("skyfall.cli._vendor_has_key", lambda *_: False)
            client.session.cfg = replace(client.session.cfg, provider="openai:gpt-test", decider="fake")
            res = await client.ask("run lookup", routine_only=True)
            assert res["state"] == "stopped"
            assert "configure a vision model" in client.data("error")[-1]["message"]

    asyncio.run(run())


def test_window_transition_requires_confirmation_before_more_input(monkeypatch):
    s = SimpleNamespace(live=True, recipe=None, target=None, prompt=None)
    client = wire.DesktopClient(s, None)
    client.real = True
    client.frames[1] = SimpleNamespace(meta={"foreground": 1})
    calls = []

    async def sample(item, previous=None):
        return verify.Checkpoint(2 if previous else 1, 1, (), (), None, b"a", ())

    async def post(item):
        calls.append(item)

    monkeypatch.setattr(client, "post", post)
    monkeypatch.setattr(client, "sample", sample)
    monkeypatch.setattr(wire.native, "foreground", lambda: (1, None))
    item = dict(line="click 20 20", frame_seq=1)
    with pytest.raises(verify.Transition):
        asyncio.run(client.apply(item))
    for line in ("click 20 20", "scroll down 2"):
        with pytest.raises(RuntimeError, match="unverified"):
            asyncio.run(client.apply(dict(line=line, frame_seq=1)))
    assert calls == [item]
