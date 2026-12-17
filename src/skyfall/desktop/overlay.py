"""Input-transparent annotations and a separate, explicit approval surface."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, cos, sin
import threading
import time
import re

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextDocument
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
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + 120)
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
    return out


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.marks = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.clear)

    def clear(self):
        self.timer.stop()
        self.marks.clear()
        self.hide()

    def add(self, command, frame, screen):
        if command.verb == "clear":
            self.clear()
            return
        output = next(
            (
                q
                for q in QApplication.screens()
                if abs(q.geometry().x() - screen.x) < 2 and abs(q.geometry().y() - screen.y) < 2
            ),
            None,
        )
        if not output:
            return
        self.setGeometry(output.geometry())
        args = project(command.args, frame, (screen.x, screen.y), output.devicePixelRatio())
        self.marks = (self.marks + [(command.verb, args)])[-24:]
        self.show()
        self.update()
        self.timer.start(15000 if command.verb == "answer" else 7000)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Segoe UI", 11))
        for verb, a in self.marks:
            p.save()
            x, y = a.get("x", 20), a.get("y", 100)
            color = QColor(a.get("color", "#2679ff"))
            if not color.isValid():
                color = QColor("#2679ff")
            p.setPen(QPen(color, 3))
            if verb in ("box", "highlight", "ellipse"):
                rect = QRectF(x, y, a["w"], a["h"])
                if verb == "ellipse":
                    p.drawEllipse(rect)
                else:
                    p.drawRoundedRect(rect, 8, 8)
            elif verb in ("circle", "step"):
                r = a.get("r", 16)
                if verb == "step":
                    p.setBrush(color)
                p.drawEllipse(QPointF(x, y), r, r)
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
            if a.get("text"):
                text = strip_links(str(a["text"]))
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
