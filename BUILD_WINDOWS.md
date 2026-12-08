# Building the Windows app

1. Install Python 3.12 from https://www.python.org/downloads/ and tick **"Add python.exe to PATH"**.
2. Unzip the source folder anywhere (for example `C:\mini-code-agent`). Avoid OneDrive-synced folders.
3. Double-click **`build_windows.bat`**. It takes about 5-10 minutes and needs internet for the packages.
   It uses no API key and makes no model calls.
4. When it says Done, the app is `dist\MiniAgent\MiniAgent.exe`. Double-click it to open the window.

The script also tests this PC: the unit tests, and a self-test (sandbox, Python, pytest, guard) before and
after building. It leaves two zips next to the script:

- `results-windows.zip`: the test outputs (small)
- `MiniAgent-windows.zip`: the built app (about 180 MB)

If Windows SmartScreen warns about the app ("unknown publisher"), choose **More info -> Run anyway**:
the app is not code-signed.
