# Design notes

I started by reading how Claude Code works, mostly from the chapter-by-chapter study in
[how-claude-code-works](https://github.com/Windy3f3f3f3f/how-claude-code-works) and the
[claw-code](https://github.com/ultraworkers/claw-code) harness, and from using
[Claude Code](https://github.com/anthropics/claude-code) itself. Claude Code is large (about 55 tools,
a 5-step compaction pipeline, hooks, sub-agents, a 7-layer permission system). The task asks for a
simplified agent, so for each mechanism I kept the part that matters for "documents in, working project
out" and dropped the rest.

## The loop

`mini_agent/agent.py`. Same shape as Claude Code's main query loop: send the conversation and the tool
list to the model, run the tool calls it returns, append the results, repeat until it answers without
tool calls. The model can return several tool calls in one reply, and the prompt asks it to batch
independent work (write all files of a module in one step), because every step resends the whole
conversation.

What I added at the end of the loop, because models often say "done" too early:

| Check | What happens |
|---|---|
| Open tasks | If the task list still has open items, the answer is sent back: finish them or drop them with a reason. |
| Claims | Commands the answer or the README tell the user to run (`python main.py`, `pytest -q`) are run by the app if the agent never ran them. If one fails, the agent gets the output. |
| Review | One model call with a fresh context reads the request, the changed files and the last command outputs and lists real problems. Claude Code gets something similar from sub-agents; here it is a single call. |

Each check runs a limited number of times and is skipped when there are not enough steps or budget left.

## Tools

`mini_agent/tools.py`: `list_files`, `search`, `read_file` (in parts for big files), `write_file`,
`edit_file` (exact text replace, like Claude Code's Edit), `run_command`, `update_tasks` and `remember`.

`run_command` runs Python and pytest only, with no shell. This is on purpose: the agent builds Python
projects, and a shell on Windows (cmd, PowerShell) would be the hardest thing to sandbox. Common shell
habits (`cd x && pytest`, `| head`, `2>&1`) are stripped so the command still runs.

For tkinter apps `run_command` has `inspect_gui`: the app starts, and after the window opens the app
prints every visible widget with its text, position and size, then clicks the buttons named in `click`.
It also reports widgets that were packed but got no room in the window (NOT SHOWN) and buttons with no
text (EMPTY). Without this the model can only guess what its screens look like; in early runs it built
screens that stacked on top of each other and buttons that fell outside the window, and the tests still
passed.

## Task list

`update_tasks` plays the role of Claude Code's TodoWrite. The list is saved in `.mini_agent/tasks.json`
and shown in the app. Tasks can be updated one at a time, and new work (fixes after a review) is added
without losing the finished tasks. Unlike TodoWrite, the app enforces the list: the agent cannot finish
with open tasks.

## Context and cost

- **Prompt caching.** DeepSeek caches a repeated prefix automatically, so the system prompt never changes
  during a chat (new memory notes go into the next user message instead), and the conversation is only
  appended to. In the runs, 85 to 99% of input tokens were cache hits.
- **Compaction.** When a call passes 60K prompt tokens, old tool outputs, long file contents in old
  `write_file` calls, and old reasoning are cut to short stubs; the newest 12 messages stay whole. It
  happens in one go and rarely, so the cache is rebuilt once instead of every step. This is roughly
  Claude Code's micro-compaction; I did not add the full summarising auto-compact.
- **Budget.** Cost is counted at DeepSeek's full (peak) price, so the $1 limit is never too low. At 70% of
  the budget or of the step limit, the agent gets a note to wrap up. A request that times out on a paid
  provider is not sent again, so a slow call is never paid twice.

## Memory

Like CLAUDE.md, but written by the agent: `remember` adds short notes to `.mini_agent/memory.md` in the
output folder (what is done, what is next, decisions). The notes are put in the system prompt of every
later chat in that folder, so "continue" works after closing the app. If a run stops early, the app
writes the facts itself: files changed, last test result, open tasks.

## Permissions and sandbox

Three layers, from cheapest to strongest:

1. The agent asks before running a command (allow once, allow for this chat, deny). Reading files
   outside the output folder also asks.
2. `guard.py`, a Python audit hook loaded into every Python the agent starts: no writes outside the
   output folder, no network, no programs other than Python. This is not a security boundary on its own;
   it gives the agent clear error messages.
3. An OS sandbox: bubblewrap on Linux; on Windows a Low-integrity process (cannot write to the user's
   files) inside a Job object (killed on timeout, memory limit).

API keys are removed from the environment of every command.

## Documents to JSON

The task recommends turning the documents into structured JSON first. `docs_to_json.py` does that
without a model, so it is free and gives the same output every time:

- the architecture document becomes sections, tables (as rows) and code blocks;
- each diagram, PlantUML or Mermaid (class, state, sequence, flowchart, ER), wherever it is in the
  files, is parsed into its elements (actors, use cases, classes, states, components, packages and what
  is inside them), class fields and methods, links in order (relations with their type and
  multiplicity, transitions, sequence messages with their alt/loop group) and activity steps. The
  original text is kept next to it, and lines the parser does not know are listed, not dropped.

It takes any number of markdown files; the two Space Fractions files are just one case.

The JSON is attached to the user's message and saved as `docs/spec.json` in the project. The prompt asks
the agent to use every part of the diagrams: every use case reachable by a user, every class with a real
job, every state and transition reachable while the program runs.

## The prompt

`mini_agent/prompts.py`, about 1.6K tokens. Claude Code's base prompt is a few thousand tokens before tools;
the Anthropic guidance on context engineering is to keep it at the right level (guidelines, not
scripts) and add rules only for failures you have seen. Every rule in ours comes from a failure in a
test run. Nothing in it is specific to Space Fractions; the same prompt is used for the benchmark tasks.

## Models

DeepSeek V4 Pro through the official API is the default and what the results below use. The client
also speaks to OpenRouter and two other OpenAI-compatible endpoints; I used their free models to test
the agent while developing, without spending on DeepSeek.

## Results

| | Result |
|---|---|
| Benchmark, 4 tasks with hidden checks (V4 Pro) | 32/32 checks, $0.27 |
| Space Fractions, full build (V4 Pro) | 39 steps, about 15 minutes, $0.38 at full price; 25 tests pass, all screens work |
| Unit tests of the agent (100) | pass on Linux, and on Windows in CI |
| Windows exe | built by GitHub Actions, self-test passes on the built exe, also tested on a normal Windows 11 PC |

## What I left out

Hooks, skills, MCP, sub-agents beyond the single review call, plan mode, and a shell tool. Each is
useful in Claude Code, but none was needed for this task, and each adds a lot to test.
