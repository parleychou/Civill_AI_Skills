# -*- coding: utf-8 -*-
"""Schema-driven normalization and naming verification for Abaqus analysis_spec JSON."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple


SCHEMA_FILE = Path(__file__).resolve().parent.parent / "references" / "analysis-spec.schema.json"

_COLLECTION_TO_DEF: Tuple[Tuple[str, str], ...] = (
    ("materials", "material"),
    ("geometry", "geometry"),
    ("steps", "step"),
    ("boundary_conditions", "boundaryCondition"),
    ("connections", "connection"),
    ("loads", "load"),
    ("mesh", "mesh"),
    ("outputs", "output"),
    ("acceptance_criteria", "acceptanceCriterion"),
)

_ID_KIND_BY_SECTION: Dict[str, str] = {
    "materials": "object",
    "geometry": "part",
    "steps": "object",
    "boundary_conditions": "object",
    "connections": "object",
    "loads": "object",
    "outputs": "object",
}

_BASE_BAD_CHARS: Set[str] = {".", '"', "\\"}
_MODEL_BAD_CHARS: Set[str] = set("$&*~!()[]{}|;'`\u201c\u201d,.?/\\><")
_JOB_BAD_CHARS: Set[str] = _MODEL_BAD_CHARS | {" ", ":"}
_TEXT_FIELDS: Tuple[str, ...] = (
    "id", "kind", "source", "step", "region", "metric", "operator", "previous", "geometry", "name", "role",
)


class AnalysisSpecNormalizer:
    """Validates schema adherence, normalizes aliases/casing, and enforces Abaqus CAE naming rules."""

    def __init__(self, schema: Optional[Dict[str, Any]] = None) -> None:
        self.schema = schema if schema is not None else json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        self.errors: List[Dict[str, str]] = []
        self.warnings: List[Dict[str, str]] = []

    def _err(self, code: str, jpath: str, msg: str) -> None:
        self.errors.append({"code": code, "path": jpath, "message": msg})

    def _warn(self, code: str, jpath: str, msg: str) -> None:
        self.warnings.append({"code": code, "path": jpath, "message": msg})

    def _clean_text(self, value: Any, jpath: str) -> Any:
        if not isinstance(value, str) or not value.strip():
            self._err("INVALID_STRING", jpath, "expected non-empty string")
            return value
        return value.strip()

    def _check_cae_identifier(self, value: Any, jpath: str, kind: str = "object") -> Any:
        if not isinstance(value, str) or not value.strip():
            return value
        trimmed = value.strip()
        problems: List[str] = []
        max_len = 80 if kind in {"model", "part", "instance", "set", "surface", "feature", "job"} else 38
        if value != trimmed:
            problems.append("leading or trailing whitespace not permitted")
        if trimmed.startswith("_") or trimmed.endswith("_"):
            problems.append("cannot start or end with '_'")
        if trimmed[0].isdigit() and kind not in {"model", "job"}:
            problems.append("cannot start with a digit")
        if trimmed.casefold() == "assembly":
            problems.append("'Assembly' is reserved in Abaqus/CAE")

        bad_set = set(_BASE_BAD_CHARS)
        if kind == "model":
            bad_set |= _MODEL_BAD_CHARS
        elif kind == "job":
            bad_set |= _JOB_BAD_CHARS
            if trimmed.startswith("-"):
                problems.append("job name cannot start with '-'")
        found_bad = sorted(ch for ch in bad_set if ch in trimmed)
        if found_bad:
            problems.append("disallowed characters: " + " ".join(repr(c) for c in found_bad))
        if len(trimmed) > max_len:
            problems.append(f"exceeds {max_len}-char length ceiling for {kind}")

        if problems:
            self._err("INVALID_ABAQUS_NAME", jpath, "; ".join(problems))
        return trimmed

    def _normalize_record(self, obj: Any, jpath: str, def_spec: Dict[str, Any]) -> Any:
        if not isinstance(obj, dict):
            self._err("INVALID_TYPE", jpath, "expected JSON object")
            return obj

        allowed = set(def_spec.get("properties", {}))
        for extra in sorted(set(obj) - allowed):
            self._err("UNKNOWN_FIELD", f"{jpath}.{extra}", "unexpected property for analysis_spec 1.0")
        for req in def_spec.get("required", []):
            if req not in obj:
                self._err("MISSING_FIELD", f"{jpath}.{req}", "required property absent")

        out = copy.deepcopy(obj)
        for fld in _TEXT_FIELDS:
            if fld in out:
                out[fld] = self._clean_text(out[fld], f"{jpath}.{fld}")
        return out

    def run(self, raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            self._err("INVALID_TYPE", "$", "root analysis_spec must be a JSON object")
            return {"status": "FAIL", "errors": self.errors, "warnings": [], "analysis_spec": raw}

        doc = copy.deepcopy(raw)
        top_props = self.schema["properties"]
        for extra in sorted(set(raw) - set(top_props)):
            self._err("UNKNOWN_FIELD", f"$.{extra}", "unexpected root field for analysis_spec 1.0")
        for req in self.schema["required"]:
            if req not in raw:
                self._err("MISSING_FIELD", f"$.{req}", "missing required root field")

        if "schema_version" in raw and raw["schema_version"] != "1.0":
            self._err("UNSUPPORTED_SCHEMA_VERSION", "$.schema_version", "expected schema_version '1.0'")

        self._normalize_analysis_type(raw, doc)

        for key, kind in (("model_name", "model"), ("job_name", "job")):
            if key in raw:
                doc[key] = self._check_cae_identifier(raw[key], f"$.{key}", kind)

        if "units" in raw:
            u_def = self.schema["$defs"]["units"]
            doc["units"] = self._normalize_record(raw["units"], "$.units", u_def)
            if isinstance(doc["units"], dict):
                for req in u_def["required"]:
                    if req in doc["units"]:
                        doc["units"][req] = self._clean_text(doc["units"][req], f"$.units.{req}")

        for list_key, def_key in _COLLECTION_TO_DEF:
            if list_key in raw:
                self._normalize_collection(list_key, def_key, raw[list_key], doc)

        status = "FAIL" if self.errors else ("WARN" if self.warnings else "PASS")
        return {
            "status": status,
            "errors": self.errors,
            "warnings": self.warnings,
            "analysis_spec": doc,
        }

    def _normalize_analysis_type(self, raw: Dict[str, Any], doc: Dict[str, Any]) -> None:
        if "analysis_type" not in raw:
            return
        val = self._clean_text(raw["analysis_type"], "$.analysis_type")
        if not isinstance(val, str) or not val:
            return
        spec = self.schema["properties"]["analysis_type"]
        canon = {item.casefold(): item for item in spec["enum"]}
        alias_map = {k.strip().casefold(): v for k, v in spec.get("x-aliases", {}).items()}
        low = val.casefold()
        if low in canon:
            doc["analysis_type"] = canon[low]
        elif low in alias_map:
            doc["analysis_type"] = alias_map[low]
            self._warn("ANALYSIS_TYPE_ALIAS_NORMALIZED", "$.analysis_type", f"mapped '{val}' -> '{alias_map[low]}'")
        elif low == "contact":
            self._err("CONTACT_IS_NOT_A_PROCEDURE", "$.analysis_type", "declare contact in $.connections and select a solver step procedure")
        else:
            self._err("UNSUPPORTED_ANALYSIS_TYPE", "$.analysis_type", f"choose one of: {', '.join(spec['enum'])}")

    def _normalize_collection(self, section: str, def_key: str, entries: Any, doc: Dict[str, Any]) -> None:
        if not isinstance(entries, list):
            self._err("INVALID_TYPE", f"$.{section}", "expected JSON array")
            return
        min_items = self.schema["properties"][section].get("minItems", 0)
        if len(entries) < min_items:
            self._err("TOO_FEW_ITEMS", f"$.{section}", f"requires at least {min_items} element(s)")

        item_def = self.schema["$defs"][def_key]
        out_list: List[Any] = []
        seen_ids: Set[str] = set()
        id_kind = _ID_KIND_BY_SECTION.get(section)

        for idx, item in enumerate(entries):
            ipath = f"$.{section}[{idx}]"
            norm_item = self._normalize_record(item, ipath, item_def)
            out_list.append(norm_item)
            if not isinstance(norm_item, dict):
                continue

            if id_kind and "id" in item:
                norm_item["id"] = self._check_cae_identifier(item["id"], f"{ipath}.id", id_kind)
            item_id = norm_item.get("id")
            if isinstance(item_id, str) and item_id:
                dedup = item_id.casefold() if id_kind else item_id
                if dedup in seen_ids:
                    self._err("DUPLICATE_ID", f"{ipath}.id", f"duplicate identifier '{item_id}' in {section}")
                seen_ids.add(dedup)

            if section == "geometry" and isinstance(norm_item.get("regions"), list):
                norm_item["regions"] = [
                    self._check_cae_identifier(reg, f"{ipath}.regions[{ri}]", "set")
                    for ri, reg in enumerate(norm_item["regions"])
                ]
            elif section == "outputs" and "variables" in norm_item:
                self._normalize_output_vars(norm_item, ipath)
            elif section == "connections" and "regions" in norm_item:
                self._normalize_conn_regions(norm_item, ipath)
            elif section == "mesh":
                self._normalize_mesh_entry(norm_item, ipath, item_def)
            elif section == "acceptance_criteria" and "operator" in norm_item:
                ops = item_def["properties"]["operator"]["enum"]
                if norm_item["operator"] not in ops:
                    self._err("INVALID_OPERATOR", f"{ipath}.operator", f"must be one of: {', '.join(ops)}")

        doc[section] = out_list

    def _normalize_output_vars(self, item: Dict[str, Any], ipath: str) -> None:
        vars_list = item["variables"]
        if not isinstance(vars_list, list) or not vars_list:
            self._err("INVALID_VARIABLES", f"{ipath}.variables", "must be a non-empty array")
        elif any(not isinstance(v, str) or not v.strip() for v in vars_list):
            self._err("INVALID_VARIABLES", f"{ipath}.variables", "entries must be non-empty strings")
        else:
            item["variables"] = [v.strip().upper() for v in vars_list]

    def _normalize_conn_regions(self, item: Dict[str, Any], ipath: str) -> None:
        regs = item["regions"]
        if not isinstance(regs, list):
            self._err("INVALID_TYPE", f"{ipath}.regions", "expected array of connection regions")
            return
        reg_def = self.schema["$defs"]["connectionRegion"]
        cleaned: List[Any] = []
        for ri, reg in enumerate(regs):
            rpath = f"{ipath}.regions[{ri}]"
            obj = self._normalize_record(reg, rpath, reg_def)
            if isinstance(obj, dict) and "name" in obj:
                obj["name"] = self._check_cae_identifier(obj["name"], f"{rpath}.name", "surface")
            cleaned.append(obj)
        item["regions"] = cleaned

    def _normalize_mesh_entry(self, item: Dict[str, Any], ipath: str, mesh_def: Dict[str, Any]) -> None:
        if "element_library" in item:
            lib = self._clean_text(item["element_library"], f"{ipath}.element_library")
            if isinstance(lib, str) and lib:
                lib_up = lib.upper()
                item["element_library"] = lib_up
                allowed = mesh_def["properties"]["element_library"]["enum"]
                if lib_up not in allowed:
                    self._err("INVALID_ELEMENT_LIBRARY", f"{ipath}.element_library", f"expected one of: {', '.join(allowed)}")
        if "element_types" in item:
            etypes = item["element_types"]
            if not isinstance(etypes, list) or any(not isinstance(e, str) or not e.strip() for e in etypes):
                self._err("INVALID_ELEMENT_TYPES", f"{ipath}.element_types", "expected list of non-empty element codes")
            else:
                item["element_types"] = [e.strip().upper() for e in etypes]


def normalize_analysis_spec(raw: Any) -> Dict[str, Any]:
    return AnalysisSpecNormalizer().run(raw)
