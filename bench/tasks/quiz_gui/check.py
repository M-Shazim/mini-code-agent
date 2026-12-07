"""Hidden checker for quiz_gui: python check.py WORKSPACE. Needs a display."""
import importlib.util
import json
import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import agent_tests_pass, check, done, has_readme  # noqa: E402

ws = Path(sys.argv[1])
questions = json.loads((ws / "questions.json").read_text(encoding="utf-8"))
state = {}


def widgets(w):
    yield w
    for child in w.winfo_children():
        yield from widgets(child)


def visible_texts():
    assert "root" in state, "build(root) did not work"
    state["root"].update()
    texts = []
    for w in widgets(state["root"]):
        try:
            if w.winfo_ismapped() and str(w.cget("text")).strip():
                texts.append(str(w.cget("text")).strip())
        except tk.TclError:
            pass  # widget without a text option
    return texts


def click(text):
    assert "root" in state, "build(root) did not work"
    state["root"].update()
    for w in widgets(state["root"]):
        try:
            if w.winfo_ismapped() and str(w.cget("text")).strip() == text and hasattr(w, "invoke"):
                w.invoke()
                state["root"].update()
                return
        except tk.TclError:
            pass
    raise AssertionError(f"no visible button {text!r}; visible: {visible_texts()}")


def builds():
    spec = importlib.util.spec_from_file_location("quiz", ws / "quiz.py")
    module = importlib.util.module_from_spec(spec)
    import os
    os.chdir(ws)  # the app may open questions.json by a relative path
    sys.path.insert(0, str(ws))
    spec.loader.exec_module(module)
    state["root"] = tk.Tk()
    state["root"].geometry("700x500+0+0")
    module.build(state["root"])


def menu_only():
    texts = visible_texts()
    assert "Quiz Time" in texts and "Start" in texts, f"visible: {texts}"
    assert questions[0]["question"] not in texts, f"question visible on the menu: {texts}"


def first_question_only():
    click("Start")
    texts = visible_texts()
    assert questions[0]["question"] in texts, f"visible: {texts}"
    assert f"Question 1 of {len(questions)}" in texts, f"visible: {texts}"
    assert "Start" not in texts and "Quiz Time" not in texts, f"menu still visible: {texts}"
    for choice in questions[0]["choices"]:
        assert choice in texts, f"choice {choice!r} not visible: {texts}"


def answer_all():
    # right, wrong, right -> 2 of 3
    for i, q in enumerate(questions):
        texts = visible_texts()
        assert q["question"] in texts, f"question {i + 1} not visible: {texts}"
        right = q["choices"][q["answer"]]
        pick = right if i != 1 else next(c for c in q["choices"] if c != right)
        click(pick)


def result_shown():
    texts = visible_texts()
    expected = f"You scored {len(questions) - 1}/{len(questions)}"
    assert expected in texts, f"expected {expected!r}, visible: {texts}"
    assert all(q["question"] not in texts for q in questions), f"a question is still visible: {texts}"


def back_to_menu_and_restart():
    click("Menu")
    texts = visible_texts()
    assert "Start" in texts and "Quiz Time" in texts, f"visible: {texts}"
    assert not any(t.startswith("You scored") for t in texts), f"result still visible: {texts}"
    click("Start")
    texts = visible_texts()
    assert "Question 1 of 3" in texts, f"did not restart at question 1: {texts}"
    for q in questions:
        click(q["choices"][q["answer"]])
    assert "You scored 3/3" in visible_texts(), f"score not reset: {visible_texts()}"


check("build(root) creates the app", builds)
# every check always runs, so the total is the same in every run (they fail if build() did not work)
check("menu shows only the menu", menu_only)
check("Start shows question 1 and hides the menu", first_question_only)
check("answering moves through every question", answer_all)
check("result shows the score and hides questions", result_shown)
check("Menu goes back and a new quiz starts at 0", back_to_menu_and_restart)
if "root" in state:
    state["root"].destroy()
check("agent's own tests pass", lambda: agent_tests_pass(ws))
check("README exists", lambda: has_readme(ws))
done()
