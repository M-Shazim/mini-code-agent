"""The agent loop: ask the model, run the tools it picks, repeat until it stops calling tools.

The conversation is kept between messages, so the user can keep talking to the same agent.
"""
import json
import re

from mini_agent.tools import TOOL_SPECS, render_tasks

COST_LIMIT = 1.00  # USD, hard limit for one session
MAX_TURNS = 60     # model calls per user message
CLAIM_CHECKS = 2   # times per message the app may send the agent back to fix a command it claimed works
TASK_CHECKS = 2    # times per message the app may send the agent back because tasks are still open


class Agent:
    def __init__(self, llm, tools, system_prompt="", cost_limit=COST_LIMIT, max_turns=MAX_TURNS,
                 on_event=None, stop=None):
        self.llm = llm
        self.tools = tools
        self.cost_limit = cost_limit
        self.max_turns = max_turns
        self.on_event = on_event or (lambda kind, text: print(f"[{kind}] {text}"))
        self.cost = 0.0
        self.biggest_call = 0.0  # most expensive single call so far, used to look ahead
        self.stop = stop  # threading.Event, set by the Stop button
        self.messages = [{"role": "system", "content": system_prompt}]

    def send(self, text):
        """Add a user message and work until the model stops calling tools.
        Returns a dict: status ('done', 'budget', 'max_turns', 'stopped'), turns, cost, answer."""
        messages = self.messages
        messages.append({"role": "user", "content": text})
        ran = set()  # commands the agent really ran for this message
        checks_left = CLAIM_CHECKS
        task_checks_left = TASK_CHECKS
        for turn in range(1, self.max_turns + 1):
            if self.stop is not None and self.stop.is_set():
                return self._result("stopped", turn - 1, "stopped by user")
            # stop before a call that could push us over the limit
            if self.cost + self.biggest_call > self.cost_limit:
                return self._result("budget", turn - 1,
                                    f"stopped at ${self.cost:.4f}: the next call could pass ${self.cost_limit:.2f}")

            message, usage, cost = self.llm.chat(messages, TOOL_SPECS)
            self.cost += cost
            self.biggest_call = max(self.biggest_call, cost)
            messages.append(message)
            self.on_event("turn", f"{turn}: in {usage.get('prompt_tokens', '?')} / out "
                                  f"{usage.get('completion_tokens', '?')} tokens, ${cost:.4f} (total ${self.cost:.4f})")
            # DeepSeek returns its thinking as reasoning_content (OpenRouter: reasoning)
            thinking = message.get("reasoning_content") or message.get("reasoning")
            if thinking:
                self.on_event("thinking", thinking)
            if message.get("content"):
                self.on_event("assistant", message["content"])

            calls = message.get("tool_calls") or []
            if not calls:  # no tool calls means the model thinks it is finished
                open_tasks = self.tools.open_tasks() if task_checks_left else []
                if open_tasks:
                    task_checks_left -= 1
                    self.on_event("check", f"{len(open_tasks)} task(s) still open, sent back to the agent")
                    messages.append({"role": "user", "content": _open_tasks_message(open_tasks)})
                    continue
                failures = self._check_claims(message.get("content") or "", ran) if checks_left else []
                if not failures:
                    return self._result("done", turn, message.get("content", ""))
                checks_left -= 1
                messages.append({"role": "user", "content": _claims_message(failures)})
                continue

            for call in calls:
                name = call["function"]["name"]
                raw = call["function"].get("arguments") or "{}"
                if name == "run_command":
                    ran.add(_command_of(raw))
                result = self._run_tool(name, raw)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})

        return self._result("max_turns", self.max_turns, f"stopped after {self.max_turns} turns")

    def _run_tool(self, name, raw_args):
        try:
            args = json.loads(raw_args)
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except ValueError as e:
            result = f"Error: could not read the tool arguments as JSON ({e})"
        else:
            if name != "update_tasks":  # the task list is shown as its own event
                self.on_event("tool", f"{name} {_short(args)}")
            result = self.tools.run(name, args)
        if result.startswith("Error"):
            self.on_event("error", result[:300])
        elif name == "update_tasks":
            self.on_event("tasks", render_tasks(self.tools.read_tasks()))
        elif name == "run_command":
            self.on_event("output", result[-800:])  # the end has the test summary
        return result

    def _check_claims(self, answer, ran):
        """Run the commands the answer tells the user to use, if the agent never ran them itself.
        Returns [(command, output)] for the ones that failed."""
        failures, checked = [], 0
        for command in _commands_in(answer):
            if " ".join(command.split()) in ran:
                continue
            checked += 1
            result = self.tools.run("run_command", {"command": command, "timeout": 15})
            if result.startswith("Error: user denied"):
                continue  # the user said no: nothing to learn
            if not (re.match(r"(\(note:[^\n]*\n)?exit code 0\b", result) or "still running after" in result):
                failures.append((command, result[-1200:]))
        if checked:
            self.on_event("check", f"checked {checked} command(s) from the answer that were not run: "
                                   + (f"{len(failures)} failed" if failures else "all fine"))
        return failures

    def _result(self, status, turns, answer):
        self.on_event("end", f"{status} after {turns} turns, total ${self.cost:.4f}")
        return {"status": status, "turns": turns, "cost": round(self.cost, 6), "answer": answer}


def _short(args):
    """One-line view of tool arguments for the log (file contents are shortened)."""
    parts = []
    for k, v in args.items():
        v = str(v)
        parts.append(f"{k}={v[:60] + '...' if len(v) > 60 else v}".replace("\n", " "))
    return " ".join(parts)


def _command_of(raw_args):
    try:
        return " ".join(str(json.loads(raw_args).get("command", "")).split())
    except (ValueError, AttributeError):
        return ""


def _commands_in(text, limit=4):
    """python/pytest commands quoted in an answer: `inline code` and lines of code blocks."""
    found = re.findall(r"`([^`\n]+)`", text)
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        found += block.splitlines()
    commands = []
    for line in found:
        line = line.split(" #", 1)[0].strip().lstrip("$ ").strip()
        if re.match(r"(python3?|py|pytest)(\s|$)", line) and line not in commands:
            commands.append(line)
    return commands[:limit]


def _open_tasks_message(open_tasks):
    return ("[automatic check by the app] Your task list still has open tasks:\n" + render_tasks(open_tasks) +
            "\n\nFinish them and mark them done, or mark a task dropped with the reason if it really cannot be "
            "done. Then answer again.")


def _claims_message(failures):
    parts = [f"`{command}` gave:\n{output}" for command, output in failures]
    return ("[automatic check by the app] Your answer tells the user to run commands you did not run for this "
            "request, so I ran them and they failed:\n\n" + "\n\n".join(parts) +
            "\n\nFix the cause (or correct the answer if the command is wrong), check it, then answer again.")
