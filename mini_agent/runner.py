"""One full job: docs -> spec.json -> agent -> project in the output folder. Used by the CLI and the GUI."""
import json
import time
from pathlib import Path

from mini_agent import sandbox
from mini_agent.agent import Agent
from mini_agent.docs_to_json import build_spec
from mini_agent.prompts import system_prompt, task_prompt
from mini_agent.tools import Tools

MODELS = ["deepseek-v4-pro", "deepseek-flash"]
EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "space_fractions"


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


def run_job(doc_path, view_path, out_dir, llm, ask=None, on_event=None, cost_limit=1.00, stop=None):
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "agent_log.txt"
    log = open(log_path, "w", encoding="utf-8")

    def event(kind, text):
        log.write(f"{time.strftime('%H:%M:%S')} [{kind}] {text}\n")
        log.flush()
        if on_event:
            on_event(kind, text)

    try:
        spec = build_spec(doc_path, view_path)
        # keep the preprocessed input next to the project, as a record of what the agent saw
        (out / "docs").mkdir(exist_ok=True)
        (out / "docs" / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
        event("start", f"model {llm.model} via {llm.provider}, sandbox: {sandbox.mode()}, "
                       f"{len(spec['architecture'])} sections, {len(spec['diagrams'])} diagrams")

        agent = Agent(llm, Tools(out, ask=ask), cost_limit=cost_limit, on_event=event, stop=stop)
        started = time.time()
        result = agent.run(system_prompt(out, sandbox.mode()), task_prompt(spec))
        result["seconds"] = round(time.time() - started)
        event("summary", json.dumps(result | {"answer": result["answer"][:200]}))
        return result
    finally:
        log.close()
