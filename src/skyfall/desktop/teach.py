"""Opt-in demonstration in one selected process. No keyboard hook or stored values."""

import asyncio
import time

from ..commands import element_name, element_dialog
from ..elements import parse_table
from ..tasks.routines import MAX_STEPS, Routine, Step, _search_field, _public_line
from . import native


def describe(el, table):
    name = element_name(el)
    aid = el.get("id", "")
    if el.get("enabled") is False or element_dialog(el) or (aid and not _public_line(aid, 128)):
        raise ValueError("This control cannot be saved.")
    anchor = [(el["x"] + el["w"] / 2) / table.width, (el["y"] + el["h"] / 2) / table.height]
    return dict(role=el["role"], name=name, automation_id=aid, anchor=anchor)


class Recorder:
    def __init__(self, target):
        self.target = target
        self.steps = []
        self.descriptors = []
        self.field = None

    def click(self, table, x, y):
        if table.truncated or len(self.steps) >= MAX_STEPS:
            raise ValueError("Too many controls or steps.")
        hits = [
            e
            for e in table.elements.values()
            if e["x"] <= x < e["x"] + e["w"] and e["y"] <= y < e["y"] + e["h"] and e["role"] not in ("text", "image")
        ]
        if len(hits) != 1:
            raise ValueError("Click a single named control. Recording discarded.")
        el = hits[0]
        info = describe(el, table)
        field = el["role"] in ("field", "AXTextField", "AXSearchField")
        if field and not _search_field(el):
            raise ValueError("Only named, non-sensitive search fields can take a variable.")
        step = Step.read(dict(action="focus" if field else "press", role=el["role"], label=info["name"]), "Search term")
        if step.resolve(table, "Search term") is None:
            raise ValueError("Ambiguous control. Recording discarded.")
        self.steps.append(step)
        self.descriptors.append(info)
        self.field = (info, el.get("value")) if field else None

    def observe(self, table):
        if not self.field:
            return
        info, old = self.field
        hits = [e for e in table.elements.values() if _search_field(e) and describe(e, table) == info]
        if len(hits) == 1 and hits[0].get("value") and hits[0]["value"] != old:
            self.steps[-1] = Step("type", info["role"], info["name"], 2)
            self.field = None

    def finish(self, name):
        data = Routine("Search term", self.target, tuple(self.steps)).payload()
        if not _public_line(name, 60):
            raise ValueError("Use a short public routine name.")
        return dict(name=name, plan=Routine.read(data).payload(), controls=self.descriptors)


def materialize(entry, term):
    plan = Routine.read(entry["plan"])
    request = "Search " + term if any(s.word for s in plan.steps) else entry["name"]
    if len(request.split()) != 2 and any(s.word for s in plan.steps):
        raise ValueError("Enter one plain search word.")
    return dict(name=entry["name"], plan=Routine.read({**plan.payload(), "request": request}).payload())


async def record(screen, app, name, cancel, finish):
    import win32api

    recorder = Recorder(app.name)
    surface = await native.Surface.start(screen, app, False)
    deadline = time.monotonic() + 60
    table = None
    next_frame = 0
    down = False
    try:
        while not cancel.is_set() and not finish.is_set():
            if time.monotonic() >= deadline:
                raise ValueError("Recording timed out and was discarded.")
            if time.monotonic() >= next_frame:
                packets = await surface.exchange()
                events = {p["type"]: p["data"] for p in packets if isinstance(p, dict)}
                ax = events["ax.elements"]
                region = events["media.frame.meta"]["region"]
                if not ax.get("unchanged"):
                    table = parse_table(ax)
                    recorder.observe(table)
                next_frame = time.monotonic() + 0.12
            pressed = bool(win32api.GetAsyncKeyState(1) & 0x8000)
            if pressed and not down and (native.foreground()[0] or 0) & 0xFFFFFFFF == app.pid:
                x, y = win32api.GetCursorPos()
                recorder.click(
                    table, (x - region[0]) * table.width / region[2], (y - region[1]) * table.height / region[3]
                )
            down = pressed
            await asyncio.sleep(0.012)
        if not cancel.is_set():
            return recorder.finish(name)
        return None
    finally:
        await surface.close()
