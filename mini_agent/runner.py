"""A chat session in one workspace folder. Used by the GUI, the TUI and the command line.

Chats are saved as JSON in ~/.mini_agent/chats so they can be reopened from the sidebar.
"""
import json
import os
import shutil
import threading
import time
from pathlib import Path

from mini_agent import sandbox
from mini_agent.agent import Agent
from mini_agent.docs_to_json import build_spec, has_diagram
from mini_agent.prompts import attached_spec, system_prompt
from mini_agent.tools import MEMORY_FILE, Tools

# suggested models per provider; the first is the default. Any other model name can be typed in.
MODELS = {
    "deepseek": ["deepseek-v4-pro", "deepseek-flash"],
    "openrouter": ["openrouter/free", "nvidia/nemotron-3-ultra-550b-a55b:free", "deepseek/deepseek-v4-pro"],
    "zen": ["deepseek-v4.1-flash-free"],
    "freemodel": ["deepseek-v4.1-flash-1017"],
}
EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "space_fractions"
LOG_DIR = ".mini_agent"  # session logs inside the workspace
MEMORY = MEMORY_FILE  # the agent's notes about this workspace, read at the start of every chat
MEMORY_LIMIT = 12_000  # characters shown to the model; the newest part is kept


def read_memory(workspace):
    try:
        text = (Path(workspace) / MEMORY).read_text(encoding="utf-8")
    except OSError:
        return ""
    return text if len(text) <= MEMORY_LIMIT else "...(older notes cut)\n" + text[-MEMORY_LIMIT:]


def add_memory(workspace, note):
    path = Path(workspace) / MEMORY
    path.parent.mkdir(exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n- {time.strftime('%Y-%m-%d %H:%M')} (app note): {note}\n")


def chats_dir():
    base = Path(os.environ.get("MINI_AGENT_HOME") or Path.home() / ".mini_agent")
    d = base / "chats"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_chats():
    """Saved chats, newest first: dicts with id, title, workspace, updated."""
    chats = []
    for f in chats_dir().glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # skip a broken file instead of breaking the sidebar
        chats.append({k: data.get(k) for k in ("id", "title", "workspace", "updated", "model")})
    return sorted(chats, key=lambda c: c["updated"] or 0, reverse=True)


def delete_chat(chat_id):
    (chats_dir() / f"{chat_id}.json").unlink(missing_ok=True)


def find_docs(paths):
    """Attached markdown files to convert to a JSON spec: all of them, if at least one holds a diagram
    (PlantUML or Mermaid). Files without diagrams come first."""
    md = [Path(p) for p in paths if str(p).lower().endswith((".md", ".markdown")) and Path(p).is_file()]
    with_diagrams = [p for p in md if has_diagram(p.read_text(encoding="utf-8", errors="replace"))]
    if not with_diagrams:
        return None
    return tuple(str(p) for p in md if p not in with_diagrams) + tuple(str(p) for p in with_diagrams)


APP_IGNORES = (".mini_agent/", ".tmp/", "__pycache__/")


def ignore_app_files(workspace):
    """Keep the app's own folders out of the project's git: add them to .gitignore (kept if it exists)."""
    path = Path(workspace) / ".gitignore"
    if not any(Path(workspace).iterdir()):
        return
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    have = {line.strip() for line in text.splitlines()}
    missing = [entry for entry in APP_IGNORES if entry not in have and entry.rstrip("/") not in have]
    if missing:
        path.write_text(text + ("\n" if text and not text.endswith("\n") else "") + "\n".join(missing) + "\n",
                        encoding="utf-8")


class Session:
    def __init__(self, workspace, llm, ask=None, on_event=None, cost_limit=1.00, chat_id=None):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.llm = llm
        self.on_event = on_event
        self.chat_id = chat_id or time.strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()
        self.title = ""
        self.events = []  # (kind, text) shown in the chat, saved so the chat can be reopened
        self.tools = Tools(self.workspace, ask=ask)
        self.memory_seen = read_memory(self.workspace)  # the notes the model has already been shown
        self.agent = Agent(llm, self.tools, self._system_prompt(),
                           cost_limit=cost_limit, on_event=self._event)
        log_dir = self.workspace / LOG_DIR
        log_dir.mkdir(exist_ok=True)
        self.log_path = log_dir / f"session-{self.chat_id}.log"
        self._event("start", f"model {llm.model} via {llm.provider}, sandbox: {sandbox.mode()}, "
                             f"workspace {self.workspace}")

    @classmethod
    def load(cls, chat_id, llm, ask=None, on_event=None):
        """Reopen a saved chat. The model sees the whole earlier conversation again."""
        data = json.loads((chats_dir() / f"{chat_id}.json").read_text(encoding="utf-8"))
        session = cls(data["workspace"], llm, ask=ask, chat_id=chat_id)
        session.title = data["title"]
        session.events = [tuple(e) for e in data["events"]]
        session.agent.messages = data["messages"]  # system prompt unchanged, so the provider's cache still fits
        session.memory_seen = data.get("memory_seen", "")
        session.agent.cost = data["cost"]
        session.on_event = on_event
        return session

    def save(self):
        data = {"id": self.chat_id, "title": self.title, "workspace": str(self.workspace),
                "model": self.llm.model, "updated": time.time(), "cost": self.agent.cost,
                "messages": self.agent.messages, "events": self.events, "memory_seen": self.memory_seen}
        path = chats_dir() / f"{self.chat_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # write then rename, so a crash never leaves half a file

    @property
    def cost(self):
        return self.agent.cost

    def send(self, text, attachments=(), stop=None):
        """One user message (with optional attached files). Returns the agent's result dict."""
        self.agent.stop = stop or threading.Event()
        attachments = [str(Path(a).resolve()) for a in attachments]
        missing = [a for a in attachments if not Path(a).is_file()]
        if missing:  # stop before spending model calls on files the agent cannot read
            raise FileNotFoundError(f"attached file not found: {', '.join(missing)}")
        for path in attachments:
            self.tools.allowed_outside.add(Path(path))  # the user handed these over, no need to ask

        pair = find_docs(attachments)
        if pair:
            # architecture docs: preprocess to JSON first (no model needed), keep a copy in the project
            spec = build_spec(*pair)
            (self.workspace / "docs").mkdir(exist_ok=True)
            (self.workspace / "docs" / "spec.json").write_text(
                json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
            self._event("spec", f"converted {' + '.join(Path(p).name for p in pair)} -> docs/spec.json "
                                f"({len(spec['architecture'])} sections, {len(spec['diagrams'])} diagrams)")
            # the user's words say what to build; the documents only come along, in a compact form
            message = (text.strip() or "Build what the attached documents describe.") + attached_spec(
                spec, [Path(p).name for p in pair])
            others = [a for a in attachments if a not in pair]
            if others:
                message += "\n\nOther attached files:\n" + "\n".join(others)
        else:
            message = text
            if attachments:
                message += "\n\nAttached files:\n" + "\n".join(attachments)

        if not self.title:
            self.title = (text.strip() or "Build from the attached documents").splitlines()[0][:60]
        if len(self.agent.messages) == 1:
            self.tools.clear_tasks()  # a new chat starts a new task list; the memory notes keep the history
        self._event("user", json.dumps({"text": text, "files": attachments}))
        started = time.time()
        notes_before = read_memory(self.workspace)
        if len(self.agent.messages) == 1:
            self.agent.messages[0] = {"role": "system", "content": self._system_prompt()}
        elif notes_before != self.memory_seen:
            # keep the system prompt fixed (prompt caching) and pass new notes with the message instead
            new = notes_before[len(self.memory_seen):] if notes_before.startswith(self.memory_seen) else notes_before
            message += f"\n\n[memory notes added since this chat started]\n{new.strip()}"
        self.memory_seen = notes_before
        try:
            result = self.agent.send(message)
        except Exception as e:
            add_memory(self.workspace, f"the last run stopped with an error: {str(e)[:300]}. "
                                       "Continue from the notes and the files.")
            raise
        finally:
            self.save()  # keep the chat even if the model call failed
            shutil.rmtree(self.workspace / ".tmp", ignore_errors=True)  # temp files from commands
            ignore_app_files(self.workspace)
        result["seconds"] = round(time.time() - started)
        stopped = result["status"] != "done"
        if stopped or (read_memory(self.workspace) == notes_before and result["turns"] > 1):
            # a run that stopped, or did work without saving notes: keep the facts for the next session
            add_memory(self.workspace, self._handoff(text, result))
        self._event("done", json.dumps({k: result[k] for k in ("status", "turns", "seconds")}
                                       | {"cost": self.agent.cost}))
        self.save()
        return result

    def _handoff(self, request, result):
        """A factual note about the run, written by the app (not the model)."""
        open_tasks = [t["title"] for t in self.tools.open_tasks()]
        facts = [f"request {' '.join(request.split())[:120]!r}",
                 "finished" if result["status"] == "done" else
                 f"stopped early ({result['status']}) after {result['turns']} steps, so continue from here",
                 "files changed: " + (", ".join(self.agent.changed[:15]) or "none")]
        if self.agent.last_test:
            facts.append(f"last test run: {self.agent.last_test}")
        if open_tasks:
            facts.append("open tasks: " + "; ".join(open_tasks[:10]))
        answer = " ".join(result["answer"].split())[:300]
        if answer:
            facts.append(f"answer began: {answer}")
        return ". ".join(facts)

    def _system_prompt(self):
        return system_prompt(self.workspace, sandbox.mode(), read_memory(self.workspace), MEMORY)

    def _event(self, kind, text):
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%H:%M:%S')} [{kind}] {text}\n")
        if kind != "start":
            self.events.append((kind, text))
        if kind == "turn":
            self.save()  # after every step, so closing the app mid-run keeps the chat
        if self.on_event:
            self.on_event(kind, text)


def run_job(doc_path, view_path, out_dir, llm, ask=None, on_event=None, cost_limit=1.00, stop=None, request=""):
    """One request with an architecture doc and its views attached, as the command line runs it."""
    session = Session(out_dir, llm, ask=ask, on_event=on_event, cost_limit=cost_limit)
    return session.send(request, attachments=[doc_path, view_path], stop=stop)
