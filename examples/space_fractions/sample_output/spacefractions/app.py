"""Tkinter desktop UI for Space Fractions.

Screens implemented:

- IntroScreen: animated star-field "movie" intro.
- MenuScreen: main menu and player name.
- GameScreen: fraction questions, pause/resume, running score.
- ScoreScreen: game-over feedback and score history.
- HelpScreen: how to play.
- AdminLoginScreen: masked admin access check.
- AdminScreen: add/edit/delete questions.

The flow follows the Process View activity diagram:
start -> play game -> (game over?) -> calculate score -> display score -> stop.
"""

from __future__ import annotations

import uuid
from tkinter import messagebox

import tkinter as tk

from .components import AppComponents, build_components
from .game.game import Game, GameState
from .game.question import Question

# Space theme colours.
BG = "#0b1026"
PANEL_BG = "#141b38"
BUTTON_BG = "#274b8f"
BUTTON_ACTIVE = "#3568c6"
BUTTON_FG = "#ffffff"
TEXT = "#e7efff"
MUTED = "#a9b8d8"
SUCCESS = "#7ef0a8"
ERROR = "#ff9b9b"
ACCENT = "#8fd3ff"


class Screen(tk.Frame):
    """Base class for a full-window screen."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, bg=BG)
        self.app = app

    def on_show(self) -> None:
        """Called just before this screen is raised."""

    def on_hide(self) -> None:
        """Called when the application switches away from this screen."""


def styled_button(parent: tk.Widget, text: str, command, **kwargs) -> tk.Button:
    options = dict(
        text=text,
        command=command,
        bg=BUTTON_BG,
        fg=BUTTON_FG,
        activebackground=BUTTON_ACTIVE,
        activeforeground=BUTTON_FG,
        relief="flat",
        borderwidth=0,
        padx=14,
        pady=8,
        font=("Verdana", 11, "bold"),
        cursor="hand2",
    )
    options.update(kwargs)
    return tk.Button(parent, **options)


class IntroScreen(Screen):
    """Animated title screen that acts as the introductory movie."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        self._running = False
        self._after_id: str | None = None

        self.canvas = tk.Canvas(self, bg="#04061a", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_resize)

        self.stars: list[tuple[int, int, int, int]] = []
        for _ in range(90):
            x = self._random_x()
            y = self._random_y()
            radius = 1 if (x + y) % 3 else 2
            self.stars.append((x, y, radius, radius + 1))
        self._star_ids: list[int] = []
        self._redraw_stars()

        self.title_id = self.canvas.create_text(
            400,
            200,
            text="SPACE FRACTIONS",
            fill=ACCENT,
            font=("Verdana", 36, "bold"),
        )
        self.subtitle_id = self.canvas.create_text(
            400,
            255,
            text="A fraction adventure for sixth-grade astronauts",
            fill=TEXT,
            font=("Verdana", 14),
        )
        self.tagline_id = self.canvas.create_text(
            400,
            295,
            text="Solve fraction puzzles  •  Earn your mission score",
            fill=MUTED,
            font=("Verdana", 12),
        )

        button_area = tk.Frame(self, bg="#04061a")
        button_area.place(relx=0.5, rely=0.62, anchor="center")
        styled_button(button_area, "Skip Intro", self.app.show_menu).pack(pady=10)

    def _random_x(self) -> int:
        import random

        return random.randint(0, 800)

    def _random_y(self) -> int:
        import random

        return random.randint(0, 600)

    def _on_resize(self, event) -> None:
        self.canvas.coords(self.title_id, event.width / 2, event.height * 0.36)
        self.canvas.coords(self.subtitle_id, event.width / 2, event.height * 0.44)
        self.canvas.coords(self.tagline_id, event.width / 2, event.height * 0.50)

    def _redraw_stars(self) -> None:
        for star_id in self._star_ids:
            self.canvas.delete(star_id)
        self._star_ids = [
            self.canvas.create_oval(x, y, x + radius, y + radius, fill="#cfe6ff", outline="")
            for x, y, radius, _ in self.stars
        ]

    def start_animation(self) -> None:
        if self._running:
            return
        self._running = True
        self._animate()

    def stop_animation(self) -> None:
        self._running = False
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None

    def _animate(self) -> None:
        if not self._running:
            return
        new_stars = []
        for x, y, radius, _ in self.stars:
            y += 1 + radius
            if y > (self.winfo_height() if self.winfo_exists() else 600):
                y = -radius
            new_stars.append((x, y, radius, radius + 1))
        self.stars = new_stars
        self._redraw_stars()
        self._after_id = self.after(30, self._animate)

    def on_show(self) -> None:
        self.start_animation()

    def on_hide(self) -> None:
        self.stop_animation()


class MenuScreen(Screen):
    """Main menu: play, view score, help, admin and exit."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        self.username_var = tk.StringVar(value="Cadet")
        self.summary_var = tk.StringVar(value="")

        panel = tk.Frame(self, bg=PANEL_BG, padx=40, pady=30)
        panel.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            panel,
            text="Main Menu",
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 26, "bold"),
        ).pack(pady=(0, 10))

        player_row = tk.Frame(panel, bg=PANEL_BG)
        player_row.pack(pady=6)
        tk.Label(
            player_row,
            text="Player:",
            bg=PANEL_BG,
            fg=TEXT,
            font=("Verdana", 11),
        ).pack(side="left", padx=(0, 8))
        tk.Entry(
            player_row,
            textvariable=self.username_var,
            width=18,
            bg="#0e1430",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Verdana", 11),
        ).pack(side="left", ipady=4)

        tk.Label(
            panel,
            textvariable=self.summary_var,
            bg=PANEL_BG,
            fg=MUTED,
            font=("Verdana", 9),
        ).pack(pady=(8, 12))

        buttons = [
            ("Play Game", self.app.start_game),
            ("View Score", self.app.show_score_history),
            ("Help", self.app.show_help),
            ("Admin", self.app.show_admin_login),
            ("Exit", self.app.quit_app),
        ]
        for text, command in buttons:
            styled_button(panel, text, command, width=22).pack(pady=5)

        self.refresh()

    def refresh(self) -> None:
        progress = self.app.components.user.get_progress()
        if progress.last is None:
            self.summary_var.set("No missions completed yet.")
        else:
            self.summary_var.set(
                f"Last mission: {progress.last['correct']}/{progress.last['total']}  "
                f"({progress.last['percent']:.0f}%)   |   "
                f"Best: {progress.best['percent']:.0f}%"
            )

    def on_show(self) -> None:
        self.refresh()


class GameScreen(Screen):
    """Play one mission: fraction questions with pause/resume."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        self.game: Game | None = None
        self.answer_var = tk.StringVar(value="")
        self.header_var = tk.StringVar(value="Ready for launch")
        self.score_var = tk.StringVar(value="Score: 0")
        self.feedback_var = tk.StringVar(value="Answer questions to earn your score.")

        header = tk.Frame(self, bg=PANEL_BG, padx=18, pady=12)
        header.pack(fill="x", padx=16, pady=(16, 8))
        tk.Label(
            header,
            textvariable=self.header_var,
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 13, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            textvariable=self.score_var,
            bg=PANEL_BG,
            fg=TEXT,
            font=("Verdana", 13, "bold"),
        ).pack(side="right")

        self.prompt_var = tk.StringVar(value="Press Play Game on the main menu to start a mission.")
        prompt_card = tk.Frame(self, bg=PANEL_BG, padx=22, pady=18)
        prompt_card.pack(fill="x", padx=16, pady=8)
        tk.Label(
            prompt_card,
            textvariable=self.prompt_var,
            bg=PANEL_BG,
            fg=TEXT,
            wraplength=680,
            justify="center",
            font=("Verdana", 16, "bold"),
        ).pack()

        self.options_frame = tk.Frame(self, bg=BG)
        self.options_frame.pack(fill="both", expand=True, padx=16, pady=8)

        tk.Label(
            self,
            textvariable=self.feedback_var,
            bg=BG,
            fg=SUCCESS,
            font=("Verdana", 11, "bold"),
        ).pack(pady=(4, 8))

        controls = tk.Frame(self, bg=BG)
        controls.pack(pady=(0, 20))
        self.submit_button = styled_button(controls, "Submit Answer", self._submit_answer)
        self.submit_button.pack(side="left", padx=6)
        self.pause_button = styled_button(controls, "Pause Game", self._toggle_pause)
        self.pause_button.pack(side="left", padx=6)
        styled_button(controls, "Quit Game", self.app.show_menu).pack(side="left", padx=6)

        self.radio_buttons: list[tk.Radiobutton] = []

    def load_game(self, game: Game) -> None:
        self.game = game
        self.answer_var.set("")
        self.feedback_var.set("Select an answer and press Submit Answer.")
        self.pause_button.config(text="Pause Game", command=self._toggle_pause)
        self._show_current_question()
        self._set_answer_controls_enabled(True)

    def _show_current_question(self) -> None:
        if self.game is None:
            return
        question = self.game.current_question()
        self.header_var.set(
            f"Question {self.game.current_index + 1} of {self.game.total_questions}"
        )
        self.score_var.set(f"Score: {self.game.view_score()}")
        self.prompt_var.set(question.get_prompt())

        for widget in self.options_frame.winfo_children():
            widget.destroy()
        self.radio_buttons = []
        if question.get_options():
            self.answer_var.set(question.get_options()[0])
        for option in question.get_options():
            button = tk.Radiobutton(
                self.options_frame,
                text=option,
                variable=self.answer_var,
                value=option,
                bg=PANEL_BG,
                fg=TEXT,
                selectcolor="#1b2547",
                activebackground=PANEL_BG,
                activeforeground=ACCENT,
                indicatoron=False,
                width=46,
                anchor="w",
                padx=18,
                pady=8,
                font=("Verdana", 11),
                cursor="hand2",
            )
            button.pack(pady=4)
            self.radio_buttons.append(button)

    def _set_answer_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for button in self.radio_buttons:
            button.config(state=state)
        self.submit_button.config(state=state)

    def _submit_answer(self) -> None:
        if self.game is None:
            return
        answer = self.answer_var.get()
        if not answer:
            self.feedback_var.set("Select an answer first.")
            return
        try:
            correct = self.app.components.game.submit_answer(self.game, answer)
        except RuntimeError as error:
            self.feedback_var.set(str(error))
            return

        if correct:
            self.feedback_var.set("Correct! Well done, astronaut.")
        else:
            self.feedback_var.set(
                f"Not quite. The correct answer was {self.game.questions[self.game.current_index - 1].correct_answer}."
                if self.game.current_index > 0
                else f"Not quite. The correct answer was {self.game.current_question().correct_answer}."
            )

        if self.game.is_over:
            self.app.show_score(self.game)
        else:
            self._show_current_question()

    def _toggle_pause(self) -> None:
        if self.game is None:
            return
        if self.game.state is GameState.PLAYING:
            self.app.components.game.pause(self.game)
            self.pause_button.config(text="Resume Game")
            self.feedback_var.set("Game paused. Press Resume to continue.")
            self._set_answer_controls_enabled(False)
        elif self.game.state is GameState.PAUSED:
            self.app.components.game.resume(self.game)
            self.pause_button.config(text="Pause Game")
            self.feedback_var.set("Game resumed.")
            self._set_answer_controls_enabled(True)


class ScoreScreen(Screen):
    """Game-over feedback and the View Score use case."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        self.title_var = tk.StringVar(value="Game Over")
        self.body_var = tk.StringVar(value="No mission played yet.")
        self.feedback_var = tk.StringVar(value="Play a game to see your score.")

        panel = tk.Frame(self, bg=PANEL_BG, padx=44, pady=34)
        panel.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            panel,
            textvariable=self.title_var,
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 24, "bold"),
        ).pack(pady=(0, 12))
        tk.Label(
            panel,
            textvariable=self.body_var,
            bg=PANEL_BG,
            fg=TEXT,
            font=("Verdana", 16, "bold"),
        ).pack()
        tk.Label(
            panel,
            textvariable=self.feedback_var,
            bg=PANEL_BG,
            fg=MUTED,
            wraplength=520,
            justify="center",
            font=("Verdana", 11),
        ).pack(pady=(12, 18))

        buttons = tk.Frame(panel, bg=PANEL_BG)
        buttons.pack()
        self.play_again_button = styled_button(buttons, "Play Again", self.app.start_game)
        self.play_again_button.pack(side="left", padx=6)
        styled_button(buttons, "Main Menu", self.app.show_menu).pack(side="left", padx=6)

    def show_result(self, game: Game) -> None:
        correct = game.view_score()
        total = game.total_questions
        percent = round(correct / total * 100, 1)
        self.app.components.user.save_result(
            self.app.user.username, correct, total
        )
        self.title_var.set("Mission Complete")
        self.body_var.set(f"You scored {correct} out of {total} ({percent:.0f}%)")
        self.feedback_var.set(self._feedback_for(percent))
        self.play_again_button.pack()

    def show_history(self) -> None:
        progress = self.app.components.user.get_progress()
        self.play_again_button.pack_forget()
        if progress.last is None:
            self.title_var.set("Score History")
            self.body_var.set("No missions completed yet.")
            self.feedback_var.set("Play a game to create your first score.")
        else:
            self.title_var.set("Score History")
            self.body_var.set(
                f"Last: {progress.last['correct']}/{progress.last['total']} "
                f"({progress.last['percent']:.0f}%)"
            )
            self.feedback_var.set(
                f"Best mission: {progress.best['correct']}/{progress.best['total']} "
                f"({progress.best['percent']:.0f}%)"
            )

    @staticmethod
    def _feedback_for(percent: float) -> str:
        if percent >= 90:
            return "Outstanding, astronaut! Mission control is impressed."
        if percent >= 70:
            return "Great work! You are nearly ready for deep space."
        if percent >= 50:
            return "Good effort. A little more training will boost your score."
        return "Keep practicing, cadet. Every mission builds your fraction skills."


class HelpScreen(Screen):
    """How-to-play screen for the View Help use case."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        panel = tk.Frame(self, bg=PANEL_BG, padx=40, pady=30)
        panel.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(
            panel,
            text="How to Play",
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 22, "bold"),
        ).pack(pady=(0, 12))
        instructions = (
            "1. Choose a player name on the main menu.\n"
            "2. Press Play Game to start a mission.\n"
            "3. Read each fraction question and select an answer.\n"
            "4. Press Submit Answer to check your choice.\n"
            "5. Use Pause Game to take a break, then Resume Game.\n"
            "6. Finish all questions to see your score and feedback.\n\n"
            "Your best percentage is saved automatically."
        )
        tk.Label(
            panel,
            text=instructions,
            bg=PANEL_BG,
            fg=TEXT,
            justify="left",
            font=("Verdana", 11),
        ).pack(pady=(0, 18))
        styled_button(panel, "Back to Menu", self.app.show_menu, width=18).pack()


class AdminLoginScreen(Screen):
    """Masked local admin access check."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        self.password_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Enter the admin password to continue.")

        panel = tk.Frame(self, bg=PANEL_BG, padx=40, pady=30)
        panel.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(
            panel,
            text="Admin Access",
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 22, "bold"),
        ).pack(pady=(0, 14))
        tk.Label(
            panel,
            text="Enter the admin password:",
            bg=PANEL_BG,
            fg=TEXT,
            font=("Verdana", 11),
        ).pack()
        tk.Entry(
            panel,
            textvariable=self.password_var,
            show="*",
            width=24,
            bg="#0e1430",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Verdana", 12),
        ).pack(ipady=5, pady=10)
        self.status_label = tk.Label(
            panel,
            textvariable=self.status_var,
            bg=PANEL_BG,
            fg=MUTED,
            font=("Verdana", 10, "bold"),
        )
        self.status_label.pack()
        buttons = tk.Frame(panel, bg=PANEL_BG)
        buttons.pack(pady=(14, 0))
        styled_button(buttons, "Log In", self._login).pack(side="left", padx=6)
        styled_button(buttons, "Back", self.app.show_menu).pack(side="left", padx=6)

    def _login(self) -> None:
        if self.app.components.admin.authenticate(self.password_var.get()):
            self.password_var.set("")
            self.status_var.set("")
            self.status_label.config(fg=MUTED)
            self.app.show_admin()
        else:
            self.status_var.set("Invalid password.")
            self.status_label.config(fg=ERROR)

    def on_show(self) -> None:
        self.password_var.set("")
        self.status_var.set("Enter the admin password to continue.")
        self.status_label.config(fg=MUTED)


class AdminScreen(Screen):
    """Question manager for the Update Questions use case."""

    def __init__(self, parent: tk.Widget, app: "SpaceFractionsApp"):
        super().__init__(parent, app)
        panel = tk.Frame(self, bg=PANEL_BG, padx=22, pady=18)
        panel.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.85, relheight=0.82)

        tk.Label(
            panel,
            text="Question Manager",
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 20, "bold"),
        ).pack(pady=(0, 10))

        list_frame = tk.Frame(panel, bg=PANEL_BG)
        list_frame.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            list_frame,
            bg="#0e1430",
            fg=TEXT,
            selectbackground=BUTTON_ACTIVE,
            selectforeground=BUTTON_FG,
            relief="flat",
            font=("Verdana", 10),
            activestyle="none",
        )
        scrollbar = tk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.config(yscrollcommand=scrollbar.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        controls = tk.Frame(panel, bg=PANEL_BG)
        controls.pack(pady=(12, 0))
        styled_button(controls, "Add Question", self._add_question).pack(side="left", padx=5)
        styled_button(controls, "Edit Question", self._edit_question).pack(side="left", padx=5)
        styled_button(controls, "Delete Question", self._delete_question).pack(side="left", padx=5)
        styled_button(controls, "Back", self.app.show_menu).pack(side="left", padx=5)

        self.refresh()

    def refresh(self) -> None:
        self.listbox.delete(0, "end")
        for question in self.app.components.admin.list_questions():
            self.listbox.insert("end", f"{question.id}: {question.prompt}")

    def on_show(self) -> None:
        self.refresh()

    def _selected_question(self) -> Question | None:
        questions = self.app.components.admin.list_questions()
        selection = self.listbox.curselection()
        if not selection:
            messagebox.showinfo("Select a Question", "Choose a question from the list first.")
            return None
        return questions[selection[0]]

    def _add_question(self) -> None:
        dialog = QuestionDialog(self, title="Add Question")
        self.wait_window(dialog)
        if dialog.result is None:
            return
        question = Question(
            id=uuid.uuid4().hex[:8],
            prompt=dialog.result["prompt"],
            options=tuple(dialog.result["options"]),
            correct_answer=dialog.result["correct_answer"],
        )
        self.app.components.admin.add_question(question)
        self.refresh()

    def _edit_question(self) -> None:
        question = self._selected_question()
        if question is None:
            return
        dialog = QuestionDialog(self, title="Edit Question", question=question)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        updated = Question(
            id=question.id,
            prompt=dialog.result["prompt"],
            options=tuple(dialog.result["options"]),
            correct_answer=dialog.result["correct_answer"],
        )
        self.app.components.admin.update_question(updated)
        self.refresh()

    def _delete_question(self) -> None:
        question = self._selected_question()
        if question is None:
            return
        if not messagebox.askyesno(
            "Delete Question", f"Delete question '{question.prompt}'?"
        ):
            return
        self.app.components.admin.delete_question(question.id)
        self.refresh()


class QuestionDialog(tk.Toplevel):
    """Modal form used to add or edit a question."""

    def __init__(self, parent: tk.Widget, title: str, question: Question | None = None):
        super().__init__(parent)
        self.result: dict | None = None
        self.title(title)
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        panel = tk.Frame(self, bg=PANEL_BG, padx=24, pady=20)
        panel.pack(fill="both", expand=True, padx=14, pady=14)

        tk.Label(
            panel,
            text=title,
            bg=PANEL_BG,
            fg=ACCENT,
            font=("Verdana", 16, "bold"),
        ).grid(row=0, column=0, columnspan=2, pady=(0, 12))

        self.prompt_var = tk.StringVar(value=question.prompt if question else "")
        self.option_vars = [tk.StringVar(value="") for _ in range(4)]
        self.correct_var = tk.StringVar(
            value=question.correct_answer if question else ""
        )
        if question:
            for var, value in zip(self.option_vars, question.get_options()):
                var.set(value)

        tk.Label(panel, text="Prompt:", bg=PANEL_BG, fg=TEXT, font=("Verdana", 10)).grid(
            row=1, column=0, sticky="w", pady=4
        )
        tk.Entry(
            panel,
            textvariable=self.prompt_var,
            width=44,
            bg="#0e1430",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Verdana", 10),
        ).grid(row=1, column=1, sticky="ew", pady=4, ipady=4)

        for index, option_var in enumerate(self.option_vars, start=1):
            tk.Label(
                panel,
                text=f"Option {index}:",
                bg=PANEL_BG,
                fg=TEXT,
                font=("Verdana", 10),
            ).grid(row=1 + index, column=0, sticky="w", pady=4)
            tk.Entry(
                panel,
                textvariable=option_var,
                width=44,
                bg="#0e1430",
                fg=TEXT,
                insertbackground=TEXT,
                relief="flat",
                font=("Verdana", 10),
            ).grid(row=1 + index, column=1, sticky="ew", pady=4, ipady=4)

        tk.Label(
            panel,
            text="Correct answer:",
            bg=PANEL_BG,
            fg=TEXT,
            font=("Verdana", 10),
        ).grid(row=6, column=0, sticky="w", pady=4)
        tk.Entry(
            panel,
            textvariable=self.correct_var,
            width=44,
            bg="#0e1430",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Verdana", 10),
        ).grid(row=6, column=1, sticky="ew", pady=4, ipady=4)

        buttons = tk.Frame(panel, bg=PANEL_BG)
        buttons.grid(row=7, column=0, columnspan=2, pady=(16, 0))
        styled_button(buttons, "Save", self._save).pack(side="left", padx=6)
        styled_button(buttons, "Cancel", self._cancel).pack(side="left", padx=6)

        self.protocol("WM_DELETE_WINDOW", self._cancel)

    def _save(self) -> None:
        prompt = self.prompt_var.get().strip()
        options = [var.get().strip() for var in self.option_vars]
        correct = self.correct_var.get().strip()
        if not prompt or any(not option for option in options) or not correct:
            messagebox.showerror("Invalid Question", "All fields are required.")
            return
        if len(set(options)) != len(options):
            messagebox.showerror("Invalid Question", "Options must be different.")
            return
        if correct not in options:
            messagebox.showerror(
                "Invalid Question", "The correct answer must match one of the options."
            )
            return
        self.result = {
            "prompt": prompt,
            "options": options,
            "correct_answer": correct,
        }
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


class SpaceFractionsApp:
    """Application controller that owns the screens and components."""

    def __init__(
        self,
        root: tk.Tk | None = None,
        components: AppComponents | None = None,
        data_dir=None,
        admin_password: str | None = None,
        intro_auto_advance: bool = True,
    ):
        self.root = root if root is not None else tk.Tk()
        self.root.title("Space Fractions")
        self.root.geometry("800x600")
        self.root.minsize(700, 500)
        self.root.configure(bg=BG)

        self.components = components or build_components(
            data_dir=data_dir, admin_password=admin_password
        )
        self.user = self.components.user.create_user("Cadet")
        self.current_game: Game | None = None
        self._intro_after: str | None = None
        self._intro_auto_advance = intro_auto_advance

        self.container = tk.Frame(self.root, bg=BG)
        self.container.pack(fill="both", expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        self.screens: dict[str, Screen] = {}
        self._build_screens()
        self.show_intro()

    def _build_screens(self) -> None:
        classes = (
            IntroScreen,
            MenuScreen,
            GameScreen,
            ScoreScreen,
            HelpScreen,
            AdminLoginScreen,
            AdminScreen,
        )
        for screen_class in classes:
            screen = screen_class(self.container, self)
            screen.grid(row=0, column=0, sticky="nsew")
            self.screens[screen_class.__name__] = screen

    def show(self, screen_name: str) -> None:
        current = getattr(self, "_current_screen", None)
        if current is not None:
            current.on_hide()
        screen = self.screens[screen_name]
        self._current_screen = screen
        screen.on_show()
        screen.tkraise()

    def show_intro(self) -> None:
        self.show("IntroScreen")
        if self._intro_after is not None:
            self.root.after_cancel(self._intro_after)
        if self._intro_auto_advance:
            self._intro_after = self.root.after(4000, self.show_menu)

    def show_menu(self) -> None:
        if self._intro_after is not None:
            try:
                self.root.after_cancel(self._intro_after)
            except tk.TclError:
                pass
            self._intro_after = None
        self.show("MenuScreen")

    def start_game(self) -> None:
        username = self.screens["MenuScreen"].username_var.get()
        self.user = self.components.user.create_user(username)
        try:
            game = self.components.game.new_game()
        except ValueError:
            messagebox.showerror(
                "No Questions",
                "The question bank is empty. Ask an administrator to add a question.",
            )
            self.show_menu()
            return
        self.current_game = game
        self.screens["GameScreen"].load_game(game)
        self.show("GameScreen")

    def show_score(self, game: Game | None = None) -> None:
        if game is not None:
            self.screens["ScoreScreen"].show_result(game)
        else:
            self.screens["ScoreScreen"].show_history()
        self.show("ScoreScreen")

    def show_score_history(self) -> None:
        self.show_score(None)

    def show_help(self) -> None:
        self.show("HelpScreen")

    def show_admin_login(self) -> None:
        self.show("AdminLoginScreen")

    def show_admin(self) -> None:
        self.show("AdminScreen")

    def quit_app(self) -> None:
        self.root.destroy()


def run() -> None:
    """Start the desktop application."""
    root = tk.Tk()
    SpaceFractionsApp(root=root)
    root.mainloop()
