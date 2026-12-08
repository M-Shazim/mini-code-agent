"""Run a command inside an OS-level sandbox when the system supports it.

Linux:   bubblewrap. The whole system is read-only, only the output folder is
         writable, and there is no network.
Windows: the command runs as a Low integrity process. Windows itself blocks writes
         to anything not marked Low; only the output folder is marked Low.
         A Job object kills leftover processes and caps memory.
Else:    no OS sandbox (the Python guard still runs).
"""
import os
import shutil
import subprocess
import sys
import threading

MEMORY_LIMIT = 1024 * 1024 * 1024  # 1 GB per process (Windows job)
_mode = None


class SandboxError(Exception):
    pass


def mode():
    """Which sandbox is used on this machine: 'bubblewrap', 'windows-low-integrity' or 'off'."""
    global _mode
    if _mode is None:
        if sys.platform == "win32":
            _mode = "windows-low-integrity"
        elif shutil.which("bwrap") and _bwrap_works():
            _mode = "bubblewrap"
        else:
            _mode = "off"
    return _mode


def run(args, cwd, timeout, env):
    """Run args (a list, or on Windows a command line string) in the sandbox. Returns (exit_code, output). Raises subprocess.TimeoutExpired."""
    global _mode
    cwd = os.path.realpath(cwd)
    if mode() == "bubblewrap":
        return _plain(_bwrap_args(cwd) + list(args), cwd, timeout, env)
    if mode() == "windows-low-integrity":
        try:
            return _windows_low(args, cwd, timeout, env)
        except SandboxError as e:
            # setup failed before the command started: say so and carry on without it
            _mode = f"off ({e})"
    return _plain(args, cwd, timeout, env)


def _plain(args, cwd, timeout, env):
    # own process group, so a timeout also stops what the command started (a shell's GUI app, a server)
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
             else {"start_new_session": True})
    with subprocess.Popen(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", **group) as p:
        try:
            output, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(p)
            output, _ = p.communicate()
            raise subprocess.TimeoutExpired(args, timeout, output=output)
    return p.returncode, output


def _kill_tree(p):
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        import signal
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


# ---------------- Linux: bubblewrap ----------------

def _bwrap_args(root):
    args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
    if os.environ.get("DISPLAY") and os.path.isdir("/tmp/.X11-unix"):
        # let GUI programs open windows so the agent can check they start; files and network stay blocked
        args += ["--ro-bind", "/tmp/.X11-unix", "/tmp/.X11-unix"]
    return args + ["--bind", root, root, "--unshare-all", "--die-with-parent", "--new-session", "--chdir", root, "--"]


def _bwrap_works():
    # bwrap can be installed but blocked (e.g. nested sandboxes), so try it once
    try:
        return subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-all", "--", "true"],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------------- Windows: Low integrity + Job object ----------------

def mark_low(folder):
    """Let Low integrity processes write in this folder (and everything created in it)."""
    if sys.platform == "win32":
        r = subprocess.run(["icacls", folder, "/setintegritylevel", "(OI)(CI)low"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise SandboxError(f"icacls failed: {r.stdout}{r.stderr}".strip())


def _windows_low(args, cwd, timeout, env):
    import ctypes
    import msvcrt
    from ctypes import wintypes as W

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    a32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", W.DWORD)]

    class STARTUPINFO(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR),
                    ("lpTitle", W.LPWSTR), ("dwX", W.DWORD), ("dwY", W.DWORD),
                    ("dwXSize", W.DWORD), ("dwYSize", W.DWORD), ("dwXCountChars", W.DWORD),
                    ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD), ("dwFlags", W.DWORD),
                    ("wShowWindow", W.WORD), ("cbReserved2", W.WORD), ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE),
                    ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

    class BASIC_LIMITS(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]

    class EXTENDED_LIMITS(ctypes.Structure):
        _fields_ = [("Basic", BASIC_LIMITS), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    # every handle and pointer is 64-bit: without these declarations ctypes passes them as 32-bit int
    P, H, D, B = ctypes.c_void_p, W.HANDLE, W.DWORD, W.BOOL
    for dll, name, restype, argtypes in [
        (k32, "GetCurrentProcess", H, []),
        (k32, "CreateJobObjectW", H, [P, W.LPCWSTR]),
        (k32, "SetInformationJobObject", B, [H, ctypes.c_int, P, D]),
        (k32, "AssignProcessToJobObject", B, [H, H]),
        (k32, "TerminateJobObject", B, [H, W.UINT]),
        (k32, "ResumeThread", D, [H]),
        (k32, "WaitForSingleObject", D, [H, D]),
        (k32, "GetExitCodeProcess", B, [H, ctypes.POINTER(D)]),
        (k32, "CloseHandle", B, [H]),
        (k32, "LocalFree", P, [P]),
        (a32, "OpenProcessToken", B, [H, D, ctypes.POINTER(H)]),
        (a32, "DuplicateTokenEx", B, [H, D, P, ctypes.c_int, ctypes.c_int, ctypes.POINTER(H)]),
        (a32, "ConvertStringSidToSidW", B, [W.LPCWSTR, ctypes.POINTER(P)]),
        (a32, "GetLengthSid", D, [P]),
        (a32, "SetTokenInformation", B, [H, ctypes.c_int, P, D]),
        (a32, "CreateProcessAsUserW", B, [H, W.LPCWSTR, W.LPWSTR, P, P, B, D, P, W.LPCWSTR,
                                          ctypes.POINTER(STARTUPINFO), ctypes.POINTER(PROCESS_INFORMATION)]),
    ]:
        getattr(dll, name).restype = restype
        getattr(dll, name).argtypes = argtypes

    mark_low(cwd)  # cheap, and keeps files created since the last run writable

    def check(ok, what):
        if not ok:
            raise SandboxError(f"{what} failed (error {ctypes.get_last_error()})")

    # 1. copy our own token and lower it to Low integrity (S-1-16-4096)
    token, low_token, sid = W.HANDLE(), W.HANDLE(), ctypes.c_void_p()
    check(a32.OpenProcessToken(k32.GetCurrentProcess(), 0x0001 | 0x0002 | 0x0008 | 0x0080,
                               ctypes.byref(token)), "OpenProcessToken")
    check(a32.DuplicateTokenEx(token, 0x02000000, None, 2, 1, ctypes.byref(low_token)), "DuplicateTokenEx")
    check(a32.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)), "ConvertStringSidToSid")
    label = SID_AND_ATTRIBUTES(sid, 0x20)  # SE_GROUP_INTEGRITY
    check(a32.SetTokenInformation(low_token, 25, ctypes.byref(label),  # 25 = TokenIntegrityLevel
                                  ctypes.sizeof(label) + a32.GetLengthSid(sid)), "SetTokenInformation")

    # 2. job object: everything the command starts (the shell runs other programs) is killed when we close
    # it, and each process gets a memory cap. Children inherit the Low integrity level.
    job = k32.CreateJobObjectW(None, None)
    check(job, "CreateJobObject")
    limits = EXTENDED_LIMITS()
    limits.Basic.LimitFlags = 0x2000 | 0x0100  # kill on close | memory
    limits.ProcessMemoryLimit = MEMORY_LIMIT
    check(k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)),
          "SetInformationJobObject")

    # 3. one pipe for stdout+stderr, NUL for stdin
    read_fd, write_fd = os.pipe()
    write_h = msvcrt.get_osfhandle(write_fd)
    null = open(os.devnull, "rb")
    null_h = msvcrt.get_osfhandle(null.fileno())
    os.set_handle_inheritable(write_h, True)
    os.set_handle_inheritable(null_h, True)

    si = STARTUPINFO(cb=ctypes.sizeof(STARTUPINFO), dwFlags=0x100,  # STARTF_USESTDHANDLES
                     hStdInput=null_h, hStdOutput=write_h, hStdError=write_h)
    pi = PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(args if isinstance(args, str) else subprocess.list2cmdline(args))
    env_block = ctypes.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in env.items()) + "\0\0")
    flags = 0x4 | 0x400 | 0x08000000  # suspended | unicode env | no console window

    try:
        started = a32.CreateProcessAsUserW(low_token, None, cmdline, None, None, True, flags,
                                           env_block, cwd, ctypes.byref(si), ctypes.byref(pi))
        os.close(write_fd)
        null.close()
        if not started:
            os.close(read_fd)
            raise SandboxError(f"CreateProcessAsUser failed (error {ctypes.get_last_error()})")

        k32.AssignProcessToJobObject(job, pi.hProcess)
        k32.ResumeThread(pi.hThread)

        chunks = []
        reader = threading.Thread(target=_read_all, args=(read_fd, chunks), daemon=True)
        reader.start()

        if k32.WaitForSingleObject(pi.hProcess, int(timeout * 1000)) != 0:  # not WAIT_OBJECT_0
            k32.TerminateJobObject(job, 1)
            reader.join(5)  # the pipe closes once the job's processes are gone
            raise subprocess.TimeoutExpired(args, timeout, output=b"".join(chunks).decode("utf-8", "replace"))
        reader.join(5)
        code = W.DWORD()
        k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
        return code.value, b"".join(chunks).decode("utf-8", errors="replace")
    finally:
        for h in (pi.hProcess, pi.hThread, job, token, low_token):
            if h:
                k32.CloseHandle(h)
        if sid:
            k32.LocalFree(sid)


def _read_all(fd, chunks):
    try:
        while True:
            data = os.read(fd, 65536)
            if not data:
                break
            chunks.append(data)
    finally:
        os.close(fd)
