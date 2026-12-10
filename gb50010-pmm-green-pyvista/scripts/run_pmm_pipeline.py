"""
Unified CLI Pipeline:
  CAD (DXF / AutoCAD COM / JSON)
    -> Gmsh OCC + Green's Theorem 3D PMM Solver (GB/T 50010)
    -> Member Forces (y-gama-mcp / SAP2000 OAPI / ETABS OAPI / CSV / JSON)
    -> 3D Ray D/C Verification
    -> Interactive Three.js HTML and/or PyVista 3D Rendering
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.materials import GB50010Concrete, RebarGroup
from scripts.cad_extractor import extract_from_dxf, extract_from_autocad_com, save_section_config
from scripts.section_gmsh import build_section_from_config
from scripts.pmm_green_solver import GreenPMMSolver
from scripts.forces_extractor import (
    MemberForce,
    load_member_forces,
    extract_from_ygama_mcp_http,
    extract_from_ygama_mcp_stdio,
    extract_from_sap2000_oapi,
    extract_from_etabs_oapi,
)
from scripts.threejs_renderer import render_pmm_threejs_html
from scripts.pyvista_renderer import render_pmm_pyvista
from scripts.nsview_renderer import render_pmm_nsview


def load_concrete_and_rebars(cfg: Dict[str, Any]):
    c_cfg = cfg["concrete"]
    if "grade" in c_cfg and "fc" not in c_cfg:
        concrete = GB50010Concrete.from_grade(c_cfg["grade"])
    else:
        concrete = GB50010Concrete(
            fcu_k=float(c_cfg["fcu_k"]),
            fc=float(c_cfg["fc"]),
            grade=str(c_cfg.get("grade", "Custom")),
        )

    r_cfg = cfg["rebars"]
    coords = np.array(r_cfg["coords"], dtype=np.float64)
    if "diameters_mm" in r_cfg:
        diams = np.array(r_cfg["diameters_mm"], dtype=np.float64)
        rebars = RebarGroup.from_grade_and_diameters(
            coords_xy=coords,
            diameters_mm=diams,
            grade=str(r_cfg.get("grade", "HRB400")),
            eps_tu=float(r_cfg.get("eps_tu", 0.01)),
        )
    elif "diameter_mm" in r_cfg:
        diams = np.full(len(coords), float(r_cfg["diameter_mm"]), dtype=np.float64)
        rebars = RebarGroup.from_grade_and_diameters(
            coords_xy=coords,
            diameters_mm=diams,
            grade=str(r_cfg.get("grade", "HRB400")),
            eps_tu=float(r_cfg.get("eps_tu", 0.01)),
        )
    else:
        areas = np.array(r_cfg["areas_mm2"], dtype=np.float64)
        rebars = RebarGroup(
            coords_xy=coords,
            areas=areas,
            fy=float(r_cfg.get("fy", 360.0)),
            fy_prime=float(r_cfg.get("fy_prime", 360.0)),
            Es=float(r_cfg.get("Es", 2.0e5)),
            eps_tu=float(r_cfg.get("eps_tu", 0.01)),
            grade=str(r_cfg.get("grade", "Custom")),
        )
    return concrete, rebars


def export_check_report_csv(check_results, out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "CaseID", "MemberID", "Station", "Source",
            "N_kN", "Mx_kNm", "My_kNm",
            "Cap_N_kN", "Cap_Mx_kNm", "Cap_My_kNm",
            "DC_Ratio", "Status", "CheckMode",
        ])
        for r in check_results:
            writer.writerow([
                r.force.case_id,
                r.force.member_id,
                r.force.station,
                r.force.source,
                f"{r.force.N_kN:.2f}",
                f"{r.force.Mx_kNm:.2f}",
                f"{r.force.My_kNm:.2f}",
                f"{r.capacity_xyz[2]:.2f}",
                f"{r.capacity_xyz[0]:.2f}",
                f"{r.capacity_xyz[1]:.2f}",
                f"{r.dc_ratio:.4f}",
                r.status,
                r.mode,
            ])


def main() -> None:
    parser = argparse.ArgumentParser(
        description="GB/T 50010 Arbitrary RC Section 3D PMM Pipeline (CAD + MCP/CSI + Three.js/PyVista)"
    )
    # Section sources (mutually exclusive intent)
    sec_grp = parser.add_argument_group("Section & Rebar Source")
    sec_grp.add_argument("--section", default=None, help="Path to section JSON config.")
    sec_grp.add_argument("--cad-dxf", default=None, help="Proactively extract section & rebar from CAD DXF.")
    sec_grp.add_argument("--cad-autocad", action="store_true", help="Extract directly from live AutoCAD COM (Windows).")
    sec_grp.add_argument("--cad-unit-scale", type=float, default=1.0, help="CAD unit multiplier to mm (e.g. 1000 if m).")
    sec_grp.add_argument("--concrete-grade", default=None, help="Override concrete grade (e.g. C60).")
    sec_grp.add_argument("--rebar-grade", default=None, help="Override rebar grade (e.g. HRB400, HRB400E, HRB500E).")
    sec_grp.add_argument("--rebar-diameter", type=float, default=None, help="Override rebar diameter (mm).")
    sec_grp.add_argument(
        "--prefer-annotation-diameter",
        action="store_true",
        help="Prefer CAD text annotation bar diameter over drawn circle radius when circles are symbolic.",
    )

    # Force sources
    frc_grp = parser.add_argument_group("Member Internal Force Source")
    frc_grp.add_argument("--forces", default=None, help="Path to CSV/JSON member force file.")
    frc_grp.add_argument("--force-preset", default="generic", choices=["generic", "ygama_mcp", "yjk", "etabs", "sap2000"])
    frc_grp.add_argument("--ygama-mcp-json", default=None, help="Path to JSON payload returned by y-gama-mcp tool.")
    frc_grp.add_argument("--ygama-mcp-url", default=None, help="Active y-gama-mcp HTTP JSON-RPC endpoint URL.")
    frc_grp.add_argument("--ygama-mcp-cmd", default=None, help="Active y-gama-mcp stdio command.")
    frc_grp.add_argument("--ygama-mcp-tool", default="get_member_forces", help="y-gama-mcp tool name.")
    frc_grp.add_argument("--ygama-mcp-args", default="{}", help="Extra JSON args for y-gama-mcp tool.")
    frc_grp.add_argument("--sap2000-member", default=None, help="Extract forces live from SAP2000 OAPI for frame name.")
    frc_grp.add_argument("--etabs-member", default=None, help="Extract forces live from ETABS OAPI for member/pier.")
    frc_grp.add_argument("--etabs-type", default="frame", choices=["frame", "pier"])
    frc_grp.add_argument("--etabs-story", default=None, help="Optional story filter for ETABS pier.")
    frc_grp.add_argument("--member-id", default=None, help="Member ID filter / y-gama-mcp query member_id.")
    frc_grp.add_argument("--tension-positive", action="store_true", help="Force axial input sign as tension-positive.")
    frc_grp.add_argument("--swap-moments", action="store_true", help="Swap Mx and My when importing forces.")

    # Solver & Rendering
    sol_grp = parser.add_argument_group("Solver & Rendering")
    sol_grp.add_argument("--dc-mode", default="radial_3d", choices=["radial_3d", "constant_N"])
    sol_grp.add_argument("--n-theta", type=int, default=72)
    sol_grp.add_argument("--n-seg", type=int, default=14)
    sol_grp.add_argument("--gamma-re", type=float, default=None, help="Override seismic bearing adjustment factor gamma_RE (e.g. 0.75, 0.80).")
    sol_grp.add_argument("--axial-cap-factor", type=float, default=None, help="Override axial compression flat-cap factor (e.g. 0.80).")
    sol_grp.add_argument("--use-plastic-centroid", action="store_true", default=None, help="Use plastic centroid as moment origin.")
    sol_grp.add_argument("--slice-angle", type=float, action="append", default=[])
    sol_grp.add_argument(
        "--renderer",
        default="nsview",
        choices=["nsview", "html", "threejs", "pyvista", "nsview+html", "both", "all", "none"],
        help="Rendering backend: 'nsview' (Preferred when NSMcp is live), 'html'/'threejs' (browser Three.js), 'nsview+html', 'pyvista', 'both' (threejs+pyvista), or 'all'.",
    )
    sol_grp.add_argument("--output-dir", default="output_pmm")
    sol_grp.add_argument("--threejs-html", default=None, help="Output path for Three.js HTML viewer.")
    sol_grp.add_argument("--pyvista-screenshot", default=None, help="Output path for PyVista PNG screenshot.")
    sol_grp.add_argument("--pyvista-html", default=None, help="Output path for PyVista trame/HTML export.")
    sol_grp.add_argument("--export-vtp", default=None, help="Output path for PyVista VTP mesh.")
    sol_grp.add_argument("--nsview-origin", default="75000,0,0", help="World origin (x,y,z in mm) for NSView 3D PMM placement.")
    sol_grp.add_argument("--nsview-box-size", type=float, default=10000.0, help="Display bounding size (mm) for NSView 3D PMM plot.")
    sol_grp.add_argument("--nsview-offline", action="store_true", help="Generate NSView C# script files & data locally without pushing live to NSMcp.")
    sol_grp.add_argument("--off-screen", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) Acquire section geometry & rebar
    if args.cad_dxf:
        cfg = extract_from_dxf(
            args.cad_dxf,
            unit_scale=args.cad_unit_scale,
            concrete_grade=args.concrete_grade,
            rebar_grade=args.rebar_grade,
            default_rebar_diameter_mm=args.rebar_diameter,
            prefer_annotation_diameter=args.prefer_annotation_diameter,
        )
        saved_sec = save_section_config(cfg, out_dir / "extracted_section_from_cad.json")
        print(f"[CAD] Extracted section & {len(cfg['rebars']['coords'])} rebars ({cfg.get('source', 'DXF')}) -> {saved_sec}")
        for w in cfg.get("cad_meta", {}).get("warnings", []):
            print(f"[CAD WARN] {w}")
    elif args.cad_autocad:
        cfg = extract_from_autocad_com(
            unit_scale=args.cad_unit_scale,
            concrete_grade=args.concrete_grade,
            rebar_grade=args.rebar_grade,
            default_rebar_diameter_mm=args.rebar_diameter,
            prefer_annotation_diameter=args.prefer_annotation_diameter,
        )
        saved_sec = save_section_config(cfg, out_dir / "extracted_section_from_autocad.json")
        print(f"[AutoCAD COM] Extracted section & {len(cfg['rebars']['coords'])} rebars -> {saved_sec}")
        for w in cfg.get("cad_meta", {}).get("warnings", []):
            print(f"[CAD WARN] {w}")
    elif args.section:
        with open(args.section, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        if args.concrete_grade:
            cfg["concrete"] = {"grade": args.concrete_grade}
        if args.rebar_grade:
            cfg.setdefault("rebars", {})["grade"] = args.rebar_grade
        if args.rebar_diameter is not None:
            cfg.setdefault("rebars", {}).pop("diameters_mm", None)
            cfg.setdefault("rebars", {}).pop("areas_mm2", None)
            cfg["rebars"]["diameter_mm"] = float(args.rebar_diameter)
    else:
        raise SystemExit("Please provide one section source: --cad-dxf, --cad-autocad, or --section.")

    concrete, rebars = load_concrete_and_rebars(cfg)
    opts = cfg.get("options", {})
    sec_mesh = build_section_from_config(cfg, allow_fallback=True)

    use_pc = bool(opts.get("use_plastic_centroid", False)) if args.use_plastic_centroid is None else bool(args.use_plastic_centroid)
    gamma_re = float(opts.get("gamma_RE", 1.0)) if args.gamma_re is None else float(args.gamma_re)
    axial_cap = opts.get("axial_cap_factor", None) if args.axial_cap_factor is None else float(args.axial_cap_factor)

    solver = GreenPMMSolver(
        boundary_edges=sec_mesh.boundary_edges,
        concrete=concrete,
        rebars=rebars,
        use_plastic_centroid=use_pc,
        gamma_RE=gamma_re,
        axial_cap_factor=axial_cap,
    )
    print(
        f"[Section] {cfg.get('name', 'Unnamed')} | {concrete.grade} (fc={concrete.fc} MPa, n={concrete.n:.4f}) "
        f"| {rebars.grade} ({len(rebars.areas)} bars) | gamma_RE={gamma_re:.2f}"
        + (f" | axial_cap={axial_cap:.2f}" if axial_cap is not None else "")
    )
    print(f"[Geometry] Area={solver.area:.1f} mm², Origin=({solver.ref_origin[0]:.1f}, {solver.ref_origin[1]:.1f}) mm, BoundaryEdges={len(sec_mesh.boundary_edges)}")

    # 2) Compute 3D PMM surface & optional slices
    surface = solver.generate_3d_pmm_surface(n_theta=args.n_theta, n_seg=args.n_seg)
    print(f"[PMM] N_max = {surface.apex_top[2]:.1f} kN | N_min = {surface.apex_bottom[2]:.1f} kN")
    slice_curves = []
    for a in args.slice_angle:
        sc = solver.compute_moment_angle_slice(a, n_points=27)
        slice_curves.append(sc)
        print(f"[Slice] alpha={a:.1f} deg: {len(sc.N_kN)} pts, max M_alpha={float(np.max(sc.M_alpha_kNm)) if len(sc.M_alpha_kNm) else 0.0:.1f} kN·m")

    # 3) Acquire member internal forces
    comp_pos_override = False if args.tension_positive else None
    forces: List[MemberForce] = []
    if args.ygama_mcp_url:
        mcp_args = json.loads(args.ygama_mcp_args)
        if args.member_id and "member_id" not in mcp_args:
            mcp_args["member_id"] = args.member_id
        forces = extract_from_ygama_mcp_http(
            args.ygama_mcp_url,
            tool_name=args.ygama_mcp_tool,
            arguments=mcp_args,
            compression_positive=comp_pos_override,
            swap_moments=args.swap_moments,
        )
    elif args.ygama_mcp_cmd:
        mcp_args = json.loads(args.ygama_mcp_args)
        if args.member_id and "member_id" not in mcp_args:
            mcp_args["member_id"] = args.member_id
        forces = extract_from_ygama_mcp_stdio(
            args.ygama_mcp_cmd,
            tool_name=args.ygama_mcp_tool,
            arguments=mcp_args,
            compression_positive=comp_pos_override,
            swap_moments=args.swap_moments,
        )
    elif args.ygama_mcp_json:
        forces = load_member_forces(
            args.ygama_mcp_json,
            preset="ygama_mcp",
            compression_positive=comp_pos_override,
            swap_moments=args.swap_moments,
            member_filter=args.member_id,
        )
    elif args.sap2000_member:
        forces = extract_from_sap2000_oapi(
            args.sap2000_member, swap_moments=args.swap_moments
        )
    elif args.etabs_member:
        forces = extract_from_etabs_oapi(
            args.etabs_member,
            element_type=args.etabs_type,
            story_filter=args.etabs_story,
            swap_moments=args.swap_moments,
        )
    elif args.forces:
        forces = load_member_forces(
            args.forces,
            preset=args.force_preset,
            compression_positive=comp_pos_override,
            swap_moments=args.swap_moments,
            member_filter=args.member_id,
        )

    check_results = None
    if forces:
        check_results = solver.check_member_forces(surface, forces, mode=args.dc_mode)
        report_csv = out_dir / "pmm_check_report.csv"
        export_check_report_csv(check_results, report_csv)
        max_r = max(check_results, key=lambda r: r.dc_ratio)
        n_fail = sum(1 for r in check_results if not r.is_safe)
        print(f"[Check] Verified {len(check_results)} cases ({args.dc_mode}): {n_fail} over-limit. Max D/C = {max_r.dc_ratio:.4f} ({max_r.force.case_id})")
        print(f"[Output] CSV Report -> {report_csv}")

    # 4) Render 3D PMM model via NSMcp NSView (Preferred), HTML/Three.js, and/or PyVista
    title = f"{cfg.get('name', 'RC Section')} ({concrete.grade} / {rebars.grade})"
    if args.renderer in ("html", "threejs", "nsview+html", "both", "all"):
        html_out = Path(args.threejs_html) if args.threejs_html else (out_dir / "pmm_threejs.html")
        render_pmm_threejs_html(
            surface=surface,
            out_html_path=html_out,
            solver=solver,
            check_results=check_results,
            slice_curves=slice_curves,
            section_title=title,
            export_json_path=out_dir / "pmm_scene_data.json",
        )
        print(f"[Three.js] Interactive 3D HTML -> {html_out}")

    if args.renderer in ("pyvista", "both", "all"):
        render_pmm_pyvista(
            surface=surface,
            check_results=check_results,
            slice_curves=slice_curves,
            section_title=title,
            off_screen=args.off_screen,
            screenshot_path=args.pyvista_screenshot,
            export_html_path=args.pyvista_html,
            export_vtp_path=args.export_vtp,
        )

    if args.renderer in ("nsview", "nsview+html", "all"):
        ox, oy, oz = (float(v.strip()) for v in args.nsview_origin.split(","))
        ns_res = render_pmm_nsview(
            surface=surface,
            output_dir=out_dir / "nsview_cards",
            solver=solver,
            check_results=check_results,
            slice_curves=slice_curves,
            section_title=title,
            push_live=not args.nsview_offline,
            origin_mm=(ox, oy, oz),
            box_size_mm=args.nsview_box_size,
        )
        print(f"[NSView] C# Script Cards -> {ns_res['geometry_cs']} | pushed_live={ns_res['pushed_live']} | preview_card={ns_res.get('preview_card_id')}")


if __name__ == "__main__":
    main()
