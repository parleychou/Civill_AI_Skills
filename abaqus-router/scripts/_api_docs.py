# -*- coding: utf-8 -*-
"""Clean-room read-only Abaqus API SQLite store (modules, callables, members)."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


_DB_DIR = Path(__file__).resolve().parent.parent / "references"
_active_release: Optional[str] = None

_STOP_WORDS: Set[str] = {
    "a", "an", "and", "by", "for", "from", "in", "into", "of", "on", "the", "to", "using", "with",
}
_WEAK_VERBS: Set[str] = {
    "access", "add", "build", "construct", "create", "draw", "generate",
    "get", "make", "query", "read", "return", "use",
}
_SYNONYMS: Dict[str, Set[str]] = {
    "3d": {"3d", "three", "dimensional", "dimensionality", "three_d"},
    "attribute": {"attribute", "attributes", "member", "members"},
    "cell": {"cell", "cells"},
    "cells": {"cell", "cells"},
    "construct": {"construct", "constructs", "create", "creates"},
    "create": {"add", "construct", "constructs", "create", "creates", "new"},
    "deformable": {"deformable", "deformable_body"},
    "draw": {"construct", "constructs", "create", "creates", "draw"},
    "extrude": {"extrude", "extruded", "extruding", "extrusion"},
    "model": {"model", "models"},
    "models": {"model", "models"},
    "part": {"part", "parts"},
    "parts": {"part", "parts"},
    "rectangle": {"rectangle", "rectangular"},
    "repository": {"repositories", "repository"},
    "sketch": {"constrained", "constrainedsketch", "sketch"},
    "solid": {"solid", "solids"},
    "volume": {"volume", "volumetric"},
}


def set_abaqus_version(version: Optional[str]) -> None:
    global _active_release
    _active_release = str(version).strip() if version else None


def get_abaqus_api_db_path() -> Path:
    if _active_release:
        return _DB_DIR / f"abaqus_api_{_active_release}.db"
    for cand in sorted(_DB_DIR.glob("abaqus_api_*.db"), reverse=True):
        try:
            with sqlite3.connect(f"{cand.resolve().as_uri()}?mode=ro", uri=True) as conn:
                row = conn.execute("SELECT value FROM db_meta WHERE key = 'schema_version'").fetchone()
                if row and str(row[0]) == "6":
                    return cand
        except sqlite3.Error:
            continue
    return _DB_DIR / "abaqus_api_2024.db"


def _strip_call_parens(text: str) -> str:
    cleaned = text.strip()
    cleaned = re.sub(r"\(\s*\.\.\.\s*\)\s*$", "", cleaned)
    cleaned = re.sub(r"\(\s*\)\s*$", "", cleaned)
    return re.sub(r"\s+", "", cleaned)


def _collapse_ws(text: Optional[str], max_chars: int = 400) -> str:
    body = re.sub(r"\s+", " ", text or "").strip()
    return body if len(body) <= max_chars else body[: max_chars - 3].rstrip() + "..."


def _decode_json_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def _tokenize_symbol(text: Optional[str]) -> Set[str]:
    if not text:
        return set()
    s = re.sub(r"\b3\s*d\b", " 3d ", text, flags=re.IGNORECASE)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    s = s.casefold().replace("three-dimensional", "3d")
    return {tok for tok in re.findall(r"3d|[a-z][a-z0-9_]*", s) if tok not in _STOP_WORDS}


def _extract_purpose(row: sqlite3.Row, max_chars: int = 220) -> str:
    direct = _collapse_ws(row["purpose"], max_chars)
    if direct:
        return direct
    for para in re.split(r"\r?\n\s*\r?\n", row["content"] or ""):
        txt = _collapse_ws(para, max_chars)
        if txt and not txt.startswith(("#", "**", "Path", "Parameters")):
            return txt
    return ""


class AbaqusDocStore:
    """In-memory cached read-only facade over one Abaqus schema-v6 SQLite release."""

    _call_cache: Dict[str, List[sqlite3.Row]] = {}
    _member_cache: Dict[str, List[sqlite3.Row]] = {}

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else get_abaqus_api_db_path()

    def _connect(self) -> sqlite3.Connection:
        resolved = self.db_path.resolve()
        try:
            conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
        except sqlite3.Error:
            conn = sqlite3.connect(str(resolved))
        conn.row_factory = sqlite3.Row
        present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"modules", "functions", "callables", "object_members"}.issubset(present):
            conn.close()
            raise RuntimeError(f"Invalid Abaqus schema in {self.db_path}")
        return conn

    def callable_rows(self) -> List[sqlite3.Row]:
        key = str(self.db_path.resolve())
        if key not in self._call_cache:
            sql = """
                SELECT f.*, m.name || '/' || f.object_name AS object_path,
                       m.name AS module_name, c.receiver_name, c.canonical_call,
                       c.access_path AS callable_access_path, c.receiver_source
                FROM callables c
                JOIN functions f ON f.id = c.function_id
                JOIN modules m ON m.id = f.module_id
                ORDER BY c.canonical_call, f.module_priority, f.variant
            """
            with self._connect() as conn:
                self._call_cache[key] = conn.execute(sql).fetchall()
        return self._call_cache[key]

    def member_rows(self) -> List[sqlite3.Row]:
        key = str(self.db_path.resolve())
        if key not in self._member_cache:
            sql = """
                SELECT om.*, m.name AS module_name,
                       om.object_name || '.' || om.name AS canonical_member
                FROM object_members om
                JOIN modules m ON m.id = om.module_id
                ORDER BY om.object_name, om.name, m.name, om.source_url
            """
            with self._connect() as conn:
                self._member_cache[key] = conn.execute(sql).fetchall()
        return self._member_cache[key]

    @staticmethod
    def _build_query_groups(query: str) -> List[Tuple[str, Set[str], bool]]:
        groups = [
            (tok, set(_SYNONYMS.get(tok, {tok})), tok in _WEAK_VERBS)
            for tok in _tokenize_symbol(query)
        ]
        groups.sort(key=lambda item: (item[2], item[0]))
        return groups

    @staticmethod
    def _assign_confidence(meaningful_hits: int, meaningful_total: int) -> str:
        if meaningful_total and meaningful_hits >= meaningful_total:
            return "HIGH"
        if meaningful_hits >= max(1, meaningful_total - 1):
            return "MEDIUM"
        return "LOW"

    def search_callables(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        clean = query.strip()
        groups = self._build_query_groups(clean)
        if not clean or not groups:
            return []
        meaningful_total = sum(not weak for _, _, weak in groups)
        has_weak = any(weak for _, _, weak in groups)
        by_call: Dict[str, Dict[str, Any]] = {}

        for row in self.callable_rows():
            fn_toks = _tokenize_symbol(row["name"])
            rcv_toks = _tokenize_symbol(row["receiver_name"])
            call_toks = _tokenize_symbol(row["canonical_call"])
            purp_toks = _tokenize_symbol(row["purpose"])
            body_toks = _tokenize_symbol(row["content"])

            score = 0.0
            hits: List[str] = []
            strong_hits = 0
            weak_hits = 0
            for tok, aliases, weak in groups:
                w = 0.0
                if aliases & fn_toks:
                    w = 12.0
                elif aliases & rcv_toks:
                    w = 15.0 if len(rcv_toks) == 1 and tok in rcv_toks else 10.0
                elif aliases & call_toks:
                    w = 6.0
                elif aliases & purp_toks:
                    w = 4.0
                elif aliases & body_toks:
                    w = 1.0
                if not w:
                    continue
                hits.append(tok)
                if weak:
                    weak_hits += 1
                    w *= 0.5
                else:
                    strong_hits += 1
                score += w

            if has_weak and weak_hits == 0:
                score -= 10.0
            if meaningful_total and strong_hits == meaningful_total:
                score += 10.0
            elif strong_hits:
                score += 2.0 * strong_hits
            if score <= 0:
                continue

            key = str(row["canonical_call"]).casefold()
            vkey = (row["source_url"], row["object_name"], int(row["variant"]))
            entry = by_call.get(key)
            if entry is None:
                by_call[key] = {
                    "canonical_call": str(row["canonical_call"]),
                    "receiver_name": str(row["receiver_name"]),
                    "purpose": _extract_purpose(row),
                    "score": score,
                    "matched_terms": hits,
                    "meaningful_matched": strong_hits,
                    "_variants": {vkey},
                }
            else:
                entry["_variants"].add(vkey)
                if score > entry["score"]:
                    entry.update(
                        purpose=_extract_purpose(row),
                        score=score,
                        matched_terms=hits,
                        meaningful_matched=strong_hits,
                    )

        ranked = sorted(
            by_call.values(),
            key=lambda it: (
                -int(it["meaningful_matched"] == meaningful_total),
                -float(it["score"]),
                str(it["canonical_call"]).casefold(),
            ),
        )[: max(1, min(limit, 100))]
        for item in ranked:
            item["variant_count"] = len(item.pop("_variants"))
            item["confidence"] = self._assign_confidence(int(item["meaningful_matched"]), meaningful_total)
        return ranked

    def search_members(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        clean = query.strip()
        groups = self._build_query_groups(clean)
        if not clean or not groups:
            return []
        meaningful_total = sum(not weak for _, _, weak in groups)
        has_weak = any(weak for _, _, weak in groups)
        norm_q = re.sub(r"\s+", "", clean).casefold()
        by_member: Dict[str, Dict[str, Any]] = {}

        for row in self.member_rows():
            name_toks = _tokenize_symbol(row["name"])
            owner_toks = _tokenize_symbol(row["object_name"])
            canon_toks = _tokenize_symbol(row["canonical_member"])
            type_toks = _tokenize_symbol(row["value_type"])
            desc_toks = _tokenize_symbol(row["description"])
            kind_toks = _tokenize_symbol(row["member_kind"])

            score = 0.0
            hits: List[str] = []
            strong_hits = 0
            weak_hits = 0
            for tok, aliases, weak in groups:
                w = 0.0
                if aliases & name_toks:
                    w = 14.0
                elif aliases & owner_toks:
                    w = 15.0
                elif aliases & kind_toks:
                    w = 10.0
                elif aliases & canon_toks:
                    w = 7.0
                elif aliases & type_toks:
                    w = 6.0
                elif aliases & desc_toks:
                    w = 2.0
                if not w:
                    continue
                hits.append(tok)
                if weak:
                    weak_hits += 1
                    w *= 0.5
                else:
                    strong_hits += 1
                score += w

            if has_weak and weak_hits == 0:
                score -= 8.0
            if meaningful_total and strong_hits == meaningful_total:
                score += 10.0
            elif strong_hits:
                score += 2.0 * strong_hits
            if norm_q == str(row["canonical_member"]).casefold():
                score += 30.0
            if score <= 0:
                continue

            key = str(row["canonical_member"]).casefold()
            cur = by_member.get(key)
            if cur is None or score > cur["score"]:
                by_member[key] = {
                    "canonical_member": str(row["canonical_member"]),
                    "object_name": str(row["object_name"]),
                    "name": str(row["name"]),
                    "member_kind": str(row["member_kind"]),
                    "value_type": str(row["value_type"] or ""),
                    "description": str(row["description"] or ""),
                    "access_paths": _decode_json_list(row["access_paths"]),
                    "score": score,
                    "matched_terms": hits,
                    "meaningful_matched": strong_hits,
                }

        ranked = sorted(
            by_member.values(),
            key=lambda it: (
                -int(it["meaningful_matched"] == meaningful_total),
                -float(it["score"]),
                str(it["canonical_member"]).casefold(),
            ),
        )[: max(1, min(limit, 100))]
        for item in ranked:
            item["confidence"] = self._assign_confidence(int(item["meaningful_matched"]), meaningful_total)
        return ranked


def get_callable_contracts(canonical_call: str) -> List[Dict[str, Any]]:
    norm = _strip_call_parens(canonical_call)
    if "." not in norm:
        return []
    store = AbaqusDocStore()
    matched = [r for r in store.callable_rows() if str(r["canonical_call"]).casefold() == norm.casefold()]
    matched.sort(key=lambda r: (int(r["module_priority"]), int(r["variant"]), str(r["module_name"]), str(r["object_name"])))
    out: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str, int]] = set()
    for r in matched:
        k = (str(r["source_url"]), str(r["object_name"]), int(r["variant"]))
        if k in seen:
            continue
        seen.add(k)
        out.append({
            "canonical_call": str(r["canonical_call"]),
            "receiver_name": str(r["receiver_name"]),
            "module_name": str(r["module_name"]),
            "object_name": str(r["object_name"]),
            "syntax": str(r["syntax"]),
            "purpose": _extract_purpose(r),
            "required_arguments": _decode_json_list(r["required_arguments"]),
            "optional_arguments": _decode_json_list(r["optional_arguments"]),
            "returns": str(r["returns"] or ""),
            "access_path": str(r["callable_access_path"] or ""),
        })
    return out


def get_object_member_contracts(canonical_member: str) -> List[Dict[str, Any]]:
    norm = _strip_call_parens(canonical_member)
    if "." not in norm:
        return []
    store = AbaqusDocStore()
    matched = [r for r in store.member_rows() if str(r["canonical_member"]).casefold() == norm.casefold()]
    out: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str, str]] = set()
    for r in matched:
        k = (str(r["source_url"]), str(r["object_name"]), str(r["name"]))
        if k in seen:
            continue
        seen.add(k)
        out.append({
            "canonical_member": str(r["canonical_member"]),
            "module_name": str(r["module_name"]),
            "object_name": str(r["object_name"]),
            "name": str(r["name"]),
            "member_kind": str(r["member_kind"]),
            "value_type": str(r["value_type"] or ""),
            "description": str(r["description"] or ""),
            "access_paths": _decode_json_list(r["access_paths"]),
            "source_kind": str(r["source_kind"]),
        })
    return out


def find_callable_candidates(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    return AbaqusDocStore().search_callables(query, limit=limit)


def find_object_member_candidates(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    return AbaqusDocStore().search_members(query, limit=limit)


def find_api_candidates(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    combined: List[Dict[str, Any]] = []
    for c in find_callable_candidates(query, limit=limit * 2):
        entry = dict(c, symbol_kind="method", canonical_symbol=c["canonical_call"])
        combined.append(entry)
    for m in find_object_member_candidates(query, limit=limit * 2):
        entry = dict(m, symbol_kind=m["member_kind"], canonical_symbol=m["canonical_member"])
        combined.append(entry)
    rank_map = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    combined.sort(key=lambda it: (rank_map.get(str(it.get("confidence")), 3), -float(it["score"]), str(it["canonical_symbol"]).casefold()))
    return combined[: max(1, min(limit, 100))]


def _format_params(raw_json: Optional[str]) -> List[str]:
    items = _decode_json_list(raw_json)
    if not items:
        return ["None."]
    lines: List[str] = []
    for item in items:
        if isinstance(item, dict) and item.get("name"):
            lines.append(f"- `{item['name']}`: {item.get('description') or item.get('type') or ''}".strip())
    return lines or ["None."]


def get_callable_info(canonical_call: str) -> str:
    norm = _strip_call_parens(canonical_call)
    if "." not in norm:
        return "Supply a canonical call in Receiver.method form (e.g. Part.BaseShellRevolve)."
    store = AbaqusDocStore()
    with store._connect() as conn:
        rows = conn.execute(
            """
            SELECT f.*, m.name AS module_name, c.receiver_name, c.canonical_call, c.callable_access_path
            FROM (
                SELECT c2.function_id, c2.receiver_name, c2.canonical_call, c2.access_path AS callable_access_path
                FROM callables c2 WHERE lower(c2.canonical_call) = lower(?)
            ) c
            JOIN functions f ON f.id = c.function_id
            JOIN modules m ON m.id = f.module_id
            ORDER BY f.module_priority, f.variant, m.name, f.object_name
            """,
            (norm,),
        ).fetchall()
        if not rows:
            hints = conn.execute(
                "SELECT DISTINCT canonical_call FROM callables WHERE lower(canonical_call) LIKE lower(?) ORDER BY canonical_call LIMIT 10",
                (f"%{norm}%",),
            ).fetchall()
            if hints:
                return f"Canonical call '{canonical_call}' not found. Did you mean:\n" + "\n".join(f"- {h[0]}" for h in hints)
            return f"Canonical call '{canonical_call}' not found. Try scripts/query_api_detail.py --search-calls."

    unique: List[sqlite3.Row] = []
    seen: Set[Tuple[str, str, int]] = set()
    for r in rows:
        key = (r["source_url"], r["object_name"], int(r["variant"]))
        if key not in seen:
            seen.add(key)
            unique.append(r)

    out = [f"# {unique[0]['canonical_call']}"]
    for idx, r in enumerate(unique, 1):
        if len(unique) > 1:
            out.append(f"\n## Overload {idx}")
        out.append(f"\nReceiver: `{r['receiver_name']}` ({r['module_name']} > {r['object_name']})")
        out.append(f"Signature: `{r['syntax']}`")
        if r["purpose"]:
            out.append(f"Summary: {r['purpose'].strip()}")
        if r["callable_access_path"]:
            out.append(f"Access Path: `{r['callable_access_path']}`")
        out.append("\nRequired Parameters:\n" + "\n".join(_format_params(r["required_arguments"])))
        out.append("\nOptional Parameters:\n" + "\n".join(_format_params(r["optional_arguments"])))
        out.append(f"\nReturns: {r['returns'] or 'None.'}")
        if r["exceptions"]:
            out.append(f"Exceptions: {r['exceptions']}")
    body = "\n".join(out)
    return body[:12000]


def get_object_member_info(canonical_member: str) -> str:
    contracts = get_object_member_contracts(canonical_member)
    if not contracts:
        if get_callable_contracts(canonical_member):
            return f"'{canonical_member}' is a callable method; query with --call {canonical_member}."
        return f"Object member '{canonical_member}' not found. Try scripts/query_api_detail.py --search-members."
    c = contracts[0]
    lines = [f"# {c['canonical_member']}", f"Kind: `{c['member_kind']}`"]
    if c["value_type"]:
        lines.append(f"Value Type: `{c['value_type']}`")
    if c["description"]:
        lines.append(f"Description: {_collapse_ws(c['description'], 1600)}")
    if c["access_paths"]:
        lines.append("Access Paths:\n" + "\n".join(f"- `{p}`" for p in c["access_paths"]))
    return "\n".join(lines)


def search_abaqus_callables(query: str, limit: int = 10) -> str:
    hits = find_callable_candidates(query, limit=limit)
    if not hits:
        return f"No canonical Abaqus calls match '{query}'."
    lines = [f"Abaqus callable matches for '{query}' ({len(hits)}):"]
    for i, h in enumerate(hits, 1):
        terms = ", ".join(h["matched_terms"]) or "none"
        tail = f" — {h['purpose']}" if h["purpose"] else ""
        lines.append(f"[{i}] {h['canonical_call']} [{h['confidence']}; {terms}]{tail}")
    lines.append("\nVerify exact contract with: python scripts/query_api_detail.py --call Receiver.method")
    return "\n".join(lines)


def search_abaqus_object_members(query: str, limit: int = 10) -> str:
    hits = find_object_member_candidates(query, limit=limit)
    if not hits:
        return f"No documented Abaqus object members match '{query}'."
    lines = [f"Abaqus object member matches for '{query}' ({len(hits)}):"]
    for i, h in enumerate(hits, 1):
        terms = ", ".join(h["matched_terms"]) or "none"
        vtype = f" -> {h['value_type']}" if h["value_type"] else ""
        desc = f" — {_collapse_ws(h['description'], 200)}" if h["description"] else ""
        lines.append(f"[{i}] {h['canonical_member']} [{h['member_kind']}; {h['confidence']}; {terms}]{vtype}{desc}")
    lines.append("\nVerify exact contract with: python scripts/query_api_detail.py --member Object.member")
    return "\n".join(lines)
