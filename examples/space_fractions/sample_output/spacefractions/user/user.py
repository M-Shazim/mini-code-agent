"""Player (end user) model.

Mirrors the ``User`` class from the Logic View class diagram.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..game.game import Game


@dataclass
class User:
    id: str
    username: str

    def play_game(self, game: Game) -> None:
        game.play()

    def view_score(self, game: Game) -> int:
        return game.view_score()
