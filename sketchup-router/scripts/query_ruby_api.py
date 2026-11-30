# -*- coding: utf-8 -*-
"""Offline SketchUp Ruby API catalog browser and signature lookup CLI."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "references" / "sketchup_api.db"
DEFERRED_CATEGORIES = frozenset({"layout", "ui", "observers", "system"})


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return fallback


class SketchUpRubyCatalog:
    """Read-only SQLite wrapper around the SketchUp Ruby API documentation store."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"SketchUp Ruby API database missing: {self.db_path}")
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _rank_category(category: Optional[str]) -> int:
        return 1 if (category or "").lower() in DEFERRED_CATEGORIES else 0

    def summary_counts(self) -> Dict[str, int]:
        with self._connect() as conn:
            return {
                "categories": int(conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]),
                "classes": int(conn.execute("SELECT COUNT(*) FROM classes").fetchone()[0]),
                "methods": int(conn.execute("SELECT COUNT(*) FROM methods").fetchone()[0]),
                "keys": int(conn.execute("SELECT COUNT(*) FROM keys").fetchone()[0]),
            }

    def list_categories(self) -> List[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                "SELECT c.id, c.title, c.description, COUNT(cl.name) AS class_count "
                "FROM categories c LEFT JOIN classes cl ON cl.category = c.id "
                "GROUP BY c.id ORDER BY c.position, c.id"
            ).fetchall()

    def list_classes_in_category(self, category: str) -> Optional[Tuple[sqlite3.Row, List[sqlite3.Row]]]:
        with self._connect() as conn:
            cat_row = conn.execute(
                "SELECT id, title, description FROM categories WHERE LOWER(id) = LOWER(?)",
                (category,),
            ).fetchone()
            if not cat_row:
                return None
            classes = conn.execute(
                "SELECT name, kind, title, summary, version FROM classes "
                "WHERE LOWER(category) = LOWER(?) ORDER BY name",
                (category,),
            ).fetchall()
            return cat_row, classes

    def resolve_class(self, query: str) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            exact = conn.execute(
                "SELECT * FROM classes WHERE LOWER(name) = LOWER(?) OR LOWER(title) = LOWER(?)",
                (query, query),
            ).fetchone()
            if exact:
                return exact
            candidates = conn.execute(
                "SELECT * FROM classes WHERE name LIKE ? OR title LIKE ?",
                (f"%{query}%", f"%{query}%"),
            ).fetchall()
        if not candidates:
            return None
        candidates.sort(
            key=lambda row: (
                self._rank_category(row["category"]),
                0 if row["name"].lower().endswith("::" + query.lower()) else 1,
                len(row["name"]),
                row["name"],
            )
        )
        return candidates[0]

    def get_class_details(self, class_name: str) -> Optional[Dict[str, Any]]:
        cls_row = self.resolve_class(class_name)
        if not cls_row:
            return None
        with self._connect() as conn:
            keys = conn.execute(
                "SELECT name, description FROM keys WHERE class_name = ? ORDER BY rowid",
                (cls_row["name"],),
            ).fetchall()
            methods = conn.execute(
                "SELECT name, scope, summary, version FROM methods "
                "WHERE class_name = ? ORDER BY scope, name",
                (cls_row["name"],),
            ).fetchall()
        return {"class": cls_row, "keys": keys, "methods": methods}

    def resolve_methods(self, target: str) -> List[sqlite3.Row]:
        cls_filter: Optional[str] = None
        scope_filter: Optional[str] = None
        method_name = target.strip()

        if "#" in method_name:
            cls_filter, method_name = method_name.split("#", 1)
            scope_filter = "instance"
        elif "." in method_name:
            cls_filter, method_name = method_name.rsplit(".", 1)
            scope_filter = "class"

        lookup_names = [method_name]
        if method_name == "new":
            lookup_names.append("initialize")

        with self._connect() as conn:
            placeholders = ",".join("?" for _ in lookup_names)
            sql = (
                "SELECT m.*, cl.category AS class_category "
                "FROM methods m JOIN classes cl ON m.class_name = cl.name "
                f"WHERE LOWER(m.name) IN ({placeholders})"
            )
            params: List[Any] = [n.lower() for n in lookup_names]
            if cls_filter:
                sql += " AND (LOWER(m.class_name) = LOWER(?) OR m.class_name LIKE ?)"
                params.extend([cls_filter, f"%::{cls_filter}"])
            if scope_filter and method_name != "new":
                sql += " AND LOWER(m.scope) = ?"
                params.append(scope_filter)
            rows = conn.execute(sql, params).fetchall()

            if not rows and not cls_filter:
                rows = conn.execute(
                    "SELECT m.*, cl.category AS class_category "
                    "FROM methods m JOIN classes cl ON m.class_name = cl.name "
                    "WHERE m.name LIKE ? LIMIT 25",
                    (f"%{method_name}%",),
                ).fetchall()

        rows.sort(
            key=lambda row: (
                self._rank_category(row["class_category"]),
                0 if cls_filter and row["class_name"].lower() == cls_filter.lower() else 1,
                row["class_name"],
                row["name"],
            )
        )
        return rows

    def find_guide(self, name: str) -> List[sqlite3.Row]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM classes WHERE (kind = 'guide' OR LOWER(category) = 'guides') "
                "AND (LOWER(name) = LOWER(?) OR name LIKE ? OR title LIKE ?)",
                (name, f"%{name}%", f"%{name}%"),
            ).fetchall()
            if rows:
                return rows
            return conn.execute(
                "SELECT * FROM classes WHERE kind = 'guide' OR LOWER(category) = 'guides' ORDER BY name"
            ).fetchall()

    def search(self, terms: Sequence[str], limit: int = 25, offset: int = 0) -> Dict[str, Any]:
        tokens = [t.strip() for t in terms if t.strip()]
        if not tokens:
            return {"classes": [], "methods": [], "keys": [], "total_methods": 0}

        with self._connect() as conn:
            cls_where = " AND ".join(
                "(name LIKE ? OR summary LIKE ? OR overview LIKE ?)" for _ in tokens
            )
            cls_params = [pat for t in tokens for pat in (f"%{t}%", f"%{t}%", f"%{t}%")]
            cls_rows = conn.execute(
                f"SELECT name, category, kind, summary FROM classes WHERE {cls_where}",
                cls_params,
            ).fetchall()
            cls_rows.sort(key=lambda r: (self._rank_category(r["category"]), r["name"]))

            m_where = " AND ".join(
                "(m.class_name LIKE ? OR m.name LIKE ? OR m.summary LIKE ? OR m.description LIKE ?)"
                for _ in tokens
            )
            m_params = [pat for t in tokens for pat in (f"%{t}%", f"%{t}%", f"%{t}%", f"%{t}%")]
            m_rows = conn.execute(
                "SELECT m.class_name, m.name, m.scope, m.summary, cl.category "
                f"FROM methods m JOIN classes cl ON m.class_name = cl.name WHERE {m_where}",
                m_params,
            ).fetchall()
            m_rows.sort(
                key=lambda r: (
                    self._rank_category(r["category"]),
                    r["class_name"],
                    r["name"],
                )
            )

            k_where = " AND ".join("(class_name LIKE ? OR name LIKE ? OR description LIKE ?)" for _ in tokens)
            k_params = [pat for t in tokens for pat in (f"%{t}%", f"%{t}%", f"%{t}%")]
            k_rows = conn.execute(
                f"SELECT class_name, name, description FROM keys WHERE {k_where} LIMIT 20",
                k_params,
            ).fetchall()

        return {
            "classes": cls_rows[:limit],
            "methods": m_rows[offset : offset + limit],
            "keys": k_rows,
            "total_methods": len(m_rows),
        }


def _format_method(row: sqlite3.Row) -> str:
    delimiter = "." if row["scope"] == "class" else "#"
    header = f"### {row['class_name']}{delimiter}{row['name']}"
    if row["version"]:
        header += f" (SketchUp {row['version']}+)"
    lines = [header]

    sigs = _parse_json(row["signatures"], [])
    if sigs:
        lines.append("\n```ruby\n" + "\n".join(str(s) for s in sigs) + "\n```")
    if row["summary"]:
        lines.append(f"\n{row['summary'].strip()}")
    if row["description"] and row["description"].strip() != (row["summary"] or "").strip():
        lines.append(f"\n{row['description'].strip()}")

    tags = _parse_json(row["tags"], [])
    overloads = _parse_json(row["overloads"], [])
    if overloads and isinstance(overloads, list):
        for idx, ov in enumerate(overloads, 1):
            lines.append(f"\nOverload {idx}:")
            if isinstance(ov, dict):
                if ov.get("signature"):
                    lines.append(f"  `{ov['signature']}`")
                if ov.get("docstring"):
                    lines.append(f"  {ov['docstring']}")
                for tag in ov.get("tags") or []:
                    if isinstance(tag, dict):
                        lines.append(f"  - @{tag.get('name', 'tag')} {tag.get('text', '')}".strip())
    elif tags and isinstance(tags, list):
        lines.append("\nParameters / Return Tags:")
        for tag in tags:
            if isinstance(tag, dict):
                name_part = f" `{tag['name']}`" if tag.get("name") else ""
                type_part = f" ({', '.join(tag['types'])})" if tag.get("types") else ""
                text_part = f": {tag['text']}" if tag.get("text") else ""
                lines.append(f"- @{tag.get('tag', 'tag')}{name_part}{type_part}{text_part}")
    return "\n".join(lines)


def _format_class(bundle: Dict[str, Any]) -> str:
    cls_row = bundle["class"]
    lines = [f"# {cls_row['name']} [{cls_row['category']} / {cls_row['kind']}]"]
    if cls_row["version"]:
        lines.append(f"Since: SketchUp {cls_row['version']}")
    if cls_row["superclass"]:
        lines.append(f"Superclass: `{cls_row['superclass']}`")
    includes = _parse_json(cls_row["includes"], [])
    if includes:
        lines.append(f"Included Modules: {', '.join(f'`{inc}`' for inc in includes)}")
    if cls_row["summary"]:
        lines.append(f"\n{cls_row['summary'].strip()}")
    if cls_row["overview"]:
        lines.append(f"\n## Overview\n{cls_row['overview'].strip()}")

    constants = _parse_json(cls_row["constants"], [])
    if constants:
        lines.append("\n## Constants")
        if isinstance(constants, dict):
            for group, items in constants.items():
                lines.append(f"- **{group}**: {', '.join(map(str, items)) if isinstance(items, list) else items}")
        elif isinstance(constants, list):
            for entry in constants:
                if isinstance(entry, dict):
                    lines.append(f"- **{entry.get('group', 'Constants')}**: {', '.join(map(str, entry.get('names', [])))}")
                else:
                    lines.append(f"- {entry}")

    keys = bundle["keys"]
    if keys:
        lines.append("\n## Setting Keys Reference")
        for key_row in keys:
            lines.append(f"- `{key_row['name']}`: {(key_row['description'] or '').strip()}")

    methods = bundle["methods"]
    if methods:
        lines.append(f"\n## Methods ({len(methods)})")
        for scope_label in ("class", "instance"):
            scoped = [m for m in methods if m["scope"] == scope_label]
            if not scoped:
                continue
            marker = "." if scope_label == "class" else "#"
            lines.append(f"\n### {scope_label.capitalize()} Methods")
            for m in scoped:
                summary = (m["summary"] or "").strip().replace("\n", " ")
                ver = f" [SU {m['version']}+]" if m["version"] else ""
                lines.append(f"- `{marker}{m['name']}`{ver}: {summary}")
    return "\n".join(lines)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def run_self_check(catalog: SketchUpRubyCatalog) -> Dict[str, Any]:
    counts = catalog.summary_counts()
    face_details = catalog.get_class_details("Sketchup::Face") or catalog.get_class_details("Face")
    return {
        "status": "ok",
        "self_check": True,
        "db_path": str(catalog.db_path),
        "counts": counts,
        "sample_class": face_details["class"]["name"] if face_details else None,
        "sample_methods": len(face_details["methods"]) if face_details else 0,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Browse offline SketchUp Ruby API docs.")
    parser.add_argument("--self-check", action="store_true", help="Print JSON database health report.")
    sub = parser.add_subparsers(dest="command")

    p_cat = sub.add_parser("catalog", help="List categories or classes in a category.")
    p_cat.add_argument("category", nargs="?", default=None)

    p_cls = sub.add_parser("class", help="Show overview, keys, and methods for one or more classes.")
    p_cls.add_argument("names", nargs="+")

    p_meth = sub.add_parser("method", help="Show method signatures and tags.")
    p_meth.add_argument("targets", nargs="+")

    p_guide = sub.add_parser("guide", help="Read an API reference guide topic.")
    p_guide.add_argument("name", nargs="*", default=[""])

    p_search = sub.add_parser("search", help="Keyword search across classes, methods, and setting keys.")
    p_search.add_argument("terms", nargs="+")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument("--offset", type=int, default=0)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    catalog = SketchUpRubyCatalog()

    if args.self_check or args.command is None:
        print(json.dumps(run_self_check(catalog), ensure_ascii=False))
        return 0

    if args.command == "catalog":
        if not args.category:
            for row in catalog.list_categories():
                desc = (row["description"] or "").strip()
                print(f"- {row['id']} ({row['class_count']} entries): {row['title']} — {desc}")
            return 0
        loaded = catalog.list_classes_in_category(args.category)
        if not loaded:
            print(f"Category '{args.category}' not found.")
            return 1
        cat_row, classes = loaded
        print(f"# Category `{cat_row['id']}` — {cat_row['title']}")
        for c in classes:
            print(f"- {c['name']} ({c['kind']}): {(c['summary'] or '').strip()}")
        return 0

    if args.command == "class":
        blocks = []
        for cls_query in args.names:
            details = catalog.get_class_details(cls_query)
            if not details:
                blocks.append(f"Class '{cls_query}' not found.")
            else:
                blocks.append(_format_class(details))
        print("\n\n---\n\n".join(blocks))
        return 0

    if args.command == "method":
        blocks = []
        for target in args.targets:
            rows = catalog.resolve_methods(target)
            if not rows:
                blocks.append(f"Method '{target}' not found.")
            else:
                blocks.extend(_format_method(row) for row in rows[:8])
        print("\n\n---\n\n".join(blocks))
        return 0

    if args.command == "guide":
        query = " ".join(args.name).strip()
        rows = catalog.find_guide(query)
        if not rows:
            print("No API guides found.")
            return 1
        for r in rows[:3]:
            print(f"# {r['name']} — {r['title']}\n\n{(r['overview'] or r['summary'] or '').strip()}\n")
        return 0

    if args.command == "search":
        res = catalog.search(args.terms, limit=args.limit, offset=args.offset)
        print(f"Search results for: {' '.join(args.terms)} (methods matched: {res['total_methods']})")
        if res["classes"]:
            print("\nClasses / Guides:")
            for r in res["classes"]:
                print(f"- {r['name']} [{r['category']}]: {(r['summary'] or '').strip()}")
        if res["methods"]:
            print("\nMethods:")
            for r in res["methods"]:
                sep = "." if r["scope"] == "class" else "#"
                print(f"- {r['class_name']}{sep}{r['name']} [{r['category']}]: {(r['summary'] or '').strip()}")
        if res["keys"]:
            print("\nSetting Keys:")
            for r in res["keys"]:
                print(f"- {r['class_name']}[{r['name']}]: {(r['description'] or '').strip()}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
