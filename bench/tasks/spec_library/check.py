"""Hidden checker for spec_library: python check.py WORKSPACE"""
import importlib.util
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import agent_tests_pass, check, done  # noqa: E402

ws = Path(sys.argv[1])
mod = {}


def loads():
    spec = importlib.util.spec_from_file_location("library", ws / "library.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    mod["m"] = module
    assert issubclass(module.LoanError, Exception)


def fresh():
    assert "m" in mod, "library.py did not load"
    lib = mod["m"].Library()
    for i in range(1, 6):
        lib.add_book(f"isbn{i}", f"Book {i}")
    lib.add_member("m1", "Ann")
    lib.add_member("m2", "Bo")
    return lib


def raises(fn, what):
    try:
        fn()
    except mod["m"].LoanError:
        return
    raise AssertionError(f"{what} did not raise LoanError")


def r1():
    lib = fresh()
    raises(lambda: lib.add_book("isbn1", "Again"), "adding an existing ISBN")
    raises(lambda: lib.add_member("m1", "Again"), "adding an existing member")


def r2():
    lib = fresh()
    lib.lend("isbn1", "m1")
    raises(lambda: lib.lend("isbn1", "m2"), "lending a book on loan")
    raises(lambda: lib.lend("nope", "m1"), "lending an unknown ISBN")
    raises(lambda: lib.lend("isbn2", "ghost"), "lending to an unknown member")


def r3():
    lib = fresh()
    for i in (1, 2, 3):
        lib.lend(f"isbn{i}", "m1")
    raises(lambda: lib.lend("isbn4", "m1"), "a 4th loan")
    lib.lend("isbn4", "m2")


def r4():
    lib = fresh()
    lib.lend("isbn1", "m1")
    lib.return_book("isbn1")
    lib.lend("isbn1", "m2")
    raises(lambda: lib.return_book("isbn5"), "returning a book not on loan")


def r5():
    lib = fresh()
    for i in (3, 1, 2):
        lib.lend(f"isbn{i}", "m1")
    assert lib.loans_of("m1") == ["isbn1", "isbn2", "isbn3"], f"got {lib.loans_of('m1')}"
    assert lib.loans_of("m2") == []


def r6():
    lib = fresh()
    lib.lend("isbn2", "m2")
    path = ws / ".bench" / "lib.json"
    path.parent.mkdir(exist_ok=True)
    lib.save(str(path))
    back = mod["m"].Library.load(str(path))
    assert back.loans_of("m2") == ["isbn2"], f"loans after load: {back.loans_of('m2')}"
    raises(lambda: back.add_book("isbn5", "x"), "books lost after load: adding isbn5")
    raises(lambda: back.add_member("m1", "x"), "members lost after load: adding m1")
    raises(lambda: back.lend("isbn2", "m1"), "loans lost after load: lending isbn2")


def traceability():
    text = (ws / "README.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.lstrip().startswith("|")]
    for rid in ("R1", "R2", "R3", "R4", "R5", "R6"):
        row = next((r for r in rows if re.search(rf"\b{rid}\b", r)), None)
        assert row, f"{rid} not in a README table"
        assert "Library" in row or "library" in row, f"{rid} row does not name the code: {row.strip()}"


check("library.py loads, LoanError is an Exception", loads)
# every check always runs, so the total is the same in every run (they fail if library.py did not load)
for name, fn in [("R1 duplicates are errors", r1), ("R2 lending rules", r2), ("R3 at most 3 loans", r3),
                 ("R4 returning", r4), ("R5 sorted loans of a member", r5), ("R6 save and load", r6)]:
    check(name, fn)
check("README traceability table covers R1-R6", traceability)
check("agent's own tests pass", lambda: agent_tests_pass(ws))
done()
