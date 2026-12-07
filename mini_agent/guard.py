"""Run python code with an audit hook that blocks risky actions.

usage: python guard.py <root> script.py [args]
       python guard.py <root> -m module [args]
       python guard.py <root> -c "code"

Blocks: writing/deleting outside <root>, starting programs, network connections.
This catches mistakes in generated code. It is not a security boundary on its own
(Python docs, PEP 578), which is why commands also run in an OS sandbox when possible.
"""
import os
import runpy
import sys

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
# events that change a path given as the first argument
PATH_EVENTS = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate", "os.utime",
               "shutil.rmtree", "os.chown"}
# events with (src, dst): both must be inside
TWO_PATH_EVENTS = {"os.rename", "os.symlink", "os.link", "shutil.copyfile", "shutil.move"}
BLOCKED = {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
           "os.startfile", "os.fork", "socket.connect", "socket.sendto"}


def make_hook(root):
    root = os.path.realpath(root)

    def inside(path):
        if isinstance(path, int) or path == os.devnull:  # open fd / null device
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
        elif event in BLOCKED:
            deny(f"{event} is not allowed")

    return hook


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    root, rest = argv[0], argv[1:]
    sys.addaudithook(make_hook(root))
    if rest[0] == "-m":
        sys.path[0] = os.getcwd()  # like "python -m": import from the working folder
        sys.argv = [rest[1]] + rest[2:]
        runpy.run_module(rest[1], run_name="__main__", alter_sys=True)
    elif rest[0] == "-c":
        sys.argv = ["-c"] + rest[2:]
        sys.path[0] = os.getcwd()
        exec(compile(rest[1], "<string>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = rest
        sys.path[0] = os.path.dirname(os.path.abspath(rest[0]))
        runpy.run_path(rest[0], run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
