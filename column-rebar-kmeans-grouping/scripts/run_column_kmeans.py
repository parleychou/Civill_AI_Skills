"""End-to-end CLI for scikit-learn KMeans column classification & 16G101-1 drafting.

Examples:
    python scripts/run_column_kmeans.py --wpj "<yjk_proj>/设计结果" --floors 1 --k auto --output-dir outputs/col_kmeans
    python scripts/run_column_kmeans.py --csv assets/sample_columns_basement.csv --mode by-section --k auto --output-dir outputs/demo
    python scripts/run_column_kmeans.py --ygama-json ygama_cols.json --section-filter 600x600 --k 4 --output-dir outputs/col_600
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from column_io import (
    ColumnRecord,
    enrich_coordinates_from_ydb,
    filter_columns,
    load_from_csv,
    load_from_excel,
    load_from_json,
    load_from_wpj,
)
from drafting_outputs import (
    export_dxf_sections,
    export_excel_schedule,
    export_html_report,
    export_overview_png,
)
from kmeans_classifier import classify_columns


def _parse_k_map(raw: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    if not raw:
        return out
    for item in raw.split(","):
        item = item.strip()
        if ":" not in item:
            continue
        sec, k_val = item.split(":", 1)
        out[sec.strip()] = int(k_val.strip())
    return out


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Classify structural columns with scikit-learn KMeans and generate 16G101-1 drafting deliverables."
    )
    # Data inputs
    p.add_argument("--wpj", type=str, default="", help="Path to YJK wpj*.out file or 设计结果 directory.")
    p.add_argument("--ydb", type=str, default="", help="Optional YJK .ydb file to attach plan (X, Y) coordinates.")
    p.add_argument("--ygama-json", type=str, default="", help="Path to Y-GAMA / NSMcp JSON export.")
    p.add_argument("--csv", type=str, default="", help="Path to CSV column results file.")
    p.add_argument("--excel", type=str, default="", help="Path to Excel (.xlsx) column results file.")
    p.add_argument("--excel-sheet", type=str, default="", help="Optional Excel worksheet name.")

    # Filtering & normalization
    p.add_argument("--floors", type=str, default="", help="Comma-separated floors to include (e.g. '1,2' or '1F').")
    p.add_argument("--section-filter", type=str, default="", help="Comma-separated sections to include (e.g. '600x600,800x600').")
    p.add_argument("--merge-rotated", action="store_true", help="Canonicalize rectangular B<H to B>=H (swapping Asx/Asy & Asvx/Asvy).")
    p.add_argument("--include-joint-stirrup", action="store_true", help="Take max(Asv, Asvj) including beam-column joint stirrups.")

    # K-Means configuration
    p.add_argument("--mode", choices=("by-section", "joint"), default="by-section", help="Clustering mode: by-section (drafting default) or joint.")
    p.add_argument("--k", type=str, default="auto", help="Number of clusters per group ('auto' or integer like '4').")
    p.add_argument("--k-map", type=str, default="", help="Per-section K overrides, e.g. '600x600:4,800x600:3'.")
    p.add_argument("--k-min", type=int, default=2, help="Min K evaluated in auto mode.")
    p.add_argument("--k-max", type=int, default=8, help="Max K evaluated in auto mode.")
    p.add_argument("--max-waste-pct", type=float, default=15.0, help="Target mean envelope steel-waste ceiling (%) for auto-K.")
    p.add_argument("--section-weight", type=float, default=2.5, help="Section geometry weight in joint mode.")
    p.add_argument("--include-uc", action="store_true", help="Include axial compression ratio Uc in KMeans features.")
    p.add_argument("--include-rs", action="store_true", help="Include total rebar ratio Rs in KMeans features.")
    p.add_argument("--mark-prefix", type=str, default="KZ", help="Prefix for generated column marks (default: KZ).")
    p.add_argument("--stirrup-unit-spacing", type=float, default=100.0, help="YJK stirrup area reference spacing in mm (default: 100).")
    p.add_argument("--random-state", type=int, default=42, help="Random seed for deterministic KMeans.")

    # Output switches
    p.add_argument("--output-dir", type=str, default="output_column_kmeans", help="Directory for output artifacts.")
    p.add_argument("--no-dxf", action="store_true", help="Skip CAD DXF generation.")
    p.add_argument("--no-excel", action="store_true", help="Skip Excel schedule generation.")
    p.add_argument("--no-html", action="store_true", help="Skip interactive HTML dashboard generation.")
    p.add_argument("--no-png", action="store_true", help="Skip static PNG overview chart generation.")
    return p


def main(argv: List[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    floors = [f.strip() for f in args.floors.split(",") if f.strip()] if args.floors else None
    sec_filter = [s.strip() for s in args.section_filter.split(",") if s.strip()] if args.section_filter else None

    records: List[ColumnRecord] = []
    if args.wpj:
        records.extend(load_from_wpj(Path(args.wpj), floors=floors, include_joint_stirrup=args.include_joint_stirrup))
    if args.ygama_json:
        records.extend(load_from_json(Path(args.ygama_json)))
    if args.csv:
        records.extend(load_from_csv(Path(args.csv)))
    if args.excel:
        records.extend(load_from_excel(Path(args.excel), sheet_name=args.excel_sheet or None))

    if not records:
        print(json.dumps({"error": "No column records loaded. Supply --wpj, --ygama-json, --csv, or --excel."}, ensure_ascii=False))
        print("STATUS: FAILED")
        return 1

    coord_matched = 0
    if args.ydb:
        coord_matched = enrich_coordinates_from_ydb(records, Path(args.ydb))

    records = filter_columns(records, section_filter=sec_filter, floors=floors, merge_rotated=args.merge_rotated)
    if not records:
        print(json.dumps({"error": "Zero columns remaining after applying floor/section filters."}, ensure_ascii=False))
        print("STATUS: FAILED")
        return 1

    result = classify_columns(
        records=records,
        mode=args.mode,
        k_spec=args.k,
        k_map=_parse_k_map(args.k_map),
        k_min=args.k_min,
        k_max=args.k_max,
        max_waste_pct=args.max_waste_pct,
        section_weight=args.section_weight,
        include_uc=args.include_uc,
        include_rs=args.include_rs,
        mark_prefix=args.mark_prefix,
        stirrup_unit_spacing=args.stirrup_unit_spacing,
        random_state=args.random_state,
    )

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: Dict[str, str] = {}

    json_path = out_dir / "column_clusters.json"
    json_path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    outputs["json"] = str(json_path.resolve())

    if not args.no_dxf:
        dxf_path = export_dxf_sections(result, out_dir / "column_sections_draft.dxf")
        outputs["dxf"] = str(dxf_path.resolve())
    if not args.no_excel:
        xlsx_path = export_excel_schedule(result, out_dir / "column_schedule.xlsx")
        outputs["excel"] = str(xlsx_path.resolve())
    if not args.no_html:
        html_path = export_html_report(result, out_dir / "column_kmeans_report.html")
        outputs["html"] = str(html_path.resolve())
    if not args.no_png:
        png_path = export_overview_png(result, out_dir / "column_kmeans_overview.png")
        outputs["png"] = str(png_path.resolve())

    gate_ok = result.under_reinforced_count == 0 and result.total_clusters >= 1
    summary_payload = {
        "passed": gate_ok,
        "ydb_coords_matched": coord_matched,
        "summary": result.to_dict()["summary"],
        "clusters_brief": [
            {
                "mark": c.mark,
                "section": c.section_label,
                "count": c.count,
                "longitudinal": c.detailing.pingfa_all_long,
                "stirrup": c.detailing.pingfa_stirrup,
                "uc_max": c.uc_max,
                "mean_waste_pct": c.mean_waste_pct,
                "safe": c.detailing.satisfies_envelope,
            }
            for c in result.clusters
        ],
        "outputs": outputs,
    }
    print(json.dumps(summary_payload, ensure_ascii=False, indent=2))
    print("STATUS: OK" if gate_ok else "STATUS: FAILED")
    return 0 if gate_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
