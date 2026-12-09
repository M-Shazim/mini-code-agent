from __future__ import annotations

import pytest

from spacefractions.game.game import Game, GameState
from spacefractions.game.question import Question

Q1 = Question("q1", "1 + 1 = ?", ("1", "2", "3"), "2")
Q2 = Question("q2", "2 + 2 = ?", ("3", "4", "5"), "4")
Q3 = Question("q3", "3 + 3 = ?", ("5", "6", "7"), "6")


def make_game() -> Game:
    return Game(questions=[Q1, Q2, Q3])


def test_game_starts_playing() -> None:
    game = make_game()
    assert game.state is GameState.PLAYING
    assert game.current_index == 0
    assert game.view_score() == 0


def test_game_requires_questions() -> None:
    with pytest.raises(ValueError):
        Game(questions=[])


def test_state_diagram_transitions() -> None:
    game = make_game()

    game.pause()
    assert game.state is GameState.PAUSED
    game.pause()  # Already paused: no change.
    assert game.state is GameState.PAUSED

    game.resume()
    assert game.state is GameState.PLAYING
    game.resume()  # Already playing: no change.
    assert game.state is GameState.PLAYING

    game.game_over()
    assert game.state is GameState.GAME_OVER


def test_correct_and_incorrect_answers_update_score() -> None:
    game = make_game()
    assert game.submit_answer("2") is True
    assert game.view_score() == 1
    assert game.current_index == 1

    assert game.submit_answer("99") is False
    assert game.view_score() == 1
    assert game.current_index == 2


def test_final_answer_ends_game() -> None:
    game = make_game()
    game.submit_answer("2")
    game.submit_answer("4")
    assert game.state is GameState.PLAYING

    game.submit_answer("6")
    assert game.state is GameState.GAME_OVER
    assert game.is_over
    assert game.view_score() == 3
    assert game.total_questions == 3


def test_cannot_submit_after_game_over() -> None:
    game = make_game()
    game.submit_answer("2")
    game.submit_answer("4")
    game.submit_answer("6")
    with pytest.raises(RuntimeError):
        game.submit_answer("6")
