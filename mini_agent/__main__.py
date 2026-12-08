"""python -m mini_agent             -> desktop window (also what the .exe does on double-click)
python -m mini_agent --tui           -> terminal UI
python -m mini_agent DOC VIEW -o OUT -> command line run
app --python ARGS                    -> run Python code with the guard (how the .exe runs the agent's code)"""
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


def main():
    if sys.argv[1:2] == ["--python"] or (getattr(sys, "frozen", False) and os.environ.get("MINI_AGENT_ROOT")):
        # the frozen .exe acting as "python" for the agent's commands: run_command starts it with the
        # workspace in MINI_AGENT_ROOT, and a test may start it again through sys.executable
        from mini_agent import guard
        guard.install(os.environ.get("MINI_AGENT_ROOT") or os.getcwd())
        args = sys.argv[2:] if sys.argv[1:2] == ["--python"] else sys.argv[1:]
        sys.exit(guard.run(args))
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
        result = run_job(args.doc, args.view, args.out, llm, ask=ask)
    except (LLMError, FileNotFoundError) as e:
        sys.exit(f"error: {e}")  # the chat is saved, so it can be continued later
    print(f"\n{result['status']}: {result['turns']} turns, ${result['cost']:.4f}, {result['seconds']}s")
    print(result["answer"])


if __name__ == "__main__":
    main()
