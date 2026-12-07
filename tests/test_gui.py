import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed
pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from mini_agent import gui  # noqa: E402
from tests.test_runner import answer, fake  # noqa: E402


def wait_until(app, condition, seconds=5):
    import time
    end = time.time() + seconds
    while not condition() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


def texts(win):
    return [w.text() for w in win.chat.findChildren(QLabel)]


def test_send_reply_and_reopen(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "QSettings", lambda *a: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    llm = fake([answer("Hello! What should we build?"), answer("Still here.")])
    monkeypatch.setattr(gui.MainWindow, "_llm", lambda self: llm)

    win = gui.MainWindow()
    win.settings["key"] = "test"
    win.set_workspace(str(tmp_path / "ws"))
    win.input.setPlainText("hi there")
    win.send_or_stop()
    wait_until(app, lambda: not win.busy)

    assert "Hello! What should we build?" in texts(win)
    assert win.chat_list.count() == 1 and win.chat_list.item(0).text().startswith("hi there")

    chat_id = win.chat_list.item(0).data(gui.Qt.UserRole)
    win.new_chat()
    assert "Hello! What should we build?" not in texts(win)
    win.open_chat(chat_id)
    app.processEvents()
    assert "hi there" in texts(win) and "Hello! What should we build?" in texts(win)

    win.input.setPlainText("still there?")  # the reopened chat keeps going
    win.send_or_stop()
    wait_until(app, lambda: not win.busy)
    assert "Still here." in texts(win)
