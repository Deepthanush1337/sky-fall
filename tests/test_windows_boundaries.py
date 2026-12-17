"""Windows planner/input regressions with a simulated foreground and no OS injection."""

import asyncio

import pytest

from brain_host import as_brain_host
from skyfall.act.executor import Executor
from skyfall.clock import SessionClock
from skyfall.commands import Command, parse_line
from skyfall.safety.gate import SafetyGate, Verdict


@pytest.mark.parametrize("case", ["stop", "takeover", "focus", "modifier", "cap", "ok"])
def test_windows_typing_checks_every_character(case):
    class Sink:
        type_limit = 1000
        type_gap = 0.001

        def typing_target(self):
            if posted and case == "modifier":
                raise RuntimeError("modifier")
            return 2 if posted and case == "focus" else 1

        def post(self, ev):
            posted.append(ev.text)
            if case == "stop":
                executor.killswitch.trigger("stop")

    posted = []
    executor = Executor(Sink(), SessionClock(), live=True)
    executor.user_event_count = lambda: int(bool(posted) and case == "takeover")
    text = "a" * 1001 if case == "cap" else "x\r\n😀"
    result = asyncio.run(executor.execute(Command("type", {"text": text}, "type"), None))
    assert bool(result.error) == (case != "ok")
    assert posted == ([] if case == "cap" else ["x", "\n", "😀"] if case == "ok" else ["x"])


@pytest.mark.parametrize(
    "platform,line,held",
    [
        ("windows", 'type "hello"', "control"),
        ("macos", 'type "text"', "cmd"),
        ("windows", "press win+l", None),
        ("macos", "press cmd+ctrl+q", None),
        ("macos", "press option+cmd+escape", None),
        ("macos", "press cmd+shift+q", None),
    ],
)
def test_hard_stops_even_if_a_prompt_would_allow(monkeypatch, platform, line, held):
    as_brain_host(monkeypatch, platform)

    async def yes(*_):
        pytest.fail("must not offer an override")

    gate = SafetyGate(live=True, platform=platform, confirm=yes)
    if held:
        gate.held.add(held)
    v = asyncio.run(gate.finalize(parse_line(line), Verdict("allow", "planned")))
    assert v.action == "deny"
