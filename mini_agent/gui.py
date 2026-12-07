"""Desktop window: API key, input files, output folder, Run/Stop, live activity and cost."""
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from mini_agent import sandbox
from mini_agent.agent import COST_LIMIT
from mini_agent.llm import LLM, LLMError
from mini_agent.runner import run_job

MODELS = ["deepseek-v4-pro", "deepseek-flash"]
EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "space_fractions"

# colours
BG, PANEL, FIELD, BORDER = "#0f1115", "#171a21", "#1f232c", "#2a2f3a"
TEXT, MUTED, ACCENT, ACCENT_HOVER = "#e6e8ee", "#8b93a7", "#4f8cff", "#6a9eff"
GREEN, RED, AMBER, PURPLE = "#3ecf8e", "#ff5c6c", "#f5b041", "#b48cff"

# how each event kind looks in the activity feed
FEED = {
    "start": ("▶", PURPLE), "turn": ("●", MUTED), "assistant": ("💬", TEXT), "tool": ("⚙", ACCENT),
    "output": ("›", MUTED), "error": ("✗", RED), "end": ("■", GREEN), "summary": ("✓", GREEN),
}
TESTS = re.compile(r"(\d+) (passed|failed|error)")


def check_inputs(key, doc, view, out):
    """Returns a list of problems; empty means ready to run."""
    problems = []
    if not key.strip():
        problems.append("Enter your DeepSeek API key.")
    for label, path in (("architecture documentation", doc), ("architecture view", view)):
        if not path or not Path(path).is_file():
            problems.append(f"Choose the {label} file.")
    if not out:
        problems.append("Choose an output folder.")
    return problems


def pick_font(*names):
    available = set(font.families())
    return next((n for n in names if n in available), "TkDefaultFont")


def setup_style(root):
    ui = pick_font("Segoe UI", "Inter", "Cantarell", "Ubuntu", "DejaVu Sans")
    mono = pick_font("Cascadia Mono", "Consolas", "Fira Code", "DejaVu Sans Mono")
    fonts = {"ui": (ui, 10), "small": (ui, 9), "title": (ui, 16, "bold"), "h": (ui, 10, "bold"),
             "big": (ui, 15, "bold"), "mono": (mono, 10)}
    root.configure(bg=BG)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=TEXT, font=fonts["ui"], bordercolor=BORDER,
                lightcolor=BORDER, darkcolor=BORDER, troughcolor=FIELD, focuscolor=ACCENT)
    s.configure("TFrame", background=BG)
    s.configure("Card.TFrame", background=PANEL)
    s.configure("TLabel", background=BG, foreground=TEXT)
    s.configure("Card.TLabel", background=PANEL, foreground=TEXT)
    s.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=fonts["small"])
    s.configure("Head.TLabel", background=PANEL, foreground=MUTED, font=fonts["h"])
    s.configure("Title.TLabel", background=BG, foreground=TEXT, font=fonts["title"])
    s.configure("Sub.TLabel", background=BG, foreground=MUTED, font=fonts["small"])
    s.configure("Stat.TLabel", background=PANEL, foreground=TEXT, font=fonts["big"])
    s.configure("Footer.TLabel", background=BG, foreground=MUTED, font=fonts["small"])
    for name, color in (("Green", GREEN), ("Amber", AMBER), ("Purple", PURPLE)):
        s.configure(f"{name}.Badge.TLabel", background=FIELD, foreground=color, font=fonts["small"], padding=(8, 3))

    s.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT, padding=6)
    s.map("TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
    s.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                arrowcolor=MUTED, padding=5)
    s.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
          selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)])

    s.configure("TButton", background=FIELD, foreground=TEXT, padding=(10, 6), borderwidth=0)
    s.map("TButton", background=[("disabled", PANEL), ("active", BORDER)],
          foreground=[("disabled", "#555c6b")])
    s.configure("Accent.TButton", background=ACCENT, foreground="white", font=fonts["h"], padding=(10, 9))
    s.map("Accent.TButton", background=[("disabled", BORDER), ("active", ACCENT_HOVER)],
          foreground=[("disabled", MUTED)])
    s.configure("Danger.TButton", foreground=RED)
    s.configure("TCheckbutton", background=PANEL, foreground=MUTED, font=fonts["small"])
    s.map("TCheckbutton", background=[("active", PANEL)], indicatorcolor=[("selected", ACCENT)])

    s.configure("Vertical.TScrollbar", background=BORDER, troughcolor=FIELD, arrowcolor=MUTED,
                bordercolor=FIELD, lightcolor=BORDER, darkcolor=BORDER)
    s.map("Vertical.TScrollbar", background=[("active", MUTED)])
    for name, color in (("Ok", GREEN), ("Warn", AMBER), ("Bad", RED)):
        s.configure(f"{name}.Horizontal.TProgressbar", background=color, troughcolor=FIELD, thickness=8)
    return fonts


class App:
    def __init__(self, root):
        self.root = root
        self.fonts = setup_style(root)
        self.events = queue.Queue()  # worker thread -> GUI thread
        self.stop = None
        self.worker = None
        self.started = None
        root.title("Mini Code Agent")
        root.geometry("1100x700")
        root.minsize(900, 560)

        self.key = tk.StringVar(value=os.environ.get("DEEPSEEK_API_KEY", ""))
        self.model = tk.StringVar(value=MODELS[0])
        self.doc = tk.StringVar(value=self._example("Architecture_Documentation.md"))
        self.view = tk.StringVar(value=self._example("Architecture_View.md"))
        self.out = tk.StringVar()
        self.status = tk.StringVar(value="Ready")
        self.cost_text = tk.StringVar(value=f"$0.0000 / ${COST_LIMIT:.2f}")
        self.stats = {name: tk.StringVar(value="–") for name in ("turns", "tools", "tests", "time")}

        self._header()
        body = ttk.Frame(root, padding=(16, 0, 16, 0))
        body.pack(fill="both", expand=True)
        self._sidebar(body)
        self._feed(body)
        ttk.Label(root, textvariable=self.status, style="Footer.TLabel", padding=(18, 6)).pack(fill="x")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.poll)

    # ---- layout ----

    def _header(self):
        bar = ttk.Frame(self.root, padding=(18, 14, 18, 12))
        bar.pack(fill="x")
        left = ttk.Frame(bar)
        left.pack(side="left")
        ttk.Label(left, text="Mini Code Agent", style="Title.TLabel").pack(anchor="w")
        ttk.Label(left, text="Architecture docs  →  a working desktop project, built by DeepSeek",
                  style="Sub.TLabel").pack(anchor="w")
        mode = sandbox.mode()
        on = mode in ("bubblewrap", "windows-low-integrity")
        ttk.Label(bar, text=f"{'🛡' if on else '⚠'} sandbox: {mode}",
                  style=("Green" if on else "Amber") + ".Badge.TLabel").pack(side="right", padx=(6, 0))
        ttk.Label(bar, text="guard: on", style="Green.Badge.TLabel").pack(side="right", padx=(6, 0))
        ttk.Label(bar, textvariable=self.model, style="Purple.Badge.TLabel").pack(side="right")

    def _sidebar(self, parent):
        side = ttk.Frame(parent, style="Card.TFrame", padding=16, width=360)
        side.pack(side="left", fill="y", padx=(0, 12), pady=(0, 4))
        side.pack_propagate(False)

        ttk.Label(side, text="DEEPSEEK", style="Head.TLabel").pack(anchor="w")
        self.key_entry = ttk.Entry(side, textvariable=self.key, show="•")
        self.key_entry.pack(fill="x", pady=(6, 4))
        row = ttk.Frame(side, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 14))
        self.show_key = tk.BooleanVar()
        ttk.Checkbutton(row, text="show key", variable=self.show_key,
                        command=lambda: self.key_entry.config(show="" if self.show_key.get() else "•")
                        ).pack(side="left")
        ttk.Combobox(row, textvariable=self.model, values=MODELS, state="readonly", width=16).pack(side="right")

        ttk.Label(side, text="INPUT", style="Head.TLabel").pack(anchor="w")
        self._path_row(side, "Architecture documentation", self.doc, self._pick_file)
        self._path_row(side, "Architecture view", self.view, self._pick_file)
        ttk.Label(side, text="OUTPUT", style="Head.TLabel").pack(anchor="w", pady=(10, 0))
        self._path_row(side, "Project folder", self.out, self._pick_folder)

        self.run_btn = ttk.Button(side, text="▶  Run agent", style="Accent.TButton", command=self.start)
        self.run_btn.pack(fill="x", pady=(14, 6))
        row = ttk.Frame(side, style="Card.TFrame")
        row.pack(fill="x")
        self.stop_btn = ttk.Button(row, text="■  Stop", style="Danger.TButton",
                                   command=self.request_stop, state="disabled")
        self.stop_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.open_btn = ttk.Button(row, text="📂  Open folder", command=self.open_output, state="disabled")
        self.open_btn.pack(side="left", fill="x", expand=True, padx=(3, 0))

        # budget meter
        ttk.Label(side, text="BUDGET", style="Head.TLabel").pack(anchor="w", pady=(14, 4))
        self.meter = ttk.Progressbar(side, maximum=COST_LIMIT, style="Ok.Horizontal.TProgressbar")
        self.meter.pack(fill="x")
        ttk.Label(side, textvariable=self.cost_text, style="Muted.TLabel").pack(anchor="e", pady=(3, 10))

        grid = ttk.Frame(side, style="Card.TFrame")
        grid.pack(fill="x")
        for i, (name, label) in enumerate((("turns", "Turns"), ("tools", "Tool calls"),
                                           ("tests", "Tests"), ("time", "Time"))):
            cell = ttk.Frame(grid, style="Card.TFrame")
            cell.grid(row=0, column=i, sticky="w")
            grid.columnconfigure(i, weight=1)
            ttk.Label(cell, textvariable=self.stats[name], style="Stat.TLabel").pack(anchor="w")
            ttk.Label(cell, text=label, style="Muted.TLabel").pack(anchor="w")

    def _path_row(self, parent, label, var, pick):
        ttk.Label(parent, text=label, style="Muted.TLabel").pack(anchor="w", pady=(6, 2))
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x")
        entry = ttk.Entry(row, textvariable=var)
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="…", width=3, command=lambda: pick(var)).pack(side="left", padx=(4, 0))
        # long paths: show the end (the file name), not the start
        var.trace_add("write", lambda *a: entry.after_idle(entry.xview_moveto, 1))
        entry.bind("<Configure>", lambda e: entry.xview_moveto(1))

    def _feed(self, parent):
        card = ttk.Frame(parent, style="Card.TFrame", padding=(14, 12))
        card.pack(side="left", fill="both", expand=True, pady=(0, 4))
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="ACTIVITY", style="Head.TLabel").pack(side="left")
        ttk.Button(top, text="Clear", command=self._clear_log).pack(side="right")

        holder = tk.Frame(card, bg=FIELD, highlightthickness=1, highlightbackground=BORDER,
                          highlightcolor=BORDER)
        holder.pack(fill="both", expand=True, pady=(8, 0))
        self.log = tk.Text(holder, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", wrap="word",
                           font=self.fonts["mono"], padx=12, pady=10, state="disabled", highlightthickness=0,
                           selectbackground=ACCENT, spacing1=2, spacing3=2)
        scroll = ttk.Scrollbar(holder, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("time", foreground="#59607a")
        for kind, (_, color) in FEED.items():
            self.log.tag_configure(kind, foreground=color)
        self.log.tag_configure("pass", foreground=GREEN)
        self.log.tag_configure("fail", foreground=AMBER)
        self._write("start", "Pick the inputs and an output folder, then press Run.")

    # ---- form helpers ----

    def _example(self, name):
        p = EXAMPLES / name
        return str(p) if p.is_file() else ""

    def _pick_file(self, var):
        path = filedialog.askopenfilename(filetypes=[("Markdown", "*.md"), ("All files", "*.*")])
        if path:
            var.set(path)

    def _pick_folder(self, var):
        path = filedialog.askdirectory()
        if path:
            var.set(path)

    # ---- running ----

    def start(self):
        problems = check_inputs(self.key.get(), self.doc.get(), self.view.get(), self.out.get())
        if problems:
            messagebox.showwarning("Missing input", "\n".join(problems))
            return
        out = Path(self.out.get())
        if out.is_dir() and any(out.iterdir()) and not messagebox.askyesno(
                "Folder not empty", f"{out}\nis not empty. Files with the same names will be overwritten. Continue?"):
            return

        self._clear_log()
        self._reset_stats()
        self.stop = threading.Event()
        llm = LLM(self.key.get().strip(), "deepseek", self.model.get())
        args = (self.doc.get(), self.view.get(), str(out), llm)
        self.worker = threading.Thread(target=self._work, args=args, daemon=True)
        self.worker.start()
        self.started = time.time()
        self._tick()
        self.run_btn.config(state="disabled", text="Running…")
        self.stop_btn.config(state="normal")
        self.open_btn.config(state="normal")
        self.status.set(f"Running with {self.model.get()}")

    def _work(self, doc, view, out, llm):
        """Runs in the worker thread. Talks to the GUI only through self.events."""
        try:
            result = run_job(doc, view, out, llm, ask=self._ask_from_worker,
                             on_event=lambda k, t: self.events.put(("event", k, t)), stop=self.stop)
            self.events.put(("done", result))
        except LLMError as e:
            self.events.put(("failed", str(e)))
        except Exception as e:  # keep the window alive and show what went wrong
            self.events.put(("failed", f"{type(e).__name__}: {e}"))

    def _ask_from_worker(self, question):
        reply = queue.Queue()
        self.events.put(("ask", question, reply))
        return reply.get()  # wait until the user clicks a button

    def poll(self):
        """GUI thread: show events coming from the worker."""
        try:
            while True:
                item = self.events.get_nowait()
                if item[0] == "event":
                    self._handle_event(item[1], item[2])
                elif item[0] == "ask":
                    item[2].put(PermissionDialog(self.root, item[1], self.fonts).answer)
                elif item[0] == "done":
                    self._finished(item[1])
                elif item[0] == "failed":
                    self._write("error", f"Failed: {item[1]}")
                    self._idle(f"Failed: {item[1][:120]}")
                    messagebox.showerror("Run failed", item[1])
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def _handle_event(self, kind, text):
        self._write(kind, text)
        if kind == "turn":
            # "3: in ... tokens, $0.0012 (total $0.0040)"
            total = float(text.rsplit("total $", 1)[-1].rstrip(")"))
            self.stats["turns"].set(text.split(":")[0])
            self._set_cost(total)
            self.status.set(f"Turn {text.split(':')[0]}   Cost ${total:.4f} / ${COST_LIMIT:.2f}")
        elif kind == "tool":
            n = self.stats["tools"].get()
            self.stats["tools"].set(str(int(n) + 1 if n.isdigit() else 1))
        elif kind == "output":
            found = dict((w, n) for n, w in TESTS.findall(text))
            if found:
                failed = int(found.get("failed", 0)) + int(found.get("error", 0))
                self.stats["tests"].set(f"{found.get('passed', 0)}✓ {failed}✗" if failed else f"{found['passed']}✓")

    def _set_cost(self, total):
        self.meter["value"] = min(total, COST_LIMIT)
        ratio = total / COST_LIMIT
        self.meter.configure(style=("Ok" if ratio < 0.6 else "Warn" if ratio < 0.85 else "Bad")
                             + ".Horizontal.TProgressbar")
        self.cost_text.set(f"${total:.4f} / ${COST_LIMIT:.2f}")

    def _tick(self):
        if self.started is None:
            return
        secs = int(time.time() - self.started)
        self.stats["time"].set(f"{secs // 60}:{secs % 60:02d}")
        self.root.after(1000, self._tick)

    def _reset_stats(self):
        for var in self.stats.values():
            var.set("0")
        self.stats["tests"].set("–")
        self._set_cost(0.0)

    def _finished(self, r):
        msg = f"{r['status']}: {r['turns']} turns, ${r['cost']:.4f}, {r.get('seconds', 0)}s"
        self._idle(msg)
        if r["status"] == "done":
            messagebox.showinfo("Finished", f"{msg}\n\nThe project is in:\n{self.out.get()}")

    def _idle(self, status):
        self.started = None
        self.status.set(status)
        self.run_btn.config(state="normal", text="▶  Run agent")
        self.stop_btn.config(state="disabled")

    def request_stop(self):
        if self.stop:
            self.stop.set()
            self.status.set("Stopping after the current step…")

    def open_output(self):
        path = self.out.get()
        if not Path(path).is_dir():
            return
        if sys.platform == "win32":
            os.startfile(path)
        else:
            subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", path])

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Quit", "The agent is still running. Stop it and quit?"):
                return
            self.stop.set()
        self.root.destroy()

    # ---- activity feed ----

    def _write(self, kind, text):
        icon = FEED.get(kind, ("·", TEXT))[0]
        self.log.config(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S "), "time")
        tag = kind
        if kind == "output":
            tag = "fail" if re.search(r"\d+ (failed|error)", text) else "pass" if " passed" in text else kind
        self.log.insert("end", f"{icon} {text}\n", tag)
        self.log.see("end")
        self.log.config(state="disabled")

    def _clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")


class PermissionDialog:
    """Modal question with three answers: once / for this run / deny."""

    def __init__(self, parent, question, fonts):
        self.answer = "deny"
        win = tk.Toplevel(parent, bg=PANEL, padx=20, pady=18)
        win.title("Permission needed")
        win.transient(parent)
        win.resizable(False, False)
        ttk.Label(win, text="🔐  Permission needed", style="Card.TLabel", font=fonts["h"]).pack(anchor="w")
        ttk.Label(win, text=question, style="Card.TLabel", wraplength=460, justify="left",
                  font=fonts["mono"]).pack(anchor="w", pady=(8, 14))
        row = ttk.Frame(win, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Deny", style="Danger.TButton",
                   command=lambda: self._choose(win, "deny")).pack(side="right")
        ttk.Button(row, text="Allow once", command=lambda: self._choose(win, "once")).pack(side="right", padx=6)
        ttk.Button(row, text="Allow for this run", style="Accent.TButton",
                   command=lambda: self._choose(win, "run")).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", lambda: self._choose(win, "deny"))
        win.grab_set()
        parent.wait_window(win)

    def _choose(self, win, value):
        self.answer = value
        win.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
