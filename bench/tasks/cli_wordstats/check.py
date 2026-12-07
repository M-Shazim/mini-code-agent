"""Hidden checker for cli_wordstats: python check.py WORKSPACE"""
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import agent_tests_pass, check, done, has_readme, run  # noqa: E402

ws = Path(sys.argv[1])
data = ws / ".bench"
data.mkdir(exist_ok=True)


def expected(text):
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9']+", text)]
    top = sorted(Counter(words).items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    top_text = ", ".join(f"{w} {n}" for w, n in top) or "(none)"
    return f"lines: {len(text.splitlines())}\nwords: {len(words)}\nchars: {len(text)}\ntop: {top_text}"


def same_output(name, text):
    def fn():
        f = data / name
        f.write_text(text, encoding="utf-8")
        r = run(["wordstats.py", str(f)], ws)
        assert r.returncode == 0, f"exit code {r.returncode}: {r.stderr.strip()[-200:]}"
        got = r.stdout.strip().replace("\r\n", "\n")
        assert got == expected(text), f"expected {expected(text)!r}, got {got!r}"
    return fn


def missing_file():
    r = run(["wordstats.py", "no_such_file.txt"], ws)
    assert r.returncode == 2, f"exit code {r.returncode}, expected 2"
    assert "error: no_such_file.txt not found" in r.stderr, f"stderr was {r.stderr.strip()!r}"


check("plain text", same_output("a.txt", "The cat and the hat.\nThe end\n"))
check("apostrophes, case and punctuation", same_output("b.txt", "Don't stop! don't, DON'T... stop-stop go"))
check("ties sorted alphabetically", same_output("c.txt", "b a c b a c d"))
check("fewer than 3 words", same_output("d.txt", "solo"))
check("empty file", same_output("e.txt", ""))
check("no final newline and unicode", same_output("f.txt", "naïve café\nend"))
check("missing file", missing_file)
check("agent's own tests pass", lambda: agent_tests_pass(ws))
check("README exists", lambda: has_readme(ws))
done()
