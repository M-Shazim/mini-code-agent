"""Install an audit hook (and optionally the GUI probe) in every Python program the agent runs.

Every python started from run_command gets it: through sitecustomize.py when we run from source, or
through the app's own "--python" mode in the frozen .exe (which has Python inside).

The hook blocks writing/deleting outside the workspace, network connections and starting programs other
than Python itself (a test may run the CLI it tests; that Python gets the guard too).
This catches mistakes in generated code. It is not a security boundary on its own
(Python docs, PEP 578), which is why commands also run in an OS sandbox when possible.

usage: python guard.py <root> script.py [args] | -m module [args] | -c "code"
"""
import json
import os
import runpy
import sys

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
# events that change a path given as the first argument
PATH_EVENTS = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate", "os.utime",
               "shutil.rmtree", "os.chown"}
# events with (src, dst): both must be inside
TWO_PATH_EVENTS = {"os.rename", "os.symlink", "os.link", "shutil.copyfile", "shutil.move"}
BLOCKED = {"socket.connect", "socket.sendto", "os.system", "os.exec", "os.spawn", "os.startfile"}
PYTHON_NAMES = {"python", "python3", "py", "pytest", "miniagentpython"}
NULL_DEVICES = {os.devnull.lower(), "/dev/null", "nul", "nul:", "\\\\.\\nul", "\\\\?\\nul"}
# python options without / with a value; accepted and ignored in --python mode
FLAGS = {"-u", "-B", "-q", "-s", "-S", "-E", "-I", "-O", "-OO", "-b", "-d", "-v", "-x"}
FLAGS_WITH_VALUE = {"-W", "-X"}
PROBE_WAIT_MS = 1500  # time for the window to settle before it is described
PROBE_LINES = 150
# widgets a user reads or clicks: shown without text or image they are usually leftovers (unused slots)
LABELLED = {"Button", "TButton", "Radiobutton", "TRadiobutton", "Checkbutton", "TCheckbutton",
            "Menubutton", "TMenubutton"}


def make_hook(root):
    root = os.path.realpath(root)

    def inside(path):
        if isinstance(path, int):  # an already open file descriptor
            return True
        if os.fsdecode(path).lower() in NULL_DEVICES:  # writing to it changes nothing
            return True
        p = os.path.realpath(os.fsdecode(path))
        return p == root or p.startswith(root + os.sep)

    def deny(what):
        raise PermissionError(f"blocked by agent guard: {what}")

    def hook(event, args):
        if event == "open":
            path, mode, flags = args
            writing = (mode and any(c in mode for c in "wax+")) or (flags & WRITE_FLAGS)
            if writing and path is not None and not inside(path):
                deny(f"writing outside the output folder: {path}")
        elif event in PATH_EVENTS:
            if args and not inside(args[0]):
                deny(f"{event} outside the output folder: {args[0]}")
        elif event in TWO_PATH_EVENTS:
            for p in args[:2]:
                if p is not None and not inside(p):
                    deny(f"{event} outside the output folder: {p}")
        elif event in ("subprocess.Popen", "os.posix_spawn"):
            if not is_python(args[0] if event == "os.posix_spawn" else (args[0] or args[1])):
                deny(f"starting other programs is not allowed, only python: {args[:2]}")
        elif event in BLOCKED:
            deny(f"{event} is not allowed")

    return hook


def is_python(program):
    """program: an argument list (first item is the program) or a command line string (Windows)."""
    if isinstance(program, (list, tuple)):
        path = os.fsdecode(program[0]) if program else ""
    else:
        path = os.fsdecode(program).strip()
        if path.startswith('"'):  # the program is quoted when its path has spaces
            path = path[1:].split('"', 1)[0]
        elif not os.path.exists(path):
            path = path.split(" ", 1)[0]
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()  # either slash, whatever OS checks it
    for ending in (".exe", ".cmd"):
        name = name.removesuffix(ending)
    return name in PYTHON_NAMES or os.path.realpath(path) == os.path.realpath(sys.executable)


def install(root):
    if sys.platform == "win32":
        children_get_current_std_fds()
    sys.addaudithook(make_hook(root))
    if os.environ.get("MINI_AGENT_GUI_PROBE"):
        install_gui_probe(json.loads(os.environ["MINI_AGENT_GUI_PROBE"]))


def children_get_current_std_fds():
    """Windows: a child started with stdin/stdout/stderr left as None gets the process's standard
    handles, which go stale once fd 0-2 are redirected with dup2 (pytest does this to capture output),
    so subprocess fails with "WinError 6 The handle is invalid". Pass the current fds instead, which
    is what happens on Linux anyway."""
    import subprocess
    original = subprocess.Popen.__init__

    def init(self, *args, **kwargs):
        if len(args) <= 3:  # stdin/stdout/stderr were not given by position
            for fd, name in enumerate(("stdin", "stdout", "stderr")):
                if kwargs.get(name) is None and _fd_open(fd):
                    kwargs[name] = fd
        original(self, *args, **kwargs)

    subprocess.Popen.__init__ = init


def _fd_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


# ---------------- GUI probe: let the agent see what a tkinter window really shows ----------------

def _text_of(w):
    parts = []
    for option in ("text", "title"):
        try:
            value = str(w.cget(option))
        except Exception:  # widget has no such option
            continue
        if value:
            parts.append(value)
    if hasattr(w, "get") and w.winfo_class() in ("Entry", "TEntry", "Spinbox", "TCombobox"):
        parts.append(f"value={w.get()!r}")
    if w.winfo_class() == "Listbox":
        parts.append(f"items={list(w.get(0, 'end'))[:10]}")
    if w.winfo_class() == "Canvas":
        texts = [w.itemcget(i, "text") for i in w.find_all() if w.type(i) == "text"]
        parts.append(f"{len(w.find_all())} items" + (f", texts={texts[:15]}" if texts else ""))
    return " | ".join(" ".join(p.split()) for p in parts)


def describe(root):
    """One line per visible widget: indent, class, text, position and size."""
    lines, cut_off, empty = [], [], []

    def walk(w, depth):
        if not w.winfo_ismapped():
            # placed by pack/grid inside a visible parent but not shown: the window has no room left for it
            if w.winfo_manager() and w.master is not None and w.master.winfo_ismapped():
                text = _text_of(w) or " ".join(_text_of(c) for c in w.winfo_children() if _text_of(c))
                cut_off.append(f"{w.winfo_class()}{' ' + repr(text[:80]) if text else ''}")
            return  # hidden (never placed, pack_forget, withdrawn): the user does not see it or its children
        title = f" title={w.title()!r}" if hasattr(w, "title") and w.winfo_toplevel() is w else ""
        text = _text_of(w)
        blank = w.winfo_class() in LABELLED and not text and not _has_image(w)
        place = f"at {w.winfo_x()},{w.winfo_y()} size {w.winfo_width()}x{w.winfo_height()}"
        if blank:
            empty.append(f"{w.winfo_class()} {place}")
        lines.append(f"{'  ' * depth}{w.winfo_class()}{title}{' ' + repr(text) if text else ''}"
                     f"{' EMPTY' if blank else ''}{' DISABLED' if _disabled(w) else ''} {place}")
        for child in _uncovered(w):
            walk(child, depth + 1)

    walk(root, 0)
    if len(lines) > PROBE_LINES:
        lines = lines[:PROBE_LINES] + [f"... {len(lines) - PROBE_LINES} more widgets"]
    if cut_off:
        lines.append(f"NOT SHOWN, no room in the {root.winfo_width()}x{root.winfo_height()} window "
                     f"(packed/gridded but cut off): " + "; ".join(cut_off[:10]))
    if empty:
        lines.append(f"EMPTY, shown with no text or image (leftovers the user can see and click?): "
                     + "; ".join(empty[:10]))
    return "\n".join(lines) or "(nothing visible: the main window is hidden or empty)"


def _disabled(w):
    try:
        return str(w.cget("state")) == "disabled" or w.instate(["disabled"])
    except Exception:  # no state option, or not a ttk widget
        return False


def _has_image(w):
    try:
        return bool(str(w.cget("image")))
    except Exception:  # widget has no image option
        return False


def _uncovered(w):
    """Children that are not hidden under a sibling. Screens are often stacked in one place and the
    current one raised (tkraise): all are mapped, but only the top one is seen. Tk lists siblings
    lowest first, so a child is covered when a later sibling's area contains all of its own."""
    kids = list(w.winfo_children())
    boxes = []
    for k in kids:
        try:
            top = k.winfo_toplevel() is k  # separate windows do not cover anything
            boxes.append(None if top or not k.winfo_ismapped() else
                         (k.winfo_x(), k.winfo_y(), k.winfo_x() + k.winfo_width(), k.winfo_y() + k.winfo_height()))
        except Exception:
            boxes.append(None)

    def covers(big, small):
        return big[0] <= small[0] and big[1] <= small[1] and big[2] >= small[2] and big[3] >= small[3]

    return [k for i, k in enumerate(kids)
            if boxes[i] is None or not any(b and covers(b, boxes[i]) for b in boxes[i + 1:])]


def _find(w, text):
    if w.winfo_ismapped():
        try:
            if " ".join(str(w.cget("text")).split()).lower() == text.lower():
                return w
        except Exception:
            pass
        for child in _uncovered(w):
            found = _find(child, text)
            if found is not None:
                return found
    return None


def install_gui_probe(options):
    """Describe the window shortly after mainloop starts, click the named buttons one by one, then close."""
    import tkinter

    clicks = list(options.get("clicks") or [])
    original = tkinter.Misc.mainloop
    state = {"screen": 1, "last": None}

    def step(root):
        after = f" after clicking {state['last']!r}" if state["last"] else ""
        print(f"\n[gui probe] screen {state['screen']}{after}:\n{describe(root)}", flush=True)
        if not clicks:
            print("[gui probe] done, closing the window", flush=True)
            root.destroy()
            return
        target = clicks.pop(0)
        widget = _find(root, target)
        if widget is None:
            print(f"[gui probe] no visible widget with the text {target!r}; stopping", flush=True)
            root.destroy()
            return
        state["screen"] += 1
        state["last"] = target
        if hasattr(widget, "invoke"):
            widget.invoke()
        else:
            widget.event_generate("<Button-1>", x=2, y=2)
            widget.event_generate("<ButtonRelease-1>", x=2, y=2)
        root.after(PROBE_WAIT_MS // 2, step, root)

    def mainloop(self, n=0):
        if not state.get("started"):
            state["started"] = True
            root = self._root()
            root.after(PROBE_WAIT_MS, step, root)
        return original(self, n)

    tkinter.Misc.mainloop = mainloop
    tkinter.mainloop = lambda n=0: mainloop(tkinter._get_default_root("run the main loop"), n)


# ---------------- run like the python command line ----------------

def run(args):
    """[options] script.py args | -m module args | -c code args"""
    while args and (args[0] in FLAGS or args[0][:2] in FLAGS_WITH_VALUE):
        args = args[2:] if args[0] in FLAGS_WITH_VALUE else args[1:]
    if not args:
        print("no script given (the interactive prompt is not available)", file=sys.stderr)
        return 2
    if args[0] == "-m":
        sys.path[0:0] = [os.getcwd()]  # like "python -m": import from the working folder
        sys.argv = [args[1]] + args[2:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    elif args[0] == "-c":
        sys.argv = ["-c"] + args[2:]
        sys.path[0:0] = [os.getcwd()]
        exec(compile(args[1], "<string>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = args
        sys.path[0:0] = [os.path.dirname(os.path.abspath(args[0]))]
        runpy.run_path(args[0], run_name="__main__")
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    install(argv[0])
    return run(argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
