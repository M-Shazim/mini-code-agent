"""Terminal chat (Textual): same layout as the window, saved chats on the left, the conversation on the right.

Commands in the input bar:  /add <file>  /workspace <folder>  /model <name>  /key <api key>  /provider <name>  /new
Dropping a file onto most terminals pastes its path; a pasted path is attached.
"""
import json
import os
import queue
import shlex
import threading
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Collapsible, Input, Label, ListItem, ListView, Markdown, Static

from mini_agent import sandbox
from mini_agent.agent import COST_LIMIT
from mini_agent.llm import LLM, PROVIDERS, LLMError, load_env
from mini_agent.runner import MODELS, Session, list_chats

CSS = """
Screen { background: #0f1115; }
#sidebar { width: 30; background: #13161c; border-right: solid #222733; padding: 1; }
#brand { text-style: bold; margin-bottom: 1; }
#chats { background: #13161c; height: 1fr; }
#chats > ListItem { background: #13161c; padding: 0 1; }
#chats > ListItem.--highlight { background: #1f2533; }
#cost, #sandbox { color: #8b93a7; }
#topbar { height: 1; padding: 0 2; color: #8b93a7; }
#log { padding: 1 2; height: 1fr; }
.user { background: #1e2a44; padding: 0 1; margin: 1 0 0 12; }
.tool { color: #8fb4ff; }
.pass { color: #3ecf8e; background: #13221c; padding: 0 1; }
.fail { color: #f5b041; background: #2a2214; padding: 0 1; }
.output { color: #8b93a7; background: #171a21; padding: 0 1; }
.error { color: #ff5c6c; }
.info { color: #8b93a7; }
Collapsible { background: #0f1115; border: none; padding: 0; color: #8b93a7; }
#working { height: 1; padding: 0 2; color: #4f8cff; }
#files { height: auto; padding: 0 2; color: #8b93a7; }
#input { margin: 0 1 1 1; border: round #2a2f3a; background: #171a21; }
#input:focus { border: round #4f8cff; }
PermissionScreen { align: center middle; }
#dialog { width: 70; height: auto; background: #171a21; border: round #4f8cff; padding: 1 2; }
#dialog Horizontal { height: auto; margin-top: 1; }
#dialog Button { margin-right: 1; }
"""


class PermissionScreen(ModalScreen):
    def __init__(self, question):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Permission needed", classes="info")
            yield Label(self.question)
            with Horizontal():
                yield Button("Allow for this chat", id="run", variant="primary")
                yield Button("Allow once", id="once")
                yield Button("Deny", id="deny", variant="error")

    def on_button_pressed(self, event):
        self.dismiss(event.button.id)


class AgentTUI(App):
    CSS = CSS
    TITLE = "Mini Code Agent"
    BINDINGS = [Binding("ctrl+n", "new_chat", "New chat"), Binding("escape", "stop", "Stop"),
                Binding("ctrl+q", "quit", "Quit")]

    def __init__(self):
        super().__init__()
        load_env()
        self.key = os.environ.get("DEEPSEEK_API_KEY", "")
        self.provider = "deepseek"
        self.model = MODELS["deepseek"][0]
        self.workspace = os.getcwd()
        self.session = None
        self.stop = None
        self.busy = False
        self.files = []
        self.doing = ""

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="sidebar"):
                yield Label("◆ Mini Code Agent", id="brand")
                yield Label("Chats  (ctrl+n new)", classes="info")
                yield ListView(id="chats")
                yield Label("", id="cost")
                mode = sandbox.mode()
                yield Label(f"{'🛡' if mode != 'off' else '⚠'} sandbox: {mode}", id="sandbox")
            with Vertical():
                yield Static("", id="topbar")
                yield VerticalScroll(id="log")
                yield Static("", id="working")
                yield Static("", id="files")
                yield Input(placeholder="Message the agent…   /add <file>  /workspace <folder>  /model  /key  /new",
                            id="input")

    def on_mount(self):
        self.refresh_chats()
        self.update_bars(0.0)
        self.welcome()
        self.set_interval(0.4, self.tick)
        self.query_one("#input").focus()

    # ---------- display ----------

    def update_bars(self, cost):
        self.query_one("#topbar").update(f"📁 {self.workspace}    ·    {self.model} via {self.provider}"
                                         + ("" if self.key else "    ·    no API key: /key sk-…"))
        filled = int(min(cost, COST_LIMIT) / COST_LIMIT * 20)
        self.query_one("#cost").update(f"{'█' * filled}{'░' * (20 - filled)}\n${cost:.4f} of ${COST_LIMIT:.2f}")
        self.query_one("#files").update("  ".join(f"📄 {Path(f).name}" for f in self.files))

    def add(self, widget):
        log = self.query_one("#log")
        log.mount(widget)
        log.scroll_end(animate=False)

    def note(self, text, cls="info"):
        self.add(Static(text, classes=cls, markup=False))

    def welcome(self):
        self.note("What should we build?\n\nThe workspace is the folder above (change it with /workspace). "
                  "Attach files with /add or by dropping them on the terminal.")

    def tick(self):
        w = self.query_one("#working")
        if self.busy:
            dots = "." * ((getattr(self, "_dots", 0) + 1) % 4)
            self._dots = len(dots)
            w.update(f"● Working: {self.doing}{dots}")
        else:
            w.update("")

    def show(self, kind, text, replay=False):
        if kind == "user":
            data = json.loads(text)
            body = data["text"] + "".join(f"\n📄 {Path(f).name}" for f in data["files"])
            self.add(Static(body, classes="user", markup=False))
        elif kind == "thinking":
            self.add(Collapsible(Static(text.strip(), markup=False), title="Thinking", collapsed=True))
            self.doing = "thinking"
        elif kind == "assistant":
            self.add(Markdown(text))
        elif kind == "tool":
            self.note(f"⚙ {text[:200]}", "tool")
            self.doing = " ".join(text.split(" ")[:2])
        elif kind == "output":
            cls = "fail" if " failed" in text or " error" in text else "pass" if " passed" in text else "output"
            self.note("\n".join(text.strip().splitlines()[-6:]), cls)
        elif kind == "error":
            self.note(f"✗ {text}", "error")
        elif kind == "review":
            self.note("Review: approved" if text == "approved" else f"Review found issues:\n{text}",
                      "info" if text == "approved" else "fail")
        elif kind == "tasks":
            self.note(text, "output")
        elif kind in ("spec", "check"):
            self.note(f"📐 {text}")
        elif kind == "turn":
            self.update_bars(float(text.rsplit("total $", 1)[-1].rstrip(")")))
            self.doing = "waiting for the model"
        elif kind == "done":
            d = json.loads(text)
            note = "" if d["status"] == "done" else f"stopped ({d['status']}) · "
            self.note(f"{note}{d['turns']} steps · {d['seconds']}s · ${d['cost']:.4f} so far")

    # ---------- chats ----------

    def refresh_chats(self):
        lv = self.query_one("#chats")
        lv.clear()
        self.chat_ids = []
        for chat in list_chats():
            lv.append(ListItem(Label(f"{(chat['title'] or 'Untitled')[:24]}\n[dim]{Path(chat['workspace']).name}[/]")))
            self.chat_ids.append(chat["id"])

    def on_list_view_selected(self, event):
        if self.busy or not self.key:
            if not self.key:
                self.note("Add your API key first: /key sk-…", "error")
            return
        chat_id = self.chat_ids[event.list_view.index]
        try:
            self.session = Session.load(chat_id, self.llm(), ask=self.ask_from_worker, on_event=self.from_worker)
        except (OSError, ValueError, KeyError) as e:
            self.note(f"✗ could not open chat: {e}", "error")
            return
        self.workspace = str(self.session.workspace)
        self.query_one("#log").remove_children()
        for kind, text in self.session.events:
            self.show(kind, text, replay=True)
        self.update_bars(self.session.cost)
        self.query_one("#input").focus()

    def action_new_chat(self):
        if self.busy:
            return
        self.session = None
        self.query_one("#log").remove_children()
        self.update_bars(0.0)
        self.welcome()

    def action_stop(self):
        if self.busy and self.stop:
            self.stop.set()
            self.doing = "stopping after this step"

    # ---------- input ----------

    def on_paste(self, event):
        path = event.text.strip().strip("'\"")
        if path.startswith("file://"):
            path = path[7:]
        if Path(path).is_file():  # a file dropped on the terminal arrives as its pasted path
            event.prevent_default()
            self.attach(path)

    def attach(self, path):
        path = str(Path(path).expanduser().resolve())
        if not Path(path).is_file():
            self.note(f"✗ no such file: {path}", "error")
        elif path not in self.files:
            self.files.append(path)
            self.update_bars(self.session.cost if self.session else 0.0)

    def on_input_submitted(self, event):
        text = event.value.strip()
        event.input.value = ""
        if text.startswith("/"):
            return self.command(text)
        if self.busy or (not text and not self.files):
            return
        if not self.key:
            return self.note("Add your API key first: /key sk-…", "error")
        if self.session is None:
            self.query_one("#log").remove_children()
            self.session = Session(self.workspace, self.llm(), ask=self.ask_from_worker, on_event=self.from_worker)
        else:
            self.session.llm = self.session.agent.llm = self.llm()
        files, self.files = self.files, []
        self.update_bars(self.session.cost)
        self.stop = threading.Event()
        self.busy, self.doing = True, "starting"
        threading.Thread(target=self.work, args=(text, files, self.stop), daemon=True).start()

    def command(self, text):
        name, _, arg = text.partition(" ")
        arg = arg.strip()
        if name == "/add":
            # Windows paths use \ which posix splitting would treat as escapes
            for p in shlex.split(arg, posix=os.name != "nt"):
                self.attach(p.strip('"'))
        elif name == "/workspace" and arg and not self.busy:
            self.workspace = str(Path(arg).expanduser().resolve())
            self.action_new_chat()
        elif name == "/model" and arg:
            self.model = arg
        elif name == "/provider" and arg in PROVIDERS:
            self.provider, self.model = arg, MODELS[arg][0]
        elif name == "/key" and arg:
            self.key = arg
            self.note("API key set for this run.")
        elif name == "/new":
            self.action_new_chat()
        else:
            self.note("Commands: /add <file>  /workspace <folder>  /model <name>  /provider "
                      f"{'|'.join(PROVIDERS)}  /key <api key>  /new")
        self.update_bars(self.session.cost if self.session else 0.0)

    # ---------- worker thread ----------

    def llm(self):
        return LLM(self.key, self.provider, self.model)

    def work(self, text, files, stop):
        try:
            self.session.send(text, files, stop=stop)
        except LLMError as e:
            self.call_from_thread(self.note, f"✗ {e}", "error")
        except Exception as e:  # keep the app alive and show what went wrong
            self.call_from_thread(self.note, f"✗ {type(e).__name__}: {e}", "error")
        self.call_from_thread(self.finished)

    def finished(self):
        self.busy = False
        self.refresh_chats()

    def from_worker(self, kind, text):
        if threading.current_thread() is threading.main_thread():  # e.g. the session's start event
            self.show(kind, text)
        else:
            self.call_from_thread(self.show, kind, text)

    def ask_from_worker(self, question):
        reply = queue.Queue()
        self.call_from_thread(self.push_screen, PermissionScreen(question), reply.put)
        return reply.get()


def main():
    AgentTUI().run()


if __name__ == "__main__":
    main()
