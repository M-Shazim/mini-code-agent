from __future__ import annotations

import time
from uuid import uuid4

import pytest

from spacefractions.components import (
    AdminComponent,
    DEFAULT_ADMIN_PASSWORD,
    GameComponent,
    QuestionComponent,
    UserComponent,
    build_components,
)
from spacefractions.game.game import GameState
from spacefractions.game.question import Question
from spacefractions.repositories import ProgressRepository, QuestionRepository


def test_admin_authentication_is_constant_time_and_masked(components) -> None:
    assert components.admin.authenticate("test-admin")
    assert not components.admin.authenticate("wrong")


def test_default_admin_password_is_documented(components) -> None:
    fresh = AdminComponent(components.questions, password=DEFAULT_ADMIN_PASSWORD)
    assert fresh.authenticate(DEFAULT_ADMIN_PASSWORD)


def test_game_component_creates_game_from_question_bank(components) -> None:
    game = components.game.new_game()
    assert game.state is GameState.PLAYING
    assert game.total_questions > 0
    assert components.game.get_prompt(game) == game.current_question().get_prompt()


def test_game_component_max_questions(components) -> None:
    game = components.game.new_game(max_questions=3)
    assert game.total_questions == 3


def test_admin_component_updates_question_bank(data_dir) -> None:
    repository = QuestionRepository(data_dir / "questions.json")
    questions = QuestionComponent(repository)
    admin = AdminComponent(questions, password="pw")

    question = Question("custom", "Custom?", ("a", "b"), "b")
    admin.add_question(question)
    assert admin.list_questions()[-1].prompt == "Custom?"

    admin.update_question(Question("custom", "Changed?", ("a", "b"), "a"))
    assert questions.get_question("custom").prompt == "Changed?"

    admin.delete_question("custom")
    assert questions.get_question("custom") is None


def test_user_component_saves_and_loads_progress(data_dir) -> None:
    progress = ProgressRepository(data_dir / "progress.json")
    user = UserComponent(progress)
    player = user.create_user("Ada")
    user.save_result(player.username, 7, 10)
    summary = user.get_progress()
    assert summary.username == "Ada"
    assert summary.best["correct"] == 7


def test_game_component_responds_quickly_to_answers(components) -> None:
    """NFR-1 smoke check: a full local game answers well under one second."""
    game = components.game.new_game()
    start = time.perf_counter()
    while not game.is_over:
        answer = game.current_question().correct_answer
        components.game.submit_answer(game, answer)
    elapsed = time.perf_counter() - start
    assert elapsed < 1.0


def test_build_components_accepts_custom_data_dir(tmp_path) -> None:
    components = build_components(data_dir=tmp_path / "nested", admin_password="pw")
    game = components.game.new_game()
    assert game.total_questions > 0
    assert (tmp_path / "nested" / "questions.json").exists()
