import os
import sys

import pytest

from mini_agent.tools import TOOL_SPECS, Tools, truncate


def make(tmp_path, answer=None):
    out = tmp_path / "out"
    asked = []

    def ask(question):
        asked.append(question)
        return answer

    return Tools(out, ask=ask if answer else None), out, asked


def test_write_read_list(tmp_path):
    t, out, _ = make(tmp_path)
    assert "wrote" in t.run("write_file", {"path": "pkg/game.py", "content": "x = 1\n"})
    assert t.run("read_file", {"path": "pkg/game.py"}) == "x = 1\n"
    assert t.run("list_files", {}) == "pkg/game.py"


def test_write_outside_is_always_blocked(tmp_path):
    t, out, _ = make(tmp_path, answer="run")  # even if the user would say yes
    for bad in ["../evil.txt", str(tmp_path / "evil.txt"), "a/../../evil.txt"]:
        assert t.run("write_file", {"path": bad, "content": "x"}).startswith("Error: writing outside")
    assert not (tmp_path / "evil.txt").exists()


def test_symlink_escape_is_blocked(tmp_path):
    t, out, _ = make(tmp_path)
    (tmp_path / "secret").mkdir()
    (out / "link").symlink_to(tmp_path / "secret")
    assert t.run("write_file", {"path": "link/x.txt", "content": "x"}).startswith("Error: writing outside")


def test_read_outside_asks_user(tmp_path):
    (tmp_path / "notes.txt").write_text("hi")
    t, _, asked = make(tmp_path)  # no ask function -> deny
    assert t.run("read_file", {"path": "../notes.txt"}).startswith("Error: user denied")

    t, _, asked = make(tmp_path, answer="once")
    assert t.run("read_file", {"path": "../notes.txt"}) == "hi"
    t.run("read_file", {"path": "../notes.txt"})
    assert len(asked) == 2  # "once" asks every time

    t, _, asked = make(tmp_path, answer="run")
    t.run("read_file", {"path": "../notes.txt"})
    t.run("read_file", {"path": "../notes.txt"})
    assert len(asked) == 1  # "run" remembers


def test_edit_file_must_match_once(tmp_path):
    t, out, _ = make(tmp_path)
    t.run("write_file", {"path": "a.py", "content": "a = 1\nb = 1\n"})
    assert "not found" in t.run("edit_file", {"path": "a.py", "old_text": "c = 1", "new_text": "c = 2"})
    assert "2 times" in t.run("edit_file", {"path": "a.py", "old_text": " = 1", "new_text": " = 2"})
    assert t.run("edit_file", {"path": "a.py", "old_text": "b = 1", "new_text": "b = 2"}) == "edited a.py"
    assert (out / "a.py").read_text() == "a = 1\nb = 2\n"


def test_run_command(tmp_path):
    t, out, _ = make(tmp_path, answer="run")
    t.run("write_file", {"path": "hello.py", "content": "print('hi')\n"})
    assert t.run("run_command", {"command": "python hello.py"}) == "exit code 0\nhi"
    assert "only python and pytest" in t.run("run_command", {"command": "rm -rf ."})
    # no shell: chaining and redirects are refused, nothing runs
    assert "no shell" in t.run("run_command", {"command": "python hello.py && rm -rf ."})
    assert "no shell" in t.run("run_command", {"command": "python hello.py > ../x"})
    assert (out / "hello.py").exists() and not (tmp_path / "x").exists()
    # python code with ; and quotes works
    assert t.run("run_command", {"command": "python -c \"import os; print('a;b')\""}) == "exit code 0\na;b"


def test_pytest_runs_in_output_folder(tmp_path):
    t, _, _ = make(tmp_path, answer="run")
    t.run("write_file", {"path": "test_ok.py", "content": "def test_ok(tmp_path):\n"
                                                         "    (tmp_path / 'f').write_text('x')\n"})
    result = t.run("run_command", {"command": "pytest -q"})
    assert result.startswith("exit code 0") and "1 passed" in result


def test_commands_need_permission(tmp_path):
    t, _, asked = make(tmp_path)  # no ask function -> deny
    assert "user denied" in t.run("run_command", {"command": "python -c pass"})

    t, _, asked = make(tmp_path, answer="once")
    t.run("run_command", {"command": "python -c pass"})
    t.run("run_command", {"command": "python -c pass"})
    assert len(asked) == 2

    t, _, asked = make(tmp_path, answer="run")
    t.run("run_command", {"command": "python -c pass"})
    t.run("run_command", {"command": "python -c pass"})
    assert len(asked) == 1  # asked once, then allowed for the whole run


def test_generated_code_cannot_escape(tmp_path):
    t, out, _ = make(tmp_path, answer="run")
    code = (
        "import os, socket, subprocess\n"
        "for name, fn in [\n"
        "    ('write', lambda: open('../evil.txt', 'w')),\n"
        "    ('delete', lambda: os.remove('../victim.txt')),\n"
        "    ('process', lambda: subprocess.run(['ls'])),\n"
        "    ('network', lambda: socket.create_connection(('1.1.1.1', 80), timeout=2)),\n"
        "]:\n"
        "    try:\n"
        "        fn(); print(name, 'ALLOWED')\n"
        "    except OSError:\n"
        "        print(name, 'blocked')\n"
    )
    (tmp_path / "victim.txt").write_text("keep me")
    t.run("write_file", {"path": "escape.py", "content": code})
    result = t.run("run_command", {"command": "python escape.py"})
    assert "ALLOWED" not in result, result
    assert result.count("blocked") == 4
    assert not (tmp_path / "evil.txt").exists()
    assert (tmp_path / "victim.txt").read_text() == "keep me"


def test_api_keys_are_not_passed_to_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-secret")
    t, _, _ = make(tmp_path, answer="run")
    result = t.run("run_command", {"command": "python -c \"print(sorted(__import__('os').environ))\""})
    assert result.startswith("exit code 0") and "PATH" in result
    assert "DEEPSEEK_API_KEY" not in result


def test_bad_calls_return_errors(tmp_path):
    t, _, _ = make(tmp_path)
    assert t.run("delete_everything", {}).startswith("Error: unknown tool")
    assert t.run("read_file", {}).startswith("Error: bad arguments")
    assert t.run("read_file", {"path": "missing.py"}).startswith("Error: file not found")


def test_truncate_keeps_start_and_end():
    text = "START" + "x" * 50_000 + "END"
    cut = truncate(text, limit=100)
    assert cut.startswith("START") and cut.endswith("END") and "cut" in cut


def test_every_tool_has_a_spec(tmp_path):
    t, _, _ = make(tmp_path)
    for spec in TOOL_SPECS:
        assert not t.run(spec["function"]["name"], {}).startswith("Error: unknown tool")


def test_long_running_program_is_stopped_and_reported(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    (out / "app.py").write_text("import time\nprint('window open')\ntime.sleep(60)\n")
    result = tools.run("run_command", {"command": "python app.py", "timeout": 2})
    assert result.startswith("still running after 2s")
    assert "window open" in result  # output printed before the stop is shown


def test_other_commands_get_a_helpful_error(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    result = tools.run("run_command", {"command": "find . -name x"})
    assert "only python and pytest" in result and "list_files" in result
    assert tools.run("run_command", {"command": "pytest", "timeout": "ten"}).startswith("Error: bad arguments")


def test_shell_habits_are_simplified(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    (out / "app.py").write_text("print('hi')\n")
    result = tools.run("run_command", {"command": f"cd {out} && python app.py 2>&1 | tail -5"})
    assert "exit code 0" in result and "hi" in result and "(note: ignored" in result
    assert tools.run("run_command", {"command": "timeout 1 python -c \"import time; time.sleep(5)\""}).find(
        "still running after 1s") >= 0
    assert "no shell" in tools.run("run_command", {"command": "python app.py > log.txt"})
    assert "workspace root" in tools.run("run_command", {"command": "cd /etc && python app.py"})


def test_tests_can_start_python_which_is_guarded_too(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    (out / "cli.py").write_text("print('from the cli')\n")
    (out / "test_cli.py").write_text(
        "import subprocess, sys\n"
        "def test_cli():\n"
        "    r = subprocess.run([sys.executable, 'cli.py'], capture_output=True, text=True)\n"
        "    assert r.stdout == 'from the cli\\n'\n"
        "def test_child_python_is_guarded(tmp_path):\n"
        "    r = subprocess.run(['python', '-c', 'open(\"/etc/x\", \"w\")'], capture_output=True, text=True)\n"
        "    assert 'blocked by agent guard' in r.stderr\n")
    result = tools.run("run_command", {"command": "pytest -q"})
    assert "2 passed" in result, result


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="needs a display")
def test_inspect_gui_shows_only_visible_widgets_and_clicks(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    (out / "app.py").write_text(
        "import tkinter as tk\n"
        "root = tk.Tk()\n"
        "menu = tk.Frame(root); menu.pack()\n"
        "game = tk.Frame(root)\n"
        "tk.Label(game, text='Question 1').pack()\n"
        "tk.Button(menu, text='Start', command=lambda: (menu.pack_forget(), game.pack())).pack()\n"
        "root.mainloop()\n")
    result = tools.run("run_command", {"command": "python app.py", "inspect_gui": True, "click": ["Start"]})
    first, second = result.split("[gui probe] screen 2")
    assert "Button 'Start'" in first and "Question 1" not in first  # the hidden screen is not listed
    assert "Label 'Question 1'" in second and "Start" not in second.split("\n", 1)[1]
    assert "closing the window" in result


def test_remember_appends_a_note(tmp_path):
    tools, out, _ = make(tmp_path)
    assert tools.run("remember", {"note": "models done,\n next: UI"}) == "saved to memory"
    assert "models done, next: UI" in (out / ".mini_agent" / "memory.md").read_text()


def test_task_list_is_saved_and_checked(tmp_path):
    tools, out, _ = make(tmp_path)
    result = tools.run("update_tasks", {"tasks": [
        {"title": "Menu screen", "status": "done"},
        {"title": "Score screen", "status": "doing"},
        {"title": "Online mode", "status": "dropped", "note": "desktop only"},
    ]})
    assert result.startswith("saved 3 tasks: 1 doing, 1 done, 1 dropped")
    assert "[x] Menu screen" in result and "[-] Online mode  (desktop only)" in result
    assert [t["title"] for t in tools.open_tasks()] == ["Score screen"]
    # bad input is explained, not saved
    assert "reason" in tools.run("update_tasks", {"tasks": [{"title": "X", "status": "dropped"}]})
    assert "use one of" in tools.run("update_tasks", {"tasks": [{"title": "X", "status": "someday"}]})
    assert len(tools.read_tasks()) == 3


def test_search_finds_lines_in_the_workspace(tmp_path):
    tools, out, _ = make(tmp_path)
    (out / "pkg").mkdir(parents=True)
    (out / "pkg" / "game.py").write_text("class Game:\n    def score(self):\n        return 1\n")
    (out / "notes.md").write_text("score rules\n")
    (out / ".mini_agent").mkdir()
    (out / ".mini_agent" / "memory.md").write_text("def score\n")  # internal files are not searched
    assert tools.run("search", {"pattern": r"def score"}) == "pkg/game.py:2: def score(self):"
    assert tools.run("search", {"pattern": "score", "path": "notes.md"}) == "notes.md:1: score rules"
    assert tools.run("search", {"pattern": "score("}).startswith("pkg/game.py:2:")  # bad regex: plain text
    assert tools.run("search", {"pattern": "nothing here"}) == "no matches"


def test_task_updates_change_single_tasks(tmp_path):
    tools, out, _ = make(tmp_path)
    tools.run("update_tasks", {"tasks": [{"title": "A", "status": "todo"}, {"title": "B", "status": "todo"}]})
    assert "1 todo, 1 done" in tools.run("update_tasks", {"updates": [{"index": 2, "status": "done"}]})
    assert "no task number 5" in tools.run("update_tasks", {"updates": [{"index": 5, "status": "done"}]})
    assert "reason" in tools.run("update_tasks", {"updates": [{"index": 1, "status": "dropped"}]})
    assert [t["status"] for t in tools.read_tasks()] == ["todo", "done"]


def test_big_files_are_read_in_parts(tmp_path):
    tools, out, _ = make(tmp_path)
    (out / "big.py").write_text("".join(f"line_{i} = {'x' * 60}\n" for i in range(1, 601)))  # about 42K chars
    first = tools.run("read_file", {"path": "big.py"})
    assert first.startswith("[lines 1-") and "read more with start_line=" in first and "[..." not in first
    part = tools.run("read_file", {"path": "big.py", "start_line": 400, "end_line": 402})
    assert part.splitlines()[0] == "[lines 400-402 of 600]" and part.splitlines()[1].startswith("line_400 =")
    assert "showed" in part and len(part.splitlines()) == 5
    assert tools.run("read_file", {"path": "big.py", "start_line": 900}) == "[the file has 600 lines]"


def test_search_outside_the_workspace_after_permission(tmp_path):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.md").write_text("find me\n")
    tools, out, _ = make(tmp_path, "run")
    assert tools.run("search", {"pattern": "find", "path": str(tmp_path / "other")}).endswith("notes.md:1: find me")


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="needs a display")
def test_inspect_gui_reports_widgets_cut_off_by_a_small_window(tmp_path):
    tools, out, _ = make(tmp_path, "run")
    (out / "app.py").write_text(
        "import tkinter as tk\n"
        "root = tk.Tk(); root.geometry('200x80'); root.resizable(False, False)\n"
        "for i in range(8):\n"
        "    tk.Label(root, text=f'Line {i}').pack()\n"
        "tk.Button(root, text='Start').pack()\n"
        "root.mainloop()\n")
    result = tools.run("run_command", {"command": "python app.py", "inspect_gui": True})
    assert "NOT SHOWN" in result and "Button 'Start'" in result.split("NOT SHOWN")[1]


def test_task_habits_from_other_tools_are_understood(tmp_path):
    tools, out, _ = make(tmp_path)
    assert "saved 2 tasks" in tools.run("update_tasks", {"tasks": [{"title": "A", "status": "in_progress"},
                                                                   {"title": "B", "status": "pending"}]})
    tools.run("update_tasks", {"tasks": [{"id": 1, "status": "completed"}]})  # an update sent as tasks
    tools.run("update_tasks", {"updates": [{"index": "2", "status": "cancelled", "note": "not needed"}]})
    assert [(t["title"], t["status"]) for t in tools.read_tasks()] == [("A", "done"), ("B", "dropped")]


def test_frozen_app_runs_code_with_its_console_twin(tmp_path, monkeypatch):
    from mini_agent import tools as tools_module
    app = tmp_path / "MiniAgent.exe"
    twin = tmp_path / "MiniAgentPython.exe"
    app.write_text("")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app))
    assert tools_module.python_exe() == str(app)  # no twin: fall back to the app itself
    twin.write_text("")
    assert tools_module.python_exe() == str(twin)


def test_guard_allows_every_spelling_of_the_null_device(tmp_path):
    from mini_agent.guard import make_hook
    hook = make_hook(str(tmp_path))
    for path in ("/dev/null", "nul", "NUL", "\\\\.\\nul", "\\\\?\\NUL"):  # pytest's log file on Windows: \\.\nul
        hook("open", (path, "a", 0))
    with pytest.raises(PermissionError):
        hook("open", (str(tmp_path.parent / "x.txt"), "w", 0))


def test_guard_knows_python_in_folders_with_spaces():
    from mini_agent.guard import is_python
    assert is_python('"C:\\MiniAgent-windows (1)\\MiniAgentPython.exe" -c "print(1)"')  # how Windows passes it
    assert is_python(["C:\\Program Files\\Python312\\python.exe", "x.py"])
    assert is_python("python -m pytest")
    assert not is_python('"C:\\Program Files\\Git\\bin\\bash.exe" -c "ls"')
    assert not is_python("cmd.exe /c dir")


def test_update_tasks_add_keeps_the_list(tmp_path):
    t = Tools(tmp_path)
    t.update_tasks(tasks=[{"title": "A", "status": "done"}, {"title": "B", "status": "done"}])
    out = t.update_tasks(add=[{"title": "Fix review issue 1"}])
    assert [x["title"] for x in t.read_tasks()] == ["A", "B", "Fix review issue 1"]
    assert t.read_tasks()[2]["status"] == "todo" and "3 tasks" in out
    t.update_tasks(updates=[{"index": 3, "status": "done"}], add=[{"title": "C", "status": "in_progress"}])
    assert [x["status"] for x in t.read_tasks()] == ["done", "done", "done", "doing"]


def test_gui_probe_marks_empty_buttons(tmp_path):
    (tmp_path / "app.py").write_text(
        "import tkinter as tk\nr = tk.Tk()\ntk.Radiobutton(r, text='3/4', value=1).pack()\n"
        "tk.Radiobutton(r, text='', value=2).pack()\ntk.Button(r, text='OK').pack()\nr.mainloop()\n")
    out = Tools(tmp_path, ask=lambda q: "run").run("run_command", {"command": "python app.py", "timeout": 30, "inspect_gui": True})
    if "TclError" in out or "no display" in out.lower():
        pytest.skip("no display")
    assert "Radiobutton EMPTY" in out and out.count("EMPTY") == 2  # the line plus the summary


def test_second_list_for_the_same_message_keeps_finished_tasks(tmp_path):
    t = Tools(tmp_path)
    t.update_tasks(tasks=[{"title": "Build", "status": "done"}, {"title": "Test", "status": "todo"}])
    t.update_tasks(tasks=[{"title": "Test", "status": "doing"}, {"title": "README", "status": "todo"}])
    assert [(x["title"], x["status"]) for x in t.read_tasks()] == [("Build", "done"), ("Test", "doing"), ("README", "todo")]
    t.listed = False  # a new message: a new list replaces the old one
    t.update_tasks(tasks=[{"title": "Other work", "status": "todo"}])
    assert [x["title"] for x in t.read_tasks()] == ["Other work"]


def test_children_get_current_std_fds(monkeypatch):
    import subprocess
    from mini_agent import guard
    seen = {}
    monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, *a, **kw: seen.update(kw))
    guard.children_get_current_std_fds()
    subprocess.Popen(["x"], stdout=subprocess.PIPE)
    assert seen["stdin"] == 0 and seen["stdout"] == subprocess.PIPE and seen["stderr"] == 2


def test_gui_probe_shows_only_the_raised_screen(tmp_path):
    (tmp_path / "app.py").write_text(
        "import tkinter as tk\nr = tk.Tk()\nr.geometry('300x200')\nr.grid_rowconfigure(0, weight=1)\n"
        "r.grid_columnconfigure(0, weight=1)\nscreens = {}\n"
        "for name in ('Menu', 'Game'):\n"
        "    f = tk.Frame(r)\n    f.grid(row=0, column=0, sticky='nsew')\n"
        "    tk.Label(f, text=name + ' screen').pack()\n    screens[name] = f\n"
        "tk.Button(screens['Menu'], text='Play', command=lambda: screens['Game'].tkraise()).pack()\n"
        "tk.Button(screens['Game'], text='Wait', state='disabled').pack()\n"
        "screens['Menu'].tkraise()\nr.mainloop()\n")
    out = Tools(tmp_path, ask=lambda q: "run").run(
        "run_command", {"command": "python app.py", "timeout": 30, "inspect_gui": True, "click": ["Play"]})
    if "TclError" in out or "no display" in out.lower():
        pytest.skip("no display")
    first, second = out.split("after clicking 'Play'")
    assert "Menu screen" in first and "Game screen" not in first and "Wait" not in first
    assert "Game screen" in second and "Menu screen" not in second
    assert "Button 'Wait' DISABLED" in second
