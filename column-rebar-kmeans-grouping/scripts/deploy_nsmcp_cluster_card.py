"""End-to-end NSMcp live-YJK retrieval + K-Means clustering + native-color Y-GAMA preview deployer.

Builds a clean 4-card interactive native-color graph on the Y-GAMA canvas:
1. `数字滑动条` (`85fcf09d-29bd-4fdd-a97e-d052ce2da545`): integer groupIndex (-1..K-1, step 1)
2. Geometry Script Card (`聪明的企鹅`, PreviewEnabled=false):
   - Outputs `cluster_geo` (`DataContainer<Mesh>`, branch `{0}`) containing:
     * All columns at their EXACT original 3D world locations (x, y, zBot..zTop, B, H, rotation)
       with ZERO geometric distortion or offset collars
     * Per-color sub-meshes of the enlarged 16G101-1 rebar cross-section drafting detail + 3D parameter texts
   - Prints full 16G101-1 drafting spec + ASCII diagram + referenced column IDs in `printLog`
3. Color Script Card (`彩色的企鹅`):
   - Outputs 1-to-1 matching `cluster_colors` (`DataContainer<Color>`, branch `{0}`)
   - Selected group columns receive vivid highlight RGB; non-selected columns receive soft translucent gray
     (when groupIndex == -1, all columns receive their distinct cluster RGB colors)
   - Rebar drafting sub-meshes receive exact engineering colors (concrete, stirrup green, corner red,
     side orange, dimension cyan, plaque white, text ink)
4. Native `预览几何` (`CustomizeRenderingCard`, `e20c620e-d835-4e7f-b3ac-2f546172ec85`):
   - `几何物体` <- `cluster_geo`, `颜色` <- `cluster_colors`
   - Renders every column at its original location in its exact color + full-color 3D rebar section & texts
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from column_io import load_from_json
from drafting_outputs import (
    export_dxf_sections,
    export_excel_schedule,
    export_html_report,
    export_overview_png,
)
from kmeans_classifier import classify_columns

SLIDER_CARD_GUID = "85fcf09d-29bd-4fdd-a97e-d052ce2da545"  # 数字滑动条
PREVIEW_GEO_CARD_GUID = "e20c620e-d835-4e7f-b3ac-2f546172ec85"  # 预览几何 (CustomizeRenderingCard)

CLUSTER_RGB: Tuple[Tuple[int, int, int], ...] = (
    (37, 99, 235),    # KZ1: Royal Blue
    (14, 165, 233),   # KZ2: Sky Blue
    (6, 182, 212),    # KZ3: Cyan
    (20, 184, 166),   # KZ4: Teal
    (99, 102, 241),   # KZ5: Indigo
    (22, 163, 74),    # KZ6: Emerald
    (101, 163, 13),   # KZ7: Lime
    (234, 179, 8),    # KZ8: Gold
    (245, 158, 11),   # KZ9: Amber
    (249, 115, 22),   # KZ10: Orange
    (239, 68, 68),    # KZ11: Coral Red
    (220, 38, 38),    # KZ12: Crimson
    (219, 39, 119),   # KZ13: Magenta
    (168, 85, 247),   # KZ14: Violet
    (126, 34, 206),   # KZ15: Deep Purple
    (244, 114, 182),  # KZ16: Rose
    (180, 83, 9),     # KZ17: Copper
    (120, 113, 108),  # KZ18: Slate
    (15, 118, 110),   # KZ19: Dark Pine
)

SCRIPT_USINGS = "\n".join(
    [
        "using System;",
        "using System.Collections.Generic;",
        "using System.Drawing;",
        "using NSDataContainer;",
        "using NSGeo.Geometry;",
    ]
)

COLOR_USINGS = "\n".join(
    [
        "using System;",
        "using System.Collections.Generic;",
        "using System.Drawing;",
        "using NSDataContainer;",
    ]
)


class NSMcpHttpClient:
    """Minimal Streamable-HTTP JSON-RPC client for NSMcp 5.0."""

    def __init__(self, endpoint_json: Optional[Path] = None, timeout: int = 120):
        ep_file = endpoint_json or (Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "session.endpoint.json")
        if not ep_file.exists():
            raise FileNotFoundError(f"NSMcp session.endpoint.json not found: {ep_file}")
        ep = json.loads(ep_file.read_text(encoding="utf-8-sig"))
        self.url = ep["baseUrl"].rstrip("/") + "/mcp"
        self.token = Path(ep["tokenPath"]).read_text(encoding="utf-8-sig").strip()
        self.timeout = timeout
        self.session_id: Optional[str] = None
        self._req_id = 0

    def _rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._req_id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params}, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "X-NSMCP-Token": self.token,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self.session_id = sid
            raw = resp.read().decode("utf-8", "replace")
        if raw.lstrip().startswith("{"):
            return json.loads(raw)
        for line in raw.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return {"raw": raw}

    def initialize(self) -> Dict[str, Any]:
        return self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "column-rebar-kmeans-grouping", "version": "1.0"},
            },
        )

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        res = self._rpc("tools/call", {"name": name, "arguments": arguments})
        content = (res.get("result") or {}).get("content") or []
        txt = "\n".join(c.get("text", "") for c in content if c.get("type") == "text").strip()
        if txt:
            try:
                return json.loads(txt)
            except Exception:
                return {"raw_text": txt}
        return res.get("result") or res

    def exec_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        host_path: Optional[str] = None,
        host_gen: Optional[int] = None,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"toolName": tool_name, "arguments": arguments}
        if confirm:
            payload["confirm"] = True
        if host_path:
            payload["expectedHostProjectPath"] = host_path
        if host_gen is not None:
            payload["expectedHostProjectGeneration"] = int(host_gen)
        return self.call_tool("execute_tool", payload)

    def detect_host_identity(self) -> Tuple[str, int, Path]:
        live_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "servers" / "live"
        proj_path = ""
        if live_dir.exists():
            files = sorted(live_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                meta = json.loads(files[0].read_text(encoding="utf-8-sig"))
                proj_path = str(meta.get("ProjectPath") or "")

        probe = self.call_tool("get_active_project_context", {})
        host_path = ""
        host_gen = 1
        for line in probe.get("PLog") or []:
            if isinstance(line, str) and line.startswith("hostProjectPath="):
                host_path = line.split("=", 1)[1].strip()
            elif isinstance(line, str) and line.startswith("hostProjectGeneration="):
                host_gen = int(line.split("=", 1)[1].strip())
        if not host_path and proj_path:
            host_path = str(Path(proj_path).with_suffix(""))
        project_folder = Path(host_path).parent if host_path else Path(proj_path).parent
        return host_path, host_gen, project_folder


def fetch_live_columns_per_floor(
    client: NSMcpHttpClient,
    host_path: str,
    host_gen: int,
    ymd_path: Path,
) -> List[Dict[str, Any]]:
    """Fetch deterministic per-floor live column rebar + Uc results and join exact 3D .ymd geometry."""
    con = sqlite3.connect(str(ymd_path))
    floor_rows = con.execute("SELECT ID, No_, StdFlrID, LevelB, Height, idNew FROM tblFloor ORDER BY No_").fetchall()
    sects = {int(r[0]): (float(r[1]), float(r[2])) for r in con.execute("SELECT ID, b, h FROM tblColSect")}
    joints = {int(r[0]): (float(r[1]), float(r[2])) for r in con.execute("SELECT ID, X, Y FROM tblJoint")}
    cols_by_idnew: Dict[int, Dict[str, Any]] = {}
    for r in con.execute("SELECT ID, No_, StdFlrID, SectID, JtID, EccX, EccY, Rotation, HDiffB, idNew FROM tblColSeg"):
        b, h = sects.get(int(r[3]), (600.0, 600.0))
        jx, jy = joints.get(int(r[4]), (0.0, 0.0))
        cols_by_idnew[int(r[9])] = {
            "no": int(r[1]),
            "b_mm": b,
            "h_mm": h,
            "x_mm": jx + float(r[5] or 0.0),
            "y_mm": jy + float(r[6] or 0.0),
            "rotation": float(r[7] or 0.0),
            "hdiff_b": float(r[8] or 0.0),
        }
    con.close()

    all_rebar: Dict[Tuple[int, int], Dict[str, Any]] = {}
    all_uc: Dict[Tuple[int, int], Dict[str, Any]] = {}

    for _, _, _, _, _, flr_idnew in floor_rows:
        offset = 0
        while True:
            d = client.exec_tool(
                "get_concrete_column_result_summary",
                {"floorId": int(flr_idnew), "limit": 50, "offset": offset},
                host_path=host_path,
                host_gen=host_gen,
            )
            rr = d.get("ResultReport") or {}
            rows = rr.get("Rows") or []
            for row in rows:
                all_rebar[(int(row["FemId"]), int(row["FloorId"]))] = row
            if not rr.get("Truncated") or not rows:
                break
            offset += len(rows)

        offset = 0
        while True:
            d = client.exec_tool(
                "get_column_axial_compression_summary",
                {"floorId": int(flr_idnew), "limit": 100, "offset": offset},
                host_path=host_path,
                host_gen=host_gen,
            )
            rr = d.get("ResultReport") or {}
            rows = rr.get("Rows") or []
            for row in rows:
                all_uc[(int(row["FemId"]), int(row["FloorId"]))] = row
            if not rr.get("Truncated") or not rows:
                break
            offset += len(rows)

    floors_by_idnew = {
        int(r[5]): {"flr_no": int(r[1]), "z_bot": float(r[3]), "z_top": float(r[3]) + float(r[4])}
        for r in floor_rows
    }

    joined: List[Dict[str, Any]] = []
    for (fid, flr_id), row in sorted(all_rebar.items(), key=lambda kv: (floors_by_idnew[kv[0][1]]["flr_no"], kv[0][0])):
        cgeo = cols_by_idnew.get(fid)
        fgeo = floors_by_idnew.get(flr_id)
        if not cgeo or not fgeo:
            continue
        vals = row.get("Values") or {}
        u_vals = (all_uc.get((fid, flr_id)) or {}).get("Values") or {}
        uc_val = float(u_vals.get("axialCompressionRatio") or 0.0)
        asc = float(vals.get("corner") or 0.0)
        asxt = float(vals.get("axialX_0") or 0.0)
        asxb = float(vals.get("axialX_1") or 0.0)
        asyt = float(vals.get("axialY_0") or 0.0)
        asyb = float(vals.get("axialY_1") or 0.0)
        asvx = max(float(vals.get("hoopX_0") or 0.0), float(vals.get("hoopX_1") or 0.0))
        asvy = max(float(vals.get("hoopY_0") or 0.0), float(vals.get("hoopY_1") or 0.0)) or asvx
        rs_pct = max(float(vals.get("mainRatio_0") or 0.0), float(vals.get("mainRatio_1") or 0.0)) * 100.0
        zb = fgeo["z_bot"] + cgeo["hdiff_b"]
        zt = fgeo["z_top"]
        joined.append(
            {
                "column_id": f"{fgeo['flr_no']}F-C{cgeo['no']}(F{fid})",
                "fem_id": fid,
                "floor_id": flr_id,
                "floor": f"{fgeo['flr_no']}F",
                "b_mm": cgeo["b_mm"],
                "h_mm": cgeo["h_mm"],
                "concrete": "C35",
                "cover_mm": 30.0,
                "asc": asc,
                "asxt": asxt,
                "asxb": asxb,
                "asyt": asyt,
                "asyb": asyb,
                "asvx": asvx,
                "asvy": asvy,
                "uc": round(uc_val, 3),
                "rs": round(rs_pct, 2),
                "x_mm": round(cgeo["x_mm"], 2),
                "y_mm": round(cgeo["y_mm"], 2),
                "z_bot_mm": round(zb, 2),
                "z_top_mm": round(zt, 2),
                "rotation_deg": round(cgeo["rotation"], 2),
                "line": [
                    [round(cgeo["x_mm"], 2), round(cgeo["y_mm"], 2), round(zb, 2)],
                    [round(cgeo["x_mm"], 2), round(cgeo["y_mm"], 2), round(zt, 2)],
                ],
            }
        )
    return joined


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def generate_interactive_cluster_cards_csharp(
    clusters_dict: Dict[str, Any],
    live_columns: Sequence[Dict[str, Any]],
    detail_scale: float = 14.0,
) -> Tuple[str, str, Dict[str, Any]]:
    """Generate paired Geometry + Color C# script codes for native `预览几何` (CustomizeRenderingCard).

    Every column stays at its EXACT original 3D world location and original B*H cross-section.
    The referenced columns (matching `groupIndex`) and each rebar drafting part are paired 1-to-1
    with distinct `System.Drawing.Color` entries so `预览几何` renders them in true RGB color.
    """
    live_by_id = {c["column_id"]: c for c in live_columns}
    clusters = clusters_dict["clusters"]
    assignments = clusters_dict["assignments"]
    mark_to_idx = {c["mark"]: i for i, c in enumerate(clusters)}

    col_tuples = []
    xs, ys = [], []
    for a in assignments:
        src = live_by_id[a["col_id"]]
        x = round(float(src["x_mm"]), 1)
        y = round(float(src["y_mm"]), 1)
        xs.append(x)
        ys.append(y)
        col_tuples.append(
            (
                mark_to_idx[a["mark"]],
                x,
                y,
                round(float(src["z_bot_mm"]), 1),
                round(float(src["z_top_mm"]), 1),
                round(float(src["b_mm"]), 1),
                round(float(src["h_mm"]), 1),
                round(float(src.get("rotation_deg", 0.0)), 2),
                str(a["col_id"]),
            )
        )

    detail_ox = round(max(xs) + 14000.0, 1) if xs else 15000.0
    detail_oy = round(0.5 * (min(ys) + max(ys)), 1) if ys else 0.0

    # --- 1. GEOMETRY CARD CODE (聪明的企鹅, PreviewEnabled=false on commit) ---
    geo_lines: List[str] = [
        "// Interactive K-Means Column Geometry & 16G101-1 Rebar Section Card (Paired with 彩色的企鹅 + 预览几何)",
        "// All 296 columns stay at their EXACT original 3D locations and B x H sections (zero distortion).",
        "// Rebar cross-section & 3D parameter texts are emitted as separate per-color meshes matching 彩色的企鹅 1-to-1.",
        "",
        "int clusterCount = " + str(len(clusters)) + ";",
        "",
        "var clusterSpecs = new (string mark, string sec, double b, double h, double cov, string conc, int cnt, "
        "string longStr, string longAscii, string cornerStr, string bMidStr, string hMidStr, string stirrupStr, string stirrupAscii, "
        "double ascEnv, double asxEnv, double asyEnv, double asvEnv, double asProv, double rhoPct, double rsvPct, "
        "double ucMax, double wastePct, int nbMid, int nhMid, int legsX, int legsY, string floors, string flrSpan)[]",
        "{",
    ]
    for cl in clusters:
        d = cl["detailing"]
        if d["pingfa_all_long"].startswith("角筋"):
            parts_a = [d["pingfa_corner"]]
            if d["b_mid_count"] > 0:
                parts_a.append("B:" + d["pingfa_b_side"])
            if d["h_mid_count"] > 0:
                parts_a.append("H:" + d["pingfa_h_side"])
            long_ascii = " ".join(parts_a)
        else:
            long_ascii = d["pingfa_all_long"]
        stirrup_ascii = d["pingfa_stirrup"].replace("×", "X")
        flrs = cl["floors"]
        flr_span = flrs[0] if len(flrs) == 1 else f"{flrs[0]}-{flrs[-1]}"
        geo_lines.append(
            f'    ("{_esc(cl["mark"])}", "{_esc(cl["section_label"])}", {float(d["b_mm"]):.1f}, {float(d["h_mm"]):.1f}, '
            f'{float(d["cover_mm"]):.1f}, "{_esc(cl["concrete"])}", {int(cl["count"])}, '
            f'"{_esc(d["pingfa_all_long"])}", "{_esc(long_ascii)}", "{_esc(d["pingfa_corner"])}", "{_esc(d["pingfa_b_side"])}", '
            f'"{_esc(d["pingfa_h_side"])}", "{_esc(d["pingfa_stirrup"])}", "{_esc(stirrup_ascii)}", '
            f'{float(cl["asc_env"]):.0f}, {float(cl["asx_env"]):.0f}, {float(cl["asy_env"]):.0f}, '
            f'{float(max(cl["asvx_env"], cl["asvy_env"])):.0f}, {float(d["as_total_prov"]):.0f}, '
            f'{float(d["rho_long_pct"]):.2f}, {float(d["rsv_prov_pct"]):.2f}, {float(cl["uc_max"]):.2f}, '
            f'{float(cl["mean_waste_pct"]):.1f}, {int(d["b_mid_count"])}, {int(d["h_mid_count"])}, '
            f'{int(d["legs_x"])}, {int(d["legs_y"])}, "{_esc(",".join(flrs))}", "{_esc(flr_span)}"),'
        )
    geo_lines.append("};")
    geo_lines.append("")

    geo_lines.append("var clusterBars = new (int cid, double bx, double by, double dia, bool isCorner)[]")
    geo_lines.append("{")
    for i, cl in enumerate(clusters):
        for bar in cl["detailing"]["bars"]:
            is_c = "true" if bar["role"] == "corner" else "false"
            geo_lines.append(
                f"    ({i}, {float(bar['x_mm']):.1f}, {float(bar['y_mm']):.1f}, {float(bar['dia_mm']):.1f}, {is_c}),"
            )
    geo_lines.append("};")
    geo_lines.append("")

    geo_lines.append("var columns = new (int cid, double x, double y, double z0, double z1, double b, double h, double rot, string colId)[]")
    geo_lines.append("{")
    for cidx, x, y, z0, z1, b, h, rot, cid_str in col_tuples:
        geo_lines.append(f'    ({cidx}, {x}, {y}, {z0}, {z1}, {b}, {h}, {rot}, "{_esc(cid_str)}"),')
    geo_lines.append("};")
    geo_lines.append("")

    geo_lines.extend(
        [
            "void AddQuad(Mesh m, Point3d a, Point3d b, Point3d c, Point3d d)",
            "{",
            "    int i0 = m.Vertices.Add(a);",
            "    int i1 = m.Vertices.Add(b);",
            "    int i2 = m.Vertices.Add(c);",
            "    int i3 = m.Vertices.Add(d);",
            "    m.Faces.AddFace(i0, i1, i2, i3);",
            "}",
            "",
            "void AppendBox(Mesh m, double cx, double cy, double z0, double z1, double b, double h, double rotDeg)",
            "{",
            "    double hb = b * 0.5;",
            "    double hh = h * 0.5;",
            "    double rad = rotDeg * Math.PI / 180.0;",
            "    double cosA = Math.Cos(rad);",
            "    double sinA = Math.Sin(rad);",
            "    double[] lx = new double[] { -hb, hb, hb, -hb };",
            "    double[] ly = new double[] { -hh, -hh, hh, hh };",
            "    var pBot = new Point3d[4];",
            "    var pTop = new Point3d[4];",
            "    for (int k = 0; k < 4; k++)",
            "    {",
            "        double wx = cx + lx[k] * cosA - ly[k] * sinA;",
            "        double wy = cy + lx[k] * sinA + ly[k] * cosA;",
            "        pBot[k] = new Point3d(wx, wy, z0);",
            "        pTop[k] = new Point3d(wx, wy, z1);",
            "    }",
            "    AddQuad(m, pBot[0], pBot[3], pBot[2], pBot[1]);",
            "    AddQuad(m, pTop[0], pTop[1], pTop[2], pTop[3]);",
            "    for (int k = 0; k < 4; k++)",
            "    {",
            "        int kn = (k + 1) % 4;",
            "        AddQuad(m, pBot[k], pBot[kn], pTop[kn], pTop[k]);",
            "    }",
            "}",
            "",
            "void AppendOctPrism(Mesh m, double cx, double cy, double z0, double z1, double radius)",
            "{",
            "    int segs = 8;",
            "    var bot = new Point3d[segs];",
            "    var top = new Point3d[segs];",
            "    for (int k = 0; k < segs; k++)",
            "    {",
            "        double ang = 2.0 * Math.PI * k / segs;",
            "        double px = cx + radius * Math.Cos(ang);",
            "        double py = cy + radius * Math.Sin(ang);",
            "        bot[k] = new Point3d(px, py, z0);",
            "        top[k] = new Point3d(px, py, z1);",
            "    }",
            "    for (int k = 0; k < segs; k++)",
            "    {",
            "        int kn = (k + 1) % segs;",
            "        AddQuad(m, bot[k], bot[kn], top[kn], top[k]);",
            "    }",
            "    int cTop = m.Vertices.Add(new Point3d(cx, cy, z1));",
            "    for (int k = 0; k < segs; k++)",
            "    {",
            "        int kn = (k + 1) % segs;",
            "        int v1 = m.Vertices.Add(top[k]);",
            "        int v2 = m.Vertices.Add(top[kn]);",
            "        m.Faces.AddFace(cTop, v1, v2);",
            "    }",
            "}",
            "",
            "void AppendStrokeSeg(Mesh m, double x0, double y0, double x1, double y1, double z0, double z1, double thick)",
            "{",
            "    double dx = x1 - x0;",
            "    double dy = y1 - y0;",
            "    double len = Math.Sqrt(dx * dx + dy * dy);",
            "    if (len < 1e-6) return;",
            "    double cx = 0.5 * (x0 + x1);",
            "    double cy = 0.5 * (y0 + y1);",
            "    double angDeg = Math.Atan2(dy, dx) * 180.0 / Math.PI;",
            "    AppendBox(m, cx, cy, z0, z1, len + thick * 0.45, thick, angDeg);",
            "}",
            "",
            "int[] GetGlyphSegments(char ch)",
            "{",
            "    switch (char.ToUpperInvariant(ch))",
            "    {",
            "        case '0': return new[] { 0,0,4,0, 4,0,4,6, 4,6,0,6, 0,6,0,0, 0,1,4,5 };",
            "        case '1': return new[] { 1,5,2,6, 2,6,2,0, 0,0,4,0 };",
            "        case '2': return new[] { 0,5,1,6, 1,6,3,6, 3,6,4,5, 4,5,4,4, 4,4,0,0, 0,0,4,0 };",
            "        case '3': return new[] { 0,6,4,6, 4,6,4,0, 4,0,0,0, 1,3,4,3 };",
            "        case '4': return new[] { 0,6,0,3, 0,3,4,3, 3,6,3,0 };",
            "        case '5': return new[] { 4,6,0,6, 0,6,0,3, 0,3,3,3, 3,3,4,2, 4,2,4,1, 4,1,3,0, 3,0,0,0 };",
            "        case '6': return new[] { 4,6,1,6, 1,6,0,5, 0,5,0,0, 0,0,4,0, 4,0,4,3, 4,3,0,3 };",
            "        case '7': return new[] { 0,6,4,6, 4,6,1,0 };",
            "        case '8': return new[] { 0,0,4,0, 4,0,4,6, 4,6,0,6, 0,6,0,0, 0,3,4,3 };",
            "        case '9': return new[] { 0,0,3,0, 3,0,4,1, 4,1,4,6, 4,6,0,6, 0,6,0,3, 0,3,4,3 };",
            "        case 'A': return new[] { 0,0,2,6, 2,6,4,0, 1,2,3,2 };",
            "        case 'B': return new[] { 0,0,0,6, 0,6,3,6, 3,6,4,5, 4,5,4,4, 4,4,3,3, 3,3,0,3, 3,3,4,2, 4,2,4,1, 4,1,3,0, 3,0,0,0 };",
            "        case 'C': return new[] { 4,5,3,6, 3,6,1,6, 1,6,0,5, 0,5,0,1, 0,1,1,0, 1,0,3,0, 3,0,4,1 };",
            "        case 'D': return new[] { 0,0,0,6, 0,6,3,6, 3,6,4,5, 4,5,4,1, 4,1,3,0, 3,0,0,0 };",
            "        case 'E': return new[] { 4,6,0,6, 0,6,0,0, 0,0,4,0, 0,3,3,3 };",
            "        case 'F': return new[] { 4,6,0,6, 0,6,0,0, 0,3,3,3 };",
            "        case 'G': return new[] { 4,5,3,6, 3,6,1,6, 1,6,0,5, 0,5,0,1, 0,1,1,0, 1,0,4,0, 4,0,4,3, 4,3,2,3 };",
            "        case 'H': return new[] { 0,0,0,6, 4,0,4,6, 0,3,4,3 };",
            "        case 'I': return new[] { 1,6,3,6, 2,6,2,0, 1,0,3,0 };",
            "        case 'J': return new[] { 1,6,4,6, 3,6,3,1, 3,1,2,0, 2,0,1,0, 1,0,0,1 };",
            "        case 'K': return new[] { 0,0,0,6, 4,6,0,3, 1,3,4,0 };",
            "        case 'L': return new[] { 0,6,0,0, 0,0,4,0 };",
            "        case 'M': return new[] { 0,0,0,6, 0,6,2,3, 2,3,4,6, 4,6,4,0 };",
            "        case 'N': return new[] { 0,0,0,6, 0,6,4,0, 4,0,4,6 };",
            "        case 'O': return new[] { 0,1,1,0, 1,0,3,0, 3,0,4,1, 4,1,4,5, 4,5,3,6, 3,6,1,6, 1,6,0,5, 0,5,0,1 };",
            "        case 'P': return new[] { 0,0,0,6, 0,6,3,6, 3,6,4,5, 4,5,4,4, 4,4,3,3, 3,3,0,3 };",
            "        case 'Q': return new[] { 0,1,1,0, 1,0,3,0, 3,0,4,1, 4,1,4,5, 4,5,3,6, 3,6,1,6, 1,6,0,5, 0,5,0,1, 2,2,4,0 };",
            "        case 'R': return new[] { 0,0,0,6, 0,6,3,6, 3,6,4,5, 4,5,4,4, 4,4,3,3, 3,3,0,3, 2,3,4,0 };",
            "        case 'S': return new[] { 4,5,3,6, 3,6,1,6, 1,6,0,5, 0,5,0,4, 0,4,1,3, 1,3,3,3, 3,3,4,2, 4,2,4,1, 4,1,3,0, 3,0,1,0, 1,0,0,1 };",
            "        case 'T': return new[] { 0,6,4,6, 2,6,2,0 };",
            "        case 'U': return new[] { 0,6,0,1, 0,1,1,0, 1,0,3,0, 3,0,4,1, 4,1,4,6 };",
            "        case 'V': return new[] { 0,6,2,0, 2,0,4,6 };",
            "        case 'W': return new[] { 0,6,1,0, 1,0,2,3, 2,3,3,0, 3,0,4,6 };",
            "        case 'X': return new[] { 0,6,4,0, 0,0,4,6 };",
            "        case 'Y': return new[] { 0,6,2,3, 4,6,2,3, 2,3,2,0 };",
            "        case 'Z': return new[] { 0,6,4,6, 4,6,0,0, 0,0,4,0 };",
            "        case '.': return new[] { 2,0,2,1 };",
            "        case ',': return new[] { 2,1,1,0 };",
            "        case '-': return new[] { 0,3,4,3 };",
            "        case '+': return new[] { 0,3,4,3, 2,1,2,5 };",
            "        case '=': return new[] { 0,4,4,4, 0,2,4,2 };",
            "        case ':': return new[] { 2,4,2,5, 2,1,2,2 };",
            "        case '/': return new[] { 0,0,4,6 };",
            "        case '(': return new[] { 3,6,1,4, 1,4,1,2, 1,2,3,0 };",
            "        case ')': return new[] { 1,6,3,4, 3,4,3,2, 3,2,1,0 };",
            "        case '<': return new[] { 4,5,0,3, 0,3,4,1 };",
            "        case '>': return new[] { 0,5,4,3, 4,3,0,1 };",
            "        case '%': return new[] { 0,0,4,6, 0,5,1,5, 1,5,1,6, 1,6,0,6, 0,6,0,5, 3,0,4,0, 4,0,4,1, 4,1,3,1, 3,1,3,0 };",
            "        case '@': return new[] { 3,0,1,0, 1,0,0,1, 0,1,0,5, 0,5,1,6, 1,6,3,6, 3,6,4,5, 4,5,4,2, 4,2,2,2, 2,2,2,4, 2,4,3,4, 3,4,3,2 };",
            "        default: return Array.Empty<int>();",
            "    }",
            "}",
            "",
            "void AppendStrokeText(Mesh m, string text, double startX, double baseY, double z0, double z1, double charH, bool centered = false)",
            "{",
            "    if (string.IsNullOrEmpty(text)) return;",
            "    double u = charH / 6.0;",
            "    double adv = 5.4 * u;",
            "    double thick = Math.Max(charH * 0.13, 18.0);",
            "    double totalW = text.Length * adv - 1.4 * u;",
            "    double curX = centered ? (startX - totalW * 0.5) : startX;",
            "    for (int i = 0; i < text.Length; i++)",
            "    {",
            "        int[] segs = GetGlyphSegments(text[i]);",
            "        for (int s = 0; s + 3 < segs.Length; s += 4)",
            "        {",
            "            AppendStrokeSeg(m, curX + segs[s] * u, baseY + segs[s + 1] * u, curX + segs[s + 2] * u, baseY + segs[s + 3] * u, z0, z1, thick);",
            "        }",
            "        curX += adv;",
            "    }",
            "}",
            "",
            "void AddRebarSectionMeshes(List<Mesh> list, int cid, double ox, double oy, double oz, double scale, bool showParams)",
            "{",
            "    // Emits EXACTLY 9 meshes in single-group mode (or 6 meshes in gallery mode) matching Color Card 1-to-1:",
            "    // [0] Concrete pad & plaque bg  [1] Dark borders & ink text  [2] Cluster color banner",
            "    // [3] White banner text         [4] Green stirrups & STIRRUP text",
            "    // [5] Red corner bars & LONG text  [6] Orange side mid-bars (or dummy tiny pad if 0 mid-bars)",
            "    // [7] Cyan dim rails & B/H text [8] Blue UC/WASTE/FLR text (single-group mode only)",
            "    var sp = clusterSpecs[cid];",
            "    double B = sp.b * scale;",
            "    double H = sp.h * scale;",
            "    double cov = sp.cov * scale;",
            "    double slabH = 140.0 * (scale / 14.0);",
            "    double frameT = 18.0 * scale;",
            "    double stirrupT = 11.0 * scale;",
            "    double barZ0 = oz - slabH * 0.25;",
            "    double barZ1 = oz + slabH * 2.4;",
            "    double txtZ0 = oz + slabH * 1.15;",
            "    double txtZ1 = oz + slabH * 1.75;",
            "",
            "    var mConc = new Mesh();",
            "    var mDark = new Mesh();",
            "    var mBanner = new Mesh();",
            "    var mWhiteTxt = new Mesh();",
            "    var mGreen = new Mesh();",
            "    var mRed = new Mesh();",
            "    var mOrange = new Mesh();",
            "    var mCyan = new Mesh();",
            "    var mBlue = new Mesh();",
            "",
            "    // Concrete pad + dark outline",
            "    AppendBox(mConc, ox, oy, oz, oz + slabH, B, H, 0.0);",
            "    AppendBox(mDark, ox, oy - H * 0.5, oz, oz + slabH * 1.15, B + frameT, frameT, 0.0);",
            "    AppendBox(mDark, ox, oy + H * 0.5, oz, oz + slabH * 1.15, B + frameT, frameT, 0.0);",
            "    AppendBox(mDark, ox - B * 0.5, oy, oz, oz + slabH * 1.15, frameT, H + frameT, 0.0);",
            "    AppendBox(mDark, ox + B * 0.5, oy, oz, oz + slabH * 1.15, frameT, H + frameT, 0.0);",
            "",
            "    // Cluster color title banner + white 3D text",
            "    double bannerW = Math.Max(B, 920.0 * scale);",
            "    double bannerH = 125.0 * scale;",
            "    double bannerY = oy + H * 0.5 + 165.0 * scale;",
            "    AppendBox(mBanner, ox, bannerY, oz, oz + slabH * 1.12, bannerW, bannerH, 0.0);",
            "    string headerTxt = sp.mark + \"  \" + (int)sp.b + \"X\" + (int)sp.h + \"  \" + sp.conc + \"  N=\" + sp.cnt;",
            "    double hdrCharH = Math.Min(64.0 * scale, (bannerW * 0.88) / Math.Max(headerTxt.Length * 0.90, 1.0));",
            "    AppendStrokeText(mWhiteTxt, headerTxt, ox, bannerY - hdrCharH * 0.5, txtZ0, txtZ1, hdrCharH, true);",
            "",
            "    // Outer stirrup hoop (green)",
            "    double sb = Math.Max(B - 2.0 * cov, 100.0);",
            "    double sh = Math.Max(H - 2.0 * cov, 100.0);",
            "    double stZ0 = oz + slabH * 1.02;",
            "    double stZ1 = oz + slabH * 1.55;",
            "    AppendBox(mGreen, ox, oy - sh * 0.5, stZ0, stZ1, sb + stirrupT, stirrupT, 0.0);",
            "    AppendBox(mGreen, ox, oy + sh * 0.5, stZ0, stZ1, sb + stirrupT, stirrupT, 0.0);",
            "    AppendBox(mGreen, ox - sb * 0.5, oy, stZ0, stZ1, stirrupT, sh + stirrupT, 0.0);",
            "    AppendBox(mGreen, ox + sb * 0.5, oy, stZ0, stZ1, stirrupT, sh + stirrupT, 0.0);",
            "",
            "    // Longitudinal rebars (red corners, orange mid-bars) + green crossties",
            "    var midXs = new List<double>();",
            "    var midYs = new List<double>();",
            "    bool hasSide = false;",
            "    foreach (var bar in clusterBars)",
            "    {",
            "        if (bar.cid != cid) continue;",
            "        double wx = ox + bar.bx * scale;",
            "        double wy = oy + bar.by * scale;",
            "        double rDraw = Math.Max(bar.dia * 0.72 * scale, 12.0 * scale);",
            "        if (bar.isCorner)",
            "        {",
            "            AppendOctPrism(mRed, wx, wy, barZ0, barZ1, rDraw);",
            "        }",
            "        else",
            "        {",
            "            hasSide = true;",
            "            AppendOctPrism(mOrange, wx, wy, barZ0, barZ1, rDraw);",
            "            bool nearYEdge = Math.Abs(Math.Abs(bar.by) - (sp.h * 0.5 - sp.cov)) < 55.0;",
            "            if (nearYEdge)",
            "            {",
            "                bool exists = false;",
            "                foreach (double ux in midXs) { if (Math.Abs(ux - bar.bx) < 5.0) { exists = true; break; } }",
            "                if (!exists) midXs.Add(bar.bx);",
            "            }",
            "            else",
            "            {",
            "                bool exists = false;",
            "                foreach (double uy in midYs) { if (Math.Abs(uy - bar.by) < 5.0) { exists = true; break; } }",
            "                if (!exists) midYs.Add(bar.by);",
            "            }",
            "        }",
            "    }",
            "    if (!hasSide) { AppendBox(mOrange, ox, oy, oz, oz + 1.0, 1.0, 1.0, 0.0); }",
            "    foreach (double mx in midXs) { AppendBox(mGreen, ox + mx * scale, oy, stZ0, stZ1, stirrupT * 0.85, sh, 0.0); }",
            "    foreach (double my in midYs) { AppendBox(mGreen, ox, oy + my * scale, stZ0, stZ1, sb, stirrupT * 0.85, 0.0); }",
            "",
            "    // Dimension rails & B/H labels (cyan)",
            "    double dimOff = 130.0 * scale;",
            "    double dimT = 9.0 * scale;",
            "    AppendBox(mCyan, ox, oy - H * 0.5 - dimOff, oz, oz + slabH * 0.7, B, dimT, 0.0);",
            "    AppendBox(mCyan, ox - B * 0.5, oy - H * 0.5 - dimOff, oz, oz + slabH * 0.7, dimT, 55.0 * scale, 0.0);",
            "    AppendBox(mCyan, ox + B * 0.5, oy - H * 0.5 - dimOff, oz, oz + slabH * 0.7, dimT, 55.0 * scale, 0.0);",
            "    AppendBox(mCyan, ox - B * 0.5 - dimOff, oy, oz, oz + slabH * 0.7, dimT, H, 0.0);",
            "    AppendBox(mCyan, ox - B * 0.5 - dimOff, oy - H * 0.5, oz, oz + slabH * 0.7, 55.0 * scale, dimT, 0.0);",
            "    AppendBox(mCyan, ox - B * 0.5 - dimOff, oy + H * 0.5, oz, oz + slabH * 0.7, 55.0 * scale, dimT, 0.0);",
            "    double dimCharH = 44.0 * scale;",
            "    AppendStrokeText(mCyan, \"B=\" + (int)sp.b, ox, oy - H * 0.5 - dimOff - dimCharH * 1.45, oz, oz + slabH * 1.1, dimCharH, true);",
            "    AppendStrokeText(mCyan, \"H=\" + (int)sp.h, ox - B * 0.5 - dimOff - dimCharH * 3.1, oy - dimCharH * 0.5, oz, oz + slabH * 1.1, dimCharH, true);",
            "",
            "    if (showParams)",
            "    {",
            "        string l1 = \"LONG: \" + sp.longAscii;",
            "        string l2 = \"STIRRUP: \" + sp.stirrupAscii;",
            "        string l3 = \"REQ: ASC=\" + (int)sp.ascEnv + \" ASX=\" + (int)sp.asxEnv + \" ASY=\" + (int)sp.asyEnv + \" ASV=\" + (int)sp.asvEnv;",
            "        string l4 = \"PROV: AS=\" + (int)sp.asProv + \" (\" + sp.rhoPct.ToString(\"0.00\") + \"%) RSV=\" + sp.rsvPct.ToString(\"0.00\") + \"%\";",
            "        string l5 = \"UC<=\" + sp.ucMax.ToString(\"0.00\") + \"  WASTE=\" + sp.wastePct.ToString(\"0.0\") + \"%  FLR:\" + sp.flrSpan;",
            "        double pCharH = 46.0 * scale;",
            "        double linePitch = pCharH * 1.72;",
            "        int maxLen = Math.Max(l1.Length, Math.Max(l2.Length, Math.Max(l3.Length, Math.Max(l4.Length, l5.Length))));",
            "        double plaqueW = Math.Max(bannerW, maxLen * (pCharH / 6.0) * 5.4 + 140.0 * scale);",
            "        double plaqueH = 5.0 * linePitch + 90.0 * scale;",
            "        double plaqueTop = oy - H * 0.5 - dimOff - dimCharH * 2.1;",
            "        double plaqueCY = plaqueTop - plaqueH * 0.5;",
            "        AppendBox(mConc, ox, plaqueCY, oz, oz + slabH * 0.95, plaqueW, plaqueH, 0.0);",
            "        AppendBox(mBanner, ox, plaqueTop, oz, oz + slabH * 1.05, plaqueW, 12.0 * scale, 0.0);",
            "        AppendBox(mDark, ox, plaqueTop - plaqueH, oz, oz + slabH * 1.05, plaqueW, 10.0 * scale, 0.0);",
            "        AppendBox(mDark, ox - plaqueW * 0.5, plaqueCY, oz, oz + slabH * 1.05, 10.0 * scale, plaqueH, 0.0);",
            "        AppendBox(mDark, ox + plaqueW * 0.5, plaqueCY, oz, oz + slabH * 1.05, 10.0 * scale, plaqueH, 0.0);",
            "        double leftX = ox - plaqueW * 0.5 + 70.0 * scale;",
            "        AppendStrokeText(mRed,   l1, leftX, plaqueTop - 65.0 * scale - 1 * linePitch + pCharH * 0.35, txtZ0, txtZ1, pCharH, false);",
            "        AppendStrokeText(mGreen, l2, leftX, plaqueTop - 65.0 * scale - 2 * linePitch + pCharH * 0.35, txtZ0, txtZ1, pCharH, false);",
            "        AppendStrokeText(mDark,  l3, leftX, plaqueTop - 65.0 * scale - 3 * linePitch + pCharH * 0.35, txtZ0, txtZ1, pCharH, false);",
            "        AppendStrokeText(mDark,  l4, leftX, plaqueTop - 65.0 * scale - 4 * linePitch + pCharH * 0.35, txtZ0, txtZ1, pCharH, false);",
            "        AppendStrokeText(mBlue,  l5, leftX, plaqueTop - 65.0 * scale - 5 * linePitch + pCharH * 0.35, txtZ0, txtZ1, pCharH, false);",
            "        var parts = new[] { mConc, mDark, mBanner, mWhiteTxt, mGreen, mRed, mOrange, mCyan, mBlue };",
            "        foreach (var pm in parts) { pm.Normals.ComputeNormals(); list.Add(pm); }",
            "    }",
            "    else",
            "    {",
            "        double gCharH = 42.0 * scale;",
            "        AppendStrokeText(mDark, sp.longAscii, ox, oy - H * 0.5 - dimOff - gCharH * 3.1, txtZ0, txtZ1, gCharH, true);",
            "        var parts = new[] { mConc, mDark, mBanner, mWhiteTxt, mGreen, mRed, mOrange, mCyan };",
            "        foreach (var pm in parts) { pm.Normals.ComputeNormals(); list.Add(pm); }",
            "    }",
            "}",
            "",
            "string BuildAsciiSection(int cid)",
            "{",
            "    var sp = clusterSpecs[cid];",
            "    int cols = sp.nbMid + 2;",
            "    int rows = sp.nhMid + 2;",
            "    var sbTxt = new System.Text.StringBuilder();",
            "    sbTxt.AppendLine(\"  +\" + new string('-', cols * 3 + 1) + \"+  h=\" + (int)sp.h + \"mm\");",
            "    for (int r = 0; r < rows; r++)",
            "    {",
            "        sbTxt.Append(\"  | \");",
            "        for (int c = 0; c < cols; c++)",
            "        {",
            "            bool isCorner = (r == 0 || r == rows - 1) && (c == 0 || c == cols - 1);",
            "            bool onEdge = (r == 0 || r == rows - 1 || c == 0 || c == cols - 1);",
            "            sbTxt.Append(isCorner ? \"O  \" : (onEdge ? \"o  \" : \".  \"));",
            "        }",
            "        sbTxt.AppendLine(\"|\");",
            "    }",
            "    sbTxt.AppendLine(\"  +\" + new string('-', cols * 3 + 1) + \"+  b=\" + (int)sp.b + \"mm (O=角筋 o=边筋)\");",
            "    return sbTxt.ToString();",
            "}",
            "",
            "DataContainer<Mesh> RenderClusterGeometry(int requestedGroup, bool emitLog)",
            "{",
            "    int activeGroup = requestedGroup;",
            "    if (activeGroup < -1) activeGroup = -1;",
            "    if (activeGroup >= clusterCount) activeGroup = clusterCount - 1;",
            "",
            "    var allMeshes = new List<Mesh>(columns.Length + 160);",
            "    var highlightedIds = new List<string>();",
            "",
            "    // 1. ALL 296 columns at their EXACT ORIGINAL 3D locations & true B x H sections",
            "    foreach (var c in columns)",
            "    {",
            "        var m = new Mesh();",
            "        AppendBox(m, c.x, c.y, c.z0, c.z1, c.b, c.h, c.rot);",
            "        m.Normals.ComputeNormals();",
            "        allMeshes.Add(m);",
            "        if (activeGroup >= 0 && c.cid == activeGroup) highlightedIds.Add(c.colId);",
            "    }",
            "",
            "    // 2. Enlarged 16G101-1 rebar cross-section detail + 3D parameter texts",
            f"    double detailOriginX = {detail_ox};",
            f"    double detailOriginY = {detail_oy};",
            f"    double detailScale = {detail_scale};",
            "    if (activeGroup >= 0)",
            "    {",
            "        AddRebarSectionMeshes(allMeshes, activeGroup, detailOriginX, detailOriginY, 0.0, detailScale, true);",
            "        if (emitLog)",
            "        {",
            "            var sp = clusterSpecs[activeGroup];",
            "            Print(\"============================================================\");",
            "            Print(\"SELECTED GROUP [\" + activeGroup + \"]: \" + sp.mark + \" | \" + sp.sec + \" \" + sp.conc + \" | Count=\" + sp.cnt);",
            "            Print(\"16G101-1 纵筋标注: \" + sp.longStr + \"  (角筋:\" + sp.cornerStr + \" b边:\" + sp.bMidStr + \" h边:\" + sp.hMidStr + \")\");",
            "            Print(\"16G101-1 箍筋标注: \" + sp.stirrupStr + \"  (肢数 \" + sp.legsX + \"x\" + sp.legsY + \")\");",
            "            Print(\"包络需求(mm2): Asc=\" + sp.ascEnv + \" Asx=\" + sp.asxEnv + \" Asy=\" + sp.asyEnv + \" Asv=\" + sp.asvEnv);",
            "            Print(\"实配能力(mm2): As_prov=\" + sp.asProv + \" (rho=\" + sp.rhoPct + \"%, rsv=\" + sp.rsvPct + \"%) | Uc_max=\" + sp.ucMax + \" | Waste=\" + sp.wastePct + \"%\");",
            "            Print(\"楼层分布: \" + sp.floors);",
            "            Print(BuildAsciiSection(activeGroup));",
            "            int showMax = Math.Min(highlightedIds.Count, 24);",
            "            var idPreview = new List<string>();",
            "            for (int k = 0; k < showMax; k++) idPreview.Add(highlightedIds[k]);",
            "            string suffix = highlightedIds.Count > showMax ? (\" ... (+ \" + (highlightedIds.Count - showMax) + \" more)\") : \"\";",
            "            Print(\"Highlighted Columns at Original Locations (\" + highlightedIds.Count + \"): \" + string.Join(\", \", idPreview) + suffix);",
            "        }",
            "    }",
            "    else",
            "    {",
            "        int colsPerRow = 5;",
            "        double cellStep = 9000.0;",
            "        double miniScale = 7.5;",
            "        for (int i = 0; i < clusterCount; i++)",
            "        {",
            "            int r = i / colsPerRow;",
            "            int cc = i % colsPerRow;",
            "            double gx = detailOriginX + cc * cellStep;",
            "            double gy = detailOriginY + (2 - r) * cellStep;",
            "            AddRebarSectionMeshes(allMeshes, i, gx, gy, 0.0, miniScale, false);",
            "        }",
            "        if (emitLog)",
            "        {",
            "            Print(\"=== ALL CLUSTERS MODE (groupIndex=-1): \" + columns.Length + \" columns at original locations -> \" + clusterCount + \" KZ types ===\");",
            "            for (int i = 0; i < clusterCount; i++)",
            "            {",
            "                var sp = clusterSpecs[i];",
            "                Print(\"[\" + i + \"] \" + sp.mark + \" | \" + sp.sec + \" (n=\" + sp.cnt + \") | \" + sp.longStr + \" | \" + sp.stirrupStr);",
            "            }",
            "        }",
            "    }",
            "    var tree = new DataContainer<Mesh>();",
            "    tree.AddDataRange(allMeshes, new Cindex(0));",
            "    return tree;",
            "}",
            "",
            "model = RenderClusterGeometry(0, false);",
        ]
    )

    # --- 2. COLOR CARD CODE (彩色的企鹅, 1-to-1 matched Color list for native 预览几何) ---
    col_cids_csv = ", ".join(str(t[0]) for t in col_tuples)
    color_lines: List[str] = [
        "// Paired Color Card for Native 预览几何 (CustomizeRenderingCard)",
        "// Emits 1-to-1 System.Drawing.Color for every Mesh in 聪明的企鹅:",
        "//   - Single group (0..K-1): referenced columns = VIVID HIGHLIGHT COLOR, other columns = muted translucent gray",
        "//   - All groups (-1): every column rendered in its cluster's distinct RGB color at its original location",
        "",
        "int clusterCount = " + str(len(clusters)) + ";",
        "var clusterColors = new Color[]",
        "{",
    ]
    for i, cl in enumerate(clusters):
        r, g, b = CLUSTER_RGB[i % len(CLUSTER_RGB)]
        color_lines.append(f"    Color.FromArgb(255, {r}, {g}, {b}), // {{{i}}} {cl['mark']}")
    color_lines.extend(
        [
            "};",
            f"var columnClusterIds = new int[] {{ {col_cids_csv} }};",
            "",
            "DataContainer<Color> BuildClusterColors(int requestedGroup)",
            "{",
            "    int activeGroup = requestedGroup;",
            "    if (activeGroup < -1) activeGroup = -1;",
            "    if (activeGroup >= clusterCount) activeGroup = clusterCount - 1;",
            "",
            "    var cols = new List<Color>(columnClusterIds.Length + 160);",
            "    // Vivid crimson-orange highlight for selected group, soft translucent cool gray for non-selected columns",
            "    Color cHighlight = Color.FromArgb(255, 239, 58, 36);",
            "    Color cContext = Color.FromArgb(70, 180, 192, 208);",
            "",
            "    foreach (int cid in columnClusterIds)",
            "    {",
            "        if (activeGroup == -1)",
            "        {",
            "            cols.Add(clusterColors[cid % clusterColors.Length]);",
            "        }",
            "        else if (cid == activeGroup)",
            "        {",
            "            cols.Add(cHighlight);",
            "        }",
            "        else",
            "        {",
            "            cols.Add(cContext);",
            "        }",
            "    }",
            "",
            "    Color cConc = Color.FromArgb(255, 228, 234, 242);",
            "    Color cDark = Color.FromArgb(255, 24, 34, 52);",
            "    Color cWhite = Color.FromArgb(255, 255, 255, 255);",
            "    Color cGreen = Color.FromArgb(255, 22, 163, 74);",
            "    Color cRed = Color.FromArgb(255, 220, 38, 38);",
            "    Color cOrange = Color.FromArgb(255, 234, 88, 12);",
            "    Color cCyan = Color.FromArgb(255, 6, 182, 212);",
            "    Color cBlue = Color.FromArgb(255, 37, 99, 235);",
            "",
            "    if (activeGroup >= 0)",
            "    {",
            "        Color cBanner = clusterColors[activeGroup % clusterColors.Length];",
            "        cols.AddRange(new[] { cConc, cDark, cBanner, cWhite, cGreen, cRed, cOrange, cCyan, cBlue });",
            "    }",
            "    else",
            "    {",
            "        for (int i = 0; i < clusterCount; i++)",
            "        {",
            "            Color cBanner = clusterColors[i % clusterColors.Length];",
            "            cols.AddRange(new[] { cConc, cDark, cBanner, cWhite, cGreen, cRed, cOrange, cCyan });",
            "        }",
            "    }",
            "    var tree = new DataContainer<Color>();",
            "    tree.AddDataRange(cols, new Cindex(0));",
            "    return tree;",
            "}",
            "",
            "model = BuildClusterColors(0);",
        ]
    )

    input_schema = {
        "version": 1,
        "inputs": [
            {
                "id": "group_index",
                "name": "groupIndex",
                "displayName": f"GroupIndex (0..{len(clusters) - 1}, -1=All)",
                "type": "int",
                "default": 0,
                "optional": True,
                "widget": "number",
            }
        ],
    }
    return "\n".join(geo_lines) + "\n", "\n".join(color_lines) + "\n", input_schema


def _commit_script_card(
    client: NSMcpHttpClient,
    usings: str,
    code: str,
    host_code: str,
    input_schema: Dict[str, Any],
    outlet_name: str,
    card_name: str,
    host_path: str,
    host_gen: int,
    target_card_id: Optional[str] = None,
) -> Dict[str, Any]:
    pre_res = client.call_tool(
        "compile_and_execute_script",
        {
            "stage": "pretest",
            "confirm": True,
            "pretestPolicy": "required",
            "usings": usings,
            "code": code,
            "timeoutSeconds": 60,
            "expectedHostProjectPath": host_path,
            "expectedHostProjectGeneration": host_gen,
        },
    )
    token = pre_res.get("PretestToken") or (pre_res.get("PretestReport") or {}).get("PretestToken")
    if pre_res.get("Phase") != "succeeded" or not token:
        return {"ok": False, "stage": "pretest", "card_name": card_name, "response": pre_res}

    deck = client.call_tool("list_deck_cards", {"expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})
    cards = (deck.get("CardInventory") or {}).get("Cards") or []
    existing_guid = target_card_id
    if not existing_guid:
        for c in cards:
            if c.get("Title") == card_name and c.get("Kind") == "mcp-script-host":
                existing_guid = c.get("CardId")
                break

    commit_args: Dict[str, Any] = {
        "stage": "commit",
        "confirm": True,
        "pretestPolicy": "required",
        "pretestToken": token,
        "outcomeGrouping": "datatype",
        "outletName": outlet_name,
        "placement": "final",
        "usings": usings,
        "code": code,
        "hostCode": host_code,
        "inputSchema": input_schema,
        "expectedHostProjectPath": host_path,
        "expectedHostProjectGeneration": host_gen,
    }
    if existing_guid:
        commit_args["target"] = existing_guid
        commit_args["createNewCard"] = False
    else:
        commit_args["cardName"] = card_name
        commit_args["createNewCard"] = True

    com_res = client.call_tool("compile_and_execute_script", commit_args)
    if com_res.get("Phase") != "succeeded":
        return {"ok": False, "stage": "commit", "card_name": card_name, "response": com_res}

    deck2 = client.call_tool("list_deck_cards", {"expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})
    cards2 = (deck2.get("CardInventory") or {}).get("Cards") or []
    final_id = existing_guid
    if not final_id:
        for c in reversed(cards2):
            if c.get("Title") == card_name:
                final_id = c.get("CardId")
                break
        if not final_id and cards2:
            final_id = cards2[-1].get("CardId")

    val = {}
    if final_id:
        val = client.call_tool(
            "validate_card_output",
            {"cardId": final_id, "expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen},
        )
    return {"ok": True, "card_id": final_id, "card_name": card_name, "validation": val.get("ChangeSummary")}


def _ensure_native_card(
    client: NSMcpHttpClient,
    card_guid: str,
    title_hint: str,
    alias: str,
    pos_x: float,
    pos_y: float,
    host_path: str,
    host_gen: int,
) -> str:
    deck = client.call_tool("list_deck_cards", {"expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})
    for c in (deck.get("CardInventory") or {}).get("Cards") or []:
        if c.get("Title") == title_hint or c.get("Alias") == alias or (title_hint == "数字滑动条" and c.get("Tool") == "DecimalSliderCard"):
            return str(c["CardId"])
    prev = client.exec_tool(
        "add_card",
        {"CardGuid": card_guid, "Mode": "preview", "Alias": alias, "Position": {"X": pos_x, "Y": pos_y}},
        host_path=host_path,
        host_gen=host_gen,
    )
    ph = (prev.get("CardComposition") or {}).get("PlanHash")
    app = client.exec_tool(
        "add_card",
        {
            "CardGuid": card_guid,
            "Mode": "apply",
            "PlanHash": ph,
            "IdempotencyKey": f"ensure-{alias}-v1",
            "Alias": alias,
            "Position": {"X": pos_x, "Y": pos_y},
        },
        host_path=host_path,
        host_gen=host_gen,
        confirm=True,
    )
    return str((app.get("CardComposition") or {}).get("CardId") or "")


def deploy_full_native_color_graph(
    client: NSMcpHttpClient,
    geo_code: str,
    color_code: str,
    input_schema: Dict[str, Any],
    cluster_count: int,
    host_path: str,
    host_gen: int,
    geo_card_name: str = "聪明的企鹅",
    color_card_name: str = "彩色的企鹅",
    target_geo_card: Optional[str] = None,
    default_group: int = 0,
) -> Dict[str, Any]:
    """Deploy/update Slider + Geometry Card + Color Card + Native `预览几何` and wire all ports."""
    # 1. Ensure native Slider & Preview cards exist
    slider_id = _ensure_native_card(client, SLIDER_CARD_GUID, "数字滑动条", "group_index_slider", -360.0, 0.0, host_path, host_gen)
    preview_id = _ensure_native_card(client, PREVIEW_GEO_CARD_GUID, "预览几何", "cluster_color_preview", 420.0, 0.0, host_path, host_gen)

    # Configure slider range -1..(cluster_count - 1), step 1, current default_group
    s_settings = [
        {"Name": "minimum", "Value": -1},
        {"Name": "maximum", "Value": max(0, cluster_count - 1)},
        {"Name": "step", "Value": 1},
        {"Name": "current", "Value": default_group},
    ]
    s_prev = client.exec_tool("configure_card", {"CardId": slider_id, "Mode": "preview", "Settings": s_settings}, host_path=host_path, host_gen=host_gen)
    s_ph = (s_prev.get("CardComposition") or {}).get("PlanHash")
    if s_ph:
        client.exec_tool(
            "configure_card",
            {"CardId": slider_id, "Mode": "apply", "PlanHash": s_ph, "IdempotencyKey": f"cfg-slider-{cluster_count}-{default_group}", "Settings": s_settings},
            host_path=host_path,
            host_gen=host_gen,
            confirm=True,
        )

    # 2. Deploy Geometry Card (hide its own monochrome preview so ONLY 预览几何 draws true colors!)
    geo_host_code = "var selfCard = ThisCard();\nif (selfCard != null) { selfCard.PreviewEnabled = false; }\nmodel = RenderClusterGeometry(groupIndex, true);"
    geo_res = _commit_script_card(
        client,
        SCRIPT_USINGS,
        geo_code,
        geo_host_code,
        input_schema,
        "cluster_geo",
        geo_card_name,
        host_path,
        host_gen,
        target_card_id=target_geo_card,
    )
    if not geo_res.get("ok"):
        return geo_res
    geo_id = geo_res["card_id"]

    # 3. Deploy Color Card
    color_host_code = "model = BuildClusterColors(groupIndex);"
    color_res = _commit_script_card(
        client,
        COLOR_USINGS,
        color_code,
        color_host_code,
        input_schema,
        "cluster_colors",
        color_card_name,
        host_path,
        host_gen,
        target_card_id=None,
    )
    if not color_res.get("ok"):
        return color_res
    color_id = color_res["card_id"]

    # 4. Wire Slider -> Geometry & Color Cards, and Geometry + Color -> Native `预览几何`
    wires = [
        (slider_id, "#0", geo_id, "groupIndex"),
        (slider_id, "#0", color_id, "groupIndex"),
        (geo_id, "cluster_geo", preview_id, "几何物体"),
        (color_id, "cluster_colors", preview_id, "颜色"),
    ]
    wire_results = []
    for src_id, src_p, dst_id, dst_p in wires:
        wr = client.exec_tool(
            "connect_card_ports",
            {
                "sourceCardId": src_id,
                "sourcePort": src_p,
                "targetCardId": dst_id,
                "targetPort": dst_p,
                "mode": "replace",
                "confirm": True,
            },
            host_path=host_path,
            host_gen=host_gen,
            confirm=True,
        )
        wire_results.append({"wire": f"{src_p}->{dst_p}", "phase": wr.get("Phase"), "summary": wr.get("ChangeSummary")})

    # Re-execute color card once wired so its outlet is immediately populated with 1-to-1 colors
    _commit_script_card(
        client,
        COLOR_USINGS,
        color_code,
        color_host_code,
        input_schema,
        "cluster_colors",
        color_card_name,
        host_path,
        host_gen,
        target_card_id=color_id,
    )

    # Re-evaluate ports on preview card & geometry/color cards
    p_preview = client.call_tool("get_card_ports", {"cardId": preview_id, "expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})
    p_geo = client.call_tool("get_card_ports", {"cardId": geo_id, "expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})
    p_col = client.call_tool("get_card_ports", {"cardId": color_id, "expectedHostProjectPath": host_path, "expectedHostProjectGeneration": host_gen})

    return {
        "ok": True,
        "slider_card_id": slider_id,
        "geo_card_id": geo_id,
        "geo_card_name": geo_card_name,
        "color_card_id": color_id,
        "color_card_name": color_card_name,
        "preview_card_id": preview_id,
        "wires": wire_results,
        "geo_ports": [l for l in (p_geo.get("PLog") or []) if l.startswith("port[") or "outputReady" in l],
        "color_ports": [l for l in (p_col.get("PLog") or []) if l.startswith("port[") or "outputReady" in l],
        "preview_ports": [l for l in (p_preview.get("PLog") or []) if l.startswith("port[") or "sourceCount" in l],
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        description="Retrieve live YJK columns via NSMcp, classify with KMeans, and deploy native-color Y-GAMA preview graph."
    )
    p.add_argument("--live-json", type=str, default="", help="Use an existing live_columns_ygama.json instead of querying YJK.")
    p.add_argument("--clusters-json", type=str, default="", help="Use an existing column_clusters.json instead of re-clustering.")
    p.add_argument("--ymd", type=str, default="", help="Optional explicit path to YJK .ymd SQLite file.")
    p.add_argument("--output-dir", type=str, default="column_kmeans_outputs", help="Directory for outputs & generated C#.")
    p.add_argument("--mode", choices=("by-section", "joint"), default="by-section")
    p.add_argument("--k", type=str, default="auto")
    p.add_argument("--k-max", type=int, default=5)
    p.add_argument("--card-name", type=str, default="聪明的企鹅", help="Cute 形容词+的+名词 nickname for Geometry card.")
    p.add_argument("--color-card-name", type=str, default="彩色的企鹅", help="Cute 形容词+的+名词 nickname for Color card.")
    p.add_argument("--target-card", type=str, default="", help="Existing Geometry MCPScriptHostCard GUID to update.")
    p.add_argument("--default-group", type=int, default=0, help="Initial integer groupIndex default (0..K-1 or -1).")
    p.add_argument("--detail-scale", type=float, default=14.0, help="Visual scale factor for 16G101-1 rebar section detail.")
    p.add_argument("--emit-only", action="store_true", help="Only generate C# scripts & JSON without deploying to NSMcp.")
    args = p.parse_args(argv)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    client: Optional[NSMcpHttpClient] = None
    host_path = ""
    host_gen = 1

    if not args.emit_only or not args.live_json:
        client = NSMcpHttpClient()
        client.initialize()
        host_path, host_gen, _ = client.detect_host_identity()

    if args.live_json:
        live_payload = json.loads(Path(args.live_json).read_text(encoding="utf-8-sig"))
        live_columns = live_payload["columns"] if isinstance(live_payload, dict) else live_payload
        live_json_path = Path(args.live_json)
    else:
        assert client is not None
        ymd_path = Path(args.ymd) if args.ymd else Path(host_path + ".ymd")
        live_columns = fetch_live_columns_per_floor(client, host_path, host_gen, ymd_path)
        live_json_path = out_dir / "live_columns_ygama.json"
        live_json_path.write_text(
            json.dumps({"project": Path(host_path).name + ".yjk", "columns": live_columns}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    if args.clusters_json:
        clusters_dict = json.loads(Path(args.clusters_json).read_text(encoding="utf-8-sig"))
    else:
        recs = load_from_json(live_json_path)
        res = classify_columns(recs, mode=args.mode, k_spec=args.k, k_max=args.k_max)
        clusters_dict = res.to_dict()
        (out_dir / "column_clusters.json").write_text(json.dumps(clusters_dict, ensure_ascii=False, indent=2), encoding="utf-8")
        export_dxf_sections(res, out_dir / "column_sections_draft.dxf")
        export_excel_schedule(res, out_dir / "column_schedule.xlsx")
        export_html_report(res, out_dir / "column_kmeans_report.html")
        export_overview_png(res, out_dir / "column_kmeans_overview.png")

    geo_code, color_code, input_schema = generate_interactive_cluster_cards_csharp(
        clusters_dict=clusters_dict,
        live_columns=live_columns,
        detail_scale=args.detail_scale,
    )
    geo_cs = out_dir / "present_column_clusters.cs"
    col_cs = out_dir / "present_column_colors.cs"
    geo_cs.write_text("// USINGS:\n" + SCRIPT_USINGS + "\n\n// INPUT SCHEMA:\n// " + json.dumps(input_schema, ensure_ascii=False) + "\n\n// CODE:\n" + geo_code, encoding="utf-8")
    col_cs.write_text("// USINGS:\n" + COLOR_USINGS + "\n\n// INPUT SCHEMA:\n// " + json.dumps(input_schema, ensure_ascii=False) + "\n\n// CODE:\n" + color_code, encoding="utf-8")

    if args.emit_only:
        print(json.dumps({"ok": True, "mode": "emit-only", "geo_cs": str(geo_cs.resolve()), "color_cs": str(col_cs.resolve())}, ensure_ascii=False, indent=2))
        print("STATUS: OK")
        return 0

    assert client is not None
    deploy_res = deploy_full_native_color_graph(
        client=client,
        geo_code=geo_code,
        color_code=color_code,
        input_schema=input_schema,
        cluster_count=len(clusters_dict["clusters"]),
        host_path=host_path,
        host_gen=host_gen,
        geo_card_name=args.card_name,
        color_card_name=args.color_card_name,
        target_geo_card=args.target_card or None,
        default_group=args.default_group,
    )
    deploy_res["geo_cs"] = str(geo_cs.resolve())
    deploy_res["color_cs"] = str(col_cs.resolve())
    print(json.dumps(deploy_res, ensure_ascii=False, indent=2))
    print("STATUS: OK" if deploy_res.get("ok") else "STATUS: FAILED")
    return 0 if deploy_res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
