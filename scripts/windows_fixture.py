"""Opt-in, real desktop. Only starts and operates the temporary Skyfall fixture."""

import subprocess
import asyncio
import io
import json
import os
from skyfall.desktop import native
from skyfall.capture.displays import pick_display
from skyfall.server.session import HEADER
from PIL import Image
import win32gui


async def privacy(screen, app):
    filters = {"SKYFALL_REDACT_RECTS": "120,120,250,100", "SKYFALL_NEVER_SHARE": app.name}
    for key, value in filters.items():
        previous = os.environ.get(key)
        os.environ[key] = value
        try:
            child = await native.Surface.start(screen, app, False)
            try:
                try:
                    packets = await child.exchange()
                except RuntimeError as exc:
                    if key != "SKYFALL_NEVER_SHARE" or "excluded app" not in str(exc):
                        raise
                    print("Excluded process held")
                else:
                    assert key == "SKYFALL_REDACT_RECTS"
                    im = Image.open(io.BytesIO(packets[0][HEADER.size :]))
                    x, y = packets[1]["data"]["region"][:2]
                    x, y = int(140 - x), int(140 - y)
                    assert x >= 0 and y >= 0 and x + 150 < im.width and y + 60 < im.height
                    assert im.crop((x, y, x + 150, y + 60)).convert("L").getextrema()[1] < 12
                    print("Pinned region black")
            finally:
                await child.close()
        finally:
            if previous is None:
                del os.environ[key]
            else:
                os.environ[key] = previous


async def routine():
    from unittest.mock import patch
    from skyfall.config import Config
    from skyfall.desktop import teach
    from skyfall.desktop.session import Session
    from skyfall.elements import parse_table
    from skyfall.providers import _http

    proc = subprocess.Popen(
        [".tools/skyfall-fixture.exe", "--routine"], stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    try:
        assert b"ready" in proc.stdout.readline()
        app = next(a for a in native.apps() if a.pid == proc.pid)
        screen = pick_display(1)
        child = await native.Surface.start(screen, app, False)
        try:
            packets = await child.exchange()
            data = packets[2]["data"]
            table = parse_table(data)
            r = teach.Recorder(app.name)

            def center(role):
                e = next(e for e in data["elements"] if e["role"] == role)
                return e["x"] + e["w"] // 2, e["y"] + e["h"] // 2

            r.click(table, *center("field"))
            field = next(e for e in data["elements"] if e["role"] == "field")
            field["value"] = "example"
            r.observe(parse_table(data))
            r.click(table, *center("button"))
            entry = r.finish("Look up")
            assert entry["plan"]["steps"][0]["action"] == "type"
        finally:
            await child.close()

        for mode in ("dry-run", "background"):
            s = Session(Config(), "ollama:local", "run Look up", 1, mode == "background", print, mode=mode, target=app)
            s.recipe = teach.materialize(entry, "Hello")
            s.controls = entry["controls"]
            s.select_screen(screen)
            with patch.object(_http, "client", side_effect=AssertionError("unexpected provider request")):
                code = await s.run()
            assert code == 0, mode
        assert b"pressed name=Hello" in proc.stdout.readline()
        print("Routine replay verified via Hub and native surface")
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


async def test():
    proc = subprocess.Popen(
        [".tools/skyfall-fixture.exe"], stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    try:
        assert b"ready" in proc.stdout.readline()
        app = next(a for a in native.apps() if a.pid == proc.pid)
        screen = pick_display(1)
        child = await native.Surface.start(screen, app, True)
        try:
            pkts = await child.exchange()
            im = Image.open(io.BytesIO(pkts[0][HEADER.size :]))
            m = pkts[1]["data"]
            print("App-only WGC", im.size, m.get("region"))
            assert im.width <= 500 and im.height <= 250
            assert im.crop((130, 63, 365, 77)).convert("L").getextrema()[1] < 12
            table = pkts[2]["data"]
            assert "fixture-secret" not in json.dumps(table)
            print("password black, UIA:", [(x["n"], x["role"]) for x in table["elements"]])
            field = next(x for x in table["elements"] if x["role"] == "field")
            btn = next(x for x in table["elements"] if x["role"] == "button")
            assert len([x for x in table["elements"] if x["role"] == "field"]) == 1
            pointer = win32gui.GetCursorPos()
            for i, (n, line) in enumerate([(field["n"], 'type #{} "hello from skyfall"'), (btn["n"], "press #{}")]):
                msg = dict(
                    type="computer.commands",
                    session="test",
                    id=str(i),
                    ts=0,
                    data={
                        "cmds": [
                            dict(
                                cmd_id=str(i),
                                line=line.format(n),
                                seq=1,
                                frame_seq=1,
                                mode="background",
                                element=dict(table=table["table"], n=n),
                            )
                        ]
                    },
                )
                ack = await child.exchange(msg)

                assert ack[0]["data"]["results"][0]["ok"]
            assert win32gui.GetCursorPos() == pointer
            print("cursor unchanged")
            assert b"pressed name=hello from skyfall" in proc.stdout.readline()
            print("UIA field and button verified.")
        finally:
            await child.close()
        await privacy(screen, app)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


if __name__ == "__main__":
    asyncio.run(test())
    asyncio.run(routine())
