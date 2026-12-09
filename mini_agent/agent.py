"""The agent loop: ask the model, run the tools it picks, repeat until it stops calling tools.

The conversation is kept between messages, so the user can keep talking to the same agent.
"""
import json
import re

from mini_agent.llm import cached_tokens
from mini_agent.tools import TOOL_SPECS, render_tasks

COST_LIMIT = 1.00  # USD, hard limit for one session
MAX_TURNS = 80     # model calls per user message (the cost limit is the real stop)
CLAIM_CHECKS = 2   # times per message the app may send the agent back to fix a command it claimed works
TASK_CHECKS = 2    # times per message the app may send the agent back because tasks are still open
REVIEW_CHARS = 80_000  # most file text the reviewer is shown (about 20K tokens)
REVIEW_OUTPUT = 1_500  # characters of each command output the reviewer sees
# Compaction: when a call's prompt passes COMPACT_AT tokens, old bulky parts of the conversation are shrunk
# in one batch. Done rarely, because DeepSeek's cheap cache only covers an unchanged start of the conversation.
COMPACT_AT = 60_000
KEEP_RECENT = 12   # newest messages are never shrunk
BIG = 1_500        # characters; shorter tool results and arguments are left alone
WARN_AT = 0.7      # share of the budget at which the agent is told to wrap up
MIN_TURNS_FOR_CHECKS = 3  # the end-of-work checks only run if the agent has this many turns left to act
# output that means the sandbox stopped a claimed command, not a bug in the agent's code
NOT_CHECKABLE = ("blocked by agent guard", "Temporary failure in name resolution", "Network is unreachable",
                 "No module named pip")

REVIEWER = """You review the work of a coding agent. You did not write it, so look at it with fresh eyes.
You get the user's request, the agent's task list, the files in the project, the files it changed, the
last commands it ran with their output, and its final answer.

Find real problems only, within what the request asks for:
- requirements from the request that are missing or only half done,
- parts of attached diagrams the program does not really have: a use case users cannot do, a class with no
  real job, a state or transition that can never be reached while it runs,
- secrets shown to users (a password printed on a login screen),
- things the final answer or README claims that the code does not do,
- bugs a user would hit (crashes, wrong results, screens or states that never change, data that is not saved),
- tests that do not really check what they claim.

Reply with the single word APPROVED if there is nothing important to fix. Otherwise reply with at most
8 numbered issues, most important first. Each issue: the file, what is wrong, and what to change.
Do not praise, do not repeat the request, do not suggest optional extras, and do not invent inputs or
edge cases the request does not mention. Trust command output you are shown; do not ask for checks that
already passed."""


class Agent:
    def __init__(self, llm, tools, system_prompt="", cost_limit=COST_LIMIT, max_turns=MAX_TURNS,
                 on_event=None, stop=None, review=True):
        self.llm = llm
        self.tools = tools
        self.cost_limit = cost_limit
        self.max_turns = max_turns
        self.on_event = on_event or (lambda kind, text: print(f"[{kind}] {text}"))
        self.cost = 0.0
        self.biggest_call = 0.0  # most expensive single call so far, used to look ahead
        self.tokens = {"input": 0, "cached": 0, "output": 0}  # totals for the session
        self.compact_at = COMPACT_AT
        self.last_prompt = 0     # prompt tokens of the latest call
        self.compacted_upto = 1  # messages before this index are already shrunk
        self.warned = False      # the budget note is sent once per session
        self.turns_warned = False  # the same note for steps, once per message
        self.stop = stop  # threading.Event, set by the Stop button
        self.messages = [{"role": "system", "content": system_prompt}]
        self.review = review  # a second model call checks the work before it counts as done
        self.changed = []    # files changed for the latest message
        self.last_test = ""  # last line of the latest pytest run

    def send(self, text):
        """Add a user message and work until the model stops calling tools.
        Returns a dict: status ('done', 'budget', 'max_turns', 'stopped'), turns, cost, answer."""
        messages = self.messages
        messages.append({"role": "user", "content": text})
        self.turns_warned = False
        ran = set()  # commands the agent really ran for this message
        outputs = []  # (command, end of its output) for the reviewer
        checks_left = CLAIM_CHECKS
        task_checks_left = TASK_CHECKS
        reviews_left = 1 if self.review else 0
        changed = self.changed = []  # files written or edited for this message, in order
        self.last_test = ""
        planned = False  # the task list is only enforced if it was set for this message
        self.tools.listed = False  # a second full list for this message keeps the tasks already finished
        last_text = ""  # the agent's latest message, kept as the answer even if the run stops early
        for turn in range(1, self.max_turns + 1):
            if self.stop is not None and self.stop.is_set():
                return self._result("stopped", turn - 1, _with_last("stopped by user", last_text))
            # stop before a call that could push us over the limit
            if self.cost + self.biggest_call > self.cost_limit:
                return self._result("budget", turn - 1, _with_last(
                    f"stopped at ${self.cost:.4f}: the next call could pass ${self.cost_limit:.2f}", last_text))

            if self.last_prompt > self.compact_at:
                self._compact()
            if (not self.turns_warned and turn > WARN_AT * self.max_turns and messages[-1]["role"] == "tool"):
                self.turns_warned = True
                self.on_event("check", f"step note sent: {turn - 1} of {self.max_turns} steps used")
                messages.append({"role": "user", "content": (
                    f"[step note from the app] You have used {turn - 1} of {self.max_turns} steps for this "
                    "request. Check the most important things now (run the tests and the program), finish or "
                    "drop the open tasks (say which), then give your final answer.")})
            if not self.warned and self.cost >= WARN_AT * self.cost_limit and messages[-1]["role"] == "tool":
                self.warned = True
                self.on_event("check", f"budget note sent: ${self.cost:.2f} of ${self.cost_limit:.2f} used")
                messages.append({"role": "user", "content": (
                    f"[budget note from the app] You have used ${self.cost:.2f} of the ${self.cost_limit:.2f} "
                    "budget. Finish the most important open tasks now, drop or shorten the rest (say which), "
                    "update your memory notes, then give your final answer.")})
            message, usage, cost = self.llm.chat(messages, TOOL_SPECS)
            self.last_prompt = usage.get("prompt_tokens", 0)
            self._count(usage)
            self.cost += cost
            self.biggest_call = max(self.biggest_call, cost)
            messages.append(message)
            self.on_event("turn", f"{turn}: in {usage.get('prompt_tokens', '?')} ({cached_tokens(usage)} cached) / out "
                                  f"{usage.get('completion_tokens', '?')} tokens, ${cost:.4f} (total ${self.cost:.4f})")
            # DeepSeek returns its thinking as reasoning_content (OpenRouter: reasoning)
            thinking = message.get("reasoning_content") or message.get("reasoning")
            if thinking:
                self.on_event("thinking", thinking)
            if message.get("content"):
                self.on_event("assistant", message["content"])
                last_text = message["content"]

            calls = message.get("tool_calls") or []
            if not calls:  # no tool calls means the model thinks it is finished
                if self.max_turns - turn < MIN_TURNS_FOR_CHECKS or self.cost + 2 * self.biggest_call > self.cost_limit:
                    # too little left to act on a check: keep this answer rather than lose it to a stop
                    return self._result("done", turn, message.get("content", ""))
                open_tasks = self.tools.open_tasks() if task_checks_left and planned else []
                if open_tasks:
                    task_checks_left -= 1
                    self.on_event("check", f"{len(open_tasks)} task(s) still open, sent back to the agent")
                    messages.append({"role": "user", "content": _open_tasks_message(open_tasks)})
                    continue
                claims = (message.get("content") or "") + "\n" + self._readme(changed)
                failures = self._check_claims(claims, ran) if checks_left else []
                if failures:
                    checks_left -= 1
                    messages.append({"role": "user", "content": _claims_message(failures)})
                    continue
                if reviews_left and changed:
                    reviews_left -= 1
                    issues = self._review(text, changed, message.get("content") or "", outputs[-4:])
                    if issues:
                        messages.append({"role": "user", "content": _review_message(issues)})
                        continue
                return self._result("done", turn, message.get("content", ""))

            for number, call in enumerate(calls):
                call.setdefault("id", f"call_{turn}_{number}")  # some providers leave it out; replies need one
                name = call["function"]["name"]
                raw = call["function"].get("arguments") or "{}"
                planned = planned or name == "update_tasks"
                if name == "run_command":
                    ran.update(_run_keys(_command_of(raw)))
                if name in ("write_file", "edit_file"):
                    path = _arg(raw, "path")
                    if path and path not in changed:
                        changed.append(path)
                result = self._run_tool(name, raw)
                if name == "run_command":
                    outputs.append((_command_of(raw), result[-REVIEW_OUTPUT:]))
                    if "pytest" in _command_of(raw) and result.strip():
                        self.last_test = result.strip().splitlines()[-1].strip("= ")[:120]
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})

        return self._result("max_turns", self.max_turns, _with_last(f"stopped after {self.max_turns} turns", last_text))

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

    def _readme(self, changed):
        """The README tells users how to run the project, so its commands are claims too (if it changed)."""
        readme = next((p for p in changed if p.lower().endswith("readme.md")), None)
        text = self.tools.run("read_file", {"path": readme}) if readme else ""
        return "" if text.startswith("Error") else text

    def _check_claims(self, answer, ran):
        """Run the commands the answer tells the user to use, if the agent never ran them itself.
        Returns [(command, output)] for the ones that failed."""
        failures, checked = [], 0
        for command in _commands_in(answer):
            if _run_keys(command) <= ran:
                continue  # the agent ran this script or module itself (maybe with other arguments)
            result = self.tools.run("run_command", {"command": command, "timeout": 15})
            if result.startswith("Error: user denied") or any(s in result for s in NOT_CHECKABLE):
                continue  # nothing to learn: the user said no, or the sandbox (not the code) stopped it
            checked += 1
            if not (result.startswith("exit code 0") or result.startswith("still running after")):
                failures.append((command, result[-1200:]))
        if checked:
            self.on_event("check", f"checked {checked} command(s) from the answer that were not run: "
                                   + (f"{len(failures)} failed" if failures else "all fine"))
        return failures

    def _review(self, request, changed, answer, outputs=()):
        """One model call with a fresh context. Returns the issues as text, or None if approved."""
        files, used = [], 0
        for path in changed:
            content = self.tools.run("read_file", {"path": path})
            if content.startswith("Error"):
                continue  # deleted or moved since
            if used + len(content) > REVIEW_CHARS:
                files.append(f"--- {path}: not shown (review size limit)")
                continue
            used += len(content)
            files.append(f"--- {path}\n{content}")
        tasks = render_tasks(self.tools.read_tasks()) or "(no task list)"
        runs = "\n\n".join(f"$ {command}\n{output}" for command, output in outputs) or "(none)"
        prompt = (f"## Request\n{request}\n\n## Task list\n{tasks}\n\n## Files in the project\n"
                  f"{self.tools.run('list_files', {})}\n\n## Files it changed\n" + "\n\n".join(files)
                  + f"\n\n## Last commands it ran\n{runs}\n\n## Its final answer\n{answer}")
        self.on_event("check", f"reviewing {len(changed)} changed file(s) with a fresh model call")
        message, usage, cost = self.llm.chat([{"role": "system", "content": REVIEWER},
                                              {"role": "user", "content": prompt}])
        self._count(usage)
        self.cost += cost
        verdict = (message.get("content") or "").strip()
        approved = verdict.upper().startswith("APPROVED") or not verdict
        self.on_event("review", "approved" if approved else verdict)
        return None if approved else verdict

    def _compact(self):
        """Shrink old file contents, tool outputs and reasoning. Files stay on disk, so nothing is lost."""
        end = len(self.messages) - KEEP_RECENT
        if end - self.compacted_upto < KEEP_RECENT:
            return  # too little new to shrink: keep the cached start of the conversation as it is
        before = sum(len(json.dumps(m)) for m in self.messages)
        for m in self.messages[max(self.compacted_upto, 2):end]:  # 0 is the system prompt, 1 the first request
            if m.get("role") == "tool" and len(m.get("content") or "") > BIG:
                text = m["content"]
                m["content"] = text[:600] + f"\n...[{len(text):,} chars cut to save context; run the tool again if needed]"
            if m.get("role") == "assistant":
                for key in ("reasoning_content", "reasoning"):  # DeepSeek / OpenRouter names for the thinking
                    if len(m.get(key) or "") > 500:
                        m[key] = m[key][:500] + " ...[cut]"
                m.pop("reasoning_details", None)  # OpenRouter's structured copy of the same thinking
                for call in m.get("tool_calls") or []:
                    call["function"]["arguments"] = _shrink_args(call["function"].get("arguments") or "{}")
        self.compacted_upto = end
        after = sum(len(json.dumps(m)) for m in self.messages)
        self.on_event("check", f"compacted old steps to save context: {before:,} -> {after:,} characters")

    def _count(self, usage):
        self.tokens["input"] += usage.get("prompt_tokens", 0)
        self.tokens["cached"] += cached_tokens(usage)
        self.tokens["output"] += usage.get("completion_tokens", 0)

    def _result(self, status, turns, answer):
        self.on_event("end", f"{status} after {turns} turns, total ${self.cost:.4f}")
        return {"status": status, "turns": turns, "cost": round(self.cost, 6), "answer": answer}


def _with_last(reason, last_text):
    return f"{reason}. The agent's last message:\n\n{last_text}" if last_text else reason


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
    """python/pytest commands quoted in an answer (`inline code` and lines of code blocks) that can be run
    as written: usage lines with placeholders (FILE, <n>, [options]) and pip/venv setup are skipped."""
    found = re.findall(r"`([^`\n]+)`", text)
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        found += block.splitlines()
    commands = []
    for line in found:
        line = line.split(" #", 1)[0].strip().lstrip("$ ").strip()
        if not re.match(r"(python3?|py|pytest)(\s|$)", line) or line in commands:
            continue
        words = line.split()[1:]
        if any(re.search(r"<[^>]*>|\[[^\]]*\]|\.\.\.", w) or re.fullmatch(r"[A-Z][A-Z0-9_]+", w) for w in words):
            continue  # a usage pattern, not a command
        if re.search(r"-m\s+(pip|venv)\b|\binstall\b", line):
            continue  # setup that needs the network, which the sandbox does not have
        commands.append(line)
    return commands[:limit]


def _run_keys(command):
    """What a command runs, without its arguments: {'python game.py'}, {'python -m pytest'}.
    A chained command (a && b | c) gives one key per python part."""
    keys = set()
    for part in re.split(r"&&|\|\||[;|]", command):
        words = part.split()
        while words and (words[0] == "cd" or "=" in words[0]):  # skip "cd x" and VAR=value prefixes
            words = words[2:] if words[0] == "cd" else words[1:]
        if not words or not re.fullmatch(r"python3?|py|pytest", words[0]):
            continue
        words = ["python", "-m", "pytest"] + words[1:] if words[0] == "pytest" else ["python"] + words[1:]
        while len(words) > 1 and words[1].startswith("-") and words[1] not in ("-m", "-c"):
            del words[1]  # python options like -u
        keys.add(" ".join(words[:3] if len(words) > 1 and words[1] in ("-m", "-c") else words[:2]))
    return keys


def _shrink_args(raw_args):
    """Replace big argument values (whole files written) with a short note; keep valid JSON."""
    try:
        args = json.loads(raw_args)
    except ValueError:
        return raw_args
    if not isinstance(args, dict):
        return raw_args
    for key, value in args.items():
        if isinstance(value, str) and len(value) > BIG:
            args[key] = f"[{len(value):,} chars, written to {args.get('path', 'the file')}; read the file to see it]"
    return json.dumps(args, ensure_ascii=False)


def _arg(raw_args, key):
    try:
        return str(json.loads(raw_args).get(key, ""))
    except (ValueError, AttributeError):
        return ""


def _review_message(issues):
    return ("[review by the app] A second model call reviewed your changes with fresh eyes and found:\n\n"
            + issues + "\n\nFix each real issue (add it to your task list with update_tasks add), check the fixes, then answer again. "
            "If an issue is wrong, say why in your answer.")


def _open_tasks_message(open_tasks):
    return ("[automatic check by the app] Your task list still has open tasks:\n" + render_tasks(open_tasks) +
            "\n\nFinish them and mark them done, or mark a task dropped with the reason if it really cannot be "
            "done. Then answer again.")


def _claims_message(failures):
    parts = [f"`{command}` gave:\n{output}" for command, output in failures]
    return ("[automatic check by the app] Your answer or README tells the user to run commands you did not run for this "
            "request, so I ran them as written and they failed:\n\n" + "\n\n".join(parts) +
            "\n\nIf the command is a real instruction, fix the cause and check it. If it is only an example of "
            "the usage, write it as one (for example with <placeholders>). Then answer again.")
