"""Administrator model.

Mirrors the ``Admin`` class from the Logic View class diagram:
``updateQuestions(questions: List<Question>): void``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..game.question import Question


@dataclass
class Admin:
    id: str
    username: str

    def update_questions(self, questions: list[Question]) -> None:
        """Replace the administrator's in-memory question list."""
        self.questions = questions
