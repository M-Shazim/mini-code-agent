import json
import threading

from mini_agent.agent import Agent
from mini_agent.tools import Tools


class FakeLLM:
    """Plays back scripted replies instead of calling a real model."""

    def __init__(self, replies, cost=0.01):
        self.replies = list(replies)
        self.cost = cost
        self.seen = []  # copy of the messages sent on each call

    def chat(self, messages, tools=None):
        self.seen.append(json.loads(json.dumps(messages)))
        return self.replies.pop(0), {"prompt_tokens": 100, "completion_tokens": 20}, self.cost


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
    agent = Agent(llm, tools, on_event=lambda kind, text: events.append((kind, text)))
    return agent, llm, events


def test_full_small_job(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("write_file", {"path": "hello.py", "content": "print('hello')\n"})),
        tool_reply(call("run_command", {"command": "python hello.py"})),
        answer("Done: hello.py prints hello."),
    ])
    result = agent.run("system", "make hello.py")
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
    agent.run("system", "task")
    ids = [m["tool_call_id"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert ids == ["x", "y"]


def test_tool_errors_go_back_to_the_model(tmp_path):
    agent, llm, events = make_agent(tmp_path, [
        tool_reply(call("read_file", {"path": "missing.py"})),
        tool_reply(call("write_file", "{not json")),
        answer("gave up"),
    ])
    agent.run("system", "task")
    tool_msgs = [m["content"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert tool_msgs[0].startswith("Error: file not found")
    assert tool_msgs[1].startswith("Error: could not read the tool arguments")
    assert sum(1 for kind, _ in events if kind == "error") == 2


def test_budget_stops_before_passing_the_limit(tmp_path):
    loop = [tool_reply(call("list_files", {})) for _ in range(20)]
    agent, llm, _ = make_agent(tmp_path, loop, cost=0.30)
    result = agent.run("system", "task")
    # 3 calls = $0.90; a 4th could reach $1.20, so it stops
    assert result["status"] == "budget" and result["turns"] == 3
    assert result["cost"] <= 1.00


def test_max_turns(tmp_path):
    loop = [tool_reply(call("list_files", {})) for _ in range(5)]
    agent, _, _ = make_agent(tmp_path, loop)
    agent.max_turns = 3
    assert agent.run("system", "task")["status"] == "max_turns"


def test_stop_button(tmp_path):
    agent, llm, _ = make_agent(tmp_path, [answer("never used")])
    agent.stop = threading.Event()
    agent.stop.set()
    assert agent.run("system", "task")["status"] == "stopped"
    assert llm.seen == []
