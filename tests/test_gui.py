import os
import queue

import pytest

tk = pytest.importorskip("tkinter")  # linux needs the python3-tk package

from mini_agent.runner import check_inputs  # noqa: E402


def test_check_inputs(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("x")
    assert check_inputs("key", str(doc), str(doc), str(tmp_path)) == []
    problems = check_inputs(" ", "", str(tmp_path / "missing.md"), "")
    assert len(problems) == 4


@pytest.fixture
def app():
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        pytest.skip("no display")
    from mini_agent.gui import App
    root = tk.Tk()
    root.withdraw()
    yield App(root)
    root.destroy()


def test_events_update_log_and_status(app):
    app.events.put(("event", "turn", "3: in 100 / out 20 tokens, $0.0100 (total $0.0300)"))
    app.events.put(("event", "tool", "write_file path=game.py"))
    app.poll()
    assert "Cost $0.0300 / $1.00" in app.status.get()
    assert "write_file path=game.py" in app.log.get("1.0", "end")


def test_finished_run_resets_buttons(app):
    app.run_btn.config(state="disabled")
    app.events.put(("done", {"status": "budget", "turns": 9, "cost": 0.91, "seconds": 60}))
    app.poll()
    assert str(app.run_btn["state"]) == "normal"
    assert app.status.get().startswith("budget: 9 turns, $0.9100")
