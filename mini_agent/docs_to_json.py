"""Turn the architecture markdown files into one JSON spec for the agent.

Plain parsing, no LLM: free, and the same input always gives the same output.
"""
import json
import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE = re.compile(r"^```\s*(\w*)\s*$")
DIAGRAM_ITEM = re.compile(r"^\d+\.\s+(\w+)\s+[—-]+\s+(.*)$")  # e.g. "2. Class — Logic View: Class Diagram"
UML_NAME = re.compile(r"@startuml\s+(\S+)")


def read_lines(path):
    return Path(path).read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")


def parse_table(rows):
    """Markdown table lines -> {"columns": [...], "rows": [[...], ...]}."""
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    # skip the |---|---| separator line
    body = [r for r in cells[1:] if not all(set(c) <= set("-: ") for c in r)]
    return {"columns": cells[0], "rows": body}


def parse_markdown(lines):
    """Split a markdown doc into sections with text, tables and code blocks."""
    sections = []
    current = {"title": "Preamble", "level": 0, "text": [], "tables": [], "code": []}
    seen_code = set()
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = FENCE.match(line.strip())
        heading = HEADING.match(line)

        if fence:
            lang, body = fence.group(1), []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            code = "\n".join(body).strip()
            # the docs repeat some blocks (e.g. section L), keep only the first copy
            if code and code not in seen_code:
                seen_code.add(code)
                current["code"].append({"lang": lang, "code": code})
        elif heading:
            sections.append(current)
            current = {"title": heading.group(2).strip(), "level": len(heading.group(1)),
                       "text": [], "tables": [], "code": []}
        elif line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            current["tables"].append(parse_table(rows))
            continue
        elif line.strip():
            current["text"].append(line.strip())
        i += 1

    sections.append(current)
    # empty headings are kept (they show the structure), empty keys are dropped
    out = []
    for s in sections:
        if s["level"] == 0 and not (s["text"] or s["tables"] or s["code"]):
            continue
        item = {"title": s["title"], "level": s["level"]}
        if s["text"]:
            item["text"] = s["text"]
        if s["tables"]:
            item["tables"] = s["tables"]
        if s["code"]:
            item["code"] = s["code"]
        out.append(item)
    return out


def parse_views(lines):
    """Pull every PlantUML diagram out of the views file, grouped by view."""
    diagrams = []
    view, kind, title = None, None, None
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        heading = HEADING.match(line)
        item = DIAGRAM_ITEM.match(line)
        if heading:
            view = heading.group(2).strip()
        elif item:
            kind, title = item.group(1), item.group(2).strip()
        elif FENCE.match(line) and "plantuml" in line:
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i].rstrip())
                i += 1
            uml = "\n".join(body).strip()
            name = UML_NAME.search(uml)
            diagrams.append({
                "name": name.group(1) if name else f"Diagram{len(diagrams) + 1}",
                "view": view,
                "kind": kind,
                "title": title,
                "plantuml": uml,
            })
        i += 1
    return diagrams


def build_spec(doc_path, view_path):
    return {
        "sources": [Path(doc_path).name, Path(view_path).name],
        "architecture": parse_markdown(read_lines(doc_path)),
        "diagrams": parse_views(read_lines(view_path)),
    }


def main(argv):
    if len(argv) != 4 or argv[2] != "-o":
        print("usage: python -m mini_agent.docs_to_json <Architecture_Documentation.md> <Architecture_View.md> -o spec.json")
        return 1
    spec = build_spec(argv[0], argv[1])
    Path(argv[3]).write_text(json.dumps(spec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {argv[3]}: {len(spec['architecture'])} sections, {len(spec['diagrams'])} diagrams")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
