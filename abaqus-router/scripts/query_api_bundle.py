# -*- coding: utf-8 -*-
"""Bundle grounded Abaqus API contracts for operation needs and symbol hints."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from _common import configure_version, docs


def _trim_text(text: Optional[str], limit: int = 240) -> str:
    flat = re.sub(r"\s+", " ", text or "").strip()
    return flat if len(flat) <= limit else flat[: limit - 3].rstrip() + "..."


class ApiContextAssembler:
    """Renders multi-symbol Abaqus documentation context for a modeling milestone."""

    def __init__(self, version: str, candidate_limit: int = 3) -> None:
        self.version = version
        self.candidate_limit = max(1, min(candidate_limit, 5))

    @staticmethod
    def _format_arg_list(items: List[Any], *, verbose: bool) -> List[str]:
        lines: List[str] = []
        for entry in items:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            name = str(entry["name"])
            detail = _trim_text(str(entry.get("description") or entry.get("type") or ""), 180)
            lines.append(f"- `{name}`: {detail}" if verbose and detail else f"- `{name}`")
        return lines or ["- None"]

    def _render_call_variants(self, canonical_call: str) -> List[str]:
        variants = docs.get_callable_contracts(canonical_call)
        if not variants:
            return ["- Contract unavailable in selected database."]
        out: List[str] = []
        total = len(variants)
        for idx, c in enumerate(variants, 1):
            label = f"Overload {idx}/{total}" if total > 1 else "Signature Contract"
            out.append(f"#### {label}")
            if c["purpose"]:
                out.append(_trim_text(c["purpose"], 320))
            if c["access_path"]:
                out.append(f"Access: `{c['access_path']}`")
            out.append("Required arguments:")
            out.extend(self._format_arg_list(c["required_arguments"], verbose=True))
            opt = ", ".join(f"`{a['name']}`" for a in c["optional_arguments"] if isinstance(a, dict) and a.get("name"))
            out.append(f"Optional arguments: {opt or 'None'}")
            if c["returns"]:
                out.append(f"Returns: {_trim_text(c['returns'], 280)}")
        return out

    def _render_member(self, canonical_member: str) -> List[str]:
        contracts = docs.get_object_member_contracts(canonical_member)
        if not contracts:
            return ["- Object-member contract unavailable in selected database."]
        m = contracts[0]
        lines = [f"Kind: `{m['member_kind']}`"]
        if m["value_type"]:
            lines.append(f"Value type: `{m['value_type']}`")
        if m["description"]:
            lines.append(f"Description: {_trim_text(m['description'], 360)}")
        if m["access_paths"]:
            lines.append("Documented access paths:")
            lines.extend(f"- `{p}`" for p in m["access_paths"])
        return lines

    def render_hint(self, symbol: str) -> List[str]:
        call_hits = docs.get_callable_contracts(symbol)
        if call_hits:
            return [f"### VERIFIED hint: `{call_hits[0]['canonical_call']}`", *self._render_call_variants(call_hits[0]["canonical_call"])]
        mem_hits = docs.get_object_member_contracts(symbol)
        if mem_hits:
            canon = mem_hits[0]["canonical_member"]
            return [f"### VERIFIED hint: `{canon}`", *self._render_member(canon)]

        lines = [
            f"### UNVERIFIED hint: `{symbol}`",
            "Symbol absent from active release catalog; inspect grounded alternatives below instead of guessing:",
        ]
        for cand in docs.find_api_candidates(symbol, limit=self.candidate_limit):
            terms = ", ".join(cand["matched_terms"]) or "none"
            lines.append(f"- `{cand['canonical_symbol']}` ({cand['symbol_kind']}) [{cand['confidence']}; matched: {terms}]")
        return lines

    def render_need(self, need: str) -> List[str]:
        cands = docs.find_api_candidates(need, limit=self.candidate_limit)
        lines = [f"### Need: {need}"]
        if not cands:
            lines.append("Status: UNRESOLVED — refine query via query_api_detail.py.")
            return lines
        high_cnt = sum(c["confidence"] == "HIGH" for c in cands)
        status = "ONE_HIGH_CONFIDENCE_CANDIDATE" if high_cnt == 1 else ("AMBIGUOUS_HIGH_CONFIDENCE_CANDIDATES" if high_cnt > 1 else "REVIEW_CANDIDATES")
        lines.append(f"Status: {status}")
        for idx, c in enumerate(cands, 1):
            terms = ", ".join(c["matched_terms"]) or "none"
            lines.append(f"## Candidate {idx}: `{c['canonical_symbol']}` ({c['symbol_kind']}) [{c['confidence']}; score={c['score']:.1f}; matched={terms}]")
            if c["symbol_kind"] == "method":
                if c.get("purpose"):
                    lines.append(_trim_text(c["purpose"], 320))
                lines.extend(self._render_call_variants(c["canonical_call"]))
            else:
                lines.extend(self._render_member(c["canonical_member"]))
        return lines

    def build_bundle(self, hints: Sequence[str], needs: Sequence[str]) -> str:
        sections = [
            f"# Abaqus {self.version} Grounded API Bundle",
            "",
            "Use verified symbols verbatim with exact receiver paths and overload argument names.",
        ]
        if hints:
            sections.extend(("", "# Symbol Verifications"))
            for h in hints:
                sections.extend(("", *self.render_hint(h)))
        if needs:
            sections.extend(("", "# Operation Needs"))
            for n in needs:
                sections.extend(("", *self.render_need(n)))
        return "\n".join(sections)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--need", action="append", default=[], help="Operation need query.")
    parser.add_argument("--hint", action="append", default=[], help="Canonical Receiver.symbol hint.")
    parser.add_argument("--version", help="Abaqus release year, e.g. 2024 or 2026.")
    parser.add_argument("--limit", type=int, default=3, help="Max candidates per need (1-5).")
    parser.add_argument("--self-check", action="store_true", help="Emit JSON health summary.")
    args = parser.parse_args(argv)

    if args.self_check or (not args.need and not args.hint):
        db_file = configure_version(args.version or "2024")
        print(json.dumps({"status": "ok", "self_check": True, "script": "query_api_bundle.py", "db": db_file.name}, indent=2))
        return 0

    db_file = configure_version(args.version)
    ver = db_file.stem.removeprefix("abaqus_api_")
    print(ApiContextAssembler(ver, args.limit).build_bundle(args.hint, args.need))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
