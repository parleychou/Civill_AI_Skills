from __future__ import annotations

"""Enhanced 16G101-1 structural draft (平法施工图) text & rebar parser.

Derived directly from 16G101-1 drafting rules (_pdf_pages pp. 14-18, 32-61, 90-121):
- Beam marks: KL, KBL, WKL, KZL, TZL, L, Lg, XL, LL, JZL, JZLg + span (n), (nA), (nB)
- Sections: b x h, vertical haunch b x h Yc1 x c2, horizontal haunch b x h PYc1 x c2,
  tapered cantilever b x h1/h2
- Stirrups: Φ8@100/200(2), 13Φ10@150/200(4), Φ8@100(4)/150(2), Φ10@200(2)
- Longitudinal bars: 2Φ22+(4Φ12), (2Φ12), 3Φ22;3Φ20, 6Φ25 4/2, 6Φ25 2(-2)/4,
  2Φ25+3Φ22(-3)/5Φ25, G4Φ12, N6Φ22, (Y4Φ25), (Y2Φ25/2Φ25)
- Beam-beam junction attachments (not longitudinal main rebar): hanger bars 吊筋, additional stirrups 8Φ10(2)
- Column marks: KZ, ZHZ, XZ, LZ, QZ
- Slab marks: LB, WB, XB, ZSB, KZB; thickness h=120 or h=150/100; B:/T:/B&T: with X/Y/Xc/Yc/X&Y;
  alternating bars (隔一布一) Φ10/12@100; circled support bar marks ①Φ12@100(5A)
- Slab-related details: JQD, HJD, ZM, SJB, JY, BD, FB, Crs, Cis, Ces, Rh, Rb
"""

import math
import re
from typing import Any

# All standard 16G101-1 beam type codes (longest first so regex does not prematurely match 'L')
BEAM_PREFIXES = (
    "JZLg",
    "JZL",
    "WKL",
    "KBL",
    "KZL",
    "TZL",
    "KL",
    "XL",
    "LL",
    "Lg",
    "L",
)

MAIN_BEAM_PREFIXES = {"KL", "WKL", "KBL", "KZL", "TZL"}
SECONDARY_BEAM_PREFIXES = {"L", "LG", "XL", "LL", "JZL", "JZLG"}

COLUMN_PREFIXES = ("ZHZ", "KZ", "XZ", "LZ", "QZ")
SLAB_PREFIXES = ("ZSB", "KZB", "LB", "WB", "XB")
SLAB_DETAIL_PREFIXES = ("JQD", "HJD", "SJB", "Crs", "Cis", "Ces", "ZM", "JY", "BD", "FB", "Rh", "Rb")

# Circled digits ①..⑳ -> 1..20
CIRCLED_DIGITS = {chr(0x2460 + i): str(i + 1) for i in range(20)}

# Rebar diameter symbol normalization across AutoCAD SHX / PKPM / YJK / TSSD / THAPE fonts
_SYMBOL_REPLACEMENTS = (
    ("%%130", "Φ"),
    ("%%131", "Φ"),
    ("%%132", "Φ"),
    ("%%133", "Φ"),
    ("%%134", "Φ"),
    ("%%c", "Φ"),
    ("%%C", "Φ"),
    ("¦µ", "Φ"),
    ("朴", "Φ"),
    ("∮", "Φ"),
    ("φ", "Φ"),
    ("ф", "Φ"),
    ("∅", "Φ"),
    ("Ø", "Φ"),
    ("ø", "Φ"),
    ("℅", "x"),
    ("×", "x"),
    ("（", "("),
    ("）", ")"),
    ("；", ";"),
    ("：", ":"),
    ("＋", "+"),
    ("－", "-"),
    ("　", " "),
)

BEAM_MARK_RE = re.compile(
    r"(?<![A-Za-z])(JZLg|JZL|WKL|KBL|KZL|TZL|KL|XL|LL|Lg|L)\s*(\d+[A-Za-z]?)\s*(?:\((\d+[abAB]?)\))?",
    re.IGNORECASE,
)

SECTION_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{3,4})\s*[xX*]\s*(\d{3,4})(?:\s*/\s*(\d{3,4}))?"
    r"(?:\s*(PY|Y)\s*(\d{2,4})\s*[xX*]\s*(\d{2,4}))?",
    re.IGNORECASE,
)

ELEVATION_DIFF_RE = re.compile(r"\(\s*([+-]?\d+\.\d{2,3})\s*\)")

# Matches stirrups including optional end-count prefix and dual leg counts:
# Φ10@100/200(4), 13Φ10@150/200(4), Φ8@100(4)/150(2), Φ8@200(2)
STIRRUP_RE = re.compile(
    r"(?:(?P<end_count>\d+)\s*)?Φ\s*(?P<dia>\d{1,2})\s*@\s*"
    r"(?P<s1>\d{2,3})(?:\s*\(\s*(?P<legs1>\d+)\s*\))?"
    r"(?:\s*/\s*(?P<s2>\d{2,3})(?:\s*\(\s*(?P<legs2>\d+)\s*\))?)?"
    r"(?:\s*\(\s*(?P<legs_tail>\d+)\s*\))?",
    re.IGNORECASE,
)

# Matches additional stirrups at beam-beam intersection: e.g. 8Φ10(2), 6Φ8(4) (no '@')
ADD_STIRRUP_RE = re.compile(r"^\s*(\d+)\s*Φ\s*(\d{1,2})\s*\(\s*(\d+)\s*\)\s*$")


def normalize_cad_text(raw: str) -> str:
    """Clean AutoCAD MText formatting codes and normalize rebar/dimension symbols to standard Unicode."""
    text = str(raw or "")
    # Strip common MText formatting blocks like {\fSimSun|...;text} and \A1; \H0.7x;
    text = text.replace("\\P", "\n").replace("\\p", "\n")
    text = re.sub(r"\\[A-Za-z][^;\\{}]*;", "", text)
    text = text.replace("{", "").replace("}", "").replace("%%U", "").replace("%%u", "")
    for src, dst in _SYMBOL_REPLACEMENTS:
        text = text.replace(src, dst)
    # Normalize PKPM/YJK/TSSD grade-letter bar notation when used as rebar:
    # e.g. 3C18 -> 3Φ18, C8@150 -> Φ8@150, C10/12@100 -> Φ10/12@100, G4C12 -> G4Φ12, N6E22 -> N6Φ22
    # Guard against beam/slab codes (KL1, L5, LB1, C30 concrete grade) by requiring either:
    # (a) grade letter before '@' spacing (e.g. C8@150, A8@100/200), or
    # (b) count + grade letter + valid rebar diameter (6..40) not followed by another digit/letter
    text = re.sub(
        r"(?<![A-Za-z])([ABCE])(\d{1,2}(?:/\d{1,2})?\s*@)",
        r"Φ\2",
        text,
    )
    text = re.sub(
        r"(?<![A-Za-z])([GN]?\d+)\s*([ABCE])(6|8|10|12|14|16|18|20|22|25|28|32|36|40)(?![0-9A-Za-z])",
        r"\1Φ\3",
        text,
    )
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text


def classify_beam_role(mark: str) -> str:
    """Classify a beam mark as 'main' (frame/transfer) or 'secondary' (non-frame/cantilever/waffle)."""
    m = re.match(r"^\s*(JZLg|JZL|WKL|KBL|KZL|TZL|KL|XL|LL|Lg|L)", str(mark or ""), re.IGNORECASE)
    if not m:
        return "secondary"
    prefix = m.group(1).upper()
    return "main" if prefix in MAIN_BEAM_PREFIXES else "secondary"


def canonical_beam_prefix(prefix: str) -> str:
    up = prefix.upper()
    if up == "LG":
        return "Lg"
    if up == "JZLG":
        return "JZLg"
    return up


def parse_beam_annotation(raw: str) -> dict[str, Any]:
    """Parse any 16G101-1 beam concentrated or in-situ annotation string."""
    cleaned = normalize_cad_text(raw)
    flat = " ".join(cleaned.splitlines()).strip()

    mark = None
    beam_type = None
    span_text = None
    normal_spans = 0
    cantilever_ends = 0

    m = BEAM_MARK_RE.search(flat)
    if m:
        beam_type = canonical_beam_prefix(m.group(1))
        mark = f"{beam_type}{m.group(2)}"
        if m.group(3):
            span_text = m.group(3)
            sm = re.match(r"^(\d+)([abAB]?)$", span_text)
            if sm:
                normal_spans = int(sm.group(1))
                flag = sm.group(2).lower()
                cantilever_ends = 1 if flag == "a" else 2 if flag == "b" else 0

    section = None
    end_height = None
    haunch = None
    sec_m = SECTION_RE.search(flat)
    if sec_m:
        b = int(sec_m.group(1))
        h = int(sec_m.group(2))
        if 100 <= b <= 2500 and 150 <= h <= 3500:
            section = [b, h]
            if sec_m.group(3):
                end_height = int(sec_m.group(3))
            if sec_m.group(4):
                haunch = {
                    "type": "horizontal" if sec_m.group(4).upper() == "PY" else "vertical",
                    "c1": int(sec_m.group(5)),
                    "c2": int(sec_m.group(6)),
                }

    elev_m = ELEVATION_DIFF_RE.search(flat)
    elevation_diff = float(elev_m.group(1)) if elev_m else None

    compact = flat.replace(" ", "")
    is_additional_stirrup = bool(ADD_STIRRUP_RE.match(compact))
    is_side_bar = bool(re.match(r"^[GN]\d+Φ\d+", compact, re.IGNORECASE))
    is_haunch_bar = bool(re.match(r"^\(Y\d+Φ\d+", compact, re.IGNORECASE))
    is_stirrup = ("@" in compact and "Φ" in compact)

    kind = "other"
    if mark:
        kind = "beam_mark"
    elif is_additional_stirrup:
        kind = "additional_stirrup"
    elif is_stirrup:
        kind = "stirrup"
    elif is_side_bar:
        kind = "torsion_bar" if compact.upper().startswith("N") else "side_bar"
    elif is_haunch_bar:
        kind = "haunch_bar"
    elif "Φ" in compact:
        kind = "longitudinal"
    elif section:
        kind = "section_override"
    elif elevation_diff is not None:
        kind = "elevation_diff"

    return {
        "raw": raw,
        "cleaned": flat,
        "mark": mark,
        "beam_type": beam_type,
        "role": classify_beam_role(mark) if mark else None,
        "span_text": span_text,
        "normal_spans": normal_spans,
        "cantilever_ends": cantilever_ends,
        "section": section,
        "end_height": end_height,
        "haunch": haunch,
        "elevation_diff": elevation_diff,
        "kind": kind,
        "is_additional_stirrup": is_additional_stirrup,
        "is_side_or_torsion": is_side_bar,
    }


def parse_beam_longitudinal_area(text: str) -> float | None:
    """Compute total longitudinal bar steel area in cm² from any 16G101-1 beam bar notation.

    Correctly handles:
    - Simple: '4Φ25'
    - Multi-diameter: '2Φ25+2Φ22'
    - Through + erection bars: '2Φ22+(4Φ12)' or '2Φ22 架立筋:(4Φ12)'
    - All erection bars: '(2Φ12)' or '架立筋:(2Φ12)'
    - Multi-row total-then-split: '6Φ25 4/2', '6Φ25 2(-2)/4' -> uses total 6Φ25 (does NOT double-count 4/2!)
    - Multi-row explicit bars per row: '2Φ25+3Φ22(-3)/5Φ25' -> sums 2Φ25 + 3Φ22 + 5Φ25
    - Rejects stirrups ('@') and side/torsion bars starting purely with G/N unless explicitly stripped.
    """
    t = normalize_cad_text(text)
    if not t or "Φ" not in t or "@" in t:
        return None
    # Strip descriptive Chinese labels from reconstructed annotation strings
    for tok in ("架立筋:", "架立筋", "通长钢筋:", "通长钢筋", "左侧钢筋:", "右侧钢筋:", "底筋:", "顶筋:", "待确认"):
        t = t.replace(tok, " ")
    # Remove non-anchoring negative counts like (-2) or (-3) before bar extraction
    t = re.sub(r"\(\s*-\d+\s*\)", "", t)
    # Remove trailing row-split indicators like ' 4/2' or ' 2/4' (which have no Φ)
    t = re.sub(r"(?<!Φ)\b\d+\s*/\s*\d+(?:\s*/\s*\d+)*\b", "", t)
    # Remove pure side/torsion tags G4Φ10 / N4Φ16 if mixed into a multi-token string
    t = re.sub(r"(?<![A-Za-z])[GN]\s*\d+\s*Φ\s*\d+", "", t, flags=re.IGNORECASE)
    matches = re.findall(r"(\d+)\s*Φ\s*(\d{1,2})", t)
    if not matches:
        return None
    total_cm2 = 0.0
    for count_s, dia_s in matches:
        count = int(count_s)
        dia = float(dia_s)
        if count <= 0 or not (6.0 <= dia <= 40.0):
            continue
        total_cm2 += count * math.pi * dia * dia / 4.0 / 100.0
    return round(total_cm2, 3) if total_cm2 > 0 else None


def parse_beam_stirrup_value(text: str) -> dict[str, float] | None:
    """Compute Asv/s (mm²/mm = mm, matching YJK Gx-y * 1.0 convention) for dense & normal zones.

    Handles:
    - Φ10@100/200(4)          -> dense s=100 (4 legs), normal s=200 (4 legs)
    - Φ8@100(4)/150(2)        -> dense s=100 (4 legs), normal s=150 (2 legs)
    - 13Φ10@150/200(4)        -> leading end-count 13 ignored for Asv/s; dense=150(4), normal=200(4)
    - 18Φ12@150(4)/200(2)     -> dense=150(4), normal=200(2)
    - Φ8@200(2)               -> dense=200(2), normal=200(2)
    """
    t = normalize_cad_text(text)
    if not t or "@" not in t or "Φ" not in t:
        return None
    m = STIRRUP_RE.search(t)
    if not m:
        return None
    dia = float(m.group("dia"))
    s1 = float(m.group("s1"))
    s2 = float(m.group("s2") or m.group("s1"))
    tail_legs = float(m.group("legs_tail")) if m.group("legs_tail") else None
    g_legs1 = float(m.group("legs1")) if m.group("legs1") else None
    g_legs2 = float(m.group("legs2")) if m.group("legs2") else None
    if g_legs1 is not None and g_legs2 is not None:
        legs1, legs2 = g_legs1, g_legs2
    elif g_legs1 is not None:
        legs1 = g_legs1
        legs2 = tail_legs if tail_legs is not None else g_legs1
    elif g_legs2 is not None:
        # e.g. Φ10@100/200(4) -> both dense & normal share (4) legs
        legs1 = g_legs2
        legs2 = g_legs2
    elif tail_legs is not None:
        legs1 = tail_legs
        legs2 = tail_legs
    else:
        legs1 = 2.0
        legs2 = 2.0
    if s1 <= 0 or s2 <= 0:
        return None
    area = math.pi * dia * dia / 4.0
    return {
        "dense": round(area * legs1 / s1, 3),
        "normal": round(area * legs2 / s2, 3),
        "dia": dia,
        "dense_spacing": s1,
        "normal_spacing": s2,
        "dense_legs": legs1,
        "normal_legs": legs2,
    }


def parse_slab_rebar_area_per_m(text: str | None) -> float | None:
    """Parse slab bar area per meter in cm²/m (mm²/m ÷ 100), supporting single and alternating (隔一布一) bars.

    16G101-1 §5.2.1 (page_046.png):
    - Single bar: Φ10@150 -> (π*10²/4) * 1000 / 150 / 100 = 5.236 cm²/m
    - Alternating (隔一布一): Φ10/12@100 -> spacing between adjacent 10 and 12 bars is 100mm,
      so each diameter has spacing 200mm -> ((A_10 + A_12) / 2) * 1000 / 100 / 100 = 9.582 cm²/m
    """
    if not text:
        return None
    t = normalize_cad_text(text).replace(" ", "")
    # Alternating bars: Φ10/12@100
    m_alt = re.search(r"Φ(\d{1,2})/(\d{1,2})@(\d{2,3})", t)
    if m_alt:
        d1 = float(m_alt.group(1))
        d2 = float(m_alt.group(2))
        spacing = float(m_alt.group(3))
        if spacing <= 0:
            return None
        a1 = math.pi * d1 * d1 / 4.0
        a2 = math.pi * d2 * d2 / 4.0
        return round(((a1 + a2) * 0.5) * 1000.0 / spacing / 100.0, 3)
    # Single bar: Φ10@150
    m = re.search(r"Φ(\d{1,2})@(\d{2,3})", t)
    if not m:
        return None
    dia = float(m.group(1))
    spacing = float(m.group(2))
    if spacing <= 0:
        return None
    area = math.pi * dia * dia / 4.0
    return round(area * 1000.0 / spacing / 100.0, 3)


def parse_slab_xy_rebar(text: str | None) -> dict[str, float | None]:
    """Parse X and Y slab rebar areas (cm²/m) from 16G101-1 notations.

    Examples:
    - 'X&Y Φ8@150' or 'Xc&YcΦ8@200' -> {'x': 3.351, 'y': 3.351}
    - 'XΦ10@150; YΦ8@150' -> {'x': 5.236, 'y': 3.351}
    - 'XΦ10/12@100; YΦ10@110' -> {'x': 9.582, 'y': 7.140}
    - 'XΦ8@150' -> {'x': 3.351, 'y': None}
    - 'Φ8@150' (no axis letter -> isotropic fallback) -> {'x': 3.351, 'y': 3.351}
    """
    if not text:
        return {"x": None, "y": None}
    t = normalize_cad_text(text)
    if not t or "Φ" not in t or "@" not in t:
        return {"x": None, "y": None}
    compact = t.replace(" ", "")
    upper = compact.upper()

    # Check X&Y / Xc&Yc unified notation first
    if "X&Y" in upper or "XC&YC" in upper or "双层双向" in compact or "双向" in compact:
        val = parse_slab_rebar_area_per_m(compact)
        return {"x": val, "y": val}

    x_val: float | None = None
    y_val: float | None = None
    m_x = re.search(r"X[cC]?\s*:?\s*(Φ\d{1,2}(?:/\d{1,2})?@\d{2,3})", compact, re.IGNORECASE)
    m_y = re.search(r"Y[cC]?\s*:?\s*(Φ\d{1,2}(?:/\d{1,2})?@\d{2,3})", compact, re.IGNORECASE)
    if m_x:
        x_val = parse_slab_rebar_area_per_m(m_x.group(1))
    if m_y:
        y_val = parse_slab_rebar_area_per_m(m_y.group(1))
    if x_val is not None or y_val is not None:
        return {"x": x_val, "y": y_val}

    # No explicit X/Y marker -> apply same bar spec to both axes
    val = parse_slab_rebar_area_per_m(compact)
    return {"x": val, "y": val}


def parse_slab_support_bar_text(raw: str) -> dict[str, Any]:
    """Parse slab support non-through bar annotation (16G101-1 §5.3.1, pp. 47-48).

    Examples:
    - '⑦Φ12@100(5A)' -> bar_no='7', spec='Φ12@100', span_text='5A', area_cm2_m=11.310
    - '③Φ10/12@100(2)' -> bar_no='3', spec='Φ10/12@100', span_text='2', area_cm2_m=9.582
    - '⑦(2)' -> bar_no='7', spec=None, span_text='2' (reused bar mark)
    """
    t = normalize_cad_text(raw)
    bar_no = None
    for ch, num in CIRCLED_DIGITS.items():
        if ch in t:
            bar_no = num
            t = t.replace(ch, "")
            break
    compact = t.replace(" ", "")
    spec_m = re.search(r"(Φ\d{1,2}(?:/\d{1,2})?@\d{2,3})", compact)
    spec = spec_m.group(1) if spec_m else None
    span_m = re.search(r"\((\d+[abAB]?)\)", compact)
    span_text = span_m.group(1) if span_m else None
    return {
        "raw": raw,
        "bar_no": bar_no,
        "spec": spec,
        "span_text": span_text,
        "area_cm2_m": parse_slab_rebar_area_per_m(spec) if spec else None,
        "is_reused_ref": bool(bar_no and not spec),
    }


def classify_draft_text(raw: str) -> str:
    """Quick high-level classifier for inspecting unknown structural CAD drawings."""
    t = normalize_cad_text(raw)
    if not t:
        return "empty"
    u = t.upper().replace(" ", "")
    for p in SLAB_DETAIL_PREFIXES:
        if re.match(rf"^{p.upper()}\d*", u):
            return f"slab_detail:{p}"
    for p in SLAB_PREFIXES:
        if re.match(rf"^{p}\d+", u):
            return f"slab_mark:{p}"
    for p in COLUMN_PREFIXES:
        if re.match(rf"^{p}\d+", u):
            return f"column_mark:{p}"
    beam = parse_beam_annotation(t)
    if beam["kind"] != "other":
        return f"beam:{beam['kind']}"
    if re.search(r"H\s*=\s*\d{2,3}", u):
        return "slab:thickness"
    if re.match(r"^(B&T|B|T):", u):
        return "slab:rebar"
    return "other"
