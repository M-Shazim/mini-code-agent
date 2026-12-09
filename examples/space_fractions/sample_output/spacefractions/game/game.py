"""Game state machine.

Mirrors the ``Game`` class and the Logic View state diagram:

    [*] --> Playing
    Playing --> Paused : pause()
    Paused --> Playing : resume()
    Playing --> GameOver : gameOver()
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from uuid import uuid4

from .question import Question


class GameState(str, Enum):
    PLAYING = "Playing"
    PAUSED = "Paused"
    GAME_OVER = "GameOver"


@dataclass
class Game:
    """A single play-through. A game is composed of :class:`Question` objects."""

    questions: list[Question]
    id: str = field(default_factory=lambda: uuid4().hex[:12])
    current_index: int = 0
    score: int = 0
    state: GameState = GameState.PLAYING
    last_correct: bool | None = None

    def __post_init__(self) -> None:
        if not self.questions:
            raise ValueError("A game needs at least one question")
        if not 0 <= self.current_index < len(self.questions):
            raise ValueError("current_index is outside the question list")

    def play(self) -> None:
        """Start (or restart) the game."""
        self.state = GameState.PLAYING

    def pause(self) -> None:
        """Transition Playing -> Paused."""
        if self.state is GameState.PLAYING:
            self.state = GameState.PAUSED

    def resume(self) -> None:
        """Transition Paused -> Playing."""
        if self.state is GameState.PAUSED:
            self.state = GameState.PLAYING

    def game_over(self) -> None:
        """Transition Playing -> GameOver."""
        if self.state in (GameState.PLAYING, GameState.PAUSED):
            self.state = GameState.GAME_OVER

    def current_question(self) -> Question:
        """Return the question currently shown to the player."""
        return self.questions[self.current_index]

    def submit_answer(self, answer: str) -> bool:
        """Check the current answer, update the score and advance.

        After the final question the game enters ``GameOver``.
        """
        if self.state is not GameState.PLAYING:
            raise RuntimeError("Cannot submit an answer unless the game is playing")
        question = self.current_question()
        correct = question.check_answer(answer)
        if correct:
            self.score += 1
        self.last_correct = correct
        if self.current_index + 1 >= len(self.questions):
            self.state = GameState.GAME_OVER
        else:
            self.current_index += 1
        return correct

    def view_score(self) -> int:
        """Return the current score."""
        return self.score

    @property
    def total_questions(self) -> int:
        return len(self.questions)

    @property
    def is_over(self) -> bool:
        return self.state is GameState.GAME_OVER
