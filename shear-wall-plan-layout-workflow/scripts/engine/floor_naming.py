# -*- coding: utf-8 -*-
"""Floor prefix normalization and structural member ID formatting for shear-wall layouts."""

from __future__ import annotations

import re


def normalize_floor_prefix(value, default="1F"):
    text = str(value or "").strip()
    if not text:
        return default
    if text.lower().endswith((".dwg", ".dxf")):
        text = text[:-4]
    text = text.strip()
    match = re.match(r"^(B?\d+F|R\d*F|RF|STD\d+)", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).upper()
    cn_match = re.search(r"([一二三四五六七八九十\d]+~[一二三四五六七八九十\d]+层|[一二三四五六七八九十\d]+层|首层|屋面层?|顶层|夹层|标准层)", text)
    if cn_match:
        token = cn_match.group(1)
        if token == "首层":
            return "1F"
        if "屋面" in token or token == "顶层":
            return "RF"
        if token == "夹层":
            return "MF"
        return token
    cleaned = re.sub(r"[^0-9A-Za-z_]+", "", text)
    return cleaned.upper() if cleaned else default


def resolve_floor_prefix(floor_prefix=None, doc_name=None, default="1F"):
    if floor_prefix:
        return normalize_floor_prefix(floor_prefix, default=default)
    if doc_name:
        return normalize_floor_prefix(doc_name, default=default)
    return default


def build_member_id(floor_prefix, member_kind, index):
    prefix = normalize_floor_prefix(floor_prefix)
    return f"{prefix}-{member_kind}-{int(index):03d}"


def strip_floor_prefix(member_id):
    text = str(member_id or "").strip()
    if not text:
        return ""
    match = re.match(r"^[^-]+-((?:SW|LL|MBV|MB|CB|EB|SB|SLAB|WALL)-\d+)$", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).upper()
    return text
