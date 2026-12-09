from __future__ import annotations

import pytest

from spacefractions.game.question import Question


def make_question() -> Question:
    return Question(
        id="q1",
        prompt="What is 1/2 + 1/4?",
        options=("1/3", "3/4", "2/6", "2/4"),
        correct_answer="3/4",
    )


def test_get_prompt_and_options() -> None:
    question = make_question()
    assert question.get_prompt() == "What is 1/2 + 1/4?"
    assert question.get_options() == ["1/3", "3/4", "2/6", "2/4"]


def test_check_answer_ignores_surrounding_spaces() -> None:
    question = make_question()
    assert question.check_answer(" 3/4 ")
    assert not question.check_answer("1/3")


def test_correct_answer_must_be_an_option() -> None:
    with pytest.raises(ValueError):
        Question(
            id="bad",
            prompt="Bad question",
            options=("a", "b"),
            correct_answer="c",
        )


def test_question_round_trips_through_dict() -> None:
    question = make_question()
    assert Question.from_dict(question.to_dict()) == question
