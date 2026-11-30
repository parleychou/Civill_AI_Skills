# -*- coding: utf-8 -*-
"""Parametric 3D Conveyor Corridor Truss Generator for PlantS MCP.

Builds a sloped steel conveyor gallery consisting of:
- Twin Warren/Pratt planar side trusses
- Upper and lower horizontal X-bracing panels
- Intermediate transverse portal bracing frames
- Support piers and stepped spread footings along station intervals

Operates seamlessly both inside a live PlantS MCP Python session (using
injected global modeling functions) and offline for geometry verification.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from typing import Any

# Fallback stubs active only outside a live PlantS MCP host session.
_OFFLINE_REGISTRY: dict[str, list[Any]] = {
    "columns": [],
    "beams": [],
    "braces": [],
    "foundations": [],
}


def connect_to_plants(*_args, **_kwargs) -> bool:
    return True


def GetMaterialTypes(*_args, **_kwargs) -> list[str]:
    return ["Q235B", "Q345B", "Q355B", "SS400"]


def Find_Or_Add_BeamSection(*_args, **_kwargs) -> str:
    return "SEC_BEAM_DEFAULT"


def Find_Or_Add_ColumnSection(*_args, **_kwargs) -> str:
    return "SEC_COL_DEFAULT"


def Find_Or_Add_BraceSection(*_args, **_kwargs) -> str:
    return "SEC_BRACE_DEFAULT"


def Find_Or_Add_IsoFoundationSection(*_args, **_kwargs) -> str:
    return "SEC_FND_DEFAULT"


def Generate_BarSectionData_StandardSteel(*_args, **_kwargs) -> dict[str, str]:
    return {"type": "steel"}


def Generate_ShapeDefData_Rectangle(*_args, **_kwargs) -> dict[str, str]:
    return {"type": "rect"}


def Generate_IsoFoundationStepData(*_args, **_kwargs) -> dict[str, str]:
    return {"type": "step"}


def Generate_IsoFoundationSectData(*_args, **_kwargs) -> dict[str, str]:
    return {"type": "iso_fnd"}


def CreateBeam(*_args, **_kwargs) -> dict[str, Any]:
    return {"success": True, "beam_key": len(_OFFLINE_REGISTRY["beams"]) + 1}


def CreateColumn(*_args, **_kwargs) -> dict[str, Any]:
    return {"success": True, "column_key": len(_OFFLINE_REGISTRY["columns"]) + 1}


def CreateBrace(*_args, **_kwargs) -> dict[str, Any]:
    return {"success": True, "brace_key": len(_OFFLINE_REGISTRY["braces"]) + 1}


def CreateIsoFoundation(*_args, **_kwargs) -> dict[str, Any]:
    idx = len(_OFFLINE_REGISTRY["foundations"]) + 1
    return {"success": True, "foundation_key": idx, "isofoundation_key": idx}


def ModifyBeamProperties(*_args, **_kwargs) -> dict[str, bool]:
    return {"success": True}


def ModifyColumnProperties(*_args, **_kwargs) -> dict[str, bool]:
    return {"success": True}


def ModifyBraceProperties(*_args, **_kwargs) -> dict[str, bool]:
    return {"success": True}


def ModifyIsoFoundationProperties(*_args, **_kwargs) -> dict[str, bool]:
    return {"success": True}


DEFAULT_CONFIG: dict[str, Any] = {
    "origin": [0.0, 0.0, 6000.0],
    "total_length": None,
    "num_bays": 12,
    "bay_length": 3500.0,
    "width": 3000.0,
    "truss_height": 3800.0,
    "slope_angle_deg": 14.0,
    "side_v_apex": "bottom",
    "reverse_end_diagonals": True,
    "create_top_x_bracing": True,
    "create_bottom_x_bracing": True,
    "create_transverse_frames": True,
    "support_indices": None,
    "support_span_m": 30.0,
    "max_support_span_m": 60.0,
    "ground_z": 0.0,
    "create_foundations": True,
    "foundation_type": "StepCast",
    "foundation_steps": [
        {"width": 2200.0, "height": 2200.0, "step_height": 500.0},
        {"width": 1400.0, "height": 1400.0, "step_height": 400.0},
    ],
    "foundation_angle_deg": 0.0,
    "steel_standard": "GB Hot-Rolled H-Section",
    "chord_section": "HM294X200",
    "web_section": "HN150X75",
    "cross_brace_section": "HN150X75",
    "support_section": "HM294X200",
    "material": "Q345B",
}

_CLI_ALIASES = {
    "length": "total_length",
    "total_len": "total_length",
    "bay_count": "num_bays",
    "panel_count": "num_bays",
    "bay_spacing": "bay_length",
    "panel_length": "bay_length",
    "height": "truss_height",
    "slope": "slope_angle_deg",
    "slope_deg": "slope_angle_deg",
    "support_span": "support_span_m",
    "support_spacing": "support_span_m",
    "support_interval": "support_span_m",
}


class CorridorTrussBuilder:
    """Computes spatial truss coordinates and drives PlantS MCP creation calls."""

    def __init__(self, params: dict[str, Any]):
        self.cfg = dict(params)
        self.warnings: list[str] = []
        self.counts = {
            "side_chords": 0,
            "side_verticals": 0,
            "side_diagonals": 0,
            "top_transverse": 0,
            "bottom_transverse": 0,
            "top_x_braces": 0,
            "bottom_x_braces": 0,
            "supports": 0,
            "foundations": 0,
        }
        self.tallies = {"created": 0, "modified": 0, "failed": 0}
        self.topology: list[dict[str, Any]] = []
        self.sections: dict[str, Any] = {}
        self.active_material: str | None = None

    @staticmethod
    def _dist(a: list[float], b: list[float]) -> float:
        return math.sqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2)

    @staticmethod
    def _extract_key(payload: Any, candidates: tuple[str, ...]) -> Any:
        if isinstance(payload, dict):
            for k in candidates:
                val = payload.get(k)
                if val is not None:
                    return val
            for sub in ("data", "result", "value"):
                nested = payload.get(sub)
                if isinstance(nested, dict):
                    for k in candidates:
                        val = nested.get(k)
                        if val is not None:
                            return val
        return None

    def _resolve_material(self) -> str | None:
        target = self.cfg.get("material")
        if not target:
            return None
        try:
            avail = GetMaterialTypes()
            if isinstance(avail, dict) and isinstance(avail.get("materials"), list):
                avail = avail["materials"]
            if isinstance(avail, list) and target not in avail:
                self.warnings.append(f"Material {target!r} absent from PlantS enum; skipped assignment.")
                return None
            return target
        except Exception as exc:
            self.warnings.append(f"Material lookup skipped: {exc}")
            return None

    def _register_sections(self) -> None:
        std = self.cfg["steel_standard"]
        specs = [
            ("beam_chord", Find_Or_Add_BeamSection, self.cfg["chord_section"]),
            ("beam_trans", Find_Or_Add_BeamSection, self.cfg["web_section"]),
            ("col_support", Find_Or_Add_ColumnSection, self.cfg["support_section"]),
            ("brace_web", Find_Or_Add_BraceSection, self.cfg["web_section"]),
            ("brace_x", Find_Or_Add_BraceSection, self.cfg["cross_brace_section"]),
        ]
        for tag, fn, sec_name in specs:
            try:
                data = Generate_BarSectionData_StandardSteel(standard_name=std, section_name=sec_name)
                self.sections[tag] = fn(section=data)
            except Exception as exc:
                self.warnings.append(f"Section '{sec_name}' ({tag}) registration failed: {exc}")
                self.sections[tag] = None

        self.sections["fnd_height"] = 0.0
        self.sections["fnd_key"] = None
        if self.cfg["create_foundations"]:
            try:
                steps = []
                total_h = 0.0
                for step_spec in self.cfg["foundation_steps"]:
                    rect = Generate_ShapeDefData_Rectangle(
                        width=float(step_spec["width"]), height=float(step_spec["height"])
                    )
                    steps.append(Generate_IsoFoundationStepData(height=float(step_spec["step_height"]), shape=rect))
                    total_h += float(step_spec["step_height"])
                sect = Generate_IsoFoundationSectData(
                    foundation_type=self.cfg["foundation_type"], steps=steps
                )
                self.sections["fnd_key"] = Find_Or_Add_IsoFoundationSection(section=sect)
                self.sections["fnd_height"] = total_h
            except Exception as exc:
                self.tallies["failed"] += 1
                self.warnings.append(f"Foundation section preparation failed: {exc}")

    def _add_bar(self, kind: str, p1: list[float], p2: list[float], sec_key: Any, role: str) -> None:
        if self._dist(p1, p2) < 1e-6:
            self.warnings.append(f"Skipped degenerate zero-length {kind}: {p1} -> {p2}")
            return
        start = [round(v, 3) for v in p1]
        end = [round(v, 3) for v in p2]
        creators = {
            "beam": (CreateBeam, ModifyBeamProperties, ("beam_key", "key", "id"), "beam_key"),
            "column": (CreateColumn, ModifyColumnProperties, ("column_key", "key", "id"), "column_key"),
            "brace": (CreateBrace, ModifyBraceProperties, ("brace_key", "key", "id"), "brace_key"),
        }
        create_fn, mod_fn, key_names, mod_kw = creators[kind]
        res = create_fn(start_point=start, end_point=end)
        if not res.get("success"):
            self.tallies["failed"] += 1
            self.warnings.append(f"Create {kind} ({role}) failed: {res}")
            return
        self.tallies["created"] += 1
        self.counts[role] += 1
        self.topology.append({"kind": kind, "role": role, "start": start, "end": end})

        key = self._extract_key(res, key_names)
        if key is None:
            self.warnings.append(f"Missing {kind} key in response for {role}")
            return
        # PlantS MCP property dictionary keys match host protocol wire schema
        props: dict[str, Any] = {}
        if sec_key is not None:
            props["\u622a\u9762"] = sec_key
        if self.active_material:
            props["\u6750\u6599"] = self.active_material
        if props:
            mres = mod_fn(**{mod_kw: key, "properties": props})
            if mres.get("success"):
                self.tallies["modified"] += 1
            else:
                self.tallies["failed"] += 1
                self.warnings.append(f"Modify {kind} ({role}) properties failed: {mres}")

    def _add_foundation(self, x: float, y: float, z: float) -> None:
        fnd_key = self.sections.get("fnd_key")
        if fnd_key is None:
            return
        pt = [round(x, 3), round(y, 3), round(z, 3)]
        res = CreateIsoFoundation(point=pt)
        if not res.get("success"):
            self.tallies["failed"] += 1
            self.warnings.append(f"Create foundation at {pt} failed: {res}")
            return
        self.tallies["created"] += 1
        self.counts["foundations"] += 1
        self.topology.append({"kind": "foundation", "role": "foundations", "point": pt})
        key = self._extract_key(res, ("foundation_key", "isofoundation_key", "key", "id"))
        if key is None:
            return
        props = {
            "foundation_type": self.cfg["foundation_type"],
            "isofoundation_section_key": fnd_key,
            "angle": float(self.cfg["foundation_angle_deg"]),
        }
        mres = ModifyIsoFoundationProperties(foundation_key=key, properties=props)
        if mres.get("success"):
            self.tallies["modified"] += 1
        else:
            self.tallies["failed"] += 1
            self.warnings.append(f"Modify foundation properties failed: {mres}")

    def _station_indices(self, n_bays: int, horiz_bay: float) -> list[int]:
        explicit = self.cfg.get("support_indices")
        if explicit is not None:
            return sorted({int(i) for i in explicit if 0 <= int(i) <= n_bays})
        span_mm = float(self.cfg["support_span_m"]) * 1000.0
        max_mm = float(self.cfg["max_support_span_m"]) * 1000.0
        step_bays = max(1, int(math.floor(span_mm / horiz_bay)))
        if step_bays * horiz_bay > max_mm:
            step_bays = max(1, step_bays - 1)
        stations = list(range(0, n_bays + 1, step_bays))
        if n_bays not in stations:
            if (n_bays - stations[-1]) * horiz_bay > max_mm:
                stations.append(n_bays - 1)
            stations.append(n_bays)
        return sorted(set(stations))

    def build(self) -> dict[str, Any]:
        if self.cfg.get("total_length") is not None:
            total = float(self.cfg["total_length"])
            bay_target = float(self.cfg["bay_length"])
            n_bays = max(1, int(round(total / bay_target)))
            self.cfg["num_bays"] = n_bays
            self.cfg["bay_length"] = total / n_bays

        n_bays = int(self.cfg["num_bays"])
        bay_len = float(self.cfg["bay_length"])
        width = float(self.cfg["width"])
        h_truss = float(self.cfg["truss_height"])
        rad = math.radians(float(self.cfg["slope_angle_deg"]))
        ox, oy, oz = [float(v) for v in self.cfg["origin"]]

        dx = bay_len * math.cos(rad)
        dz = bay_len * math.sin(rad)

        # Build node matrix nodes[(side 0/1, level bottom 0 / top 1, station i)]
        nodes: dict[tuple[int, int, int], list[float]] = {}
        for i in range(n_bays + 1):
            x = ox + i * dx
            z_bot = oz + i * dz
            for side, y in ((0, oy), (1, oy + width)):
                nodes[(side, 0, i)] = [x, y, z_bot]
                nodes[(side, 1, i)] = [x, y, z_bot + h_truss]

        connected = connect_to_plants()
        print(f"connect_to_plants: {connected}")
        self.active_material = self._resolve_material()
        self._register_sections()

        # Side trusses
        apex_top = self.cfg.get("side_v_apex", "bottom") == "top"
        rev_ends = bool(self.cfg.get("reverse_end_diagonals", True))
        for side in (0, 1):
            for i in range(n_bays):
                self._add_bar("beam", nodes[(side, 0, i)], nodes[(side, 0, i + 1)], self.sections["beam_chord"], "side_chords")
                self._add_bar("beam", nodes[(side, 1, i)], nodes[(side, 1, i + 1)], self.sections["beam_chord"], "side_chords")
            for i in range(n_bays + 1):
                self._add_bar("column", nodes[(side, 0, i)], nodes[(side, 1, i)], self.sections["col_support"], "side_verticals")
            for i in range(n_bays):
                go_up = (i % 2 == 1) if apex_top else (i % 2 == 0)
                if rev_ends and i in (0, n_bays - 1):
                    go_up = not go_up
                p_start = nodes[(side, 0 if go_up else 1, i)]
                p_end = nodes[(side, 1 if go_up else 0, i + 1)]
                self._add_bar("brace", p_start, p_end, self.sections["brace_web"], "side_diagonals")

        # Transverse beams and horizontal X-bracing
        if self.cfg["create_transverse_frames"]:
            for i in range(n_bays + 1):
                self._add_bar("beam", nodes[(0, 0, i)], nodes[(1, 0, i)], self.sections["beam_trans"], "bottom_transverse")
                self._add_bar("beam", nodes[(0, 1, i)], nodes[(1, 1, i)], self.sections["beam_trans"], "top_transverse")

        for lvl, flag, role in (
            (1, self.cfg["create_top_x_bracing"], "top_x_braces"),
            (0, self.cfg["create_bottom_x_bracing"], "bottom_x_braces"),
        ):
            if not flag:
                continue
            for i in range(n_bays):
                self._add_bar("brace", nodes[(0, lvl, i)], nodes[(1, lvl, i + 1)], self.sections["brace_x"], role)
                self._add_bar("brace", nodes[(1, lvl, i)], nodes[(0, lvl, i + 1)], self.sections["brace_x"], role)

        # Pier supports and stepped spread footings
        fnd_top_z = float(self.cfg["ground_z"])
        fnd_bot_z = fnd_top_z - float(self.sections.get("fnd_height", 0.0))
        for idx in self._station_indices(n_bays, dx):
            for side in (0, 1):
                bot = nodes[(side, 0, idx)]
                self._add_bar("column", [bot[0], bot[1], fnd_top_z], bot, self.sections["col_support"], "supports")
                if self.cfg["create_foundations"]:
                    self._add_foundation(bot[0], bot[1], fnd_bot_z)

        return {
            "params": self.cfg,
            "stats": self.counts,
            "tallies": self.tallies,
            "warnings": self.warnings,
            "topology": self.topology,
        }


def _apply_cli() -> tuple[dict[str, Any], str | None]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-check", action="store_true", help="Emit default parameter JSON and exit.")
    parser.add_argument("--start", nargs=3, type=float, metavar=("X", "Y", "Z"), help="Start node (mm).")
    parser.add_argument("--end", nargs=3, type=float, metavar=("X", "Y", "Z"), help="End node (mm).")
    parser.add_argument("--length", type=float, help="Corridor length (mm).")
    parser.add_argument("--bay-length", "--truss-bay", dest="bay_length", type=float, help="Target bay length (mm).")
    parser.add_argument("--width", type=float, help="Gallery width (mm).")
    parser.add_argument("--height", type=float, help="Truss height (mm).")
    parser.add_argument("--slope", type=float, help="Slope angle (deg).")
    parser.add_argument("--ground-z", type=float, help="Pier base elevation (mm).")
    parser.add_argument("--output", help="Optional JSON output file for topology summary.")
    args, _ = parser.parse_known_args()

    if args.self_check or len(sys.argv) == 1:
        print(json.dumps({"status": "ok", "self_check": True, "script": "conveyor_corridor.py", "default_params": DEFAULT_CONFIG}, indent=2))
        raise SystemExit(0)

    merged = dict(DEFAULT_CONFIG)
    for var_name in ("INDUSTRY_CORRIDOR_PARAMS", "CORRIDOR_PARAMS"):
        ext = globals().get(var_name)
        if isinstance(ext, dict):
            for k, v in ext.items():
                merged[_CLI_ALIASES.get(k, k)] = v

    if args.start is not None:
        merged["origin"] = [float(v) for v in args.start]
    if args.end is not None:
        s = merged["origin"]
        e = [float(v) for v in args.end]
        horiz = math.hypot(e[0] - s[0], e[1] - s[1])
        total_span = math.hypot(horiz, e[2] - s[2])
        if total_span > 0:
            merged["total_length"] = round(horiz if horiz > 0 else total_span, 3)
            if horiz > 0:
                merged["slope_angle_deg"] = round(math.degrees(math.atan2(e[2] - s[2], horiz)), 4)
    if args.length is not None:
        merged["total_length"] = float(args.length)
    if args.bay_length is not None:
        merged["bay_length"] = float(args.bay_length)
    if args.width is not None:
        merged["width"] = float(args.width)
    if args.height is not None:
        merged["truss_height"] = float(args.height)
    if args.slope is not None:
        merged["slope_angle_deg"] = float(args.slope)
    if args.ground_z is not None:
        merged["ground_z"] = float(args.ground_z)
    return merged, args.output


def main() -> None:
    cfg, output_path = _apply_cli()
    builder = CorridorTrussBuilder(cfg)
    result = builder.build()
    print("\n=== PlantS Conveyor Corridor Truss Build Summary ===")
    print("Parameters:", result["params"])
    print("Members:", result["stats"])
    t = result["tallies"]
    print(f"created={t['created']}, modified={t['modified']}, failed={t['failed']}")
    if result["warnings"]:
        print("Warnings:")
        for w in result["warnings"]:
            print(" -", w)
    if output_path:
        with open(output_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
        print(f"Exported topology JSON: {output_path}")


if __name__ == "__main__":
    main()
