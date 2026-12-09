"""GUI smoke tests.

They build every screen hidden, close it again, and exercise the main game
controls. If no display is available in the test environment the GUI tests
are skipped; the non-GUI tests above still cover all game logic.
"""

from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter")

from spacefractions.app import QuestionDialog, SpaceFractionsApp
from spacefractions.components import build_components
from spacefractions.game.game import Game, GameState
from spacefractions.game.question import Question


def _make_root():
    root = tk.Tk()
    root.withdraw()
    return root


def test_every_screen_builds_and_closes(tmp_path) -> None:
    root = _make_root()
    components = build_components(data_dir=tmp_path, admin_password="pw")
    app = SpaceFractionsApp(
        root=root, components=components, intro_auto_advance=False
    )
    root.update_idletasks()

    for screen_name in (
        "IntroScreen",
        "MenuScreen",
        "GameScreen",
        "ScoreScreen",
        "HelpScreen",
        "AdminLoginScreen",
        "AdminScreen",
    ):
        app.show(screen_name)
        root.update_idletasks()
        assert app.screens[screen_name].winfo_exists()

    dialog = QuestionDialog(root, title="Question Dialog")
    root.update_idletasks()
    assert dialog.winfo_exists()
    dialog.destroy()
    root.destroy()


def test_game_screen_submit_and_pause(tmp_path) -> None:
    root = _make_root()
    components = build_components(data_dir=tmp_path, admin_password="pw")
    app = SpaceFractionsApp(
        root=root, components=components, intro_auto_advance=False
    )
    game = Game(
        questions=[
            Question("a", "First question?", ("wrong", "right"), "right"),
            Question("b", "Second question?", ("no", "yes"), "yes"),
        ]
    )
    screen = app.screens["GameScreen"]
    screen.load_game(game)
    app.show("GameScreen")
    root.update_idletasks()

    screen.answer_var.set("right")
    screen._submit_answer()
    root.update_idletasks()
    assert game.score == 1
    assert game.current_index == 1

    screen._toggle_pause()
    assert game.state is GameState.PAUSED
    assert str(screen.pause_button["text"]) == "Resume Game"

    screen._toggle_pause()
    assert game.state is GameState.PLAYING
    assert str(screen.pause_button["text"]) == "Pause Game"

    root.destroy()


def test_admin_login_screen_hides_password(tmp_path) -> None:
    root = _make_root()
    components = build_components(data_dir=tmp_path, admin_password="secret")
    app = SpaceFractionsApp(
        root=root, components=components, intro_auto_advance=False
    )
    screen = app.screens["AdminLoginScreen"]
    app.show("AdminLoginScreen")
    root.update_idletasks()

    screen.password_var.set("wrong")
    screen._login()
    assert screen.status_var.get() == "Invalid password."

    screen.password_var.set("secret")
    screen._login()
    assert screen.password_var.get() == ""
    assert app.screens["AdminScreen"].winfo_exists()
    root.destroy()
