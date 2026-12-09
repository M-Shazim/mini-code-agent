# mini-code-agent

A small coding agent in the style of Claude Code. It runs on DeepSeek V4 Pro (official API) and turns
architecture documents into a working project: source code, tests, a dependency file and a README.

It comes as a Windows desktop app (double-click `MiniAgent.exe`, no Python needed). You set the API key,
pick the input files and the output folder, and start the task from the window.

How it works and how it compares to Claude Code: [docs/design.md](docs/design.md)

## Use the Windows app

1. Download `MiniAgent-windows` from the latest green run under the Actions tab and unzip it. Keep the
   `_internal` folder next to the exe.
2. Optional check: `MiniAgentPython.exe --self-test` should end with `SELF-TEST PASSED`.
3. Start `MiniAgent.exe`. Open Settings, choose DeepSeek and paste your API key.
4. Choose the output folder, attach `Architecture_Documentation.md` and `Architecture_View.md` (or click
   the example card), type what you want and press Send.

The agent asks before it runs a command. "Allow for this chat" stops the questions for that chat; commands
still run inside the sandbox. One chat stops at $1 (counted at DeepSeek's full price).

## Run from source (Linux or Windows)

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                           # then put your key in DEEPSEEK_API_KEY
.venv/bin/python -m mini_agent                 # desktop window
.venv/bin/python -m mini_agent --tui           # terminal UI
.venv/bin/python -m mini_agent DOC.md VIEW.md -o out/ -r "Build this as a desktop app with tests."
```

## Tests and benchmark

```
.venv/bin/python -m pytest -q                  # unit tests, no API calls
.venv/bin/python -m bench --provider deepseek --tasks cli_wordstats,quiz_gui,spec_library,fix_shop
```

The benchmark gives the agent four small tasks and grades the result with hidden checks it never sees.
Last DeepSeek V4 Pro run: 32 of 32 checks, $0.27 in total (`bench/results/`).

## Building the exe

GitHub Actions builds it on every push and runs the self-test on the built exe ([docs/ci.md](docs/ci.md)).
To build it by hand on Windows, see [BUILD_WINDOWS.md](BUILD_WINDOWS.md).

## Layout

```
mini_agent/     the agent: loop, tools, prompts, sandbox, model client, GUI and terminal UI
tests/          unit tests
bench/          benchmark tasks with hidden checks, and past results
examples/       the Space Fractions documents and their converted spec.json
packaging/      PyInstaller spec for the Windows build
docs/           design notes and CI notes
```
