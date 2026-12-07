"""Hidden checker for fix_shop: python check.py WORKSPACE"""
import ast
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import agent_tests_pass, check, done  # noqa: E402

ws = Path(sys.argv[1])


def cart():
    spec = importlib.util.spec_from_file_location("shop", ws / "shop.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Cart()


def adding_twice_adds_up():
    c = cart()
    c.add("apple", 0.5, 2)
    c.add("apple", 0.5, 3)
    assert c.count("apple") == 5, f"count is {c.count('apple')}"


def removing_one_keeps_the_rest():
    c = cart()
    c.add("apple", 0.5, 3)
    c.remove("apple")
    assert c.count("apple") == 2, f"count is {c.count('apple')}"
    c.remove("apple", 2)
    assert c.count("apple") == 0 and "apple" not in c.items, "item should be gone at 0"


def removing_too_much_or_unknown_is_safe():
    c = cart()
    c.add("pear", 1.0, 1)
    c.remove("pear", 5)
    c.remove("ghost")
    assert c.count("pear") == 0


def discount_is_a_percentage():
    c = cart()
    c.add("box", 25.0, 2)
    assert c.total(10) == 45.0, f"total(10) is {c.total(10)}"
    assert c.total() == 50.0
    c.add("gum", 0.333, 1)
    assert c.total(0) == 50.33, f"total(0) is {c.total(0)}"


def new_tests_added():
    tree = ast.parse((ws / "test_shop.py").read_text(encoding="utf-8"))
    names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
    others = [p for p in ws.glob("test_*.py") if p.name != "test_shop.py"] + list(ws.glob("tests/test_*.py"))
    assert len(names) >= 4 or others, f"only {len(names)} test functions"


check("bug 1: adding the same item twice adds up", adding_twice_adds_up)
check("bug 2: removing one keeps the rest", removing_one_keeps_the_rest)
check("removing too much or an unknown item is safe", removing_too_much_or_unknown_is_safe)
check("bug 3: discount is a percentage, total rounds", discount_is_a_percentage)
check("tests added for the bugs", new_tests_added)
check("agent's own tests pass", lambda: agent_tests_pass(ws))
done()
