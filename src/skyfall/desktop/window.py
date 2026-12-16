"""Native Qt workspace. All capture, speech, and inference run off the UI thread."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QSizePolicy,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..audio import local_speech
from ..capture.displays import list_displays
from ..config import load_config, split_spec
from ..redact import redact
from .session import DEMO, MODELS, VOICE_MODEL, Session, dictate

ASSETS = Path(__file__).parent
ICONS = {
    "task": "M4 8V4h4m8 0h4v4m0 8v4h-4M8 20H4v-4M9 12h6m-3-3v6",
    "history": "M3 11a9 9 0 1 1 2.5 7M3 5v6h6m3-4v5l3 2",
    "mic": "M9 5a3 3 0 1 1 6 0v7a3 3 0 1 1-6 0ZM5 11a7 7 0 1 0 14 0M12 18v4m-3 0h6",
    "play": "M6 4l13 8-13 8Z",
    "shield": "M12 2 4 5v6q0 7 8 11 8-4 8-11V5ZM9 12l2 2 4-5",
    "arrow": "M5 12h14m-6-6 6 6-6 6",
}


def icon(name, color="#31578c"):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="none" d="{ICONS[name]}"/></svg>'
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(image)


def label(text, style="muted"):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(style)
    item.setWordWrap(True)
    return item


def button(text, action, symbol="", style=""):
    item = QPushButton(text)
    item.setObjectName(style)
    if symbol:
        item.setIcon(icon(symbol, "white" if style == "primary" else "#31578c"))
        item.setIconSize(QSize(19, 19))
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.clicked.connect(action)
    return item


def row(parent, *widgets):
    layout = QHBoxLayout()
    layout.setSpacing(10)
    parent.addLayout(layout)
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


class Horizon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(134)
        self.art = QSvgRenderer(str(ASSETS / "horizon.svg"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 0, 0, 8)
        layout.setSpacing(4)
        layout.addStretch()
        layout.addWidget(label("New task", "heroTitle"))
        layout.addWidget(label("Start with a preview or let Skyfall act.", "heroText"))
        layout.addStretch()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(self.rect().toRectF(), 16, 16)
        painter.setClipPath(clip)
        self.art.render(painter, self.rect().toRectF())
        painter.end()


class Worker(QThread):
    message = Signal(str)

    def __init__(self, work):
        super().__init__()
        self.work = work
        self.error = ""
        self.value = None

    def run(self):
        try:
            self.value = self.work()
        except Exception as exc:
            self.error = redact(str(exc)) or type(exc).__name__


class Workspace(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("Skyfall")
        self.setWindowIcon(QIcon(str(ASSETS / "mark.svg")))
        self.setStyleSheet((ASSETS / "style.qss").read_text(encoding="utf-8").replace("@assets", ASSETS.as_posix()))
        self.resize(1000, 720)
        self.setMinimumSize(740, 480)
        self.worker = None
        self.closing = False
        self.session = None
        self.records = []
        self.draft = ""
        self.default = "Ollama"
        self.pages = QStackedWidget()
        self.nav = []
        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(195)
        body.addWidget(rail)
        body.addWidget(self.pages, 1)
        menu = QVBoxLayout(rail)
        menu.setContentsMargins(14, 28, 14, 22)
        menu.setSpacing(6)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(36, 36))
        row(menu, mark, label("Skyfall", "brand"), None)
        menu.addSpacing(28)
        for i, (name, symbol) in enumerate([("Workspace", "task"), ("History", "history"), ("Voice setup", "mic")]):
            nav = button(name, lambda checked=False, i=i: self.show_page(i), symbol, "nav")
            nav.setCheckable(True)
            menu.addWidget(nav)
            self.nav.append(nav)
        menu.addStretch()
        shield = QLabel()
        shield.setPixmap(icon("shield", "#0d7575").pixmap(18, 18))
        row(menu, shield, label("Session only", "status"), None)
        menu.addWidget(label("History clears on exit."))
        menu.addSpacing(10)
        menu.addWidget(label(f"Skyfall  {__version__}"))
        self.build_task()
        self.build_history()
        self.build_voice()
        self.show_page(0)
        self.provider_changed()
        QShortcut("Ctrl+Return", self, activated=self.submit)
        QShortcut("Ctrl+M", self, activated=self.record)
        QShortcut("Escape", self, activated=self.cancel)

    def page(self):
        area = QScrollArea()
        area.setWidgetResizable(True)
        pane = QWidget()
        pane.setObjectName("page")
        area.setWidget(pane)
        self.pages.addWidget(area)
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(12)
        return layout

    def show_page(self, i):
        self.pages.setCurrentIndex(i)
        for idx, nav in enumerate(self.nav):
            nav.setChecked(idx == i)
        if i == 2:
            self.voice_status()

    def build_task(self):
        pane = self.page()
        pane.addWidget(Horizon())
        self.provider = QComboBox()
        self.provider.setAccessibleName("Provider")
        self.provider.addItems(MODELS.keys())
        self.model = QLineEdit()
        self.model.setAccessibleName("Model ID")
        self.model.setPlaceholderText("Model ID")
        self.mode = QComboBox()
        self.mode.setAccessibleName("Control mode")
        self.mode.addItems(["Preview", "Drive"])
        self.mode.setToolTip("Preview posts no input. Drive can move the mouse and type.")
        self.display = QComboBox()
        self.display.setAccessibleName("Screen to share")
        self.display.setMinimumContentsLength(6)
        self.display.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.refresh_displays()
        pane.addSpacing(2)
        row(pane, label("Model and mode", "heading"), None, self.mode)
        controls = row(pane, self.provider, self.model, self.display)
        controls.setStretch(1, 1)
        self.scope = label("")
        pane.addWidget(self.scope)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Task draft")
        self.editor.setMinimumHeight(90)
        self.editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.editor.setMaximumHeight(168)
        self.editor.setPlaceholderText("Describe what you want to do on this screen…")
        pane.addWidget(self.editor, 2)
        self.mic = button("Dictate", self.record, "mic")
        self.mic.setToolTip("Dictate a local draft (Ctrl+M)")
        self.custom = button("Use my own task", self.use_model, "arrow")
        self.go = button("Run demo", self.submit, "play", "primary")
        self.go.setToolTip("Start (Ctrl+Enter)")
        self.stop = button("Stop", self.cancel, style="stop")
        self.stop.hide()
        row(pane, self.mic, self.custom, None, self.stop, self.go)
        self.state = label("Ready", "status")
        row(pane, label("Activity", "heading"), None, self.state)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setAccessibleName("Current activity")
        self.log.setMaximumBlockCount(300)
        self.log.setMinimumHeight(86)
        self.log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.log.setPlaceholderText("Your plan and any safety checks will appear here.")
        pane.addWidget(self.log, 3)
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self._demo = False
        self.models = dict(MODELS)
        try:
            configured = load_config().provider
            for name, spec in MODELS.items():
                if spec != DEMO and split_spec(spec)[0] == split_spec(configured)[0]:
                    self.models[name] = configured
                    self.default = name
        except ValueError as exc:
            self.log.setPlainText(redact(str(exc)))
        self.previous = ""
        self.editor.textChanged.connect(self.mark_previous)
        self.model.textChanged.connect(self.mark_previous)
        self.display.currentIndexChanged.connect(self.mark_previous)
        self.mode.currentIndexChanged.connect(self.mark_previous)

    def mark_previous(self):
        if not self.worker and self.log.toPlainText():
            self.state.setText("Previous activity")

    def refresh_displays(self):
        previous = self.display.currentData()
        had_selection = self.display.count() > 0
        self.display.blockSignals(True)
        self.display.clear()
        try:
            for i, screen in enumerate(list_displays(), 1):
                self.display.addItem(f"Display {i}", screen)
                self.display.setItemData(
                    i - 1, f"{int(screen.width_pt)} × {int(screen.height_pt)}", Qt.ItemDataRole.ToolTipRole
                )
        except Exception:
            pass
        if not self.display.count():
            self.display.addItem("No displays")
        elif had_selection:
            self.display.setPlaceholderText("Select display")
            match = next((i for i in range(self.display.count()) if self.display.itemData(i) == previous), -1)
            self.display.setCurrentIndex(match)
        self.display.blockSignals(False)

    def provider_changed(self):
        if self.previous and not self._demo:
            self.models[self.previous] = self.spec()
        if not self._demo:
            self.draft = self.editor.toPlainText()
        self.previous = self.provider.currentText()
        spec = self.models[self.previous]
        self._demo = spec == DEMO
        self.log.clear()
        self.state.setText("Ready")
        self.mode.setCurrentIndex(0)
        self.mode.setVisible(not self._demo)
        self.mode.setEnabled(not self._demo)
        self.model.setVisible(not self._demo)
        self.display.setVisible(not self._demo)
        self.model.setText(split_spec(spec)[1])
        self.editor.setReadOnly(self._demo)
        self.editor.setPlainText(
            "Click the center of the sample screen and type “hello from Skyfall”." if self._demo else self.draft
        )
        self.custom.setVisible(self._demo)
        self.mic.setVisible(not self._demo)
        self.mode_changed()

    def mode_changed(self):
        if self._demo:
            tip, action = "Scripted example. No screen capture, network requests or real clicks.", "Run demo"
        elif self.mode.currentIndex():
            tip, action = (
                "Shares the entire selected display and can control your PC. Press Esc twice to stop.",
                "Review drive",
            )
        else:
            tip, action = (
                "Shares the entire selected display with your model. No mouse or keyboard input.",
                "Preview task",
            )
        self.scope.setText(tip)
        self.go.setText(action)

    def spec(self):
        return (
            DEMO if self._demo else split_spec(MODELS[self.provider.currentText()])[0] + ":" + self.model.text().strip()
        )

    def use_model(self):
        self.provider.setCurrentText(self.default)
        self.editor.setFocus()

    def build_history(self):
        pane = self.page()
        row(pane, label("History", "title"), None, button("Clear history", self.clear))
        pane.addWidget(label("Last 20 tasks in this session. Reusing a task opens a draft in Preview."))
        self.history = QComboBox()
        self.history.setAccessibleName("Recent tasks")
        self.history.setMinimumContentsLength(15)
        self.history.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        pane.addWidget(self.history)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Run details")
        self.details.setPlaceholderText("Run a task to see its activity here.")
        pane.addWidget(self.details)
        self.reuse = button("Reuse task", self.recall, "arrow")
        self.reuse.setEnabled(False)
        row(pane, None, self.reuse)
        self.history.currentIndexChanged.connect(self.view_record)

    def view_record(self, index):
        self.details.setPlainText(self.records[index][2] if index >= 0 else "")
        self.reuse.setEnabled(index >= 0)

    def clear(self):
        self.records.clear()
        self.history.clear()
        self.details.clear()
        self.log.clear()
        self.state.setText("Ready")

    def recall(self):
        name, task, _, spec = self.records[self.history.currentIndex()]
        self.provider.setCurrentText(name)
        self.model.setText(split_spec(spec)[1])
        self.mode.setCurrentIndex(0)
        if not self._demo:
            self.editor.setPlainText(task)
        self.show_page(0)

    def build_voice(self):
        pane = self.page()
        pane.addWidget(label("On-device dictation", "title"))
        pane.addWidget(
            label(
                "Record up to one minute. Skyfall adds the transcript to your draft so you can edit it before sharing. Audio stays in memory and never goes to the planner."
            )
        )
        pane.addSpacing(16)
        pane.addWidget(label("Whisper Small", "heading"))
        self.voice_info = label("")
        pane.addWidget(self.voice_info)
        self.install = button("Download model", self.install_voice, style="primary")
        self.cancel_install = button("Cancel", self.cancel)
        self.cancel_install.hide()
        row(pane, self.install, self.cancel_install, None)
        self.voice_log = label("")
        pane.addWidget(self.voice_log)
        self.instructions = QPlainTextEdit()
        self.instructions.setReadOnly(True)
        self.instructions.setAccessibleName("Install voice dependencies")
        self.instructions.setPlainText(
            '# In the Skyfall folder, with the environment active\npython -m pip install -e ".[desktop,voice,local-stt]"'
        )
        self.instructions.setFixedHeight(78)
        pane.addWidget(self.instructions)
        pane.addStretch()

    def voice_status(self):
        ready = (
            local_speech.python_supported()
            and local_speech.runtime_available()
            and find_spec("sounddevice") is not None
        )
        self.instructions.setVisible(not ready)
        self.install.setEnabled(ready)
        if not ready:
            tip = "Use Python 3.12 or 3.13. Run this command in the Skyfall checkout, then restart the app."
        elif local_speech.installed(VOICE_MODEL):
            tip = "Ready. Click Dictate or press Ctrl+M. Press it again to finish, or Esc to discard."
        else:
            tip = "Download about 250 MB from Hugging Face. Skyfall verifies each file before use."
        self.voice_info.setText(tip)
        self.install.setText("Dictate a draft" if ready and local_speech.installed(VOICE_MODEL) else "Download model")

    def install_voice(self):
        if self.worker:
            return
        if local_speech.installed(VOICE_MODEL):
            self.show_page(0)
            self.record()
            return

        def progress(fraction):
            if self.discard.is_set():
                raise RuntimeError("Download cancelled.")
            self.worker.message.emit(f"Downloading  {fraction:.0%}")

        self.voice_log.setText("Connecting…")
        self.begin("install", lambda: local_speech.install(VOICE_MODEL, progress))

    def record(self):
        if self.worker:
            if self.operation == "voice":
                self.finish.set()
                self.mic.setEnabled(False)
                self.state.setText("Transcribing…")
            return
        if local_speech.problem(VOICE_MODEL) or find_spec("sounddevice") is None:
            self.show_page(2)
            return
        self.show_page(0)
        if self._demo:
            self.use_model()
        self.state.setText("Listening · up to 60 seconds")
        self.mic.setText("Finish dictation")
        self.begin("voice", lambda: asyncio.run(dictate(self.finish, self.discard, load_config().stt_language)))

    def submit(self):
        if self.worker or self.pages.currentIndex() != 0:
            return
        try:
            session = Session(
                load_config(),
                self.spec(),
                self.editor.toPlainText(),
                self.display.currentIndex() + 1,
                bool(self.mode.currentIndex()),
                self.activity,
            )
            if not session.demo:
                screen = self.display.currentData()
                if screen is None:
                    self.refresh_displays()
                    raise ValueError("Check your display connection and try again.")
                session.select_screen(screen)
                detail = (
                    "Drive can move the pointer and type. Press Esc twice to stop. Finish protected steps yourself."
                    if session.live
                    else "Preview never posts mouse or keyboard input."
                )
                box = QMessageBox(self)
                box.setWindowTitle("Authorize Drive" if session.live else "Share your screen?")
                box.setTextFormat(Qt.TextFormat.PlainText)
                box.setText(
                    f"Send your task and full frames of {self.display.currentText()} ({int(screen.width_pt)} × {int(screen.height_pt)}) to {session.destination} for {session.cfg.provider}?"
                )
                box.setInformativeText(detail + " Skyfall will minimize during capture.")
                box.setStandardButtons(QMessageBox.StandardButton.Cancel)
                allow = box.addButton(
                    "Share and drive" if session.live else "Share and preview", QMessageBox.ButtonRole.AcceptRole
                )
                box.setDefaultButton(QMessageBox.StandardButton.Cancel)
                box.exec()
                if box.clickedButton() != allow:
                    return
                self.showMinimized()
            self.session = session
            self.log.clear()
            self.step = 0
            self.state.setText("Running")
            self.begin("task", lambda: asyncio.run(session.run()))
        except Exception as exc:
            self.state.setText("Check setup")
            self.log.setPlainText(redact(str(exc)))

    def activity(self, line):
        self.worker.message.emit(line)

    def show_message(self, line):
        if self.operation == "install":
            self.voice_log.setText(line)
        elif line.startswith(
            (
                "cmd ",
                "result:",
                "provider error:",
                "capture unavailable:",
                "provider unavailable:",
                "decider unavailable:",
                "refusing --live",
                "warning:",
                "say:",
                "  DENIED",
                "  REFUSED",
                "  SKIPPED",
                "  why:",
            )
        ):
            if line.startswith("cmd "):
                _, _, command = line[4:].partition("  ")
                if command.startswith(("say ", "done ")):
                    return
                self.step += 1
                line = f"{self.step}.    {command}"
            elif line.startswith("say: ") and self._demo:
                return
            elif line.startswith("say: "):
                line = line[5:].strip('"')
            elif line.startswith("result:") and self._demo:
                line = "Preview complete. Nothing was sent to your apps."
            self.log.appendPlainText(line.strip())

    def begin(self, operation, work):
        self.operation = operation
        self.discard, self.finish = threading.Event(), threading.Event()
        self.worker = Worker(work)
        self.worker.message.connect(self.show_message)
        self.worker.finished.connect(self.complete)
        for widget in [
            *self.nav,
            self.provider,
            self.model,
            self.mode,
            self.display,
            self.custom,
            self.install,
            self.editor,
        ]:
            widget.setEnabled(False)
        self.mic.setEnabled(operation == "voice")
        self.go.hide()
        self.stop.show()
        self.cancel_install.show()
        self.worker.start()

    def cancel(self):
        if self.worker:
            self.discard.set()
            if self.session:
                self.session.stop.trigger("Stopped by user")
            self.state.setText("Stopping…")

    def complete(self):
        worker = self.worker
        worker.wait()
        self.worker = None
        worker.deleteLater()
        for widget in [*self.nav, self.provider, self.model, self.display, self.mic, self.custom, self.editor]:
            widget.setEnabled(True)
        self.mode.setEnabled(not self._demo)
        self.go.show()
        self.stop.hide()
        self.cancel_install.hide()
        self.mic.setText("Dictate")
        if self.operation == "install":
            self.voice_log.setText(worker.error or "Download verified.")
            self.state.setText("Ready")
            self.voice_status()
        elif self.operation == "voice":
            if worker.value and not self.discard.is_set():
                self.editor.appendPlainText(worker.value)
                self.editor.setFocus()
            if worker.error:
                self.log.setPlainText(worker.error)
            self.state.setText(
                "Discarded"
                if self.discard.is_set()
                else "Voice error"
                if worker.error
                else "Draft ready"
                if worker.value
                else "No speech detected"
            )
        else:
            session = self.session
            if worker.error:
                self.log.appendPlainText(worker.error)
            if session.stop.stopped:
                self.log.appendPlainText(redact(session.stop.reason or "Stopped"))
            result = session.result
            self.state.setText(
                "Stopped"
                if session.stop.stopped
                else result.status.replace("_", " ").capitalize()
                if result
                else "Run failed"
            )
            self.records.insert(0, (self.previous, session.task, self.log.toPlainText(), session.cfg.provider))
            self.history.insertItem(0, f"{datetime.now():%H:%M}  ·  {self.previous}  ·  {session.task[:65]}")
            if len(self.records) > 20:
                self.records.pop()
                self.history.removeItem(20)
            self.history.setCurrentIndex(0)
            self.view_record(0)
            self.session = None
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(0)
            self.mode.blockSignals(False)
            self.mode_changed()
            if not session.demo:
                self.refresh_displays()
                self.showNormal()
                self.activateWindow()
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.worker:
            self.closing = True
            self.cancel()
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    window = Workspace()
    window.show()
    return app.exec()
