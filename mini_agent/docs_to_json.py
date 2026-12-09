"""Turn architecture markdown files into one JSON spec for the agent.

Plain parsing, no LLM: free, and the same input always gives the same output.
Text becomes sections, tables and code blocks. Diagrams (PlantUML or Mermaid, wherever they are) also get
their structure: elements, class members, links in order, activity steps, notes. Lines the parser does not
understand are listed under "other", so nothing is dropped without notice; the source text is kept too.
"""
import json
import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE = re.compile(r"^```\s*([\w-]*)\s*$")
DIAGRAM_ITEM = re.compile(r"^\d+\.\s+(\w+)\s+[—-]+\s+(.*)$")  # e.g. "2. Class — Logic View: Class Diagram"
UML_NAME = re.compile(r"@startuml\s+(\S+)")
DIAGRAM_LANGS = {"plantuml", "puml", "uml", "mermaid"}
MERMAID_TYPES = ("classDiagram", "stateDiagram", "sequenceDiagram", "flowchart", "graph", "erDiagram")

# ---------------- PlantUML (and the Mermaid class / state / sequence syntax, which is close to it) ----------------

ELEMENT_KINDS = ("actor", "usecase", "class", "abstract class", "abstract", "interface", "enum", "entity",
                 "annotation", "state", "participant", "package", "namespace", "artifact", "node", "component",
                 "database", "rectangle", "object", "boundary", "control", "collections", "queue", "folder",
                 "frame", "cloud", "card", "file", "storage", "agent", "person", "system", "container")
CLASS_KINDS = {"class", "abstract class", "abstract", "interface", "enum", "entity", "annotation", "object"}
ELEMENT = re.compile(r'^(%s)\s+(?:"([^"]+)"|(\(?[\w.:~<>-]+\)?))(?:\s+as\s+(?:"([^"]+)"|\(?([\w.]+)\)?))?'
                     r'\s*(<<[^>]+>>)?' % "|".join(k.replace(" ", r"\s+") for k in ELEMENT_KINDS))
SHORT_COMPONENT = re.compile(r'^\[([^\]]+)\](?:\s+as\s+(\w+))?$')        # [Game Engine] as GE
SHORT_INTERFACE = re.compile(r'^\(\)\s+"?([^"]+?)"?(?:\s+as\s+(\w+))?$')  # () "REST API" as API
SHORT_USECASE = re.compile(r'^\(([^)]+)\)(?:\s+as\s+(\w+))?$')            # (Play Game) as PG
END = r'(\[\*\]|\(\*\)|\[[^\]]+\]|"[^"]+"|\([^)]+\)|[\w.:]+)'
ARROW = r'(<\|?|<<|[*o+#x}])?([-.=]+(?:\[[^\]]*\]|left|right|up|down|le|ri|do|l|r|u|d)?[-.=]*)(\|?>>?|[*o+#x{>])?'
LINK = re.compile(r'^%s\s*(?:"([^"]*)")?\s*%s\s*(?:"([^"]*)")?\s*%s\s*(?::\s*(.*))?$' % (END, ARROW, END))
MEMBER_LINE = re.compile(r'^([\w.]+)\s*:\s*(.+)$')  # Game : +play()   or   Playing : waiting for input
MEMBER = re.compile(r"^([+\-#~])?\s*(.+)$")
VISIBILITY = {"+": "public", "-": "private", "#": "protected", "~": "package"}
GROUP_START = re.compile(r'^(alt|else|opt|loop|par|and|critical|break|group|rect|region)\b\s*(.*)$', re.I)
STEP = re.compile(r'^(start|stop|end|kill|detach|else|endif|endwhile|end fork|end split|fork again|fork|split again|'
                  r'split|repeat|end repeat|backward)\b|^(if|elseif|while|repeat while|switch|case)\s*\(|^\|.+\|$')
IGNORE = ("'", "@", "left to right", "top to bottom", "skinparam", "hide ", "show ", "!", "autonumber",
          "activate", "deactivate", "destroy", "create ", "header", "footer", "legend", "endlegend", "scale",
          "newpage", "...", "|||", "==", "%%", "direction ", "title ", "caption ", "return", "style ", "classDef",
          "linkStyle", "click ", "box", "end box")


def _name(token):
    token = token.strip()
    if token in ("[*]", "(*)"):
        return token
    return token.strip('"').strip("[]").strip("()").strip()


def _relation(head, body, tail):
    """What a class-style arrow means, for the arrows that have a fixed meaning."""
    ends = (head or "") + (tail or "")
    if "|" in ends and ("<" in ends or ">" in ends):
        return "implements" if "." in body else "extends"
    if "*" in ends:
        return "composition"
    if "o" in ends:
        return "aggregation"
    if "." in body and ">" in ends:
        return "dependency"
    return None


def _member(text):
    vis, text = MEMBER.match(text).groups()
    return ("methods" if "(" in text else "fields"), {"name": text} | ({"visibility": VISIBILITY[vis]} if vis else {})


def parse_plantuml(uml, mermaid=False):
    """Elements, class members, links (in order), activity steps and notes of one diagram.
    mermaid=True reads Mermaid's class, state and sequence syntax (`A as Label` means id A)."""
    elements, classes, links, steps, notes, other = [], {}, [], [], [], []
    aliases, descriptions = {}, {}
    containers = []  # open blocks: ("class", name) collects members, ("box", name) nests elements, ("group", label)
    lines = iter(uml.splitlines())
    for raw in lines:
        line = raw.strip()
        if mermaid and line.endswith(";") and not line.startswith(":"):
            line = line[:-1].rstrip()
        if not line or line.startswith(IGNORE) or line.startswith(MERMAID_TYPES):
            continue
        open_class = containers[-1][1] if containers and containers[-1][0] == "class" else None
        if line.startswith("}") or (line == "end" and containers and containers[-1][0] == "group"):
            if containers:
                containers.pop()
            continue
        if open_class:
            kind, member = _member(line)
            classes[open_class][kind].append(member)
            continue
        low = line.lower()
        if low.startswith(("note", "rnote", "hnote")):
            if ":" in line:
                notes.append(line.split(":", 1)[1].strip())
            else:  # note over A ... end note
                body = []
                for more in lines:
                    if more.strip().lower() in ("end note", "endnote", "end rnote", "end hnote"):
                        break
                    body.append(more.strip())
                notes.append(" ".join(b for b in body if b))
            continue
        m = GROUP_START.match(line)
        if m and not LINK.match(line):
            word, label = m.group(1).lower(), m.group(2).strip()
            in_group = containers and containers[-1][0] == "group"
            if word in ("else", "and") and in_group:  # next branch of alt / par
                containers[-1] = ("group", f"{word} {label}".strip())
                continue
            if word not in ("else", "and"):  # an activity diagram's else is a step, below
                containers.append(("group", f"{word} {label}".strip()))
                continue
        m = ELEMENT.match(line)
        if m:
            kind, quoted, plain, alias_q, alias_p, stereo = m.groups()
            kind = " ".join(kind.split())
            # the quoted text is the label, the bare word the id: X as "Label", "Label" as X, A as (B)
            if quoted:
                label, name = quoted, alias_p or alias_q or quoted
            elif alias_q:
                label, name = alias_q, _name(plain)
            elif alias_p and mermaid:
                label, name = alias_p, _name(plain)  # Mermaid: participant A as Alice
            else:
                label, name = _name(plain), alias_p or _name(plain)
            aliases[label] = name
            item = {"kind": kind, "name": name}
            if label != name:
                item["label"] = label
            if stereo:
                item["stereotype"] = stereo.strip("<>")
            parent = next((c[1] for c in reversed(containers) if c[0] == "box"), None)
            if parent:
                item["in"] = parent
            elements.append(item)
            if kind in CLASS_KINDS:
                classes.setdefault(name, {"fields": [], "methods": []})
            if line.rstrip().endswith("{"):
                containers.append(("class" if kind in CLASS_KINDS else "box", name))
            continue
        for pattern, kind in ((SHORT_COMPONENT, "component"), (SHORT_INTERFACE, "interface"),
                              (SHORT_USECASE, "usecase")):
            m = pattern.match(line)
            if m:
                label, name = m.group(1).strip(), m.group(2) or m.group(1).strip()
                aliases[label] = name
                elements.append({"kind": kind, "name": name} | ({"label": label} if label != name else {}))
                break
        else:
            m = LINK.match(line)
            if m:
                a, card_a, head, body, tail, card_b, b, label = m.groups()
                link = {"from": aliases.get(_name(a), _name(a)), "to": aliases.get(_name(b), _name(b)),
                        "arrow": f"{head or ''}{body}{tail or ''}"}
                if head and head.startswith("<") and not tail:  # A <-- B: it goes from B to A
                    link["from"], link["to"] = link["to"], link["from"]
                    card_a, card_b = card_b, card_a
                kind = _relation(head, body, tail)
                if kind:
                    link["type"] = kind
                if card_a:
                    link["from_multiplicity"] = card_a
                if card_b:
                    link["to_multiplicity"] = card_b
                if label:
                    link["label"] = label.strip()
                group = " / ".join(c[1] for c in containers if c[0] == "group")
                if group:
                    link["group"] = group
                links.append(link)
                continue
            m = MEMBER_LINE.match(line)
            if m and not line.startswith(":"):
                target, text = aliases.get(m.group(1), m.group(1)), m.group(2).strip()
                if target in classes or "(" in text or text[:1] in VISIBILITY:
                    kind, member = _member(text)
                    classes.setdefault(target, {"fields": [], "methods": []})[kind].append(member)
                else:
                    descriptions.setdefault(target, []).append(text)
                continue
            if line.startswith(":") and line.endswith((";", "|", "<", ">", "]", "}", "/")):
                steps.append(line[1:-1].strip())
            elif STEP.match(line):
                steps.append(line)
            elif line != "{":
                other.append(line)
    for item in elements:
        if item["name"] in descriptions:
            item["description"] = " ".join(descriptions.pop(item["name"]))
    for name, text in descriptions.items():  # described but never declared (states often are)
        elements.append({"kind": "state", "name": name, "description": " ".join(text)})
    classes = {k: v for k, v in classes.items() if v["fields"] or v["methods"]}
    out = {"elements": elements, "classes": classes, "links": links, "steps": steps, "notes": notes,
           "other": other[:50]}
    return {k: v for k, v in out.items() if v}


# ---------------- Mermaid flowcharts and ER diagrams ----------------

NODE = re.compile(r'^([\w-]+)\s*(?:\[\[(.+?)\]\]|\[\((.+?)\)\]|\(\((.+?)\)\)|\(\[(.+?)\]\)|\[/(.+?)/\]|'
                  r'\[(.+?)\]|\((.+?)\)|\{\{(.+?)\}\}|\{(.+?)\}|>(.+?)\])?(?::::\w+)?$')
EDGE = re.compile(r'\s*(<?(?:-{2,}|={2,}|-\.+-?)(?:>|o|x)?|~~~)\s*(?:\|([^|]*)\|)?\s*')
EDGE_TEXT = re.compile(r'(--|==|-\.)\s+([^-=>|][^>|]*?)\s+(-->|==>|\.->|---|-\.-)')
ER_LINK = re.compile(r'^([\w-]+)\s+([|}o]{1,2})(--|\.\.)([|{o]{1,2})\s+([\w-]+)\s*:\s*(.+)$')
ER_SIDE = {"||": "exactly one", "|o": "zero or one", "o|": "zero or one", "}|": "one or more",
           "|{": "one or more", "}o": "zero or more", "o{": "zero or more"}


def _flow_node(text, elements, seen):
    m = NODE.match(text.strip())
    if not m:
        return text.strip()
    name, labels = m.group(1), [g for g in m.groups()[1:] if g]
    if name not in seen:
        seen[name] = {"kind": "decision" if "{" in text else "node", "name": name}
        elements.append(seen[name])
    if labels and "label" not in seen[name]:
        seen[name]["label"] = labels[0].strip('"')
    return name


def parse_flowchart(text):
    elements, links, other, seen, groups = [], [], [], {}, []
    for raw in text.splitlines()[1:]:
        line = raw.strip().rstrip(";")
        if not line or line.startswith(IGNORE):
            continue
        if line.startswith("subgraph"):
            groups.append(line.split(None, 1)[1] if " " in line else "")
            continue
        if line == "end":
            if groups:
                groups.pop()
            continue
        line = EDGE_TEXT.sub(lambda m: f"{m.group(3)}|{m.group(2)}|", line)
        parts = EDGE.split(line)
        if len(parts) >= 4:  # node, arrow, label, node, arrow, label, node ...
            names = [[_flow_node(n, elements, seen) for n in part.split("&")] for part in parts[0::3]]
            for i, (arrow, label) in enumerate(zip(parts[1::3], parts[2::3])):
                for a in names[i]:
                    for b in names[i + 1]:
                        link = {"from": a, "to": b, "arrow": arrow}
                        if label:
                            link["label"] = label.strip().strip('"')
                        if groups:
                            link["group"] = groups[-1]
                        links.append(link)
        elif NODE.match(line):
            name = _flow_node(line, elements, seen)
            if groups:
                seen[name]["in"] = groups[-1]
        else:
            other.append(line)
    out = {"elements": elements, "links": links, "other": other[:50]}
    return {k: v for k, v in out.items() if v}


def parse_er(text):
    classes, links, other, entity = {}, [], [], None
    for raw in text.splitlines()[1:]:
        line = raw.strip()
        if not line or line.startswith(IGNORE):
            continue
        if entity:
            if line.startswith("}"):
                entity = None
                continue
            parts = line.split()
            if len(parts) >= 2:
                field = {"name": f"{parts[1]}: {parts[0]}"}
                keys = [p.strip(",") for p in parts[2:] if p.strip(",") in ("PK", "FK", "UK")]
                if keys:
                    field["key"] = " ".join(keys)
                classes[entity]["fields"].append(field)
            continue
        m = re.match(r'^([\w-]+)\s*\{$', line)
        if m:
            entity = m.group(1)
            classes.setdefault(entity, {"fields": [], "methods": []})
            continue
        m = ER_LINK.match(line)
        if m:
            a, left, body, right, b, label = m.groups()
            links.append({"from": a, "to": b, "arrow": left + body + right, "label": label.strip().strip('"'),
                          "from_multiplicity": ER_SIDE.get(left, left), "to_multiplicity": ER_SIDE.get(right, right)})
            for name in (a, b):
                classes.setdefault(name, {"fields": [], "methods": []})
        else:
            other.append(line)
    out = {"elements": [{"kind": "entity", "name": n} for n in classes],
           "classes": {k: v for k, v in classes.items() if v["fields"]}, "links": links, "other": other[:50]}
    return {k: v for k, v in out.items() if v}


def parse_mermaid(text):
    first = next((l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("%%")), "")
    kind = first.split()[0] if first else ""
    if kind in ("flowchart", "graph"):
        return {"type": "flowchart", **parse_flowchart(text)}
    if kind == "erDiagram":
        return {"type": "er", **parse_er(text)}
    if kind.startswith(("classDiagram", "stateDiagram", "sequenceDiagram")):
        return {"type": kind.split("-")[0].replace("Diagram", ""), **parse_plantuml(text, mermaid=True)}
    return {"type": kind or "unknown"}  # gantt, pie, mindmap...: nothing to pull out, the source is kept


def guess_kind(d):
    """The diagram kind when the document does not name it."""
    kinds = {e["kind"] for e in d.get("elements", [])}
    links = d.get("links", [])
    mermaid_kinds = {"class": "Class", "state": "State", "sequence": "Sequence", "flowchart": "Activity", "er": "Data"}
    if d.get("type") in mermaid_kinds:
        return mermaid_kinds[d["type"]]
    if "usecase" in kinds:
        return "UseCase"
    if "state" in kinds or any(l["from"] == "[*]" for l in links):
        return "State"
    if d.get("classes") or "class" in kinds:
        return "Class"
    if d.get("steps") and not links:
        return "Activity"
    if kinds & {"participant", "actor"} and any(l.get("label") for l in links):
        return "Sequence"
    if kinds & {"component", "artifact", "interface"}:
        return "Component"
    if kinds & {"node", "cloud", "database"}:
        return "Deployment"
    return None


# ---------------- markdown ----------------

def read_lines(path):
    return Path(path).read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")


def parse_table(rows):
    """Markdown table lines -> {"columns": [...], "rows": [[...], ...]}."""
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    # skip the |---|---| separator line
    body = [r for r in cells[1:] if not all(set(c) <= set("-: ") for c in r)]
    return {"columns": cells[0], "rows": body}


def _is_mermaid(code, lang):
    return lang == "mermaid" or (not code.startswith("@start") and code.split()[:1] != [] and
                                 code.split()[0].startswith(MERMAID_TYPES))


def _diagram(code, lang, view, item, title, number):
    mermaid = _is_mermaid(code, lang)
    name = UML_NAME.search(code)
    d = {"name": name.group(1) if name else f"Diagram{number}", "view": view,
         "kind": item[0] if item else None, "title": item[1] if item else title}
    d.update(parse_mermaid(code) if mermaid else parse_plantuml(code))
    d["kind"] = d["kind"] or guess_kind(d)
    d["mermaid" if mermaid else "plantuml"] = code
    return {k: v for k, v in d.items() if v is not None}


def parse_markdown(lines, diagrams=None):
    """Split a markdown doc into sections with text, tables and code blocks.
    With a `diagrams` list, diagrams are parsed into it and named in their section instead of kept as code."""
    sections = []
    current = {"title": "Preamble", "level": 0, "text": [], "tables": [], "code": [], "diagrams": []}
    seen_code = set()
    item = None  # the last "2. Class — Logic View: Class Diagram" line, it names the diagrams after it
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = FENCE.match(line.strip())
        heading = HEADING.match(line)
        bare_uml = not fence and line.strip().startswith("@startuml")

        if fence or bare_uml:
            lang, body = (fence.group(1).lower() if fence else "plantuml"), []
            if bare_uml:
                body.append(line)
            i += 1
            while i < len(lines):
                end = lines[i].strip()
                if fence and end.startswith("```"):
                    break
                body.append(lines[i])
                if bare_uml and end.startswith("@enduml"):
                    break
                i += 1
            code = "\n".join(body).strip()
            is_diagram = lang in DIAGRAM_LANGS or code.startswith("@start") or _is_mermaid(code, lang)
            if code and is_diagram and diagrams is not None:
                d = _diagram(code, lang, current["title"], item, current["text"][-1] if current["text"] else None,
                             len(diagrams) + 1)
                diagrams.append(d)
                current["diagrams"].append(d["name"])
            elif code and code not in seen_code:  # the docs repeat some blocks, keep only the first copy
                seen_code.add(code)
                current["code"].append({"lang": lang, "code": code})
        elif heading:
            sections.append(current)
            current = {"title": heading.group(2).strip(), "level": len(heading.group(1)),
                       "text": [], "tables": [], "code": [], "diagrams": []}
            item = None
        elif line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            current["tables"].append(parse_table(rows))
            continue
        elif line.strip():
            m = DIAGRAM_ITEM.match(line.strip())
            if m:
                item = (m.group(1), m.group(2).strip())
            current["text"].append(line.strip())
        i += 1

    sections.append(current)
    # empty headings are kept (they show the structure), empty keys are dropped
    out = []
    for s in sections:
        if s["level"] == 0 and not (s["text"] or s["tables"] or s["code"] or s["diagrams"]):
            continue
        out.append({k: v for k, v in s.items() if v or k in ("title", "level")})
    return out


def parse_views(lines):
    """Every diagram in a markdown file, with its view (section), kind and title."""
    diagrams = []
    parse_markdown(lines, diagrams)
    return diagrams


def has_diagram(text):
    return "@startuml" in text or bool(re.search(r"^```\s*(plantuml|puml|uml|mermaid)\s*$", text, re.M | re.I))


def build_spec(*paths):
    """One spec from any number of markdown files. Sections that only hold diagrams are left out
    (the diagrams list has them)."""
    sections, diagrams = [], []
    for path in paths:
        found = []
        for s in parse_markdown(read_lines(path), found):
            only_diagrams = s.get("diagrams") and not (s.get("tables") or s.get("code") or [
                t for t in s.get("text", []) if not DIAGRAM_ITEM.match(t)])
            if not only_diagrams:
                sections.append({"source": Path(path).name, **s})
        diagrams += [{"source": Path(path).name, **d} for d in found]
    for items in (sections, diagrams):  # name the file only when the items come from more than one
        if len({i["source"] for i in items}) == 1:
            for i in items:
                del i["source"]
    return {"sources": [Path(p).name for p in paths], "architecture": sections, "diagrams": diagrams}


def main(argv):
    if len(argv) < 3 or argv[-2] != "-o":
        print("usage: python -m mini_agent.docs_to_json <file.md> [more.md ...] -o spec.json")
        return 1
    spec = build_spec(*argv[:-2])
    Path(argv[-1]).write_text(json.dumps(spec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {argv[-1]}: {len(spec['architecture'])} sections, {len(spec['diagrams'])} diagrams")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
