# Building on Windows

Needs Python 3.12 (tick "Add python.exe to PATH" when installing).

Run `build_windows.bat`. It installs the packages, runs the tests and the self-test, and builds the app
into `dist\MiniAgent\`. Takes about 5-10 minutes.

It also makes `MiniAgent-windows.zip` (the app) and `results-windows.zip` (test output).

SmartScreen may warn because the exe isn't signed: More info -> Run anyway.
