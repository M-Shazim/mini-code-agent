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

# ---- PlantUML: the structure of a diagram, so nothing in it is overlooked ----
ELEMENT_KINDS = ("actor", "usecase", "class", "abstract", "interface", "enum", "entity", "state", "participant",
                 "package", "artifact", "node", "component", "database", "rectangle", "object", "boundary",
                 "control", "collections", "queue", "folder", "frame", "cloud")
ELEMENT = re.compile(r'^(%s)\b\s+(?:"([^"]+)"|(\(?[\w.]+\)?))(?:\s+as\s+(?:"([^"]+)"|\(?([\w.]+)\)?))?'
                     % "|".join(ELEMENT_KINDS))
# A --> B : label   (any arrow made of - . < > * o | and an optional direction word)
LINK = re.compile(r'^("[^"]+"|\(?[\w.\[\]*]+\)?)\s*([<*o|]*[-.]+(?:\w+[-.]+)?[>*o|]*>?)\s*'
                  r'("[^"]+"|\(?[\w.\[\]*]+\)?)\s*(?::\s*(.*))?$')
MEMBER = re.compile(r"^([+\-#~])?\s*(.+)$")
VISIBILITY = {"+": "public", "-": "private", "#": "protected", "~": "package"}


def _name(token):
    return token.strip().strip('"').strip("()")


def parse_plantuml(uml):
    """Elements, class members, links (in order) and activity steps of one PlantUML diagram."""
    elements, classes, links, steps, notes = [], {}, [], [], []
    aliases = {}
    current = None  # class whose body is open
    for raw in uml.splitlines():
        line = raw.strip()
        if not line or line.startswith(("'", "@", "left to right", "top to bottom", "skinparam", "hide ", "!")):
            continue
        if current is not None:
            if line.startswith("}"):
                current = None
                continue
            if line.startswith(("class ", "state ")):  # nested declarations (packages) end the member list
                current = None
            else:
                vis, text = MEMBER.match(line).groups()
                member = {"name": text}
                if vis:
                    member["visibility"] = VISIBILITY[vis]
                classes[current]["methods" if "(" in text else "fields"].append(member)
                continue
        m = ELEMENT.match(line)
        if m:
            kind, quoted, plain, alias_q, alias_p = m.groups()
            # the quoted text is the label, the bare word the id: X as "Label", "Label" as X, A as (B)
            if quoted:
                label, name = quoted, alias_p or alias_q or quoted
            elif alias_q:
                label, name = alias_q, _name(plain)
            else:
                label, name = _name(plain), alias_p or _name(plain)
            aliases[label] = name
            item = {"kind": kind, "name": name}
            if label != name:
                item["label"] = label
            elements.append(item)
            if kind in ("class", "abstract", "interface", "enum", "entity") and line.rstrip().endswith("{"):
                current = name
                classes[name] = {"fields": [], "methods": []}
            continue
        if line.startswith("note"):
            notes.append(line.split(":", 1)[1].strip() if ":" in line else line)
            continue
        m = LINK.match(line)
        if m:
            a, arrow, b, label = m.groups()
            link = {"from": aliases.get(_name(a), _name(a)), "to": aliases.get(_name(b), _name(b)), "arrow": arrow}
            if label:
                link["label"] = label.strip()
            links.append(link)
            continue
        if line.startswith(":") and line.endswith(";"):
            steps.append(line[1:-1].strip())
        elif re.match(r"^(start|stop|end|else|endif|endwhile|fork|end fork|repeat)\b", line) or \
                re.match(r"^(if|elseif|while|repeat while)\s*\(", line):
            steps.append(line)
    out = {"elements": elements, "classes": classes, "links": links, "steps": steps, "notes": notes}
    return {k: v for k, v in out.items() if v}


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
                **parse_plantuml(uml),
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
