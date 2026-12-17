"""Discrete Set-of-Mark visual landmarks stamped on already-masked frames.

Runs locally on redacted screenshots (never before password/Privacy masking)
to detect text/control-like pixel runs and place high-contrast two-digit
badges (`01`..`80`) above each candidate without covering the underlying text.
Works with NumPy when installed and falls back to pure Pillow on minimal brains.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from PIL import Image, ImageDraw

try:
    import numpy as np
except ImportError:  # base install without local-stt extra
    np = None  # type: ignore[assignment]

# 5x7 bitmap digits matching a platform-independent compact tag renderer.
_DIGITS: tuple[tuple[int, ...], ...] = (
    (14, 17, 17, 17, 17, 17, 14),
    (4, 12, 4, 4, 4, 4, 14),
    (14, 17, 1, 2, 4, 8, 31),
    (30, 1, 1, 14, 1, 1, 30),
    (2, 6, 10, 18, 31, 2, 2),
    (31, 16, 16, 30, 1, 1, 30),
    (14, 16, 16, 30, 17, 17, 14),
    (31, 1, 2, 4, 8, 8, 8),
    (14, 17, 17, 14, 17, 17, 14),
    (14, 17, 17, 15, 1, 1, 14),
)

BADGE_W = 26
BADGE_H = 18
BADGE_BG = (176, 0, 110)
BADGE_FG = (255, 255, 255)
MAX_LANDMARKS = 80


@dataclass(frozen=True)
class LandmarkPoint:
    index: int
    x: int
    y: int
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class LandmarkResult:
    points: tuple[LandmarkPoint, ...]
    jpeg: bytes
    width: int
    height: int

    def resolve(self, index: int) -> tuple[int, int] | None:
        if 1 <= index <= len(self.points):
            p = self.points[index - 1]
            return p.x, p.y
        return None

    def summary(self) -> str:
        return ", ".join(f"[{p.index:02d}] @({p.x},{p.y})" for p in self.points)


def _iter_edge_rows_pillow(img: Image.Image) -> Iterator[list[int]]:
    width, height = img.size
    raw = memoryview(img.convert("RGB").tobytes())
    stride = width * 3
    for y in range(height):
        base = y * stride
        cols: list[int] = []
        pg = raw[base + 1]
        pb = raw[base + 2]
        off = base + 3
        for x in range(1, width):
            g = raw[off + 1]
            b = raw[off + 2]
            if abs(g - pg) >= 45 or abs(b - pb) >= 65:
                cols.append(x)
            pg = g
            pb = b
            off += 3
        yield cols


def _iter_edge_rows(source: Any) -> tuple[int, int, Iterator[list[int]]]:
    if isinstance(source, Image.Image):
        width, height = source.size
        if width < 2 or height < 22:
            return width, height, iter(())
        if np is not None:
            arr = np.array(source.convert("RGB"), dtype=np.int16)
            edge_mask = (np.abs(arr[:, 1:, 1] - arr[:, :-1, 1]) >= 45) | (np.abs(arr[:, 1:, 2] - arr[:, :-1, 2]) >= 65)
            return width, height, ((np.flatnonzero(edge_mask[y]) + 1).tolist() for y in range(height))
        return width, height, _iter_edge_rows_pillow(source)

    if np is not None and isinstance(source, np.ndarray) and source.ndim == 3 and source.shape[2] >= 3:
        height, width = source.shape[:2]
        if width < 2 or height < 22:
            return width, height, iter(())
        arr = source.astype(np.int16)
        edge_mask = (np.abs(arr[:, 1:, 1] - arr[:, :-1, 1]) >= 45) | (np.abs(arr[:, 1:, 2] - arr[:, :-1, 2]) >= 65)
        return width, height, ((np.flatnonzero(edge_mask[y]) + 1).tolist() for y in range(height))
    return 0, 0, iter(())


def detect_regions(source: Any) -> list[tuple[int, int, int, int, int]]:
    """Detect candidate horizontal text/control runs `(left, top, right, bottom, edges)`."""
    width, height, row_iter = _iter_edge_rows(source)
    if width < 2 or height < 22:
        return []

    rows: list[list[int]] = []
    active: list[list[int]] = []
    for y, cols in enumerate(row_iter):
        runs: list[tuple[int, int, int]] = []
        if cols:
            start = cols[0]
            end = start
            edges = 1
            for x in cols[1:]:
                if x - end > 10:
                    if edges >= 2:
                        runs.append((start, end, edges))
                    start = x
                    edges = 1
                else:
                    edges += 1
                end = x
            if edges >= 2:
                runs.append((start, end, edges))

        used: set[int] = set()
        next_active: list[list[int]] = []
        for r_start, r_end, r_edges in runs:
            matched = None
            for box in active:
                bid = id(box)
                if bid not in used and r_start <= box[2] and r_end >= box[0]:
                    matched = box
                    used.add(bid)
                    break
            if matched is not None:
                if r_start < matched[0]:
                    matched[0] = r_start
                if r_end > matched[2]:
                    matched[2] = r_end
                matched[3] = y
                matched[4] += r_edges
                next_active.append(matched)
            else:
                box = [r_start, y, r_end, y, r_edges]
                rows.append(box)
                next_active.append(box)
        active = next_active
        if len(rows) > 4000:
            return []

    filtered: list[tuple[int, int, int, int, int]] = []
    for left, top, right, bottom, edges in rows:
        w = right - left
        h = bottom - top
        if 14 <= w <= 260 and 7 <= h <= 42 and w > h * 1.2 and edges >= max(10, int(w * 0.55)) and top >= 20:
            filtered.append((left, top, right, bottom, edges))
    return filtered


def _stamp_badge(draw: ImageDraw.ImageDraw, left: int, top: int, num: int) -> None:
    draw.rectangle([left, top, left + BADGE_W - 1, top + BADGE_H - 1], fill=BADGE_BG)
    tens, ones = divmod(num, 10)
    for gy in range(7):
        py = top + 2 + gy * 2
        row_bits_tens = _DIGITS[tens][gy]
        row_bits_ones = _DIGITS[ones][gy]
        for col in range(5):
            if row_bits_tens & (16 >> col):
                px = left + 2 + col * 2
                draw.rectangle([px, py, px + 1, py + 1], fill=BADGE_FG)
            if row_bits_ones & (16 >> col):
                px = left + 14 + col * 2
                draw.rectangle([px, py, px + 1, py + 1], fill=BADGE_FG)


def annotate_landmarks(
    image_bytes: bytes,
    *,
    outline: bool = False,
    quality: int = 86,
) -> LandmarkResult | None:
    """Stamp numbered Set-of-Mark badges onto a masked JPEG/PNG frame."""
    if not image_bytes:
        return None
    with Image.open(BytesIO(image_bytes)) as img:
        out_img = img.convert("RGB")
        width, height = out_img.size
        if width < BADGE_W or height < 22:
            return None

    boxes = detect_regions(out_img)
    if not (2 <= len(boxes) <= MAX_LANDMARKS):
        return None

    placed: list[tuple[int, int, LandmarkPoint]] = []
    draw = ImageDraw.Draw(out_img)

    for left, top, right, bottom, _ in boxes:
        cx = (left + right) // 2
        cy = (top + bottom) // 2
        badge_left = cx - BADGE_W // 2
        badge_top = top - (BADGE_H + 2)
        if badge_left < 0 or badge_left + BADGE_W > width or badge_top < 0:
            continue
        if any(
            o_bot >= badge_top
            and o_top < badge_top + BADGE_H
            and o_left < badge_left + BADGE_W
            and o_right >= badge_left
            for (o_left, o_top, o_right, o_bot, _) in boxes
            if (o_left, o_top, o_right, o_bot) != (left, top, right, bottom)
        ):
            continue
        if any(abs(p_cx - cx) < BADGE_W + 1 and abs(p_top - badge_top) < BADGE_H + 1 for p_cx, p_top, _ in placed):
            continue
        idx = len(placed) + 1
        placed.append((cx, badge_top, LandmarkPoint(idx, cx, cy, left, top, right, bottom)))
        if outline:
            draw.rectangle(
                [max(0, left - 2), max(0, top - 2), min(width - 1, right + 2), min(height - 1, bottom + 2)],
                outline=BADGE_BG,
                width=1,
            )

    if len(placed) < 2:
        return None

    for _, badge_top, pt in placed:
        _stamp_badge(draw, pt.x - BADGE_W // 2, badge_top, pt.index)

    out_buf = BytesIO()
    out_img.save(out_buf, "JPEG", quality=quality)
    return LandmarkResult(
        points=tuple(pt for _, _, pt in placed),
        jpeg=out_buf.getvalue(),
        width=width,
        height=height,
    )
