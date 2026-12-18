"""Offline checks for the Windows music path. No browser or network required."""

import asyncio
import json

import pytest
from brain_host import as_brain_host

from skyfall import instant, youtube
from skyfall.act import backend
from skyfall.act.quartz import DryRunBackend
from skyfall.desktop import wire
from skyfall.desktop import playback
from test_handsfree import Monitor, approved
from test_voice_local import _fake_capture


@pytest.mark.parametrize("changed", [True, False])
def test_play_rechecks_the_watch_url_immediately_before_invoking(changed):
    from types import SimpleNamespace

    player = playback.Player.__new__(playback.Player)
    player.url = "https://www.youtube.com/watch?v=abcdefghijk"
    urls = iter([player.url, "https://example.org" if changed else player.url])
    calls = []
    player.api = SimpleNamespace(
        UIA_DocumentControlTypeId=1,
        UIA_SliderControlTypeId=2,
        UIA_ButtonControlTypeId=3,
        UIA_ValueValuePropertyId=4,
        UIA_RangeValueValuePropertyId=5,
        UIA_InvokePatternId=6,
        IUIAutomationInvokePattern=7,
    )
    player.root = object()
    doc = SimpleNamespace(CurrentIsOffscreen=False, GetCurrentPropertyValue=lambda _: next(urls))
    seek = SimpleNamespace(GetCurrentPropertyValue=lambda _: 0.0)
    pattern = SimpleNamespace(Invoke=lambda: calls.append("play"))
    button = SimpleNamespace(
        CurrentIsEnabled=True,
        CurrentIsOffscreen=False,
        CurrentName="Play (k)",
        GetCurrentPattern=lambda _: SimpleNamespace(QueryInterface=lambda _: pattern),
    )
    player.find = lambda parent, kind, name=None: {None: doc, "Seek slider": seek, "Play (k)": button}.get(name)
    player.sample(lambda: True)
    assert calls == ([] if changed else ["play"])


@pytest.mark.parametrize(
    "samples,expected,allowed",
    [
        (["started", None, 0, 1], True, [True, False, False, False]),
        ([0, 0, 0], False, [True, False, False]),
        ([1, 2], True, [True, False]),
    ],
)
def test_playback_requires_progress_and_never_retries(monkeypatch, samples, expected, allowed):
    import threading
    import time

    stop = approved().stop
    observed = []
    cancel = threading.Event()
    monkeypatch.setattr(cancel, "wait", lambda delay: None)
    monkeypatch.setattr(wire.native, "foreground", lambda: (101, None))

    class Player:
        def sample(self, can_play):
            if not samples:
                cancel.set()
                return None
            observed.append(can_play())
            return samples.pop(0)

    assert playback._poll(Player(), 101, stop, cancel, time.monotonic() + 2) is expected
    assert observed == allowed


def test_focus_change_stops_playback_before_invocation(monkeypatch):
    import threading
    import time

    windows = iter([101, 102, 102])
    monkeypatch.setattr(wire.native, "foreground", lambda: (next(windows), None))

    class Player:
        def sample(self, can_play):
            assert not can_play()

    assert not playback._poll(Player(), 101, approved().stop, threading.Event(), time.monotonic() + 2)


def page(video_id="abcdefghijk", artist=True):
    video = {
        "videoId": video_id,
        "title": {"runs": [{"text": "Here Comes the Sun (Remastered)"}]},
        "ownerText": {"runs": [{"text": "The Beatles"}]},
        "lengthText": {"simpleText": "3:05"},
        "ownerBadges": [{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_VERIFIED_ARTIST"}}] if artist else [],
    }
    section = {"itemSectionRenderer": {"contents": [{"adSlotRenderer": {}}, {"videoRenderer": video}]}}
    primary = {"sectionListRenderer": {"contents": [section]}}
    data = {"contents": {"twoColumnSearchResultsRenderer": {"primaryContents": primary}}}
    return "var ytInitialData = " + json.dumps(data) + ";"


def test_official_results_only():
    query = "Here Comes the Sun"
    assert youtube.select_video(page(), query) == "https://www.youtube.com/watch?v=abcdefghijk"
    assert youtube.select_video(page(artist=False), query) is None
    assert youtube.select_video(page("x&list=test"), query) is None
    assert youtube.select_video(page(), "Another song") is None
    assert youtube.select_video("consent page", query) is None


@pytest.mark.parametrize(
    "request_text",
    [
        "Hello, can you open YouTube and play the song, Here Comes the Sun?",
        "Play Here Comes the Sun on YouTube",
    ],
)
def test_voice_to_gated_watch_link(monkeypatch, request_text):
    as_brain_host(monkeypatch, "windows")
    _fake_capture(monkeypatch)
    monkeypatch.setattr("skyfall.desktop.session.SelectedScreen.grab", lambda *a: pytest.fail("unexpected screenshot"))
    recorder = DryRunBackend()
    monkeypatch.setattr(backend, "live_backend", lambda: recorder)
    calls = []

    async def resolve(url):
        query = youtube.song_query(url)
        assert query == "Here Comes the Sun"
        return youtube.select_video(page(), query)

    async def launch(url, stop):
        calls.append(url)
        return 101, "chrome"

    monkeypatch.setattr(youtube, "resolve", resolve)
    monkeypatch.setattr(wire.native, "launch", launch)
    monkeypatch.setattr("skyfall.server.session.get_provider", lambda *_: pytest.fail("unexpected planner"))
    s = approved()
    s.voice_monitor = Monitor(s.stop)
    s.task = request_text
    assert asyncio.run(s.run()) == 0
    assert calls == ["https://www.youtube.com/watch?v=abcdefghijk"]
    assert not recorder.posted


def test_do_not_convert_cancelled_or_sensitive_commands_into_queries():
    for phrase in [
        "open YouTube and play it, never mind",
        "Play password on YouTube",
        "Play music and send mail on YouTube",
    ]:
        assert instant.youtube_request(phrase) is None


def test_match_exact_song_and_artist_despite_malformed_or_ambiguous_results():
    data = json.loads(page().split(" = ")[1][:-1])
    items = data["contents"]["twoColumnSearchResultsRenderer"]["primaryContents"]["sectionListRenderer"]["contents"][0][
        "itemSectionRenderer"
    ]["contents"]
    base = items.pop()["videoRenderer"]
    items.extend([None, {"videoRenderer": {"videoId": "aaaaaaaaaaa"}}])
    for title, artist, code in [
        ("Hello Again", "Adele", "a"),
        ("Hello (Live)", "Adele", "b"),
        ("Hello", "Lionel Richie", "c"),
        ("Adele - Hello (Official Music Video)", "Adele", "d"),
        ("Beyoncé - Halo", "Beyoncé", "e"),
    ]:
        items.append(
            {
                "videoRenderer": dict(
                    base, videoId=code * 11, title={"runs": [{"text": title}]}, ownerText={"runs": [{"text": artist}]}
                )
            }
        )
    results = "var ytInitialData=" + json.dumps(data)
    assert youtube.select_video(results, "Hello") is None
    assert youtube.select_video(results, "Hello by Adele").endswith("d" * 11)
    assert youtube.select_video(results, "Halo by Beyonce").endswith("e" * 11)
    assert youtube.select_video(results, "Hello by Someone") is None
    assert youtube.select_video("var ytInitialData = {", "Hello") is None
    items.insert(
        0,
        {
            "videoRenderer": dict(
                base,
                videoId="fffffffffff",
                title={"runs": [{"text": "Hello"}]},
                ownerText={"runs": [{"text": "Lionel Richie"}]},
            )
        },
    )
    assert youtube.select_video("var ytInitialData=" + json.dumps(data), "Hello").endswith("f" * 11)


@pytest.mark.parametrize(
    "line",
    [
        'open "https://www.youtube.com/watch?v=abcdefghijk&list=bad"',
        'open "https://www.youtube.com/results?search_query=wrong"',
        'open "https://www.youtube.com/account"',
        "press win",
    ],
)
def test_launch_only_rejects_unrelated_input(line):
    client = wire.DesktopClient(approved(), None)
    client.launch_target = "https://www.youtube.com/results?search_query=music"
    client.playback = True
    with pytest.raises(RuntimeError, match="requested launch"):
        asyncio.run(client.apply({"line": line}))
