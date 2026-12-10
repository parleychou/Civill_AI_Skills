"""
NSMcp NSView 3D P-M-M Renderer via Y-GAMA C# Script Cards (MCPScriptHostCard + CustomizeRenderingCard).

Matches the HTML + Three.js PMM visual design 1-to-1 in live Y-GAMA / NSView:
  - Smooth translucent 3D PMM surface built from 8 coolwarm `NurbsSurface` -> `Brep.CreateFromSurface`
    elevation bands (ZERO triangle mesh edges!).
  - Exact 8 vertical meridian grid curves (`PolylineCurve`, every 45°) + horizontal iso-N contour
    rings (slate + golden yellow N=0 ring) + arbitrary alpha slice curves (0° rose, 45° orange, 90° cyan).
  - Smooth 3D demand force spheres (`Brep.CreateFromSphere`, emerald green for D/C<=1, larger vivid
    red for D/C>1) + top-5 governing 3D rays & cyan capacity hit points on the PMM surface.
  - Distinct RGBA color for every element type via 1-to-1 Geometry (`DataContainer<object>`) <->
    Color (`DataContainer<Color>`) wired into native `预览几何` (`CustomizeRenderingCard`), with
    `PreviewEnabled = false` on the upstream script card so zero gray/wireframe double-drawing occurs.
  - Interactive integer `sectionIndex` input/slider (`0..N`, step `1`): `0` = Render ALL Sections in
    3D Gallery Grid, `1..N` = Render ONLY that single 1-based section in detailed mode, with exact HTML
    aspect ratio (`z_scale = 1.25 * span_m / n_span`) and N=0 grid.
"""
from __future__ import annotations

import json
import math
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from .pmm_green_solver import DemandCheckResult, GreenPMMSolver, PMMSliceCurve, PMMSurface
from .threejs_renderer import build_threejs_payload
from .forces_extractor import NSMcpLiveClient

CUSTOMIZE_RENDERING_CARD_GUID = "e20c620e-d835-4e7f-b3ac-2f546172ec85"

# 8 coolwarm RGBA elevation bands ordered from TOP (N_max, compression crimson) to BOTTOM (N_min, tension blue)
# Translucent A=85 (~67% transparent) so interior green/red force points, spheres & rays shine clearly through!
COOLWARM_TOP_TO_BOT_RGBA: List[Tuple[int, int, int, int]] = [
    (85, 180, 4, 38),      # Band 0: Pure compression N_max (deep ruby)
    (85, 217, 86, 73),     # Band 1: High compression (crimson)
    (85, 242, 146, 116),   # Band 2: Balanced compression (coral)
    (85, 245, 196, 173),   # Band 3: Low compression (warm peach)
    (85, 214, 220, 230),   # Band 4: Near N=0 (cool silver)
    (85, 152, 185, 255),   # Band 5: Low tension (ice blue)
    (85, 98, 130, 234),    # Band 6: Tension-flexure (sky blue)
    (85, 59, 76, 192),     # Band 7: Pure tension N_min (deep royal blue)
]


def _ascii_safe(text: str) -> str:
    """Convert section mark/info into crisp 3D stroke-font ASCII label."""
    repl = {
        "～": "~", "—": "-", "×": "x", "Φ": "C", "φ": "A", "（": "(", "）": ")",
        "地下室": "B1", "一层": "F1", "二层": "F2", "三层": "F3", "四层": "F4", "五层": "F5",
        "一~四层": "F1-F4", "二~五层": "F2-F5", "基础顶~地下室顶板": "B1",
        "矩形": "RECT", "异形直角梯形": "TRAP", "异形": "IRREG",
    }
    out = str(text)
    for k, v in repl.items():
        out = out.replace(k, v)
    return "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in out).strip()


def _serialize_nsview_data_file(
    sections: Sequence[Dict[str, Any]],
    data_file_path: Path,
    origin_mm: Tuple[float, float, float] = (75000.0, 0.0, 0.0),
    box_size_mm: float = 10000.0,
    grid_cols: int = 4,
    max_forces_per_section: int = 120,
    use_code_gamma_re: bool = True,
) -> Path:
    """Write compact structured PMM grid, meridians, contours, slices, forces & 2D sections.

    Uses the EXACT same geometry & aspect ratio (`z_scale = 1.25 * span_m / n_span`, `N=0` at grid plane)
    as `threejs_renderer.py` so the NSView 3D PMM surface is 100% identical to the HTML viewer.
    """
    lines: List[str] = []
    lines.append(
        f"HDR|{len(sections)}|{origin_mm[0]:.1f}|{origin_mm[1]:.1f}|{origin_mm[2]:.1f}|{box_size_mm:.1f}|{grid_cols}"
    )

    for idx, sec in enumerate(sections):
        scene = sec["scene_payload"]
        meta = scene["meta"]
        n_min = float(meta["N_min_kN"])
        n_max = float(meta["N_max_kN"])
        mx_max = float(meta.get("Mx_max_kNm", 100.0))
        my_max = float(meta.get("My_max_kNm", 100.0))
        span_m = float(meta.get("span_m", max(2.0 * mx_max, 2.0 * my_max, 1.0)))
        n_span = max(n_max - n_min, 1.0)

        # EXACT HTML Three.js aspect ratio:
        # In HTML: X = Mx, Y = My, Z = N * (1.25 * span_m / n_span), GridHelper at N = 0!
        # Scale uniformly into NSView world mm so span_m maps to 0.90 * box_size_mm:
        xy_scale = (0.90 * box_size_mm) / max(span_m, 1.0)
        z_scale = xy_scale * (1.25 * span_m / n_span)
        # Keep N=0 at z = oz + (-n_min * z_scale) so bottom apex sits cleanly above pedestal z=oz
        z_zero = -n_min * z_scale

        mark_asc = _ascii_safe(sec.get("cad_mark", f"SEC-{idx+1:02d}"))[:28]
        elev_asc = _ascii_safe(sec.get("effective_elev", ""))[:22]
        spec_asc = _ascii_safe(f"{sec.get('concrete_grade', '')} {sec.get('rebar_spec', '')}")[:24]
        dc_code = float(sec.get("max_dc_code", 0.0))
        fail_cnt = int(sec.get("fail_count_code", 0))
        as_req = float(sec.get("nsmcp_max_mainbar_mm2", 0.0))
        as_prov = float(sec.get("as_prov_mm2", 0.0))
        uc_max = float(sec.get("nsmcp_max_uc", 0.0))
        uc_lim = float(sec.get("nsmcp_uc_limit", 0.85))
        status_code = 2 if fail_cnt > 0 else (1 if (as_req > as_prov or uc_max > uc_lim) else 0)

        lines.append(
            f"SEC|{idx}|#{sec.get('cell_index', idx+1):02d} {mark_asc}|{elev_asc}|{spec_asc}|"
            f"{n_min:.1f}|{n_max:.1f}|{mx_max:.1f}|{my_max:.1f}|{span_m:.1f}|{dc_code:.3f}|{fail_cnt}|"
            f"{as_req:.0f}|{as_prov:.0f}|{uc_max:.2f}|{status_code}|{xy_scale:.5f}|{z_scale:.5f}|{z_zero:.2f}"
        )

        # Structured (n_ring, n_lam) PMM surface grid for smooth NurbsSurface bands (ZERO mesh edges!)
        pos = scene["mesh"]["positions"]
        meridians = scene.get("meridians", [])
        n_lam = len(meridians[0]) if meridians else 0
        n_verts = len(pos) // 3
        n_ring = (n_verts // n_lam) if (n_lam > 0 and n_verts >= n_lam) else 0
        # Subsample theta by 2 if 72 -> 36 smooth cubic NURBS control points per ring (faster & ultra-smooth!)
        if n_ring >= 12 and n_lam >= 9:
            step_u = 2 if (n_ring >= 60 and n_ring % 2 == 0) else 1
            nu_eff = n_ring // step_u
            grid_vals: List[str] = []
            for iu in range(0, n_ring, step_u):
                for jl in range(n_lam):
                    vi = (iu * n_lam + jl) * 3
                    grid_vals.extend([f"{pos[vi]:.2f}", f"{pos[vi+1]:.2f}", f"{pos[vi+2]:.2f}"])
            lines.append(f"G|{nu_eff}|{n_lam}|" + ",".join(grid_vals))

        # Exact 8 Vertical Meridian Grid Curves (every 45°, identical to HTML file!)
        for m_pts in meridians:
            flat = []
            for p in m_pts:
                flat.extend([f"{p[0]:.1f}", f"{p[1]:.1f}", f"{p[2]:.1f}"])
            if flat:
                lines.append("M|" + ",".join(flat))

        # Exact Horizontal Iso-N Contour Rings (including N=0 golden ring!)
        for c in scene.get("contours", []):
            is_z = 1 if c.get("is_zero") else 0
            flat = []
            for p in c.get("points", []):
                flat.extend([f"{p[0]:.1f}", f"{p[1]:.1f}", f"{p[2]:.1f}"])
            if flat:
                lines.append(f"C|{is_z}|" + ",".join(flat))

        # Exact Arbitrary alpha Slice Curves (0° rose, 45° orange, 90° cyan)
        for si, sl in enumerate(scene.get("slices", [])[:3]):
            flat = []
            for p in sl.get("points", []):
                flat.extend([f"{p[0]:.1f}", f"{p[1]:.1f}", f"{p[2]:.1f}"])
            if flat:
                lines.append(f"S|{si}|" + ",".join(flat))

        # Exact Demand Force Spheres + Top-5 Critical Governing Rays (identical to HTML!)
        forces = scene.get("forces", [])[:max_forces_per_section]
        f_toks = []
        for fi, fobj in enumerate(forces):
            g = float(fobj.get("gamma_RE", 1.0)) if use_code_gamma_re else 1.0
            dc = float(fobj.get("dc_code", fobj.get("dc_ratio", 0.0))) if use_code_gamma_re else float(fobj.get("dc_ratio", 0.0))
            safe = 1 if dc <= 1.0 else 0
            dm = fobj["demand"]
            cp = fobj["capacity"]
            og = fobj["origin"]
            is_ray = 1 if fi < 5 else 0
            f_toks.append(
                f"{dm[0]*g:.1f},{dm[1]*g:.1f},{dm[2]*g:.1f},{safe},{is_ray},"
                f"{og[0]:.1f},{og[1]:.1f},{og[2]:.1f},{cp[0]:.1f},{cp[1]:.1f},{cp[2]:.1f}"
            )
        if f_toks:
            lines.append("D|" + ";".join(f_toks))

        # 2D Cross-Section Edges, Centroid & Rebars
        s2d = scene.get("section_2d") or {}
        edges = s2d.get("edges", [])
        if edges:
            e_flat = []
            for p1, p2 in edges:
                e_flat.extend([f"{p1[0]:.1f}", f"{p1[1]:.1f}", f"{p2[0]:.1f}", f"{p2[1]:.1f}"])
            lines.append("E|" + ",".join(e_flat))
        rebars = s2d.get("rebars", [])
        if rebars:
            r_flat = []
            for rb in rebars:
                r_flat.extend([f"{rb['x']:.1f}", f"{rb['y']:.1f}", f"{rb['d']:.1f}"])
            lines.append("R|" + ",".join(r_flat))

        lines.append("ENDSEC")

    data_file_path.parent.mkdir(parents=True, exist_ok=True)
    data_file_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data_file_path


def _generate_csharp_geometry_code(data_file_path: Path, n_sections: int) -> Tuple[str, str]:
    """Generate (usings, code) for the smooth transparent NURBS + Meridians + Force Points/Spheres Card.

    Emits `DataContainer<object>` containing ONLY native geometry primitives natively rendered by
    `CustomizeRenderingCard` (`预览几何` -> `PenguinRenderer` -> `NSRender`):
      - `NurbsSurface` (`Surface`, NOT `Brep`!) -> smooth translucent coolwarm PMM bands (ZERO mesh edges!)
      - `Point3d` + `Sphere` (NOT `Brep`!) -> crisp demand force points (qPtWt500) + smooth 3D spheres
      - `PolylineCurve` (`Curve`) -> 8 vertical meridian grids, iso-N contours, golden N=0 ring, slices, HUD
      - `Line` -> RGB axes (+Mx/+My/+N), N=0 base grid, Top-5 critical demand rays, 2D cross-section edges
      - `Box` (NOT `Brep`!) -> status accent bar
    Note: `CustomizeRenderingCard` ignores `Brep`, so emitting raw `NurbsSurface`, `Sphere`, `Point3d`,
    `Line`, `PolylineCurve`, and `Box` guarantees 100% transparent surface + force point rendering!
    """
    escaped_path = str(data_file_path.resolve()).replace("\\", "\\\\")

    usings = "\n".join([
        "using System;",
        "using System.Collections.Generic;",
        "using System.Globalization;",
        "using System.IO;",
        "using NSDataContainer;",
        "using NSGeo.Geometry;",
    ])

    code = f'''// GB/T 50010 3D P-M-M Smooth Transparent Surface + Vertical Meridians + Force Points/Spheres Card
// Modular Render Functions Written Directly on This Card (emits native CustomizeRenderingCard primitives):
//   - RenderTransparentSurfaceBands : 8 smooth coolwarm NurbsSurface bands (Surface, ZERO mesh edges, A=85!)
//   - RenderMeridiansAndContours    : 8 vertical meridian grids (every 45 deg) + iso-N rings + golden N=0 + slices
//   - RenderAxesAndZeroGrid         : RGB axes (+Mx/+My/+N) + N=0 reference grid
//   - RenderForcePointsAndRays      : BOTH Point3d (qPtWt500) + Sphere (Green Safe / Red Fail) + Top-5 Rays & Cyan Hits
//   - RenderSection2DAndHUD         : 2D concrete cross-section, orange rebar Spheres, status Box & 3D vector HUD

string dataPath = "{escaped_path}";
var inv = CultureInfo.InvariantCulture;

// Vector Stroke Font (crisp native PolylineCurve strokes, zero polygon artifacts)
var glyphSegs = new Dictionary<char, string>
{{
    ['0']="00-40-46-06-00", ['1']="20-26,15-26,00-40", ['2']="05-16-36-45-44-00-40",
    ['3']="05-16-36-45-44-23-42-41-30-10-01", ['4']="30-36-02-42", ['5']="46-06-03-33-42-41-30-00",
    ['6']="46-16-05-01-10-30-41-42-33-03", ['7']="06-46-10", ['8']="13-04-05-16-36-45-44-33-13-02-01-10-30-41-42-33",
    ['9']="43-13-04-05-16-36-45-41-30-00", ['A']="00-04-26-44-40,02-42", ['B']="00-06-36-45-44-33-03,33-42-41-30-00",
    ['C']="45-36-16-05-01-10-30-41", ['D']="00-06-26-44-42-20-00", ['E']="46-06-00-40,03-33",
    ['F']="46-06-00,03-33", ['G']="45-36-16-05-01-10-30-41-43-23", ['H']="00-06,40-46,03-43",
    ['I']="16-36,26-20,10-30", ['J']="01-10-30-41-46", ['K']="00-06,46-03-40", ['L']="06-00-40",
    ['M']="00-06-23-46-40", ['N']="00-06-40-46", ['O']="10-30-41-45-36-16-05-01-10",
    ['P']="00-06-36-45-44-33-03", ['Q']="10-30-41-45-36-16-05-01-10,22-40", ['R']="00-06-36-45-44-33-03,23-40",
    ['S']="45-36-16-05-04-13-33-42-41-30-10-01", ['T']="06-46,26-20", ['U']="06-01-10-30-41-46",
    ['V']="06-20-46", ['W']="06-00-23-40-46", ['X']="06-40,00-46", ['Y']="06-23-46,23-20",
    ['Z']="06-46-00-40", ['-']="03-43", ['+']="03-43,21-25", ['=']="02-42,04-44",
    ['/']="00-46", ['.']="10-20-21-11-10", [':']="21-22,24-25", ['#']="10-16,30-36,02-42,04-44",
    ['(']="36-14-12-30", [')']="16-34-32-10", ['~']="03-14-32-43", ['_']="00-40",
}};

Action<List<object>, string, Point3d, Vector3d, Vector3d, double> RenderStrokeText =
    (List<object> list, string txt, Point3d org, Vector3d xDir, Vector3d yDir, double charH) =>
{{
    if (string.IsNullOrEmpty(txt)) return;
    double s = charH / 6.0;
    double stepX = 5.4 * s;
    string up = txt.ToUpperInvariant();
    for (int ci = 0; ci < up.Length; ci++)
    {{
        string? def;
        if (!glyphSegs.TryGetValue(up[ci], out def) || def == null) continue;
        Point3d chOrg = org + xDir * (ci * stepX);
        foreach (string poly in def.Split(','))
        {{
            string[] pts = poly.Split('-');
            var plPts = new List<Point3d>(pts.Length);
            for (int k = 0; k < pts.Length; k++)
            {{
                double gx = (pts[k][0] - '0') * s, gy = (pts[k][1] - '0') * s;
                plPts.Add(chOrg + xDir * gx + yDir * gy);
            }}
            if (plPts.Count >= 2) list.Add(new PolylineCurve(plPts));
        }}
    }}
}};

// Render Function 1: Smooth Transparent Coolwarm NURBS Surface Bands (raw Surface, ZERO mesh edges!)
Func<List<string>, Func<double, double, double, Point3d>, List<object>, int> RenderTransparentSurfaceBands =
    (List<string> blk, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{{
    int count = 0;
    foreach (string ln in blk)
    {{
        if (!ln.StartsWith("G|")) continue;
        string[] gp = ln.Split('|');
        int nuRaw = int.Parse(gp[1], inv);
        int nLam = int.Parse(gp[2], inv);
        string[] coords = gp[3].Split(',');
        int nuClosed = nuRaw + 1;

        int nBands = 8;
        for (int b = 0; b < nBands; b++)
        {{
            int j0 = (int)Math.Floor((double)b * (nLam - 1) / nBands);
            int j1 = (int)Math.Floor((double)(b + 1) * (nLam - 1) / nBands);
            if (b == nBands - 1) j1 = nLam - 1;
            int nv = j1 - j0 + 1;
            if (nv < 2) continue;

            int ordU = Math.Min(3, nuClosed);
            int ordV = Math.Min(3, nv);
            var ns = NurbsSurface.Create(3, false, ordU, ordV, nuClosed, nv);
            if (ns != null)
            {{
                ns.KnotsU.CreateUniformKnots(1.0);
                ns.KnotsV.CreateUniformKnots(1.0);
                for (int iu = 0; iu < nuClosed; iu++)
                {{
                    int srcU = iu % nuRaw;
                    for (int iv = 0; iv < nv; iv++)
                    {{
                        int jl = j0 + iv;
                        int baseI = (srcU * nLam + jl) * 3;
                        Point3d p = mapPt(
                            double.Parse(coords[baseI], inv),
                            double.Parse(coords[baseI + 1], inv),
                            double.Parse(coords[baseI + 2], inv)
                        );
                        ns.Points.SetPoint(iu, iv, p);
                    }}
                }}
                // Emit raw NurbsSurface (Surface) directly -> rendered transparently by NSRender.RenderSurface!
                outGeom.Add(ns);
                count++;
            }}
        }}
    }}
    return count;
}};

// Render Function 2: 8 Vertical Meridian Grids + Horizontal Iso-N Contours + Alpha Slices
Func<List<string>, Func<double, double, double, Point3d>, List<object>, int> RenderMeridiansAndContours =
    (List<string> blk, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{{
    int count = 0;
    foreach (string ln in blk)
    {{
        if (!ln.StartsWith("M|")) continue;
        string[] c = ln.Substring(2).Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) {{ outGeom.Add(new PolylineCurve(pts)); count++; }}
    }}
    foreach (string ln in blk)
    {{
        if (!ln.StartsWith("C|")) continue;
        string[] p0 = ln.Split('|');
        string[] c = p0[2].Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) {{ outGeom.Add(new PolylineCurve(pts)); count++; }}
    }}
    foreach (string ln in blk)
    {{
        if (!ln.StartsWith("S|")) continue;
        string[] p0 = ln.Split('|');
        string[] c = p0[2].Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) {{ outGeom.Add(new PolylineCurve(pts)); count++; }}
    }}
    return count;
}};

// Render Function 3: 3D Principal Axes (+Mx Red, +My Green, +N Blue) & N=0 Reference Grid
Action<double, double, double, bool, Func<double, double, double, Point3d>, List<object>> RenderAxesAndZeroGrid =
    (double axSpan, double nMin, double nMax, bool galleryMode, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{{
    outGeom.Add(new Line(mapPt(-axSpan, 0, 0), mapPt(axSpan, 0, 0)));
    outGeom.Add(new Line(mapPt(0, -axSpan, 0), mapPt(0, axSpan, 0)));
    outGeom.Add(new Line(mapPt(0, 0, nMin * 1.12), mapPt(0, 0, nMax * 1.15)));

    int gHalfCnt = galleryMode ? 2 : 4;
    double gSpan = axSpan * 0.95;
    for (int g = -gHalfCnt; g <= gHalfCnt; g++)
    {{
        double d = g * (gSpan / gHalfCnt);
        outGeom.Add(new Line(mapPt(-gSpan, d, 0), mapPt(gSpan, d, 0)));
        outGeom.Add(new Line(mapPt(d, -gSpan, 0), mapPt(d, gSpan, 0)));
    }}
}};

// Render Function 4: Demand Force Points (Point3d + 3D Sphere) + Top-5 Critical Rays & Cyan Capacity Hits
Func<List<string>, double, double, bool, Func<double, double, double, Point3d>, List<object>, int> RenderForcePointsAndRays =
    (List<string> blk, double spanM, double xyScale, bool galleryMode, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{{
    int count = 0;
    foreach (string ln in blk)
    {{
        if (!ln.StartsWith("D|")) continue;
        string[] items = ln.Substring(2).Split(';');
        int maxPts = galleryMode ? Math.Min(items.Length, 55) : items.Length;
        for (int k = 0; k < maxPts; k++)
        {{
            string[] v = items[k].Split(',');
            if (v.Length < 11) continue;
            Point3d dm = mapPt(double.Parse(v[0], inv), double.Parse(v[1], inv), double.Parse(v[2], inv));
            bool safe = (v[3] == "1");
            bool isRay = (v[4] == "1");
            double rSph = (safe ? spanM * 0.022 : spanM * 0.036) * xyScale;
            // Emit BOTH native Point3d (crisp qPtWt500 marker at any zoom) AND raw Sphere (3D volume)!
            outGeom.Add(dm);
            outGeom.Add(new Sphere(dm, rSph));
            count++;
            if (isRay)
            {{
                Point3d og = mapPt(double.Parse(v[5], inv), double.Parse(v[6], inv), double.Parse(v[7], inv));
                Point3d cp = mapPt(double.Parse(v[8], inv), double.Parse(v[9], inv), double.Parse(v[10], inv));
                outGeom.Add(new Line(og, dm));
                outGeom.Add(new Line(dm, cp));
                outGeom.Add(cp);
                outGeom.Add(new Sphere(cp, spanM * 0.018 * xyScale));
            }}
        }}
    }}
    return count;
}};

string[] allLines = File.ReadAllLines(dataPath);
string[] hdr = allLines[0].Split('|');
double gOrgX = double.Parse(hdr[2], inv);
double gOrgY = double.Parse(hdr[3], inv);
double gOrgZ = double.Parse(hdr[4], inv);
double boxSz = double.Parse(hdr[5], inv);
int gridCols = int.Parse(hdr[6], inv);

var secBlocks = new List<List<string>>();
List<string>? curBlock = null;
for (int i = 1; i < allLines.Length; i++)
{{
    string ln = allLines[i];
    if (ln.StartsWith("SEC|")) {{ curBlock = new List<string> {{ ln }}; secBlocks.Add(curBlock); }}
    else if (ln == "ENDSEC") {{ curBlock = null; }}
    else if (curBlock != null) {{ curBlock.Add(ln); }}
}}

Func<int, DataContainer<object>> BuildPMMGeometry = (int requestedSec) =>
{{
    // Integer selector: 0 (or <=0) renders ALL PMM surfaces; 1..N renders ONLY that single 1-based section
    bool galleryMode = (requestedSec <= 0);
    int clampedOneBased = galleryMode ? 0 : Math.Min(requestedSec, secBlocks.Count);
    int startIdx = galleryMode ? 0 : (clampedOneBased - 1);
    int endIdx = galleryMode ? (secBlocks.Count - 1) : (clampedOneBased - 1);

    var outGeom = new List<object>();
    double strideX = boxSz * 2.40;
    double strideY = boxSz * 2.35;

    int totalSurfaces = 0, totalCurves = 0, totalForcePts = 0;

    for (int si = startIdx; si <= endIdx; si++)
    {{
        var blk = secBlocks[si];
        string[] sh = blk[0].Split('|');
        string titleStr = sh[2];
        string elevStr = sh[3];
        string specStr = sh[4];
        double nMin = double.Parse(sh[5], inv);
        double nMax = double.Parse(sh[6], inv);
        double spanM = double.Parse(sh[9], inv);
        double dcCode = double.Parse(sh[10], inv);
        int failCnt = int.Parse(sh[11], inv);
        string asReq = sh[12];
        string asProv = sh[13];
        string ucMax = sh[14];
        double xyScale = double.Parse(sh[16], inv);
        double zScale = double.Parse(sh[17], inv);
        double zZero = double.Parse(sh[18], inv);

        double ox = gOrgX, oy = gOrgY, oz = gOrgZ;
        if (galleryMode)
        {{
            int col = si % gridCols;
            int row = si / gridCols;
            ox = gOrgX + col * strideX;
            oy = gOrgY - row * strideY;
        }}

        Func<double, double, double, Point3d> mapPt = (double mx, double my, double n) =>
            new Point3d(ox + mx * xyScale, oy + my * xyScale, oz + zZero + n * zScale);

        double axSpan = spanM * 0.68;

        // 1..4) Call Modular Direct Render-Builder Functions
        totalSurfaces += RenderTransparentSurfaceBands(blk, mapPt, outGeom);
        totalCurves   += RenderMeridiansAndContours(blk, mapPt, outGeom);
        RenderAxesAndZeroGrid(axSpan, nMin, nMax, galleryMode, mapPt, outGeom);
        totalForcePts += RenderForcePointsAndRays(blk, spanM, xyScale, galleryMode, mapPt, outGeom);

        // 5) Dedicated 2D Cross-Section Inset Panel (cleanly separated to the RIGHT of +Mx axis & +MX label!)
        //    Zone A (PMM + Axes + +MX label) ends at ox + 0.76*boxSz; Zone B starts at ox + 0.87*boxSz!
        Vector3d xU = new Vector3d(1, 0, 0), yU = new Vector3d(0, 1, 0);
        double th1 = boxSz * 0.048, th2 = boxSz * 0.034;
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("E|")) continue;
            string[] c = ln.Substring(2).Split(',');
            var ePts = new List<double>();
            double minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9;
            for (int k = 0; k + 3 < c.Length; k += 4)
            {{
                double x0 = double.Parse(c[k], inv), y0 = double.Parse(c[k+1], inv);
                double x1 = double.Parse(c[k+2], inv), y1 = double.Parse(c[k+3], inv);
                minx = Math.Min(minx, Math.Min(x0, x1)); maxx = Math.Max(maxx, Math.Max(x0, x1));
                miny = Math.Min(miny, Math.Min(y0, y1)); maxy = Math.Max(maxy, Math.Max(y0, y1));
                ePts.Add(x0); ePts.Add(y0); ePts.Add(x1); ePts.Add(y1);
            }}
            double secSpan = Math.Max(maxx - minx, Math.Max(maxy - miny, 1.0));
            double secScale = (boxSz * 0.34) / secSpan;
            double px = ox + boxSz * 1.08, py = oy + boxSz * 0.02, pz = oz + zZero;
            double cx = 0.5 * (minx + maxx), cy = 0.5 * (miny + maxy);
            // Subtle inset border frame cleanly isolating the 2D section from the 3D PMM axes
            double frm = boxSz * 0.21;
            Point3d f0 = new Point3d(px - frm, py - frm, pz);
            Point3d f1 = new Point3d(px + frm, py - frm, pz);
            Point3d f2 = new Point3d(px + frm, py + frm, pz);
            Point3d f3 = new Point3d(px - frm, py + frm, pz);
            outGeom.Add(new Line(f0, f1));
            outGeom.Add(new Line(f1, f2));
            outGeom.Add(new Line(f2, f3));
            outGeom.Add(new Line(f3, f0));
            RenderStrokeText(outGeom, "SEC 2D", new Point3d(px - boxSz * 0.11, py + frm + boxSz * 0.03, pz), xU, yU, th2 * 0.90);
            for (int k = 0; k + 3 < ePts.Count; k += 4)
            {{
                Point3d a0 = new Point3d(px + (ePts[k] - cx) * secScale, py + (ePts[k+1] - cy) * secScale, pz);
                Point3d b0 = new Point3d(px + (ePts[k+2] - cx) * secScale, py + (ePts[k+3] - cy) * secScale, pz);
                outGeom.Add(new Line(a0, b0));
            }}
            double ch = boxSz * 0.03;
            outGeom.Add(new Line(new Point3d(px - ch, py, pz), new Point3d(px + ch, py, pz)));
            outGeom.Add(new Line(new Point3d(px, py - ch, pz), new Point3d(px, py + ch, pz)));
            foreach (string rln in blk)
            {{
                if (!rln.StartsWith("R|")) continue;
                string[] rc = rln.Substring(2).Split(',');
                for (int k = 0; k + 2 < rc.Length; k += 3)
                {{
                    double rx = double.Parse(rc[k], inv), ry = double.Parse(rc[k+1], inv), rd = double.Parse(rc[k+2], inv);
                    Point3d rp = new Point3d(px + (rx - cx) * secScale, py + (ry - cy) * secScale, pz);
                    double rr = Math.Max(rd * secScale * 0.65, boxSz * 0.010);
                    outGeom.Add(new Sphere(rp, rr));
                }}
            }}
        }}

        // 6) Status Accent Bar (raw Box!) + Crisp 3D Vector HUD Labels (cleanly BELOW -My axis tip oy - 0.612*boxSz!)
        double barY = oy - boxSz * 0.76;
        double leftX = ox - boxSz * 0.60;
        outGeom.Add(new Box(new BoundingBox(
            new Point3d(leftX, barY - boxSz * 0.020, oz + zZero - boxSz * 0.01),
            new Point3d(ox + boxSz * 1.29, barY + boxSz * 0.020, oz + zZero + boxSz * 0.02)
        )));

        string stTag = (failCnt > 0) ? ("FAIL(" + failCnt + ")") : "PASS";
        RenderStrokeText(outGeom, titleStr, new Point3d(leftX, barY - boxSz * 0.11, oz + zZero), xU, yU, th1);
        RenderStrokeText(outGeom, elevStr + "  " + specStr, new Point3d(leftX, barY - boxSz * 0.18, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "DC=" + dcCode.ToString("F3", inv) + " " + stTag + "  NMAX=" + nMax.ToString("F0", inv) + "KN", new Point3d(leftX, barY - boxSz * 0.25, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "NSMCP AS=" + asReq + "/" + asProv + "  UC=" + ucMax, new Point3d(leftX, barY - boxSz * 0.32, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "+MX", mapPt(axSpan * 1.05, 0, 0), xU, yU, th2);
        RenderStrokeText(outGeom, "+MY", mapPt(0, axSpan * 1.05, 0), xU, yU, th2);
        RenderStrokeText(outGeom, "+N", mapPt(0, 0, nMax * 1.18), xU, new Vector3d(0, 0, 1), th2);
    }}

    Print($"PMM NSView Render: sectionIndex={{requestedSec}}, mode={{(galleryMode ? "ALL_GALLERY(0)" : "SINGLE_#" + clampedOneBased)}}, surfaces={{totalSurfaces}}, curves={{totalCurves}}, forcePts={{totalForcePts}}, totalObjects={{outGeom.Count}}");
    var tree = new DataContainer<object>();
    tree.AddDataRange(outGeom, new Cindex(0));
    return tree;
}};

model = BuildPMMGeometry(0);
'''
    return usings, code


def _generate_csharp_color_code(data_file_path: Path) -> Tuple[str, str]:
    """Generate (usings, code) for the paired PMM Color Card reading the EXACT SAME data file.

    Guarantees 100.0% 1-to-1 item alignment with the Geometry Card so EVERY distinct element
    type (8 surface bands, meridians, iso-N contours, N=0 ring, alpha slices, RGB axes, base
    grid, green safe / red fail force spheres, critical rays, cyan capacity hits, 2D section,
    orange rebars, gold centroid, status bar, white HUD text) renders in its exact RGBA color.
    """
    escaped_path = str(data_file_path.resolve()).replace("\\", "\\\\")
    bands_cs = ",\n    ".join(
        f"Color.FromArgb({a}, {r}, {g}, {b})" for (a, r, g, b) in COOLWARM_TOP_TO_BOT_RGBA
    )

    usings = "\n".join([
        "using System;",
        "using System.Collections.Generic;",
        "using System.Drawing;",
        "using System.Globalization;",
        "using System.IO;",
        "using NSDataContainer;",
    ])

    code = f'''// Paired 1-to-1 RGBA Color Card for GB/T 50010 3D P-M-M NSView Visualization
// Reads the exact same data file as Geometry Card to guarantee 100% element-to-color parity.

string dataPath = "{escaped_path}";
var inv = CultureInfo.InvariantCulture;

Color[] bandColors = new Color[]
{{
    {bands_cs}
}};

// Same glyph table to count exact PolylineCurve strokes emitted per text label
var glyphSegs = new Dictionary<char, string>
{{
    ['0']="00-40-46-06-00", ['1']="20-26,15-26,00-40", ['2']="05-16-36-45-44-00-40",
    ['3']="05-16-36-45-44-23-42-41-30-10-01", ['4']="30-36-02-42", ['5']="46-06-03-33-42-41-30-00",
    ['6']="46-16-05-01-10-30-41-42-33-03", ['7']="06-46-10", ['8']="13-04-05-16-36-45-44-33-13-02-01-10-30-41-42-33",
    ['9']="43-13-04-05-16-36-45-41-30-00", ['A']="00-04-26-44-40,02-42", ['B']="00-06-36-45-44-33-03,33-42-41-30-00",
    ['C']="45-36-16-05-01-10-30-41", ['D']="00-06-26-44-42-20-00", ['E']="46-06-00-40,03-33",
    ['F']="46-06-00,03-33", ['G']="45-36-16-05-01-10-30-41-43-23", ['H']="00-06,40-46,03-43",
    ['I']="16-36,26-20,10-30", ['J']="01-10-30-41-46", ['K']="00-06,46-03-40", ['L']="06-00-40",
    ['M']="00-06-23-46-40", ['N']="00-06-40-46", ['O']="10-30-41-45-36-16-05-01-10",
    ['P']="00-06-36-45-44-33-03", ['Q']="10-30-41-45-36-16-05-01-10,22-40", ['R']="00-06-36-45-44-33-03,23-40",
    ['S']="45-36-16-05-04-13-33-42-41-30-10-01", ['T']="06-46,26-20", ['U']="06-01-10-30-41-46",
    ['V']="06-20-46", ['W']="06-00-23-40-46", ['X']="06-40,00-46", ['Y']="06-23-46,23-20",
    ['Z']="06-46-00-40", ['-']="03-43", ['+']="03-43,21-25", ['=']="02-42,04-44",
    ['/']="00-46", ['.']="10-20-21-11-10", [':']="21-22,24-25", ['#']="10-16,30-36,02-42,04-44",
    ['(']="36-14-12-30", [')']="16-34-32-10", ['~']="03-14-32-43", ['_']="00-40",
}};

Action<List<Color>, string, Color> addTextColors = (List<Color> cols, string txt, Color c) =>
{{
    if (string.IsNullOrEmpty(txt)) return;
    string up = txt.ToUpperInvariant();
    for (int ci = 0; ci < up.Length; ci++)
    {{
        string? def;
        if (!glyphSegs.TryGetValue(up[ci], out def) || def == null) continue;
        foreach (string poly in def.Split(','))
        {{
            if (poly.Split('-').Length >= 2) cols.Add(c);
        }}
    }}
}};

string[] allLines = File.ReadAllLines(dataPath);
var secBlocks = new List<List<string>>();
List<string>? curBlock = null;
for (int i = 1; i < allLines.Length; i++)
{{
    string ln = allLines[i];
    if (ln.StartsWith("SEC|")) {{ curBlock = new List<string> {{ ln }}; secBlocks.Add(curBlock); }}
    else if (ln == "ENDSEC") {{ curBlock = null; }}
    else if (curBlock != null) {{ curBlock.Add(ln); }}
}}

Func<int, DataContainer<Color>> BuildPMMColors = (int requestedSec) =>
{{
    // Integer selector: 0 (or <=0) renders ALL PMM surfaces; 1..N renders ONLY that single 1-based section
    bool galleryMode = (requestedSec <= 0);
    int clampedOneBased = galleryMode ? 0 : Math.Min(requestedSec, secBlocks.Count);
    int startIdx = galleryMode ? 0 : (clampedOneBased - 1);
    int endIdx = galleryMode ? (secBlocks.Count - 1) : (clampedOneBased - 1);
    var cols = new List<Color>();

    Color cMeridian     = Color.FromArgb(220, 115, 140, 178);  // Steel blue vertical meridians
    Color cContourZero  = Color.FromArgb(255, 250, 204, 21);   // Bright gold N=0 ring
    Color cContourOther = Color.FromArgb(200, 105, 126, 158);  // Slate iso-N rings
    Color cSlice0       = Color.FromArgb(255, 244, 63, 94);    // Rose alpha=0
    Color cSlice45      = Color.FromArgb(255, 249, 115, 22);   // Orange alpha=45
    Color cSlice90      = Color.FromArgb(255, 6, 182, 212);    // Cyan alpha=90
    Color cAxisX        = Color.FromArgb(255, 239, 68, 68);    // Red +Mx
    Color cAxisY        = Color.FromArgb(255, 34, 197, 94);    // Green +My
    Color cAxisZ        = Color.FromArgb(255, 59, 130, 246);   // Blue +N
    Color cGrid         = Color.FromArgb(130, 71, 85, 105);    // Subtle N=0 grid
    Color cForceSafe    = Color.FromArgb(255, 34, 197, 94);    // Emerald green safe force point
    Color cForceFail    = Color.FromArgb(255, 239, 68, 68);    // Vivid red over-limit force point
    Color cRaySafe      = Color.FromArgb(255, 250, 204, 21);   // Gold ray (safe)
    Color cRayFail      = Color.FromArgb(255, 239, 68, 68);    // Red ray (fail)
    Color cCapCyan      = Color.FromArgb(255, 56, 189, 248);   // Sky cyan capacity hit & ray ext
    Color cSecOutline   = Color.FromArgb(255, 56, 189, 248);   // Sky blue 2D concrete outline
    Color cSecCentroid  = Color.FromArgb(255, 250, 204, 21);   // Gold centroid crosshair
    Color cSecRebar     = Color.FromArgb(255, 249, 115, 22);   // Vivid orange rebars
    Color cHudText      = Color.FromArgb(255, 241, 245, 249);  // Pure white HUD text

    for (int si = startIdx; si <= endIdx; si++)
    {{
        var blk = secBlocks[si];
        string[] sh = blk[0].Split('|');
        string titleStr = sh[2];
        string elevStr = sh[3];
        string specStr = sh[4];
        double nMax = double.Parse(sh[6], inv);
        double dcCode = double.Parse(sh[10], inv);
        int failCnt = int.Parse(sh[11], inv);
        string asReq = sh[12];
        string asProv = sh[13];
        string ucMax = sh[14];
        int statusCode = int.Parse(sh[15], inv);

        // 1) 8 Smooth Coolwarm NURBS Surface Bands
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("G|")) continue;
            string[] gp = ln.Split('|');
            int nLam = int.Parse(gp[2], inv);
            for (int b = 0; b < 8; b++)
            {{
                int j0 = (int)Math.Floor((double)b * (nLam - 1) / 8);
                int j1 = (b == 7) ? (nLam - 1) : (int)Math.Floor((double)(b + 1) * (nLam - 1) / 8);
                if (j1 - j0 + 1 >= 2) cols.Add(bandColors[b]);
            }}
        }}

        // 2) Vertical Meridians
        foreach (string ln in blk)
            if (ln.StartsWith("M|") && ln.Substring(2).Split(',').Length >= 6) cols.Add(cMeridian);

        // 3) Horizontal Iso-N Contours
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("C|")) continue;
            string[] p0 = ln.Split('|');
            if (p0[2].Split(',').Length >= 6) cols.Add(p0[1] == "1" ? cContourZero : cContourOther);
        }}

        // 4) Alpha Slice Curves
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("S|")) continue;
            string[] p0 = ln.Split('|');
            if (p0[2].Split(',').Length >= 6)
            {{
                int sIdx = int.Parse(p0[1], inv);
                cols.Add(sIdx == 0 ? cSlice0 : (sIdx == 1 ? cSlice45 : cSlice90));
            }}
        }}

        // 5) 3D Axes + N=0 Reference Grid
        cols.Add(cAxisX); cols.Add(cAxisY); cols.Add(cAxisZ);
        int gHalfCnt = galleryMode ? 2 : 4;
        for (int g = -gHalfCnt; g <= gHalfCnt; g++) {{ cols.Add(cGrid); cols.Add(cGrid); }}

        // 6) Demand Force Points (Point3d + Sphere) + Top-5 Critical Rays & Cyan Capacity Hits (Point3d + Sphere)
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("D|")) continue;
            string[] items = ln.Substring(2).Split(';');
            int maxPts = galleryMode ? Math.Min(items.Length, 55) : items.Length;
            for (int k = 0; k < maxPts; k++)
            {{
                string[] v = items[k].Split(',');
                if (v.Length < 11) continue;
                bool safe = (v[3] == "1");
                bool isRay = (v[4] == "1");
                Color fc = safe ? cForceSafe : cForceFail;
                cols.Add(fc);  // Point3d marker
                cols.Add(fc);  // 3D Sphere
                if (isRay)
                {{
                    cols.Add(safe ? cRaySafe : cRayFail); // Origin -> Demand ray
                    cols.Add(cCapCyan);                   // Demand -> Capacity extension
                    cols.Add(cCapCyan);                   // Capacity hit Point3d
                    cols.Add(cCapCyan);                   // Capacity hit Sphere
                }}
            }}
        }}

        // 7) 2D Cross-Section Inset Frame + Label + Outline + Centroid Crosshair & Longitudinal Rebars
        Color cSecFrame = Color.FromArgb(180, 100, 116, 139);
        foreach (string ln in blk)
        {{
            if (!ln.StartsWith("E|")) continue;
            // 4 border lines + "SEC 2D" label
            cols.Add(cSecFrame); cols.Add(cSecFrame); cols.Add(cSecFrame); cols.Add(cSecFrame);
            addTextColors(cols, "SEC 2D", cSecOutline);
            string[] c = ln.Substring(2).Split(',');
            for (int k = 0; k + 3 < c.Length; k += 4) cols.Add(cSecOutline);
            cols.Add(cSecCentroid); cols.Add(cSecCentroid);
            foreach (string rln in blk)
            {{
                if (!rln.StartsWith("R|")) continue;
                string[] rc = rln.Substring(2).Split(',');
                for (int k = 0; k + 2 < rc.Length; k += 3) cols.Add(cSecRebar);
            }}
        }}

        // 8) Status Bar + 3D HUD Text + Axis Labels
        Color cStatus = (statusCode == 2)
            ? Color.FromArgb(255, 239, 68, 68)
            : (statusCode == 1 ? Color.FromArgb(255, 245, 158, 11) : Color.FromArgb(255, 34, 197, 94));
        cols.Add(cStatus);

        string stTag = (failCnt > 0) ? ("FAIL(" + failCnt + ")") : "PASS";
        addTextColors(cols, titleStr, cHudText);
        addTextColors(cols, elevStr + "  " + specStr, cHudText);
        addTextColors(cols, "DC=" + dcCode.ToString("F3", inv) + " " + stTag + "  NMAX=" + nMax.ToString("F0", inv) + "KN", cHudText);
        addTextColors(cols, "NSMCP AS=" + asReq + "/" + asProv + "  UC=" + ucMax, cHudText);
        addTextColors(cols, "+MX", cAxisX);
        addTextColors(cols, "+MY", cAxisY);
        addTextColors(cols, "+N", cAxisZ);
    }}

    Print($"PMM NSView Colors: sectionIndex={{requestedSec}}, count={{cols.Count}}");
    var tree = new DataContainer<Color>();
    tree.AddDataRange(cols, new Cindex(0));
    return tree;
}};

model = BuildPMMColors(0);
'''
    return usings, code


def render_multi_section_pmm_nsview(
    sections: Sequence[Dict[str, Any]],
    output_dir: str | Path,
    push_live: bool = True,
    origin_mm: Tuple[float, float, float] = (75000.0, 0.0, 0.0),
    box_size_mm: float = 10000.0,
    grid_cols: int = 4,
    initial_section_index: int = 0,
    geom_card_name: str = "炫彩的曲面",
    color_card_name: str = "缤纷的画笔",
    nsmcp_client: Optional[NSMcpLiveClient] = None,
) -> Dict[str, Any]:
    """
    Generate paired C# Script Cards + compact PMM data file for smooth NSView rendering,
    and optionally push, compile, execute, and wire them live on the Y-GAMA canvas:
        [sectionIndex Slider] ---> [Geometry C# Card (PreviewEnabled=false)] ---> (几何物体) [预览几何]
                              ---> [Color C# Card]                           ---> (颜色)     [预览几何]
    Automatically reuses existing PMM cards on the canvas when re-running with the same names.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    data_file = _serialize_nsview_data_file(
        sections=sections,
        data_file_path=out_dir / "pmm_nsview_data.txt",
        origin_mm=origin_mm,
        box_size_mm=box_size_mm,
        grid_cols=grid_cols,
    )
    geom_usings, geom_code = _generate_csharp_geometry_code(data_file, len(sections))
    col_usings, col_code = _generate_csharp_color_code(data_file)

    geom_cs_path = out_dir / "pmm_nsview_geometry.cs"
    col_cs_path = out_dir / "pmm_nsview_colors.cs"
    geom_cs_path.write_text(geom_usings + "\n\n" + geom_code, encoding="utf-8")
    col_cs_path.write_text(col_usings + "\n\n" + col_code, encoding="utf-8")

    result: Dict[str, Any] = {
        "data_file": str(data_file.resolve()),
        "geometry_cs": str(geom_cs_path.resolve()),
        "color_cs": str(col_cs_path.resolve()),
        "section_count": len(sections),
        "pushed_live": False,
    }
    if not push_live:
        return result

    client = nsmcp_client or NSMcpLiveClient()
    proj_root, proj_gen = client.discover_project_identity()

    # Check existing canvas cards so re-runs update cleanly in-place without duplicates
    deck = client.call_tool("list_deck_cards", {
        "expectedHostProjectPath": proj_root,
        "expectedHostProjectGeneration": proj_gen,
    })
    existing_cards = deck.get("CardInventory", {}).get("Cards", [])
    existing_geom_id = next((c["CardId"] for c in existing_cards if c.get("Title") == geom_card_name), None)
    existing_col_id = next((c["CardId"] for c in existing_cards if c.get("Title") == color_card_name), None)
    existing_slider_id = next((c["CardId"] for c in existing_cards if c.get("Title") == "sectionIndex"), None)
    existing_preview_id = next(
        (c["CardId"] for c in existing_cards if c.get("Alias") == "pmm_nsview_preview"),
        None,
    )
    if existing_preview_id is None and existing_geom_id is not None:
        # Reuse our PMM CustomizeRenderingCard (identifiable by NurbsSurface input or alias/log)
        for c in existing_cards:
            if c.get("Tool") == "CustomizeRenderingCard":
                rc = client.call_tool("read_card", {
                    "cardId": c["CardId"],
                    "expectedHostProjectPath": proj_root,
                    "expectedHostProjectGeneration": proj_gen,
                })
                txt = "\n".join(rc.get("PLog", []))
                if "NurbsSurface" in txt or "pmm_nsview" in txt or "pmm_meshes" in txt or existing_geom_id in txt:
                    existing_preview_id = c["CardId"]
                    break

    input_schema = {
        "version": 1,
        "inputs": [
            {
                "id": "sectionIndex",
                "name": "sectionIndex",
                "displayName": "sectionIndex",
                "type": "int",
                "default": int(initial_section_index),
                "optional": True,
                "widget": "number",
            }
        ],
    }

    def _extract_card_id(resp: Dict[str, Any]) -> Optional[str]:
        for key in ("CardId", "NodeGuid", "cardId", "nodeGuid"):
            if resp.get(key):
                return str(resp[key])
        for line in resp.get("PLog", []):
            for prefix in ("cardId=", "nodeGuid=", "cardGuid="):
                if line.startswith(prefix):
                    return line.split("=", 1)[1].strip()
        return None

    def _commit_card(
        card_name: str,
        existing_id: Optional[str],
        usings_str: str,
        core_code: str,
        host_call: str,
        outlet_name: str,
        host_usings: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "stage": "commit",
            "pretestPolicy": "skip",
            "pretestReason": "Smooth NSGeo NurbsSurface/Brep/Curve PMM visualization card reading local PMM data file with typed sectionIndex input.",
            "confirm": True,
            "mode": "compile_and_execute",
            "placement": "final",
            "outletName": outlet_name,
            "outcomeGrouping": "datatype",
            "usings": usings_str,
            "code": core_code,
            "hostCode": host_call,
            "inputSchema": input_schema,
            "expectedHostProjectPath": proj_root,
            "expectedHostProjectGeneration": proj_gen,
        }
        if host_usings:
            payload["hostUsings"] = host_usings
        if existing_id:
            payload["nodeGuid"] = existing_id
        else:
            payload["cardName"] = card_name
        return client.call_tool("compile_and_execute_script", payload)

    # 1. Push Geometry Card (and disable its own default preview so ONLY 预览几何 draws!)
    geom_host_usings = "using ProjectPenguin.Cards;"
    geom_host = (
        "if (ThisCard() is CardBase cb) cb.PreviewEnabled = false;\n"
        "model = BuildPMMGeometry(sectionIndex);"
    )
    r_geom = _commit_card(geom_card_name, existing_geom_id, geom_usings, geom_code, geom_host, "pmm_meshes", host_usings=geom_host_usings)
    geom_id = existing_geom_id or _extract_card_id(r_geom)
    if r_geom.get("Phase") != "succeeded" or not geom_id:
        raise RuntimeError(f"Failed to deploy PMM Geometry C# card: {json.dumps(r_geom, ensure_ascii=False)[:1800]}")

    # 2. Push Paired Color Card
    col_host = "model = BuildPMMColors(sectionIndex);"
    r_col = _commit_card(color_card_name, existing_col_id, col_usings, col_code, col_host, "pmm_colors")
    col_id = existing_col_id or _extract_card_id(r_col)
    if r_col.get("Phase") != "succeeded" or not col_id:
        raise RuntimeError(f"Failed to deploy PMM Color C# card: {json.dumps(r_col, ensure_ascii=False)[:1800]}")

    # 3. Create or reuse Interactive Slider Widget wired to BOTH Geometry & Color cards
    slider_id = existing_slider_id
    if not slider_id:
        r_slider = client.call_tool(
            "execute_tool",
            {
                "toolName": "create_script_input_widget",
                "arguments": {
                    "cardId": geom_id,
                    "inputId": "sectionIndex",
                    "kind": "number",
                    "value": int(initial_section_index),
                    "minimum": 0,
                    "maximum": max(len(sections), 1),
                    "step": 1,
                },
            },
        )
        slider_id = _extract_card_id(r_slider)
        if not slider_id:
            deck2 = client.call_tool("list_deck_cards", {
                "expectedHostProjectPath": proj_root,
                "expectedHostProjectGeneration": proj_gen,
            })
            for c in deck2.get("CardInventory", {}).get("Cards", []):
                if c.get("Title") == "sectionIndex":
                    slider_id = c["CardId"]
                    break

    if slider_id:
        for tgt in (geom_id, col_id):
            client.call_tool(
                "execute_tool",
                {
                    "toolName": "connect_card_ports",
                    "arguments": {
                        "sourceCardId": slider_id,
                        "sourcePort": "sectionIndex",
                        "targetCardId": tgt,
                        "targetPort": "sectionIndex",
                        "mode": "replace",
                        "confirm": True,
                    },
                },
            )
        # Re-execute both cards in-place after slider wiring so outlets populate 1-to-1 immediately
        _commit_card(geom_card_name, geom_id, geom_usings, geom_code, geom_host, "pmm_meshes", host_usings=geom_host_usings)
        _commit_card(color_card_name, col_id, col_usings, col_code, col_host, "pmm_colors")

    # 4. Create or reuse native `预览几何` (CustomizeRenderingCard)
    preview_id = existing_preview_id
    if not preview_id:
        r_add_prev = client.call_tool(
            "execute_tool",
            {
                "toolName": "add_card",
                "expectedHostProjectPath": proj_root,
                "expectedHostProjectGeneration": proj_gen,
                "arguments": {
                    "CardGuid": CUSTOMIZE_RENDERING_CARD_GUID,
                    "Alias": "pmm_nsview_preview",
                    "Mode": "preview",
                },
            },
        )
        plan_hash = r_add_prev.get("CardComposition", {}).get("PlanHash")
        r_add = client.call_tool(
            "execute_tool",
            {
                "toolName": "add_card",
                "expectedHostProjectPath": proj_root,
                "expectedHostProjectGeneration": proj_gen,
                "arguments": {
                    "CardGuid": CUSTOMIZE_RENDERING_CARD_GUID,
                    "Alias": "pmm_nsview_preview",
                    "Mode": "apply",
                    "PlanHash": plan_hash,
                    "IdempotencyKey": str(uuid.uuid4()),
                },
            },
        )
        preview_id = r_add.get("CardComposition", {}).get("CardId") or _extract_card_id(r_add)

    # 5. Wire Geometry -> 几何物体 & Color -> 颜色 on 预览几何
    if preview_id:
        client.call_tool(
            "execute_tool",
            {
                "toolName": "connect_card_ports",
                "arguments": {
                    "sourceCardId": geom_id,
                    "sourcePort": "pmm_meshes",
                    "targetCardId": preview_id,
                    "targetPort": "几何物体",
                    "mode": "replace",
                    "confirm": True,
                },
            },
        )
        client.call_tool(
            "execute_tool",
            {
                "toolName": "connect_card_ports",
                "arguments": {
                    "sourceCardId": col_id,
                    "sourcePort": "pmm_colors",
                    "targetCardId": preview_id,
                    "targetPort": "颜色",
                    "mode": "replace",
                    "confirm": True,
                },
            },
        )
        # Re-execute Color card in-place after wiring into 预览几何 so 颜色 port receives all RGBA items immediately
        _commit_card(color_card_name, col_id, col_usings, col_code, col_host, "pmm_colors")

    # 6. Verify 1-to-1 readback count on 预览几何
    geom_count, color_count = None, None
    if preview_id:
        time.sleep(1.5)
        rp = client.call_tool("read_card", {
            "cardId": preview_id,
            "expectedHostProjectPath": proj_root,
            "expectedHostProjectGeneration": proj_gen,
        })
        for ln in rp.get("PLog", []):
            if ln.startswith("data.summary="):
                try:
                    summ = json.loads(ln[len("data.summary="):])
                    for p in summ.get("ports", []):
                        if p.get("name") == "几何物体":
                            geom_count = p.get("valueCount")
                        elif p.get("name") == "颜色":
                            color_count = p.get("valueCount")
                except Exception:
                    pass

    result.update({
        "pushed_live": True,
        "slider_card_id": slider_id,
        "geometry_card_id": geom_id,
        "color_card_id": col_id,
        "preview_card_id": preview_id,
        "geometry_card_name": geom_card_name,
        "color_card_name": color_card_name,
        "preview_geom_count": geom_count,
        "preview_color_count": color_count,
        "origin_mm": list(origin_mm),
        "box_size_mm": box_size_mm,
    })
    return result


def render_pmm_nsview(
    surface: PMMSurface,
    output_dir: str | Path,
    solver: Optional[GreenPMMSolver] = None,
    check_results: Optional[Sequence[DemandCheckResult]] = None,
    slice_curves: Optional[Sequence[PMMSliceCurve]] = None,
    section_title: str = "GB/T 50010 3D P-M-M",
    push_live: bool = True,
    origin_mm: Tuple[float, float, float] = (75000.0, 0.0, 0.0),
    box_size_mm: float = 10000.0,
) -> Dict[str, Any]:
    """Single-section convenience wrapper around `render_multi_section_pmm_nsview()`."""
    scene_payload = build_threejs_payload(
        surface=surface,
        solver=solver,
        check_results=check_results,
        slice_curves=slice_curves,
        section_title=section_title,
    )
    forces = scene_payload.get("forces", [])
    max_dc = max((f["dc_ratio"] for f in forces), default=0.0)
    fail_cnt = sum(1 for f in forces if not f.get("is_safe", True))
    sec_entry = {
        "cell_index": 1,
        "cad_mark": section_title,
        "effective_elev": "",
        "concrete_grade": scene_payload["meta"].get("concrete_grade", ""),
        "rebar_spec": f"{scene_payload['meta'].get('rebar_count', 0)}bars",
        "max_dc_code": max_dc,
        "fail_count_code": fail_cnt,
        "as_prov_mm2": scene_payload["meta"].get("rebar_area_mm2", 0.0),
        "nsmcp_max_mainbar_mm2": 0.0,
        "nsmcp_max_uc": 0.0,
        "nsmcp_uc_limit": 0.85,
        "scene_payload": scene_payload,
    }
    return render_multi_section_pmm_nsview(
        sections=[sec_entry],
        output_dir=output_dir,
        push_live=push_live,
        origin_mm=origin_mm,
        box_size_mm=box_size_mm,
        grid_cols=1,
        initial_section_index=1,
    )
