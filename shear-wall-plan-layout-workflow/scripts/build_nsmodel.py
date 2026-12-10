# -*- coding: utf-8 -*-
"""Build a live YJK shear-wall model via NSMcp (or direct NSModel without YJK).

Authors NSWallSection + NSWall (top-edge LineCurve at z_top), NSColumn(true), NSBeam (link/main/
cantilever/edge/secondary beams), and NSSlabDetails (at interior_point with RoomIsHole).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ENGINE_DIR = SCRIPT_DIR / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from geometry_utils import line_length
from load_assignment import export_beam_loads_csv

DEFAULT_NSMCP_URL = "http://127.0.0.1:52312/mcp"
DEFAULT_CARD_NAME = "稳固的剪力墙"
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
    r = round(float(val), 3)
    if abs(r) <= 1e-6:
        r = 0.0
    if abs(r - round(r)) <= 1e-6:
        return f"{int(round(r))}.0"
    return f"{r:.3f}".rstrip("0").rstrip(".")


def _beam_wh(bm: dict[str, Any]) -> tuple[int, int]:
    sec = bm.get("section") or {}
    return int(round(float(sec.get("width") or 200))), int(round(float(sec.get("depth") or 450)))


def generate_shear_nsmodel_csharp(payload: dict[str, Any], stair_as_hole: bool = False) -> tuple[str, dict[str, Any]]:
    """Generate standalone nullable-safe, zero-reflection C# NSModel script for shear-wall structures."""
    base_z = float(payload.get("base_elevation_mm", 0.0))
    floors = list(payload.get("floors") or [])
    if not floors:
        raise ValueError("Layout payload contains no floors.")

    z_cursor = base_z
    floor_entries = []
    for idx, flr in enumerate(floors, start=1):
        h = float(flr.get("height") or 3000.0)
        z_bot = z_cursor
        z_top = z_cursor + h
        z_cursor = z_top
        floor_entries.append(
            {
                "index": idx,
                "floor_name": str(flr.get("floor_name") or f"{idx}F"),
                "std_flr": str(flr.get("std_flr") or flr.get("floor_name") or f"{idx}F"),
                "height": h,
                "z_bottom": z_bot,
                "z_top": z_top,
                "shear_walls": list(flr.get("shear_walls") or []),
                "columns": list(flr.get("columns") or []),
                "beams": list(flr.get("beams") or []),
                "slabs": list(flr.get("slabs") or []),
            }
        )

    has_zero = any(abs(fe["z_top"] - 0.0) <= 1.0 for fe in floor_entries)
    zero_z = 0.0 if (base_z < -1.0 and has_zero) else base_z

    std_groups: dict[str, dict[str, Any]] = {}
    std_order: list[str] = []
    for fe in floor_entries:
        k = fe["std_flr"]
        if k not in std_groups:
            std_groups[k] = {"std_flr": k, "primary": fe, "related_z": []}
            std_order.append(k)
        else:
            pz = std_groups[k]["primary"]["z_top"]
            if abs(fe["z_top"] - pz) > 50.0 and all(abs(fe["z_top"] - rz) > 50.0 for rz in std_groups[k]["related_z"]):
                std_groups[k]["related_z"].append(fe["z_top"])

    wall_secs: dict[int, str] = {}
    col_secs: dict[tuple[int, int], str] = {}
    beam_secs: dict[tuple[int, int], str] = {}
    for k in std_order:
        pr = std_groups[k]["primary"]
        for sw in pr["shear_walls"]:
            t = int(round(float(sw.get("thickness") or 200)))
            wall_secs.setdefault(t, f"wallSec_{t}")
        for col in pr["columns"]:
            w = int(round(float(col.get("width") or 400)))
            h = int(round(float(col.get("height") or 400)))
            col_secs.setdefault((w, h), f"colSec_{w}x{h}")
        for bm in pr["beams"]:
            w, d = _beam_wh(bm)
            beam_secs.setdefault((w, d), f"beamSec_{w}x{d}")

    lines = [
        "var nsModel = new NSModel();",
        f"var basePlane = Plane.WorldXY; basePlane.OriginZ = {_fmt(base_z)};",
        f"var zeroPlane = Plane.WorldXY; zeroPlane.OriginZ = {_fmt(zero_z)};",
        "nsModel.BasePlane = basePlane;",
        "nsModel.ZeroPlane = zeroPlane;",
        "",
        "// Shear-wall, column, and beam section definitions",
    ]
    for t, vname in sorted(wall_secs.items()):
        lines.append(f"var {vname} = new NSWallSection {{ Thickness = {t} }};")
    for (w, h), vname in sorted(col_secs.items()):
        lines.append(f"var {vname} = new RectangleSection {{ Width = {w}, Height = {h} }};")
    for (w, d), vname in sorted(beam_secs.items()):
        lines.append(f"var {vname} = new RectangleSection {{ Width = {w}, Height = {d} }};")

    total_walls = total_cols = total_beams = total_slabs = 0
    lines.append("")

    for s_idx, k in enumerate(std_order, start=1):
        grp = std_groups[k]
        pr = grp["primary"]
        z_top, z_bot, height = pr["z_top"], pr["z_bottom"], pr["height"]
        std_var, plane_var = f"std_{s_idx}", f"plane_{s_idx}"
        lines.append(f"// Standard Floor {s_idx}: {k} (zTop={_fmt(z_top)}, H={_fmt(height)})")
        lines.append(f"var {plane_var} = Plane.WorldXY; {plane_var}.OriginZ = {_fmt(z_top)};")
        lines.append(f"var {std_var} = new NSStdFloor {{ Height = {_fmt(height)}, referencePlane = {plane_var} }};")
        if grp["related_z"]:
            rvars = []
            for r_i, rz in enumerate(grp["related_z"], start=1):
                rv = f"rel_{s_idx}_{r_i}"
                lines.append(f"var {rv} = Plane.WorldXY; {rv}.OriginZ = {_fmt(rz)};")
                rvars.append(rv)
            lines.append(f"{std_var}.relatedPlane = new Plane[] {{ {', '.join(rvars)} }};")

        # 1. Shear Walls (top-edge LineCurve at z_top)
        for sw in pr["shear_walls"]:
            s, e = sw["start"], sw["end"]
            if line_length(s, e) <= 1.0:
                continue
            t = int(round(float(sw.get("thickness") or 200)))
            lines.append(
                f"nsModel.AddElement(new NSWall {{ Parent = {std_var}, "
                f"Curve = new LineCurve(new Point3d({_fmt(s[0])}, {_fmt(s[1])}, {_fmt(z_top)}), "
                f"new Point3d({_fmt(e[0])}, {_fmt(e[1])}, {_fmt(z_top)})), Section = {wall_secs[t]} }});"
            )
            total_walls += 1

        # 2. RC Columns (vertical LineCurve from z_bot to z_top)
        # 2. RC / End Columns (axis-adapted location point + exact Eccx/Eccy)
        for col in pr["columns"]:
            c = col.get("center") or [0.0, 0.0]
            w = int(round(float(col.get("width") or 400)))
            h = int(round(float(col.get("height") or 400)))
            eccx = int(round(float(col.get("ecc_x") or 0.0)))
            eccy = int(round(float(col.get("ecc_y") or 0.0)))
            props = [
                f"Parent = {std_var}",
                f"Curve = new LineCurve(new Point3d({_fmt(c[0])}, {_fmt(c[1])}, {_fmt(z_bot)}), new Point3d({_fmt(c[0])}, {_fmt(c[1])}, {_fmt(z_top)}))",
                f"Section = {col_secs[(w, h)]}",
            ]
            if eccx != 0:
                props.append(f"Eccx = {eccx}")
            if eccy != 0:
                props.append(f"Eccy = {eccy}")
            lines.append(f"nsModel.AddElement(new NSColumn(true) {{ {', '.join(props)} }});")
            total_cols += 1

        # 3. Beams (link + main + validation + cantilever + edge + secondary)
        for bm in pr["beams"]:
            s, e = bm["start"], bm["end"]
            if line_length(s, e) <= 1.0:
                continue
            w, d = _beam_wh(bm)
            lines.append(
                f"nsModel.AddElement(new NSBeam {{ Parent = {std_var}, "
                f"Curve = new LineCurve(new Point3d({_fmt(s[0])}, {_fmt(s[1])}, {_fmt(z_top)}), "
                f"new Point3d({_fmt(e[0])}, {_fmt(e[1])}, {_fmt(z_top)})), Section = {beam_secs[(w, d)]}, Rotation = 0.0 }});"
            )
            total_beams += 1

        # 4. Slab Details (guaranteed interior point, Thickness, Dead/Live loads, RoomIsHole for holes)
        for sl in pr["slabs"]:
            pt = sl.get("interior_point") or sl.get("center")
            if not pt or len(pt) < 2:
                continue
            thk = int(sl.get("thickness") or 120)
            is_hole = bool(sl.get("room_is_hole")) or (stair_as_hole and bool(sl.get("is_stair")))
            hole_lit = "true" if is_hole else "false"
            if is_hole:
                lines.append(
                    f"nsModel.AddElement(new NSSlabDetails {{ Parent = {std_var}, "
                    f"CenterPoint = new Point3d({_fmt(pt[0])}, {_fmt(pt[1])}, {_fmt(z_top)}), "
                    f"Thickness = {thk}, RoomIsHole = {hole_lit} }});"
                )
            else:
                dead = float(sl.get("dead") or round(25.0 * thk / 1000.0 + 1.9, 2))
                live = float(sl.get("live") or (3.5 if sl.get("is_stair") else 2.0))
                lines.append(
                    f"nsModel.AddElement(new NSSlabDetails {{ Parent = {std_var}, "
                    f"CenterPoint = new Point3d({_fmt(pt[0])}, {_fmt(pt[1])}, {_fmt(z_top)}), "
                    f"Thickness = {thk}, Dead = {_fmt(dead)}, Live = {_fmt(live)}, RoomIsHole = {hole_lit} }});"
                )
            total_slabs += 1
        lines.append("")

    lines.extend(
        [
            "int classifyStatus = nsModel.ClassifyFloorByTower();",
            'if (classifyStatus != 1) { throw new InvalidOperationException("ClassifyFloorByTower failed with status=" + classifyStatus); }',
            "nsModel = NSModel.SplitElements(nsModel);",
            "nsModel.GenerateSlabs();",
            "nsModel.GenerateFloorElements();",
            "var builtFloors = nsModel.Floors;",
            "int builtFloorCount = builtFloors == null ? 0 : builtFloors.Count;",
            "var builtStdFloors = nsModel.StdFloors;",
            "int builtStdFloorCount = builtStdFloors == null ? 0 : builtStdFloors.Count;",
            'Print("NSMODEL_SHEAR_OK stdFloors=" + builtStdFloorCount + " floors=" + builtFloorCount);',
            "model = nsModel;",
        ]
    )

    stats = {
        "std_floor_count": len(std_order),
        "natural_floor_count": len(floor_entries),
        "authored_shear_walls": total_walls,
        "authored_columns": total_cols,
        "authored_beams": total_beams,
        "authored_slab_details": total_slabs,
        "base_elevation_mm": base_z,
        "zero_elevation_mm": zero_z,
    }
    return "\n".join(lines) + "\n", stats


class NSMcpClient:
    def __init__(self, url: str = DEFAULT_NSMCP_URL, token_path: Path | None = None, timeout: int = 120):
        ep_file = Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "session.endpoint.json"
        if url == DEFAULT_NSMCP_URL and token_path is None and ep_file.exists():
            ep = json.loads(ep_file.read_text(encoding="utf-8-sig"))
            self.url = ep.get("baseUrl", "http://127.0.0.1:52312").rstrip("/") + "/mcp"
            self.token_path = Path(ep.get("tokenPath") or (ep_file.parent / "session.token"))
        else:
            self.url = url
            self.token_path = token_path or (Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "session.token")
        if not self.token_path.exists():
            raise FileNotFoundError(f"NSMcp session token not found: {self.token_path}")
        self.token = self.token_path.read_text(encoding="utf-8-sig").strip()
        self.timeout = timeout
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
        req = urllib.request.Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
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
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "shear-wall-plan-layout-workflow", "version": "1.0"}},
            }
        )

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self._req_id += 1
        res = self._post({"jsonrpc": "2.0", "id": self._req_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        if "error" in res:
            return {"Phase": "rpc_error", "error": res["error"]}
        content = (res.get("result") or {}).get("content") or []
        combined = "\n".join(item.get("text", "") for item in content if item.get("type") == "text").strip()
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
    parser = argparse.ArgumentParser(description="Build live YJK / direct NSModel shear-wall structural model via NSMcp.")
    parser.add_argument("--layout-json", required=True, help="Exported aligned shear-wall layout JSON from run_shear_layout.py.")
    parser.add_argument("--mode", choices=["auto", "live-yjk", "nsmodel", "emit-only"], default="auto")
    parser.add_argument("--pretest-only", action="store_true")
    parser.add_argument("--stair-as-hole", action="store_true", help="Mark stair slabs with RoomIsHole=true in NSModel.")
    parser.add_argument("--card-name", default=DEFAULT_CARD_NAME)
    parser.add_argument("--emit-cs", help="Optional path to save generated C# script.")
    parser.add_argument("--emit-request-json", help="Optional path to save NSMcp JSON payloads.")
    parser.add_argument("--export-beam-loads-csv", help="Optional path to export beam partition line loads CSV (E5).")
    parser.add_argument("--mcp-url", default=DEFAULT_NSMCP_URL)
    parser.add_argument("--token-file")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    payload = json.loads(Path(args.layout_json).expanduser().resolve().read_text(encoding="utf-8-sig"))
    cs_code, stats = generate_shear_nsmodel_csharp(payload, stair_as_hole=args.stair_as_hole)

    if args.export_beam_loads_csv:
        all_pl = []
        for flr in payload.get("floors") or []:
            all_pl.extend(flr.get("partition_loads") or [])
        written_csv = export_beam_loads_csv(all_pl, args.export_beam_loads_csv)
        stats["exported_beam_loads_csv"] = str(written_csv)
        stats["beam_load_entries"] = len(all_pl)

    if args.emit_cs:
        out_cs = Path(args.emit_cs).expanduser().resolve()
        out_cs.parent.mkdir(parents=True, exist_ok=True)
        out_cs.write_text(STANDALONE_USINGS + "\n\n" + cs_code, encoding="utf-8")

    pretest_req = {
        "stage": "pretest",
        "confirm": True,
        "pretestPolicy": "required",
        "cardType": "CSharpScript",
        "usings": STANDALONE_USINGS,
        "code": cs_code,
    }
    if args.emit_request_json:
        out_req = Path(args.emit_request_json).expanduser().resolve()
        out_req.parent.mkdir(parents=True, exist_ok=True)
        out_req.write_text(
            json.dumps(
                {
                    "stats": stats,
                    "pretest_request": pretest_req,
                    "commit_nsmodel_request_template": {
                        "stage": "commit",
                        "confirm": True,
                        "pretestPolicy": "required",
                        "pretestToken": "<replace>",
                        "cardType": "CSharpScript",
                        "createNewCard": True,
                        "cardName": args.card_name,
                        "usings": STANDALONE_USINGS,
                        "code": cs_code,
                    },
                    "commit_live_yjk_request_template": {
                        "stage": "commit",
                        "confirm": True,
                        "pretestPolicy": "required",
                        "pretestToken": "<replace>",
                        "cardType": "CSharpScript",
                        "createNewCard": True,
                        "cardName": args.card_name,
                        "expectedHostProjectPath": "<FROM_get_active_project_context>",
                        "expectedHostProjectGeneration": "<FROM_get_active_project_context>",
                        "usings": STANDALONE_USINGS,
                        "code": cs_code,
                        "hostUsings": HOST_USINGS,
                        "hostCode": HOST_CODE_BUILD_AND_SAVE,
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    if args.mode == "emit-only":
        print(json.dumps({"mode": "emit-only", "stats": stats, "ok": True}, ensure_ascii=False, indent=2))
        print("STATUS: OK")
        return

    client = NSMcpClient(url=args.mcp_url, token_path=Path(args.token_file) if args.token_file else None, timeout=args.timeout)
    client.initialize()
    caps = parse_capabilities(client.call_tool("get_runtime_capabilities", {}))
    yjk_avail = caps.get("YjkHost") == "available" and bool(caps.get("OpenProjectValid"))
    effective_mode = ("live-yjk" if yjk_avail else "nsmodel") if args.mode == "auto" else args.mode

    host_project_path = None
    host_project_gen = None
    if effective_mode == "live-yjk":
        client.call_tool("execute_tool", {"toolName": "refresh_host_project_identity", "arguments": {}})
        ctx = client.call_tool("get_active_project_context", {})
        host_project_path = ctx.get("OpenProjectPath") or ctx.get("ExpectedHostProjectPath") or caps.get("OpenProjectPath")
        host_project_gen = ctx.get("OpenProjectGeneration")
        if host_project_gen is None:
            host_project_gen = caps.get("OpenProjectGeneration")
        if host_project_path:
            pretest_req["expectedHostProjectPath"] = host_project_path
        if host_project_gen is not None:
            pretest_req["expectedHostProjectGeneration"] = int(host_project_gen)

    pre = client.call_tool("compile_and_execute_script", pretest_req)
    token = (
        pre.get("PretestToken")
        or pre.get("pretestToken")
        or (pre.get("PretestReport") or {}).get("PretestToken")
    )
    if pre.get("Phase") != "succeeded" or not token:
        print(json.dumps({"mode": effective_mode, "pretest": pre, "ok": False}, ensure_ascii=False, indent=2))
        print("STATUS: FAILED")
        raise SystemExit(1)

    if args.pretest_only:
        print(json.dumps({"mode": "pretest-only", "stats": stats, "pretest_phase": pre.get("Phase"), "ok": True}, ensure_ascii=False, indent=2))
        print("STATUS: OK")
        return

    commit_args: dict[str, Any] = {
        "stage": "commit",
        "confirm": True,
        "pretestPolicy": "required",
        "pretestToken": token,
        "cardType": "CSharpScript",
        "createNewCard": True,
        "cardName": args.card_name,
        "usings": STANDALONE_USINGS,
        "code": cs_code,
    }
    if effective_mode == "live-yjk":
        commit_args["hostUsings"] = HOST_USINGS
        commit_args["hostCode"] = HOST_CODE_BUILD_AND_SAVE
        if host_project_path:
            commit_args["expectedHostProjectPath"] = host_project_path
        if host_project_gen is not None:
            commit_args["expectedHostProjectGeneration"] = int(host_project_gen)

    commit = client.call_tool("compile_and_execute_script", commit_args)
    ok = commit.get("Phase") == "succeeded"
    verification: dict[str, Any] = {}
    if ok and effective_mode == "live-yjk" and host_project_path:
        verification = client.call_tool(
            "execute_tool",
            {
                "toolName": "read_yjk_model",
                "arguments": {
                    "AllowNativeRefresh": True,
                    "expectedOpenProjectRoot": host_project_path,
                },
            },
        )
    print(json.dumps({"mode": effective_mode, "stats": stats, "commit_phase": commit.get("Phase"), "verification": verification, "ok": ok}, ensure_ascii=False, indent=2))
    print(f"STATUS: {'OK' if ok else 'FAILED'}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
