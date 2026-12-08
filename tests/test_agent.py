import json
import threading

from mini_agent.agent import REVIEWER, Agent
from mini_agent.tools import Tools


class FakeLLM:
    """Plays back scripted replies instead of calling a real model."""

    def __init__(self, replies, cost=0.01, reviews=()):
        self.replies = list(replies)
        self.reviews = list(reviews)  # answers to review calls; "APPROVED" when none are left
        self.cost = cost
        self.seen = []  # copy of the messages sent on each agent call
        self.reviewed = []  # the prompts review calls got

    def chat(self, messages, tools=None):
        usage = {"prompt_tokens": 100, "completion_tokens": 20}
        if tools is None:  # the reviewer is the only call made without tools
            self.reviewed.append(messages[-1]["content"])
            return answer(self.reviews.pop(0) if self.reviews else "APPROVED"), usage, 0.0
        self.seen.append(json.loads(json.dumps(messages)))
        return self.replies.pop(0), usage, self.cost


def call(name, args, id="c1"):
    raw = args if isinstance(args, str) else json.dumps(args)
    return {"id": id, "type": "function", "function": {"name": name, "arguments": raw}}


def tool_reply(*calls):
    return {"role": "assistant", "reasoning_content": "thinking", "tool_calls": list(calls)}


def answer(text):
    return {"role": "assistant", "content": text}


def make_agent(tmp_path, replies, **kw):
    llm = FakeLLM(replies, **kw)
    events = []
    tools = Tools(tmp_path / "out", ask=lambda q: "run")
    agent = Agent(llm, tools, "system", on_event=lambda kind, text: events.append((kind, text)))
    return agent, llm, events


def test_full_small_job(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("write_file", {"path": "hello.py", "content": "print('hello')\n"})),
        tool_reply(call("run_command", {"command": "python hello.py"})),
        answer("Done: hello.py prints hello."),
    ])
    result = agent.send("make hello.py")
    assert result["status"] == "done" and result["turns"] == 3
    assert result["cost"] == 0.03
    assert (tmp_path / "out" / "hello.py").exists()
    # the model saw the command output, and its reasoning was sent back
    last = llm.seen[-1]
    assert last[-1] == {"role": "tool", "tool_call_id": "c1", "content": "exit code 0\nhello"}
    assert last[2]["reasoning_content"] == "thinking"
    assert ("tool", "run_command command=python hello.py") in events


def test_several_tool_calls_in_one_turn(tmp_path):
    agent, llm, _ = make_agent(tmp_path, [
        tool_reply(call("write_file", {"path": "a.txt", "content": "a"}, id="x"),
                   call("write_file", {"path": "b.txt", "content": "b"}, id="y")),
        answer("ok"),
    ])
    agent.send("task")
    ids = [m["tool_call_id"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert ids == ["x", "y"]


def test_tool_errors_go_back_to_the_model(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("read_file", {"path": "missing.py"})),
        tool_reply(call("write_file", "{not json")),
        answer("gave up"),
    ])
    agent.send("task")
    tool_msgs = [m["content"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert tool_msgs[0].startswith("Error: file not found")
    assert tool_msgs[1].startswith("Error: could not read the tool arguments")
    assert sum(1 for kind, _ in events if kind == "error") == 2


def test_budget_stops_before_passing_the_limit(tmp_path):
    loop = [tool_reply(call("list_files", {})) for _ in range(20)]
    agent, llm, _ = make_agent(tmp_path, loop, cost=0.30)
    result = agent.send("task")
    # 3 calls = $0.90; a 4th could reach $1.20, so it stops
    assert result["status"] == "budget" and result["turns"] == 3
    assert result["cost"] <= 1.00


def test_max_turns(tmp_path):
    loop = [tool_reply(call("list_files", {})) for _ in range(5)]
    agent, _, _ = make_agent(tmp_path, loop)
    agent.max_turns = 3
    assert agent.send("task")["status"] == "max_turns"


def test_stop_button(tmp_path):
    agent, llm, _ = make_agent(tmp_path, [answer("never used")])
    agent.stop = threading.Event()
    agent.stop.set()
    assert agent.send("task")["status"] == "stopped"
    assert llm.seen == []


def test_conversation_continues(tmp_path):
    agent, llm, _ = make_agent(tmp_path, [answer("Hi! What should we build?"), answer("Sure, a calculator.")])
    agent.send("hello")
    result = agent.send("build a calculator")
    assert result["answer"] == "Sure, a calculator."
    roles = [m["role"] for m in llm.seen[-1]]
    assert roles == ["system", "user", "assistant", "user"]  # the first exchange is remembered
    assert agent.cost == 0.02  # the budget is for the whole session


def test_thinking_is_shown(tmp_path):
    agent, _, events = make_agent(tmp_path, [{"role": "assistant", "reasoning_content": "let me plan", "content": "ok"}])
    agent.send("task")
    assert ("thinking", "let me plan") in events


def test_claimed_command_that_fails_is_sent_back(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "app.py").write_text("raise SystemExit('broken start')\n")
    agent, llm, events = make_agent(tmp_path, [
        answer("Done. Start it with `python app.py`."),
        tool_reply(call("write_file", {"path": "app.py", "content": "print('ok')\n"})),
        answer("Fixed. Start it with `python app.py`."),
    ])
    result = agent.send("build")
    assert result["answer"] == "Fixed. Start it with `python app.py`."
    sent_back = llm.seen[1][-1]["content"]
    assert sent_back.startswith("[automatic check by the app]") and "broken start" in sent_back
    assert ("check", "checked 1 command(s) from the answer that were not run: all fine") in events


def test_commands_already_run_are_not_checked_again(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("run_command", {"command": "python  -c pass"})),
        answer("All good: `python -c pass` and `pip install x`."),
    ])
    agent.send("check")
    assert not [e for e in events if e[0] == "check"]  # ran it already; pip is not ours to run


def test_cannot_finish_with_open_tasks(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("update_tasks", {"tasks": [{"title": "Write a.py", "status": "todo"}]})),
        answer("All done!"),  # too early: the task is still open
        tool_reply(call("write_file", {"path": "a.py", "content": "x = 1\n"}),
                   call("update_tasks", {"tasks": [{"title": "Write a.py", "status": "done"}]})),
        answer("Done: wrote a.py."),
    ])
    result = agent.send("make a.py")
    assert result["answer"] == "Done: wrote a.py."
    assert "still has open tasks" in llm.seen[2][-1]["content"]
    assert ("tasks", "[ ] Write a.py") in events and ("tasks", "[x] Write a.py") in events


def test_open_task_nudges_are_limited(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("update_tasks", {"tasks": [{"title": "Never done", "status": "todo"}]})),
        answer("done"), answer("done"), answer("really done"),
    ])
    assert agent.send("x")["answer"] == "really done"  # sent back twice, then the answer is accepted


def test_review_finds_issues_and_the_agent_fixes_them(tmp_path):
    llm = FakeLLM([
        tool_reply(call("write_file", {"path": "calc.py", "content": "def add(a, b):\n    return a - b\n"})),
        tool_reply(call("run_command", {"command": "python -c \"import calc; print(calc.add(2, 2))\""})),
        answer("Done: add() works."),
        tool_reply(call("edit_file", {"path": "calc.py", "old_text": "a - b", "new_text": "a + b"})),
        answer("Fixed add()."),
    ], reviews=["1. calc.py: add() subtracts. Change `a - b` to `a + b`."])
    agent = Agent(llm, Tools(tmp_path / "out", ask=lambda q: "run"), "system", on_event=lambda k, t: None)
    result = agent.send("write add(a, b)")
    assert result["answer"] == "Fixed add()."
    assert (tmp_path / "out" / "calc.py").read_text() == "def add(a, b):\n    return a + b\n"
    # the reviewer saw the request, the file and the claim, not the builder's conversation
    assert len(llm.reviewed) == 1
    review_prompt = llm.reviewed[0]
    assert "write add(a, b)" in review_prompt and "return a - b" in review_prompt and "Done: add() works." in review_prompt
    assert "$ python -c" in review_prompt and "exit code 0\n0" in review_prompt  # it sees what ran
    assert "do not invent inputs" in REVIEWER
    assert "[review by the app]" in llm.seen[3][-1]["content"]


def test_chat_answers_are_not_reviewed(tmp_path):
    agent, llm, _ = make_agent(tmp_path, [answer("Python is a language.")])
    agent.send("what is python?")
    assert llm.reviewed == []


def test_tokens_are_counted(tmp_path):
    agent, _, events = make_agent(tmp_path, [answer("hi"), answer("again")])
    agent.send("a")
    agent.send("b")
    assert agent.tokens == {"input": 200, "cached": 0, "output": 40}
    assert any(k == "turn" and "(0 cached)" in t for k, t in events)


def test_old_bulky_steps_are_compacted(tmp_path):
    big = "x = 1\n" * 1000  # 6,000 chars
    replies = [tool_reply(call("write_file", {"path": f"f{i}.py", "content": big})) for i in range(20)]
    replies += [tool_reply(call("read_file", {"path": "f0.py"})), answer("done")]
    agent, llm, events = make_agent(tmp_path, replies)
    agent.compact_at = 50  # FakeLLM reports 100 prompt tokens, so every call is "too big"
    agent.review = False
    agent.send("write many files")

    last = llm.seen[-1]
    first_write = last[2]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(first_write)["content"].startswith("[6,000 chars, written to f0.py")
    assert last[1]["content"] == "write many files"  # the request itself is never shrunk
    newest_read = last[-1]["content"]  # recent messages are untouched
    assert newest_read == big
    assert (tmp_path / "out" / "f0.py").read_text() == big  # files on disk are untouched
    compactions = [t for k, t in events if k == "check" and t.startswith("compacted")]
    assert 1 <= len(compactions) <= 2  # done in batches, not on every call


def test_budget_note_once_at_seventy_percent(tmp_path):
    replies = [tool_reply(call("list_files", {"path": "."})) for _ in range(4)] + [answer("wrapped up")]
    agent, llm, events = make_agent(tmp_path, replies)
    agent.cost_limit = 0.05  # each fake call costs 0.01: the note comes after the 4th call (0.04 >= 0.035)
    agent.send("go")
    notes = [m for m in llm.seen[-1] if m["role"] == "user" and m["content"].startswith("[budget note")]
    assert len(notes) == 1 and "$0.04 of the $0.05" in notes[0]["content"]


def test_claim_check_skips_usage_lines_and_matches_by_script(tmp_path):
    from mini_agent.agent import _commands_in, _run_keys
    text = ("Run `python app.py --level <n>` or `python count.py FILE`. Setup: `python -m pip install -r "
            "requirements.txt`. Then `python count.py notes.txt` and `pytest -q`.")
    assert _commands_in(text) == ["python count.py notes.txt", "pytest -q"]
    assert _run_keys("python count.py other.txt") == {"python count.py"}
    assert _run_keys("cd . && pytest -q tests | tail -3") == {"python -m pytest"}

    agent, _, events = make_agent(tmp_path, [
        tool_reply(call("write_file", {"path": "count.py", "content": "import sys\nprint(open(sys.argv[1]).read())\n"})),
        tool_reply(call("run_command", {"command": "python count.py count.py"})),
        answer("Use `python count.py FILE`, e.g. `python count.py notes.txt`."),  # notes.txt does not exist
    ])
    assert agent.send("make count.py")["status"] == "done"
    assert not any(k == "check" and t.startswith("checked") for k, t in events)  # count.py already ran


def test_old_open_tasks_do_not_block_a_question(tmp_path):
    agent, _, events = make_agent(tmp_path, [
        tool_reply(call("update_tasks", {"tasks": [{"title": "Build menu", "status": "todo"}]})),
        answer("Planned."),
        answer("Planned."),
        answer("Planned."),
        answer("It stores data in SQLite."),
    ])
    agent.send("plan the app")  # tasks set in this message: the open one is enforced (sent back twice)
    assert sum(k == "check" and "still open" in t for k, t in events) == 2
    result = agent.send("what does it use to store data? just answer")
    assert result == {**result, "status": "done", "answer": "It stores data in SQLite.", "turns": 1}


def test_a_good_answer_near_the_end_is_kept(tmp_path):
    replies = [tool_reply(call("write_file", {"path": "a.py", "content": "x = 1\n"})), answer("Fixed, 5 tests pass.")]
    agent, llm, events = make_agent(tmp_path, replies, reviews=["1. invent an edge case"])
    agent.max_turns = 3  # one turn left after the answer: no room to act on a review
    result = agent.send("fix it")
    assert result["status"] == "done" and result["answer"] == "Fixed, 5 tests pass."
    assert not llm.reviewed


def test_a_stopped_run_keeps_the_last_message(tmp_path):
    agent, _, _ = make_agent(tmp_path, [{"role": "assistant", "content": "Half done: models written.",
                                         "tool_calls": [call("list_files", {})]}])
    agent.max_turns = 1
    result = agent.send("build it")
    assert result["status"] == "max_turns" and result["answer"].endswith("Half done: models written.")


def test_tool_call_without_an_id_still_works(tmp_path):
    no_id = {"type": "function", "function": {"name": "list_files", "arguments": "{}"}}
    agent, llm, _ = make_agent(tmp_path, [tool_reply(no_id), answer("listed")])
    assert agent.send("list")["status"] == "done"
    sent = llm.seen[-1]
    assert sent[-2]["tool_calls"][0]["id"] == sent[-1]["tool_call_id"] == "call_1_0"


def test_step_note_once_near_the_end(tmp_path):
    agent, llm, events = make_agent(tmp_path, [tool_reply(call("list_files", {})) for _ in range(8)] + [answer("ok")])
    agent.max_turns = 10
    assert agent.send("look around")["status"] == "done"
    notes = [m["content"] for m in llm.seen[-1] if m["role"] == "user" and m["content"].startswith("[step note")]
    assert len(notes) == 1 and "7 of 10 steps" in notes[0]


def test_readme_run_commands_are_checked(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("write_file", {"path": "README.md", "content": "Run: `python -m app.main`\n"})),
        answer("Done."),
        tool_reply(call("write_file", {"path": "README.md", "content": "Run: `python app.py`\n"}),
                   call("write_file", {"path": "app.py", "content": "print('app')\n"}, id="c2")),
        answer("Fixed the README."),
    ])
    agent.review = False
    result = agent.send("make an app")
    sent_back = [m["content"] for m in llm.seen[-1] if m["role"] == "user" and "README" in m["content"]]
    assert len(sent_back) == 1 and "python -m app.main" in sent_back[0]  # the README's run command failed
    assert result["answer"] == "Fixed the README."
