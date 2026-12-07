"""Helpers for the hidden checkers. A checker prints one PASS/FAIL line per check."""
import subprocess
import sys
import traceback

results = []


def check(name, fn):
    """Run fn(); it passes unless it raises. AssertionError messages explain the failure."""
    try:
        fn()
        results.append(True)
        print(f"PASS {name}")
    except Exception as e:  # any error in the code under test is a failed check, not a checker crash
        results.append(False)
        reason = str(e) or type(e).__name__
        if not isinstance(e, AssertionError):
            reason = traceback.format_exception_only(type(e), e)[-1].strip()
        print(f"FAIL {name}: {reason[:300]}")


def run(args, cwd, timeout=60, stdin=None):
    return subprocess.run([sys.executable] + args, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout, input=stdin)


def agent_tests_pass(ws):
    r = run(["-m", "pytest", "-q", "-p", "no:cacheprovider"], ws, timeout=300)
    assert r.returncode == 0, "pytest failed or found no tests: " + (r.stdout + r.stderr).strip()[-200:]


def has_readme(ws):
    assert (ws / "README.md").is_file(), "no README.md"


def done():
    print(f"SCORE {sum(results)}/{len(results)}")
    sys.exit(0 if all(results) else 1)
