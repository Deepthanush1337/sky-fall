import asyncio

import pytest

from skyfall.brain.goal_check import requires_save, visible_save_status
from skyfall.cli import build_parser, _config_from_args
from test_brain import make


@pytest.mark.parametrize("reply,allowed", [("[301,205]", True), ("[555,202]", False), ("null", False), ("bad", False)])
def test_blind_review(reply, allowed):
    brain, provider, backend, _ = make("", review_clicks=True, max_turns=1)
    calls = []

    async def stream(messages, images, max_tokens):
        if max_tokens == 32:
            calls.append((messages, images))
            yield reply
        else:
            yield 'click 300 200\ntype "after"\ndone "ok"\n'

    provider.stream = stream
    asyncio.run(brain.run("Select File"))
    assert len(calls) == 1
    messages, images = calls[0]
    assert "300" not in str(messages) and "Select File" in str(messages)
    assert images == [brain.ring.newest()]
    assert any(e.kind == "mouse_down" for e in backend.posted) is allowed
    if not allowed:
        assert not backend.posted


def test_config_flags():
    args = build_parser().parse_args(["serve", "--local-ocr", "--landmarks", "--no-goal-check", "--review-clicks"])
    cfg = _config_from_args(args)
    assert cfg.local_ocr and cfg.use_landmarks and not cfg.goal_check and cfg.review_clicks


def test_save_localization():
    assert requires_save("请保存文档")
    assert not requires_save(["请保存文档", "不要保存"])
    assert visible_save_status(["已保存", "未保存"]) == "unsaved"
    assert visible_save_status(["保存成功"]) == "saved"


def test_review_stops_if_target_changes_during_second_call():
    from dataclasses import replace

    brain, provider, backend, _ = make("", review_clicks=True, max_turns=1)

    async def stream(messages, images, max_tokens):
        if max_tokens == 32:
            brain.ring.push(replace(images[0], display=None))
            yield "[300,200]"
        else:
            yield 'click 300 200\ndone "ok"\n'

    provider.stream = stream
    asyncio.run(brain.run("Select File"))
    assert not backend.posted


def test_save_check_reads_local_ocr_and_focus(monkeypatch):
    from skyfall.grounding.ocr import TextBox, OcrReader

    brain, _, _, _ = make("", goal_check=True, local_ocr=True, dry_run=False)
    brain.task = "Save the report"

    readers = []

    async def scan(reader, *args, **kwargs):
        readers.append(reader)
        return [TextBox("未保存", 1, 2, 3, 4)]

    monkeypatch.setattr(OcrReader, "scan", scan)
    assert asyncio.run(brain._goal_save_unsaved())
    assert asyncio.run(brain._goal_save_unsaved())
    assert len(readers) == 2 and readers[0] is readers[1]
    brain.cfg.local_ocr = False
    brain.client_focus = lambda: {"title": "Unsaved changes"}
    assert asyncio.run(brain._goal_save_unsaved())


def test_review_uses_configured_second_provider_and_vetoes_mismatch():
    from skyfall.providers.fake import FakeProvider

    cfg = _config_from_args(
        build_parser().parse_args(["serve", "--review-clicks", "--review-provider", "ollama:review"])
    )
    assert cfg.review_provider == "ollama:review"
    brain, planner, backend, _ = make("click 300 200", review_clicks=True, max_turns=1)
    brain.reviewer = FakeProvider(script=["[5,5]"])
    asyncio.run(brain.run("Click File"))
    assert len(brain.reviewer.calls) == 1 and len(planner.calls) == 1
    assert not backend.posted
