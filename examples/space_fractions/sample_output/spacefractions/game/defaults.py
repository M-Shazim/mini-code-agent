"""Built-in fraction questions used to seed a new question bank."""

from __future__ import annotations

from .question import Question


def default_questions() -> list[Question]:
    """Return the starter set of sixth-grade fraction questions."""
    return [
        Question(
            id="q01",
            prompt="What is 1/2 + 1/4?",
            options=("1/3", "3/4", "2/6", "2/4"),
            correct_answer="3/4",
        ),
        Question(
            id="q02",
            prompt="Which fraction is equivalent to 2/3?",
            options=("4/6", "3/4", "2/5", "5/6"),
            correct_answer="4/6",
        ),
        Question(
            id="q03",
            prompt="Simplify 6/8.",
            options=("3/4", "2/3", "6/8", "4/5"),
            correct_answer="3/4",
        ),
        Question(
            id="q04",
            prompt="What is 3/5 - 1/5?",
            options=("1/5", "2/5", "4/5", "3/10"),
            correct_answer="2/5",
        ),
        Question(
            id="q05",
            prompt="Which fraction is greater: 1/2 or 3/8?",
            options=("1/2", "3/8", "They are equal", "Cannot tell"),
            correct_answer="1/2",
        ),
        Question(
            id="q06",
            prompt="What is 1/3 of 9?",
            options=("2", "3", "6", "1/3"),
            correct_answer="3",
        ),
        Question(
            id="q07",
            prompt="Convert 0.25 to a fraction.",
            options=("1/4", "1/5", "2/5", "1/25"),
            correct_answer="1/4",
        ),
        Question(
            id="q08",
            prompt="What is 5/6 × 2/3?",
            options=("10/18", "7/9", "5/9", "10/12"),
            correct_answer="5/9",
        ),
    ]
