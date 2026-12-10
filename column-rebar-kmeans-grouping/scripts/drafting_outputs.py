"""Ready-to-draft structural engineering outputs for K-Means column grouping.

Produces:
1. AutoCAD DXF section detail sheet + optional plan mark overlay (ezdxf)
2. 3-sheet 16G101-1 Excel column schedule (openpyxl)
3. Self-contained offline interactive HTML dashboard with scaled SVG sections
4. High-res PNG overview chart (matplotlib)
"""

from __future__ import annotations

import html as html_lib
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from kmeans_classifier import ClusterGroup, ClusteringResult, ColumnAssignment

PALETTE: Tuple[str, ...] = (
    "#2563eb",  # blue
    "#16a34a",  # green
    "#ea580c",  # orange
    "#9333ea",  # purple
    "#dc2626",  # red
    "#0891b2",  # cyan
    "#ca8a04",  # amber
    "#db2777",  # pink
    "#4f46e5",  # indigo
    "#059669",  # emerald
    "#b45309",  # brown
    "#475569",  # slate
)

DXF_COLORS: Tuple[int, ...] = (5, 3, 30, 6, 1, 4, 2, 210, 150, 92, 40, 8)


def _cluster_color(idx: int) -> str:
    return PALETTE[idx % len(PALETTE)]


def _parse_src_box(profile: str) -> Optional[Tuple[float, float, float, float]]:
    parts = [p for p in profile.lower().split("x") if p]
    if len(parts) >= 4:
        try:
            return float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# 1. AutoCAD DXF Section Detail Sheet + Plan Tags
# ---------------------------------------------------------------------------
def export_dxf_sections(result: ClusteringResult, out_path: Path) -> Path:
    """Export scaled 16G101-1 column cross-section details (and plan marks if coords exist) to DXF."""
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Create standard structural CAD layers
    layers = [
        ("COL_OUTLINE", 7),
        ("COL_SRC_STEEL", 5),
        ("COL_STIRRUP", 3),
        ("COL_REBAR", 1),
        ("COL_DIM", 4),
        ("COL_TEXT", 2),
        ("COL_TABLE", 8),
        ("COL_MARK_PLAN", 6),
    ]
    for name, color in layers:
        if name not in doc.layers:
            doc.layers.add(name, color=color)

    # Create a text style supporting Chinese characters in AutoCAD
    if "HZ" not in doc.styles:
        doc.styles.add("HZ", font="simsun.ttf")

    clusters = result.clusters
    cols_per_row = min(4, max(1, int(math.ceil(math.sqrt(len(clusters))))))
    max_dim = max((max(c.b_mm, c.h_mm) for c in clusters), default=600.0)
    cell_w = max(2400.0, max_dim * 2.2 + 800.0)
    cell_h = max(2800.0, max_dim * 2.1 + 1200.0)

    # Sheet title
    msp.add_text(
        f"柱配筋K-Means归并截面大样表 (共{result.total_columns}根柱 -> {result.total_clusters}种柱型)",
        dxfattribs={"layer": "COL_TEXT", "style": "HZ", "height": 180.0, "insert": (0.0, 420.0)},
    )

    for idx, cl in enumerate(clusters):
        row = idx // cols_per_row
        col_i = idx % cols_per_row
        x0 = col_i * cell_w
        y0 = -row * cell_h  # top-to-bottom layout

        # Card border
        msp.add_lwpolyline(
            [(x0, y0), (x0 + cell_w - 150.0, y0), (x0 + cell_w - 150.0, y0 - cell_h + 150.0), (x0, y0 - cell_h + 150.0)],
            close=True,
            dxfattribs={"layer": "COL_TABLE"},
        )

        # Center of cross-section inside the upper half of the card
        cx = x0 + (cell_w - 150.0) * 0.5
        cy = y0 - max_dim * 0.65 - 420.0
        det = cl.detailing
        b = det.b_mm
        h = det.h_mm
        cov = det.cover_mm

        # Header text
        msp.add_text(
            f"{cl.mark}  ({cl.count}根)  {cl.section_label}  {cl.concrete}",
            dxfattribs={"layer": "COL_TEXT", "style": "HZ", "height": 110.0, "insert": (x0 + 90.0, y0 - 170.0)},
        )

        # Concrete outline & stirrups
        if det.section_type == "circle":
            msp.add_circle((cx, cy), b * 0.5, dxfattribs={"layer": "COL_OUTLINE"})
            msp.add_circle((cx, cy), max(b * 0.5 - cov, 40.0), dxfattribs={"layer": "COL_STIRRUP"})
        else:
            bx0, by0 = cx - b * 0.5, cy - h * 0.5
            bx1, by1 = cx + b * 0.5, cy + h * 0.5
            msp.add_lwpolyline(
                [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)],
                close=True,
                dxfattribs={"layer": "COL_OUTLINE"},
            )
            # Outer stirrup hoop
            sx0, sy0 = bx0 + cov, by0 + cov
            sx1, sy1 = bx1 - cov, by1 - cov
            msp.add_lwpolyline(
                [(sx0, sy0), (sx1, sy0), (sx1, sy1), (sx0, sy1)],
                close=True,
                dxfattribs={"layer": "COL_STIRRUP"},
            )
            # Internal stirrup ties aligned with mid bars
            if det.b_mid_count > 0:
                xs = sorted({bar.x_mm for bar in det.bars if bar.role == "b_mid"})
                for xm in xs:
                    msp.add_line((cx + xm, sy0), (cx + xm, sy1), dxfattribs={"layer": "COL_STIRRUP"})
            if det.h_mid_count > 0:
                ys = sorted({bar.y_mm for bar in det.bars if bar.role == "h_mid"})
                for ym in ys:
                    msp.add_line((sx0, cy + ym), (sx1, cy + ym), dxfattribs={"layer": "COL_STIRRUP"})

            # SRC steel core outline if composite
            if det.section_type == "src" and det.steel_profile:
                src_dims = _parse_src_box(det.steel_profile)
                if src_dims:
                    su, st, sd_t, sf_t = src_dims
                    msp.add_lwpolyline(
                        [
                            (cx - su * 0.5, cy - st * 0.5),
                            (cx + su * 0.5, cy - st * 0.5),
                            (cx + su * 0.5, cy + st * 0.5),
                            (cx - su * 0.5, cy + st * 0.5),
                        ],
                        close=True,
                        dxfattribs={"layer": "COL_SRC_STEEL"},
                    )
                    iu = max(su - 2.0 * sd_t, 20.0)
                    it = max(st - 2.0 * sf_t, 20.0)
                    msp.add_lwpolyline(
                        [
                            (cx - iu * 0.5, cy - it * 0.5),
                            (cx + iu * 0.5, cy - it * 0.5),
                            (cx + iu * 0.5, cy + it * 0.5),
                            (cx - iu * 0.5, cy + it * 0.5),
                        ],
                        close=True,
                        dxfattribs={"layer": "COL_SRC_STEEL"},
                    )

        # Longitudinal bars (visual radius slightly amplified for readability on CAD sheets)
        for bar in det.bars:
            r_draw = max(bar.dia_mm * 0.85, 14.0)
            msp.add_circle((cx + bar.x_mm, cy + bar.y_mm), r_draw, dxfattribs={"layer": "COL_REBAR"})

        # Dimension labels (B bottom, H left)
        dim_off = 140.0
        msp.add_line((cx - b * 0.5, cy - h * 0.5 - dim_off), (cx + b * 0.5, cy - h * 0.5 - dim_off), dxfattribs={"layer": "COL_DIM"})
        msp.add_text(
            f"b={int(round(b))}",
            dxfattribs={"layer": "COL_DIM", "style": "HZ", "height": 75.0, "insert": (cx - 120.0, cy - h * 0.5 - dim_off - 105.0)},
        )
        if det.section_type != "circle":
            msp.add_line((cx - b * 0.5 - dim_off, cy - h * 0.5), (cx - b * 0.5 - dim_off, cy + h * 0.5), dxfattribs={"layer": "COL_DIM"})
            msp.add_text(
                f"h={int(round(h))}",
                dxfattribs={"layer": "COL_DIM", "style": "HZ", "height": 75.0, "insert": (cx - b * 0.5 - dim_off - 240.0, cy - 35.0)},
            )

        # 16G101-1 annotation block below section
        ty = cy - h * 0.5 - 390.0
        notes = [
            f"纵筋: {det.pingfa_all_long} (实配{det.as_total_prov:.0f}mm², ρ={det.rho_long_pct:.2f}%)",
            f"箍筋: {det.pingfa_stirrup} (ρsv={det.rsv_prov_pct:.2f}%)",
            f"包络需求: Asc={cl.asc_env:.0f} Asx={cl.asx_env:.0f} Asy={cl.asy_env:.0f} Asv={max(cl.asvx_env, cl.asvy_env):.0f}",
            f"轴压比≤{cl.uc_max:.2f} | 归并均余量:{cl.mean_waste_pct:.1f}% | 楼层:{','.join(cl.floors[:4])}",
        ]
        for ln_i, line in enumerate(notes):
            msp.add_text(
                line,
                dxfattribs={
                    "layer": "COL_TEXT",
                    "style": "HZ",
                    "height": 72.0,
                    "insert": (x0 + 90.0, ty - ln_i * 125.0),
                },
            )

    # Optional Plan Tag Overlay if coordinates are available
    coord_items = [a for a in result.assignments if a.x_mm is not None and a.y_mm is not None]
    if coord_items:
        mark_to_color = {c.mark: DXF_COLORS[i % len(DXF_COLORS)] for i, c in enumerate(clusters)}
        plan_y_offset = -((len(clusters) + cols_per_row - 1) // cols_per_row) * cell_h - 3500.0
        min_x = min(a.x_mm for a in coord_items if a.x_mm is not None)
        max_y = max(a.y_mm for a in coord_items if a.y_mm is not None)

        msp.add_text(
            "柱分类平面归并索引图 (按真实坐标平移布置)",
            dxfattribs={"layer": "COL_MARK_PLAN", "style": "HZ", "height": 220.0, "insert": (0.0, plan_y_offset + 500.0)},
        )
        for a in coord_items:
            px = (a.x_mm - min_x)
            py = plan_y_offset - (max_y - a.y_mm)
            col_color = mark_to_color.get(a.mark, 6)
            bw, bh = a.b_mm * 0.5, a.h_mm * 0.5
            msp.add_lwpolyline(
                [(px - bw, py - bh), (px + bw, py - bh), (px + bw, py + bh), (px - bw, py + bh)],
                close=True,
                dxfattribs={"layer": "COL_MARK_PLAN", "color": col_color},
            )
            msp.add_text(
                a.mark,
                dxfattribs={
                    "layer": "COL_MARK_PLAN",
                    "style": "HZ",
                    "color": col_color,
                    "height": 240.0,
                    "insert": (px + bw + 80.0, py - 80.0),
                },
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# 2. Excel 16G101-1 Column Schedule
# ---------------------------------------------------------------------------
def export_excel_schedule(result: ClusteringResult, out_path: Path) -> Path:
    """Export 3-sheet 16G101-1 column schedule, per-column mapping, and K diagnostics to Excel."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="1E3A5F")
    header_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Microsoft YaHei", size=10)
    bold_font = Font(name="Microsoft YaHei", size=10, bold=True)
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _style_sheet(ws, headers: List[str], rows: List[List[object]]) -> None:
        ws.append(headers)
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border
        ws.row_dimensions[1].height = 28

        for r_idx, row_vals in enumerate(rows, start=2):
            ws.append(row_vals)
            for c_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.font = bold_font if c_idx == 1 else body_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border = border

        ws.freeze_panes = "A2"
        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                val = str(cell.value or "")
                # CJK characters are roughly double-width
                vis_len = sum(2 if ord(ch) > 127 else 1 for ch in val)
                max_len = max(max_len, vis_len)
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 10), 42)

    # Sheet 1: 16G101-1 Column Schedule
    ws1 = wb.active
    ws1.title = "柱配筋归并表_KZ表"
    h1 = [
        "柱编号", "归并数量", "楼层范围", "截面尺寸(mm)", "混凝土",
        "全部纵筋/平法标注", "角筋", "b边中部筋", "h边中部筋", "箍筋配置",
        "包络Asc(mm²)", "包络Asx(mm²)", "包络Asy(mm²)", "包络Asv(mm²)",
        "实配总纵筋(mm²)", "实配配筋率(%)", "最大轴压比Uc", "归并均余量(%)", "归并最大余量(%)", "安全校核",
    ]
    r1 = []
    for cl in result.clusters:
        d = cl.detailing
        r1.append([
            cl.mark, cl.count, ",".join(cl.floors), cl.section_label, cl.concrete,
            d.pingfa_all_long, d.pingfa_corner, d.pingfa_b_side, d.pingfa_h_side, d.pingfa_stirrup,
            cl.asc_env, cl.asx_env, cl.asy_env, max(cl.asvx_env, cl.asvy_env),
            d.as_total_prov, d.rho_long_pct, cl.uc_max, cl.mean_waste_pct, cl.max_waste_pct,
            "PASS" if d.satisfies_envelope else "CHECK",
        ])
    _style_sheet(ws1, h1, r1)

    # Sheet 2: Per-column assignments
    ws2 = wb.create_sheet("逐柱分类明细")
    h2 = [
        "柱编号(原)", "楼层", "截面", "混凝土", "归并KZ编号",
        "Asc(mm²)", "Asx(mm²)", "Asy(mm²)", "Asvx(mm²)", "Asvy(mm²)", "Uc", "Rs(%)",
        "计算总纵筋(mm²)", "包络总纵筋(mm²)", "实配总纵筋(mm²)", "包络余量(%)", "实配余量(%)",
        "X(mm)", "Y(mm)", "旋转归一化",
    ]
    r2 = [
        [
            a.col_id, a.floor, a.section_label, a.concrete, a.mark,
            a.asc, a.asx, a.asy, a.asvx, a.asvy, a.uc, a.rs,
            a.calc_total_as, a.env_total_as, a.prov_total_as, a.envelope_waste_pct, a.detailing_waste_pct,
            round(a.x_mm, 1) if a.x_mm is not None else "",
            round(a.y_mm, 1) if a.y_mm is not None else "",
            "是" if a.rotated_normalized else "否",
        ]
        for a in result.assignments
    ]
    _style_sheet(ws2, h2, r2)

    # Sheet 3: K-Means Diagnostics
    ws3 = wb.create_sheet("聚类诊断_K值分析")
    h3 = ["分组键(截面)", "聚类数K", "Inertia(WCSS)", "Silhouette轮廓系数", "平均包络余量(%)", "最大包络余量(%)", "是否选用"]
    r3 = [
        [
            d.group_key, d.k, d.inertia,
            d.silhouette if d.silhouette is not None else "-",
            d.mean_waste_pct, d.max_waste_pct,
            "★ 选用" if d.selected else "",
        ]
        for d in result.diagnostics
    ]
    _style_sheet(ws3, h3, r3)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# 3. Interactive Self-Contained HTML Dashboard with Scaled SVG Cross-Sections
# ---------------------------------------------------------------------------
def _render_section_svg(cl: ClusterGroup, color: str) -> str:
    det = cl.detailing
    w_svg, h_svg = 210, 210
    pad = 34.0
    max_d = max(det.b_mm, det.h_mm, 1.0)
    scale = (w_svg - 2.0 * pad) / max_d
    cx, cy = w_svg * 0.5, h_svg * 0.5
    bw, bh = det.b_mm * scale, det.h_mm * scale
    cov_px = max(det.cover_mm * scale, 5.0)

    parts: List[str] = [
        f'<svg viewBox="0 0 {w_svg} {h_svg}" width="{w_svg}" height="{h_svg}" class="sec-svg">',
    ]

    if det.section_type == "circle":
        r = bw * 0.5
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#f1f5f9" stroke="#1e293b" stroke-width="2.2"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{max(r - cov_px, 10):.1f}" fill="none" stroke="#16a34a" stroke-width="1.5" stroke-dasharray="4 2"/>')
    else:
        x0, y0 = cx - bw * 0.5, cy - bh * 0.5
        parts.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="#f1f5f9" stroke="#1e293b" stroke-width="2.2"/>')
        sx0, sy0 = x0 + cov_px, y0 + cov_px
        sw, sh = max(bw - 2.0 * cov_px, 10.0), max(bh - 2.0 * cov_px, 10.0)
        parts.append(f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sw:.1f}" height="{sh:.1f}" rx="3" fill="none" stroke="#16a34a" stroke-width="1.5"/>')

        # Internal ties
        for xm in sorted({b.x_mm for b in det.bars if b.role == "b_mid"}):
            px = cx + xm * scale
            parts.append(f'<line x1="{px:.1f}" y1="{sy0:.1f}" x2="{px:.1f}" y2="{sy0 + sh:.1f}" stroke="#16a34a" stroke-width="1.0" stroke-dasharray="3 2"/>')
        for ym in sorted({b.y_mm for b in det.bars if b.role == "h_mid"}):
            py = cy - ym * scale
            parts.append(f'<line x1="{sx0:.1f}" y1="{py:.1f}" x2="{sx0 + sw:.1f}" y2="{py:.1f}" stroke="#16a34a" stroke-width="1.0" stroke-dasharray="3 2"/>')

        if det.section_type == "src" and det.steel_profile:
            src_dims = _parse_src_box(det.steel_profile)
            if src_dims:
                su, st, sd_t, sf_t = src_dims
                ow, oh = su * scale, st * scale
                parts.append(
                    f'<rect x="{cx - ow*0.5:.1f}" y="{cy - oh*0.5:.1f}" width="{ow:.1f}" height="{oh:.1f}" '
                    f'fill="none" stroke="#2563eb" stroke-width="{max(sd_t*scale, 2.0):.1f}" opacity="0.65"/>'
                )

    # Bars
    for bar in det.bars:
        px = cx + bar.x_mm * scale
        py = cy - bar.y_mm * scale
        r_px = max(bar.dia_mm * scale * 0.65, 3.2)
        fill = "#dc2626" if bar.role == "corner" else color
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r_px:.1f}" fill="{fill}" stroke="#ffffff" stroke-width="0.6"/>')

    # Dimension labels
    parts.append(f'<text x="{cx:.1f}" y="{cy + bh*0.5 + 20:.1f}" text-anchor="middle" font-size="11" fill="#334155">b={int(round(det.b_mm))}</text>')
    if det.section_type != "circle":
        parts.append(
            f'<text x="{cx - bw*0.5 - 14:.1f}" y="{cy:.1f}" text-anchor="middle" font-size="11" fill="#334155" '
            f'transform="rotate(-90 {cx - bw*0.5 - 14:.1f} {cy:.1f})">h={int(round(det.h_mm))}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def _render_scatter_svg(result: ClusteringResult, mark_colors: Dict[str, str]) -> str:
    w, h = 540, 340
    pl, pr, pt, pb = 62, 24, 24, 48
    pw, ph = w - pl - pr, h - pt - pb

    xs = [a.asx for a in result.assignments]
    ys = [a.asy for a in result.assignments]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    dx = max(xmax - xmin, 100.0)
    dy = max(ymax - ymin, 100.0)
    xmin -= dx * 0.08
    xmax += dx * 0.08
    ymin -= dy * 0.08
    ymax += dy * 0.08

    def sx(v: float) -> float:
        return pl + (v - xmin) / (xmax - xmin) * pw

    def sy(v: float) -> float:
        return pt + ph - (v - ymin) / (ymax - ymin) * ph

    parts = [f'<svg viewBox="0 0 {w} {h}" class="chart-svg">']
    # Grid lines
    for i in range(5):
        gx = pl + pw * i / 4
        gy = pt + ph * i / 4
        xv = xmin + (xmax - xmin) * i / 4
        yv = ymax - (ymax - ymin) * i / 4
        parts.append(f'<line x1="{gx:.1f}" y1="{pt}" x2="{gx:.1f}" y2="{pt+ph}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<line x1="{pl}" y1="{gy:.1f}" x2="{pl+pw}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{gx:.1f}" y="{pt+ph+16}" text-anchor="middle" font-size="10" fill="#64748b">{xv:.0f}</text>')
        parts.append(f'<text x="{pl-8}" y="{gy+3:.1f}" text-anchor="end" font-size="10" fill="#64748b">{yv:.0f}</text>')

    parts.append(f'<rect x="{pl}" y="{pt}" width="{pw}" height="{ph}" fill="none" stroke="#94a3b8" stroke-width="1.2"/>')
    parts.append(f'<text x="{pl+pw/2:.1f}" y="{h-8}" text-anchor="middle" font-size="12" fill="#334155">Asx (B边单边纵筋, mm²)</text>')
    parts.append(f'<text x="16" y="{pt+ph/2:.1f}" text-anchor="middle" font-size="12" fill="#334155" transform="rotate(-90 16 {pt+ph/2:.1f})">Asy (H边单边纵筋, mm²)</text>')

    # Points
    for a in result.assignments:
        c = mark_colors.get(a.mark, "#2563eb")
        tip = html_lib.escape(f"{a.col_id} ({a.section_label}) -> {a.mark} | Asx={a.asx}, Asy={a.asy}, Asv={max(a.asvx,a.asvy)}")
        parts.append(
            f'<circle cx="{sx(a.asx):.1f}" cy="{sy(a.asy):.1f}" r="4.2" fill="{c}" fill-opacity="0.72" stroke="#fff" stroke-width="0.6">'
            f'<title>{tip}</title></circle>'
        )

    # Envelope stars per cluster
    for cl in result.clusters:
        c = mark_colors.get(cl.mark, "#2563eb")
        ex, ey = sx(cl.asx_env), sy(cl.asy_env)
        parts.append(
            f'<rect x="{ex-5:.1f}" y="{ey-5:.1f}" width="10" height="10" fill="{c}" stroke="#0f172a" stroke-width="1.3">'
            f'<title>{html_lib.escape(cl.mark)} 包络点: Asx={cl.asx_env}, Asy={cl.asy_env}</title></rect>'
        )
        parts.append(f'<text x="{ex+7:.1f}" y="{ey-6:.1f}" font-size="10" font-weight="700" fill="#0f172a">{html_lib.escape(cl.mark)}</text>')

    parts.append("</svg>")
    return "".join(parts)


def _render_plan_svg(result: ClusteringResult, mark_colors: Dict[str, str]) -> Optional[str]:
    pts = [a for a in result.assignments if a.x_mm is not None and a.y_mm is not None]
    if not pts:
        return None

    w, h = 540, 340
    pad = 36.0
    xs = [a.x_mm for a in pts if a.x_mm is not None]
    ys = [a.y_mm for a in pts if a.y_mm is not None]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    dx = max(xmax - xmin, 1000.0)
    dy = max(ymax - ymin, 1000.0)
    scale = min((w - 2 * pad) / dx, (h - 2 * pad) / dy)
    ox = (w - dx * scale) * 0.5
    oy = (h - dy * scale) * 0.5

    parts = [f'<svg viewBox="0 0 {w} {h}" class="chart-svg">']
    parts.append(f'<rect x="1" y="1" width="{w-2}" height="{h-2}" rx="8" fill="#f8fafc" stroke="#e2e8f0"/>')
    for a in pts:
        px = ox + (a.x_mm - xmin) * scale
        py = h - oy - (a.y_mm - ymin) * scale
        c = mark_colors.get(a.mark, "#2563eb")
        sz = max(min(a.b_mm * scale * 1.4, 14.0), 6.0)
        tip = html_lib.escape(f"{a.col_id} | {a.section_label} | {a.mark} | Asx={a.asx} Asy={a.asy} | 余量={a.envelope_waste_pct}%")
        parts.append(
            f'<rect x="{px - sz*0.5:.1f}" y="{py - sz*0.5:.1f}" width="{sz:.1f}" height="{sz:.1f}" rx="1.5" '
            f'fill="{c}" stroke="#0f172a" stroke-width="0.6"><title>{tip}</title></rect>'
        )
    parts.append(f'<text x="{w/2:.1f}" y="{h-10}" text-anchor="middle" font-size="11" fill="#475569">柱平面分类分布图 (悬停查看柱号与配筋)</text>')
    parts.append("</svg>")
    return "".join(parts)


def export_html_report(result: ClusteringResult, out_path: Path) -> Path:
    """Export an offline interactive HTML drafting dashboard with scaled SVG cross-sections."""
    mark_colors = {cl.mark: _cluster_color(i) for i, cl in enumerate(result.clusters)}
    scatter_svg = _render_scatter_svg(result, mark_colors)
    plan_svg = _render_plan_svg(result, mark_colors)

    # Cards HTML
    card_html_list: List[str] = []
    for cl in result.clusters:
        color = mark_colors[cl.mark]
        d = cl.detailing
        sec_svg = _render_section_svg(cl, color)
        badge_ok = '<span class="badge ok">包络安全 PASS</span>' if d.satisfies_envelope else '<span class="badge warn">需人工复核</span>'
        card_html_list.append(f"""
        <div class="kz-card" style="border-top: 4px solid {color};">
          <div class="kz-head">
            <div>
              <span class="kz-mark" style="color:{color};">{html_lib.escape(cl.mark)}</span>
              <span class="kz-sec">{html_lib.escape(cl.section_label)} · {html_lib.escape(cl.concrete)}</span>
            </div>
            <div><span class="badge cnt">{cl.count} 根</span> {badge_ok}</div>
          </div>
          <div class="kz-body">
            {sec_svg}
            <div class="kz-specs">
              <div class="spec-row"><span class="lbl">16G101纵筋</span><strong>{html_lib.escape(d.pingfa_all_long)}</strong></div>
              <div class="spec-row"><span class="lbl">角筋 / b边 / h边</span><span>{html_lib.escape(d.pingfa_corner)} / {html_lib.escape(d.pingfa_b_side)} / {html_lib.escape(d.pingfa_h_side)}</span></div>
              <div class="spec-row"><span class="lbl">16G101箍筋</span><strong>{html_lib.escape(d.pingfa_stirrup)}</strong></div>
              <div class="spec-row"><span class="lbl">包络需求 (mm²)</span><span>Asc={cl.asc_env:.0f}, Asx={cl.asx_env:.0f}, Asy={cl.asy_env:.0f}, Asv={max(cl.asvx_env, cl.asvy_env):.0f}</span></div>
              <div class="spec-row"><span class="lbl">实配总面积 / ρ</span><span>{d.as_total_prov:.0f} mm² ({d.rho_long_pct:.2f}%) · ρsv={d.rsv_prov_pct:.2f}%</span></div>
              <div class="spec-row"><span class="lbl">最大轴压比 Uc</span><span>{cl.uc_max:.2f}</span></div>
              <div class="spec-row"><span class="lbl">包络均/最大余量</span><span>{cl.mean_waste_pct:.1f}% / {cl.max_waste_pct:.1f}%</span></div>
            </div>
          </div>
        </div>
        """)

    # Diagnostics rows
    diag_rows = "".join(
        f'<tr class="{"sel-row" if d.selected else ""}">'
        f'<td>{html_lib.escape(d.group_key)}</td><td>{d.k}</td><td>{d.inertia:.2f}</td>'
        f'<td>{f"{d.silhouette:.4f}" if d.silhouette is not None else "-"}</td>'
        f'<td>{d.mean_waste_pct:.2f}%</td><td>{d.max_waste_pct:.2f}%</td>'
        f'<td>{"★ 选用" if d.selected else ""}</td></tr>'
        for d in result.diagnostics
    )

    # Filter options
    mark_opts = "".join(f'<option value="{html_lib.escape(c.mark)}">{html_lib.escape(c.mark)} ({c.section_label}, {c.count}根)</option>' for c in result.clusters)
    assignments_json = json.dumps(
        [
            {
                "id": a.col_id, "floor": a.floor, "sec": a.section_label, "mark": a.mark,
                "asc": a.asc, "asx": a.asx, "asy": a.asy, "asv": max(a.asvx, a.asvy),
                "uc": a.uc, "calc": a.calc_total_as, "env": a.env_total_as, "prov": a.prov_total_as,
                "w": a.envelope_waste_pct, "color": mark_colors.get(a.mark, "#2563eb"),
            }
            for a in result.assignments
        ],
        ensure_ascii=False,
    )

    plan_panel = (
        f'<div class="panel"><h3>柱平面归并分布图</h3>{plan_svg}</div>'
        if plan_svg
        else '<div class="panel"><h3>聚类说明</h3><p class="muted">当前输入不含平面坐标 (X, Y)。传入 <code>--ydb</code> 或含 X/Y 列的 CSV/JSON 后将自动绘制柱平面颜色分布图，对应文章中 Y-GAMA / Grasshopper 平面预览效果。</p></div>'
    )

    safety_cls = "ok" if result.under_reinforced_count == 0 else "err"
    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>柱配筋 K-Means 聚类归并与平法出图报告</title>
<style>
  :root {{ --bg:#f8fafc; --card:#ffffff; --text:#0f172a; --muted:#64748b; --border:#e2e8f0; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:"Microsoft YaHei","Segoe UI",system-ui,sans-serif; background:var(--bg); color:var(--text); }}
  .wrap {{ max-width:1360px; margin:0 auto; padding:24px; }}
  h1 {{ margin:0 0 6px; font-size:24px; }}
  .sub {{ color:var(--muted); margin:0 0 20px; font-size:13px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(185px,1fr)); gap:12px; margin-bottom:22px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .kpi .k {{ font-size:12px; color:var(--muted); }}
  .kpi .v {{ font-size:24px; font-weight:700; margin-top:4px; }}
  .kpi .v.ok {{ color:#16a34a; }}
  .kpi .v.err {{ color:#dc2626; }}
  .section-title {{ font-size:17px; margin:24px 0 12px; border-left:4px solid #2563eb; padding-left:10px; }}
  .kz-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(410px,1fr)); gap:14px; }}
  .kz-card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; box-shadow:0 1px 2px rgba(15,23,42,.04); }}
  .kz-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:8px; }}
  .kz-mark {{ font-size:18px; font-weight:800; margin-right:8px; }}
  .kz-sec {{ font-size:13px; color:#334155; font-weight:600; }}
  .kz-body {{ display:flex; gap:12px; align-items:center; }}
  .sec-svg {{ flex:0 0 190px; width:190px; height:190px; }}
  .kz-specs {{ flex:1; font-size:12px; line-height:1.55; }}
  .spec-row {{ display:flex; justify-content:space-between; gap:8px; border-bottom:1px dashed #e2e8f0; padding:3px 0; }}
  .spec-row .lbl {{ color:var(--muted); white-space:nowrap; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }}
  .badge.cnt {{ background:#eff6ff; color:#1d4ed8; }}
  .badge.ok {{ background:#dcfce7; color:#15803d; }}
  .badge.warn {{ background:#fef3c7; color:#b45309; }}
  .charts {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(460px,1fr)); gap:16px; }}
  .panel {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; }}
  .panel h3 {{ margin:0 0 10px; font-size:15px; }}
  .chart-svg {{ width:100%; height:auto; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; background:var(--card); }}
  th, td {{ border:1px solid var(--border); padding:7px 9px; text-align:center; }}
  th {{ background:#1e3a5f; color:#fff; position:sticky; top:0; }}
  tr.sel-row {{ background:#ecfdf5; font-weight:600; }}
  .toolbar {{ display:flex; gap:10px; margin-bottom:10px; flex-wrap:wrap; }}
  .toolbar input, .toolbar select {{ padding:7px 10px; border:1px solid #cbd5e1; border-radius:6px; font-size:13px; }}
  .tbl-wrap {{ max-height:440px; overflow:auto; border:1px solid var(--border); border-radius:8px; }}
  .muted {{ color:var(--muted); font-size:13px; line-height:1.6; }}
  .dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>柱配筋 scikit-learn K-Means 聚类归并与 16G101-1 截面出图报告</h1>
  <p class="sub">聚类模式: <strong>{html_lib.escape(result.mode)}</strong> · 特征: <code>{html_lib.escape(', '.join(result.features_used))}</code> · 包络原则: 每类严格取最大值包络（绝不取聚类均值）</p>

  <div class="kpis">
    <div class="kpi"><div class="k">总分析柱数</div><div class="v">{result.total_columns}</div></div>
    <div class="kpi"><div class="k">归并后 KZ 柱型</div><div class="v">{result.total_clusters}</div></div>
    <div class="kpi"><div class="k">图纸压缩比</div><div class="v">{result.compression_ratio:.1f}×</div></div>
    <div class="kpi"><div class="k">平均包络余量</div><div class="v">{result.overall_mean_waste_pct:.1f}%</div></div>
    <div class="kpi"><div class="k">欠配筋柱数 (安全门禁)</div><div class="v {safety_cls}">{result.under_reinforced_count}</div></div>
  </div>

  <h2 class="section-title">1. 16G101-1 柱截面配筋大样卡片（可直接对照绘制施工图）</h2>
  <div class="kz-grid">{''.join(card_html_list)}</div>

  <h2 class="section-title">2. 聚类分布与平面可视化</h2>
  <div class="charts">
    <div class="panel"><h3>Asx – Asy 特征空间聚类分布（方形为各KZ包络点）</h3>{scatter_svg}</div>
    {plan_panel}
  </div>

  <h2 class="section-title">3. K-Means 聚类数 K 诊断表（Inertia &amp; Silhouette &amp; 余量）</h2>
  <div class="tbl-wrap" style="max-height:260px;">
    <table>
      <thead><tr><th>截面分组</th><th>K</th><th>Inertia (WCSS)</th><th>Silhouette</th><th>平均包络余量</th><th>最大包络余量</th><th>选用状态</th></tr></thead>
      <tbody>{diag_rows}</tbody>
    </table>
  </div>

  <h2 class="section-title">4. 逐柱分类归并明细</h2>
  <div class="toolbar">
    <select id="markFilter"><option value="">全部 KZ 编号</option>{mark_opts}</select>
    <input id="searchBox" type="text" placeholder="搜索柱号 / 楼层 / 截面..."/>
    <span id="countInfo" class="muted" style="align-self:center;"></span>
  </div>
  <div class="tbl-wrap">
    <table>
      <thead><tr><th>原柱号</th><th>楼层</th><th>截面</th><th>归并 KZ</th><th>Asc</th><th>Asx</th><th>Asy</th><th>Asv</th><th>Uc</th><th>计算总纵筋</th><th>包络总纵筋</th><th>实配总纵筋</th><th>包络余量</th></tr></thead>
      <tbody id="assignBody"></tbody>
    </table>
  </div>
</div>
<script>
const ROWS = {assignments_json};
const body = document.getElementById('assignBody');
const markSel = document.getElementById('markFilter');
const qInput = document.getElementById('searchBox');
const info = document.getElementById('countInfo');
function render() {{
  const m = markSel.value;
  const q = qInput.value.trim().toLowerCase();
  const filtered = ROWS.filter(r => (!m || r.mark === m) && (!q || (r.id + ' ' + r.floor + ' ' + r.sec + ' ' + r.mark).toLowerCase().includes(q)));
  info.textContent = `显示 ${{filtered.length}} / ${{ROWS.length}} 根柱`;
  body.innerHTML = filtered.map(r => `<tr>
    <td>${{r.id}}</td><td>${{r.floor}}</td><td>${{r.sec}}</td>
    <td><span class="dot" style="background:${{r.color}}"></span><strong>${{r.mark}}</strong></td>
    <td>${{r.asc}}</td><td>${{r.asx}}</td><td>${{r.asy}}</td><td>${{r.asv}}</td><td>${{r.uc}}</td>
    <td>${{r.calc}}</td><td>${{r.env}}</td><td>${{r.prov}}</td><td>${{r.w}}%</td>
  </tr>`).join('');
}}
markSel.addEventListener('change', render);
qInput.addEventListener('input', render);
render();
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# 4. High-Res Matplotlib PNG Overview
# ---------------------------------------------------------------------------
def export_overview_png(result: ClusteringResult, out_path: Path) -> Path:
    """Export a clean multi-panel PNG overview chart for reports and calculation books."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    has_coords = any(a.x_mm is not None and a.y_mm is not None for a in result.assignments)
    ncols = 3 if has_coords else 2
    fig, axes = plt.subplots(1, ncols, figsize=(6.2 * ncols, 5.2), dpi=180)
    mark_colors = {cl.mark: _cluster_color(i) for i, cl in enumerate(result.clusters)}

    # Panel 1: Asx vs Asy scatter
    ax1 = axes[0]
    for cl in result.clusters:
        pts = [a for a in result.assignments if a.mark == cl.mark]
        color = mark_colors[cl.mark]
        ax1.scatter(
            [p.asx for p in pts],
            [p.asy for p in pts],
            s=36,
            alpha=0.75,
            color=color,
            edgecolors="white",
            linewidths=0.4,
            label=f"{cl.mark} ({cl.count})",
        )
        ax1.scatter([cl.asx_env], [cl.asy_env], s=90, marker="s", color=color, edgecolors="#0f172a", linewidths=1.0, zorder=5)
    ax1.set_title("Asx - Asy 聚类分布 (方块=包络点)", fontsize=11, fontweight="bold")
    ax1.set_xlabel("Asx (mm²)")
    ax1.set_ylabel("Asy (mm²)")
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.legend(fontsize=8, loc="best", ncol=2 if len(result.clusters) > 6 else 1)

    # Panel 2: KZ counts & waste %
    ax2 = axes[1]
    marks = [c.mark for c in result.clusters]
    counts = [c.count for c in result.clusters]
    wastes = [c.mean_waste_pct for c in result.clusters]
    colors = [mark_colors[m] for m in marks]
    x_pos = range(len(marks))
    bars = ax2.bar(x_pos, counts, color=colors, alpha=0.85, width=0.58)
    ax2.set_xticks(list(x_pos))
    ax2.set_xticklabels(marks, rotation=30 if len(marks) > 6 else 0, fontsize=9)
    ax2.set_ylabel("归并柱数 (根)")
    ax2.set_title("各 KZ 柱型数量与平均包络余量", fontsize=11, fontweight="bold")
    ax2.grid(True, axis="y", linestyle="--", alpha=0.35)
    for b, cnt in zip(bars, counts):
        ax2.text(b.get_x() + b.get_width() * 0.5, cnt, str(cnt), ha="center", va="bottom", fontsize=8)

    ax2b = ax2.twinx()
    ax2b.plot(list(x_pos), wastes, color="#0f172a", marker="o", linewidth=1.6, label="均余量(%)")
    ax2b.set_ylabel("平均包络余量 (%)")
    ax2b.set_ylim(0, max(max(wastes, default=10.0) * 1.35, 20.0))

    # Panel 3: Plan distribution (if coords exist)
    if has_coords:
        ax3 = axes[2]
        for cl in result.clusters:
            pts = [a for a in result.assignments if a.mark == cl.mark and a.x_mm is not None and a.y_mm is not None]
            if not pts:
                continue
            ax3.scatter(
                [p.x_mm / 1000.0 for p in pts],
                [p.y_mm / 1000.0 for p in pts],
                s=42,
                marker="s",
                color=mark_colors[cl.mark],
                edgecolors="#0f172a",
                linewidths=0.4,
                label=cl.mark,
            )
        ax3.set_aspect("equal", adjustable="datalim")
        ax3.set_title("柱平面归并分布图 (m)", fontsize=11, fontweight="bold")
        ax3.set_xlabel("X (m)")
        ax3.set_ylabel("Y (m)")
        ax3.grid(True, linestyle="--", alpha=0.35)

    fig.suptitle(
        f"柱配筋 K-Means 归并总览: {result.total_columns}根 -> {result.total_clusters}种KZ | 平均包络余量 {result.overall_mean_waste_pct:.1f}%",
        fontsize=13,
        fontweight="bold",
    )
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_path), dpi=180)
    plt.close(fig)
    return out_path
