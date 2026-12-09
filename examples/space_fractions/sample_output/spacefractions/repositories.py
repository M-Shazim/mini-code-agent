"""JSON-backed repositories for questions and player progress.

The architecture document calls for durable question data and game state. In
this offline desktop port, SQL/Redis are replaced by atomic JSON files in a
local data directory. Files are written with a temporary file + ``replace``
so a partially written file is never left behind.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .game.defaults import default_questions
from .game.question import Question


@dataclass(frozen=True)
class ProgressSummary:
    username: str
    last: dict[str, Any] | None
    best: dict[str, Any] | None


class QuestionRepository:
    """Persist the question bank to a JSON file."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> list[Question]:
        """Return all questions, seeding the file on first use."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            questions = default_questions()
            self._write(questions)
            return questions
        with self.path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
        return [Question.from_dict(item) for item in raw["questions"]]

    def add_question(self, question: Question) -> None:
        questions = self.load()
        if any(item.id == question.id for item in questions):
            raise ValueError(f"A question with id '{question.id}' already exists")
        questions.append(question)
        self._write(questions)

    def update_question(self, question: Question) -> None:
        questions = self.load()
        for index, item in enumerate(questions):
            if item.id == question.id:
                questions[index] = question
                self._write(questions)
                return
        raise KeyError(f"No question with id '{question.id}'")

    def delete_question(self, question_id: str) -> None:
        questions = self.load()
        remaining = [item for item in questions if item.id != question_id]
        if len(remaining) == len(questions):
            raise KeyError(f"No question with id '{question_id}'")
        self._write(remaining)

    def _write(self, questions: list[Question]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"questions": [question.to_dict() for question in questions]}
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(self.path)


class ProgressRepository:
    """Persist the most recent game and the best percentage."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def save_result(self, username: str, correct: int, total: int) -> None:
        if total <= 0:
            raise ValueError("total must be greater than zero")
        percent = round(correct / total * 100, 1)
        summary = self.load_summary()
        record = {"correct": correct, "total": total, "percent": percent}

        best = summary.best
        if best is None or percent > float(best["percent"]):
            best = record
        payload = {"username": username, "last": record, "best": best}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def load_summary(self) -> ProgressSummary:
        if not self.path.exists():
            return ProgressSummary(username="", last=None, best=None)
        with self.path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        return ProgressSummary(
            username=str(payload.get("username", "")),
            last=payload.get("last"),
            best=payload.get("best"),
        )
