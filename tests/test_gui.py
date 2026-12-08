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
    monkeypatch.setattr(gui, "list_models", lambda *a: [])  # no network in tests

    win = gui.MainWindow()
    win.settings["key"] = "test"
    win.set_workspace(str(tmp_path / "ws"))
    win.input.setPlainText("hi there")
    win.send_or_stop()
    wait_until(app, lambda: not win.busy)

    assert "Hello! What should we build?" in texts(win)
    assert win.chat_list.count() == 1 and win.chat_list.item(0).data(gui.Qt.UserRole + 1) == "hi there"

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


def test_model_list_and_bubble_width(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "QSettings", lambda *a: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    win = gui.MainWindow()
    win.settings["provider"] = "openrouter"
    win.set_models("openrouter", [{"id": gui.FREE_AUTO, "free": True}, {"id": "a/b:free", "free": True},
                                  {"id": "paid/x", "free": False}], current=gui.FREE_AUTO)
    assert win.model.currentText() == "Any free model (auto)" and win.model_id() == gui.FREE_AUTO
    win.model.setEditText("my/exact-model")  # a typed name is used as it is
    assert win.model_id() == "my/exact-model"

    win.add_user("hi", [])
    bubble = win.chat.findChildren(gui.QFrame, "user")[-1]
    assert bubble.maximumWidth() < 120  # a short message gets a small bubble


def test_popup_waits_for_the_answer(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "QSettings", lambda *a: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    monkeypatch.setattr(gui, "list_models", lambda *a: [])
    win = gui.MainWindow()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(50, lambda: win.findChild(gui.Dialog).default.click())
    assert gui.confirm(win, "Delete this chat?", "text", "Delete", "danger") is True
    QTimer.singleShot(50, lambda: win.findChild(gui.Dialog).reject())
    assert gui.confirm(win, "Delete this chat?", "text") is False


def test_permission_popup_ignores_clicks_right_after_it_appears(tmp_path, monkeypatch):
    import queue
    from PySide6.QtCore import QTimer
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "QSettings", lambda *a: QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    monkeypatch.setattr(gui, "list_models", lambda *a: [])
    win = gui.MainWindow()
    reply = queue.Queue()
    clicks = []

    def click(button_index):
        d = win.findChild(gui.Dialog)
        clicks.append(d.buttons[button_index].isEnabled())
        d.buttons[button_index].click()

    QTimer.singleShot(50, lambda: click(0))   # "Deny" too soon: ignored
    QTimer.singleShot(900, lambda: click(1))  # "Allow once" after the pop-up settled
    win.on_ask("The agent wants to run:\npytest -q", reply)
    assert clicks == [False, True] and reply.get_nowait() == "once"
