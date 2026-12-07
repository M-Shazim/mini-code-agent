"""Desktop window: API key, input files, output folder, Run/Stop, live log and cost."""
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from mini_agent import sandbox
from mini_agent.llm import LLM, LLMError
from mini_agent.runner import run_job

MODELS = ["deepseek-v4-pro", "deepseek-flash"]
EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "space_fractions"
COLORS = {"tool": "#1f5fa8", "error": "#b00020", "output": "#555555", "end": "#1b7f3b",
          "summary": "#1b7f3b", "assistant": "#000000", "start": "#6a1b9a"}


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


class App:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()  # worker thread -> GUI thread
        self.stop = None
        self.worker = None
        root.title("Mini Code Agent")
        root.geometry("820x620")
        root.minsize(640, 480)

        self.key = tk.StringVar(value=os.environ.get("DEEPSEEK_API_KEY", ""))
        self.model = tk.StringVar(value=MODELS[0])
        self.doc = tk.StringVar(value=self._example("Architecture_Documentation.md"))
        self.view = tk.StringVar(value=self._example("Architecture_View.md"))
        self.out = tk.StringVar()
        self.status = tk.StringVar(value=f"Ready. Sandbox: {sandbox.mode()}")

        form = ttk.Frame(root, padding=10)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="DeepSeek API key").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(form, textvariable=self.key, show="•").grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Combobox(form, textvariable=self.model, values=MODELS, state="readonly", width=18) \
            .grid(row=0, column=2, sticky="ew")
        self._file_row(form, 1, "Architecture documentation", self.doc, self._pick_file)
        self._file_row(form, 2, "Architecture view", self.view, self._pick_file)
        self._file_row(form, 3, "Output folder", self.out, self._pick_folder)

        buttons = ttk.Frame(root, padding=(10, 0))
        buttons.pack(fill="x")
        self.run_btn = ttk.Button(buttons, text="Run", command=self.start)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(buttons, text="Stop", command=self.request_stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.open_btn = ttk.Button(buttons, text="Open output folder", command=self.open_output,
                                   state="disabled")
        self.open_btn.pack(side="left")

        self.log = ScrolledText(root, height=20, state="disabled", wrap="word", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=10, pady=8)
        for kind, color in COLORS.items():
            self.log.tag_configure(kind, foreground=color)
        ttk.Label(root, textvariable=self.status, padding=(10, 0, 10, 8)).pack(fill="x")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.poll)

    # ---- form helpers ----

    def _example(self, name):
        p = EXAMPLES / name
        return str(p) if p.is_file() else ""

    def _file_row(self, parent, row, label, var, pick):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", padx=6)
        ttk.Button(parent, text="Browse…", command=lambda: pick(var)).grid(row=row, column=2, sticky="ew")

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
        self.stop = threading.Event()
        llm = LLM(self.key.get().strip(), "deepseek", self.model.get())
        args = (self.doc.get(), self.view.get(), str(out), llm)
        self.worker = threading.Thread(target=self._work, args=args, daemon=True)
        self.worker.start()
        self.run_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.open_btn.config(state="normal")
        self.status.set(f"Running… model {self.model.get()}, sandbox: {sandbox.mode()}")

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
                    item[2].put(PermissionDialog(self.root, item[1]).answer)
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
        self._write(kind, f"[{kind}] {text}")
        if kind == "turn":
            # "3: in ... tokens, $0.0012 (total $0.0040)"
            total = text.rsplit("total ", 1)[-1].rstrip(")")
            self.status.set(f"Turn {text.split(':')[0]}   Cost {total} / $1.00   Sandbox: {sandbox.mode()}")

    def _finished(self, r):
        msg = f"{r['status']}: {r['turns']} turns, ${r['cost']:.4f}, {r.get('seconds', 0)}s"
        self._idle(msg)
        if r["status"] == "done":
            messagebox.showinfo("Finished", f"{msg}\n\nThe project is in:\n{self.out.get()}")

    def _idle(self, status):
        self.status.set(status)
        self.run_btn.config(state="normal")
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

    # ---- log ----

    def _write(self, kind, text):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n", kind)
        self.log.see("end")
        self.log.config(state="disabled")

    def _clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")


class PermissionDialog:
    """Modal question with three answers: once / for this run / deny."""

    def __init__(self, parent, question):
        self.answer = "deny"
        win = tk.Toplevel(parent)
        win.title("Permission needed")
        win.transient(parent)
        win.resizable(False, False)
        ttk.Label(win, text=question, padding=14, wraplength=460, justify="left").pack()
        row = ttk.Frame(win, padding=(14, 0, 14, 14))
        row.pack()
        for text, value in (("Allow once", "once"), ("Allow for this run", "run"), ("Deny", "deny")):
            ttk.Button(row, text=text, command=lambda v=value: self._choose(win, v)).pack(side="left", padx=4)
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
