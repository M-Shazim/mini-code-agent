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
    assert cls["links"] == [{"from": "User", "to": "Game", "arrow": "--*", "type": "composition"}]
    st = parse_plantuml("state Playing\n[*] --> Playing\nPlaying --> Paused : pause()")
    assert st["links"][1] == {"from": "Playing", "to": "Paused", "arrow": "-->", "label": "pause()"}
    act = parse_plantuml("start\n:play game;\nif (over?) then (yes)\n:stop it;\nendif\nstop")
    assert act["steps"] == ["start", "play game", "if (over?) then (yes)", "stop it", "endif", "stop"]
    seq = parse_plantuml("participant A\nA->>B: hello\nnote right of B: Scenario: X")
    assert seq["links"][0]["label"] == "hello" and seq["notes"] == ["Scenario: X"]


def test_every_example_diagram_gets_structure():
    for d in parse_views(read_lines(VIEW)):
        assert d.get("elements") or d.get("steps"), d["name"]


def test_plantuml_more_syntax():
    from mini_agent.docs_to_json import parse_plantuml
    d = parse_plantuml('''
package Core {
  abstract class Shape <<model>> {
    # area(): float
  }
  interface Drawable
}
[Renderer] as R
() "REST API" as API
Shape "1" *-- "many" Point : has
Circle --|> Shape
Circle ..|> Drawable
R ..> API : calls
Shape : +name: string
Idle : waiting for input
alt valid
  A -> B : ok
else invalid
  A -> B : error
end
B <-- C : reply
note over A
  two lines
end note
something odd here
''')
    el = {e["name"]: e for e in d["elements"]}
    assert el["Shape"]["kind"] == "abstract class" and el["Shape"]["in"] == "Core" and el["Shape"]["stereotype"] == "model"
    assert el["R"] == {"kind": "component", "name": "R", "label": "Renderer"}
    assert el["API"]["kind"] == "interface" and el["Idle"]["description"] == "waiting for input"
    assert d["classes"]["Shape"] == {"fields": [{"name": "name: string", "visibility": "public"}],
                                     "methods": [{"name": "area(): float", "visibility": "protected"}]}
    links = d["links"]
    assert links[0] | {} == {"from": "Shape", "to": "Point", "arrow": "*--", "type": "composition",
                             "from_multiplicity": "1", "to_multiplicity": "many", "label": "has"}
    assert [l.get("type") for l in links[1:4]] == ["extends", "implements", "dependency"]
    assert links[4]["group"] == "alt valid" and links[5]["group"] == "else invalid"
    assert (links[6]["from"], links[6]["to"]) == ("C", "B")  # B <-- C means C sends to B
    assert d["notes"] == ["two lines"] and d["other"] == ["something odd here"]


def test_mermaid_diagrams():
    from mini_agent.docs_to_json import parse_mermaid
    flow = parse_mermaid("flowchart TD\n  A[Start] --> B{Valid?}\n  B -->|yes| C(Save)\n  B -- no --> A\n"
                         "  subgraph Admin\n  D[Edit] --> C & A\n  end")
    assert flow["type"] == "flowchart"
    assert {e["name"]: (e["kind"], e.get("label")) for e in flow["elements"]} == {
        "A": ("node", "Start"), "B": ("decision", "Valid?"), "C": ("node", "Save"), "D": ("node", "Edit")}
    assert [(l["from"], l["to"], l.get("label")) for l in flow["links"]] == [
        ("A", "B", None), ("B", "C", "yes"), ("B", "A", "no"), ("D", "C", None), ("D", "A", None)]
    assert flow["links"][3]["group"] == "Admin"

    seq = parse_mermaid("sequenceDiagram\n  participant U as User\n  U->>G: play()\n  loop each question\n"
                        "  G-->>U: show\n  end")
    assert seq["type"] == "sequence" and seq["elements"][0] == {"kind": "participant", "name": "U", "label": "User"}
    assert seq["links"][1]["group"] == "loop each question"

    st = parse_mermaid("stateDiagram-v2\n  [*] --> Playing\n  Playing --> Paused : pause\n  Paused --> [*]")
    assert [(l["from"], l["to"]) for l in st["links"]] == [("[*]", "Playing"), ("Playing", "Paused"), ("Paused", "[*]")]

    cls = parse_mermaid("classDiagram\n  class Game {\n    +int score\n    +play() void\n  }\n  Game <|-- Quiz\n"
                        "  Game : +reset()")
    assert cls["classes"]["Game"]["methods"] == [{"name": "play() void", "visibility": "public"},
                                                 {"name": "reset()", "visibility": "public"}]
    assert cls["links"][0]["type"] == "extends"

    er = parse_mermaid("erDiagram\n  USER ||--o{ SCORE : earns\n  USER {\n    string name PK\n  }")
    assert er["links"][0]["to_multiplicity"] == "zero or more"
    assert er["classes"]["USER"]["fields"] == [{"name": "name: string", "key": "PK"}]
    assert parse_mermaid("pie\n  \"a\" : 1") == {"type": "pie"}


def test_spec_from_files_with_mixed_diagrams(tmp_path):
    a = tmp_path / "design.md"
    a.write_text("# Design\nText.\n\n```mermaid\nstateDiagram-v2\n[*] --> On\n```\n\n"
                 "## Flow\n@startuml Flow\nstart\n:go;\nstop\n@enduml\n")
    b = tmp_path / "req.md"
    b.write_text("# Requirements\n| ID | Text |\n|---|---|\n| R1 | Works |\n")
    spec = build_spec(b, a)
    assert [(d["name"], d["kind"]) for d in spec["diagrams"]] == [("Diagram1", "State"), ("Flow", "Activity")]
    assert "source" not in spec["diagrams"][0]  # all from one file
    assert spec["diagrams"][1]["steps"] == ["start", "go", "stop"]
    assert [s["source"] for s in spec["architecture"]] == ["req.md", "design.md"]  # "Flow" holds only a diagram
    assert spec["diagrams"][1]["view"] == "Flow"
    assert spec["architecture"][1]["diagrams"] == ["Diagram1"]
