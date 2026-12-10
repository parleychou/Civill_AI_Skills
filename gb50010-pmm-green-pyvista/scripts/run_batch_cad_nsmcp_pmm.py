"""
End-to-end batch CLI: AutoCAD ObjectDBX column detail DWG + Live NSMcp ->
all individual GB/T 50010 3D P-M-M drafts + Unified Multi-Section Interactive HTML Report.

Example:
    python scripts/run_batch_cad_nsmcp_pmm.py \
      --dwg "F:/.../S-2-32-01 2#楼 柱定位图（一） -0.050~4.750.dwg" \
      --detail-scale 3.0 \
      --plan-block 2-KZ \
      --output-dir output_pmm_batch
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.cad_extractor import extract_column_detail_table_from_dbx, save_section_config
from scripts.forces_extractor import NSMcpLiveClient, match_cad_columns_to_nsmcp
from scripts.materials import GB50010Concrete, RebarGroup
from scripts.section_gmsh import build_section_from_config
from scripts.pmm_green_solver import GreenPMMSolver
from scripts.threejs_renderer import render_pmm_threejs_html
from scripts.multi_section_html_renderer import render_multi_section_pmm_html
from scripts.nsview_renderer import render_multi_section_pmm_nsview


def _parse_marks_from_text(text: str) -> set[str]:
    """Split CAD column mark text like '2-KZ-1/(2-KZ-1a/2-KZ-2a)' into clean mark names."""
    cleaned = text.replace("(", "/").replace(")", "/").replace("（", "/").replace("）", "/").replace("、", "/")
    return {tok.strip() for tok in cleaned.split("/") if tok.strip() and any(ch.isdigit() for ch in tok)}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Batch CAD ObjectDBX + Live NSMcp -> GB/T 50010 3D PMM Multi-Section HTML Report"
    )
    parser.add_argument("--dwg", required=True, help="Path to AutoCAD column detail/layout DWG.")
    parser.add_argument("--detail-scale", type=float, default=3.0, help="Detail enlargement scale (default 3.0).")
    parser.add_argument("--cell-layer", default="2", help="Table cell frame layer.")
    parser.add_argument("--outline-layer", default="zhu-L", help="Concrete outline layer.")
    parser.add_argument("--rebar-layer", default="D0", help="Rebar DONUT polyline layer.")
    parser.add_argument("--text-layer", default="DT", help="Table annotation text layer.")
    parser.add_argument("--plan-block", default="2-KZ", help="Reference floor-plan column block name for NSMcp coordinate matching.")
    parser.add_argument("--default-concrete", default="C35", help="Fallback concrete grade when not annotated in cell.")
    parser.add_argument("--basement-concrete", default="C40", help="Concrete grade for basement cells.")
    parser.add_argument("--seismic-gamma-re", type=float, default=0.80, help="GB 50011 γ_RE for seismic column combinations.")
    parser.add_argument("--no-nsmcp", action="store_true", help="Skip live NSMcp force retrieval (geometry & capacity envelope only).")
    parser.add_argument(
        "--renderer",
        default="nsview",
        choices=["nsview", "html", "both", "all"],
        help="Visualization target: 'nsview' (Preferred: live NSMcp NSView C# script cards), 'html' (unified Three.js multi-section web report), or 'both'/'all'.",
    )
    parser.add_argument("--render-nsview", action="store_true", help="Backward-compatible flag equivalent to enabling NSView output alongside HTML.")
    parser.add_argument("--nsview-offline", action="store_true", help="Write NSView C# script files & data locally without pushing to NSMcp.")
    parser.add_argument("--nsview-origin", default="75000,0,0", help="World origin (x,y,z mm) for NSView 3D PMM gallery.")
    parser.add_argument("--output-dir", default="output_pmm_batch", help="Output directory for drafts and unified HTML.")
    parser.add_argument("--report-name", default="column_pmm_dashboard.html", help="Filename of unified multi-section HTML.")
    args = parser.parse_args()

    t_start = time.time()
    out_dir = Path(args.output_dir)
    sec_dir = out_dir / "sections"
    sec_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extract all column detail cells & plan block via ObjectDBX COM
    print(f"[1/4] Extracting column drafts from {args.dwg} via ObjectDBX...")
    cad = extract_column_detail_table_from_dbx(
        dwg_path=args.dwg,
        detail_scale=args.detail_scale,
        cell_layer=args.cell_layer,
        outline_layer=args.outline_layer,
        rebar_layer=args.rebar_layer,
        text_layer=args.text_layer,
        plan_block_names=[args.plan_block] if args.plan_block else None,
        plan_label_layer=args.outline_layer,
    )
    print(f"      Extracted {len(cad['cells'])} column detail cells.")

    # 2. Optional live NSMcp retrieval + geometric column matching
    live_floors: Dict[int, Dict[str, Any]] = {}
    femid_to_mark: Dict[int, Dict[str, Any]] = {}
    nsmcp_source_label = "Offline (no NSMcp)"

    if not args.no_nsmcp:
        print("[2/4] Connecting to live NSMcp and retrieving column results...")
        client = NSMcpLiveClient()
        proj_root, _ = client.discover_project_identity()
        client.ensure_session_model()
        ns_cols = client.query_columns()
        nsmcp_source_label = f"{Path(proj_root).name}.yjk (Live NSMcp)"

        # Discover floor IDs from live rebar summary (paged)
        rebar_all: List[Dict[str, Any]] = []
        offset = 0
        while True:
            r = client.call_tool("execute_tool", {
                "toolName": "get_concrete_column_result_summary",
                "arguments": {"expectedOpenProjectRoot": proj_root, "offset": offset, "limit": 200},
            })
            rep = r.get("ResultReport", {})
            batch = rep.get("Rows", [])
            rebar_all.extend(batch)
            if not batch or len(rebar_all) >= rep.get("TotalCount", len(rebar_all)):
                break
            offset += len(batch)

        floor_elevs = sorted({(int(row["FloorId"]), float(row.get("Elevation", 0))) for row in rebar_all}, key=lambda x: x[1])
        for flr_no, (fid, elev) in enumerate(floor_elevs, 1):
            rb = client.read_live_floor_results(fid, "混凝土柱配筋")
            uc = client.read_live_floor_results(fid, "柱轴压比")
            cb = client.read_live_floor_results(fid, "柱基本荷载组合")
            live_floors[flr_no] = {"floor_id": fid, "elevation": elev, "rebar": rb, "uc": uc, "combos": cb}
            print(f"      Floor {flr_no} (FloorId={fid}, Elev={elev:.0f}): rebar={len(rb)}, uc={len(uc)}, combos={len(cb)}")

        # Match CAD plan block columns to NSMcp columns
        plan_cols = cad["plan_blocks"].get(args.plan_block, [])
        if plan_cols and cad["plan_labels"]:
            # Assign nearest plan label to each plan column
            y_min_p = min(c["cy"] for c in plan_cols) - 5000
            y_max_p = max(c["cy"] for c in plan_cols) + 5000
            band_labels = [t for t in cad["plan_labels"] if y_min_p <= t["pt"][1] <= y_max_p]
            for c in plan_cols:
                best_t = min(band_labels, key=lambda t: math.hypot(t["pt"][0] - c["cx"], t["pt"][1] - c["cy"]))
                c["mark"] = best_t["text"].strip()
            # Use first standard floor with matching column count as reference
            by_sf: Dict[str, List[Dict[str, Any]]] = {}
            for nc in ns_cols:
                by_sf.setdefault(nc["std_floor"], []).append(nc)
            ref_sf = min(by_sf.values(), key=lambda arr: abs(len(arr) - len(plan_cols)))
            femid_to_mark = match_cad_columns_to_nsmcp(plan_cols, ref_sf, ns_cols)
            print(f"      Matched {len(femid_to_mark)} NSMcp column FemIds to CAD marks.")

    # 3. Solve 3D PMM for every extracted CAD column draft
    print(f"[3/4] Solving GB/T 50010 3D P-M-M surfaces for {len(cad['cells'])} sections...")
    sections_summary: List[Dict[str, Any]] = []
    mark_lookup = {fid: info["mark"] for fid, info in femid_to_mark.items()}

    for cell in cad["cells"]:
        idx = cell["cell_index"]
        txts = cell["dt_texts"]
        ann = cell["parsed_annotations"]
        cad_mark = txts[0] if len(txts) > 0 else f"COL-{idx:02d}"
        cad_elev = txts[1] if len(txts) > 1 else ""
        rebar_txt = txts[2] if len(txts) > 2 else ""
        stirrup_txt = txts[3] if len(txts) > 3 else ""
        is_basement = ("基础" in cad_elev) or ("地下" in cad_elev) or (idx >= 8 and len(cad["cells"]) == 11)
        conc_grade = ann.get("concrete_grade") or (args.basement_concrete if is_basement else args.default_concrete)
        rebar_grade = ann.get("rebar_grade") or "HRB400"
        rebar_diam = float(ann.get("inferred_diameter_mm") or 20.0)

        cfg = {
            "name": f"#{idx:02d} {cad_mark} ({cad_elev})",
            "source": f"AutoCAD_ObjectDBX:{Path(args.dwg).name}",
            "outer_polygon": cell["outer_polygon_mm"],
            "holes": [],
            "concrete": {"grade": conc_grade},
            "rebars": {"grade": rebar_grade, "diameter_mm": rebar_diam, "coords": cell["rebar_coords_mm"]},
            "options": {"gamma_RE": 1.0, "use_plastic_centroid": False},
        }
        slug = f"sec_{idx:02d}"
        save_section_config(cfg, sec_dir / f"{slug}_section.json")

        concrete = GB50010Concrete.from_grade(conc_grade)
        coords = np.array(cell["rebar_coords_mm"], dtype=np.float64)
        diams = np.full(len(coords), rebar_diam, dtype=np.float64)
        rebars = RebarGroup.from_grade_and_diameters(coords, diams, grade=rebar_grade)
        sec_mesh = build_section_from_config(cfg, allow_fallback=True)
        solver = GreenPMMSolver(sec_mesh.boundary_edges, concrete, rebars, gamma_RE=1.0)

        surface = solver.generate_3d_pmm_surface(n_theta=72, n_seg=14)
        slices = [
            solver.compute_moment_angle_slice(0.0, n_points=27),
            solver.compute_moment_angle_slice(45.0, n_points=27),
            solver.compute_moment_angle_slice(90.0, n_points=27),
        ]
        sc_180 = solver.compute_moment_angle_slice(180.0, n_points=27)
        sc_270 = solver.compute_moment_angle_slice(270.0, n_points=27)

        # Match live NSMcp forces for this cell's marks
        marks_set = _parse_marks_from_text(cad_mark)
        all_forces = []
        all_seis = []
        col_summaries = []
        for flr_no, fobj in live_floors.items():
            if is_basement and flr_no != 1:
                continue
            if (not is_basement) and flr_no == 1:
                continue
            rb_map = {int(r["femId"]): r for r in fobj["rebar"]}
            uc_map = {int(r["femId"]): r for r in fobj["uc"]}
            fids = {fid for fid in rb_map if mark_lookup.get(fid) in marks_set}
            if not fids:
                continue
            for fid in fids:
                rb, uc = rb_map[fid], uc_map.get(fid, {})
                col_summaries.append({
                    "floor_no": flr_no,
                    "floor_label": f"F{flr_no}",
                    "femId": fid,
                    "mark": mark_lookup[fid],
                    "mainBar_max": round(max(float(rb.get("mainBar_0", 0)), float(rb.get("mainBar_1", 0))), 1),
                    "mainRatio_pct": round(100.0 * max(float(rb.get("mainRatio_0", 0)), float(rb.get("mainRatio_1", 0))), 3),
                    "corner": round(float(rb.get("corner", 0)), 1),
                    "uc": round(float(uc.get("axialCompressionRatio", 0)), 3),
                    "uc_limit": round(float(uc.get("axialCompressionLimit", 0.85)), 2),
                    "uc_force_kN": round(-float(uc.get("force", 0)), 1),
                })
            fl_forces, fl_seis = NSMcpLiveClient.basic_combos_to_member_forces(
                fobj["combos"], flr_no, femid_filter=fids, femid_to_mark=mark_lookup
            )
            all_forces.extend(fl_forces)
            all_seis.extend(fl_seis)

        paired: List[Tuple[Any, bool, float]] = []
        if all_forces:
            raw_res = solver.check_member_forces(surface, all_forces, mode="radial_3d")
            for r, is_s in zip(raw_res, all_seis):
                g = args.seismic_gamma_re if is_s else 1.0
                paired.append((r, is_s, float(r.dc_ratio) * g if np.isfinite(r.dc_ratio) else 999.0))
            paired.sort(key=lambda x: x[2], reverse=True)

        # Write CSV & standalone Three.js HTML
        csv_path = sec_dir / f"{slug}_check.csv"
        with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Rank", "CaseID", "MemberID", "Station", "IsSeismic", "N_kN", "Mx_kNm", "My_kNm", "DC_Raw", "DC_Code", "Status"])
            for rk, (r, is_s, dcc) in enumerate(paired[:500], 1):
                w.writerow([rk, r.force.case_id, r.force.member_id, r.force.station, "Y" if is_s else "N",
                            f"{r.force.N_kN:.2f}", f"{r.force.Mx_kNm:.2f}", f"{r.force.My_kNm:.2f}",
                            f"{r.dc_ratio:.4f}", f"{dcc:.4f}", "PASS" if dcc <= 1.0 else "FAIL"])

        html_path = sec_dir / f"{slug}_pmm.html"
        scene_path = sec_dir / f"{slug}_scene.json"
        render_pmm_threejs_html(
            surface=surface,
            out_html_path=html_path,
            solver=solver,
            check_results=[x[0] for x in paired[:160]],
            slice_curves=slices,
            section_title=cfg["name"],
            export_json_path=scene_path,
        )
        scene_payload = json.loads(scene_path.read_text(encoding="utf-8"))
        lk = {(r.force.case_id, r.force.member_id): (is_s, dcc) for r, is_s, dcc in paired[:1000]}
        for fobj in scene_payload["forces"]:
            is_s, dcc = lk.get((fobj["case_id"], fobj["member_id"]), (False, fobj["dc_ratio"]))
            fobj["is_seismic"] = bool(is_s)
            fobj["gamma_RE"] = args.seismic_gamma_re if is_s else 1.0
            fobj["dc_code"] = round(float(dcc), 4)
            fobj["is_safe_code"] = bool(dcc <= 1.0)

        as_prov = float(np.sum(rebars.areas))
        xs = [p[0] for p in cell["outer_polygon_mm"]]
        ys = [p[1] for p in cell["outer_polygon_mm"]]
        n_fail_code = sum(1 for _, _, dcc in paired if dcc > 1.0)
        sections_summary.append({
            "cell_index": idx,
            "slug": slug,
            "row_group": "地下室详图" if is_basement else "地上柱详图",
            "cad_mark": cad_mark,
            "cad_elev": cad_elev,
            "effective_elev": cad_elev or f"Section #{idx:02d}",
            "shape_desc": f"{len(cell['outer_polygon_mm'])}边形 {max(xs)-min(xs):.0f}×{max(ys)-min(ys):.0f}",
            "concrete_grade": conc_grade,
            "rebar_grade": rebar_grade,
            "rebar_spec": rebar_txt.replace("%%160", "C").replace("%%132", "C") or f"{len(coords)}C{int(rebar_diam)}",
            "stirrup_spec": stirrup_txt.replace("%%160", "C").replace("%%130", "A"),
            "audit_note": "",
            "area_mm2": round(solver.area, 1),
            "as_prov_mm2": round(as_prov, 1),
            "rho_prov_pct": round(100.0 * as_prov / solver.area, 3),
            "rebar_count": len(coords),
            "rebar_diam_mm": rebar_diam,
            "N_max_kN": round(float(surface.apex_top[2]), 1),
            "N_min_kN": round(float(surface.apex_bottom[2]), 1),
            "Mx_max_kNm": round(float(np.max(np.abs(surface.Mx_grid))), 1),
            "My_max_kNm": round(float(np.max(np.abs(surface.My_grid))), 1),
            "matched_col_instances": len(col_summaries),
            "total_combo_states": len(paired),
            "fail_count_code": n_fail_code,
            "max_dc_code": round(paired[0][2], 4) if paired else 0.0,
            "max_dc_raw": round(max((r.dc_ratio for r, _, _ in paired), default=0.0), 4),
            "nsmcp_max_mainbar_mm2": round(max((c["mainBar_max"] for c in col_summaries), default=0.0), 1),
            "nsmcp_max_uc": round(max((c["uc"] for c in col_summaries), default=0.0), 3),
            "nsmcp_uc_limit": round(max((c["uc_limit"] for c in col_summaries), default=0.85), 2),
            "standalone_html": f"sections/{slug}_pmm.html",
            "check_csv": f"sections/{slug}_check.csv",
            "col_summaries": sorted(col_summaries, key=lambda c: -c["mainBar_max"]),
            "slice_2d": {
                "0": {"N": np.round(slices[0].N_kN, 2).tolist(), "Mx": np.round(slices[0].Mx_kNm, 2).tolist(), "My": np.round(slices[0].My_kNm, 2).tolist()},
                "90": {"N": np.round(slices[2].N_kN, 2).tolist(), "Mx": np.round(slices[2].Mx_kNm, 2).tolist(), "My": np.round(slices[2].My_kNm, 2).tolist()},
                "180": {"N": np.round(sc_180.N_kN, 2).tolist(), "Mx": np.round(sc_180.Mx_kNm, 2).tolist(), "My": np.round(sc_180.My_kNm, 2).tolist()},
                "270": {"N": np.round(sc_270.N_kN, 2).tolist(), "Mx": np.round(sc_270.Mx_kNm, 2).tolist(), "My": np.round(sc_270.My_kNm, 2).tolist()},
            },
            "scene_payload": scene_payload,
        })
        print(f"      [#{idx:02d}] {cad_mark:26s} | {conc_grade} | Nmax={surface.apex_top[2]:7.0f} kN | States={len(paired):5d} | MaxDC={sections_summary[-1]['max_dc_code']:.3f}")

    # 4. Render outputs according to user's renderer choice (NSView preferred by default)
    want_html = args.renderer in ("html", "both", "all")
    want_nsview = args.renderer in ("nsview", "both", "all") or args.render_nsview or args.nsview_offline

    if want_html:
        report_path = render_multi_section_pmm_html(
            sections=sections_summary,
            out_html_path=out_dir / args.report_name,
            project_meta={
                "title": f"{Path(args.dwg).stem} — 全截面 GB/T 50010 3D P-M-M 综合报告",
                "cad_source": f"{Path(args.dwg).name} (AutoCAD ObjectDBX COM)",
                "nsmcp_source": nsmcp_source_label,
            },
        )
        print(f"[HTML] Unified multi-section report -> {report_path.resolve()}")

    if want_nsview:
        ox, oy, oz = (float(v.strip()) for v in args.nsview_origin.split(","))
        ns_res = render_multi_section_pmm_nsview(
            sections=sections_summary,
            output_dir=out_dir / "nsview_cards",
            push_live=not args.nsview_offline,
            origin_mm=(ox, oy, oz),
        )
        print(
            f"[NSView] C# Script Cards -> {ns_res['geometry_cs']} | pushed_live={ns_res['pushed_live']} "
            f"| preview_card={ns_res.get('preview_card_id')} "
            f"| geom={ns_res.get('preview_geom_count')} / colors={ns_res.get('preview_color_count')}"
        )

    print(f"All done in {time.time() - t_start:.1f}s.")


if __name__ == "__main__":
    main()
