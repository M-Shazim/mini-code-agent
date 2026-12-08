# Windows build

I work on Linux, so GitHub Actions builds the Windows app (`.github/workflows/windows.yml`).

On every push to main it:

1. installs Python 3.12 and the requirements
2. runs the tests (failures only show in the log for now)
3. runs `python -m mini_agent --self-test`
4. builds with `pyinstaller packaging/mini_agent.spec`
5. runs the self-test again on the built exe
6. uploads `dist/MiniAgent` as **MiniAgent-windows**

The self-test runs a small pytest through the sandbox and checks that writing outside the folder is
blocked. No API key needed.

The build has two exes: `MiniAgent.exe` (the window) and `MiniAgentPython.exe`, which the agent uses to
run code because a windowed exe has no console output.

Download: Actions -> windows build -> latest run -> MiniAgent-windows.

Run by hand: Actions -> windows build -> Run workflow.

## Skipping it

Changes to `*.md`, `docs/` or `bench/results/` don't trigger a build. To skip any other commit add
`[skip ci]` to the message:

    git commit -m "fix typo [skip ci]"
