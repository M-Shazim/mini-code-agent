"""Fraction question model.

Mirrors the ``Question`` class from the Logic View class diagram:
- ``id: string``
- ``prompt: string``
- ``options: List<string>``
- ``getPrompt(): string``
- ``getOptions(): List<string>``

The sequence diagram also asks a question to check an answer, so a
``check_answer`` method is included here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Question:
    id: str
    prompt: str
    options: tuple[str, ...]
    correct_answer: str

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("Question id must not be empty")
        if not self.prompt.strip():
            raise ValueError("Question prompt must not be empty")
        if len(self.options) < 2:
            raise ValueError("A question needs at least two options")
        if self.correct_answer not in self.options:
            raise ValueError("correct_answer must be one of the options")

    def get_prompt(self) -> str:
        """Return the question prompt."""
        return self.prompt

    def get_options(self) -> list[str]:
        """Return the answer options as a list."""
        return list(self.options)

    def check_answer(self, answer: str) -> bool:
        """Return True when ``answer`` is the correct option."""
        return answer.strip() == self.correct_answer.strip()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "prompt": self.prompt,
            "options": list(self.options),
            "correct_answer": self.correct_answer,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Question":
        return cls(
            id=str(data["id"]),
            prompt=str(data["prompt"]),
            options=tuple(str(option) for option in data["options"]),
            correct_answer=str(data["correct_answer"]),
        )
