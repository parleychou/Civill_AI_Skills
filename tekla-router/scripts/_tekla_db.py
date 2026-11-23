# -*- coding: utf-8 -*-
"""Shared read-only helpers for the Tekla API query commands."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import zlib
from pathlib import Path


DB_PATH = Path(__file__).resolve().parent.parent / "references" / "tekla_api.db"
ENV_FILENAME = "tekla_env.json"

KIND_LABELS = {
    1: "namespace",
    2: "class",
    3: "interface",
    4: "structure",
    5: "enumeration",
    6: "delegate",
    7: "constructor",
    8: "method",
    9: "property",
    10: "field",
    11: "event",
    12: "operator",
}
TYPE_KINDS = (2, 3, 4, 5, 6)
MEMBER_KINDS = (7, 8, 9, 10, 11, 12)
RELATION_BASE = 1
RELATION_INTERFACE = 2
RELATION_LABELS = {RELATION_BASE: "base", RELATION_INTERFACE: "interface"}
DEFAULT_DIRECTORY_LIMIT = 50
MAX_DIRECTORY_LIMIT = 100

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


def environment_path() -> Path:
    """Return the Tekla version cache in the current task workspace."""
    return Path.cwd() / ENV_FILENAME


def connect_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the SQLite database in read-only mode when supported."""
    resolved = Path(db_path).resolve()
    try:
        conn = sqlite3.connect(resolved.as_uri() + "?mode=ro", uri=True)
    except Exception:
        conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    return conn


def resolve_version(conn: sqlite3.Connection, value: str) -> tuple[int, int]:
    """Resolve a detected Tekla version string such as 2024.0.3 to year + bit."""
    match = re.search(r"(?<!\d)(20\d{2})(?!\d)", str(value))
    if not match:
        raise ValueError(f"Could not parse release year from Tekla version: {value!r}")
    year = int(match.group(1))
    row = conn.execute("SELECT year, bit FROM versions WHERE year = ?", (year,)).fetchone()
    if row is None:
        supported = ", ".join(str(item[0]) for item in conn.execute("SELECT year FROM versions ORDER BY year"))
        raise ValueError(f"Database does not support Tekla {year}; available versions: {supported}")
    return int(row["year"]), int(row["bit"])


def detected_version(value: str | None = None) -> str:
    """Use an explicit value or the environment cache written by detect_instance.py."""
    if value is not None and str(value).strip():
        return str(value).strip()
    path = environment_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(
            f"Tekla version not detected in workspace ({path}); "
            "connect to Tekla, run scripts/detect_instance.py, or pass --version YEAR"
        ) from exc
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(f"Unreadable Tekla environment cache {path}: {exc}") from exc
    for key in ("version", "api_year"):
        candidate = data.get(key)
        if candidate is not None and str(candidate).strip():
            return str(candidate)
    raise ValueError(f"Tekla environment cache is missing version info: {path}")


def resolve_query_version(
    conn: sqlite3.Connection, value: str | None = None
) -> tuple[int, int]:
    return resolve_version(conn, detected_version(value))


def add_version_argument(parser) -> None:
    parser.add_argument(
        "--version",
        help="Tekla release year; defaults to tekla_env.json in the current workspace",
    )


def add_directory_arguments(parser, *, include_contains: bool = True) -> None:
    if include_contains:
        parser.add_argument("--contains", help="Keep only entries whose names contain this substring")
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_DIRECTORY_LIMIT,
        help=f"Maximum entries per page (1-{MAX_DIRECTORY_LIMIT})",
    )
    parser.add_argument("--offset", type=int, default=0, help="Zero-based starting offset")


def directory_window(limit: int, offset: int) -> tuple[int, int]:
    if limit < 1 or limit > MAX_DIRECTORY_LIMIT:
        raise ValueError(f"--limit must be between 1 and {MAX_DIRECTORY_LIMIT}")
    if offset < 0:
        raise ValueError("--offset cannot be negative")
    return limit, offset


def print_directory_meta(
    *,
    year: int,
    total: int,
    offset: int,
    count: int,
    parent_key: str | None = None,
) -> None:
    print(f"- query_version: Tekla {year}")
    if parent_key:
        print(f"- parent: {parent_key}")
    print(f"- total: {total}")
    if count:
        print(f"- showing: {offset + 1}-{offset + count}")
    else:
        print("- showing: 0")
    next_offset = offset + count
    if next_offset < total:
        print(f"- next_offset: {next_offset}")


def available_years(conn: sqlite3.Connection, version_mask: int) -> list[int]:
    return [
        int(row["year"])
        for row in conn.execute("SELECT year, bit FROM versions ORDER BY year")
        if version_mask & int(row["bit"])
    ]


def find_namespace(conn: sqlite3.Connection, version_bit: int, value: str) -> sqlite3.Row:
    key = value if value.startswith("N:") else f"N:{value}"
    row = conn.execute(
        """
        SELECT s.*
        FROM symbols s
        WHERE s.symbol_key = ? AND s.kind = 1
          AND EXISTS (
              SELECT 1 FROM revisions r
              WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
          )
        """,
        (key, version_bit),
    ).fetchone()
    if row is None:
        raise LookupError(f"Namespace not found in active Tekla version: {value}")
    return row


def find_type(conn: sqlite3.Connection, version_bit: int, value: str) -> sqlite3.Row:
    if value.startswith("T:"):
        condition = "s.symbol_key = ?"
        parameter = value
    elif "." in value:
        condition = "s.symbol_key = ?"
        parameter = f"T:{value}"
    else:
        condition = "s.name = ? COLLATE NOCASE"
        parameter = value

    placeholders = ",".join("?" for _ in TYPE_KINDS)
    rows = conn.execute(
        f"""
        SELECT s.*
        FROM symbols s
        WHERE {condition}
          AND s.kind IN ({placeholders})
          AND EXISTS (
              SELECT 1 FROM revisions r
              WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
          )
        ORDER BY s.symbol_key
        """,
        (parameter, *TYPE_KINDS, version_bit),
    ).fetchall()
    if not rows:
        raise LookupError(f"Type not found in active Tekla version: {value}")
    if len(rows) > 1:
        choices = "\n".join(f"- {row['symbol_key']}" for row in rows[:20])
        raise LookupError(f"Ambiguous type name {value!r}; specify full name:\n{choices}")
    return rows[0]


def find_container(conn: sqlite3.Connection, version_bit: int, value: str) -> sqlite3.Row:
    """Resolve a namespace or type that can own direct child types."""
    raw = value.strip()
    if not raw:
        raise ValueError("Parent key or name cannot be empty")

    placeholders = ",".join("?" for _ in TYPE_KINDS)
    if raw.startswith("N:") or raw.startswith("T:"):
        rows = conn.execute(
            f"""
            SELECT s.*
            FROM symbols s
            WHERE s.symbol_key = ?
              AND (s.kind = 1 OR s.kind IN ({placeholders}))
              AND EXISTS (
                  SELECT 1 FROM revisions r
                  WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
              )
            """,
            (raw, *TYPE_KINDS, version_bit),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT s.*
            FROM symbols s
            WHERE (
                    (s.kind = 1 AND s.symbol_key = ?)
                 OR (s.kind IN ({placeholders}) AND (s.symbol_key = ? OR s.name = ? COLLATE NOCASE))
                  )
              AND EXISTS (
                  SELECT 1 FROM revisions r
                  WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
              )
            ORDER BY s.symbol_key
            """,
            (f"N:{raw}", *TYPE_KINDS, f"T:{raw}", raw, version_bit),
        ).fetchall()

    if not rows:
        raise LookupError(f"Namespace or parent type not found in active Tekla version: {value}")
    if len(rows) > 1:
        choices = "\n".join(f"- {row['symbol_key']}" for row in rows[:20])
        raise LookupError(f"Ambiguous parent {value!r}; pass exact N:/T: key:\n{choices}")
    return rows[0]


def find_active_symbol(conn: sqlite3.Connection, version_bit: int, symbol_key: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT s.*, r.id AS revision_id, r.version_mask, r.summary, r.detail_blob
        FROM symbols s
        JOIN revisions r ON r.symbol_id = s.id
        WHERE s.symbol_key = ? AND (r.version_mask & ?) != 0
        """,
        (symbol_key, version_bit),
    ).fetchone()


def detail_text(detail_blob: bytes | str | None) -> str:
    if detail_blob is None:
        return ""
    if isinstance(detail_blob, str):
        return detail_blob
    try:
        return zlib.decompress(detail_blob).decode("utf-8")
    except Exception:
        return detail_blob.decode("utf-8", errors="ignore")


def fts_tokens(value: str) -> list[str]:
    tokens = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if not tokens:
        raise ValueError("Search query contains no searchable characters")
    return tokens


def kind_from_name(value: str | None) -> int | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    for kind in MEMBER_KINDS:
        label = KIND_LABELS[kind]
        if normalized == label:
            return kind
    choices = ", ".join(KIND_LABELS[kind] for kind in MEMBER_KINDS)
    raise ValueError(f"Unknown member kind {value!r}; expected one of: {choices}")


def type_kind_from_name(value: str) -> int:
    normalized = value.strip().lower()
    aliases = {"enum": "enumeration", "struct": "structure"}
    normalized = aliases.get(normalized, normalized)
    for kind in TYPE_KINDS:
        if normalized == KIND_LABELS[kind]:
            return kind
    choices = ", ".join(KIND_LABELS[kind] for kind in TYPE_KINDS)
    raise ValueError(f"Unknown type kind {value!r}; expected one of: {choices}")


def compact_member_signature(type_symbol_key: str, member_symbol_key: str) -> str:
    """Render a directory-only signature from an exact Help ID."""
    member_body = member_symbol_key.split(":", 1)[1]
    type_body = type_symbol_key.split(":", 1)[1]
    prefix = f"{type_body}."
    if member_body.startswith(prefix):
        member_body = member_body[len(prefix) :]
    return member_body.replace(",", ", ")


def run_cli(main) -> int:
    """Render expected lookup/version failures without an implementation traceback."""
    try:
        result = main()
    except (LookupError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return int(result or 0)
