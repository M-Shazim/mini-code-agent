"""Desktop chat window (PySide6): saved chats on the left, the conversation on the right."""
import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QEventLoop, QObject, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QKeyEvent, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit, QProgressBar,
                               QProxyStyle, QPushButton, QScrollArea, QStyle, QToolButton, QVBoxLayout, QWidget)

from mini_agent import sandbox
from mini_agent.agent import COST_LIMIT
from mini_agent.llm import FREE_AUTO, LLM, PROVIDERS, LLMError, list_models
from mini_agent.runner import EXAMPLES, MODELS, Session, delete_chat, list_chats

TESTS = re.compile(r"(\d+) (passed|failed|error)")
PROJECTS = Path.home() / "Mini Agent Projects"  # where "New project" folders are made

# calm, neutral palette: colour only where it means something
BG, SIDE, SURFACE, RAISED, LINE = "#111214", "#16171a", "#1c1d21", "#24262b", "#2a2c31"
TEXT, MUTED, FAINT = "#e4e4e7", "#8a8d96", "#5c5f68"
GOOD, WARN, BAD = "#7fa58c", "#c4a46a", "#c97b7b"

STYLE = f"""
* {{ color: {TEXT}; font-size: 10pt; }}
QMainWindow, #main {{ background: {BG}; }}
#backdrop {{ background: rgba(0, 0, 0, 150); }}
#sheet {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 14px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px 6px; }}
#sidebar {{ background: {SIDE}; border-right: 1px solid {LINE}; }}
#brand {{ font-size: 11pt; font-weight: 600; padding-left: 2px; }}
#section {{ color: {FAINT}; font-size: 8.5pt; font-weight: 600; padding: 2px 4px; }}
#chats {{ background: transparent; border: none; outline: none; }}
#chats::item {{ border-radius: 8px; margin: 1px 0; }}
#chats::item:selected {{ background: {RAISED}; }}
#chats::item:hover:!selected {{ background: #1c1d21; }}
#chatTitle {{ color: {TEXT}; }}
#chatSub {{ color: {FAINT}; font-size: 8.5pt; }}
#footer {{ color: {MUTED}; font-size: 8.5pt; }}

QPushButton, QToolButton {{ background: transparent; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {RAISED}; }}
QPushButton:disabled {{ color: {FAINT}; }}
#primary {{ background: {TEXT}; color: {BG}; border: none; font-weight: 600; }}
#primary:hover {{ background: #ffffff; }}
#primary:disabled {{ background: {RAISED}; color: {FAINT}; }}
#danger {{ background: #3a2224; color: #f0c4c4; border: 1px solid #4a2c2f; }}
#danger:hover {{ background: #46292c; }}
#ghost, #icon {{ border: none; color: {MUTED}; }}
#ghost:hover, #icon:hover {{ color: {TEXT}; background: {RAISED}; }}
#icon {{ padding: 5px; border-radius: 7px; }}
#rowDelete {{ border: none; padding: 3px; border-radius: 6px; background: transparent; }}
#rowDelete:hover {{ background: #33262a; }}
#send {{ background: {TEXT}; border: none; border-radius: 16px; padding: 0; }}
#send:hover {{ background: #ffffff; }}
#send:disabled {{ background: {RAISED}; }}

QComboBox, QLineEdit {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 9px;
                        selection-background-color: #3a4050; }}
QComboBox:focus, QLineEdit:focus {{ border-color: #4a4d56; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {LINE}; outline: none; padding: 4px;
                               selection-background-color: {RAISED}; }}
QCheckBox {{ color: {MUTED}; spacing: 8px; }}

QScrollArea, #chat {{ background: {BG}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QProgressBar {{ background: {RAISED}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {GOOD}; border-radius: 2px; }}

#user {{ background: {RAISED}; border-radius: 14px; }}
#thinkbtn {{ border: none; color: {FAINT}; padding: 0; text-align: left; }}
#thinkbtn:hover {{ color: {MUTED}; background: transparent; }}
#thinking {{ color: {MUTED}; border-left: 2px solid {LINE}; padding: 2px 12px; }}
#tool {{ color: {MUTED}; font-family: monospace; font-size: 9pt; }}
#output {{ color: {MUTED}; font-family: monospace; font-size: 9pt; background: {SURFACE}; border-radius: 8px; padding: 8px 10px; }}
#pass {{ color: {GOOD}; font-family: monospace; font-size: 9pt; background: #18201b; border-radius: 8px; padding: 8px 10px; }}
#fail {{ color: {WARN}; font-family: monospace; font-size: 9pt; background: #221e16; border-radius: 8px; padding: 8px 10px; }}
#error {{ color: {BAD}; background: #221819; border-radius: 8px; padding: 8px 10px; }}
#info, #muted {{ color: {MUTED}; font-size: 9pt; }}
#working {{ color: {MUTED}; font-size: 9pt; }}
#heading {{ font-size: 17pt; font-weight: 600; }}
#dialogTitle {{ font-size: 12pt; font-weight: 600; }}

#composer {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 16px; }}
#composer[drag="true"] {{ border: 1px dashed {MUTED}; background: #1f2024; }}
#input {{ background: transparent; border: none; font-size: 10.5pt; }}
#chip {{ background: {RAISED}; border-radius: 8px; }}
#card {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 12px; padding: 12px 16px; text-align: left; color: {MUTED}; }}
#card:hover {{ border-color: #4a4d56; color: {TEXT}; background: {SURFACE}; }}
#folders {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; outline: none; padding: 4px; }}
#folders::item {{ border-radius: 6px; padding: 6px 8px; }}
#folders::item:selected {{ background: {RAISED}; color: {TEXT}; }}
"""

# small line icons (24x24, drawn with the text colour) instead of emoji
ICONS = {
    "send": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "stop": '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none"/>',
    "clip": '<path d="M20 11.5l-8 8a5 5 0 0 1-7-7l8-8a3.3 3.3 0 0 1 4.7 4.7l-8 8a1.7 1.7 0 0 1-2.4-2.4L14.5 7.5"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    "shield": '<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/>',
    "x": '<path d="M7 7l10 10M17 7L7 17"/>',
    "open": '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "down": '<path d="M7 10l5 5 5-5"/>',
}


def icon(name, color=MUTED, size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[name].replace("currentColor", color)}</svg>')
    pix = QPixmap(size * 2, size * 2)  # drawn at 2x so it stays sharp on high-DPI screens
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def icon_button(name, tip, size=18, obj="icon", color=MUTED):
    b = QToolButton(objectName=obj)
    b.setIcon(icon(name, color, size))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def button(text, obj=None):
    b = QPushButton(text)
    if obj:
        b.setObjectName(obj)
    b.setCursor(Qt.PointingHandCursor)
    return b


def label(text, name=None, markdown=False):
    w = QLabel(text)
    w.setWordWrap(True)
    w.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
    w.setOpenExternalLinks(True)
    w.setTextFormat(Qt.MarkdownText if markdown else Qt.PlainText)
    if name:
        w.setObjectName(name)
    return w


class NoButtonIcons(QProxyStyle):
    """Linux themes put stock icons on dialog buttons; we want plain text buttons."""

    def styleHint(self, hint, *args):
        if hint == QStyle.SH_DialogButtonBox_ButtonsHaveIcons:
            return 0
        return super().styleHint(hint, *args)


class Bridge(QObject):
    """Carries events from worker threads to the GUI thread (Qt queues signals across threads)."""
    event = Signal(str, str)
    done = Signal(dict)
    failed = Signal(str)
    ask = Signal(str, object)
    models = Signal(str, list)


class Composer(QPlainTextEdit):
    """Enter sends, Shift+Enter makes a new line."""
    submit = Signal()

    def keyPressEvent(self, e: QKeyEvent):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self.submit.emit()
        else:
            super().keyPressEvent(e)


# ---------------- dialogs ----------------

class Dialog(QFrame):
    """A card drawn inside the main window, centred over a dimmed background.

    Separate dialog windows are placed by the desktop (on some Linux desktops in a corner);
    drawing it ourselves keeps it centred everywhere. exec() waits like QDialog.exec().
    """

    def __init__(self, parent, title, text="", width=440, arm_ms=0):
        """arm_ms: buttons only work this long after the card appears, so a click meant for the window
        behind it cannot answer a question that just popped up (and a click outside does not cancel)."""
        self.host = parent.window()
        self.arm_ms = arm_ms
        self.buttons = []
        super().__init__(self.host, objectName="backdrop")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        outer = QVBoxLayout(self)
        self.card = QFrame(objectName="sheet")
        self.card.setFixedWidth(width)
        outer.addWidget(self.card, 0, Qt.AlignCenter)  # alignment keeps the card at its natural height
        self.body = QVBoxLayout(self.card)
        self.body.setContentsMargins(22, 20, 22, 18)
        self.body.setSpacing(10)
        self.body.addWidget(QLabel(title, objectName="dialogTitle"))
        if text:
            self.body.addWidget(label(text, "muted"))
        self.choice = None
        self.result = False
        self.default = None
        self.loop = QEventLoop()
        self.host.installEventFilter(self)  # follow the window when it is resized
        self.hide()

    def eventFilter(self, obj, event):
        if obj is self.host and event.type() == QEvent.Resize:
            self.setGeometry(self.host.rect())
        return False

    def add_buttons(self, *buttons):
        """buttons: (text, value, style); the last one is the default (Enter)."""
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        for text, value, style in buttons:
            b = button(text, style)
            b.clicked.connect(lambda _=False, v=value: self.finish(v))
            row.addWidget(b)
            self.buttons.append(b)
        self.default = b
        self.body.addSpacing(6)
        self.body.addLayout(row)

    def exec(self):
        if self.arm_ms:
            for b in self.buttons:
                b.setEnabled(False)
            QTimer.singleShot(self.arm_ms, lambda: [b.setEnabled(True) for b in self.buttons])
        self.setGeometry(self.host.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.loop.exec()
        self.host.removeEventFilter(self)
        self.deleteLater()
        return self.result

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.default:
            self.default.click()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if not self.arm_ms and not self.card.geometry().contains(e.position().toPoint()):
            self.reject()  # a click outside the card cancels

    def accept(self):
        self.result = True
        self.hide()
        self.loop.quit()

    def reject(self):
        self.result = False
        self.hide()
        self.loop.quit()

    def finish(self, value):
        self.choice = value
        self.accept() if value is not None else self.reject()


def confirm(parent, title, text, yes="OK", style="primary"):
    d = Dialog(parent, title, text)
    d.add_buttons(("Cancel", None, None), (yes, True, style))
    d.exec()
    return d.choice is True


class SettingsDialog(Dialog):
    def __init__(self, parent, settings):
        super().__init__(parent, "Settings", width=480)
        self.body.addSpacing(4)
        self.body.addWidget(QLabel("Provider", objectName="muted"))
        self.provider = QComboBox()
        names = {"deepseek": "DeepSeek (official API)", "openrouter": "OpenRouter (free models for testing)",
                 "zen": "OpenCode Zen (testing)",
                 "freemodel": "FreeModel: DeepSeek V4.1 Flash (testing)"}
        for p in PROVIDERS:
            self.provider.addItem(names.get(p, p), p)
        self.provider.setCurrentIndex(list(PROVIDERS).index(settings["provider"]))
        self.body.addWidget(self.provider)
        self.body.addSpacing(4)
        self.body.addWidget(QLabel("API key", objectName="muted"))
        row = QHBoxLayout()
        self.key = QLineEdit(settings["key"])
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Paste your key")
        row.addWidget(self.key, 1)
        show = button("Show", "ghost")
        show.setCheckable(True)
        show.toggled.connect(lambda on: (self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                                         show.setText("Hide" if on else "Show")))
        row.addWidget(show)
        self.body.addLayout(row)
        self.remember = QCheckBox("Remember the key on this computer")
        self.remember.setChecked(settings["remember"])
        self.body.addWidget(self.remember)
        self.body.addWidget(label("Use DeepSeek for real work. OpenRouter is handy for trying things out "
                                  "with free models.", "muted"))
        self.add_buttons(("Cancel", None, None), ("Save", True, "primary"))

    def values(self):
        return {"key": self.key.text().strip(), "provider": self.provider.currentData(),
                "remember": self.remember.isChecked()}


class WorkspaceDialog(Dialog):
    """Pick a recent folder, make a new project folder, or browse for one."""

    def __init__(self, parent, recent):
        super().__init__(parent, "Choose a workspace",
                         "The agent reads and writes files only inside this folder.", width=520)
        if recent:
            self.body.addWidget(QLabel("RECENT", objectName="section"))
            self.folders = QListWidget(objectName="folders")
            self.folders.setIconSize(QSize(16, 16))
            for path in recent:
                item = QListWidgetItem(icon("folder", MUTED, 16), f"{Path(path).name}    {path}")
                item.setData(Qt.UserRole, path)
                item.setToolTip(path)
                self.folders.addItem(item)
            self.folders.setFixedHeight(min(len(recent), 5) * 34 + 10)
            self.folders.setCurrentRow(0)
            self.folders.itemDoubleClicked.connect(lambda item: self.finish(item.data(Qt.UserRole)))
            self.body.addWidget(self.folders)
        else:
            self.folders = None
        self.body.addSpacing(4)
        self.body.addWidget(QLabel("NEW PROJECT", objectName="section"))
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Project name, e.g. space-fractions")
        row.addWidget(self.name, 1)
        create = button("Create")
        create.clicked.connect(self.create)
        self.name.returnPressed.connect(self.create)
        row.addWidget(create)
        self.body.addLayout(row)
        self.where = label(f"Created in {PROJECTS}", "muted")
        self.body.addWidget(self.where)

        row = QHBoxLayout()
        browse = button("Browse…", "ghost")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        row.addStretch()
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        if self.folders:
            use = button("Open", "primary")
            use.setDefault(True)
            use.clicked.connect(lambda: self.folders.currentItem() and
                                self.finish(self.folders.currentItem().data(Qt.UserRole)))
            row.addWidget(use)
        self.body.addSpacing(6)
        self.body.addLayout(row)

    def create(self):
        name = re.sub(r"[^\w\- .]", "", self.name.text()).strip()
        if not name:
            self.where.setText("Type a name for the new project first.")
            return
        path = PROJECTS / name
        path.mkdir(parents=True, exist_ok=True)
        self.finish(str(path))

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "Choose the workspace folder", str(Path.home()))
        if path:
            self.finish(path)


# ---------------- chat pieces ----------------

def thinking_block(text):
    """'Thinking' that opens to show the model's reasoning."""
    box = QWidget()
    col = QVBoxLayout(box)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(4)
    btn = QPushButton("Thinking  ›", objectName="thinkbtn")
    btn.setCursor(Qt.PointingHandCursor)
    body = label(text.strip(), "thinking")
    body.hide()
    btn.clicked.connect(lambda: (body.setVisible(not body.isVisible()),
                                 btn.setText("Thinking  " + ("⌄" if body.isVisible() else "›"))))
    col.addWidget(btn, 0, Qt.AlignLeft)
    col.addWidget(body)
    return box


def tool_text(text):
    """'write_file path=a.py content=...' -> 'write_file  a.py'"""
    name, _, rest = text.partition(" ")
    first = rest.split(" ", 1)[0]
    return f"{name}  {first.split('=', 1)[-1]}" if first else name


class ChatRow(QWidget):
    """One saved chat in the sidebar: title, folder, and a delete button."""

    def __init__(self, chat, on_delete):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 4, 6)
        col = QVBoxLayout()
        col.setSpacing(1)
        title = QLabel(chat["title"] or "Untitled", objectName="chatTitle")
        title.setMinimumWidth(10)
        col.addWidget(title)
        col.addWidget(QLabel(Path(chat["workspace"] or "").name, objectName="chatSub"))
        row.addLayout(col, 1)
        self.delete = icon_button("trash", "Delete chat", 15, "rowDelete", FAINT)
        self.delete.clicked.connect(lambda: on_delete(chat["id"]))
        row.addWidget(self.delete)


# ---------------- main window ----------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mini Code Agent")
        self.resize(1200, 780)
        self.setAcceptDrops(True)
        self.store = QSettings("mini-code-agent", "mini-code-agent")
        provider = self.store.value("provider", "deepseek")
        self.settings = {
            "key": self.store.value("key", "") or os.environ.get("DEEPSEEK_API_KEY", ""),
            "provider": provider if provider in PROVIDERS else "deepseek",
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
        self.bridge.models.connect(self.set_models)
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
        self.chat_layout.setSpacing(12)
        self.chat_layout.addStretch()
        self.scroll.setWidget(self.chat)
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda _min, mx: self.scroll.verticalScrollBar().setValue(mx))
        right.addWidget(self.scroll, 1)
        right.addWidget(self._composer())
        row.addLayout(right, 1)

        self.refresh_chats()
        self._refresh_workspace()
        self._set_cost(0.0)
        self.show_welcome()
        self.load_models()

    # ---------------- layout ----------------

    def _sidebar(self):
        side = QFrame(objectName="sidebar")
        side.setFixedWidth(260)
        col = QVBoxLayout(side)
        col.setContentsMargins(12, 16, 12, 14)
        col.setSpacing(6)
        col.addWidget(QLabel("Mini Code Agent", objectName="brand"))
        col.addSpacing(8)
        new = button("  New chat")
        new.setIcon(icon("plus", TEXT, 16))
        new.setStyleSheet("text-align: left; padding: 8px 10px;")
        new.clicked.connect(self.new_chat)
        col.addWidget(new)
        col.addSpacing(10)
        col.addWidget(QLabel("CHATS", objectName="section"))
        self.chat_list = QListWidget(objectName="chats")
        self.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat_list.itemClicked.connect(lambda item: self.open_chat(item.data(Qt.UserRole)))
        col.addWidget(self.chat_list, 1)

        col.addWidget(QLabel("Budget", objectName="footer"))
        self.meter = QProgressBar()
        self.meter.setRange(0, 1000)
        self.meter.setTextVisible(False)
        col.addWidget(self.meter)
        self.cost_label = QLabel("", objectName="footer")
        col.addWidget(self.cost_label)
        col.addSpacing(6)
        mode = sandbox.mode()
        on = mode in ("bubblewrap", "windows-low-integrity")
        safe = QHBoxLayout()
        safe.setSpacing(6)
        shield = QLabel()
        shield.setPixmap(icon("shield", GOOD if on else WARN, 14).pixmap(14, 14))
        safe.addWidget(shield)
        text = QLabel(f"Sandbox: {mode}" if on else "Sandbox off: commands run unprotected", objectName="footer")
        text.setToolTip("Commands the agent runs are locked to the workspace folder" if on else mode)
        safe.addWidget(text, 1)
        col.addLayout(safe)
        return side

    def _topbar(self):
        bar = QFrame(objectName="topbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(6)
        self.ws_btn = QPushButton()
        self.ws_btn.setIcon(icon("folder", MUTED, 16))
        self.ws_btn.setCursor(Qt.PointingHandCursor)
        self.ws_btn.clicked.connect(self.choose_workspace)
        row.addWidget(self.ws_btn)
        self.open_btn = icon_button("open", "Open the workspace folder", 16)
        self.open_btn.clicked.connect(self.open_workspace)
        row.addWidget(self.open_btn)
        row.addStretch()
        self.model = QComboBox()
        self.model.setEditable(True)  # any exact model name can be typed in
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setMinimumWidth(300)
        self.model.setMaxVisibleItems(18)
        self.model.lineEdit().setPlaceholderText("Model name")
        completer = self.model.completer()
        completer.setFilterMode(Qt.MatchContains)  # typing "qwen" finds every qwen model
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setCompletionMode(completer.CompletionMode.PopupCompletion)
        row.addWidget(self.model)
        gear = icon_button("settings", "Settings: provider and API key", 18)
        gear.clicked.connect(self.open_settings)
        row.addWidget(gear)
        return bar

    def _composer(self):
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 4, 0, 16)
        outer.setSpacing(6)
        self.working = QLabel("", objectName="working")
        self._centered(outer, self.working)
        self.composer = QFrame(objectName="composer")
        col = QVBoxLayout(self.composer)
        col.setContentsMargins(14, 10, 10, 10)
        col.setSpacing(6)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.chips.addStretch()
        col.addLayout(self.chips)
        self.input = Composer(objectName="input")
        self.input.setPlaceholderText("Ask for a change, or describe what to build")
        self.input.setFixedHeight(52)
        self.input.submit.connect(self.send_or_stop)
        self.input.textChanged.connect(self._update_send)
        col.addWidget(self.input)
        row = QHBoxLayout()
        attach = icon_button("clip", "Attach files (or drop them anywhere)", 18)
        attach.clicked.connect(self.attach_files)
        row.addWidget(attach)
        hint = QLabel("Enter to send  ·  Shift+Enter for a new line", objectName="muted")
        hint.setStyleSheet(f"color: {FAINT};")
        row.addWidget(hint)
        row.addStretch()
        self.send_btn = QToolButton(objectName="send")
        self.send_btn.setFixedSize(32, 32)
        self.send_btn.setIconSize(QSize(18, 18))
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.clicked.connect(self.send_or_stop)
        row.addWidget(self.send_btn)
        col.addLayout(row)
        self._centered(outer, self.composer)
        self._busy(False)
        return wrap

    def _centered(self, layout, widget, max_width=780):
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

    def _add(self, widget, right=False):
        column = QWidget()
        column.setMaximumWidth(780)
        c = QHBoxLayout(column)
        c.setContentsMargins(0, 0, 0, 0)
        if right:
            c.addStretch(1)
            c.addWidget(widget)
        else:
            c.addWidget(widget, 1)
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(24, 0, 24, 0)
        h.addStretch(1)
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
        col.setContentsMargins(0, 90, 0, 0)
        col.setSpacing(8)
        for text, name in [("What should we build?", "heading"),
                           ("Describe a change or a new project. Drop files anywhere to attach them.", "muted")]:
            w = label(text, name)
            w.setAlignment(Qt.AlignHCenter)
            col.addWidget(w)
        col.addSpacing(18)
        card = button("Example   Build the Space Fractions game from its architecture docs", "card")
        card.setIcon(icon("file", MUTED, 16))
        card.clicked.connect(lambda: self.use_preset(
            "Build this system as a desktop application.",
            [EXAMPLES / "Architecture_Documentation.md", EXAMPLES / "Architecture_View.md"]))
        col.addWidget(card, 0, Qt.AlignHCenter)
        self._add(box)

    def add_user(self, text, files):
        bubble = QFrame(objectName="user")
        col = QVBoxLayout(bubble)
        col.setContentsMargins(14, 10, 14, 10)
        col.setSpacing(4)
        lines = []
        if text:
            msg = label(text)
            col.addWidget(msg)
            lines += text.splitlines()
        for f in files:
            col.addWidget(label(Path(f).name, "muted"))
            lines.append(Path(f).name)
        # as wide as the longest line needs, never wider than 70% of the column
        widest = max((bubble.fontMetrics().horizontalAdvance(line) for line in lines), default=0)
        bubble.setMaximumWidth(min(widest + 40, 560))
        self._add(bubble, right=True)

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
            self._add(label(tool_text(text), "tool"))
            self._set_working(tool_text(text))
        elif kind == "output":
            lines = text.strip().splitlines()
            name = "fail" if re.search(r"\d+ (failed|error)", text) else "pass" if " passed" in text else "output"
            self._add(label("\n".join(lines[-6:]), name))
            found = {w: n for n, w in TESTS.findall(text)}
            if found:
                self.tests_text = f"tests {found.get('passed', 0)} passed, {found.get('failed', 0)} failed"
        elif kind == "error":
            self._add(label(text, "error"))
        elif kind in ("spec", "check"):
            self._add(label(text, "info"))
        elif kind == "review":
            self._add(label("Review: approved" if text == "approved" else f"Review found issues:\n{text}",
                            "info" if text == "approved" else "fail"))
            self._set_working("fixing review issues" if text != "approved" else "finishing")
        elif kind == "tasks":
            self._add(label(text, "output"))
            done = sum(line.startswith(("[x]", "[-]")) for line in text.splitlines())
            self._set_working(f"tasks {done}/{len(text.splitlines())} done")
        elif kind == "turn":
            self.turns += 1
            self._set_cost(float(text.rsplit("total $", 1)[-1].rstrip(")")))
            if not replay:
                self._set_working("waiting for the model")
        elif kind == "done":
            data = json.loads(text)
            note = "" if data["status"] == "done" else f"stopped ({data['status']})  ·  "
            info = label(f"{note}{data['turns']} steps  ·  {data['seconds']}s  ·  ${data['cost']:.4f}"
                         + (f"  ·  {self.tests_text}" if self.tests_text else ""), "info")
            info.setStyleSheet(f"color: {FAINT};")
            self._add(info)

    def _set_cost(self, total):
        self.meter.setValue(int(min(total, COST_LIMIT) / COST_LIMIT * 1000))
        ratio = total / COST_LIMIT
        color = GOOD if ratio < 0.6 else WARN if ratio < 0.85 else BAD
        self.meter.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 2px; }}")
        self.cost_label.setText(f"${total:.4f} of ${COST_LIMIT:.2f} for this chat")

    def _set_working(self, what):
        self.working_text = what

    def _animate_working(self):
        self.dots = (self.dots + 1) % 4
        self.working.setText(f"Working: {self.working_text}{'.' * self.dots}")

    # ---------------- models ----------------

    def load_models(self):
        """Fill the model list from the provider in the background; the defaults show until then."""
        provider, key = self.settings["provider"], self.settings["key"]
        saved = self.store.value("model", "")
        other = any(saved in names for p, names in MODELS.items() if p != provider)
        self.set_models(provider, [{"id": m, "free": m.endswith(":free") or m == FREE_AUTO} for m in MODELS[provider]],
                        current=MODELS[provider][0] if other or not saved else saved)

        def work():
            try:
                self.bridge.models.emit(provider, list_models(provider, key))
            except LLMError:
                pass  # no network or no key yet: keep the defaults
        if provider != "deepseek" or key:
            threading.Thread(target=work, daemon=True).start()

    def set_models(self, provider, models, current=None):
        if provider != self.settings["provider"]:
            return  # an old answer for a provider we switched away from
        current = current or self.model_id()
        self.model.blockSignals(True)
        self.model.clear()
        paid_started = False
        for m in models:
            if not m["free"] and not paid_started and self.model.count():
                self.model.insertSeparator(self.model.count())
                paid_started = True
            name = "Any free model (auto)" if m["id"] == FREE_AUTO else m["id"]
            self.model.addItem(name, m["id"])
            if m["free"]:
                self.model.setItemData(self.model.count() - 1, "Free", Qt.ToolTipRole)
        index = self.model.findData(current)
        if index >= 0:
            self.model.setCurrentIndex(index)
        else:
            self.model.setEditText(current)
        self.model.blockSignals(False)

    def model_id(self):
        text = self.model.currentText().strip()
        index = self.model.findText(text)
        return self.model.itemData(index) if index >= 0 else text

    # ---------------- chats ----------------

    def refresh_chats(self):
        self.chat_list.clear()
        for chat in list_chats():
            item = QListWidgetItem()
            item.setData(Qt.UserRole, chat["id"])
            item.setData(Qt.UserRole + 1, chat["title"])
            item.setToolTip(f"{chat['title']}\n{chat['workspace']}\n{time.ctime(chat['updated'] or 0)}")
            row = ChatRow(chat, self.remove_chat)
            item.setSizeHint(row.sizeHint())
            self.chat_list.addItem(item)
            self.chat_list.setItemWidget(item, row)
            if self.session and chat["id"] == self.session.chat_id:
                item.setSelected(True)

    def remove_chat(self, chat_id):
        if self.busy and self.session and self.session.chat_id == chat_id:
            return
        if not confirm(self, "Delete this chat?", "The conversation is removed. Files in the workspace stay.",
                       "Delete", "danger"):
            return
        if self.session and self.session.chat_id == chat_id:
            self.new_chat()
        delete_chat(chat_id)
        self.refresh_chats()

    def open_chat(self, chat_id):
        if self.busy or (self.session and self.session.chat_id == chat_id):
            return
        try:
            self.session = Session.load(chat_id, self._llm(), ask=self._ask_from_worker,
                                        on_event=lambda k, t: self.bridge.event.emit(k, t))
        except (OSError, ValueError, KeyError) as e:
            self._add(label(f"Could not open this chat: {e}", "error"))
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
        recent = [p for p in (self.store.value("recent", []) or []) if Path(p).is_dir()]
        d = WorkspaceDialog(self, recent)
        if d.exec() and d.choice:
            self.set_workspace(d.choice)
        return bool(self.workspace)

    def set_workspace(self, path):
        if path == self.workspace or self.busy:
            return
        self.workspace = path
        self.store.setValue("workspace", path)
        recent = [path] + [p for p in (self.store.value("recent", []) or []) if p != path]
        self.store.setValue("recent", recent[:8])
        self._refresh_workspace()
        if self.session:  # a chat belongs to one folder: start a new one
            self.new_chat()

    def _refresh_workspace(self):
        p = Path(self.workspace) if self.workspace else None
        self.ws_btn.setText(f"  {p.name or p}" if p else "  Choose a workspace")
        self.ws_btn.setToolTip(str(p) if p else "The folder the agent works in")
        self.open_btn.setVisible(bool(p))

    def open_workspace(self):
        if self.workspace and Path(self.workspace).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.workspace))

    def open_settings(self):
        d = SettingsDialog(self, self.settings)
        if not d.exec():
            return
        old = self.settings
        self.settings = d.values()
        self.store.setValue("provider", self.settings["provider"])
        self.store.setValue("remember", "true" if self.settings["remember"] else "false")
        self.store.setValue("key", self.settings["key"] if self.settings["remember"] else "")
        if (old["provider"], old["key"]) != (self.settings["provider"], self.settings["key"]):
            self.store.setValue("model", "")  # model names differ per provider
            self.load_models()
        if self.session:
            self.session.llm = self.session.agent.llm = self._llm()

    def use_preset(self, text, files=()):
        self.input.setPlainText(text)
        for f in files:
            if Path(f).is_file():
                self.add_attachment(str(f))
        self.input.setFocus()

    def attach_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Attach files", self.workspace or str(Path.home()))
        for f in files:
            self.add_attachment(f)

    def add_attachment(self, path):
        if path in self.attachments:
            return
        self.attachments.append(path)
        chip = QFrame(objectName="chip")
        row = QHBoxLayout(chip)
        row.setContentsMargins(8, 3, 3, 3)
        row.setSpacing(4)
        pic = QLabel()
        pic.setPixmap(icon("file", MUTED, 14).pixmap(14, 14))
        row.addWidget(pic)
        row.addWidget(QLabel(Path(path).name))
        x = icon_button("x", "Remove", 13, "rowDelete", MUTED)
        x.clicked.connect(lambda: (self.attachments.remove(path), chip.deleteLater(), self._update_send()))
        row.addWidget(x)
        self.chips.insertWidget(self.chips.count() - 1, chip)
        self._update_send()

    def _clear_attachments(self):
        self.attachments = []
        while self.chips.count() > 1:
            self.chips.takeAt(0).widget().deleteLater()

    # ---------------- sending ----------------

    def _llm(self):
        self.store.setValue("model", self.model_id())
        return LLM(self.settings["key"], self.settings["provider"], self.model_id())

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
            self.open_settings()  # ask for what is missing instead of showing an error
            if not self.settings["key"]:
                return
        if not self.workspace and not self.choose_workspace():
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
        d = Dialog(self, "Allow this?", question, width=500, arm_ms=600)
        d.add_buttons(("Deny", "deny", None), ("Allow once", "once", None), ("Allow for this chat", "run", "primary"))
        d.exec()
        reply.put(d.choice or "deny")

    def on_done(self, result):
        self._busy(False)
        self.refresh_chats()

    def on_failed(self, message):
        self._busy(False)
        self._add(label(message, "error"))
        self.refresh_chats()

    def _busy(self, busy):
        self.busy = busy
        self.send_btn.setIcon(icon("stop" if busy else "send", BG, 18))
        self.send_btn.setToolTip("Stop" if busy else "Send")
        self._update_send()
        if busy:
            self.working_text = "starting"
            self.working_timer.start()
        else:
            self.working_timer.stop()
            self.working.setText("")

    def _update_send(self):
        ready = self.busy or bool(self.input.toPlainText().strip() or self.attachments)
        self.send_btn.setEnabled(ready)
        if not self.busy:
            self.send_btn.setIcon(icon("send", BG if ready else FAINT, 18))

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
            if not confirm(self, "Stop and quit?", "The agent is still working on your request.", "Quit", "danger"):
                e.ignore()
                return
            self.stop.set()
        e.accept()


def main():
    if sys.platform.startswith("linux"):
        # the desktop's own file and folder pickers instead of Qt's basic one. Themes made for
        # other Qt versions (e.g. qt5ct) cannot load here and would leave us with the basic one.
        if os.environ.get("QT_QPA_PLATFORMTHEME") not in ("gtk3", "xdgdesktopportal"):
            os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Mini Code Agent")
    app.setStyle(NoButtonIcons("Fusion"))
    app.setStyleSheet(STYLE)
    win = MainWindow()
    win.show()
    QTimer.singleShot(0, win.input.setFocus)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
