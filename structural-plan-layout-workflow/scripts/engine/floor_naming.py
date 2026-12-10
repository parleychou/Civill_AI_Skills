# -*- coding: utf-8 -*-
import os
import re
from pathlib import Path


FLOOR_PREFIX_RE = re.compile(r"^(?:[BR]\d*F|\d+F)$", re.IGNORECASE)


def normalize_floor_prefix(value, default="2F"):
    text = str(value or "").strip()
    if not text:
        return default
    if text.lower().endswith(".dwg"):
        text = Path(text).stem
    upper = text.strip().upper()
    if not upper:
        return default

    # Match basement like B1F, B2F, B1
    match = re.search(r"\b(B\d+F?)\b", upper)
    if match:
        token = match.group(1)
        return token if token.endswith("F") else f"{token}F"

    # Match roof like R1F, RF, ROOF, 屋面
    match = re.search(r"\b(R\d*F)\b", upper)
    if match:
        return match.group(1)
    if "ROOF" in upper or "屋面" in text:
        return "RF"

    # Match standard 1F, 2F, 18F (including stems like 2F2)
    match = re.search(r"(\d+F)", upper)
    if match:
        return match.group(1)

    # Match F1, F2, F18 (common in IFC/THAPE naming)
    match = re.search(r"\bF(\d+)\b", upper)
    if match:
        return f"{match.group(1)}F"

    # Match Chinese floor names like 2层, 18层
    match = re.search(r"(\d+)\s*层", text)
    if match:
        return f"{match.group(1)}F"

    return default


def resolve_floor_prefix(floor_prefix=None, doc_name=None, env_var="PLAN_FLOOR_PREFIX", default="2F"):
    if floor_prefix:
        return normalize_floor_prefix(floor_prefix, default=default)
    env_value = os.environ.get(env_var, "")
    if env_value:
        return normalize_floor_prefix(env_value, default=default)
    if doc_name:
        return normalize_floor_prefix(doc_name, default=default)
    return default


def build_beam_id(floor_prefix, beam_code, index):
    prefix = normalize_floor_prefix(floor_prefix)
    return f"{prefix}-{beam_code}-{int(index):03d}"


def strip_floor_prefix(identifier):
    text = str(identifier or "").strip()
    parts = text.split("-")
    if len(parts) >= 3 and FLOOR_PREFIX_RE.match(parts[0]):
        return "-".join(parts[1:])
    return text
