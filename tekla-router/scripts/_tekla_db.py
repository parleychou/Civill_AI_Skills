# -*- coding: utf-8 -*-
"""Clean-room read-only SQLite repository and CLI utilities for Tekla Open API."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import zlib
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple


DEFAULT_TEKLA_DB = Path(__file__).resolve().parent.parent / "references" / "tekla_api.db"
LOCAL_ENV_FILE = "tekla_env.json"

SYMBOL_KINDS: Dict[int, str] = {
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
TYPE_KIND_IDS: Tuple[int, ...] = (2, 3, 4, 5, 6)
MEMBER_KIND_IDS: Tuple[int, ...] = (7, 8, 9, 10, 11, 12)
BASE_EDGE = 1
INTERFACE_EDGE = 2
EDGE_NAMES: Dict[int, str] = {BASE_EDGE: "base", INTERFACE_EDGE: "interface"}

PAGE_DEFAULT = 50
PAGE_MAX = 100


def setup_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def decode_detail_payload(raw_blob: bytes | str | None) -> str:
    if raw_blob is None:
        return ""
    if isinstance(raw_blob, str):
        return raw_blob
    try:
        return zlib.decompress(raw_blob).decode("utf-8")
    except Exception:
        return raw_blob.decode("utf-8", errors="ignore")


def tokenize_search(query_text: str) -> List[str]:
    tokens = re.findall(r"[^\W_]+", query_text, flags=re.UNICODE)
    if not tokens:
        raise ValueError("Search query contains no searchable terms")
    return tokens


def map_member_kind(name: Optional[str]) -> Optional[int]:
    if name is None:
        return None
    norm = name.strip().lower()
    for kid in MEMBER_KIND_IDS:
        if norm == SYMBOL_KINDS[kid]:
            return kid
    valid = ", ".join(SYMBOL_KINDS[k] for k in MEMBER_KIND_IDS)
    raise ValueError(f"Unsupported member kind {name!r}; choose from: {valid}")


def map_type_kind(name: str) -> int:
    norm = name.strip().lower()
    synonyms = {"enum": "enumeration", "struct": "structure"}
    norm = synonyms.get(norm, norm)
    for kid in TYPE_KIND_IDS:
        if norm == SYMBOL_KINDS[kid]:
            return kid
    valid = ", ".join(SYMBOL_KINDS[k] for k in TYPE_KIND_IDS)
    raise ValueError(f"Unsupported type kind {name!r}; choose from: {valid}")


def strip_type_prefix(type_key: str, member_key: str) -> str:
    member_body = member_key.split(":", 1)[1]
    type_body = type_key.split(":", 1)[1]
    prefix = f"{type_body}."
    if member_body.startswith(prefix):
        member_body = member_body[len(prefix):]
    return member_body.replace(",", ", ")


def validate_page_window(limit: int, offset: int) -> Tuple[int, int]:
    if not (1 <= limit <= PAGE_MAX):
        raise ValueError(f"--limit must stay within 1..{PAGE_MAX}")
    if offset < 0:
        raise ValueError("--offset must be >= 0")
    return limit, offset


def emit_listing_header(
    *, year: int, total: int, offset: int, shown: int, parent_key: Optional[str] = None
) -> None:
    print(f"- query_version: Tekla {year}")
    if parent_key:
        print(f"- parent: {parent_key}")
    print(f"- total: {total}")
    print(f"- showing: {offset + 1}-{offset + shown}" if shown else "- showing: 0")
    if offset + shown < total:
        print(f"- next_offset: {offset + shown}")


def add_common_version_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--version",
        help="Target Tekla release year (defaults to tekla_env.json in cwd)",
    )


def add_common_paging_flags(
    parser: argparse.ArgumentParser, *, allow_filter: bool = True
) -> None:
    if allow_filter:
        parser.add_argument("--contains", help="Case-insensitive substring filter")
    parser.add_argument(
        "--limit",
        type=int,
        default=PAGE_DEFAULT,
        help=f"Entries per page (1-{PAGE_MAX})",
    )
    parser.add_argument("--offset", type=int, default=0, help="Zero-based page offset")


class TeklaApiStore:
    """Read-only SQLite interface for version-masked Tekla Open API documentation."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_TEKLA_DB

    def open(self) -> sqlite3.Connection:
        resolved = self.db_path.resolve()
        try:
            conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
        except sqlite3.Error:
            conn = sqlite3.connect(str(resolved))
        conn.row_factory = sqlite3.Row
        return conn

    def get_versions(self) -> List[sqlite3.Row]:
        with self.open() as conn:
            return conn.execute("SELECT year, bit, api_count FROM versions ORDER BY year").fetchall()

    def resolve_year_bit(self, explicit_version: Optional[str] = None) -> Tuple[int, int]:
        raw = explicit_version.strip() if explicit_version and explicit_version.strip() else None
        if raw is None:
            env_file = Path.cwd() / LOCAL_ENV_FILE
            if not env_file.is_file():
                raise ValueError(
                    f"Workspace cache {env_file} missing; detect Tekla first or specify --version YEAR"
                )
            try:
                payload = json.loads(env_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"Failed reading {env_file}: {exc}") from exc
            raw = str(payload.get("version") or payload.get("api_year") or "").strip()
            if not raw:
                raise ValueError(f"Missing version field in {env_file}")

        match = re.search(r"(?<!\d)(20\d{2})(?!\d)", raw)
        if not match:
            raise ValueError(f"Cannot extract 4-digit year from {raw!r}")
        year = int(match.group(1))
        with self.open() as conn:
            row = conn.execute("SELECT year, bit FROM versions WHERE year = ?", (year,)).fetchone()
            if not row:
                years = ", ".join(
                    str(r[0]) for r in conn.execute("SELECT year FROM versions ORDER BY year")
                )
                raise ValueError(f"Tekla {year} is not present in database (available: {years})")
            return int(row["year"]), int(row["bit"])

    def years_for_mask(self, conn: sqlite3.Connection, mask: int) -> List[int]:
        return [
            int(r["year"])
            for r in conn.execute("SELECT year, bit FROM versions ORDER BY year")
            if mask & int(r["bit"])
        ]

    def resolve_type(self, conn: sqlite3.Connection, bit: int, query: str) -> sqlite3.Row:
        if query.startswith("T:"):
            cond, param = "s.symbol_key = ?", query
        elif "." in query:
            cond, param = "s.symbol_key = ?", f"T:{query}"
        else:
            cond, param = "s.name = ? COLLATE NOCASE", query

        ph = ",".join("?" for _ in TYPE_KIND_IDS)
        rows = conn.execute(
            f"""
            SELECT s.*
            FROM symbols s
            WHERE {cond}
              AND s.kind IN ({ph})
              AND EXISTS (
                  SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
              )
            ORDER BY s.symbol_key
            """,
            (param, *TYPE_KIND_IDS, bit),
        ).fetchall()
        if not rows:
            raise LookupError(f"Type {query!r} not available in requested Tekla version")
        if len(rows) > 1:
            listing = "\n".join(f"- {r['symbol_key']}" for r in rows[:20])
            raise LookupError(f"Multiple types match {query!r}; qualify using full key:\n{listing}")
        return rows[0]

    def resolve_container(self, conn: sqlite3.Connection, bit: int, query: str) -> sqlite3.Row:
        raw = query.strip()
        if not raw:
            raise ValueError("Parent specifier cannot be blank")
        ph = ",".join("?" for _ in TYPE_KIND_IDS)
        if raw.startswith(("N:", "T:")):
            rows = conn.execute(
                f"""
                SELECT s.* FROM symbols s
                WHERE s.symbol_key = ? AND (s.kind = 1 OR s.kind IN ({ph}))
                  AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                """,
                (raw, *TYPE_KIND_IDS, bit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT s.* FROM symbols s
                WHERE ((s.kind = 1 AND s.symbol_key = ?)
                   OR (s.kind IN ({ph}) AND (s.symbol_key = ? OR s.name = ? COLLATE NOCASE)))
                  AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                ORDER BY s.symbol_key
                """,
                (f"N:{raw}", *TYPE_KIND_IDS, f"T:{raw}", raw, bit),
            ).fetchall()
        if not rows:
            raise LookupError(f"Namespace or parent type {query!r} not found")
        if len(rows) > 1:
            listing = "\n".join(f"- {r['symbol_key']}" for r in rows[:20])
            raise LookupError(f"Ambiguous container {query!r}; supply exact key:\n{listing}")
        return rows[0]

    def list_namespaces(self, bit: int) -> List[sqlite3.Row]:
        with self.open() as conn:
            return conn.execute(
                """
                SELECT s.name, s.symbol_key
                FROM symbols s
                WHERE s.kind = 1
                  AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                ORDER BY s.name COLLATE NOCASE
                """,
                (bit,),
            ).fetchall()

    def list_child_types(
        self, bit: int, parent_query: str, kind_id: int, contains: str, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, List[sqlite3.Row]]:
        with self.open() as conn:
            parent = self.resolve_container(conn, bit, parent_query)
            where = """
                s.parent_id = ? AND s.kind = ?
                AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                AND (? = '' OR instr(lower(s.name), lower(?)) > 0)
            """
            params = (int(parent["id"]), kind_id, bit, contains, contains)
            total = int(conn.execute(f"SELECT count(*) FROM symbols s WHERE {where}", params).fetchone()[0])
            rows = conn.execute(
                f"""
                SELECT s.kind, s.name, s.symbol_key FROM symbols s
                WHERE {where} ORDER BY s.name COLLATE NOCASE, s.symbol_key LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            return parent, total, rows

    def list_direct_members(
        self, bit: int, type_query: str, member_kind: int, contains: str, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, List[sqlite3.Row]]:
        with self.open() as conn:
            t_row = self.resolve_type(conn, bit, type_query)
            if int(t_row["kind"]) == 5:
                raise ValueError("Use scripts/query_enum_values.py for enumerations")
            where = """
                s.parent_id = ? AND s.kind = ?
                AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                AND (? = '' OR instr(lower(s.name), lower(?)) > 0)
            """
            params = (int(t_row["id"]), member_kind, bit, contains, contains)
            grouped = f"""
                SELECT s.kind, s.name, count(*) AS candidate_count,
                       CASE WHEN count(*) = 1 THEN min(s.symbol_key) END AS symbol_key
                FROM symbols s WHERE {where}
                GROUP BY s.kind, s.name COLLATE NOCASE
            """
            total = int(conn.execute(f"SELECT count(*) FROM ({grouped})", params).fetchone()[0])
            rows = conn.execute(
                f"{grouped} ORDER BY name COLLATE NOCASE LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return t_row, total, rows

    def list_enum_values(
        self, bit: int, enum_query: str, contains: str, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, List[sqlite3.Row]]:
        with self.open() as conn:
            e_row = self.resolve_type(conn, bit, enum_query)
            if int(e_row["kind"]) != 5:
                raise ValueError(f"{e_row['symbol_key']} is not an enumeration")
            where = """
                s.parent_id = ? AND s.kind = 10
                AND (r.version_mask & ?) != 0
                AND (? = '' OR instr(lower(s.name), lower(?)) > 0)
            """
            params = (int(e_row["id"]), bit, contains, contains)
            total = int(
                conn.execute(
                    f"SELECT count(*) FROM symbols s JOIN revisions r ON r.symbol_id = s.id WHERE {where}",
                    params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT s.name, s.symbol_key, r.detail_blob
                FROM symbols s JOIN revisions r ON r.symbol_id = s.id
                WHERE {where} ORDER BY s.name COLLATE NOCASE LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            return e_row, total, rows

    def list_overloads(
        self, bit: int, type_query: str, member_name: str, member_kind: int, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, List[sqlite3.Row]]:
        with self.open() as conn:
            t_row = self.resolve_type(conn, bit, type_query)
            where = """
                s.parent_id = ? AND s.kind = ? AND s.name = ? COLLATE NOCASE
                AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
            """
            params = (int(t_row["id"]), member_kind, member_name, bit)
            total = int(conn.execute(f"SELECT count(*) FROM symbols s WHERE {where}", params).fetchone()[0])
            if total == 0:
                raise LookupError(f"{t_row['symbol_key']} defines no {SYMBOL_KINDS[member_kind]} named {member_name!r}")
            rows = conn.execute(
                f"SELECT s.name, s.symbol_key FROM symbols s WHERE {where} ORDER BY s.symbol_key LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            return t_row, total, rows

    def list_relations(
        self, bit: int, type_query: str, rel_kind: int, contains: str, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, List[sqlite3.Row]]:
        with self.open() as conn:
            t_row = self.resolve_type(conn, bit, type_query)
            where = """
                tr.type_id = ? AND tr.relation_kind = ? AND (tr.version_mask & ?) != 0
                AND (? = '' OR instr(lower(target.name), lower(?)) > 0)
            """
            params = (int(t_row["id"]), rel_kind, bit, contains, contains)
            total = int(
                conn.execute(
                    f"SELECT count(*) FROM type_relations tr JOIN symbols target ON target.id = tr.target_id WHERE {where}",
                    params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT target.name, target.symbol_key
                FROM type_relations tr JOIN symbols target ON target.id = tr.target_id
                WHERE {where} ORDER BY target.name COLLATE NOCASE, target.symbol_key LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            return t_row, total, rows

    def get_symbol_detail(self, bit: int, symbol_key: str) -> Dict[str, Any]:
        with self.open() as conn:
            row = conn.execute(
                """
                SELECT s.*, r.id AS revision_id, r.version_mask, r.summary, r.detail_blob
                FROM symbols s JOIN revisions r ON r.symbol_id = s.id
                WHERE s.symbol_key = ? AND (r.version_mask & ?) != 0
                """,
                (symbol_key, bit),
            ).fetchone()
            if row is None:
                raise LookupError(f"Symbol {symbol_key!r} not active in target version")
            kind_str = SYMBOL_KINDS[int(row["kind"])]
            if int(row["kind"]) == 10 and row["parent_id"] is not None:
                p = conn.execute("SELECT kind FROM symbols WHERE id = ?", (int(row["parent_id"]),)).fetchone()
                if p and int(p["kind"]) == 5:
                    kind_str = "enum-member"
            all_masks = conn.execute(
                "SELECT version_mask FROM revisions WHERE symbol_id = ?", (row["id"],)
            ).fetchall()
            combined = 0
            for m in all_masks:
                combined |= int(m["version_mask"])
            return {
                "name": row["name"],
                "symbol_key": row["symbol_key"],
                "kind_label": kind_str,
                "summary": row["summary"],
                "body": decode_detail_payload(row["detail_blob"]),
                "years": self.years_for_mask(conn, combined),
            }

    def resolve_inherited(
        self, bit: int, year: int, type_query: str, member_name: str, member_kind: int, limit: int, offset: int
    ) -> Tuple[sqlite3.Row, int, int, List[Tuple[Tuple[str, ...], Tuple[int, ...], sqlite3.Row]]]:
        with self.open() as conn:
            start_type = self.resolve_type(conn, bit, type_query)
            if int(start_type["kind"]) == 5:
                raise ValueError("Use scripts/query_enum_values.py for enumerations")
            adj: Dict[int, List[Tuple[int, int, str]]] = {}
            for r in conn.execute(
                """
                SELECT tr.type_id, tr.target_id, tr.relation_kind, target.symbol_key AS target_key
                FROM type_relations tr JOIN symbols target ON target.id = tr.target_id
                WHERE (tr.version_mask & ?) != 0 ORDER BY tr.relation_kind, target.symbol_key
                """,
                (bit,),
            ):
                adj.setdefault(int(r["type_id"]), []).append(
                    (int(r["target_id"]), int(r["relation_kind"]), r["target_key"])
                )

            start_id = int(start_type["id"])
            best: Dict[int, Tuple[Tuple[int, int], Tuple[int, ...], Tuple[str, ...]]] = {
                start_id: ((0, 0), (), (start_type["symbol_key"],))
            }
            q: deque[int] = deque([start_id])
            while q and member_kind != 7:
                cur = q.popleft()
                _, edges, keys = best[cur]
                for nxt_id, rel_kind, nxt_key in adj.get(cur, ()):
                    nxt_edges = (*edges, rel_kind)
                    cost = (sum(1 for e in nxt_edges if e == INTERFACE_EDGE), len(nxt_edges))
                    prev = best.get(nxt_id)
                    if prev is None or cost < prev[0]:
                        best[nxt_id] = (cost, nxt_edges, (*keys, nxt_key))
                        q.append(nxt_id)

            ids = sorted(best)
            ph = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"""
                SELECT s.parent_id, declaring.symbol_key AS declaring_key,
                       s.kind, s.name, count(*) AS candidate_count,
                       CASE WHEN count(*) = 1 THEN min(s.symbol_key) END AS symbol_key
                FROM symbols s JOIN symbols declaring ON declaring.id = s.parent_id
                WHERE s.parent_id IN ({ph}) AND s.kind = ? AND s.name = ? COLLATE NOCASE
                  AND EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                GROUP BY s.parent_id, declaring.symbol_key, s.kind, s.name COLLATE NOCASE
                """,
                (*ids, member_kind, member_name, bit),
            ).fetchall()
            if not rows:
                visited = [v[2][-1] for _, v in sorted(best.items(), key=lambda x: (x[1][0], x[1][2]))[:20]]
                raise LookupError(
                    f"{SYMBOL_KINDS[member_kind]} {member_name!r} not found across {len(best)} types in Tekla {year}: {' -> '.join(visited)}"
                )
            ranked = []
            for row in rows:
                sc, ed, kp = best[int(row["parent_id"])]
                ranked.append((sc, kp, ed, row))
            ranked.sort(key=lambda item: (item[0], item[1]))
            page = [(kp, ed, row) for _, kp, ed, row in ranked[offset : offset + limit]]
            return start_type, len(best), len(ranked), page

    def search_catalog(self, bit: int, query: str, limit: int, offset: int) -> Tuple[int, List[Dict[str, Any]]]:
        tokens = tokenize_search(query)
        where_tokens = " AND ".join(
            "(s.name LIKE ? OR s.symbol_key LIKE ? OR coalesce(r.summary, '') LIKE ?)"
            for _ in tokens
        )
        t_params: List[str] = []
        for tok in tokens:
            pat = f"%{tok}%"
            t_params.extend((pat, pat, pat))
        ql = query.strip().lower()

        with self.open() as conn:
            rows = conn.execute(
                f"""
                SELECT s.id, s.parent_id, s.kind, s.name, s.symbol_key,
                       parent.symbol_key AS parent_key,
                       CASE
                           WHEN lower(s.name) = ? THEN 0
                           WHEN lower(s.name) LIKE ? THEN 1
                           WHEN lower(s.symbol_key) LIKE ? THEN 2
                           ELSE 3
                       END AS score
                FROM symbols s
                JOIN revisions r ON r.symbol_id = s.id
                LEFT JOIN symbols parent ON parent.id = s.parent_id
                WHERE (r.version_mask & ?) != 0 AND {where_tokens}
                ORDER BY score, length(s.name), s.symbol_key
                """,
                (ql, f"{ql}%", f"%{ql}%", bit, *t_params),
            ).fetchall()

            counts = {
                (int(r["parent_id"]) if r["parent_id"] is not None else None, int(r["kind"]), r["name"].casefold()): int(r["cnt"])
                for r in conn.execute(
                    """
                    SELECT s.parent_id, s.kind, s.name, count(*) AS cnt
                    FROM symbols s
                    WHERE EXISTS (SELECT 1 FROM revisions r WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0)
                    GROUP BY s.parent_id, s.kind, s.name COLLATE NOCASE
                    """,
                    (bit,),
                )
            }

        groups: Dict[Tuple[Optional[int], int, str], Dict[str, Any]] = {}
        for row in rows:
            gkey = (int(row["parent_id"]) if row["parent_id"] is not None else None, int(row["kind"]), row["name"].casefold())
            if gkey not in groups:
                groups[gkey] = {
                    "kind": int(row["kind"]),
                    "name": row["name"],
                    "symbol_key": row["symbol_key"],
                    "parent_key": row["parent_key"],
                    "candidate_count": counts.get(gkey, 1),
                }
        ordered = list(groups.values())
        return len(ordered), ordered[offset : offset + limit]


def run_guarded_cli(handler: Callable[[], int | None]) -> int:
    setup_utf8_streams()
    try:
        return int(handler() or 0)
    except (LookupError, ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
