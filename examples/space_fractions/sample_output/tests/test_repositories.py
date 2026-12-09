from __future__ import annotations

import pytest

from spacefractions.game.defaults import default_questions
from spacefractions.game.question import Question
from spacefractions.repositories import ProgressRepository, QuestionRepository


def test_question_repository_seeds_defaults_on_first_load(data_dir) -> None:
    repository = QuestionRepository(data_dir / "questions.json")
    questions = repository.load()
    assert len(questions) == len(default_questions())
    assert repository.path.exists()


def test_question_repository_crud_is_persisted(data_dir) -> None:
    repository = QuestionRepository(data_dir / "questions.json")
    repository.load()

    question = Question(
        id="new",
        prompt="New question?",
        options=("yes", "no"),
        correct_answer="yes",
    )
    repository.add_question(question)
    assert any(item.id == "new" for item in repository.load())

    updated = Question(
        id="new",
        prompt="Updated question?",
        options=("yes", "no"),
        correct_answer="no",
    )
    repository.update_question(updated)
    reloaded = repository.load()
    assert next(item for item in reloaded if item.id == "new").prompt == "Updated question?"

    repository.delete_question("new")
    assert all(item.id != "new" for item in repository.load())


def test_question_repository_rejects_duplicate_ids(data_dir) -> None:
    repository = QuestionRepository(data_dir / "questions.json")
    repository.load()
    duplicate = default_questions()[0]
    with pytest.raises(ValueError):
        repository.add_question(duplicate)


def test_question_repository_rejects_missing_update_or_delete(data_dir) -> None:
    repository = QuestionRepository(data_dir / "questions.json")
    repository.load()
    missing = Question("missing", "Missing", ("a", "b"), "a")
    with pytest.raises(KeyError):
        repository.update_question(missing)
    with pytest.raises(KeyError):
        repository.delete_question("missing")


def test_progress_repository_keeps_best_percentage(data_dir) -> None:
    repository = ProgressRepository(data_dir / "progress.json")
    repository.save_result("Ada", 6, 8)
    repository.save_result("Ada", 4, 8)

    summary = repository.load_summary()
    assert summary.username == "Ada"
    assert summary.last["correct"] == 4
    assert summary.best["correct"] == 6
    assert summary.best["percent"] == 75.0


def test_progress_repository_rejects_zero_total(data_dir) -> None:
    repository = ProgressRepository(data_dir / "progress.json")
    with pytest.raises(ValueError):
        repository.save_result("Ada", 0, 0)
