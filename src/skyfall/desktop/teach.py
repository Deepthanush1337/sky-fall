"""Opt-in demonstration in one selected process. No keyboard hook or stored values."""

import asyncio
import time
from dataclasses import replace

from ..commands import element_name, element_dialog
from ..elements import parse_table
from ..tasks.routines import MAX_STEPS, Routine, Step, _search_field, _public_field, _public_line, _word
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
        if field and not _public_field(el):
            raise ValueError("Choose a named search or supported public field such as City or Category.")
        step = Step.read(dict(action="focus" if field else "press", role=el["role"], label=info["name"]), "Search term")
        step = replace(step, automation_id=info["automation_id"])
        if step.resolve(table, "Search term") is None:
            raise ValueError("Ambiguous control. Recording discarded.")
        self.steps.append(step)
        self.descriptors.append(info)
        self.field = (info, el.get("value")) if field else None

    def observe(self, table):
        if not self.field:
            return
        info, old = self.field
        if table.truncated:
            raise ValueError("Incomplete controls. Recording discarded.")
        # A layout change while typing may move the field. Only a unique,
        # unchanged control identity can replace the original position.
        hits = []
        for el in table.elements.values():
            if (
                el["role"] != info["role"]
                or element_name(el) != info["name"]
                or el.get("id", "") != info["automation_id"]
            ):
                continue
            if not _public_field(el):
                raise ValueError("The recorded field is no longer public. Recording discarded.")
            current = describe(el, table)
            if info["automation_id"] or current["anchor"] == info["anchor"]:
                hits.append(el)
        if len(hits) > 1:
            raise ValueError("Ambiguous field. Recording discarded.")
        if len(hits) == 1 and hits[0].get("value") and hits[0]["value"] != old:
            self.steps[-1] = replace(self.steps[-1], action="type", word=2, phrase=True)
            self.field = None

    def finish(self, name):
        fields = [s for s in self.steps if s.word]
        search = len(fields) == 1 and _search_field({"role": fields[0].role, "title": fields[0].label})
        template = "Search term" if search or not fields else "Fields " + " | ".join(["term"] * len(fields))
        slots = iter(range(2, 2 * len(fields) + 1, 2))
        steps = tuple(replace(s, word=next(slots)) if s.word else s for s in self.steps)
        data = Routine(template, self.target, steps).payload()
        if not _public_line(name, 60):
            raise ValueError("Use a short public routine name.")
        return dict(name=name, plan=Routine.read(data).payload(), controls=self.descriptors)


def materialize(entry, term):
    plan = Routine.read(entry["plan"])
    fields = [s for s in plan.steps if s.word]
    if isinstance(term, str):
        values = [term] if fields else []
    else:
        values = list(term)
    if len(values) != len(fields):
        raise ValueError("Provide one public phrase for each field.")
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Enter a public phrase for each field.")
        _word("Search " + value, 2, True)
    request = entry["name"]
    if values:
        request = (
            "Fields " + " | ".join(values)
            if len(values) > 1 or plan.request.startswith("Fields ")
            else "Search " + values[0]
        )
    payload = plan.payload()
    index = 2
    for step, value in zip((s for s in payload["steps"] if s["action"] == "type"), values, strict=True):
        step.update(phrase=True, word=index)
        index += len(value.split()) + 1
    return dict(name=entry["name"], plan=Routine.read({**payload, "request": request}).payload())


async def record(screen, app, name, cancel, finish, *, privacy):
    import win32api

    recorder = Recorder(app.name)
    surface = await native.Surface.start(screen, app, False, privacy=privacy)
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
        if cancel.is_set():
            return None
        if recorder.field:
            # Finish can arrive between the last keystroke and the next poll.
            async with asyncio.timeout(5):
                packets = await surface.exchange()
            ax = next(p["data"] for p in packets if isinstance(p, dict) and p["type"] == "ax.elements")
            if not ax.get("unchanged"):
                recorder.observe(parse_table(ax))
        return None if cancel.is_set() else recorder.finish(name)
    finally:
        await surface.close()
