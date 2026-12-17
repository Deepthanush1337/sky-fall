"""Input-transparent annotations and a separate, explicit approval surface."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, cos, sin
import threading
import time
import re

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen, QTextDocument
from PySide6.QtWidgets import QApplication, QWidget, QPushButton, QLabel, QHBoxLayout

from ..draw import strip_links


@dataclass
class Approval:
    text: str
    ready: threading.Event = field(default_factory=threading.Event)
    expires: float = field(default_factory=lambda: time.monotonic() + 30)
    allow: bool = False

    def decide(self, yes=False):
        if not self.ready.is_set():
            self.allow = yes is True and time.monotonic() < self.expires
            self.ready.set()


FLAGS = (
    Qt.WindowType.Tool
    | Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.WindowDoesNotAcceptFocus
)


class Pill(QWidget):
    def __init__(self):
        super().__init__(None, FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(
            "QWidget {background:#15181f;color:white;font:14px 'Segoe UI'} QPushButton {background:#343945;border-radius:12px;padding:8px 12px} QPushButton#yes {background:#c9ebff;color:#0f2635}"
        )
        row = QHBoxLayout(self)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setWordWrap(True)
        self.text.setFixedWidth(315)
        row.addWidget(self.text)
        self.cancel = QPushButton("Cancel")
        self.now = QPushButton("Now")
        self.now.setObjectName("yes")
        for item in (self.cancel, self.now):
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            item.setAutoDefault(False)
            row.addWidget(item)
        self.cancel.clicked.connect(lambda: self.finish(False))
        self.now.clicked.connect(lambda: self.finish(True))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.request = None

    def show_request(self, request):
        self.finish(False)
        if request.ready.is_set():
            return
        self.request = request
        self.now.setEnabled(False)
        self.tick()
        if not self.request:
            return
        self.adjustSize()
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left() + 8, min(area.center().x() - self.width() // 2, area.right() - self.width() - 8))
        self.move(x, area.top() + 120)
        self.show()
        self.timer.start(150)

    def tick(self):
        r = self.request
        if r is None or r.ready.is_set() or time.monotonic() >= r.expires:
            self.finish(False)
            return
        seconds = r.expires - time.monotonic()
        self.now.setEnabled(seconds < 29.4)
        self.text.setText(r.text[:260] + ("…" if len(r.text) > 260 else ""))
        self.cancel.setText(f"Cancel  {int(seconds) + 1}s")

    def finish(self, yes):
        self.timer.stop()
        if self.request:
            self.request.decide(yes is True and self.now.isEnabled())
        self.request = None
        self.hide()

    def closeEvent(self, e):
        self.finish(False)
        e.accept()


def project(a, frame, origin, scale):
    d = frame.display
    sx, sy = d.width_pt / frame.width / scale, d.height_pt / frame.height / scale
    out = dict(a)
    for k in ("x", "x1", "x2", "y", "y1", "y2"):
        if k in a:
            out[k] = (
                (d.x - origin[0]) / scale + a[k] * sx if k.startswith("x") else (d.y - origin[1]) / scale + a[k] * sy
            )
    for k in ("w", "h", "r"):
        if k in a:
            out[k] = a[k] * (sy if k == "h" else sx)
    if "points" in a:
        out["points"] = [
            ((d.x - origin[0]) / scale + px * sx, (d.y - origin[1]) / scale + py * sy) for px, py in a["points"]
        ]
    if "moves" in a:
        out["moves"] = [(dx * sx, dy * sy) for dx, dy in a["moves"]]
    return out


def _resolve_element(verb, args, frame):
    el = args.get("element")
    if not verb.startswith("el_") or not isinstance(el, dict):
        return verb, args
    base = "point_at" if verb == "el_point" else verb[3:]
    out = {k: v for k, v in args.items() if k not in ("element", "el", "table")}
    cx, cy = el["x"] + el["w"] / 2, el["y"] + el["h"] / 2
    if base in ("box", "highlight", "ellipse"):
        out.update(x=el["x"], y=el["y"], w=el["w"], h=el["h"])
    elif base in ("circle", "step", "point_at"):
        out.update(x=cx, y=cy, r=max(14, min(el["w"], el["h"]) // 2 + 4))
    elif base == "arrow":
        x1 = cx - 56 if cx >= 70 else min(frame.width - 1, cx + 56)
        y1 = cy - 56 if cy >= 70 else min(frame.height - 1, cy + 56)
        out.update(x1=max(0, x1), y1=max(0, y1), x2=cx, y2=cy)
    elif base in ("label", "card", "answer"):
        out.update(x=el["x"], y=min(frame.height - 20, el["y"] + el["h"] + 8))
    return base, out


def _intersects(args, rect):
    x, y = args.get("x"), args.get("y")
    if x is None or y is None:
        x1, y1 = args.get("x1"), args.get("y1")
        if x1 is None or y1 is None:
            return False
        x2, y2 = args.get("x2", x1), args.get("y2", y1)
        return not (
            max(x1, x2) < rect[0]
            or min(x1, x2) > rect[0] + rect[2]
            or max(y1, y2) < rect[1]
            or min(y1, y2) > rect[1] + rect[3]
        )
    w, h = args.get("w", args.get("r", 20) * 2), args.get("h", args.get("r", 20) * 2)
    return not (x + w < rect[0] or x > rect[0] + rect[2] or y + h < rect[1] or y > rect[1] + rect[3])


def _screen_for_geometry(screen):
    if screen is None:
        return QApplication.primaryScreen()
    return next(
        (
            q
            for q in QApplication.screens()
            if abs(q.geometry().x() - screen.x) < 2 and abs(q.geometry().y() - screen.y) < 2
        ),
        None,
    )


MIN_AREA_PX = 32


def map_widget_rect_to_display(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    widget_w: int,
    widget_h: int,
    screen,
) -> tuple[int, int, int, int] | None:
    """Map local overlay drag coordinates onto physical/point display coordinates."""
    if widget_w <= 0 or widget_h <= 0 or screen is None or screen.width_pt <= 0 or screen.height_pt <= 0:
        return None
    lx0 = max(0.0, min(float(widget_w), min(x0, x1)))
    ly0 = max(0.0, min(float(widget_h), min(y0, y1)))
    lx1 = max(0.0, min(float(widget_w), max(x0, x1)))
    ly1 = max(0.0, min(float(widget_h), max(y0, y1)))
    gx = round(screen.x + lx0 * screen.width_pt / widget_w)
    gy = round(screen.y + ly0 * screen.height_pt / widget_h)
    gr = round(screen.x + lx1 * screen.width_pt / widget_w)
    gb = round(screen.y + ly1 * screen.height_pt / widget_h)
    w = max(0, min(round(screen.x + screen.width_pt) - gx, gr - gx))
    h = max(0, min(round(screen.y + screen.height_pt) - gy, gb - gy))
    if w < MIN_AREA_PX or h < MIN_AREA_PX:
        return None
    return int(gx), int(gy), int(w), int(h)


class AreaPicker(QWidget):
    """Translucent full-display rubber-band selector for scoped screen sharing."""

    picked = Signal(object)
    cancelled = Signal()

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._target_screen = None
        self._origin = None
        self._current = None
        self._hint = "Drag a screen area (at least 32x32 px) · Esc to cancel"

    def open_for(self, screen):
        self._target_screen = screen
        self._origin = None
        self._current = None
        self._hint = "Drag a screen area (at least 32x32 px) · Esc to cancel"
        output = _screen_for_geometry(screen)
        if output is None:
            screens = QApplication.screens()
            idx = getattr(screen, "display_id", 1) - 1
            output = screens[idx] if 0 <= idx < len(screens) else QApplication.primaryScreen()
        if output is not None:
            self.setGeometry(output.geometry())
        self.show()
        self.raise_()
        self.activateWindow()

    def cancel(self):
        self._origin = None
        self._current = None
        self.hide()
        self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position()
            self._current = event.position()
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self.cancel()

    def mouseMoveEvent(self, event):
        if self._origin is not None:
            self._current = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._origin is not None:
            end = event.position()
            rect = map_widget_rect_to_display(
                self._origin.x(),
                self._origin.y(),
                end.x(),
                end.y(),
                self.width(),
                self.height(),
                self._target_screen,
            )
            self._origin = None
            self._current = None
            if rect is None:
                self._hint = "Select at least 32x32 px · Drag again or press Esc"
                self.update()
                return
            self.hide()
            self.picked.emit(rect)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setClipRect(self.rect())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(15, 22, 36, 95))
        if self._origin is not None and self._current is not None:
            x0 = min(self._origin.x(), self._current.x())
            y0 = min(self._origin.y(), self._current.y())
            w = abs(self._current.x() - self._origin.x())
            h = abs(self._current.y() - self._origin.y())
            box = QRectF(x0, y0, w, h)
            p.setBrush(QColor(116, 196, 255, 40))
            p.setPen(QPen(QColor("#74c4ff"), 2))
            p.drawRect(box)
            mapped = map_widget_rect_to_display(
                self._origin.x(),
                self._origin.y(),
                self._current.x(),
                self._current.y(),
                self.width(),
                self.height(),
                self._target_screen,
            )
            if mapped is not None:
                tag = f"{mapped[2]} × {mapped[3]}"
                p.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
                p.setPen(QColor("#f7faff"))
                p.drawText(QRectF(x0 + 6, max(4.0, y0 - 22), 140, 20), tag)
        p.setFont(QFont("Segoe UI", 11))
        banner = QRectF(max(12.0, self.width() / 2 - 210), 18, min(420.0, self.width() - 24), 34)
        p.setBrush(QColor(21, 24, 31, 225))
        p.setPen(QPen(QColor("#74c4ff"), 1))
        p.drawRoundedRect(banner, 10, 10)
        p.setPen(QColor("#f7faff"))
        p.drawText(banner, Qt.AlignmentFlag.AlignCenter, self._hint)
        p.end()


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.marks = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._expire)

    def clear(self):
        self.timer.stop()
        self.marks.clear()
        self.hide()

    def _expire(self):
        self.marks = [(v, a) for v, a in self.marks if a.get("keep")]
        if not self.marks:
            self.clear()
        else:
            self.timer.stop()
            self.update()

    def add(self, command, frame, screen):
        if command.verb == "clear":
            self.clear()
            return
        output = _screen_for_geometry(screen)
        if not output:
            return
        self.setGeometry(output.geometry())
        verb, resolved = _resolve_element(command.verb, command.args, frame)
        origin = (output.geometry().x(), output.geometry().y()) if screen is None else (screen.x, screen.y)
        args = project(resolved, frame, origin, output.devicePixelRatio())
        if verb == "erase":
            if mark_id := args.get("id"):
                self.marks = [(v, a) for v, a in self.marks if a.get("id") != mark_id]
            elif all(k in args for k in ("x", "y", "w", "h")):
                box = (args["x"], args["y"], args["w"], args["h"])
                self.marks = [(v, a) for v, a in self.marks if not _intersects(a, box)]
            if not self.marks:
                self.clear()
            else:
                self.update()
            return
        if mark_id := args.get("id"):
            self.marks = [(v, a) for v, a in self.marks if a.get("id") != mark_id]
        self.marks = (self.marks + [(verb, args)])[-24:]
        self.show()
        self.update()
        if not args.get("keep"):
            self.timer.start(15000 if verb == "answer" else 7000)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setClipRect(self.rect())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Segoe UI", 11))
        for verb, a in self.marks:
            p.save()
            x, y = a.get("x", 20), a.get("y", 100)
            color = QColor(a.get("color", "#2679ff"))
            if not color.isValid():
                color = QColor("#2679ff")
            width = max(1, min(24, int(a.get("width", 14 if verb == "marker" else 3))))
            p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            if verb in ("box", "highlight", "ellipse"):
                rect = QRectF(x, y, a["w"], a["h"])
                if verb == "ellipse":
                    p.drawEllipse(rect)
                else:
                    p.drawRoundedRect(rect, 8, 8)
            elif verb in ("circle", "step", "point_at"):
                r = a.get("r", 16)
                if verb == "step":
                    p.setBrush(color)
                elif verb == "point_at":
                    fill = QColor(color)
                    fill.setAlpha(45)
                    p.setBrush(fill)
                p.drawEllipse(QPointF(x, y), r, r)
                if verb == "point_at":
                    p.setBrush(color)
                    p.drawEllipse(QPointF(x, y), 4, 4)
                if verb == "step":
                    p.setPen(Qt.GlobalColor.white)
                    p.drawText(QRectF(x - r, y - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, str(a["n"]))
            elif verb in ("arrow", "line"):
                start, end = QPointF(a["x1"], a["y1"]), QPointF(a["x2"], a["y2"])
                p.drawLine(start, end)
                if verb == "arrow":
                    angle = atan2(end.y() - start.y(), end.x() - start.x())
                    for side in (-0.5, 0.5):
                        p.drawLine(end, end - QPointF(16 * cos(angle + side), 16 * sin(angle + side)))
            elif verb == "stroke" and a.get("points"):
                pts = a["points"]
                path = QPainterPath(QPointF(pts[0][0], pts[0][1]))
                for px, py in pts[1:]:
                    path.lineTo(px, py)
                p.drawPath(path)
            elif verb in ("pen", "marker") and a.get("moves"):
                if verb == "marker":
                    mark_color = QColor(color)
                    mark_color.setAlpha(96)
                    p.setPen(
                        QPen(
                            mark_color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
                        )
                    )
                cx, cy = float(x), float(y)
                path = QPainterPath(QPointF(cx, cy))
                for dx, dy in a["moves"]:
                    cx += dx
                    cy += dy
                    path.lineTo(cx, cy)
                p.drawPath(path)
            caption = a.get("text") or a.get("label")
            if caption:
                text = strip_links(str(caption))
                doc = QTextDocument()
                doc.setDefaultFont(p.font())
                doc.setDefaultStyleSheet("body {color:#101a2c;}")
                if verb == "answer":
                    doc.setMarkdown(
                        re.sub(r"[<>!]", "", text),
                        QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                        | QTextDocument.MarkdownFeature.MarkdownNoHTML,
                    )
                else:
                    doc.setPlainText(text)
                doc.setTextWidth(min(440, max(100, self.width() - 56), doc.idealWidth() + 8))
                w, h = doc.size().width() + 24, min(doc.size().height() + 18, self.height() - 28)
                x = max(8, min(x, self.width() - w - 8))
                y = max(8, min(y, self.height() - h - 8))
                p.setBrush(QColor("#f7faff"))
                p.setPen(QPen(color, 2))
                p.drawRoundedRect(QRectF(x, y, w, h), 12, 12)
                p.translate(x + 12, y + 9)
                doc.drawContents(p, QRectF(0, 0, w - 24, h - 18))
            p.restore()
        p.end()
