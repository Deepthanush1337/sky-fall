"""Synthetic changes only. No hardware or provider needed."""

import asyncio
import json
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from skyfall.desktop import teach, verify, wire
from skyfall.server.routines import locate
from skyfall.tasks.routines import Step
from skyfall.types import DisplayGeometry, Frame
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


def test_multiple_fields_use_distinct_public_inputs_and_unique_live_ids():
    r = teach.Recorder("FixtureApp")
    city = dict(FIELD, role="field", placeholder="City", id="city")
    category = dict(city, n=2, placeholder="Category", id="category", y=43)
    r.click(table(city, category), 10, 14)
    r.observe(table(dict(city, value="previouscity"), category))
    r.click(table(city, category), 10, 44)
    r.observe(table(city, dict(category, value="previouscategory")))
    entry = r.finish("Filter")
    assert "previous" not in json.dumps(entry)
    values = ["New York", "Travel books"]
    plan = teach.Routine.read(teach.materialize(entry, values)["plan"])
    live = table(category, dict(city, n=6, x=33))
    assert [step.resolve(live, plan.request).args["text"] for step in plan.steps] == values
    for bad in (["London"], ["London", "sk-private"], ["Paris | Rome", "Maps"]):
        with pytest.raises(ValueError):
            teach.materialize(entry, bad)
    for unsafe in (table(city, dict(city, n=9)), table(dict(city, help="Password")), table(dict(city, id="other"))):
        assert plan.steps[0].resolve(unsafe, plan.request) is None


def test_local_capability_stops_before_vision_or_planner(tmp_path, monkeypatch):
    from test_routines import app

    async def run():
        async with app(tmp_path, monkeypatch, mode="background") as client:
            await client.register()
            client.session.capabilities.update({"windows.editor", "routines.local"})
            client.session.cfg = replace(client.session.cfg, provider="openai:test")
            monkeypatch.setattr("skyfall.cli._vendor_has_key", lambda *_: True)
            client.frame(BUTTON)
            result = await client.ask(routine_only=True)
            assert result["state"] == "stopped" and not client.lines
            assert "Local replay stopped" in client.data("error")[-1]["message"]

    asyncio.run(run())


@pytest.mark.parametrize("value", ["wrong", "pear"])
def test_local_replay_requires_exact_value_readback(value, monkeypatch):
    ref = teach.describe(FIELD, table(FIELD))
    s = SimpleNamespace(live=True, recipe=True, target=True, controls=[ref])
    c = wire.DesktopClient(s, None)
    c.real = True
    c.last_table = dict(table="table1", frame_seq=1, frame=[128, 96], elements=[FIELD])
    calls = []

    async def sample(item, previous=None):
        data = {"elements": [dict(FIELD, value=value if previous else "old")]}
        return verify.checkpoint(shot("black"), item, 1, 0, (), data)

    async def post(item):
        calls.append(item)

    monkeypatch.setattr(c, "sample", sample)
    monkeypatch.setattr(c, "post", post)
    item = dict(line='type #1 "pear"', element=dict(n=1), target=dict(x=10, y=14))
    if value == "wrong":
        with pytest.raises(verify.Unchanged, match="exact"):
            asyncio.run(c.apply(item))
        assert c.step_index == 0
    else:
        asyncio.run(c.apply(item))
        assert c.verified
        assert c.step_index == 1
    assert calls == [item]


def test_unique_id_rename_needs_local_approval_before_post(monkeypatch):
    old = dict(BUTTON, id="lookup")
    new = dict(old, title="Find")
    step = Step("press", old["role"], old["title"], automation_id="lookup")
    assert step.resolve(table(new), "Lookup") is None
    cmd = step.resolve(table(new), "Lookup", confirm_rename=True)
    assert cmd.raw == "press #2"
    s = SimpleNamespace(live=True, recipe=True, controls=[teach.describe(old, table(old))])
    client = wire.DesktopClient(s, None)
    client.real = True
    client.last_table = dict(elements=[new], frame=[128, 96])
    prompts = []

    async def reject(data):
        prompts.append(data["summary"])
        return False

    monkeypatch.setattr(client, "confirm", reject)
    monkeypatch.setattr(client, "post", lambda *_: pytest.fail("posted an unapproved substitution"))
    with pytest.raises(RuntimeError, match="cancelled"):
        asyncio.run(client.apply(dict(line=cmd.raw, element=dict(n=2))))
    assert len(prompts) == 1 and "Find" in prompts[0]


def test_drive_open_then_snap_transition_does_not_abort_as_bound_window(monkeypatch):
    win1 = (101 << 32) | 501
    win2 = (202 << 32) | 502
    confirmations = []

    async def allow_confirm(summary):
        confirmations.append(summary)
        return True

    front = SimpleNamespace(front_pid=lambda: win2)
    monkeypatch.setattr(wire, "WindowsFrontApp", lambda: front)
    monkeypatch.setattr(wire, "bring_to_front", lambda app, tok: tok == win2)

    s = SimpleNamespace(
        live=True, recipe=None, target=None, prompt=allow_confirm, mode="drive", stop=SimpleNamespace(stopped=False)
    )
    client = wire.DesktopClient(s, None)
    client.real = True
    client.bound = win1
    client._bound_seq = 1
    client.seq = 1
    client.frames[1] = Frame(b"", 400, 200, 0, seq=1, meta={"foreground": 999})
    client.frames[2] = Frame(b"", 400, 200, 1, seq=2, meta={"foreground": win2})

    fg = [win1]
    monkeypatch.setattr(wire.native, "foreground", lambda: (fg[0], None))

    async def sample(item, previous=None):
        win = win2 if (previous is not None and item["line"] == "press win+right") else fg[0]
        return verify.Checkpoint(win, win >> 32, (0, 0, 200, 100), (), None, b"a", ())

    posted = []

    async def post(item):
        posted.append(item["line"])
        if item["line"] == "press win+right":
            fg[0] = win2
            return {"via": "hid-events"}
        if item["line"] == 'open "https://web.telegram.org"':
            client.bound = win2
            client._bound_seq = 2
            return {"via": "open", "opened_app": "chrome"}
        return {"via": "hid-events"}

    monkeypatch.setattr(client, "sample", sample)
    monkeypatch.setattr(client, "post", post)

    # Whole-screen Drive: press win+right after open transitions cleanly instead of failing on bound.
    with pytest.raises(verify.Transition):
        asyncio.run(client.apply(dict(line="press win+right", frame_seq=1)))
    assert client.pending_check and client.bound is None

    # Stale frame before the planner sees the transitioned window still requires confirmation.
    stale_prompts = []

    async def reject_stale(summary):
        stale_prompts.append(summary)
        return False

    monkeypatch.setattr(client, "confirm", reject_stale)
    with pytest.raises(RuntimeError, match="unverified"):
        asyncio.run(client.apply(dict(line='open "https://web.telegram.org"', frame_seq=1)))
    assert len(stale_prompts) == 1 and client.pending_check

    # Turn 2 sees the new window (frame_seq=2); whole-screen Drive proceeds without nagging.
    monkeypatch.setattr(client, "confirm", allow_confirm)
    res = asyncio.run(client.apply(dict(line='open "https://web.telegram.org"', frame_seq=2)))
    assert res == {"via": "open", "opened_app": "chrome"}
    assert not client.pending_check
    assert len(confirmations) == 0

    # Single-app sessions (target set) still abort fail-closed if the bound window changes.
    s_single = SimpleNamespace(live=True, recipe=None, target=SimpleNamespace(pid=501, name="app"), prompt=None)
    client_single = wire.DesktopClient(s_single, None)
    client_single.real = True

    async def single_sample(item, previous=None):
        return verify.Checkpoint(win2 if previous else win1, 1, (), (), None, b"a", ())

    async def noop_post(item):
        return {"via": "hid-events"}

    monkeypatch.setattr(client_single, "sample", single_sample)
    monkeypatch.setattr(client_single, "post", noop_post)
    with pytest.raises(RuntimeError, match="bound window changed"):
        asyncio.run(client_single.apply(dict(line="press win+right", frame_seq=1)))

    # External focus theft BEFORE post in the same turn still refuses with "Focus drifted".
    client_theft = wire.DesktopClient(SimpleNamespace(live=True, recipe=None, target=None, prompt=None), None)
    client_theft.real = True
    client_theft.bound = win1
    client_theft._bound_seq = 1
    client_theft.frames[1] = Frame(b"", 400, 200, 0, seq=1, meta={"foreground": 999})
    monkeypatch.setattr(wire.native, "foreground", lambda: (win2, None))

    async def theft_sample(item, previous=None):
        return verify.Checkpoint(win2, win2 >> 32, (0, 0, 200, 100), (), None, b"b", ())

    monkeypatch.setattr(client_theft, "sample", theft_sample)
    monkeypatch.setattr(client_theft, "post", lambda *_: pytest.fail("posted into drifted focus"))
    with pytest.raises(RuntimeError, match="Focus drifted"):
        asyncio.run(client_theft.apply(dict(line="press win+right", frame_seq=1)))


def test_whole_window_root_focus_detects_omnibox_typing_and_clamps_bounds():
    display = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    root_hwnd = 4242

    def make_chrome_frame(url_text):
        im = Image.new("RGB", (1280, 720), "white")
        draw = ImageDraw.Draw(im)
        draw.rectangle((0, 0, 1280, 80), fill="#f1f3f4")
        if url_text:
            draw.text((140, 44), url_text, fill="black")
        buf = BytesIO()
        im.save(buf, "JPEG", quality=92)
        return Frame(buf.getvalue(), 1280, 720, 0, display=display)

    # Window border extends -8px offscreen on Windows; whole-window root focus detects top-bar edit.
    item = dict(line='type "https://web.telegram.org"', target=None)
    token = (root_hwnd << 32) | 777
    before = verify.checkpoint(make_chrome_frame(""), item, token, root_hwnd, (-8, -8, 1288, 728), None)
    after = verify.checkpoint(
        make_chrome_frame("https://web.telegram.org"), item, token, root_hwnd, (-8, -8, 1288, 728), None, before.crop
    )
    assert before.crop == (0, 0, 1280, 720)
    assert before.changed(after, "type")


def test_whole_window_root_pixel_click_detects_remote_page_change():
    display = DisplayGeometry(1, 0, 0, 1280, 720, 1)
    root_hwnd = 5150

    def page(show_pane):
        im = Image.new("RGB", (1280, 720), "white")
        if show_pane:
            ImageDraw.Draw(im).rectangle((700, 180, 1220, 620), fill="#1f2937")
        buf = BytesIO()
        im.save(buf, "JPEG", quality=90)
        return Frame(buf.getvalue(), 1280, 720, 0, display=display)

    # Sidebar click at (120, 320) updates chat pane at (700..1220); root-window crop detects it.
    item = dict(line="click 120 320", target=dict(x=120, y=320))
    token = (root_hwnd << 32) | 888
    before = verify.checkpoint(page(False), item, token, root_hwnd, (-8, -8, 1288, 728), None)
    after = verify.checkpoint(page(True), item, token, root_hwnd, (-8, -8, 1288, 728), None, before.crop)
    assert before.crop == (0, 0, 1280, 720)
    assert before.changed(after, "click")


def test_drive_fresh_frame_skips_redundant_prompt_while_blocking_blind_repeat(monkeypatch):
    prompts = []

    async def capture_confirm(summary):
        prompts.append(summary["summary"])
        return False

    s = SimpleNamespace(
        live=True,
        demo=False,
        recipe=None,
        target=None,
        mode="drive",
        prompt=capture_confirm,
        stop=SimpleNamespace(stopped=False),
    )
    client = wire.DesktopClient(s, None)
    client.real = True
    client.seq = 1
    client.frames[1] = Frame(b"", 400, 200, 0, seq=1, meta={"foreground": 1})
    client.frames[2] = Frame(b"", 400, 200, 1, seq=2, meta={"foreground": 1})
    client.frames[3] = Frame(b"", 400, 200, 2, seq=3, meta={"foreground": 1})
    monkeypatch.setattr(wire.native, "foreground", lambda: (1, None))

    # 1) Unchanged click on frame 1 blocks repeating the exact same click even on fresh frame 2.
    same = verify.Checkpoint(1, 1, (), (), None, b"same", (0, 0, 100, 100))

    async def sample_same(item, previous=None):
        return same

    posted = []

    async def post_ok(item):
        posted.append(item["line"])
        return {"via": "hid-events"}

    monkeypatch.setattr(client, "sample", sample_same)
    monkeypatch.setattr(client, "post", post_ok)
    monkeypatch.setattr(client, "confirm", capture_confirm)

    with pytest.raises(verify.Unchanged):
        asyncio.run(client.apply(dict(line="click 120 200", frame_seq=1)))
    with pytest.raises(RuntimeError, match="unverified"):
        asyncio.run(client.apply(dict(line="click 120 200", frame_seq=2)))
    assert len(prompts) == 1

    # 2) A different action planned from the fresh frame runs without asking a second prompt.
    changed = verify.Checkpoint(1, 1, (), (), None, b"after", (0, 0, 100, 100))

    async def sample_changed(item, previous=None):
        return changed if previous is not None else same

    monkeypatch.setattr(client, "sample", sample_changed)
    res = asyncio.run(client.apply(dict(line="click 300 150", frame_seq=2)))
    assert res == {"via": "hid-events"}
    assert not client.pending_check
    assert len(prompts) == 1
    assert posted == ["click 120 200", "click 300 150"]


def test_teacher_tracks_only_a_unique_public_field_after_layout_change():
    recorder = teach.Recorder("Example.exe")
    field = dict(FIELD, role="field", id="query")
    recorder.click(table(field), 10, 14)
    moved = dict(field, x=30, value="privateword")
    with pytest.raises(ValueError, match="Ambiguous"):
        recorder.observe(table(moved, dict(moved, n=2, y=44)))
    recorder.observe(table(moved))
    entry = recorder.finish("Lookup")
    assert entry["plan"]["steps"][0]["action"] == "type"
    assert "privateword" not in json.dumps(entry)


def test_calculator_requires_its_own_visible_window(monkeypatch):
    from pathlib import Path
    from skyfall.desktop import native

    stop = SimpleNamespace(stopped=False)
    monkeypatch.setattr(native, "launch_spec", lambda _: (["calc.exe"], {"applicationframehost.exe"}))
    monkeypatch.setattr(native.subprocess, "Popen", lambda *a, **kw: None)
    frames = iter([11, 22, 22])
    monkeypatch.setattr(native, "foreground", lambda: (next(frames), Path("ApplicationFrameHost.exe")))
    monkeypatch.setattr(native, "_calculator_frame", lambda token: token == 22)
    token, _ = asyncio.run(native.launch("Calculator", stop))
    assert token == 22


def test_teacher_checks_final_edit_before_save(monkeypatch):
    import sys
    from threading import Event

    finish = Event()
    target = teach.native.App(101, 1, "Example.exe")
    field = dict(FIELD, role="field", id="query")
    reads = []

    class Surface:
        async def exchange(self):
            reads.append(1)
            element = field if len(reads) == 1 else dict(field, value="finalphrase")
            return [
                dict(
                    type="ax.elements", data=dict(table="t", frame_seq=len(reads), frame=[128, 96], elements=[element])
                ),
                dict(type="media.frame.meta", data=dict(region=[0, 0, 128, 96])),
            ]

        async def close(self):
            pass

    rules = {"SKYFALL_NEVER_SHARE": "private"}

    async def start(*args, privacy):
        assert privacy == rules
        return Surface()

    def cursor():
        finish.set()
        return 10, 14

    monkeypatch.setitem(
        sys.modules, "win32api", SimpleNamespace(GetAsyncKeyState=lambda _: 0x8000, GetCursorPos=cursor)
    )
    monkeypatch.setattr(teach.native, "foreground", lambda: (101, None))
    monkeypatch.setattr(teach.native.Surface, "start", start)
    entry = asyncio.run(teach.record(None, target, "Lookup", Event(), finish, privacy=rules))
    assert entry["plan"]["steps"][0]["action"] == "type"
    assert "finalphrase" not in json.dumps(entry)


def test_replay_rechecks_element_after_sampling(monkeypatch):
    ref = teach.describe(FIELD, table(FIELD))
    s = SimpleNamespace(live=True, recipe=True, target=True, controls=[ref])
    client = wire.DesktopClient(s, None)
    client.real = True
    client.last_table = dict(elements=[FIELD], frame=[128, 96])

    async def replace_field(item):
        client.last_table = dict(elements=[dict(FIELD, placeholder="Other")], frame=[128, 96])

    monkeypatch.setattr(client, "sample", replace_field)
    monkeypatch.setattr(client, "post", lambda *_: pytest.fail("reused a stale field"))
    with pytest.raises(RuntimeError, match="changed before input"):
        asyncio.run(client.apply(dict(line='type #1 "pear"', element=dict(n=1))))
    assert client.step_index == 0
