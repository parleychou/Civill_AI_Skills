# -*- coding: utf-8 -*-
"""Query the official SketchUp Ruby API documentation progressively:
category -> class -> method.

Usage:
    python scripts/query_ruby_api.py catalog
    python scripts/query_ruby_api.py catalog <category>
    python scripts/query_ruby_api.py class <ClassName> [<ClassName2> ...]
    python scripts/query_ruby_api.py method <ClassName#method> [...]
    python scripts/query_ruby_api.py guide <topic_name>
    python scripts/query_ruby_api.py search <keyword> [--limit N] [--offset N]
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

DB_PATH = Path(__file__).resolve().parents[1] / "references" / "sketchup_api.db"

# Rank LayOut APIs behind primary SketchUp modeling classes (shared class names like Page/Style).
SECONDARY = "Layout::"
REMOTE_CATEGORIES = {"layout", "ui", "observers", "system"}
REMOTE_CONSTANTS = re.compile(r"Observer|command IDs|Tool|messagebox|Menu|status_text")
SEPARATOR = "\n\n" + "-" * 40 + "\n\n"


def connect_db(path):
    """Connect to SQLite database."""
    return sqlite3.connect(str(path))


def connection():
    conn = connect_db(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def secondary(name: str) -> bool:
    return name.startswith(SECONDARY) or name == "Layout"


def ident(row) -> str:
    return f"{row['class_name']}{'#' if row['scope'] == 'instance' else '.'}{row['name']}"


def find_classes(conn, name: str) -> list[sqlite3.Row]:
    """Match exact full name first; otherwise match trailing class segment."""
    exact = conn.execute(
        "SELECT * FROM classes WHERE name = ? COLLATE NOCASE AND kind != 'guide'",
        (name,),
    ).fetchall()
    if exact:
        return exact
    rows = conn.execute("SELECT * FROM classes WHERE kind != 'guide'").fetchall()
    tail = name.casefold().rpartition("::")[2]
    found = [row for row in rows if row["name"].casefold().rpartition("::")[2] == tail]
    return sorted(found, key=lambda row: (secondary(row["name"]), row["name"]))


def resolve_class(conn, name: str) -> tuple[sqlite3.Row | None, str]:
    found = find_classes(conn, name)
    if not found:
        return None, f"Class or module not found: {name}. Try: search <english_keyword>."
    primary = [row for row in found if not secondary(row["name"])]
    if len(found) == 1 or len(primary) == 1:
        chosen = primary[0] if primary else found[0]
        others = [row["name"] for row in found if row["name"] != chosen["name"]]
        note = f" (other matches exist: {', '.join(others)}; specify full name if needed)" if others else ""
        return chosen, note
    return None, f"Multiple classes match '{name}': {', '.join(row['name'] for row in found)}. Specify the full name."


def lineage(conn, cls: sqlite3.Row) -> list[str]:
    """Return class itself, superclass chain, and included mixins present in DB."""
    names = [cls["name"]] + json.loads(cls["ancestors"]) + json.loads(cls["includes"])
    return [name for name in names if conn.execute("SELECT 1 FROM classes WHERE name = ?", (name,)).fetchone()]


def split_target(target: str, name: str | None) -> tuple[str | None, str, str | None]:
    """Parse 'Face#pushpull', 'Sketchup.active_model', or ('Face', 'pushpull')."""
    if name:
        return target, name, None
    match = re.fullmatch(r"(.+?)(#|\.)([^#.]+)", target)
    if match and not re.fullmatch(r"\d+", match.group(3)):
        return match.group(1), match.group(3), "instance" if match.group(2) == "#" else "class"
    return None, target, None


def cmd_catalog(conn, category: str | None) -> str:
    if not category:
        rows = conn.execute("""SELECT k.id, k.title, k.description, count(c.name) AS total FROM categories k
                               LEFT JOIN classes c ON c.category = k.id GROUP BY k.id ORDER BY k.position""").fetchall()
        lines = [f"{row['id']} - {row['title']}: {row['description']} ({row['total']} entries)" for row in rows]
        return "\n".join(lines + ["Next: catalog <category>, e.g. catalog entities"])
    row = conn.execute("SELECT * FROM categories WHERE id = ? COLLATE NOCASE", (category,)).fetchone()
    if row is None:
        ids = [r["id"] for r in conn.execute("SELECT id FROM categories ORDER BY position")]
        return f"Category not found: {category}. Available categories: {', '.join(ids)}"
    rows = conn.execute("SELECT name, kind, summary, version FROM classes WHERE category = ? ORDER BY name",
                        (row["id"],)).fetchall()
    lines = [f"{row['id']} - {row['title']}: {row['description']}", ""]
    lines += [f"{item['name']} - {item['summary']}" + (f" ({item['version']})" if item["version"] else "") for item in rows]
    hint = "guide <topic>" if row["id"] == "guides" else "class <ClassName>, e.g. class " + rows[0]["name"].rpartition("::")[2]
    return "\n".join(lines + ["", f"Next: {hint}"])


def stem(token: str) -> str:
    """Lightweight suffix stemming for keyword search."""
    for suffix in ("ing", "es", "ed", "e", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[:-len(suffix)]
    return token


def cmd_search(conn, keyword: str, limit: int, offset: int) -> str:
    term = " ".join(keyword.casefold().split())
    if not term:
        raise SystemExit("search requires at least one keyword")
    tokens = [stem(token) for token in re.split(r"[\s_]+", term.replace("::", " ").replace("#", " ")) if token]

    def has_all(text: str) -> bool:
        text = text.casefold()
        return all(token in text for token in tokens)

    def hits(text: str) -> int:
        text = text.casefold()
        return sum(text.count(token) for token in tokens)

    found = []
    categories = {}
    for row in conn.execute("SELECT name, kind, title, summary, overview, constants, category FROM classes"):
        name = row["name"].casefold()
        categories[row["name"]] = row["category"]
        remote = secondary(row["name"]) or row["category"] in REMOTE_CATEGORIES
        for group in json.loads(row["constants"]):
            for constant in group["names"]:
                folded = constant.casefold()
                score = 0 if term == folded else 1 if has_all(folded) else None
                if score is None:
                    continue
                written = constant if row["name"] == "TopLevel" else f"{row['name']}::{constant}"
                where = "top-level constant (no module prefix)" if row["name"] == "TopLevel" else f"constant of {row['name']}"
                far = remote or bool(REMOTE_CONSTANTS.search(group["group"]))
                if far and score == 1:
                    score = 4
                found.append((score, far, 0, len(folded), written, f"constant {written} - {where} ({group['group']})"))
        if term in (name, name.rpartition("::")[2]):
            score, rank = 0, len(name)
        elif has_all(name.replace("::", "")) or has_all(row["title"]):
            score, rank = 1, len(name)
        elif has_all(row["overview"]):
            score, rank = 4, -hits(row["overview"])
        else:
            continue
        label = f"guide {row['name']}" if row["kind"] == "guide" else f"{row['kind']} {row['name']}"
        found.append((score, remote, 0, rank, row["name"], f"{label} - {row['summary']}"))

    for row in conn.execute("SELECT class_name, name, description FROM keys"):
        written = f'{row["class_name"].rpartition("::")[2]}["{row["name"]}"]'
        folded = row["name"].casefold()
        if term == folded:
            score, rank = 0, len(folded)
        elif has_all(folded):
            score, rank = 1, len(folded)
        elif has_all(row["description"]):
            score, rank = 3, -hits(row["description"])
        else:
            continue
        found.append((score, False, 1, rank, written, f"key {written} - {row['description']}"))

    for row in conn.execute("SELECT class_name, name, scope, summary, description, tags, version FROM methods"):
        full = ident(row).casefold()
        name = row["name"].casefold()
        if term in (name, full) or full.endswith("::" + term):
            score, rank = 0, len(name)
        elif has_all(name):
            score, rank = 1, len(name)
        elif len(tokens) > 1 and has_all(full):
            score, rank = 2, len(name)
        elif has_all(row["summary"]):
            score, rank = 3, -hits(row["summary"])
        elif has_all(row["description"] + " " + row["tags"]):
            score, rank = 4, -hits(row["description"] + " " + row["tags"])
        else:
            continue
        remote = (secondary(row["class_name"]) or categories.get(row["class_name"]) in REMOTE_CATEGORIES
                  or row["summary"].startswith("Deprecated"))
        found.append((score, remote, 1, rank, ident(row),
                      f"{ident(row)} - {row['summary']}" + (f" ({row['version']})" if row["version"] else "")))

    found.sort(key=lambda item: item[:5])
    page = found[offset:offset + limit]
    if not page:
        return "No results found. Try broader English keywords such as shadow, section, material, edge, or camera."
    lines = [item[-1] for item in page]
    if offset + limit < len(found):
        lines.append(f"... {len(found)} total results; pass --offset {offset + limit} to see more")
    lines.append("Details: method <ClassName#method> or class <ClassName>")
    return "\n".join(lines)


def cmd_class(conn, name: str) -> str:
    cls, note = resolve_class(conn, name)
    if cls is None:
        return note
    category = conn.execute("SELECT title FROM categories WHERE id = ?", (cls["category"],)).fetchone()
    lines = [f"{cls['kind']} {cls['name']}" + (f" < {cls['superclass']}" if cls["superclass"] else "")
             + (f" ({cls['version']})" if cls["version"] else "") + note,
             f"Category: {cls['category']} {category['title']}"]
    includes = json.loads(cls["includes"])
    if includes:
        lines.append(f"Mixins: {', '.join(includes)}")
    if cls["overview"]:
        lines += ["", cls["overview"]]
    keys = conn.execute("SELECT name, description FROM keys WHERE class_name = ? ORDER BY rowid", (cls["name"],)).fetchall()
    if keys:
        lines += ["", "Setting Keys Reference (verified notes on key behavior and UI mappings):"]
        lines += [f"  {row['name']} - {row['description']}" for row in keys]
    for group in json.loads(cls["constants"]):
        lines += ["", f"Constants ({group['group']}): {', '.join(group['names'])}"]
    for scope, title in (("class", "Class Methods"), ("instance", "Instance Methods")):
        rows = conn.execute("SELECT * FROM methods WHERE class_name = ? AND scope = ? ORDER BY name",
                            (cls["name"], scope)).fetchall()
        if rows:
            lines += ["", f"{title}:"]
            lines += [f"  {'#' if scope == 'instance' else '.'}{row['name']} - {row['summary']}"
                      + (f" ({row['version']})" if row["version"] else "") for row in rows]
    for ancestor in lineage(conn, cls)[1:]:
        names = [row["name"] for row in conn.execute(
            "SELECT name FROM methods WHERE class_name = ? AND scope = 'instance' ORDER BY name", (ancestor,))]
        if names:
            lines += ["", f"Inherited from {ancestor}: {', '.join(names)}"]
    return "\n".join(lines + ["", f"Next: method {cls['name'].rpartition('::')[2]}#<method>"])


def cmd_method(conn, target: str, name: str | None) -> str:
    class_name, method_name, scope = split_target(target, name)
    if method_name == "new" and scope == "class":
        method_name, scope = "initialize", "instance"
    if class_name is None:
        rows = conn.execute("SELECT * FROM methods WHERE name = ? ORDER BY class_name", (method_name,)).fetchall()
        if not rows:
            return f"Method not found: {method_name}. Try: search {method_name}."
        if len(rows) > 1:
            rows = sorted(rows, key=lambda row: (secondary(row["class_name"]), row["class_name"]))
            return "Multiple classes define this method; specify ClassName#method:\n" + "\n".join(
                f"{ident(row)} - {row['summary']}" for row in rows)
        return render_method(rows[0], "")
    cls, note = resolve_class(conn, class_name)
    if cls is None:
        return note
    for owner in lineage(conn, cls):
        sql = "SELECT * FROM methods WHERE class_name = ? AND name = ?" + (" AND scope = ?" if scope else "")
        rows = conn.execute(sql, (owner, method_name, scope) if scope else (owner, method_name)).fetchall()
        if rows:
            inherited = f" ({cls['name']} inherits from {owner})" if owner != cls["name"] else ""
            return "\n\n".join(render_method(row, inherited + note) for row in rows)
    return f"Method {method_name} not found on {cls['name']} or its ancestors. Run: class {cls['name']}."


def render_tags(tags: dict) -> list[str]:
    lines = []
    for key, title in (("parameters", "Parameters"), ("options", "Options Hash"), ("yield_parameters", "Yield Parameters")):
        items = tags.get(key, [])
        if items:
            lines.append(f"{title}:")
        for item in items:
            text = f"  {item.get('name', '')}"
            if item.get("types"):
                text += f" ({item['types']})"
            if item.get("default"):
                text += f" default={item['default']}"
            if item.get("description"):
                text += f" - {item['description']}"
            lines.append(text)
    for key, title in (("returns", "Returns"), ("raises", "Raises"), ("yields", "Yields")):
        for item in tags.get(key, []):
            lines.append(f"{title}: {item.get('types', '')}" + (f" - {item['description']}" if item.get("description") else ""))
    for note in tags.get("notes", []):
        lines.append(f"Note: {note}")
    for bug in tags.get("known_bugs", []):
        lines.append(f"Known issue: {bug.get('description', '')}")
    if tags.get("deprecated"):
        lines.append(f"Deprecated: {tags['deprecated']}")
    if tags.get("see_also"):
        lines.append("See also: " + ", ".join(item.get("description", item.get("name", "")) for item in tags["see_also"]))
    for example in tags.get("examples", []):
        lines += [f"Example{': ' + example['title'] if example.get('title') else ''}", f"```ruby\n{example['code']}\n```"]
    return lines


def render_method(row, note: str) -> str:
    lines = [ident(row) + note, *json.loads(row["signatures"])]
    if row["version"]:
        lines.append(f"Minimum version: {row['version']}")
    if row["description"]:
        lines += ["", row["description"]]
    tags = render_tags(json.loads(row["tags"]))
    if tags:
        lines += [""] + tags
    for overload in json.loads(row["overloads"]):
        lines += ["", f"-- Overload: {overload['signature']}"]
        if overload["description"]:
            lines.append(overload["description"])
        lines += render_tags(overload["tags"])
    return "\n".join(lines)


def cmd_guide(conn, name: str) -> str:
    row = conn.execute("SELECT * FROM classes WHERE kind = 'guide' AND name = ? COLLATE NOCASE", (name,)).fetchone()
    return row["overview"] if row else f"Topic not found: {name}. Run: catalog guides."


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n".join(__doc__.splitlines()[2:]),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("catalog", help="List top categories, or classes within a category")
    catalog.add_argument("category", nargs="?", help="e.g. entities, components, geom")
    search = commands.add_parser("search", help="Keyword search across methods, classes, setting keys, and guides")
    search.add_argument("keyword", nargs="+")
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--offset", type=int, default=0)
    cls = commands.add_parser("class", help="Show overview, constants, and method list for one or more classes")
    cls.add_argument("names", nargs="+", help="e.g. Face, Sketchup::Face, Geom::Transformation")
    method = commands.add_parser("method", help="Show detailed method signatures, options, returns, and examples")
    method.add_argument("targets", nargs="+", help="e.g. Face#pushpull, Sketchup.active_model, or Face pushpull")
    guide = commands.add_parser("guide", help="Show full text of a specialty guide topic")
    guide.add_argument("name", help="e.g. exporter_options (list topics with: catalog guides)")

    args = parser.parse_args(argv)
    if getattr(args, "limit", 1) <= 0 or getattr(args, "offset", 0) < 0:
        parser.error("limit must be positive and offset cannot be negative")
    with closing(connection()) as conn:
        if args.command == "catalog":
            print(cmd_catalog(conn, args.category))
        elif args.command == "search":
            print(cmd_search(conn, " ".join(args.keyword), args.limit, args.offset))
        elif args.command == "class":
            print(SEPARATOR.join(cmd_class(conn, name) for name in args.names))
        elif args.command == "method":
            targets = args.targets
            if len(targets) == 2 and not any(mark in "".join(targets) for mark in "#."):
                pairs = [(targets[0], targets[1])]
            else:
                pairs = [(target, None) for target in targets]
            print(SEPARATOR.join(cmd_method(conn, target, name) for target, name in pairs))
        else:
            print(cmd_guide(conn, args.name))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
