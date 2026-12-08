# PyInstaller build: pyinstaller packaging/mini_agent.spec  ->  dist/MiniAgent/
# Two programs share one folder: MiniAgent (the window) and MiniAgentPython (console), which runs the
# agent's code, tests and the generated app. The target PC needs no Python, so the whole standard library,
# tkinter and pytest are bundled: we cannot know what the generated code will import.
import os
import sys
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

SKIP = ("test", "idlelib", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "tkinter.test", "unittest.test",
        "__phello__", "_testcapi", "_testinternalcapi", "_testbuffer", "_testimportmultiple", "_testmultiphase",
        "_xxtestfuzz", "xxlimited", "xxsubtype", "_ctypes_test", "_testclinic", "_testsinglephase", "antigravity",
        "this")
hidden = []
for name in sorted(sys.stdlib_module_names):
    if name.startswith(SKIP) or name.startswith("_test"):
        continue
    try:
        __import__(name)
    except Exception:
        continue  # not on this platform (e.g. winreg on Linux)
    hidden += collect_submodules(name, filter=lambda m: not any(p in m.split(".") for p in ("test", "tests")))
hidden += collect_submodules("pytest") + collect_submodules("_pytest") + collect_submodules("pluggy")
hidden += ["iniconfig", "packaging", "mini_agent.guard"]

a = Analysis(
    ["launch.py"],
    pathex=[os.path.join(SPECPATH, "..")],
    hiddenimports=hidden,
    datas=copy_metadata("pytest") + copy_metadata("pluggy") + copy_metadata("iniconfig") + copy_metadata("packaging")
          + [(os.path.join(SPECPATH, "..", "examples", "space_fractions", "*.md"), "examples/space_fractions")],
    excludes=["PySide6.QtWebEngineCore", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml"],
)
pyz = PYZ(a.pure)
gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MiniAgent", console=False)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MiniAgentPython", console=True)
COLLECT(gui, cli, a.binaries, a.datas, name="MiniAgent")
