import json
from pathlib import Path

from mini_agent.docs_to_json import build_spec, main, parse_markdown, parse_table, parse_views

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
