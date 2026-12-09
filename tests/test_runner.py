import json
from pathlib import Path

from mini_agent.prompts import attached_spec, system_prompt
from mini_agent.runner import Session, find_docs, run_job
from tests.test_agent import FakeLLM, answer, call, tool_reply

EXAMPLE = Path(__file__).parent.parent / "examples" / "space_fractions"
DOC, VIEW = EXAMPLE / "Architecture_Documentation.md", EXAMPLE / "Architecture_View.md"


def fake(replies):
    llm = FakeLLM(replies)
    llm.model, llm.provider = "fake-model", "fake"
    return llm


def test_prompts():
    system = system_prompt("/ws", "bubblewrap")
    assert "/ws" in system and "bubblewrap" in system and "Only claim what you have checked" in system
    assert "sandbox" not in system_prompt("/ws", "off")
    assert "Building a whole project" in system and "Design decisions" not in system  # general, not one task
    spec = attached_spec({"diagrams": [{"name": "ClassDiagram"}]}, ["doc.md", "view.md"])
    assert '"name":"ClassDiagram"' in spec and "doc.md, view.md" in spec


def test_find_docs(tmp_path):
    assert find_docs([str(VIEW), str(DOC)]) == (str(DOC), str(VIEW))
    assert find_docs([str(DOC)]) is None
    other = tmp_path / "notes.md"
    other.write_text("no diagrams")
    assert find_docs([str(DOC), str(other)]) is None  # neither has @startuml


def test_build_from_docs(tmp_path):
    llm = fake([
        tool_reply(call("write_file", {"path": "tests/test_game.py", "content": "def test_ok():\n    assert True\n"})),
        tool_reply(call("run_command", {"command": "pytest -q"})),
        answer("All tests pass."),
    ])
    events = []
    result = run_job(DOC, VIEW, tmp_path / "ws", llm, ask=lambda q: "run", on_event=lambda k, t: events.append(k),
                     request="Build this as a desktop app.")
    assert result["status"] == "done" and result["turns"] == 3
    ws = tmp_path / "ws"
    assert json.loads((ws / "docs" / "spec.json").read_text())["diagrams"]
    log = next((ws / ".mini_agent").glob("session-*.log")).read_text()
    assert "[start] model fake-model" in log and "[spec] converted" in log and "1 passed" in log
    assert events[:3] == ["start", "spec", "user"]
    request = llm.seen[0][1]["content"]
    assert request.startswith("Build this as a desktop app.") and "UseCaseDiagram" in request
    assert "tkinter" not in request  # no hidden instructions: only the user's words and the documents


def test_chat_with_attachment(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("use green buttons")
    llm = fake([tool_reply(call("read_file", {"path": str(notes)})), answer("Green it is.")])
    asked = []
    session = Session(tmp_path / "ws", llm, ask=lambda q: asked.append(q) or "deny")
    session.send("read my notes", attachments=[notes])
    assert asked == []  # attached files can be read without a permission prompt
    assert llm.seen[-1][-1]["content"] == "use green buttons"
    assert str(notes.resolve()) in llm.seen[0][1]["content"]


def test_chats_are_saved_and_reopened(tmp_path, monkeypatch):
    monkeypatch.setenv("MINI_AGENT_HOME", str(tmp_path / "home"))
    from mini_agent.runner import delete_chat, list_chats
    session = Session(tmp_path / "ws", fake([answer("Hello! What should we build?")]))
    session.send("hi there")

    chats = list_chats()
    assert [c["title"] for c in chats] == ["hi there"]
    assert chats[0]["workspace"] == str((tmp_path / "ws").resolve())

    llm = fake([answer("A calculator, sure.")])
    reopened = Session.load(chats[0]["id"], llm)
    assert ("assistant", "Hello! What should we build?") in reopened.events
    reopened.send("build a calculator")
    roles = [m["role"] for m in llm.seen[-1]]
    assert roles == ["system", "user", "assistant", "user"]  # the old conversation came back
    assert reopened.agent.cost == 0.02

    delete_chat(chats[0]["id"])
    assert list_chats() == []


def test_terminal_question_without_input_denies(monkeypatch):
    from mini_agent.__main__ import ask_terminal

    def no_input(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_input)
    assert ask_terminal("read outside?") == "deny"


def test_missing_attachment_stops_before_the_model(tmp_path):
    import pytest
    llm = fake([answer("should not be called")])
    with pytest.raises(FileNotFoundError):
        Session(tmp_path / "ws", llm).send("build", [tmp_path / "nope.md"])
    assert llm.seen == []


def test_temp_folder_is_removed_after_a_message(tmp_path):
    ws = tmp_path / "ws"
    session = Session(ws, fake([answer("ok")]))
    (ws / ".tmp").mkdir()
    (ws / ".tmp" / "junk.txt").write_text("x")
    session.send("hi")
    assert not (ws / ".tmp").exists()


def test_memory_is_shown_and_stops_are_noted(tmp_path):
    from mini_agent.runner import MEMORY, read_memory
    ws = tmp_path / "ws"
    (ws / ".mini_agent").mkdir(parents=True)
    (ws / MEMORY).write_text("- done: models.py\n- next: the UI\n")
    llm = fake([answer("ok")])
    session = Session(ws, llm)
    session.agent.max_turns = 0  # make the run stop early
    session.send("continue")
    assert "stopped early (max_turns)" in read_memory(ws)

    llm2 = fake([answer("continuing")])
    reopened = Session.load(session.chat_id, llm2)
    reopened.send("go on")
    sent = llm2.seen[0]
    assert "- next: the UI" in sent[0]["content"]  # notes from before the chat: in the system prompt
    assert sent[0] == session.agent.messages[0]  # which did not change, so the provider's cache still fits
    assert "stopped early" in sent[-1]["content"]  # notes added since come with the new message


def test_outcome_is_saved_when_the_agent_keeps_no_notes(tmp_path):
    from mini_agent.runner import read_memory
    llm = fake([tool_reply(call("list_files", {"path": "."})), answer("Built the app, 12 tests pass.")])
    Session(tmp_path / "ws", llm).send("build it")
    assert "Built the app, 12 tests pass." in read_memory(tmp_path / "ws")


def test_a_new_chat_starts_a_new_task_list(tmp_path):
    ws = tmp_path / "ws"
    first = Session(ws, fake([tool_reply(call("update_tasks", {"tasks": [{"title": "Old", "status": "todo"}]})),
                              answer("a"), answer("a"), answer("a"), answer("b")]))
    first.send("plan")
    assert first.tools.open_tasks()
    first.send("and something else")  # same chat: the list stays
    assert first.tools.open_tasks()
    Session(ws, fake([answer("ok")])).send("new chat")
    assert not first.tools.read_tasks()


def test_stopped_run_leaves_facts_and_a_saved_chat(tmp_path):
    from mini_agent.runner import chats_dir, read_memory
    ws = tmp_path / "ws"
    llm = fake([tool_reply(call("write_file", {"path": "test_a.py", "content": "def test_a():\n    pass\n"})),
                tool_reply(call("run_command", {"command": "pytest -q"}))])
    session = Session(ws, llm)
    session.tools.ask = lambda q: "run"
    session.agent.max_turns = 2
    saved = []
    session.on_event = lambda kind, text: kind == "turn" and saved.append(
        len(json.loads((chats_dir() / f"{session.chat_id}.json").read_text())["messages"]))
    session.send("add a test")
    assert saved == [3, 6]  # saved after each step (system, request, reply, tool result, step note, reply)
    note = read_memory(ws)
    assert "stopped early (max_turns) after 2 steps" in note and "files changed: test_a.py" in note
    assert "last test run: 1 passed" in note


def test_app_folders_are_git_ignored(tmp_path):
    from mini_agent.runner import ignore_app_files
    (tmp_path / ".gitignore").write_text("data.db\n__pycache__")
    ignore_app_files(tmp_path)
    assert (tmp_path / ".gitignore").read_text() == "data.db\n__pycache__\n.mini_agent/\n.tmp/\n"
    ignore_app_files(tmp_path)  # nothing added twice
    assert (tmp_path / ".gitignore").read_text().count(".tmp/") == 1


def test_find_docs_mermaid_and_more_files(tmp_path):
    a, b, c = tmp_path / "req.md", tmp_path / "flow.md", tmp_path / "data.txt"
    a.write_text("# Requirements\n- R1")
    b.write_text("```mermaid\nflowchart TD\nA --> B\n```")
    c.write_text("x")
    assert find_docs([str(b), str(a), str(c)]) == (str(a), str(b))
