"""Desktop chat window (PySide6): saved chats on the left, the conversation on the right."""
import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QKeyEvent
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from mini_agent import sandbox
from mini_agent.agent import COST_LIMIT
from mini_agent.llm import LLM, PROVIDERS, LLMError
from mini_agent.runner import EXAMPLES, MODELS, Session, delete_chat, list_chats

TESTS = re.compile(r"(\d+) (passed|failed|error)")

STYLE = """
* { color: #e6e8ee; font-size: 10pt; }
QMainWindow, #main { background: #0f1115; }
#sidebar { background: #13161c; border-right: 1px solid #222733; }
#chats { background: transparent; border: none; outline: none; }
#chats::item { padding: 8px 10px; border-radius: 8px; color: #c4c9d6; }
#chats::item:selected { background: #1f2533; color: #ffffff; }
#chats::item:hover { background: #1a1e27; }
#topbar { border-bottom: 1px solid #222733; }
#title { font-size: 13pt; font-weight: 600; }
QToolButton, QPushButton { background: #1f232c; border: 1px solid #2a2f3a; border-radius: 8px; padding: 6px 10px; }
QToolButton:hover, QPushButton:hover { background: #2a2f3a; }
#newchat { background: #4f8cff; border: none; color: white; font-weight: 600; padding: 8px; }
#newchat:hover { background: #6a9eff; }
#send { background: #4f8cff; border: none; color: white; font-weight: 600; border-radius: 16px;
        min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; padding: 0; }
#send:hover { background: #6a9eff; }
#send[stop="true"] { background: #ff5c6c; }
#plain { background: transparent; border: none; padding: 4px; color: #8b93a7; }
#plain:hover { color: #e6e8ee; }
QComboBox, QLineEdit { background: #1f232c; border: 1px solid #2a2f3a; border-radius: 8px; padding: 5px 8px; }
QComboBox QAbstractItemView { background: #1f232c; selection-background-color: #4f8cff; }
QScrollArea, #chat { background: #0f1115; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #2a2f3a; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
#user { background: #1e2a44; border-radius: 14px; padding: 10px 14px; }
#agent { padding: 2px; }
#thinkbtn { background: transparent; border: none; color: #8b93a7; padding: 0; text-align: left; }
#thinking { color: #8b93a7; font-style: italic; border-left: 2px solid #2a2f3a; padding: 2px 10px; }
#tool { color: #8fb4ff; font-family: monospace; }
#output { color: #8b93a7; font-family: monospace; background: #171a21; border-radius: 6px; padding: 6px 8px; }
#pass { color: #3ecf8e; font-family: monospace; background: #13221c; border-radius: 6px; padding: 6px 8px; }
#fail { color: #f5b041; font-family: monospace; background: #2a2214; border-radius: 6px; padding: 6px 8px; }
#error { color: #ff5c6c; font-family: monospace; }
#info, #muted { color: #8b93a7; font-size: 9pt; }
#working { color: #4f8cff; font-size: 9pt; }
#composer { background: #171a21; border: 1px solid #2a2f3a; border-radius: 16px; }
#composer[drag="true"] { border: 2px dashed #4f8cff; }
#input { background: transparent; border: none; font-size: 11pt; }
#chip { background: #1f232c; border: 1px solid #2a2f3a; border-radius: 10px; }
#chip QToolButton { background: transparent; border: none; padding: 0 4px; color: #8b93a7; }
#preset { background: #171a21; border: 1px solid #2a2f3a; border-radius: 12px; padding: 12px 16px; }
#preset:hover { border-color: #4f8cff; }
#badge { background: #1f232c; border-radius: 9px; padding: 2px 8px; font-size: 9pt; }
QProgressBar { background: #1f232c; border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #3ecf8e; border-radius: 3px; }
QDialog, QMessageBox, QMenu { background: #171a21; }
"""


class Bridge(QObject):
    """Carries events from the worker thread to the GUI thread (Qt queues signals across threads)."""
    event = Signal(str, str)
    done = Signal(dict)
    failed = Signal(str)
    ask = Signal(str, object)


class Composer(QPlainTextEdit):
    """Enter sends, Shift+Enter makes a new line."""
    submit = Signal()

    def keyPressEvent(self, e: QKeyEvent):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self.submit.emit()
        else:
            super().keyPressEvent(e)


def label(text, name=None, markdown=False):
    w = QLabel(text)
    w.setWordWrap(True)
    w.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
    w.setOpenExternalLinks(True)
    w.setTextFormat(Qt.MarkdownText if markdown else Qt.PlainText)
    if name:
        w.setObjectName(name)
    return w


def thinking_block(text):
    """'▸ Thinking' that opens to show the model's reasoning."""
    box = QWidget()
    col = QVBoxLayout(box)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(2)
    btn = QPushButton("▸ Thinking", objectName="thinkbtn")
    body = label(text.strip(), "thinking")
    body.hide()
    btn.clicked.connect(lambda: (body.setVisible(not body.isVisible()),
                                 btn.setText(("▾" if body.isVisible() else "▸") + " Thinking")))
    col.addWidget(btn, 0, Qt.AlignLeft)
    col.addWidget(body)
    return box


class SettingsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        self.key = QLineEdit(settings["key"])
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-…")
        show = QCheckBox("show")
        show.toggled.connect(lambda on: self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row = QHBoxLayout()
        row.addWidget(self.key)
        row.addWidget(show)
        form.addRow("API key", row)
        self.provider = QComboBox()
        self.provider.addItems(list(PROVIDERS))
        self.provider.setCurrentText(settings["provider"])
        form.addRow("Provider", self.provider)
        self.remember = QCheckBox("Remember the key on this computer")
        self.remember.setChecked(settings["remember"])
        form.addRow("", self.remember)
        form.addRow("", label("DeepSeek (official API) is the default. The others are only for testing.", "muted"))
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mini Code Agent")
        self.resize(1200, 780)
        self.setAcceptDrops(True)
        self.store = QSettings("mini-code-agent", "mini-code-agent")
        self.settings = {
            "key": self.store.value("key", "") or os.environ.get("DEEPSEEK_API_KEY", ""),
            "provider": self.store.value("provider", "deepseek"),
            "remember": self.store.value("remember", "false") == "true",
        }
        self.workspace = self.store.value("workspace", "")
        self.session = None
        self.stop = None
        self.busy = False
        self.attachments = []
        self.turns = 0
        self.tests_text = ""
        self.bridge = Bridge()
        self.bridge.event.connect(self.on_event)
        self.bridge.done.connect(self.on_done)
        self.bridge.failed.connect(self.on_failed)
        self.bridge.ask.connect(self.on_ask)
        self.dots = 0
        self.working_text = "starting"
        self.working_timer = QTimer(self)
        self.working_timer.setInterval(400)
        self.working_timer.timeout.connect(self._animate_working)

        main = QWidget(objectName="main")
        self.setCentralWidget(main)
        row = QHBoxLayout(main)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar())

        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self._topbar())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.chat = QWidget(objectName="chat")
        self.chat_layout = QVBoxLayout(self.chat)
        self.chat_layout.setContentsMargins(0, 18, 0, 18)
        self.chat_layout.setSpacing(10)
        self.chat_layout.addStretch()
        self.scroll.setWidget(self.chat)
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda _min, mx: self.scroll.verticalScrollBar().setValue(mx))
        right.addWidget(self.scroll, 1)
        right.addWidget(self._composer())
        row.addLayout(right, 1)

        self.refresh_chats()
        self._refresh_workspace()
        self.show_welcome()

    # ---------------- layout ----------------

    def _sidebar(self):
        side = QFrame(objectName="sidebar")
        side.setFixedWidth(250)
        col = QVBoxLayout(side)
        col.setContentsMargins(12, 14, 12, 12)
        col.addWidget(QLabel("◆  Mini Code Agent", objectName="title"))
        col.addSpacing(10)
        new = QPushButton("＋  New chat", objectName="newchat")
        new.clicked.connect(self.new_chat)
        col.addWidget(new)
        col.addSpacing(8)
        col.addWidget(QLabel("Chats", objectName="muted"))
        self.chat_list = QListWidget(objectName="chats")
        self.chat_list.itemClicked.connect(lambda item: self.open_chat(item.data(Qt.UserRole)))
        self.chat_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.chat_list.customContextMenuRequested.connect(self._chat_menu)
        col.addWidget(self.chat_list, 1)

        # budget + safety at the bottom of the sidebar
        self.meter = QProgressBar()
        self.meter.setRange(0, 1000)
        self.meter.setTextVisible(False)
        col.addWidget(self.meter)
        self.cost_label = QLabel(f"$0.0000 of ${COST_LIMIT:.2f} budget", objectName="muted")
        col.addWidget(self.cost_label)
        mode = sandbox.mode()
        on = mode in ("bubblewrap", "windows-low-integrity")
        badge = QLabel(f"{'🛡' if on else '⚠'}  sandbox: {mode}", objectName="badge")
        badge.setStyleSheet(f"color: {'#3ecf8e' if on else '#f5b041'};")
        col.addWidget(badge, 0, Qt.AlignLeft)
        return side

    def _topbar(self):
        bar = QFrame(objectName="topbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        self.ws_btn = QToolButton()
        self.ws_btn.setToolTip("Workspace: the folder the agent works in (you can also drop a folder here)")
        self.ws_btn.clicked.connect(self.choose_workspace)
        row.addWidget(self.ws_btn)
        open_btn = QToolButton(text="↗")
        open_btn.setToolTip("Open the workspace folder")
        open_btn.clicked.connect(self.open_workspace)
        row.addWidget(open_btn)
        row.addStretch()
        self.model = QComboBox()
        self.model.setEditable(True)  # other providers use other model names
        models = MODELS[self.settings["provider"]]
        saved = self.store.value("model", models[0])
        other = any(saved in names for p, names in MODELS.items() if p != self.settings["provider"])
        self.model.addItems(models)
        self.model.setCurrentText(models[0] if other else saved)  # a name from another provider would fail
        self.model.setMinimumWidth(190)
        row.addWidget(self.model)
        gear = QToolButton(text="⚙")
        gear.setToolTip("Settings: API key and provider")
        gear.clicked.connect(self.open_settings)
        row.addWidget(gear)
        return bar

    def _composer(self):
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 4, 0, 14)
        self.working = QLabel("", objectName="working")
        self._centered(outer, self.working)
        self.composer = QFrame(objectName="composer")
        col = QVBoxLayout(self.composer)
        col.setContentsMargins(10, 6, 8, 6)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.chips.addStretch()
        col.addLayout(self.chips)
        row = QHBoxLayout()
        attach = QToolButton(text="📎", objectName="plain")
        attach.setToolTip("Add files")
        attach.clicked.connect(self.attach_files)
        row.addWidget(attach, 0, Qt.AlignBottom)
        self.input = Composer(objectName="input")
        self.input.setPlaceholderText("Message the agent…   drop files anywhere")
        self.input.setFixedHeight(56)
        self.input.submit.connect(self.send_or_stop)
        row.addWidget(self.input, 1)
        self.send_btn = QPushButton("➤", objectName="send")
        self.send_btn.setToolTip("Send (Enter)")
        self.send_btn.clicked.connect(self.send_or_stop)
        row.addWidget(self.send_btn, 0, Qt.AlignBottom)
        col.addLayout(row)
        self._centered(outer, self.composer)
        return wrap

    def _centered(self, layout, widget, max_width=820):
        """Put a widget in a centred column of readable width."""
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(24, 0, 24, 0)
        h.addStretch(1)
        widget.setMaximumWidth(max_width)
        h.addWidget(widget, 30)
        h.addStretch(1)
        layout.addWidget(holder)
        return holder

    # ---------------- chat content ----------------

    def _add(self, widget, align=None):
        column = QWidget()
        c = QVBoxLayout(column)
        c.setContentsMargins(0, 0, 0, 0)
        if align == Qt.AlignRight:
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(widget, 3)
            c.addLayout(row)
        else:
            c.addWidget(widget)
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(24, 0, 24, 0)
        h.addStretch(1)
        column.setMaximumWidth(820)
        h.addWidget(column, 30)
        h.addStretch(1)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, holder)
        return widget

    def clear_chat(self):
        while self.chat_layout.count() > 1:
            w = self.chat_layout.takeAt(0).widget()
            w.setParent(None)  # detach now; deleteLater alone leaves it in the chat until the next event loop
            w.deleteLater()

    def show_welcome(self):
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 80, 0, 0)
        col.setSpacing(10)
        for text, name in [("What should we build?", "title"),
                           ("Pick a workspace folder, then type a message. You can drop files anywhere.", "muted")]:
            w = label(text, name)
            w.setAlignment(Qt.AlignHCenter)
            col.addWidget(w)
        preset = QPushButton("🏗   Example: build the Space Fractions game from its architecture docs",
                             objectName="preset")
        preset.clicked.connect(lambda: self.use_preset(
            "Build this system as a desktop application.",
            [EXAMPLES / "Architecture_Documentation.md", EXAMPLES / "Architecture_View.md"]))
        col.addSpacing(12)
        col.addWidget(preset, 0, Qt.AlignHCenter)
        self._add(box)

    def add_user(self, text, files):
        bubble = QFrame(objectName="user")
        col = QVBoxLayout(bubble)
        col.setContentsMargins(0, 0, 0, 0)
        if text:
            col.addWidget(label(text))
        for f in files:
            col.addWidget(label(f"📄 {Path(f).name}", "muted"))
        self._add(bubble, Qt.AlignRight)

    def on_event(self, kind, text, replay=False):
        if kind == "user":
            if replay:  # live user messages are drawn when they are sent
                data = json.loads(text)
                self.add_user(data["text"], data["files"])
        elif kind == "thinking":
            self._add(thinking_block(text))
            self._set_working("thinking")
        elif kind == "assistant":
            self._add(label(text, "agent", markdown=True))
        elif kind == "tool":
            self._add(label(f"⚙  {text}", "tool"))
            self._set_working(text.split(" ")[0].replace("_", " ") + " " + " ".join(text.split(" ")[1:2]))
        elif kind == "output":
            lines = text.strip().splitlines()
            name = "fail" if re.search(r"\d+ (failed|error)", text) else "pass" if " passed" in text else "output"
            self._add(label("\n".join(lines[-6:]), name))
            found = {w: n for n, w in TESTS.findall(text)}
            if found:
                self.tests_text = f"tests: {found.get('passed', 0)} passed, {found.get('failed', 0)} failed"
        elif kind == "error":
            self._add(label(f"✗  {text}", "error"))
        elif kind == "spec":
            self._add(label(f"📐  {text}", "info"))
        elif kind == "turn":
            self.turns += 1
            self._set_cost(float(text.rsplit("total $", 1)[-1].rstrip(")")))
            if not replay:
                self._set_working("waiting for the model")
        elif kind == "done":
            data = json.loads(text)
            note = "" if data["status"] == "done" else f"stopped ({data['status']})  ·  "
            self._add(label(f"{note}{data['turns']} steps  ·  {data['seconds']}s  ·  ${data['cost']:.4f} so far"
                            + (f"  ·  {self.tests_text}" if self.tests_text else ""), "info"), Qt.AlignRight)

    def _set_cost(self, total):
        self.meter.setValue(int(min(total, COST_LIMIT) / COST_LIMIT * 1000))
        ratio = total / COST_LIMIT
        color = "#3ecf8e" if ratio < 0.6 else "#f5b041" if ratio < 0.85 else "#ff5c6c"
        self.meter.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}")
        self.cost_label.setText(f"${total:.4f} of ${COST_LIMIT:.2f} budget")

    def _set_working(self, what):
        self.working_text = what

    def _animate_working(self):
        self.dots = (self.dots + 1) % 4
        self.working.setText(f"●  Working: {self.working_text}{'.' * self.dots}")

    # ---------------- chats ----------------

    def refresh_chats(self):
        self.chat_list.clear()
        for chat in list_chats():
            ws = Path(chat["workspace"] or "").name
            item = QListWidgetItem(f"{chat['title'] or 'Untitled'}\n{ws}")
            item.setData(Qt.UserRole, chat["id"])
            item.setToolTip(f"{chat['title']}\n{chat['workspace']}\n{time.ctime(chat['updated'] or 0)}")
            self.chat_list.addItem(item)
            if self.session and chat["id"] == self.session.chat_id:
                item.setSelected(True)

    def _chat_menu(self, pos):
        item = self.chat_list.itemAt(pos)
        if not item:
            return
        menu = QMenu(self)
        remove = menu.addAction("Delete chat")
        if menu.exec(self.chat_list.mapToGlobal(pos)) is remove:
            chat_id = item.data(Qt.UserRole)
            if self.session and self.session.chat_id == chat_id:
                self.new_chat()
            delete_chat(chat_id)
            self.refresh_chats()

    def open_chat(self, chat_id):
        if self.busy or (self.session and self.session.chat_id == chat_id):
            return
        if not self.settings["key"]:
            QMessageBox.warning(self, "Not ready", "Add your API key in Settings (⚙) first.")
            return
        try:
            self.session = Session.load(chat_id, self._llm(), ask=self._ask_from_worker,
                                        on_event=lambda k, t: self.bridge.event.emit(k, t))
        except (OSError, ValueError, KeyError) as e:
            QMessageBox.warning(self, "Could not open chat", str(e))
            return
        self.workspace = str(self.session.workspace)
        self._refresh_workspace()
        self.clear_chat()
        self.turns, self.tests_text = 0, ""
        self._set_cost(0.0)
        for kind, text in self.session.events:
            self.on_event(kind, text, replay=True)

    def new_chat(self):
        if self.busy:
            return
        self.session = None
        self.turns, self.tests_text = 0, ""
        self._set_cost(0.0)
        self.clear_chat()
        self.chat_list.clearSelection()
        self.show_welcome()

    # ---------------- workspace, settings, files ----------------

    def choose_workspace(self):
        path = QFileDialog.getExistingDirectory(self, "Choose the workspace folder", self.workspace or str(Path.home()))
        if path:
            self.set_workspace(path)

    def set_workspace(self, path):
        if path == self.workspace or self.busy:
            return
        self.workspace = path
        self.store.setValue("workspace", path)
        self._refresh_workspace()
        if self.session:  # a chat belongs to one folder: start a new one
            self.new_chat()

    def _refresh_workspace(self):
        p = Path(self.workspace) if self.workspace else None
        self.ws_btn.setText(f"📁  {p.name or p}" if p else "📁  Choose workspace…")
        self.ws_btn.setToolTip(str(p) if p else "Choose the folder the agent works in")

    def open_workspace(self):
        if self.workspace and Path(self.workspace).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.workspace))

    def open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        if dlg.exec():
            if dlg.provider.currentText() != self.settings["provider"]:  # model names differ per provider
                self.model.clear()
                self.model.addItems(MODELS[dlg.provider.currentText()])
            self.settings = {"key": dlg.key.text().strip(), "provider": dlg.provider.currentText(),
                             "remember": dlg.remember.isChecked()}
            self.store.setValue("provider", self.settings["provider"])
            self.store.setValue("remember", "true" if self.settings["remember"] else "false")
            self.store.setValue("key", self.settings["key"] if self.settings["remember"] else "")
            if self.session:
                self.session.llm = self.session.agent.llm = self._llm()

    def use_preset(self, text, files=()):
        self.input.setPlainText(text)
        for f in files:
            if Path(f).is_file():
                self.add_attachment(str(f))
        self.input.setFocus()

    def attach_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add files")
        for f in files:
            self.add_attachment(f)

    def add_attachment(self, path):
        if path in self.attachments:
            return
        self.attachments.append(path)
        chip = QFrame(objectName="chip")
        row = QHBoxLayout(chip)
        row.setContentsMargins(8, 2, 2, 2)
        row.addWidget(QLabel(f"📄 {Path(path).name}"))
        x = QToolButton(text="✕")
        x.clicked.connect(lambda: (self.attachments.remove(path), chip.deleteLater()))
        row.addWidget(x)
        self.chips.insertWidget(self.chips.count() - 1, chip)

    def _clear_attachments(self):
        self.attachments = []
        while self.chips.count() > 1:
            self.chips.takeAt(0).widget().deleteLater()

    # ---------------- sending ----------------

    def _llm(self):
        self.store.setValue("model", self.model.currentText().strip())
        return LLM(self.settings["key"], self.settings["provider"], self.model.currentText().strip())

    def send_or_stop(self):
        if self.busy:
            if self.stop:
                self.stop.set()
                self._set_working("stopping after this step")
            return
        text = self.input.toPlainText().strip()
        if not text and not self.attachments:
            return
        if not self.settings["key"]:
            QMessageBox.warning(self, "Not ready", "Add your API key in Settings (⚙).")
            return
        if not self.workspace:
            QMessageBox.warning(self, "Not ready", "Choose a workspace folder (📁) where the agent will work.")
            return
        if self.session is None:
            self.clear_chat()
            self.session = Session(self.workspace, self._llm(), ask=self._ask_from_worker,
                                   on_event=lambda k, t: self.bridge.event.emit(k, t))
        else:
            self.session.llm = self.session.agent.llm = self._llm()  # the model may have changed
        files = list(self.attachments)
        self.add_user(text, files)
        self.input.clear()
        self._clear_attachments()
        self.stop = threading.Event()
        self._busy(True)
        threading.Thread(target=self._work, args=(text, files, self.stop), daemon=True).start()

    def _work(self, text, files, stop):
        """Worker thread: talks to the GUI only through signals."""
        try:
            self.bridge.done.emit(self.session.send(text, files, stop=stop))
        except LLMError as e:
            self.bridge.failed.emit(str(e))
        except Exception as e:  # keep the window alive and show what went wrong
            self.bridge.failed.emit(f"{type(e).__name__}: {e}")

    def _ask_from_worker(self, question):
        reply = queue.Queue()
        self.bridge.ask.emit(question, reply)
        return reply.get()

    def on_ask(self, question, reply):
        box = QMessageBox(self)
        box.setWindowTitle("Permission needed")
        box.setText(question)
        run = box.addButton("Allow for this chat", QMessageBox.AcceptRole)
        once = box.addButton("Allow once", QMessageBox.YesRole)
        box.addButton("Deny", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        reply.put("run" if clicked is run else "once" if clicked is once else "deny")

    def on_done(self, result):
        self._busy(False)
        self.refresh_chats()

    def on_failed(self, message):
        self._busy(False)
        self._add(label(f"✗  {message}", "error"))
        self.refresh_chats()

    def _busy(self, busy):
        self.busy = busy
        self.send_btn.setText("■" if busy else "➤")
        self.send_btn.setToolTip("Stop" if busy else "Send (Enter)")
        self.send_btn.setProperty("stop", busy)
        self.send_btn.style().unpolish(self.send_btn)
        self.send_btn.style().polish(self.send_btn)
        if busy:
            self.working_text = "starting"
            self.working_timer.start()
        else:
            self.working_timer.stop()
            self.working.setText("")

    # ---------------- drag and drop ----------------

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_style(True)

    def dragLeaveEvent(self, e):
        self._drag_style(False)

    def dropEvent(self, e):
        self._drag_style(False)
        for url in e.mimeData().urls():
            path = url.toLocalFile()
            if Path(path).is_dir():
                self.set_workspace(path)  # a dropped folder becomes the workspace
            elif Path(path).is_file():
                self.add_attachment(path)

    def _drag_style(self, on):
        self.composer.setProperty("drag", on)
        self.composer.style().unpolish(self.composer)
        self.composer.style().polish(self.composer)

    def closeEvent(self, e):
        if self.busy:
            if QMessageBox.question(self, "Quit", "The agent is still working. Stop it and quit?") != QMessageBox.Yes:
                e.ignore()
                return
            self.stop.set()
        e.accept()


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Mini Code Agent")
    found = next((f for f in ("Segoe UI", "Inter", "Cantarell", "Ubuntu") if f in QFontDatabase.families()), None)
    if found:
        app.setFont(QFont(found, 10))
    app.setStyleSheet(STYLE)
    win = MainWindow()
    win.show()
    QTimer.singleShot(0, win.input.setFocus)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
