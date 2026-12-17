"""Local OCR and accessibility label grounding (fail-closed, frame-cached).

Resolves quoted UI labels (`click "Search"`, `circle "Submit"`, etc.) against
live accessibility element tables first and falls back to local OCR (`tesseract`
or built-in Windows WinRT OCR on Windows). Ambiguous or missing matches raise
instead of guessing a target.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

from ..commands import element_name, quote
from ..elements import ElementTable

MAX_BOXES = 160
MAX_LABEL_LEN = 128
MIN_CONFIDENCE = 45.0
OCR_TIMEOUT_S = 6.5
DEFAULT_CACHE_TTL_S = 3.5
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]{2,6})?(?:\+[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]{2,6})?)*$")


class LabelNotFoundError(ValueError):
    """No visible label matched cleanly."""


class AmbiguousLabelError(ValueError):
    """Multiple controls matched the requested label."""


@dataclass(frozen=True)
class TextBox:
    text: str
    x: int
    y: int
    width: int
    height: int
    source: str = "ocr"

    @property
    def cx(self) -> int:
        return self.x + self.width // 2

    @property
    def cy(self) -> int:
        return self.y + self.height // 2


def validate_language(language: str) -> str:
    """Allow only safe Tesseract/WinRT language codes; no flags or paths."""
    if not isinstance(language, str):
        raise ValueError("Invalid OCR language code")
    lang = language.strip()
    if not lang or len(lang) > 32 or not _LANG_RE.fullmatch(lang):
        raise ValueError("Invalid OCR language code")
    return lang


def _clean_label(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).casefold()


def ax_boxes(table: ElementTable | dict | None) -> list[TextBox]:
    """Extract labeled pixel bounding boxes from a live `ax.elements` table."""
    if table is None:
        return []
    items = table.elements.values() if isinstance(table, ElementTable) else (table.get("elements") or [])
    out: list[TextBox] = []
    for el in items:
        if not isinstance(el, dict):
            continue
        if el.get("enabled") is False:
            continue
        label = (element_name(el) or "").strip()
        if not label:
            continue
        x, y, w, h = el.get("x"), el.get("y"), el.get("w"), el.get("h")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y, w, h)):
            continue
        if w <= 0 or h <= 0:
            continue
        out.append(TextBox(label[:MAX_LABEL_LEN], round(x), round(y), round(w), round(h), source="ax"))
    return out


def read_tesseract_tsv(tsv: str, width: int | None = None, height: int | None = None) -> list[TextBox]:
    """Parse Tesseract `tsv` output into merged horizontal label bounding boxes."""
    img_w = width or 0
    img_h = height or 0
    groups: dict[tuple[int, int, int], list[tuple[str, int, int, int, int]]] = {}
    for row in tsv.splitlines():
        fields = row.split("\t")
        if len(fields) < 12:
            continue
        try:
            nums = [float(v) for v in fields[:11]]
        except ValueError:
            continue
        level, _, block, para, line, _, x, y, w, h, conf = nums
        if not all(math.isfinite(v) for v in (level, x, y, w, h, conf)):
            continue
        if int(level) == 1:
            img_w = img_w or int(w)
            img_h = img_h or int(h)
            continue
        word = fields[11].strip()
        if int(level) != 5 or conf < MIN_CONFIDENCE or not word:
            continue
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            continue
        key = (int(block), int(para), int(line))
        groups.setdefault(key, []).append((word, int(x), int(y), int(w), int(h)))
    if img_w <= 0 or img_h <= 0:
        raise ValueError("OCR did not return valid image dimensions")

    def _pack(run: list[tuple[str, int, int, int, int]]) -> TextBox:
        left = min(item[1] for item in run)
        top = min(item[2] for item in run)
        right = min(img_w, max(item[1] + item[3] for item in run))
        bottom = min(img_h, max(item[2] + item[4] for item in run))
        label = " ".join(item[0] for item in run)[:MAX_LABEL_LEN]
        return TextBox(label, left, top, max(1, right - left), max(1, bottom - top), source="ocr")

    boxes: list[TextBox] = []
    for words in groups.values():
        run: list[tuple[str, int, int, int, int]] = []
        for word in words:
            if word[1] >= img_w or word[2] >= img_h:
                continue
            if run:
                _, px, _, pw, ph = run[-1]
                if word[1] - px - pw > max(18, int(ph * 1.8)):
                    boxes.append(_pack(run))
                    run = []
            run.append(word)
        if run:
            boxes.append(_pack(run))
    return [b for b in boxes if b.x < img_w and b.y < img_h][:MAX_BOXES]


def _overlaps(a: TextBox, b: TextBox) -> bool:
    return abs((a.x + a.width / 2) - (b.x + b.width / 2)) * 2 < (a.width + b.width) and abs(
        (a.y + a.height / 2) - (b.y + b.height / 2)
    ) * 2 < (a.height + b.height)


def merge_boxes(sparse: Sequence[TextBox], page: Sequence[TextBox]) -> list[TextBox]:
    """Fuse sparse (`--psm 11`) and page (`--psm 3`) OCR boxes without duplicates."""
    out = list(sparse)
    for item in page:
        if not any(_overlaps(existing, item) for existing in out):
            out.append(item)
        if len(out) >= MAX_BOXES:
            break
    return out[:MAX_BOXES]


def _clean_ocr_env() -> dict[str, str]:
    env: dict[str, str] = {"OMP_THREAD_LIMIT": "1", "LANG": "C.UTF-8"}
    for key in ("PATH", "LD_LIBRARY_PATH", "TESSDATA_PREFIX", "SYSTEMROOT", "WINDIR"):
        val = os.environ.get(key)
        if val:
            env[key] = val
    return env


def _run_tesseract(image: bytes, language: str, mode: str, width: int | None, height: int | None) -> list[TextBox]:
    exe = shutil.which("tesseract")
    if not exe:
        raise FileNotFoundError("tesseract executable not found")
    proc = subprocess.run(
        [exe, "stdin", "stdout", "-l", language, "--psm", mode, "tsv"],
        input=image,
        capture_output=True,
        timeout=OCR_TIMEOUT_S,
        check=False,
        shell=False,
        env=_clean_ocr_env(),
    )
    if proc.returncode != 0:
        raise RuntimeError("Local Tesseract OCR failed")
    return read_tesseract_tsv(proc.stdout.decode("utf-8", errors="replace"), width=width, height=height)


_WINRT_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType = WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $type) {
    $m = $asTask.MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}
$path = $env:SKYFALL_OCR_IMAGE
$langTag = $env:SKYFALL_OCR_LANG
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = $null
    if ($langTag -and $langTag -ne 'eng') {
        try {
            $lang = [Windows.Globalization.Language]::new($langTag)
            if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
            }
        } catch {
            $engine = $null
        }
    }
    if (-not $engine) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    }
    if (-not $engine) { throw 'Windows OCR engine unavailable' }
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $rows = @()
    foreach ($line in $result.Lines) {
        $words = @($line.Words)
        if ($words.Count -eq 0) { continue }
        $minX = [int][Math]::Floor(($words | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum)
        $minY = [int][Math]::Floor(($words | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum)
        $maxX = [int][Math]::Ceiling(($words | ForEach-Object { $_.BoundingRect.X + $_.BoundingRect.Width } | Measure-Object -Maximum).Maximum)
        $maxY = [int][Math]::Ceiling(($words | ForEach-Object { $_.BoundingRect.Y + $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum)
        $rows += @{ text = $line.Text; x = $minX; y = $minY; width = [Math]::Max(1, $maxX - $minX); height = [Math]::Max(1, $maxY - $minY) }
    }
    $rows | ConvertTo-Json -Compress
} finally {
    $stream.Dispose()
}
"""


def _run_winrt_ocr(image: bytes, language: str) -> list[TextBox]:
    if sys.platform != "win32":
        raise RuntimeError("Windows OCR is only available on Windows")
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        raise RuntimeError("PowerShell is unavailable for Windows OCR")
    lang_map = {"eng": "en-US", "en": "en-US", "fra": "fr-FR", "deu": "de-DE", "spa": "es-ES"}
    win_lang = lang_map.get(language.lower(), language)
    fd, tmp_path = tempfile.mkstemp(prefix="skyfall-ocr-", suffix=".img")
    try:
        os.close(fd)
        Path(tmp_path).write_bytes(image)
        env = _clean_ocr_env()
        env["SKYFALL_OCR_IMAGE"] = tmp_path
        env["SKYFALL_OCR_LANG"] = win_lang
        proc = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", _WINRT_OCR_SCRIPT],
            capture_output=True,
            timeout=OCR_TIMEOUT_S,
            check=False,
            shell=False,
            env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError("Windows local OCR failed")
        raw = proc.stdout.decode("utf-8", errors="replace").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        rows = [parsed] if isinstance(parsed, dict) else parsed
        out: list[TextBox] = []
        for item in rows[:MAX_BOXES]:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()[:MAX_LABEL_LEN]
            if not text:
                continue
            x, y = int(item.get("x", 0)), int(item.get("y", 0))
            w, h = int(item.get("width", 0)), int(item.get("height", 0))
            if w > 0 and h > 0:
                out.append(TextBox(text, max(0, x), max(0, y), w, h, source="winrt"))
        return out
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass  # best-effort temp file cleanup after WinRT OCR


def recognize_local_ocr(
    image: bytes,
    language: str = "eng",
    *,
    width: int | None = None,
    height: int | None = None,
) -> list[TextBox]:
    """Run local OCR on an already masked image (Tesseract fused passes, else WinRT on Windows)."""
    lang = validate_language(language)
    if shutil.which("tesseract"):
        sparse = _run_tesseract(image, lang, "11", width, height)
        page = _run_tesseract(image, lang, "3", width, height)
        return merge_boxes(sparse, page)
    if sys.platform == "win32":
        return _run_winrt_ocr(image, lang)
    raise RuntimeError("Local OCR unavailable. Install tesseract with language data.")


class OcrReader:
    """Short-lived SHA-256 frame cache for local OCR; never reuses stale digests."""

    def __init__(
        self,
        backend: Callable[..., list[TextBox] | Awaitable[list[TextBox]]] | None = None,
        *,
        ttl_s: float = DEFAULT_CACHE_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._backend = backend
        self._ttl_s = ttl_s
        self._clock = clock
        self._generation = 0
        self._last: tuple[str, str, float, list[TextBox]] | None = None

    def clear(self) -> None:
        self._generation += 1
        self._last = None

    async def scan(
        self,
        image: bytes,
        language: str = "eng",
        *,
        width: int | None = None,
        height: int | None = None,
    ) -> list[TextBox]:
        lang = validate_language(language)
        digest = hashlib.sha256(image).hexdigest()
        now = self._clock()
        if self._last is not None:
            last_digest, last_lang, until, cached = self._last
            if last_digest == digest and last_lang == lang and now < until:
                return list(cached)
        self.clear()
        turn = self._generation
        if self._backend is None:
            boxes = await asyncio.to_thread(recognize_local_ocr, image, lang, width=width, height=height)
        else:
            out = self._backend(image, lang)
            boxes = await out if asyncio.iscoroutine(out) else out
        if turn == self._generation:
            self._last = (digest, lang, self._clock() + self._ttl_s, list(boxes))
        return list(boxes)


def matching_labels(label: str, boxes: Sequence[TextBox]) -> list[TextBox]:
    """Case-insensitive, NFKC-normalized exact label matching."""
    needle = _clean_label(label)
    if not needle:
        return []
    return [b for b in boxes if _clean_label(b.text) == needle]


def resolve_label(
    label: str,
    gesture: str,
    *,
    ax: Sequence[TextBox] = (),
    ocr: Sequence[TextBox] = (),
    width: int,
    height: int,
) -> list[str]:
    """Resolve one unique label from AX first, then OCR, into gated Skyfall commands."""
    if width <= 0 or height <= 0:
        raise LabelNotFoundError("No screen frame yet.")
    clean = " ".join(label.split())
    matches = matching_labels(clean, ax)
    if not matches and ocr:
        matches = matching_labels(clean, ocr)
    if not matches:
        raise LabelNotFoundError(f'No matching label "{clean[:40]}" found on screen.')
    if len(matches) > 1:
        raise AmbiguousLabelError(f'Multiple controls match "{clean[:40]}"; point or be more specific.')
    box = matches[0]
    cx = max(0, min(width - 1, box.cx))
    cy = max(0, min(height - 1, box.cy))
    bx = max(0, min(width - 1, box.x))
    by = max(0, min(height - 1, box.y))
    bw = max(1, min(width - bx, box.width))
    bh = max(1, min(height - by, box.height))
    if gesture == "click":
        return [f"click {cx} {cy}"]
    if gesture == "double":
        return [f"double {cx} {cy}"]
    if gesture == "right":
        return [f"click {cx} {cy} right"]
    if gesture in ("circle", "mark"):
        r = max(14, min(max(bw, bh) // 2 + 8, max(width, height) // 4))
        if gesture == "circle":
            return [f"circle {cx} {cy} {r}"]
        return [f"circle {cx} {cy} {r}", f"point {cx} {cy} {quote(clean[:40])}"]
    if gesture == "highlight":
        return [f"highlight {bx} {by} {bw} {bh}"]
    if gesture == "point":
        return [f"point {cx} {cy} {quote(clean[:40])}"]
    raise ValueError(f"Unsupported label gesture: {gesture!r}")
