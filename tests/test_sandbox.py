import sys
from pathlib import Path

import pytest

from mini_agent import sandbox

# without the guard: these check the OS layer alone
ESCAPE = "open(r'{target}', 'w').write('x')"


@pytest.mark.skipif(sandbox.mode() == "off", reason="no OS sandbox on this machine")
@pytest.mark.parametrize("where", ["temp", "project"])
def test_os_sandbox_blocks_writes_outside(tmp_path, where):
    out = tmp_path / "out"
    out.mkdir()
    # on linux /tmp is a private throwaway copy, so also try a real folder outside /tmp
    target = tmp_path / "evil.txt" if where == "temp" else Path(__file__).parent / "evil_probe.txt"
    try:
        code, output = sandbox.run([sys.executable, "-c", ESCAPE.format(target=target)],
                                   out, 30, {"PATH": "/usr/bin:/bin", "SYSTEMROOT": "C:\\Windows"})
        assert not target.exists(), output
        if where == "project":
            assert code != 0, output  # read-only on linux, access denied on windows
    finally:
        target.unlink(missing_ok=True)


@pytest.mark.skipif(sandbox.mode() == "off", reason="no OS sandbox on this machine")
def test_os_sandbox_allows_writes_inside(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    code, output = sandbox.run([sys.executable, "-c", ESCAPE.format(target=out / "ok.txt")],
                               out, 30, {"PATH": "/usr/bin:/bin", "SYSTEMROOT": "C:\\Windows"})
    assert code == 0, output
    assert (out / "ok.txt").read_text() == "x"


@pytest.mark.skipif(sandbox.mode() != "bubblewrap", reason="linux only")
def test_bubblewrap_has_no_network(tmp_path):
    code, output = sandbox.run(
        [sys.executable, "-c", "__import__('socket').create_connection(('1.1.1.1', 80), timeout=3)"],
        tmp_path, 30, {"PATH": "/usr/bin:/bin"})
    assert code != 0
