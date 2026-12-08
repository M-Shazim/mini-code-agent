@echo off
rem Builds the Windows app and checks it on this PC. No API key or model is used.
setlocal
cd /d "%~dp0"

echo == 1/6 Finding Python 3.12
set PY=python
py -3.12 --version >nul 2>nul && set PY=py -3.12
%PY% --version || (echo Python not found. Install Python 3.12 from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)

echo == 2/6 Installing packages into .venv (a few minutes)
if not exist .venv %PY% -m venv .venv || goto :fail
.venv\Scripts\python -m pip install -q --upgrade pip
.venv\Scripts\python -m pip install -q -r requirements.txt pyinstaller || goto :fail

echo == 3/6 Unit tests on Windows (results in tests-windows.txt)
set QT_QPA_PLATFORM=offscreen
.venv\Scripts\python -m pytest -q -p no:cacheprovider > tests-windows.txt 2>&1
set QT_QPA_PLATFORM=
powershell -NoProfile -Command "Get-Content tests-windows.txt -Tail 1"

echo == 4/6 Self-test from source: sandbox, Python, pytest, guard
.venv\Scripts\python -m mini_agent --self-test > selftest-source.txt 2>&1
type selftest-source.txt

echo == 5/6 Building the app (several minutes)
.venv\Scripts\pyinstaller --noconfirm --distpath dist --workpath build packaging\mini_agent.spec > build-log.txt 2>&1 || goto :fail

echo == 6/6 Self-test of the built app
dist\MiniAgent\MiniAgentPython.exe --self-test > selftest-exe.txt 2>&1
type selftest-exe.txt

powershell -NoProfile -Command "Compress-Archive -Force -Path dist\MiniAgent -DestinationPath MiniAgent-windows.zip"
powershell -NoProfile -Command "Compress-Archive -Force -Path tests-windows.txt,selftest-source.txt,selftest-exe.txt,build-log.txt -DestinationPath results-windows.zip"
echo.
echo Done. The app is dist\MiniAgent\MiniAgent.exe
echo Send back: results-windows.zip (small) and, if both self-tests say PASSED, MiniAgent-windows.zip
pause
exit /b 0

:fail
echo.
echo FAILED. Send back build-log.txt and a screenshot of this window.
pause
exit /b 1
