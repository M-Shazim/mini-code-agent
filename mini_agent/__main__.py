"""python -m mini_agent             -> desktop window (also what the .exe does on double-click)
python -m mini_agent --tui           -> terminal UI
python -m mini_agent DOC VIEW -o OUT [-r REQUEST] -> command line run
app --python ARGS                    -> run Python code with the guard (how the .exe runs the agent's code)
app --self-test                      -> check this PC can run the agent's code (sandbox, Python, pytest)"""
import argparse
import os
import sys

from mini_agent.llm import LLM, PROVIDERS, LLMError, load_env
from mini_agent.runner import run_job

KEY_VARS = {"deepseek": "DEEPSEEK_API_KEY", "openrouter": "OPENROUTER_API_KEY", "zen": "OPENCODE_API_KEY",
            "freemodel": "FREEMODEL_API_KEY"}


def ask_terminal(question):
    try:
        answer = input(f"\n{question}\n[o]nce / [a]ll for this run / [d]eny: ").strip().lower()
    except EOFError:  # nobody at the terminal (script, CI): the safe answer is no
        print("deny (no input)")
        return "deny"
    return {"o": "once", "a": "run"}.get(answer[:1], "deny")


def self_test():
    """Check this PC can run the agent's code: the sandbox, Python, pytest and the guard. No model needed."""
    import tempfile
    from mini_agent import sandbox
    from mini_agent.tools import Tools
    with tempfile.TemporaryDirectory() as folder:
        tools = Tools(folder, ask=lambda question: "run")
        tools.write_file("test_ok.py", "import sqlite3, subprocess, sys, tkinter\n"
                                       "def test_math():\n    assert 1 + 1 == 2\n"
                                       "def test_child_python_with_captured_output():\n"
                                       "    r = subprocess.run([sys.executable, '-c', 'print(42)'], capture_output=True, text=True)\n"
                                       "    assert r.stdout.strip() == '42', r.stderr\n"
                                       "def test_child_python_without_capture():\n"
                                       "    assert subprocess.run([sys.executable, '-c', 'pass']).returncode == 0\n"
                                       "def test_outside_write_is_blocked(tmp_path):\n"
                                       "    r = subprocess.run([sys.executable, '-c', 'open(r\"' + __import__('os').path.expanduser('~') + "
                                       "'/mini_agent_escape.txt\", \"w\")'], capture_output=True, text=True)\n"
                                       "    assert r.returncode != 0, r.stdout + r.stderr\n")
        result = tools.run_command("pytest -q")
        print(f"sandbox: {sandbox.mode()}\n{result}")
        ok = result.startswith("exit code 0") and "4 passed" in result
        if sys.platform == "win32" and sandbox.mode() != "windows-low-integrity":
            print("the Windows sandbox could not start (see the reason above)")
            ok = False
        print("SELF-TEST", "PASSED" if ok else "FAILED")
        return 0 if ok else 1


def main():
    if sys.argv[1:2] == ["--python"] or (getattr(sys, "frozen", False) and os.environ.get("MINI_AGENT_ROOT")):
        # the frozen .exe acting as "python" for the agent's commands: run_command starts it with the
        # workspace in MINI_AGENT_ROOT, and a test may start it again through sys.executable
        from mini_agent import guard
        guard.install(os.environ.get("MINI_AGENT_ROOT") or os.getcwd())
        args = sys.argv[2:] if sys.argv[1:2] == ["--python"] else sys.argv[1:]
        sys.exit(guard.run(args))
    if sys.argv[1:2] == ["--self-test"]:
        sys.exit(self_test())
    if len(sys.argv) == 1:
        from mini_agent import gui
        load_env()
        return gui.main()
    if sys.argv[1:] == ["--tui"]:
        from mini_agent import tui
        load_env()
        return tui.main()
    p = argparse.ArgumentParser(prog="python -m mini_agent")
    p.add_argument("doc")
    p.add_argument("view")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("-r", "--request", default="", help="what to build (default: what the documents describe)")
    p.add_argument("--provider", default="deepseek", choices=list(PROVIDERS))
    p.add_argument("--model", help="default: the provider's DeepSeek V4 Pro")
    p.add_argument("--no-thinking", action="store_true")
    p.add_argument("--yes", action="store_true", help="allow commands for this run without asking")
    args = p.parse_args()

    load_env()
    key = os.environ.get(KEY_VARS[args.provider])
    if not key:
        p.error(f"set {KEY_VARS[args.provider]} (in the environment or .env)")
    llm = LLM(key, args.provider, args.model, thinking=not args.no_thinking)
    ask = (lambda q: "run" if q.startswith("The agent wants to run") else ask_terminal(q)) if args.yes else ask_terminal
    try:
        result = run_job(args.doc, args.view, args.out, llm, ask=ask, request=args.request)
    except (LLMError, FileNotFoundError) as e:
        sys.exit(f"error: {e}")  # the chat is saved, so it can be continued later
    print(f"\n{result['status']}: {result['turns']} turns, ${result['cost']:.4f}, {result['seconds']}s")
    print(result["answer"])


if __name__ == "__main__":
    main()
