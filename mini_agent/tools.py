"""The agent's tools: what the AI is allowed to do on disk.

Rules:
- write/edit only inside the output folder (never outside, no exceptions)
- reading outside the output folder needs the user's OK
- commands run inside the output folder, only python/pytest, in the OS sandbox, with a timeout;
  every Python program runs with the guard (guard.py), also ones the agent's code starts
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from mini_agent import sandbox

GUARD = Path(__file__).with_name("guard.py")
BIN_DIR = ".tmp/bin"  # python/pytest shims put first on PATH for commands
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD")

MAX_OUTPUT = 20_000      # chars sent back to the AI per tool call
MAX_LIST = 500           # entries returned by list_files
MAX_HITS = 100          # search results
COMMAND_TIMEOUT = 120    # seconds
MEMORY_FILE = ".mini_agent/memory.md"  # the agent's notes about this workspace
TASKS_FILE = ".mini_agent/tasks.json"  # the task list for the current piece of work
TASK_STATES = {"todo": "[ ]", "doing": "[~]", "done": "[x]", "dropped": "[-]"}
# names other task tools use, accepted so a model's habit does not cost a step
STATUS_ALIASES = {"pending": "todo", "not_started": "todo", "in_progress": "doing", "in-progress": "doing",
                  "active": "doing", "completed": "done", "complete": "done", "finished": "done",
                  "cancelled": "dropped", "canceled": "dropped", "skipped": "dropped"}


def render_tasks(tasks):
    """[x] done task / [~] in progress / [ ] to do / [-] dropped (reason)"""
    lines = []
    for t in tasks:
        note = f"  ({t['note']})" if t.get("note") else ""
        lines.append(f"{TASK_STATES[t['status']]} {t['title']}{note}")
    return "\n".join(lines)
SHELL_TOKENS = {"|", "||", "&&", ";", ">", ">>", "<", "&"}
SKIP_DIRS = {".git", ".tmp", ".mini_agent", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}

# Tool descriptions in the OpenAI function-calling format (DeepSeek uses the same format).
TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Find text in the workspace files, like grep -n. Returns 'file:line: text' for each "
                           "match. pattern is a Python regular expression (plain text works too). Use it to find "
                           "where something is defined or used instead of reading whole files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string", "description": "folder or file to search, default the workspace"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_tasks",
            "description": "Your task list for the current request. Start a multi-step request by sending tasks: "
                           "every requirement as its own specific, checkable task (for a new request this replaces the old list; sent again for the same request, finished tasks are kept). "
                           "Then change single tasks with updates, e.g. [{\"index\": 2, \"status\": \"done\"}], "
                           "in the same reply as your next real tool call. New work that comes up later (fixes after a review) goes "
                           "in add, which keeps the list. You cannot finish while a task is todo "
                           "or doing: finish it, or mark it dropped with the reason in note.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "status": {"type": "string", "enum": list(TASK_STATES)},
                                "note": {"type": "string", "description": "optional; required when dropped"},
                            },
                            "required": ["title", "status"],
                        },
                    },
                    "updates": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "index": {"type": "integer", "description": "task number, from 1"},
                                "status": {"type": "string", "enum": list(TASK_STATES)},
                                "note": {"type": "string"},
                            },
                            "required": ["index", "status"],
                        },
                    },
                    "add": {
                        "type": "array",
                        "description": "new tasks to append to the current list (title, optional status)",
                        "items": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": "Save a short note to this workspace's memory (what is done, what is next, a decision "
                           "and why, a known problem). Notes are shown to you again in every later session.",
            "parameters": {
                "type": "object",
                "properties": {"note": {"type": "string"}},
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files under a folder (recursive). Paths are relative to the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Folder to list, default '.'"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file. Big files come back in parts: give start_line and end_line "
                           "(from 1, as search shows them) to read a part.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "start_line": {"type": "integer"},
                               "end_line": {"type": "integer"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the workspace. Missing folders are created.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace old_text with new_text in a file. old_text must appear exactly once; "
                           "include enough surrounding lines to make it unique.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run one python or pytest command in the workspace, e.g. 'pytest -q' or "
                           "'python main.py'. No shell features (pipes, &&, cd, redirects). Returns the exit code "
                           "and output. Programs that keep running (GUI apps, servers) are stopped at the timeout "
                           "and reported as still running, which means they started without crashing. For a "
                           "tkinter app, set inspect_gui to see what the window really shows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "timeout": {"type": "integer", "description": f"seconds, default and max {COMMAND_TIMEOUT}; "
                                                                  "use about 10 for a server; for a tkinter app use inspect_gui"},
                    "inspect_gui": {"type": "boolean", "description": (
                        "for a command that starts a tkinter app: about 1.5 s after the window opens, print "
                        "every visible widget (type, text, position, size), then close the app. Hidden widgets "
                        "are not listed, so you see exactly what the user sees.")},
                    "click": {"type": "array", "items": {"type": "string"}, "description": (
                        "with inspect_gui: texts of buttons to click one after another; the visible widgets "
                        "are printed again after each click")},
                },
                "required": ["command"],
            },
        },
    },
]


class ToolError(Exception):
    pass


def truncate(text, limit=MAX_OUTPUT):
    """Keep the start and the end; errors usually sit at the bottom."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n[... {len(text) - 2 * half} chars cut ...]\n\n{text[-half:]}"


def python_exe():
    """The Python that runs the agent's code. The frozen app ships a console twin for this
    (MiniAgentPython), since a windowed .exe gets no stdout/stderr on Windows."""
    if getattr(sys, "frozen", False):
        twin = Path(sys.executable).with_name("MiniAgentPython" + Path(sys.executable).suffix)
        if twin.is_file():
            return str(twin)
    return sys.executable


def write_shims(root):
    """python, python3, py and pytest on PATH for programs the agent's code starts (a test running the CLI
    it tests), so they use our Python with the guard. From source a sitecustomize.py installs the guard;
    the frozen .exe acts as Python itself, since the target PC may have no Python."""
    bin_dir = Path(root) / BIN_DIR
    bin_dir.mkdir(parents=True, exist_ok=True)
    frozen = getattr(sys, "frozen", False)
    python = [python_exe(), "--python"] if frozen else [python_exe()]
    if not frozen:
        (bin_dir / "sitecustomize.py").write_text(
            "import importlib.util, os\n"
            "_spec = importlib.util.spec_from_file_location('_mini_agent_guard', os.environ['MINI_AGENT_GUARD'])\n"
            "_guard = importlib.util.module_from_spec(_spec)\n"
            "_spec.loader.exec_module(_guard)\n"
            "_guard.install(os.environ['MINI_AGENT_ROOT'])\n", encoding="utf-8")
    for name, extra in (("python", []), ("python3", []), ("py", []), ("pytest", ["-m", "pytest"])):
        if sys.platform == "win32":
            line = " ".join(f'"{x}"' for x in python + extra)
            (bin_dir / f"{name}.cmd").write_text(f"@{line} %*\r\n", encoding="utf-8")
        else:
            shim = bin_dir / name
            shim.write_text("#!/bin/sh\nexec " + " ".join(shlex.quote(x) for x in python + extra) + ' "$@"\n')
            shim.chmod(0o755)
    return bin_dir


class Tools:
    def __init__(self, root, ask=None):
        """root: the output folder. ask(question) -> 'once' | 'run' | 'deny' (None means deny).
        Reading outside the folder and running commands both go through ask()."""
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.ask = ask
        self.allowed_outside = set()  # paths the user allowed "for this run"
        self.commands_allowed = False   # user chose "allow for this run" for commands
        self.listed = False  # a task list was already sent for the current message

    # ---- path checks ----

    def resolve(self, path):
        # relative paths start at the output folder; resolve() also follows symlinks
        return (self.root / (path or ".")).resolve()

    def inside(self, p):
        return p == self.root or self.root in p.parents

    def check_write_path(self, path):
        p = self.resolve(path)
        if not self.inside(p):
            raise ToolError(f"writing outside the output folder is not allowed: {path}")
        return p

    def check_read_path(self, path):
        p = self.resolve(path)
        if self.inside(p) or p in self.allowed_outside:
            return p
        answer = self.ask(f"The agent wants to read outside the output folder:\n{p}") if self.ask else "deny"
        if answer == "run":
            self.allowed_outside.add(p)
        elif answer != "once":
            raise ToolError(f"user denied access to {p}")
        return p

    # ---- tools ----

    def list_files(self, path="."):
        base = self.check_read_path(path)
        if not base.is_dir():
            raise ToolError(f"not a folder: {path}")
        files = []
        for f in sorted(base.rglob("*")):
            if any(part in SKIP_DIRS for part in f.relative_to(base).parts):
                continue
            if f.is_file():
                files.append(str(f.relative_to(base)).replace("\\", "/"))
            if len(files) >= MAX_LIST:
                files.append(f"... stopped at {MAX_LIST} files")
                break
        return "\n".join(files) or "(empty)"

    def search(self, pattern, path="."):
        base = self.check_read_path(path)
        try:
            regex = re.compile(pattern)
        except re.error:
            regex = re.compile(re.escape(pattern))  # not a valid regex: search for the plain text
        files = [base] if base.is_file() else sorted(base.rglob("*"))
        hits = []
        for f in files:
            if not f.is_file() or any(part in SKIP_DIRS for part in f.relative_to(base if base.is_dir() else base.parent).parts):
                continue
            try:
                lines = f.read_text(encoding="utf-8").splitlines()
            except (UnicodeDecodeError, OSError):
                continue  # binary or unreadable file
            name = str(f.relative_to(self.root) if self.inside(f) else f).replace("\\", "/")
            for number, line in enumerate(lines, 1):
                if regex.search(line):
                    hits.append(f"{name}:{number}: {line.strip()[:200]}")
                    if len(hits) >= MAX_HITS:
                        return "\n".join(hits) + f"\n... stopped at {MAX_HITS} matches; search more narrowly"
        return "\n".join(hits) or "no matches"

    def read_file(self, path, start_line=None, end_line=None):
        p = self.check_read_path(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        text = p.read_text(encoding="utf-8", errors="replace")
        if start_line is None and end_line is None and len(text) <= MAX_OUTPUT:
            return text
        lines = text.splitlines(keepends=True)
        first = max(1, int(start_line or 1))
        last, used = first - 1, 0
        for line in lines[first - 1:int(end_line or len(lines))]:
            if used + len(line) > MAX_OUTPUT - 300:
                break
            used += len(line)
            last += 1
        part = "".join(lines[first - 1:last])
        more = ("" if part.endswith("\n") else "\n") + (f"[showed lines {first}-{last} of {len(lines)}; read more with start_line={last + 1}]"
                                                          if last < len(lines) else "")
        return f"[lines {first}-{last} of {len(lines)}]\n{part}{more}" if part or first == 1 else \
            f"[the file has {len(lines)} lines]"

    def write_file(self, path, content):
        p = self.check_write_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"wrote {path} ({len(content)} chars)"

    def edit_file(self, path, old_text, new_text):
        p = self.check_write_path(path)
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        text = p.read_text(encoding="utf-8")
        count = text.count(old_text) if old_text else 0
        if count == 0:
            raise ToolError("old_text not found; read the file again and copy the text exactly")
        if count > 1:
            raise ToolError(f"old_text found {count} times; add more surrounding lines so it is unique")
        p.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
        return f"edited {path}"

    def update_tasks(self, tasks=None, updates=None, add=None):
        old = self.read_tasks()
        if isinstance(tasks, list) and old and tasks and all(
                isinstance(t, dict) and not t.get("title") and (t.get("index") or t.get("id")) for t in tasks):
            updates, tasks = [{**t, "index": t.get("index") or t.get("id")} for t in tasks], None  # meant updates
        for item in (tasks or []) + (updates or []) + (add if isinstance(add, list) else []):
            if isinstance(item, dict) and str(item.get("status", "")).lower() in STATUS_ALIASES:
                item["status"] = STATUS_ALIASES[str(item["status"]).lower()]
        if tasks is None and updates is not None:
            tasks = self.read_tasks()
            if not isinstance(updates, list):
                raise ToolError("updates must be a list of {index, status, note}")
            for u in updates:
                i = u.get("index") if isinstance(u, dict) else None
                i = int(i) if isinstance(i, str) and i.isdigit() else i
                if not isinstance(i, int) or not 1 <= i <= len(tasks):
                    raise ToolError(f"no task number {i}; the list has {len(tasks)} tasks (send tasks to start one)")
                tasks[i - 1] = {**tasks[i - 1], "status": u.get("status"), "note": u.get("note", tasks[i - 1].get("note", ""))}
        if isinstance(tasks, list) and updates is None and self.listed and old:
            # re-planning the same request: keep what is already finished instead of losing it
            titles = {" ".join(str(t.get("title", "")).split()) for t in tasks if isinstance(t, dict)}
            tasks = [t for t in old if t["status"] in ("done", "dropped") and t["title"] not in titles] + tasks
        if add is not None:
            if not isinstance(add, list):
                raise ToolError("add must be a list of {title}")
            tasks = (tasks if tasks is not None else self.read_tasks()) + [
                {"status": "todo", **t} if isinstance(t, dict) else t for t in add]
        if not isinstance(tasks, list):
            raise ToolError("send tasks (a list of {title, status, note}) or updates (a list of {index, status})")
        clean = []
        for i, t in enumerate(tasks, 1):
            if not isinstance(t, dict) or not str(t.get("title", "")).strip():
                raise ToolError(f"task {i} needs a title")
            if t.get("status") not in TASK_STATES:
                raise ToolError(f"task {i} has status {t.get('status')!r}; use one of {', '.join(TASK_STATES)}")
            if t["status"] == "dropped" and not str(t.get("note", "")).strip():
                raise ToolError(f"task {i} is dropped: give the reason in note")
            clean.append({"title": " ".join(str(t["title"]).split()), "status": t["status"],
                          "note": " ".join(str(t.get("note", "")).split())})
        self.listed = True
        path = self.root / TASKS_FILE
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
        counts = {s: sum(t["status"] == s for t in clean) for s in TASK_STATES}
        return (f"saved {len(clean)} tasks: " + ", ".join(f"{n} {s}" for s, n in counts.items() if n)
                + "\n" + render_tasks(clean))

    def clear_tasks(self):
        (self.root / TASKS_FILE).unlink(missing_ok=True)

    def read_tasks(self):
        try:
            return json.loads((self.root / TASKS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def open_tasks(self):
        return [t for t in self.read_tasks() if t.get("status") in ("todo", "doing")]

    def remember(self, note):
        note = " ".join(note.split())
        if not note:
            raise ToolError("empty note")
        path = self.root / MEMORY_FILE
        path.parent.mkdir(exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"- {time.strftime('%Y-%m-%d %H:%M')}: {note}\n")
        return "saved to memory"

    def simplify(self, command, timeout):
        """Models often write shell habits. There is no shell, so drop the harmless ones and say so."""
        notes = []
        m = re.match(r"\s*cd\s+(\S+)\s*&&\s*(.*)", command, re.S)
        if m:
            if self.resolve(m.group(1).strip("'\"")) != self.root:
                raise ToolError("commands always run in the workspace root; use paths relative to it instead of cd")
            command = m.group(2)
            notes.append("cd (already in the workspace)")
        m = re.match(r"\s*timeout\s+(\d+)s?\s+(.*)", command, re.S)
        if m:
            timeout, command = int(m.group(1)), m.group(2)
            notes.append("timeout (used as the timeout setting)")
        for pattern in (r"\s*\|\|\s*true\s*$", r"\s*\|\s*(head|tail)\b[^|]*$", r"\s+2>&1"):
            found = re.search(pattern, command)
            if found:
                notes.append(f"'{found.group(0).strip()}' (output is already captured and shortened)")
                command = command[:found.start()] + command[found.end():]
        return command.strip(), timeout, notes

    def run_command(self, command, timeout=None, inspect_gui=False, click=None):
        # no shell is used: common shell habits are simplified, anything else is refused
        command, timeout, notes = self.simplify(command, timeout)
        try:
            args = shlex.split(command)
        except ValueError as e:
            raise ToolError(f"could not parse command: {e}")
        if not args:
            raise ToolError("empty command")
        if args[0] in ("python", "python3", "py"):
            args = args[1:]
        elif args[0] == "pytest":
            args = ["-m", "pytest"] + args[1:]
        else:
            raise ToolError(f"only python and pytest can be run, not '{args[0]}'. Commands already start in the "
                            "workspace (no cd needed); use list_files and read_file to look around.")
        if not args:
            raise ToolError("give a script or -m module to run")
        if SHELL_TOKENS & set(args):
            raise ToolError("no shell here: run one command without pipes, &&, ; or redirects")
        self.check_command(command)
        # the guard is installed by sitecustomize (or the .exe's python mode), inside the OS sandbox when available
        env = self.command_env()
        if inspect_gui:
            env["MINI_AGENT_GUI_PROBE"] = json.dumps({"clicks": [str(c) for c in (click or [])]})
        limit = max(1, min(int(timeout or COMMAND_TIMEOUT), COMMAND_TIMEOUT))
        try:
            code, output = sandbox.run([python_exe()] + args, self.root, limit, env)
        except subprocess.TimeoutExpired as e:
            so_far = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else x
                             for x in (e.stdout, e.stderr) if x)
            return (self._noted(notes) + f"still running after {limit}s, so it was stopped. For a program that waits for the user "
                    f"(GUI app, server) this means it started without crashing.\nOutput so far:\n{so_far}").strip()
        return (self._noted(notes) + f"exit code {code}\n{output}").strip()

    @staticmethod
    def _noted(notes):
        return f"(note: ignored {', '.join(notes)})\n" if notes else ""

    def check_command(self, command):
        if self.commands_allowed:
            return
        answer = self.ask(f"The agent wants to run:\n{command}") if self.ask else "deny"
        if answer == "run":
            self.commands_allowed = True
        elif answer != "once":
            raise ToolError(f"user denied running: {command}")

    def command_env(self):
        """Environment for commands: no API keys, temp files inside the output folder."""
        env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in SECRET_WORDS)}
        tmp = self.root / ".tmp"
        tmp.mkdir(exist_ok=True)
        bin_dir = write_shims(self.root)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env.update(MINI_AGENT_ROOT=str(self.root), MINI_AGENT_GUARD=str(GUARD), PYTHONPATH=os.pathsep.join(
            filter(None, [str(bin_dir), os.environ.get("PYTHONPATH")])))
        env.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                   PYTEST_ADDOPTS="-p no:cacheprovider")  # no .pytest_cache left in the project
        return env

    # ---- dispatch ----

    def run(self, name, args):
        """Run a tool by name. Errors are returned as text so the AI can fix them itself."""
        func = {
            "list_files": self.list_files,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "edit_file": self.edit_file,
            "run_command": self.run_command,
            "remember": self.remember,
            "search": self.search,
            "update_tasks": self.update_tasks,
        }.get(name)
        if func is None:
            return f"Error: unknown tool {name}"
        try:
            return truncate(func(**args))
        except ToolError as e:
            return f"Error: {e}"
        except (TypeError, ValueError) as e:  # wrong or missing arguments from the AI
            return f"Error: bad arguments for {name}: {e}"
        except OSError as e:
            return f"Error: {e}"
