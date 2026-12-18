"""Check only the requested YouTube document in the newly launched browser."""

import asyncio
import re
import threading
import time

from . import native


class Player:
    def __init__(self, token, url):
        from comtypes.client import CreateObject, GetModule

        self.api = GetModule("UIAutomationCore.dll")
        self.uia = CreateObject(self.api.CUIAutomation, interface=self.api.IUIAutomation)
        self.root = self.uia.ElementFromHandle(token >> 32)
        self.url = url

    def find(self, parent, kind, name=None):
        api = self.api
        cond = self.uia.CreatePropertyCondition(api.UIA_ControlTypePropertyId, kind)
        if name:
            cond = self.uia.CreateAndCondition(cond, self.uia.CreatePropertyCondition(api.UIA_NamePropertyId, name))
        return parent.FindFirst(api.TreeScope_Descendants, cond)

    def matches(self, doc):
        return (
            doc
            and not doc.CurrentIsOffscreen
            and doc.GetCurrentPropertyValue(self.api.UIA_ValueValuePropertyId) == self.url
        )

    def sample(self, can_play):
        api = self.api
        doc = self.find(self.root, api.UIA_DocumentControlTypeId)
        if not self.matches(doc):
            return None
        seek = self.find(doc, api.UIA_SliderControlTypeId, "Seek slider")
        if not seek:
            return None
        position = seek.GetCurrentPropertyValue(api.UIA_RangeValueValuePropertyId)
        if self.find(doc, api.UIA_ButtonControlTypeId, "Pause (k)"):
            return position if isinstance(position, (float, int)) else None
        if position != 0 or not can_play():
            return None
        play = self.find(doc, api.UIA_ButtonControlTypeId, "Play (k)")
        if play and play.CurrentIsEnabled and not play.CurrentIsOffscreen:
            pattern = play.GetCurrentPattern(api.UIA_InvokePatternId).QueryInterface(api.IUIAutomationInvokePattern)
            if self.matches(doc) and play.CurrentName == "Play (k)" and can_play():
                pattern.Invoke()
                return "started"
        return None


def _watch(token, url, stop, cancelled, deadline):
    import comtypes

    comtypes.CoInitializeEx()
    try:
        return _poll(Player(token, url), token, stop, cancelled, deadline)
    finally:
        comtypes.CoUninitialize()


def _poll(player, token, stop, cancelled, deadline):
    started = False
    previous = None

    def active():
        return (
            not cancelled.is_set()
            and not stop.stopped
            and time.monotonic() < deadline
            and native.foreground()[0] == token
        )

    def can_play():
        return not started and previous is None and active()

    while active():
        value = player.sample(can_play)
        if value == "started":
            started = True
        elif value is not None:
            if previous is not None and value > previous:
                return active()
            previous = value
        cancelled.wait(0.4)
    return False


async def verify(token, url, stop, seconds):
    if seconds <= 0 or not re.fullmatch(r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}", url):
        return False
    cancel = threading.Event()
    try:
        async with asyncio.timeout(seconds):
            return await asyncio.to_thread(_watch, token, url, stop, cancel, time.monotonic() + seconds)
    except Exception:
        # Missing accessibility support or a closed tab leaves playback unverified.
        return False
    finally:
        cancel.set()
