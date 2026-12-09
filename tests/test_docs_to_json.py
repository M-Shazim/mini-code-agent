import json
from pathlib import Path

from mini_agent.docs_to_json import build_spec, main, parse_markdown, parse_table, parse_views, read_lines

EXAMPLE = Path(__file__).parent.parent / "examples" / "space_fractions"
DOC = EXAMPLE / "Architecture_Documentation.md"
VIEW = EXAMPLE / "Architecture_View.md"


def test_parse_table():
    rows = ["| ID | Name |", "| --- | --- |", "| FR-1 | Play game |"]
    assert parse_table(rows) == {"columns": ["ID", "Name"], "rows": [["FR-1", "Play game"]]}


def test_sections_code_and_duplicates():
    lines = [
        "# A. Intro", "hello", "```sql", "CREATE TABLE t (id INT);", "```",
        "# B. Again", "```sql", "CREATE TABLE t (id INT);", "```",
    ]
    sections = parse_markdown(lines)
    assert [s["title"] for s in sections] == ["A. Intro", "B. Again"]
    assert sections[0]["code"] == [{"lang": "sql", "code": "CREATE TABLE t (id INT);"}]
    assert "code" not in sections[1]  # duplicate block dropped


def test_views_keep_kind_for_second_diagram():
    lines = [
        "## ProcessView", "6. Sequence — Process View: Sequence Diagram",
        "```plantuml", "@startuml Seq1", "A->>B: hi", "@enduml", "```",
        "```plantuml", "@startuml Seq2", "B->>A: bye", "@enduml", "```",
    ]
    diagrams = parse_views(lines)
    assert [d["name"] for d in diagrams] == ["Seq1", "Seq2"]
    assert all(d["kind"] == "Sequence" and d["view"] == "ProcessView" for d in diagrams)


def test_space_fractions_example():
    spec = build_spec(DOC, VIEW)
    assert len(spec["diagrams"]) == 13
    names = {d["name"] for d in spec["diagrams"]}
    assert {"UseCaseDiagram", "ClassDiagram", "StateDiagram", "ContainerDiagram"} <= names
    titles = [s["title"] for s in spec["architecture"]]
    assert "B. Traceability & Rationale" in titles


def test_cli_writes_json(tmp_path):
    out = tmp_path / "spec.json"
    assert main([str(DOC), str(VIEW), "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["sources"] == [DOC.name, VIEW.name]
    assert main(["only-one-arg"]) == 1


def test_plantuml_structure():
    from mini_agent.docs_to_json import parse_plantuml
    uc = parse_plantuml('actor EndUser as "End User"\nusecase "Play Game" as (PlayGame)\nEndUser -- (PlayGame)\n'
                        '"End User" --> (PlayGame)')
    assert {"kind": "actor", "name": "EndUser", "label": "End User"} in uc["elements"]
    assert {"kind": "usecase", "name": "PlayGame", "label": "Play Game"} in uc["elements"]
    assert [(l["from"], l["to"]) for l in uc["links"]] == [("EndUser", "PlayGame")] * 2
    cls = parse_plantuml("class Game {\n  - score: int\n  + play(): void\n}\nclass User\nUser --* Game")
    assert cls["classes"]["Game"] == {"fields": [{"name": "score: int", "visibility": "private"}],
                                      "methods": [{"name": "play(): void", "visibility": "public"}]}
    assert cls["links"] == [{"from": "User", "to": "Game", "arrow": "--*"}]
    st = parse_plantuml("state Playing\n[*] --> Playing\nPlaying --> Paused : pause()")
    assert st["links"][1] == {"from": "Playing", "to": "Paused", "arrow": "-->", "label": "pause()"}
    act = parse_plantuml("start\n:play game;\nif (over?) then (yes)\n:stop it;\nendif\nstop")
    assert act["steps"] == ["start", "play game", "if (over?) then (yes)", "stop it", "endif", "stop"]
    seq = parse_plantuml("participant A\nA->>B: hello\nnote right of B: Scenario: X")
    assert seq["links"][0]["label"] == "hello" and seq["notes"] == ["Scenario: X"]


def test_every_example_diagram_gets_structure():
    for d in parse_views(read_lines(VIEW)):
        assert d.get("elements") or d.get("steps"), d["name"]
