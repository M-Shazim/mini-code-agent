"""Run the agent on the bench tasks and score each one with its hidden checker.

python -m bench [--provider freemodel] [--model NAME] [--tasks cli_wordstats,fix_shop] [--budget 1.0]

Each task gets a fresh workspace with only task.md's text (and its starting files). The checker is never shown
to the agent. Results go to bench/results/ as a table (.md) and raw data (.json).
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from mini_agent import sandbox
from mini_agent.__main__ import KEY_VARS
from mini_agent.llm import LLM, PROVIDERS, LLMError, load_env

BENCH = Path(__file__).resolve().parent
TASKS = BENCH / "tasks"


def auto_ask(question):
    # nobody watches a bench run: commands inside the workspace are fine, reading elsewhere is not
    return "run" if question.startswith("The agent wants to run") else "deny"


def run_task(task, llm, runs, budget):
    from mini_agent.runner import Session  # after MINI_AGENT_HOME is set, so bench chats stay apart
    ws = runs / task.name
    if (task / "files").is_dir():
        shutil.copytree(task / "files", ws)
    ws.mkdir(parents=True, exist_ok=True)
    attachments = [str(p) for p in sorted(task.glob("*.md")) if p.name != "task.md"]
    counts = {"tool": 0, "check": 0, "review_issues": 0, "errors": 0}

    def on_event(kind, text):
        if kind in counts:
            counts[kind] += 1
        if kind == "error":
            counts["errors"] += 1
        if kind == "review" and text != "approved":
            counts["review_issues"] += 1
        if kind in ("tool", "check", "review", "error"):
            print(f"    [{kind}] {text[:110]}", flush=True)

    session = Session(ws, llm, ask=auto_ask, on_event=on_event, cost_limit=budget)
    started = time.time()
    try:
        result = session.send((task / "task.md").read_text(encoding="utf-8"), attachments)
        status, turns = result["status"], result["turns"]
    except LLMError as e:
        status, turns = "error: " + " ".join(str(e).split())[:70], 0  # one line for the table
    seconds = round(time.time() - started)

    # the checker runs the agent's code, so it runs in the sandbox like the agent's own commands
    code, output = sandbox.run([sys.executable, str(task / "check.py"), str(ws)], str(ws), 600,
                               session.tools.command_env())
    (runs / f"{task.name}.check.txt").write_text(output, encoding="utf-8")
    score = re.search(r"SCORE (\d+)/(\d+)", output)
    passed, total = (int(score.group(1)), int(score.group(2))) if score else (0, 1)
    print(output.strip())
    return {"task": task.name, "passed": passed, "total": total, "status": status, "turns": turns,
            "tools": counts["tool"], "app_checks": counts["check"], "review_rounds": counts["review_issues"],
            "tool_errors": counts["errors"], "cost": round(session.cost, 4), "seconds": seconds,
            **{f"tokens_{k}": v for k, v in session.agent.tokens.items()}}


def table(rows, title):
    lines = [f"## {title}", "",
             "| Task | Checks passed | Status | Turns | Tools | Review rounds | Tool errors | Tokens in (cached) | "
             "Tokens out | Cost $ | Time s |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['task']} | {r['passed']}/{r['total']} | {r['status']} | {r['turns']} | {r['tools']} | "
                     f"{r['review_rounds']} | {r['tool_errors']} | {r['tokens_input']:,} ({r['tokens_cached']:,}) | "
                     f"{r['tokens_output']:,} | {r['cost']:.4f} | {r['seconds']} |")
    passed, total = sum(r["passed"] for r in rows), sum(r["total"] for r in rows)
    solved = sum(r["passed"] == r["total"] for r in rows)
    lines += ["", f"**Tasks fully solved: {solved}/{len(rows)}. Checks passed: {passed}/{total}. "
                  f"Total cost: ${sum(r['cost'] for r in rows):.4f}. Time: {sum(r['seconds'] for r in rows)} s.**"]
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description="score the agent on the bench tasks")
    p.add_argument("--provider", default="freemodel", choices=list(PROVIDERS))
    p.add_argument("--model")
    p.add_argument("--tasks", help="comma-separated task names (default: all)")
    p.add_argument("--budget", type=float, default=1.0, help="USD limit per task")
    args = p.parse_args()

    load_env()
    key = os.environ.get(KEY_VARS[args.provider])
    if not key:
        p.error(f"set {KEY_VARS[args.provider]} in .env")
    llm = LLM(key, args.provider, args.model)
    names = args.tasks.split(",") if args.tasks else sorted(t.name for t in TASKS.iterdir() if t.is_dir())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    label = f"{stamp}-{args.provider}-{re.sub(r'[^A-Za-z0-9._-]', '_', llm.model)}"  # a file name on every OS
    runs = BENCH / "runs" / label
    runs.mkdir(parents=True)
    os.environ["MINI_AGENT_HOME"] = str(BENCH / "runs" / ".home")

    rows = []
    for name in names:
        print(f"\n=== {name} ({llm.model} via {args.provider})", flush=True)
        rows.append(run_task(TASKS / name, llm, runs, args.budget))

    title = f"{llm.model} via {args.provider}, {time.strftime('%Y-%m-%d %H:%M')}, sandbox {sandbox.mode()}"
    report = table(rows, title)
    results = BENCH / "results"
    results.mkdir(exist_ok=True)
    (results / f"{label}.md").write_text(report + "\n", encoding="utf-8")
    (results / f"{label}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("\n" + report)


if __name__ == "__main__":
    main()
