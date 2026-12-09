"""Local component boundaries from the Development View component diagram.

The diagram shows four artifacts:

    GameComponent -- QuestionComponent
    GameComponent -- UserComponent
    GameComponent -- AdminComponent

In a desktop application these are ordinary Python objects rather than
network services, but each keeps its own responsibility:

- ``QuestionComponent`` owns the question bank.
- ``GameComponent`` creates and runs a game against those questions.
- ``UserComponent`` owns the player identity and score history.
- ``AdminComponent`` owns admin authentication and question updates.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .admin.admin import Admin
from .game.game import Game, GameState
from .game.question import Question
from .repositories import ProgressRepository, ProgressSummary, QuestionRepository
from .user.user import User

DEFAULT_ADMIN_PASSWORD = "space-admin"


class QuestionComponent:
    """Question management and persistence."""

    def __init__(self, repository: QuestionRepository):
        self._repository = repository

    def get_questions(self) -> list[Question]:
        return self._repository.load()

    def get_question(self, question_id: str) -> Question | None:
        for question in self.get_questions():
            if question.id == question_id:
                return question
        return None

    def get_prompt(self, question: Question) -> str:
        return question.get_prompt()

    def check_answer(self, question: Question, answer: str) -> bool:
        return question.check_answer(answer)

    def add_question(self, question: Question) -> None:
        self._repository.add_question(question)

    def update_question(self, question: Question) -> None:
        self._repository.update_question(question)

    def delete_question(self, question_id: str) -> None:
        self._repository.delete_question(question_id)


class GameComponent:
    """Create games and coordinate a game with its questions."""

    def __init__(self, question_component: QuestionComponent, shuffle: bool = True):
        self._question_component = question_component
        self._shuffle = shuffle

    def new_game(self, max_questions: int | None = None) -> Game:
        questions = self._question_component.get_questions()
        if not questions:
            raise ValueError("The question bank is empty")
        if self._shuffle:
            shuffled = list(questions)
            # ``random`` is imported locally so tests can monkeypatch it easily.
            import random

            random.shuffle(shuffled)
            questions = shuffled
        if max_questions is not None:
            questions = questions[:max_questions]
        return Game(questions=questions)

    def get_prompt(self, game: Game) -> str:
        return self._question_component.get_prompt(game.current_question())

    def submit_answer(self, game: Game, answer: str) -> bool:
        question = game.current_question()
        result = self._question_component.check_answer(question, answer)
        return game.submit_answer(answer)

    def pause(self, game: Game) -> None:
        game.pause()

    def resume(self, game: Game) -> None:
        game.resume()


class UserComponent:
    """Player identity and score history."""

    def __init__(self, progress_repository: ProgressRepository):
        self._progress_repository = progress_repository

    def create_user(self, username: str) -> User:
        clean_name = username.strip() or "Cadet"
        return User(id=uuid4().hex[:12], username=clean_name)

    def save_result(self, username: str, correct: int, total: int) -> None:
        self._progress_repository.save_result(username, correct, total)

    def get_progress(self) -> ProgressSummary:
        return self._progress_repository.load_summary()


class AdminComponent:
    """Admin authentication and question-bank updates."""

    def __init__(self, question_component: QuestionComponent, password: str | None = None):
        self._question_component = question_component
        self._password = password or os.environ.get(
            "SPACE_FRACTIONS_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD
        )

    def authenticate(self, candidate: str) -> bool:
        return secrets.compare_digest(str(candidate), self._password)

    def create_admin(self, username: str) -> Admin:
        return Admin(id=uuid4().hex[:12], username=username)

    def list_questions(self) -> list[Question]:
        return self._question_component.get_questions()

    def add_question(self, question: Question) -> None:
        self._question_component.add_question(question)

    def update_question(self, question: Question) -> None:
        self._question_component.update_question(question)

    def delete_question(self, question_id: str) -> None:
        self._question_component.delete_question(question_id)


@dataclass
class AppComponents:
    game: GameComponent
    user: UserComponent
    admin: AdminComponent
    questions: QuestionComponent


def default_data_dir() -> Path:
    """Return the local data directory used by the application."""
    configured = os.environ.get("SPACE_FRACTIONS_DATA_DIR")
    if configured:
        return Path(configured)
    return Path.cwd() / "data"


def build_components(
    data_dir: str | Path | None = None,
    admin_password: str | None = None,
) -> AppComponents:
    """Build the four component objects for a running application."""
    base = Path(data_dir) if data_dir is not None else default_data_dir()
    question_repository = QuestionRepository(base / "questions.json")
    progress_repository = ProgressRepository(base / "progress.json")
    questions = QuestionComponent(question_repository)
    game = GameComponent(questions)
    user = UserComponent(progress_repository)
    admin = AdminComponent(questions, admin_password)
    return AppComponents(game=game, user=user, admin=admin, questions=questions)
