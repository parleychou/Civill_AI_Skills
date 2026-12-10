"""Proactive CAD cross-section & reinforcement extractor (DXF + live AutoCAD COM)."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

# Default Chinese & English CAD layer keywords
CONCRETE_LAYER_KEYWORDS = (
    "conc", "outline", "contour", "col", "column", "wall", "pier", "section",
    "zhu-l", "截面", "柱", "墙", "轮廓", "混凝土", "边线",
)
HOLE_LAYER_KEYWORDS = (
    "hole", "opening", "duct", "void", "cavity", "洞", "开洞", "孔",
)
REBAR_LAYER_KEYWORDS = (
    "rebar", "steel", "bar", "gj", "lon", "d0", "钢筋", "纵筋", "配筋", "主筋",
)
STIRRUP_LAYER_KEYWORDS = (
    "stirrup", "hoop", "tie", "gujin", "箍筋", "拉筋",
)


def _layer_matches(layer: str, keywords: Sequence[str]) -> bool:
    low = (layer or "").strip().lower()
    return any(k in low for k in keywords)


def _polygon_signed_area(pts: Sequence[Sequence[float]]) -> float:
    arr = np.asarray(pts, dtype=np.float64)
    if len(arr) < 3:
        return 0.0
    x, y = arr[:, 0], arr[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _ensure_ccw(pts: Sequence[Sequence[float]]) -> List[List[float]]:
    cleaned: List[List[float]] = []
    for p in pts:
        pt = [float(p[0]), float(p[1])]
        if not cleaned or math.hypot(pt[0] - cleaned[-1][0], pt[1] - cleaned[-1][1]) > 1e-6:
            cleaned.append(pt)
    if len(cleaned) > 1 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= 1e-6:
        cleaned.pop()
    if _polygon_signed_area(cleaned) < 0.0:
        cleaned.reverse()
    return cleaned


def _point_in_polygon(px: float, py: float, poly: Sequence[Sequence[float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    x1, y1 = poly[-1]
    for x2, y2 in poly:
        if ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / ((y2 - y1) + 1e-18) + x1):
            inside = not inside
        x1, y1 = x2, y2
    return inside


def _bulge_arc_points(
    p1: Tuple[float, float], p2: Tuple[float, float], bulge: float, n_arc: int = 8
) -> List[List[float]]:
    """Discretize a DXF polyline bulge arc segment between p1 and p2 (excluding p2)."""
    if abs(bulge) < 1e-8:
        return [[p1[0], p1[1]]]
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-9:
        return [[p1[0], p1[1]]]
    theta = 4.0 * math.atan(bulge)
    r = chord / (2.0 * abs(math.sin(theta / 2.0)))
    # Midpoint and perpendicular
    mx, my = 0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1])
    nx, ny = -dy / chord, dx / chord
    # Signed distance from chord midpoint to arc center
    d = r * math.cos(theta / 2.0) * (1.0 if bulge > 0 else -1.0)
    cx, cy = mx + d * nx, my + d * ny
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    segs = max(4, int(math.ceil(abs(theta) / (math.pi / n_arc))))
    pts = []
    for k in range(segs):
        ang = a1 + theta * (k / segs)
        pts.append([cx + r * math.cos(ang), cy + r * math.sin(ang)])
    return pts


def parse_cad_annotations(texts: Sequence[str]) -> Dict[str, Any]:
    """
    Parse concrete grade, rebar grade, and default rebar diameter from CAD TEXT/MTEXT strings.
    Examples supported:
      - "C60 / 19C25 HRB400"
      - "KZ-12 混凝土C40 纵筋18%%13225"
      - "4Φ22 + 12Φ20"
    """
    joined = " | ".join(t.strip() for t in texts if t and t.strip())
    info: Dict[str, Any] = {
        "concrete_grade": None,
        "rebar_grade": None,
        "inferred_diameter_mm": None,
        "member_name": None,
        "raw_texts": [t.strip() for t in texts if t and t.strip()],
    }

    # Member tag (e.g., KZ-12, YBZ-3, QZ1)
    m_mem = re.search(r"\b((?:KZ|QZ|YBZ|GBZ|AZ|LZ|Z|COL|PIER)[-_\s]?\d+[A-Za-z]?)\b", joined, re.IGNORECASE)
    if m_mem:
        info["member_name"] = m_mem.group(1).replace(" ", "")

    # Concrete grade C15..C80 (avoid matching rebar like 18C25 by negative lookbehind on digit)
    m_conc = re.search(r"(?<![0-9A-Za-z])C(15|20|25|30|35|40|45|50|55|60|65|70|75|80)\b", joined, re.IGNORECASE)
    if m_conc:
        info["concrete_grade"] = f"C{m_conc.group(1)}"

    # Rebar grade (including seismic grades HRB400E / HRB500E / HRBF400E / HRBF500E)
    m_rgrade = re.search(
        r"\b(HPB300|HRBF?335|HRBF?400E?|RRB400|HRBF?500E?)\b",
        joined,
        re.IGNORECASE,
    )
    if m_rgrade:
        info["rebar_grade"] = m_rgrade.group(1).upper()

    # Rebar diameter notation (ordered by specificity to avoid grid-axis false positives like B18/D12):
    #   1) Explicit CAD rebar symbols: 18%%13225, %%13325, 16Φ22, Φ20, %%c25
    #   2) Count-prefixed letter grade: 19C25, 4B22, 12D20, 4T25, 8E25
    #   3) Spacing notation: C25@150, Φ22@200, D20@150
    diam_patterns = [
        r"(?:\d+\s*)?(?:%%13[0123]|%%160|%%c|Φ|φ|ø|Ø)\s*(\d{1,2})(?!\d)",
        r"(?<![A-Za-z0-9-])\d+[CBETD](\d{1,2})(?!\d)",
        r"(?<![0-9A-Za-z])[CBETD]\s*(\d{1,2})\s*@\s*\d+",
    ]
    found_diams: List[float] = []
    for pat in diam_patterns:
        for m in re.finditer(pat, joined):
            val = int(m.group(1))
            full_tok = m.group(0).upper()
            if 8 <= val <= 40:
                found_diams.append(float(val))
                # Infer rebar grade from symbol if absent
                if info["rebar_grade"] is None:
                    if "%%133" in full_tok:
                        info["rebar_grade"] = "HRB500"
                    elif "%%132" in full_tok or "%%160" in full_tok or re.search(r"\d+\s*C\d+", full_tok):
                        info["rebar_grade"] = "HRB400"
                    elif "%%131" in full_tok:
                        info["rebar_grade"] = "HRB335"
                    elif "%%130" in full_tok:
                        info["rebar_grade"] = "HPB300"
        if found_diams:
            break

    if found_diams:
        info["inferred_diameter_mm"] = found_diams[0]

    return info


def _parse_dxf_ascii_fallback(dxf_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    """
    Lightweight pure-Python ASCII DXF ENTITIES parser supporting LWPOLYLINE, CIRCLE,
    POINT, INSERT, TEXT, MTEXT when `ezdxf` is not installed.
    """
    raw_lines = dxf_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    pairs: List[Tuple[int, str]] = []
    i = 0
    while i + 1 < len(raw_lines):
        try:
            code = int(raw_lines[i].strip())
        except ValueError:
            i += 1
            continue
        val = raw_lines[i + 1].strip()
        pairs.append((code, val))
        i += 2

    entities: Dict[str, List[Dict[str, Any]]] = {
        "polylines": [],
        "circles": [],
        "points": [],
        "inserts": [],
        "texts": [],
    }

    in_entities = False
    idx = 0
    n = len(pairs)
    while idx < n:
        code, val = pairs[idx]
        if code == 2 and val == "ENTITIES":
            in_entities = True
            idx += 1
            continue
        if in_entities and code == 0 and val == "ENDSEC":
            break
        if not in_entities:
            idx += 1
            continue

        if code == 0:
            etype = val.upper()
            idx += 1
            ent_pairs: List[Tuple[int, str]] = []
            while idx < n and pairs[idx][0] != 0:
                ent_pairs.append(pairs[idx])
                idx += 1

            layer = next((v for c, v in ent_pairs if c == 8), "0")
            if etype == "LWPOLYLINE":
                verts: List[Tuple[float, float, float]] = []
                cur_x: Optional[float] = None
                cur_y: Optional[float] = None
                cur_b: float = 0.0
                flags = 0
                for c, v in ent_pairs:
                    if c == 70:
                        flags = int(float(v))
                    elif c == 10:
                        if cur_x is not None and cur_y is not None:
                            verts.append((cur_x, cur_y, cur_b))
                        cur_x = float(v)
                        cur_y = None
                        cur_b = 0.0
                    elif c == 20:
                        cur_y = float(v)
                    elif c == 42:
                        cur_b = float(v)
                if cur_x is not None and cur_y is not None:
                    verts.append((cur_x, cur_y, cur_b))

                is_closed = bool(flags & 1)
                if len(verts) >= 3:
                    pts: List[List[float]] = []
                    for k in range(len(verts)):
                        x1, y1, b1 = verts[k]
                        x2, y2, _ = verts[(k + 1) % len(verts)]
                        if k == len(verts) - 1 and not is_closed:
                            pts.append([x1, y1])
                        else:
                            pts.extend(_bulge_arc_points((x1, y1), (x2, y2), b1))
                    if is_closed or math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1.0:
                        entities["polylines"].append({"layer": layer, "points": _ensure_ccw(pts)})

            elif etype == "CIRCLE":
                cx = float(next((v for c, v in ent_pairs if c == 10), 0.0))
                cy = float(next((v for c, v in ent_pairs if c == 20), 0.0))
                r = float(next((v for c, v in ent_pairs if c == 40), 0.0))
                entities["circles"].append({"layer": layer, "center": [cx, cy], "radius": r})

            elif etype == "POINT":
                px = float(next((v for c, v in ent_pairs if c == 10), 0.0))
                py = float(next((v for c, v in ent_pairs if c == 20), 0.0))
                entities["points"].append({"layer": layer, "xy": [px, py]})

            elif etype == "INSERT":
                px = float(next((v for c, v in ent_pairs if c == 10), 0.0))
                py = float(next((v for c, v in ent_pairs if c == 20), 0.0))
                bname = next((v for c, v in ent_pairs if c == 2), "")
                entities["inserts"].append({"layer": layer, "xy": [px, py], "block": bname})

            elif etype in ("TEXT", "MTEXT"):
                txt = "".join(v for c, v in ent_pairs if c in (1, 3))
                entities["texts"].append({"layer": layer, "text": txt})
        else:
            idx += 1
    return entities


def _parse_dxf_with_ezdxf(dxf_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    import ezdxf

    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    entities: Dict[str, List[Dict[str, Any]]] = {
        "polylines": [],
        "circles": [],
        "points": [],
        "inserts": [],
        "texts": [],
    }
    for e in msp:
        etype = e.dxftype()
        layer = getattr(e.dxf, "layer", "0")
        if etype == "LWPOLYLINE":
            raw = list(e.get_points("xyb"))
            if len(raw) >= 3:
                is_closed = bool(e.closed)
                pts: List[List[float]] = []
                for k in range(len(raw)):
                    x1, y1, b1 = raw[k]
                    x2, y2, _ = raw[(k + 1) % len(raw)]
                    if k == len(raw) - 1 and not is_closed:
                        pts.append([float(x1), float(y1)])
                    else:
                        pts.extend(_bulge_arc_points((float(x1), float(y1)), (float(x2), float(y2)), float(b1)))
                if is_closed or math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1.0:
                    entities["polylines"].append({"layer": layer, "points": _ensure_ccw(pts)})
        elif etype == "POLYLINE" and e.is_2d_polyline:
            raw_pts = [[float(v.dxf.location.x), float(v.dxf.location.y)] for v in e.vertices]
            if len(raw_pts) >= 3 and (e.is_closed or math.hypot(raw_pts[0][0] - raw_pts[-1][0], raw_pts[0][1] - raw_pts[-1][1]) < 1.0):
                entities["polylines"].append({"layer": layer, "points": _ensure_ccw(raw_pts)})
        elif etype == "CIRCLE":
            c = e.dxf.center
            entities["circles"].append({
                "layer": layer,
                "center": [float(c.x), float(c.y)],
                "radius": float(e.dxf.radius),
            })
        elif etype == "POINT":
            loc = e.dxf.location
            entities["points"].append({"layer": layer, "xy": [float(loc.x), float(loc.y)]})
        elif etype == "INSERT":
            loc = e.dxf.insert
            entities["inserts"].append({
                "layer": layer,
                "xy": [float(loc.x), float(loc.y)],
                "block": str(e.dxf.name),
            })
        elif etype == "TEXT":
            entities["texts"].append({"layer": layer, "text": str(e.dxf.text)})
        elif etype == "MTEXT":
            entities["texts"].append({"layer": layer, "text": str(e.plain_text())})
    return entities


def classify_cad_entities_to_section(
    entities: Dict[str, List[Dict[str, Any]]],
    unit_scale: float = 1.0,
    concrete_grade: Optional[str] = None,
    rebar_grade: Optional[str] = None,
    default_rebar_diameter_mm: Optional[float] = None,
    prefer_annotation_diameter: bool = False,
    rebar_radius_range_mm: Tuple[float, float] = (3.5, 26.0),
    concrete_layer: Optional[str] = None,
    hole_layer: Optional[str] = None,
    rebar_layer: Optional[str] = None,
    mesh_size: float = 75.0,
) -> Dict[str, Any]:
    """
    Classify raw CAD geometry + annotations into standardized GB/T 50010 SectionConfig JSON.
    """
    scale = float(unit_scale)
    ann = parse_cad_annotations([t["text"] for t in entities.get("texts", [])])
    warnings_list: List[str] = []

    eff_conc_grade = concrete_grade or ann["concrete_grade"] or "C40"
    eff_rebar_grade = rebar_grade or ann["rebar_grade"] or "HRB400"
    eff_diam = default_rebar_diameter_mm or ann["inferred_diameter_mm"] or 25.0

    # Scale polylines & circles to mm
    polys = []
    for p in entities.get("polylines", []):
        pts = [[pt[0] * scale, pt[1] * scale] for pt in p["points"]]
        area = abs(_polygon_signed_area(pts))
        if area > 1.0:
            polys.append({"layer": p["layer"], "points": _ensure_ccw(pts), "area": area})

    circles = []
    for c in entities.get("circles", []):
        cx, cy = c["center"][0] * scale, c["center"][1] * scale
        r = c["radius"] * scale
        circles.append({"layer": c["layer"], "center": [cx, cy], "radius": r, "area": math.pi * r * r})

    # 1) Determine outer concrete boundary (largest concrete-layer or overall largest non-hole/non-rebar contour)
    outer_candidates = []
    for p in polys:
        is_conc = (concrete_layer and p["layer"].lower() == concrete_layer.lower()) or _layer_matches(p["layer"], CONCRETE_LAYER_KEYWORDS)
        is_hole = (hole_layer and p["layer"].lower() == hole_layer.lower()) or _layer_matches(p["layer"], HOLE_LAYER_KEYWORDS)
        is_rebar_or_stirrup = (
            (rebar_layer and p["layer"].lower() == rebar_layer.lower())
            or _layer_matches(p["layer"], REBAR_LAYER_KEYWORDS)
            or _layer_matches(p["layer"], STIRRUP_LAYER_KEYWORDS)
        )
        if not is_hole and not is_rebar_or_stirrup:
            outer_candidates.append(("polygon", p["area"], is_conc, p))
    for c in circles:
        is_rebar_layer = (rebar_layer and c["layer"].lower() == rebar_layer.lower()) or _layer_matches(c["layer"], REBAR_LAYER_KEYWORDS)
        is_hole = (hole_layer and c["layer"].lower() == hole_layer.lower()) or _layer_matches(c["layer"], HOLE_LAYER_KEYWORDS)
        is_conc = (concrete_layer and c["layer"].lower() == concrete_layer.lower()) or _layer_matches(c["layer"], CONCRETE_LAYER_KEYWORDS)
        if not is_rebar_layer and not is_hole and c["radius"] > rebar_radius_range_mm[1]:
            outer_candidates.append(("circle", c["area"], is_conc, c))

    if not outer_candidates:
        raise ValueError("No valid outer concrete section contour found in CAD entities.")

    # Prefer largest area among concrete-layer matches if present; otherwise overall largest
    conc_only = [x for x in outer_candidates if x[2]]
    outer_pick = max(conc_only if conc_only else outer_candidates, key=lambda x: x[1])
    outer_kind, _, _, outer_obj = outer_pick

    outer_polygon: Optional[List[List[float]]] = None
    outer_circle: Optional[Dict[str, Any]] = None
    if outer_kind == "polygon":
        outer_polygon = outer_obj["points"]
    else:
        outer_circle = {"center": outer_obj["center"], "radius": outer_obj["radius"]}

    def _inside_outer(x: float, y: float) -> bool:
        if outer_polygon is not None:
            return _point_in_polygon(x, y, outer_polygon)
        assert outer_circle is not None
        cx, cy = outer_circle["center"]
        return math.hypot(x - cx, y - cy) <= outer_circle["radius"] + 1e-3

    def _poly_inside_outer(pts: Sequence[Sequence[float]]) -> bool:
        if not pts:
            return False
        inside_cnt = sum(1 for pt in pts if _inside_outer(pt[0], pt[1]))
        return inside_cnt > len(pts) / 2.0

    # 2) Identify holes & rebars (explicitly ignore stirrups / rebar polylines so core is not hollowed out)
    holes: List[Dict[str, Any]] = []
    rebar_coords: List[List[float]] = []
    rebar_diams: List[float] = []

    for p in polys:
        if outer_kind == "polygon" and p is outer_obj:
            continue
        is_rebar_or_stirrup = (
            (rebar_layer and p["layer"].lower() == rebar_layer.lower())
            or _layer_matches(p["layer"], REBAR_LAYER_KEYWORDS)
            or _layer_matches(p["layer"], STIRRUP_LAYER_KEYWORDS)
        )
        if is_rebar_or_stirrup:
            continue
        is_hole = (hole_layer and p["layer"].lower() == hole_layer.lower()) or _layer_matches(p["layer"], HOLE_LAYER_KEYWORDS)
        if is_hole or _poly_inside_outer(p["points"]):
            holes.append({"type": "polygon", "points": p["points"]})

    r_min, r_max = rebar_radius_range_mm
    symbolic_mismatch_flagged = False
    for c in circles:
        if outer_kind == "circle" and c is outer_obj:
            continue
        cx, cy = c["center"]
        r = c["radius"]
        is_rebar = (rebar_layer and c["layer"].lower() == rebar_layer.lower()) or _layer_matches(c["layer"], REBAR_LAYER_KEYWORDS)
        is_hole = (hole_layer and c["layer"].lower() == hole_layer.lower()) or _layer_matches(c["layer"], HOLE_LAYER_KEYWORDS)

        if is_rebar or (not is_hole and r_min <= r <= r_max and _inside_outer(cx, cy)):
            rebar_coords.append([cx, cy])
            drawn_d = 2.0 * r
            if default_rebar_diameter_mm is not None:
                rebar_diams.append(float(default_rebar_diameter_mm))
            elif prefer_annotation_diameter and ann["inferred_diameter_mm"] is not None:
                rebar_diams.append(float(ann["inferred_diameter_mm"]))
            elif 8.0 <= drawn_d <= 40.0:
                if (
                    ann["inferred_diameter_mm"] is not None
                    and abs(drawn_d - float(ann["inferred_diameter_mm"])) > 2.0
                    and not symbolic_mismatch_flagged
                ):
                    warnings_list.append(
                        f"Drawn rebar circle diameter ({drawn_d:.1f} mm) differs from CAD annotation "
                        f"({ann['inferred_diameter_mm']:.1f} mm); pass --rebar-diameter or "
                        f"prefer_annotation_diameter=True if circles are symbolic."
                    )
                    symbolic_mismatch_flagged = True
                rebar_diams.append(round(drawn_d, 2))
            else:
                rebar_diams.append(float(eff_diam))
        elif is_hole or (r > r_max and _inside_outer(cx, cy)):
            holes.append({"type": "circle", "center": [cx, cy], "radius": r})

    # Also capture rebar POINTS and block INSERTS on rebar layers
    for pt in entities.get("points", []):
        px, py = pt["xy"][0] * scale, pt["xy"][1] * scale
        if _inside_outer(px, py):
            rebar_coords.append([px, py])
            rebar_diams.append(float(eff_diam))

    for ins in entities.get("inserts", []):
        px, py = ins["xy"][0] * scale, ins["xy"][1] * scale
        is_rebar_blk = (
            (rebar_layer and ins["layer"].lower() == rebar_layer.lower())
            or _layer_matches(ins["layer"], REBAR_LAYER_KEYWORDS)
            or _layer_matches(ins.get("block", ""), REBAR_LAYER_KEYWORDS)
        )
        if is_rebar_blk and _inside_outer(px, py):
            rebar_coords.append([px, py])
            rebar_diams.append(float(eff_diam))

    # Deduplicate overlapping rebar points (within 2 mm)
    dedup_coords: List[List[float]] = []
    dedup_diams: List[float] = []
    for xy, d in zip(rebar_coords, rebar_diams):
        if all(math.hypot(xy[0] - q[0], xy[1] - q[1]) > 2.0 for q in dedup_coords):
            dedup_coords.append([round(xy[0], 3), round(xy[1], 3)])
            dedup_diams.append(d)

    cfg: Dict[str, Any] = {
        "name": ann["member_name"] or "CAD_Extracted_Section",
        "source": "CAD",
        "concrete": {"grade": eff_conc_grade},
        "holes": holes,
        "rebars": {
            "grade": eff_rebar_grade,
            "coords": dedup_coords,
            "diameters_mm": dedup_diams,
        },
        "options": {
            "mesh_size": float(mesh_size),
            "curvature_elements_per_2pi": 32,
            "use_plastic_centroid": False,
            "gamma_RE": 1.0,
            "axial_cap_factor": None,
        },
        "cad_meta": {
            "annotations": ann,
            "rebar_count": len(dedup_coords),
            "hole_count": len(holes),
            "warnings": warnings_list,
        },
    }
    if outer_polygon is not None:
        cfg["outer_polygon"] = outer_polygon
    if outer_circle is not None:
        cfg["outer_circle"] = outer_circle
    return cfg


def extract_from_dxf(
    dxf_path: str | Path,
    unit_scale: float = 1.0,
    concrete_grade: Optional[str] = None,
    rebar_grade: Optional[str] = None,
    default_rebar_diameter_mm: Optional[float] = None,
    prefer_annotation_diameter: bool = False,
    concrete_layer: Optional[str] = None,
    hole_layer: Optional[str] = None,
    rebar_layer: Optional[str] = None,
    mesh_size: float = 75.0,
) -> Dict[str, Any]:
    """
    Proactively extract concrete section geometry, openings, and longitudinal rebars
    from a CAD DXF file. Uses `ezdxf` if installed, gracefully falling back to the
    built-in ASCII DXF parser on missing `ezdxf` or non-standard DXF structure errors.
    """
    p = Path(dxf_path)
    if not p.exists():
        raise FileNotFoundError(f"DXF file not found: {p}")

    fallback_reason: Optional[str] = None
    try:
        entities = _parse_dxf_with_ezdxf(p)
        parser_used = "ezdxf"
    except ImportError:
        entities = _parse_dxf_ascii_fallback(p)
        parser_used = "builtin_ascii_dxf"
    except Exception as exc:
        entities = _parse_dxf_ascii_fallback(p)
        parser_used = "builtin_ascii_dxf"
        fallback_reason = f"ezdxf failed ({type(exc).__name__}: {exc}); fell back to built-in ASCII DXF parser."

    cfg = classify_cad_entities_to_section(
        entities=entities,
        unit_scale=unit_scale,
        concrete_grade=concrete_grade,
        rebar_grade=rebar_grade,
        default_rebar_diameter_mm=default_rebar_diameter_mm,
        prefer_annotation_diameter=prefer_annotation_diameter,
        concrete_layer=concrete_layer,
        hole_layer=hole_layer,
        rebar_layer=rebar_layer,
        mesh_size=mesh_size,
    )
    if fallback_reason:
        cfg["cad_meta"]["warnings"].append(fallback_reason)
    cfg["source"] = f"DXF:{p.name} ({parser_used})"
    return cfg


def extract_from_autocad_com(
    selection_only: bool = True,
    unit_scale: float = 1.0,
    concrete_grade: Optional[str] = None,
    rebar_grade: Optional[str] = None,
    default_rebar_diameter_mm: Optional[float] = None,
    prefer_annotation_diameter: bool = False,
    concrete_layer: Optional[str] = None,
    hole_layer: Optional[str] = None,
    rebar_layer: Optional[str] = None,
    mesh_size: float = 75.0,
) -> Dict[str, Any]:
    """
    Connect to a live running AutoCAD session on Windows via COM ActiveX and extract
    cross-section contours, holes, rebars, and annotations directly from the active drawing.
    """
    try:
        import win32com.client  # type: ignore
        acad = win32com.client.GetActiveObject("AutoCAD.Application")
    except Exception:
        try:
            import comtypes.client  # type: ignore
            acad = comtypes.client.GetActiveObject("AutoCAD.Application")
        except Exception as exc:
            raise RuntimeError(
                "Unable to attach to a running AutoCAD COM instance. Ensure AutoCAD is open on Windows "
                "with `pywin32` or `comtypes` installed, or export the drawing to DXF and use extract_from_dxf()."
            ) from exc

    doc = acad.ActiveDocument
    entities: Dict[str, List[Dict[str, Any]]] = {
        "polylines": [],
        "circles": [],
        "points": [],
        "inserts": [],
        "texts": [],
    }

    container = doc.ModelSpace
    if selection_only:
        try:
            ss = doc.PickfirstSelectionSet
            if ss.Count > 0:
                container = ss
            else:
                ss2 = doc.ActiveSelectionSet
                if ss2.Count > 0:
                    container = ss2
        except Exception:
            container = doc.ModelSpace

    for ent in container:
        obj_name = str(getattr(ent, "ObjectName", ""))
        layer = str(getattr(ent, "Layer", "0"))
        if obj_name in ("AcDbPolyline", "AcDb2dPolyline"):
            coords = list(ent.Coordinates)
            step = 2 if obj_name == "AcDbPolyline" else 3
            raw_pts = [(float(coords[k]), float(coords[k + 1])) for k in range(0, len(coords) - step + 1, step)]
            is_closed = bool(getattr(ent, "Closed", False))
            if len(raw_pts) == 2 and is_closed:
                # AutoCAD DONUT rebar dot: 2-vertex closed polyline with |bulge| >= 0.5
                try:
                    b0 = abs(float(ent.GetBulge(0)))
                except Exception:
                    b0 = 0.0
                if b0 >= 0.5:
                    cx = 0.5 * (raw_pts[0][0] + raw_pts[1][0])
                    cy = 0.5 * (raw_pts[0][1] + raw_pts[1][1])
                    cw = float(getattr(ent, "ConstantWidth", 0.0) or 0.0)
                    chord = math.hypot(raw_pts[1][0] - raw_pts[0][0], raw_pts[1][1] - raw_pts[0][1])
                    entities["circles"].append({
                        "layer": layer,
                        "center": [cx, cy],
                        "radius": max(0.5 * (chord + cw), 6.0),
                    })
            elif len(raw_pts) >= 3:
                pts: List[List[float]] = []
                for idx_v in range(len(raw_pts)):
                    p1 = raw_pts[idx_v]
                    p2 = raw_pts[(idx_v + 1) % len(raw_pts)]
                    if idx_v == len(raw_pts) - 1 and not is_closed:
                        pts.append([p1[0], p1[1]])
                    else:
                        bulge = 0.0
                        try:
                            bulge = float(ent.GetBulge(idx_v))
                        except Exception:
                            bulge = 0.0
                        pts.extend(_bulge_arc_points(p1, p2, bulge))
                if is_closed or math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1.0:
                    entities["polylines"].append({"layer": layer, "points": _ensure_ccw(pts)})
        elif obj_name == "AcDbCircle":
            c = ent.Center
            entities["circles"].append({
                "layer": layer,
                "center": [float(c[0]), float(c[1])],
                "radius": float(ent.Radius),
            })
        elif obj_name == "AcDbPoint":
            c = ent.Coordinates
            entities["points"].append({"layer": layer, "xy": [float(c[0]), float(c[1])]})
        elif obj_name == "AcDbBlockReference":
            c = ent.InsertionPoint
            entities["inserts"].append({
                "layer": layer,
                "xy": [float(c[0]), float(c[1])],
                "block": str(getattr(ent, "EffectiveName", getattr(ent, "Name", ""))),
            })
        elif obj_name in ("AcDbText", "AcDbMText"):
            entities["texts"].append({"layer": layer, "text": str(getattr(ent, "TextString", ""))})

    cfg = classify_cad_entities_to_section(
        entities=entities,
        unit_scale=unit_scale,
        concrete_grade=concrete_grade,
        rebar_grade=rebar_grade,
        default_rebar_diameter_mm=default_rebar_diameter_mm,
        prefer_annotation_diameter=prefer_annotation_diameter,
        concrete_layer=concrete_layer,
        hole_layer=hole_layer,
        rebar_layer=rebar_layer,
        mesh_size=mesh_size,
    )
    cfg["source"] = f"AutoCAD_COM:{getattr(doc, 'Name', 'ActiveDrawing')}"
    return cfg


def save_section_config(cfg: Dict[str, Any], out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def _list_acad_pids() -> set[int]:
    import subprocess

    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq acad.exe", "/FO", "CSV", "/NH"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:
        return set()
    pids: set[int] = set()
    for line in out.splitlines():
        parts = [p.strip().strip('"') for p in line.split(",")]
        if len(parts) >= 2 and parts[0].lower() == "acad.exe" and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def extract_column_detail_table_from_dbx(
    dwg_path: str | Path,
    detail_scale: float = 3.0,
    cell_layer: str = "2",
    outline_layer: str = "zhu-L",
    rebar_layer: str = "D0",
    text_layer: str = "DT",
    plan_block_names: Optional[Sequence[str]] = None,
    plan_label_layer: str = "zhu-L",
) -> Dict[str, Any]:
    """
    Headless Windows AutoCAD ObjectDBX batch extractor for multi-cell Chinese structural
    column detail tables (柱大样表) + floor-plan column block instances.

    Reads a temporary read-only copy of `dwg_path` via `app.GetInterfaceObject("ObjectDBX.AxDbDocument.24")`
    with retry backoff and PID-safe cleanup, avoiding UAC/ROT `MK_E_UNAVAILABLE` mismatches,
    `.dwl` lock conflicts, and missing-SHX / AEC modal dialog freezes.
    """
    import shutil
    import subprocess
    import tempfile
    import time
    import win32com.client  # type: ignore

    src = Path(dwg_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"DWG file not found: {src}")

    def _retry(fn, *a, **kw):
        delay = 0.15
        last_err = None
        for _ in range(20):
            try:
                return fn(*a, **kw)
            except Exception as exc:
                last_err = exc
                time.sleep(delay)
                delay = min(delay * 1.2, 1.0)
        raise last_err  # type: ignore[misc]

    tmp_dir = tempfile.TemporaryDirectory(prefix="pmm_dbx_")
    pre_pids = _list_acad_pids()
    app = None
    try:
        tmp_dwg = Path(tmp_dir.name) / src.name
        shutil.copy2(src, tmp_dwg)
        app = win32com.client.Dispatch("AutoCAD.Application")
        time.sleep(1.0)

        dbx = None
        last_err = None
        for pid_str in ("ObjectDBX.AxDbDocument.24", "ObjectDBX.AxDbDocument.25", "ObjectDBX.AxDbDocument.23"):
            try:
                dbx = app.GetInterfaceObject(pid_str)
                dbx.Open(str(tmp_dwg))
                break
            except Exception as exc:
                last_err = exc
                dbx = None
        if dbx is None:
            raise RuntimeError(f"Failed to open DWG via ObjectDBX: {last_err}")

        ms = dbx.ModelSpace
        n = int(_retry(getattr, ms, "Count", 0))
        polylines: List[Dict[str, Any]] = []
        texts: List[Dict[str, Any]] = []
        blocks: List[Dict[str, Any]] = []

        for i in range(n):
            ent = _retry(ms.Item, i)
            oname = str(_retry(getattr, ent, "ObjectName", ""))
            layer = str(_retry(getattr, ent, "Layer", ""))
            if oname in ("AcDbPolyline", "AcDb2dPolyline"):
                coords = list(_retry(getattr, ent, "Coordinates", []))
                step = 2 if oname == "AcDbPolyline" else 3
                pts = [[round(float(coords[k]), 3), round(float(coords[k + 1]), 3)] for k in range(0, len(coords) - 1, step)]
                closed = bool(_retry(getattr, ent, "Closed", False))
                bulges = []
                if oname == "AcDbPolyline":
                    for k in range(len(pts)):
                        try:
                            bulges.append(round(float(_retry(ent.GetBulge, k)), 6))
                        except Exception:
                            bulges.append(0.0)
                cw = float(_retry(getattr, ent, "ConstantWidth", 0.0) or 0.0)
                polylines.append({"layer": layer, "closed": closed, "pts": pts, "bulges": bulges, "const_width": cw})
            elif oname in ("AcDbText", "AcDbMText"):
                raw = str(_retry(getattr, ent, "TextString", ""))
                pt = _retry(getattr, ent, "InsertionPoint")
                texts.append({"layer": layer, "text": raw.strip(), "pt": [round(float(pt[0]), 3), round(float(pt[1]), 3)]})
            elif oname == "AcDbBlockReference":
                bname = _retry(getattr, ent, "EffectiveName", None) or _retry(getattr, ent, "Name", "")
                ip = _retry(getattr, ent, "InsertionPoint")
                blocks.append({"name": str(bname), "layer": layer, "pt": [round(float(ip[0]), 3), round(float(ip[1]), 3)]})

        # Extract requested floor-plan block polylines
        plan_blocks_out: Dict[str, List[Dict[str, Any]]] = {}
        for bname in (plan_block_names or []):
            insts = [b for b in blocks if b["name"] == bname]
            if not insts:
                continue
            ox, oy = insts[0]["pt"]
            try:
                blk = _retry(dbx.Blocks.Item, bname)
                bcnt = int(_retry(getattr, blk, "Count", 0))
                bcols = []
                for j in range(bcnt):
                    sub = _retry(blk.Item, j)
                    if str(_retry(getattr, sub, "ObjectName", "")) in ("AcDbPolyline", "AcDb2dPolyline"):
                        coords = list(_retry(getattr, sub, "Coordinates", []))
                        pts = [[float(coords[k]) + ox, float(coords[k + 1]) + oy] for k in range(0, len(coords) - 1, 2)]
                        if pts:
                            xs = [p[0] for p in pts]
                            ys = [p[1] for p in pts]
                            bcols.append({
                                "cx": round(0.5 * (min(xs) + max(xs)), 2),
                                "cy": round(0.5 * (min(ys) + max(ys)), 2),
                                "w": round(max(xs) - min(xs), 1),
                                "h": round(max(ys) - min(ys), 1),
                                "npts": len(pts),
                            })
                plan_blocks_out[bname] = bcols
            except Exception:
                pass
    finally:
        try:
            if app is not None:
                q = getattr(app, "Quit", None)
                if callable(q):
                    q()
        except Exception:
            pass
        for pid in (_list_acad_pids() - pre_pids):
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            except Exception:
                pass
        try:
            tmp_dir.cleanup()
        except Exception:
            pass

    # Group detail table cells
    cells = []
    for p in polylines:
        if p["layer"].lower() == cell_layer.lower() and p["closed"] and len(p["pts"]) >= 4:
            xs = [pt[0] for pt in p["pts"]]
            ys = [pt[1] for pt in p["pts"]]
            if (max(xs) - min(xs)) > 4000 and (max(ys) - min(ys)) > 8000:
                cells.append({"xmin": min(xs), "xmax": max(xs), "ymin": min(ys), "ymax": max(ys)})
    cells.sort(key=lambda c: (-round(c["ymin"] / 5000.0), c["xmin"]))

    def _in_box(pt, box, pad=100.0):
        return (box["xmin"] - pad <= pt[0] <= box["xmax"] + pad) and (box["ymin"] - pad <= pt[1] <= box["ymax"] + pad)

    outlines = [p for p in polylines if p["layer"].lower() == outline_layer.lower() and p["closed"]]
    donuts = [
        (0.5 * (p["pts"][0][0] + p["pts"][1][0]), 0.5 * (p["pts"][0][1] + p["pts"][1][1]))
        for p in polylines
        if p["layer"].lower() == rebar_layer.lower()
        and p["closed"]
        and len(p["pts"]) == 2
        and any(abs(b) >= 0.5 for b in p["bulges"])
    ]
    dt_txts = [t for t in texts if t["layer"].lower() == text_layer.lower()]
    plan_labels = [t for t in texts if t["layer"].lower() == plan_label_layer.lower()]

    extracted_cells: List[Dict[str, Any]] = []
    for idx, box in enumerate(cells, 1):
        cell_o = [
            o for o in outlines
            if _in_box((sum(pt[0] for pt in o["pts"]) / len(o["pts"]), sum(pt[1] for pt in o["pts"]) / len(o["pts"])), box)
        ]
        if not cell_o:
            continue
        raw_pts = list(cell_o[0]["pts"])
        if len(raw_pts) > 1 and math.hypot(raw_pts[0][0] - raw_pts[-1][0], raw_pts[0][1] - raw_pts[-1][1]) < 1e-3:
            raw_pts = raw_pts[:-1]
        minx = min(pt[0] for pt in raw_pts)
        miny = min(pt[1] for pt in raw_pts)
        outer_mm = _ensure_ccw([[round((pt[0] - minx) / detail_scale, 2), round((pt[1] - miny) / detail_scale, 2)] for pt in raw_pts])
        rebars_mm = [
            [round((rx - minx) / detail_scale, 2), round((ry - miny) / detail_scale, 2)]
            for (rx, ry) in donuts
            if _in_box((rx, ry), box)
        ]
        cell_txts = [
            t["text"]
            for t in sorted([t for t in dt_txts if _in_box(t["pt"], box, pad=50.0)], key=lambda x: (-x["pt"][1], x["pt"][0]))
            if t["text"] not in ("--", "")
        ]
        parsed_ann = parse_cad_annotations(cell_txts)
        extracted_cells.append({
            "cell_index": idx,
            "box": box,
            "outer_polygon_mm": outer_mm,
            "rebar_coords_mm": rebars_mm,
            "rebar_count": len(rebars_mm),
            "dt_texts": cell_txts,
            "parsed_annotations": parsed_ann,
        })

    return {
        "source_dwg": str(src),
        "detail_scale": detail_scale,
        "cells": extracted_cells,
        "plan_blocks": plan_blocks_out,
        "plan_labels": plan_labels,
    }
