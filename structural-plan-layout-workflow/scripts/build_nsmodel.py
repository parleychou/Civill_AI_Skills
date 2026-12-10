# -*- coding: utf-8 -*-
"""Build a live YJK model via NSMcp (when YJK is available) or build NSModel directly (without YJK)."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from floor_alignment import compute_axis_alignment_translation, translate_floor_layout
from load_assignment import export_beam_loads_csv
from project_config import load_project_config
from tools.export_plan_to_ydb import annotate_slabs, beam_section, line_length, rotation_deg


DEFAULT_NSMCP_URL = "http://127.0.0.1:52312/mcp"
DEFAULT_CARD_NAME = "勤劳的企鹅"
STANDALONE_USINGS = "\n".join(
    [
        "using System;",
        "using System.Collections.Generic;",
        "using NSFramework;",
        "using NSFramework.NSElement;",
        "using NSFramework.NSModel;",
        "using NSGeo.Geometry;",
    ]
)
HOST_USINGS = "\n".join(
    [
        "using PenguinNewCards.Utilities;",
        "using NSFemBuilder.YJKBuilder;",
    ]
)
HOST_CODE_BUILD_AND_SAVE = """UnsafeNativeFunctions.AbortCurrentCmdYJKBlocking2023();

UnsafeNativeFunctions.ExecuteFunctionInYJK(obj =>
{
    try
    {
        int rc = NSYJKBuilder.BuildYJKModelForAllProduct(nsModel);
        Print("YJK_BUILD rc=" + rc);
    }
    catch (System.Exception ex)
    {
        Print("YJK_BUILD_ERROR " + ex.Message);
    }
});

UnsafeNativeFunctions.ExecuteFunctionInYJK(obj =>
{
    try
    {
        NSYJKReader.CommandYJKSave();
        Print("YJK_SAVE ok");
    }
    catch (System.Exception ex)
    {
        Print("YJK_SAVE_ERROR " + ex.Message);
    }
});"""


def _fmt(val: float) -> str:
    rounded = round(float(val), 3)
    if abs(rounded) <= 1e-6:
        rounded = 0.0
    if abs(rounded - round(rounded)) <= 1e-6:
        return f"{int(round(rounded))}.0"
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def collect_layout_payload_from_cad(cfg: dict[str, Any], source: str = "drawn", dwg_override: str | None = None) -> dict[str, Any]:
    """Collect aligned multi-floor (or single-floor) layout payload from AutoCAD."""
    from tools.export_multi_floor_ydb import align_floor_layouts, collect_floor_layouts
    from tools.export_plan_to_ydb import collect_plan_objects

    if dwg_override or len(cfg["floors"]) <= 1:
        target_dwg = dwg_override or (cfg["floors"][0]["dwg_name"] if cfg["floors"] else None)
        height_mm = cfg["floors"][0]["height"] if cfg["floors"] else cfg["default_height_mm"]
        floor_name = cfg["floors"][0]["name"] if cfg["floors"] else "1F"
        std_flr = cfg["floors"][0]["std_flr"] if cfg["floors"] else floor_name
        is_roof = cfg["floors"][0]["is_roof"] if cfg["floors"] else None
        objs = collect_plan_objects(
            mode=source,
            target_dwg_name=target_dwg,
            layer_config=cfg["layers"],
            is_roof=is_roof,
        )
        return {
            "project_name": cfg["project_name"],
            "base_elevation_mm": float(cfg["base_elevation_mm"]),
            "floors": [
                {
                    "floor_name": floor_name,
                    "std_flr": std_flr,
                    "height": int(height_mm),
                    "doc_name": objs.get("doc_name", ""),
                    "transform": {"dx": 0.0, "dy": 0.0},
                    "columns": objs.get("columns", []),
                    "beams": objs.get("beams", []),
                    "slabs": objs.get("slabs", []),
                }
            ],
        }

    floor_names = [spec["name"] for spec in cfg["floors"]]
    floor_layouts = collect_floor_layouts(
        floor_names,
        source=source,
        dwg_dir=cfg["dwg_dir"],
        floor_specs=cfg["floors"],
        layer_config=cfg["layers"],
    )
    aligned = align_floor_layouts(floor_layouts)
    floors_out = []
    for spec, item in zip(cfg["floors"], aligned):
        layout = item["layout"]
        slabs = layout.get("slabs", [])
        if slabs and "thickness" not in slabs[0]:
            slabs = annotate_slabs(slabs, [])
        floors_out.append(
            {
                "floor_name": item["floor_name"],
                "std_flr": item.get("std_flr") or item["floor_name"],
                "height": int(spec["height"]),
                "doc_name": item.get("doc_name", ""),
                "transform": item.get("transform", {"dx": 0.0, "dy": 0.0}),
                "columns": layout.get("columns", []),
                "beams": layout.get("beams", []),
                "slabs": slabs,
            }
        )
    return {
        "project_name": cfg["project_name"],
        "base_elevation_mm": float(cfg["base_elevation_mm"]),
        "floors": floors_out,
    }


def generate_nsmodel_csharp(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Generate standalone, nullable-safe, zero-reflection C# NSModel construction code (NSMcp R1-R16)."""
    base_z = float(payload.get("base_elevation_mm", 0.0))
    floors = list(payload.get("floors") or [])
    if not floors:
        raise ValueError("Layout payload contains no floors.")

    # Compute cumulative top elevation (OriginZ) for every natural floor (low -> high)
    z_cursor = base_z
    floor_entries = []
    for idx, flr in enumerate(floors, start=1):
        h = float(flr.get("height") or 3000.0)
        z_bottom = z_cursor
        z_top = z_cursor + h
        z_cursor = z_top
        floor_entries.append(
            {
                "index": idx,
                "floor_name": str(flr.get("floor_name") or f"{idx}F"),
                "std_flr": str(flr.get("std_flr") or flr.get("floor_name") or f"{idx}F"),
                "height": h,
                "z_bottom": z_bottom,
                "z_top": z_top,
                "columns": list(flr.get("columns") or []),
                "beams": list(flr.get("beams") or []),
                "slabs": list(flr.get("slabs") or []),
                "slab_line_loads": list(flr.get("slab_line_loads") or []),
            }
        )

    # ZeroPlane rule (R5): ZeroPlane >= BasePlane; if BasePlane < 0 and a floor lands on 0, ZeroPlane = 0; else ZeroPlane = BasePlane.
    has_zero_plane = any(abs(fe["z_top"] - 0.0) <= 1.0 for fe in floor_entries)
    zero_z = 0.0 if (base_z < -1.0 and has_zero_plane) else base_z

    # Group natural floors by std_flr -> one NSStdFloor template + relatedPlane[]
    std_groups: dict[str, dict[str, Any]] = {}
    std_order: list[str] = []
    for fe in floor_entries:
        key = fe["std_flr"]
        if key not in std_groups:
            std_groups[key] = {
                "std_flr": key,
                "primary": fe,
                "related_z": [],
            }
            std_order.append(key)
        else:
            primary_z = std_groups[key]["primary"]["z_top"]
            if abs(fe["z_top"] - primary_z) > 50.0 and all(abs(fe["z_top"] - rz) > 50.0 for rz in std_groups[key]["related_z"]):
                std_groups[key]["related_z"].append(fe["z_top"])

    # Collect unique rectangular sections
    col_secs: dict[tuple[int, int], str] = {}
    beam_secs: dict[tuple[int, int], str] = {}
    for key in std_order:
        primary = std_groups[key]["primary"]
        for col in primary["columns"]:
            w = int(round(float(col.get("width") or 500.0)))
            h = int(round(float(col.get("height") or 500.0)))
            if (w, h) not in col_secs:
                col_secs[(w, h)] = f"colSec_{w}x{h}"
        for bm in primary["beams"]:
            sec = beam_section(bm)
            w = int(round(float(sec["width"])))
            d = int(round(float(sec["depth"])))
            if (w, d) not in beam_secs:
                beam_secs[(w, d)] = f"beamSec_{w}x{d}"

    lines = [
        "var nsModel = new NSModel();",
        f"var basePlane = Plane.WorldXY; basePlane.OriginZ = {_fmt(base_z)};",
        f"var zeroPlane = Plane.WorldXY; zeroPlane.OriginZ = {_fmt(zero_z)};",
        "nsModel.BasePlane = basePlane;",
        "nsModel.ZeroPlane = zeroPlane;",
        "",
        "// Section definitions",
    ]
    for (w, h), var_name in col_secs.items():
        lines.append(f"var {var_name} = new RectangleSection {{ Width = {w}, Height = {h} }};")
    for (w, d), var_name in beam_secs.items():
        lines.append(f"var {var_name} = new RectangleSection {{ Width = {w}, Height = {d} }};")

    total_cols = 0
    total_beams = 0
    total_slabs = 0
    total_slab_line_loads = 0
    pending_slab_curve_loads: list[tuple] = []
    lines.append("")

    for s_idx, key in enumerate(std_order, start=1):
        grp = std_groups[key]
        primary = grp["primary"]
        z_top = primary["z_top"]
        z_bot = primary["z_bottom"]
        height = primary["height"]
        std_var = f"std_{s_idx}"
        plane_var = f"plane_{s_idx}"
        lines.append(f"// Standard Floor {s_idx}: {key} (zTop={_fmt(z_top)}, H={_fmt(height)})")
        lines.append(f"var {plane_var} = Plane.WorldXY; {plane_var}.OriginZ = {_fmt(z_top)};")
        lines.append(f"var {std_var} = new NSStdFloor {{ Height = {_fmt(height)}, referencePlane = {plane_var} }};")
        if grp["related_z"]:
            rel_vars = []
            for r_idx, rz in enumerate(grp["related_z"], start=1):
                rv = f"rel_{s_idx}_{r_idx}"
                lines.append(f"var {rv} = Plane.WorldXY; {rv}.OriginZ = {_fmt(rz)};")
                rel_vars.append(rv)
            lines.append(f"{std_var}.relatedPlane = new Plane[] {{ {', '.join(rel_vars)} }};")

        # Columns (vertical LineCurve from z_bot to z_top)
        for col in primary["columns"]:
            center = col.get("center") or [0.0, 0.0]
            cx, cy = float(center[0]), float(center[1])
            w = int(round(float(col.get("width") or 500.0)))
            h = int(round(float(col.get("height") or 500.0)))
            eccx = int(round(float(col.get("ecc_x") or 0.0)))
            eccy = int(round(float(col.get("ecc_y") or 0.0)))
            outline = col.get("outline") or []
            rot = 0.0
            if len(outline) >= 2:
                rot = round(math.radians(rotation_deg(outline[0], outline[1])), 6)
            sec_var = col_secs[(w, h)]
            props = [
                f"Parent = {std_var}",
                f"Curve = new LineCurve(new Point3d({_fmt(cx)}, {_fmt(cy)}, {_fmt(z_bot)}), new Point3d({_fmt(cx)}, {_fmt(cy)}, {_fmt(z_top)}))",
                f"Section = {sec_var}",
            ]
            if eccx != 0:
                props.append(f"Eccx = {eccx}")
            if eccy != 0:
                props.append(f"Eccy = {eccy}")
            if abs(rot) > 1e-6:
                props.append(f"Rotation = {_fmt(rot)}")
            lines.append(f"nsModel.AddElement(new NSColumn(true) {{ {', '.join(props)} }});")
            total_cols += 1

        # Beams (LineCurve at z_top, Rotation = 0.0)
        for bm in primary["beams"]:
            start = bm.get("start") or (bm.get("centerline") or [[0, 0], [0, 0]])[0]
            end = bm.get("end") or (bm.get("centerline") or [[0, 0], [0, 0]])[1]
            if line_length(start, end) <= 1.0:
                continue
            sec = beam_section(bm)
            w = int(round(float(sec["width"])))
            d = int(round(float(sec["depth"])))
            sec_var = beam_secs[(w, d)]
            q_line = float(bm.get("line_load_q") or 0.0)
            curve_expr = (
                f"new LineCurve(new Point3d({_fmt(start[0])}, {_fmt(start[1])}, {_fmt(z_top)}), "
                f"new Point3d({_fmt(end[0])}, {_fmt(end[1])}, {_fmt(z_top)}))"
            )
            if q_line > 0.0:
                bvar = f"beamLoad_{total_beams}"
                lines.append(
                    f"var {bvar} = new NSBeam {{ Parent = {std_var}, Curve = {curve_expr}, "
                    f"Section = {sec_var}, Rotation = 0.0 }};"
                )
                lines.append(
                    f"{bvar}.Load = new List<NSBWLoad> {{ new DistributedLoad {{ Q = {_fmt(q_line)} }} }};"
                )
                lines.append(f"nsModel.AddElement({bvar});")
            else:
                lines.append(
                    f"nsModel.AddElement(new NSBeam {{ Parent = {std_var}, Curve = {curve_expr}, "
                    f"Section = {sec_var}, Rotation = 0.0 }});"
                )
            total_beams += 1

        # Slab definitions (NSSlabDetails at room interior point -> GenerateSlabs() applies Thickness, Dead, Live, RoomIsHole)
        for slab in primary["slabs"]:
            center = slab.get("interior_point") or slab.get("center")
            if not center or len(center) < 2:
                continue
            thk = int(slab.get("thickness") or 120)
            is_hole_bool = bool(slab.get("room_is_hole"))
            is_hole = "true" if is_hole_bool else "false"
            if is_hole_bool:
                lines.append(
                    f"nsModel.AddElement(new NSSlabDetails {{ Parent = {std_var}, "
                    f"CenterPoint = new Point3d({_fmt(center[0])}, {_fmt(center[1])}, {_fmt(z_top)}), "
                    f"Thickness = {thk}, RoomIsHole = {is_hole} }});"
                )
            else:
                dead = float(slab.get("dead") or round(25.0 * thk / 1000.0 + 1.9, 2))
                live = float(slab.get("live") or (3.5 if slab.get("is_stair") else 2.0))
                lines.append(
                    f"nsModel.AddElement(new NSSlabDetails {{ Parent = {std_var}, "
                    f"CenterPoint = new Point3d({_fmt(center[0])}, {_fmt(center[1])}, {_fmt(z_top)}), "
                    f"Thickness = {thk}, Dead = {_fmt(dead)}, Live = {_fmt(live)}, RoomIsHole = {is_hole} }});"
                )
            total_slabs += 1

        # Slab curve (line) loads: collected, emitted AFTER GenerateFloorElements()
        for ll in primary.get("slab_line_loads") or []:
            start = ll.get("start") or [0, 0]
            end = ll.get("end") or [0, 0]
            q_val = float(ll.get("q") or 0.0)
            b_val = float(ll.get("b") or 0.0)
            if q_val <= 0.0 or line_length(start, end) <= 1.0:
                continue
            pending_slab_curve_loads.append((std_var, z_top, start, end, q_val, b_val))
            total_slab_line_loads += 1
        lines.append("")

    # Mandatory R7 + R16 build sequence
    lines.extend(
        [
            "int classifyStatus = nsModel.ClassifyFloorByTower();",
            'if (classifyStatus != 1) { throw new InvalidOperationException("ClassifyFloorByTower failed with status=" + classifyStatus); }',
            "nsModel = NSModel.SplitElements(nsModel);",
            "nsModel.GenerateSlabs();",
            "",
            "// slab curve (line) loads are computed into slab loads by GenerateSlabs/slab-load pass",
            *[
                f"var slc_{i} = new NSSlabCurveLoad {{ Parent = {std_var} }};"
                for i, (std_var, _z, _s, _e, _q, _b) in enumerate(pending_slab_curve_loads)
            ],
            *[
                f"slc_{i}.Curves = new Curve[] {{ new LineCurve(new Point3d({_fmt(s[0])}, {_fmt(s[1])}, {_fmt(z)}), new Point3d({_fmt(e[0])}, {_fmt(e[1])}, {_fmt(z)})) }};"
                for i, (_sv, z, s, e, _q, _b) in enumerate(pending_slab_curve_loads)
            ],
            *[
                f"slc_{i}.LoadSection = new SlabLineLoadDef {{ Q = {_fmt(q)}, B = {_fmt(b)} }};"
                for i, (_sv, _z, _s, _e, q, b) in enumerate(pending_slab_curve_loads)
            ],
            *[
                f"nsModel.AddElement(slc_{i});"
                for i in range(len(pending_slab_curve_loads))
            ],
            "",
            "nsModel.GenerateFloorElements();",
            "var builtFloors = nsModel.Floors;",
            "int builtFloorCount = builtFloors == null ? 0 : builtFloors.Count;",
            "var builtStdFloors = nsModel.StdFloors;",
            "int builtStdFloorCount = builtStdFloors == null ? 0 : builtStdFloors.Count;",
            'Print("NSMODEL_OK stdFloors=" + builtStdFloorCount + " floors=" + builtFloorCount);',
            "model = nsModel;",
        ]
    )

    stats = {
        "std_floor_count": len(std_order),
        "natural_floor_count": len(floor_entries),
        "authored_columns": total_cols,
        "authored_beams": total_beams,
        "authored_slab_details": total_slabs,
        "authored_slab_line_loads": total_slab_line_loads,
        "base_elevation_mm": base_z,
        "zero_elevation_mm": zero_z,
    }
    return "\n".join(lines) + "\n", stats


class NSMcpClient:
    """Minimal stdlib JSON-RPC over Streamable HTTP client for NSMcp (port 52312)."""

    def __init__(self, url: str = DEFAULT_NSMCP_URL, token_path: Path | None = None, timeout: int = 120):
        self.url = url
        self.timeout = timeout
        self.token_path = token_path or (Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "session.token")
        if not self.token_path.exists():
            raise FileNotFoundError(f"NSMcp session token not found: {self.token_path}")
        self.token = self.token_path.read_text(encoding="utf-8-sig").strip()
        self.session_id: str | None = None
        self._req_id = 0

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "X-NSMCP-Token": self.token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self.session_id = sid
            raw = resp.read().decode("utf-8", errors="replace")
        for line in raw.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
        return json.loads(raw)

    def initialize(self) -> dict[str, Any]:
        self._req_id += 1
        return self._post(
            {
                "jsonrpc": "2.0",
                "id": self._req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "structural-plan-layout-workflow", "version": "1.0"},
                },
            }
        )

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self._req_id += 1
        res = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        if "error" in res:
            return {"Phase": "rpc_error", "error": res["error"]}
        content = (res.get("result") or {}).get("content") or []
        texts = [item.get("text", "") for item in content if item.get("type") == "text"]
        combined = "\n".join(texts).strip()
        if combined:
            try:
                return json.loads(combined)
            except Exception:
                return {"raw_text": combined}
        return res.get("result") or {}


def parse_capabilities(cap_resp: dict[str, Any]) -> dict[str, Any]:
    for line in cap_resp.get("PLog") or []:
        if isinstance(line, str) and line.startswith("capabilitiesJson="):
            return json.loads(line[len("capabilitiesJson="):])
    return {}


def main():
    parser = argparse.ArgumentParser(
        description="Build live YJK model via NSMcp (when YJK is available) or build NSModel directly (without YJK)."
    )
    parser.add_argument("--config", help="Path to layout_config.json (reads geometry from AutoCAD).")
    parser.add_argument("--project-dir", help="Project folder (e.g., 框架结构).")
    parser.add_argument("--dwg-dir", help="Directory containing floor DWGs.")
    parser.add_argument("--dwg", help="Single-floor DWG name.")
    parser.add_argument("--floors", help="Comma-separated floor names (low to high).")
    parser.add_argument("--height", help="Story height in mm (single int or CSV).")
    parser.add_argument("--source", choices=["drawn", "generated"], default="drawn", help="CAD read source.")
    parser.add_argument("--layout-json", help="Build directly from an exported aligned layout JSON (no AutoCAD needed).")
    parser.add_argument(
        "--mode",
        choices=["auto", "live-yjk", "nsmodel", "emit-only"],
        default="auto",
        help="auto detects YJK via NSMcp get_runtime_capabilities; live-yjk pushes to YJK; nsmodel builds NSModel card only; emit-only writes C# script only.",
    )
    parser.add_argument("--pretest-only", action="store_true", help="Compile & pretest in isolated NSMcp sandbox only (no canvas/YJK mutation).")
    parser.add_argument("--card-name", default=DEFAULT_CARD_NAME, help="Cute 形容词的+名词 card nickname for new card (R23).")
    parser.add_argument("--target-card", help="Existing NSMcp script card GUID or name to update.")
    parser.add_argument("--create-new-card", action="store_true", help="Explicitly create a new card when cards already exist.")
    parser.add_argument("--emit-cs", help="Optional path to save the generated C# NSModel script.")
    parser.add_argument("--emit-request-json", help="Optional path to save ready-to-send NSMcp compile_and_execute_script JSON payloads (pretest + nsmodel commit + live-yjk commit).")
    parser.add_argument("--export-beam-loads-csv", help="Optional path to export beam partition line loads CSV (E5).")
    parser.add_argument("--mcp-url", default=DEFAULT_NSMCP_URL, help="NSMcp HTTP endpoint URL.")
    parser.add_argument("--token-file", help="Path to NSMcp session.token.")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP / pretest timeout in seconds.")
    args = parser.parse_args()

    if args.layout_json:
        payload = json.loads(Path(args.layout_json).expanduser().resolve().read_text(encoding="utf-8-sig"))
    else:
        cfg = load_project_config(
            config_path=args.config,
            project_dir=args.project_dir,
            dwg_dir=args.dwg_dir,
            floors_arg=args.floors,
            height_arg=args.height,
        )
        payload = collect_layout_payload_from_cad(cfg, source=args.source, dwg_override=args.dwg)

    code, stats = generate_nsmodel_csharp(payload)

    if args.export_beam_loads_csv:
        all_pl = []
        for flr in payload.get("floors") or []:
            all_pl.extend(flr.get("partition_loads") or [])
        written_csv = export_beam_loads_csv(all_pl, args.export_beam_loads_csv)
        stats["exported_beam_loads_csv"] = str(written_csv)
        stats["beam_load_entries"] = len(all_pl)

    if args.emit_cs:
        cs_path = Path(args.emit_cs).expanduser().resolve()
        cs_path.parent.mkdir(parents=True, exist_ok=True)
        cs_path.write_text(STANDALONE_USINGS + "\n\n// --- code ---\n" + code, encoding="utf-8")

    if args.emit_request_json:
        req_path = Path(args.emit_request_json).expanduser().resolve()
        req_path.parent.mkdir(parents=True, exist_ok=True)
        req_payload = {
            "stats": stats,
            "pretest_request": {
                "stage": "pretest",
                "confirm": True,
                "pretestPolicy": "required",
                "usings": STANDALONE_USINGS,
                "code": code,
            },
            "commit_nsmodel_request_template": {
                "stage": "commit",
                "pretestPolicy": "required",
                "pretestToken": "<FROM_PRETEST>",
                "confirm": True,
                "placement": "final",
                "mode": "compile_and_execute",
                "outcomeGrouping": "nextStep",
                "cardName": args.card_name,
                "usings": STANDALONE_USINGS,
                "code": code,
            },
            "commit_live_yjk_request_template": {
                "stage": "commit",
                "pretestPolicy": "required",
                "pretestToken": "<FROM_PRETEST>",
                "confirm": True,
                "placement": "final",
                "mode": "compile_and_execute",
                "outcomeGrouping": "nextStep",
                "cardName": args.card_name,
                "expectedHostProjectPath": "<FROM_get_active_project_context>",
                "expectedHostProjectGeneration": "<FROM_get_active_project_context>",
                "usings": STANDALONE_USINGS,
                "code": code,
                "hostUsings": HOST_USINGS,
                "hostCode": HOST_CODE_BUILD_AND_SAVE,
            },
        }
        req_path.write_text(json.dumps(req_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.mode == "emit-only":
        out = {
            "mode": "emit-only",
            "stats": stats,
            "emitted_cs": str(Path(args.emit_cs).expanduser().resolve()) if args.emit_cs else None,
            "emitted_request_json": str(Path(args.emit_request_json).expanduser().resolve()) if args.emit_request_json else None,
            "code_lines": len(code.splitlines()),
            "ok": True,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        print("STATUS: OK")
        return

    try:
        client = NSMcpClient(
            url=args.mcp_url,
            token_path=Path(args.token_file) if args.token_file else None,
            timeout=args.timeout,
        )
        client.initialize()
    except (FileNotFoundError, urllib.error.URLError, TimeoutError, OSError) as exc:
        print(
            json.dumps(
                {
                    "mode": args.mode,
                    "stats": stats,
                    "ok": False,
                    "error": f"NSMcp host unavailable ({args.mcp_url}): {exc}",
                    "next_action": "Start YJK/Y-GAMA with NSMcp, or rerun with --mode emit-only --emit-cs <file.cs> --emit-request-json <file.json>.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        print("STATUS: FAILED")
        raise SystemExit(1)

    cap_raw = client.call_tool("get_runtime_capabilities", {})
    caps = parse_capabilities(cap_raw)
    yjk_available = (caps.get("YjkHost") == "available") and bool(caps.get("OpenProjectValid"))
    effective_mode = ("live-yjk" if yjk_available else "nsmodel") if args.mode == "auto" else args.mode

    if effective_mode == "live-yjk" and not yjk_available:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "Requested live-yjk mode, but YjkHost is unavailable or no YJK project is open.",
                    "capabilities": {
                        "YjkHost": caps.get("YjkHost"),
                        "HostDispatcher": caps.get("HostDispatcher"),
                        "OpenProjectValid": caps.get("OpenProjectValid"),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        print("STATUS: FAILED")
        raise SystemExit(1)

    host_project_path = None
    host_project_gen = None
    open_project_root = None
    if effective_mode == "live-yjk" and not args.pretest_only:
        client.call_tool("execute_tool", {"toolName": "refresh_host_project_identity", "arguments": {}})
        ctx = client.call_tool("get_active_project_context", {})
        ribbon = ctx.get("YjkRibbon") or {}
        if ribbon and ribbon.get("Group") != "YJK_A1":
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"YJK ribbon must be on 建模 (YJK_A1) before building live YJK model; current={ribbon}",
                        "action": "Ask the user to switch YJK to the 建模 ribbon and rerun.",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            print("STATUS: FAILED")
            raise SystemExit(1)
        host_project_path = ctx.get("OpenProjectPath") or ctx.get("ExpectedHostProjectPath") or caps.get("OpenProjectPath")
        host_project_gen = ctx.get("OpenProjectGeneration")
        if host_project_gen is None:
            host_project_gen = caps.get("OpenProjectGeneration")
        open_project_root = host_project_path

    # Stage 1: Mandatory isolated pretest of pure NSModel code (R10: NO NSYJKBuilder in pretest!)
    pretest_payload: dict[str, Any] = {
        "stage": "pretest",
        "confirm": True,
        "pretestPolicy": "required",
        "usings": STANDALONE_USINGS,
        "code": code,
        "timeoutSeconds": min(120, max(30, args.timeout)),
    }
    if effective_mode == "live-yjk":
        if host_project_path:
            pretest_payload["expectedHostProjectPath"] = host_project_path
        if host_project_gen is not None:
            pretest_payload["expectedHostProjectGeneration"] = int(host_project_gen)
    pretest_resp = client.call_tool("compile_and_execute_script", pretest_payload)
    pretest_ok = pretest_resp.get("Phase") == "succeeded"
    pretest_token = (
        pretest_resp.get("PretestToken")
        or pretest_resp.get("pretestToken")
        or (pretest_resp.get("PretestReport") or {}).get("PretestToken")
    )
    if not pretest_ok or not pretest_token:
        print(
            json.dumps(
                {
                    "mode": effective_mode,
                    "stage": "pretest",
                    "stats": stats,
                    "pretest": pretest_resp,
                    "ok": False,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        print("STATUS: FAILED")
        raise SystemExit(1)

    if args.pretest_only:
        print(
            json.dumps(
                {
                    "mode": effective_mode,
                    "stage": "pretest-only",
                    "stats": stats,
                    "yjk_host": caps.get("YjkHost"),
                    "pretest_phase": pretest_resp.get("Phase"),
                    "pretest_token_issued": bool(pretest_token),
                    "pretest_output": pretest_resp.get("ScriptOutput") or pretest_resp.get("PLog", [])[-6:],
                    "ok": True,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        print("STATUS: OK")
        return

    # Stage 2: Commit (either pure NSModel card or live YJK host push)
    commit_args: dict[str, Any] = {
        "stage": "commit",
        "pretestPolicy": "required",
        "pretestToken": pretest_token,
        "confirm": True,
        "placement": "final",
        "mode": "compile_and_execute",
        "outcomeGrouping": "nextStep",
        "usings": STANDALONE_USINGS,
        "code": code,
    }
    if args.target_card:
        commit_args["target"] = args.target_card
    else:
        commit_args["cardName"] = args.card_name
        if args.create_new_card:
            commit_args["createNewCard"] = True

    if effective_mode == "live-yjk":
        commit_args["hostUsings"] = HOST_USINGS
        commit_args["hostCode"] = HOST_CODE_BUILD_AND_SAVE
        if host_project_path:
            commit_args["expectedHostProjectPath"] = host_project_path
        if host_project_gen is not None:
            commit_args["expectedHostProjectGeneration"] = host_project_gen

    commit_resp = client.call_tool("compile_and_execute_script", commit_args)
    commit_ok = commit_resp.get("Phase") == "succeeded"

    verification: dict[str, Any] = {}
    if commit_ok and effective_mode == "nsmodel":
        card_id = commit_resp.get("CardId") or commit_resp.get("NodeGuid") or commit_resp.get("cardId")
        if card_id:
            verification = client.call_tool(
                "validate_card_output",
                {
                    "cardId": card_id,
                    "expectedStdFloorCount": stats["std_floor_count"],
                },
            )
    elif commit_ok and effective_mode == "live-yjk" and open_project_root:
        # Mutually exclusive rule: expectedOpenProjectRoot ONLY (never with expectedHostProjectPath/Generation)
        verification = client.call_tool(
            "execute_tool",
            {
                "toolName": "read_yjk_model",
                "arguments": {
                    "AllowNativeRefresh": True,
                    "expectedOpenProjectRoot": open_project_root,
                },
            },
        )

    final_ok = commit_ok and (not verification or verification.get("Phase", "succeeded") == "succeeded")
    print(
        json.dumps(
            {
                "mode": effective_mode,
                "yjk_host": caps.get("YjkHost"),
                "stats": stats,
                "commit_phase": commit_resp.get("Phase"),
                "commit_summary": commit_resp.get("ChangeSummary") or commit_resp.get("PLog", [])[-8:],
                "verification": verification,
                "ok": final_ok,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"STATUS: {'OK' if final_ok else 'FAILED'}")
    if not final_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
