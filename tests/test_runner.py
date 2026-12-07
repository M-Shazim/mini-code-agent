import json
from pathlib import Path

from mini_agent.prompts import system_prompt, task_prompt
from mini_agent.runner import run_job
from tests.test_agent import FakeLLM, answer, call, tool_reply

EXAMPLE = Path(__file__).parent.parent / "examples" / "space_fractions"


def test_prompts():
    system = system_prompt("/out", "bubblewrap")
    assert "tkinter" in system and "DESKTOP" in system and "/out" in system and "bubblewrap" in system
    assert "sandbox" not in system_prompt("/out", "off")
    task = task_prompt({"diagrams": [{"name": "ClassDiagram"}]})
    assert '"name":"ClassDiagram"' in task and "Design decisions" in task


def test_full_job_with_fake_model(tmp_path):
    llm = FakeLLM([
        tool_reply(call("write_file", {"path": "game/__init__.py", "content": ""})),
        tool_reply(call("write_file", {"path": "tests/test_game.py",
                                       "content": "def test_ok():\n    assert True\n"})),
        tool_reply(call("run_command", {"command": "pytest -q"})),
        answer("All tests pass."),
    ])
    llm.model, llm.provider = "fake-model", "fake"
    events = []
    result = run_job(EXAMPLE / "Architecture_Documentation.md", EXAMPLE / "Architecture_View.md",
                     tmp_path / "out", llm, ask=lambda q: "run", on_event=lambda k, t: events.append(k))

    assert result["status"] == "done" and result["turns"] == 4
    out = tmp_path / "out"
    assert json.loads((out / "docs" / "spec.json").read_text())["diagrams"]
    log = (out / "agent_log.txt").read_text()
    assert "[start] model fake-model" in log and "[summary]" in log and "1 passed" in log
    assert events[0] == "start" and events[-1] == "summary"
    # the task the model received contains the spec
    assert "UseCaseDiagram" in llm.seen[0][1]["content"]
