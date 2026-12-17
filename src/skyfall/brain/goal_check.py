"""Outcome-level verification helpers for save/receipt sensitive tasks."""

from __future__ import annotations

from collections.abc import Sequence
import re
import unicodedata

_ASKS_SAVE = re.compile(
    r"保存|导出|儲存|匯出|"
    r"\b(?:click|press|select|tap)\s+(?:the\s+)?[\"'“]?(?:save|export)\b"
    r"|\b(?:and|then|please)\s+(?:save|export)\b"
    r"|(?:^|[.!?]\s+)(?:save|export)\b"
    r"|\b(?:save|export)\s+(?:the|this|a|my|your|draft|agenda|note|file|document|report|changes?)\b",
    re.I,
)
_LEAVES_UNSAVED = re.compile(
    r"(?:不要|无需|不用|别|不必)(?:保存|导出|儲存|匯出)|"
    r"\b(?:unsaved|without saving|do not save|don['’]t save|skip (?:the )?sav(?:e|ing))\b",
    re.I,
)
_SAVED_STATUS = re.compile(
    r"已保存|已儲存|保存成功|导出成功|匯出成功|\bsaved\b|\breceipt\s+(?:#|[A-Z]+-)?\d+\b|\bsave(?:d)? successfully\b",
    re.I,
)
_UNSAVED_STATUS = re.compile(
    r"未保存|未儲存|保存失败|儲存失敗|导出失败|匯出失敗|"
    r"\b(?:not|never)\s+saved\b|\bunsaved(?:\s+changes)?\b|\bsave failed\b|[—-]\s*modified\b|^\*\s*\S",
    re.I,
)


def requires_save(goal: str | Sequence[str]) -> bool:
    """True if the latest save/unsaved directive in `goal` requires saving."""
    requests = [goal] if isinstance(goal, str) else [str(item) for item in goal if isinstance(item, str)]
    last_directive: str | None = None
    for req in requests:
        for m in re.finditer(f"{_ASKS_SAVE.pattern}|{_LEAVES_UNSAVED.pattern}", req, re.I):
            last_directive = m.group(0)
    return bool(last_directive and not _LEAVES_UNSAVED.search(last_directive))


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def visible_save_status(texts: Sequence[str]) -> str:
    """Inspect visible AX/OCR strings: return `'unsaved'`, `'saved'`, or `'unknown'`."""
    normalized = [_norm(t) for t in texts if isinstance(t, str) and t.strip()]
    if any(_UNSAVED_STATUS.search(t) for t in normalized):
        return "unsaved"
    if any(_SAVED_STATUS.search(t) for t in normalized):
        return "saved"
    return "unknown"
