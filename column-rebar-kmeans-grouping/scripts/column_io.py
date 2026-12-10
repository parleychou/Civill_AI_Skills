"""Multi-source column section and reinforcement result loader.

Supports:
1. YJK design result files (wpj*.out, single file or directory) + optional .ydb plan coordinates.
2. Y-GAMA / NSMcp JSON payloads (构件指标卡片 JSON or MCP tool result wrapper).
3. CSV and Excel (.xlsx) tables with Chinese/English header auto-mapping.
"""

from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


@dataclass
class ColumnRecord:
    """Normalized structural column record combining section geometry and design results."""

    col_id: str
    floor: str
    section_type: str  # "rect" | "circle" | "src"
    b_mm: float
    h_mm: float
    steel_profile: str = ""
    angle_deg: float = 0.0
    concrete: str = "C35"
    cover_mm: float = 30.0
    fy_mpa: float = 360.0
    fyv_mpa: float = 360.0
    asc: float = 0.0
    asxt: float = 0.0
    asxb: float = 0.0
    asyt: float = 0.0
    asyb: float = 0.0
    asx: float = 0.0
    asy: float = 0.0
    asvx: float = 0.0
    asvx0: float = 0.0
    asvy: float = 0.0
    asvy0: float = 0.0
    asvjx: float = 0.0
    asvjy: float = 0.0
    uc: float = 0.0
    rs: float = 0.0
    rsv: float = 0.0
    x_mm: Optional[float] = None
    y_mm: Optional[float] = None
    node_i: Optional[int] = None
    node_j: Optional[int] = None
    rotated_normalized: bool = False
    source: str = ""
    raw_note: str = ""

    def finalize_envelopes(self, include_joint_stirrup: bool = False) -> None:
        """Compute governing max across upper/lower stations (matches article workflow)."""
        if self.asx <= 0.0 and (self.asxt > 0.0 or self.asxb > 0.0):
            self.asx = max(self.asxt, self.asxb)
        if self.asy <= 0.0 and (self.asyt > 0.0 or self.asyb > 0.0):
            self.asy = max(self.asyt, self.asyb)
        if self.section_type == "circle":
            if self.h_mm <= 0.0:
                self.h_mm = self.b_mm
            if self.asy <= 0.0 and self.asx > 0.0:
                self.asy = self.asx
            if self.asvy <= 0.0 and self.asvx > 0.0:
                self.asvy = self.asvx
        if include_joint_stirrup:
            self.asvx = max(self.asvx, self.asvjx)
            self.asvy = max(self.asvy, self.asvjy)

    @property
    def area_mm2(self) -> float:
        if self.section_type == "circle":
            return 0.25 * math.pi * self.b_mm * self.b_mm
        return self.b_mm * self.h_mm

    @property
    def calc_total_as_mm2(self) -> float:
        """Estimated total required longitudinal steel area (mm^2)."""
        if self.section_type == "circle":
            return max(self.asx, self.asy, 4.0 * self.asc, 1.0)
        # YJK Asx/Asy each include 2 corner bars -> total = 2*Asx + 2*Asy - 4*Asc
        total = 2.0 * self.asx + 2.0 * self.asy - 4.0 * self.asc
        return max(total, 4.0 * self.asc, self.asx, self.asy, 1.0)

    def section_key(self) -> str:
        """Canonical human-readable section key used for grouping and drafting."""
        b_i = int(round(self.b_mm))
        h_i = int(round(self.h_mm))
        if self.section_type == "circle":
            return f"D{b_i}"
        if self.section_type == "src" and self.steel_profile:
            return f"SRC-{b_i}x{h_i}-{self.steel_profile}"
        return f"{b_i}x{h_i}"

    def section_label(self) -> str:
        b_i = int(round(self.b_mm))
        h_i = int(round(self.h_mm))
        if self.section_type == "circle":
            return f"D{b_i}"
        if self.section_type == "src" and self.steel_profile:
            return f"{b_i}×{h_i} (型钢{self.steel_profile})"
        return f"{b_i}×{h_i}"

    def normalize_rotation(self) -> None:
        """Canonicalize rectangular B < H to B >= H by swapping X/Y rebar & stirrups."""
        if self.section_type == "rect" and self.h_mm > self.b_mm:
            self.b_mm, self.h_mm = self.h_mm, self.b_mm
            self.asx, self.asy = self.asy, self.asx
            self.asxt, self.asyt = self.asyt, self.asxt
            self.asxb, self.asyb = self.asyb, self.asxb
            self.asvx, self.asvy = self.asvy, self.asvx
            self.asvx0, self.asvy0 = self.asvy0, self.asvx0
            self.asvjx, self.asvjy = self.asvjy, self.asvjx
            self.rotated_normalized = True

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["section_key"] = self.section_key()
        d["section_label"] = self.section_label()
        d["calc_total_as_mm2"] = round(self.calc_total_as_mm2, 1)
        return d


def _read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", errors="replace")


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else default
    s = str(val).strip().replace(",", "")
    if not s:
        return default
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else default


def _extract_float(pattern: str, text: str, default: float = 0.0) -> float:
    m = re.search(pattern, text)
    return float(m.group(1)) if m else default


def parse_wpj_file(
    path: Path,
    floor_override: Optional[str] = None,
    include_joint_stirrup: bool = False,
) -> List[ColumnRecord]:
    """Parse a single YJK wpj*.out file for concrete & composite column records."""
    text = _read_text_auto(path)
    floor = floor_override
    if not floor:
        m_flr = re.search(r"wpj(\d+)", path.stem, re.I)
        floor = f"{m_flr.group(1)}F" if m_flr else path.stem

    # Split into blocks starting at N-C=<num>
    matches = list(re.finditer(r"(?m)^\s*N-C\s*=\s*(\d+)(.*)$", text))
    records: List[ColumnRecord] = []

    for idx, m in enumerate(matches):
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        # Stop before walls/beams section if present inside the tail of the last column block
        block = text[start:end]
        cut = re.search(r"(?m)^\s*N-(?:WC|WB|B|G)\s*=", block)
        if cut:
            block = block[: cut.start()]

        nc_num = m.group(1)
        header = m.group(2)

        # Nodes I, J
        m_ij = re.search(r"I\s*=\s*(\d+)\s*,\s*J\s*=\s*(\d+)", header)
        node_i = int(m_ij.group(1)) if m_ij else None
        node_j = int(m_ij.group(2)) if m_ij else None

        # Section geometry
        sec_type = "rect"
        b_mm = 0.0
        h_mm = 0.0
        steel_profile = ""

        m_src = re.search(
            r"B\*H\*U\*T\*D\*F\s*\(mm\)\s*=\s*(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)\*"
            r"(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)",
            header,
        )
        m_rect = re.search(r"B\*H\s*\(mm\)\s*=\s*(\d+(?:\.\d+)?)\*(\d+(?:\.\d+)?)", header)
        m_circ = re.search(r"Dr\s*\(mm\)\s*=\s*(\d+(?:\.\d+)?)", header)

        if m_src:
            sec_type = "src"
            b_mm = float(m_src.group(1))
            h_mm = float(m_src.group(2))
            steel_profile = (
                f"{int(float(m_src.group(3)))}x{int(float(m_src.group(4)))}"
                f"x{int(float(m_src.group(5)))}x{int(float(m_src.group(6)))}"
            )
        elif m_rect:
            sec_type = "rect"
            b_mm = float(m_rect.group(1))
            h_mm = float(m_rect.group(2))
        elif m_circ:
            sec_type = "circle"
            b_mm = float(m_circ.group(1))
            h_mm = b_mm
        else:
            continue

        ang = _extract_float(r"Ang\s*=\s*([-+]?\d+(?:\.\d+)?)", header, 0.0)
        cover = _extract_float(r"Cover\s*=\s*(\d+(?:\.\d+)?)", block, 30.0)
        rcc = _extract_float(r"Rcc\s*=\s*(\d+(?:\.\d+)?)", block, 35.0)
        fy = _extract_float(r"\bFy\s*=\s*(\d+(?:\.\d+)?)", block, 360.0)
        fyv = _extract_float(r"\bFyv\s*=\s*(\d+(?:\.\d+)?)", block, 360.0)

        m_conc = re.search(r"\b(C\d{2})\b", block)
        concrete = m_conc.group(1) if m_conc else f"C{int(round(rcc))}"

        # Rebar & ratios
        uc = _extract_float(r"\bUc\s*=\s*([-+]?\d+(?:\.\d+)?)", block, 0.0)
        rs = _extract_float(r"\bRs\s*=\s*([-+]?\d+(?:\.\d+)?)", block, 0.0)
        rsv = _extract_float(r"\bRsv\s*=\s*([-+]?\d+(?:\.\d+)?)", block, 0.0)
        asc = _extract_float(r"\bAsc\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)

        asxt = _extract_float(r"\bAsxt\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asxb = _extract_float(r"\bAsxb\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asyt = _extract_float(r"\bAsyt\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asyb = _extract_float(r"\bAsyb\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)

        if sec_type == "circle":
            ast = _extract_float(r"\bAst\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
            asb = _extract_float(r"\bAsb\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
            asxt = asxt or ast
            asxb = asxb or asb
            asyt = asyt or ast
            asyb = asyb or asb

        asvx = _extract_float(r"\bAsvx\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asvx0 = _extract_float(r"\bAsvx0\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asvy = _extract_float(r"\bAsvy\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asvy0 = _extract_float(r"\bAsvy0\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        if sec_type == "circle" and asvx == 0.0:
            asv_c = _extract_float(r"\bAsv\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
            asv0_c = _extract_float(r"\bAsv0\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
            asvx = asvy = asv_c
            asvx0 = asvy0 = asv0_c

        asvjx = _extract_float(r"\bAsvjx\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)
        asvjy = _extract_float(r"\bAsvjy\s*=\s*(\d+(?:\.\d+)?)", block, 0.0)

        # Skip pure steel columns without RC rebar output
        if asc <= 0.0 and asxt <= 0.0 and asxb <= 0.0 and asyt <= 0.0 and asyb <= 0.0 and asvx <= 0.0:
            continue

        # Grab descriptive line (e.g. "砼柱 C35 矩形 人防构件")
        desc_lines = [ln.strip() for ln in block.splitlines()[2:4] if ln.strip()]
        raw_note = desc_lines[0] if desc_lines else ""

        rec = ColumnRecord(
            col_id=f"{floor}-C{nc_num}",
            floor=floor,
            section_type=sec_type,
            b_mm=b_mm,
            h_mm=h_mm,
            steel_profile=steel_profile,
            angle_deg=ang,
            concrete=concrete,
            cover_mm=cover,
            fy_mpa=fy,
            fyv_mpa=fyv,
            asc=asc,
            asxt=asxt,
            asxb=asxb,
            asyt=asyt,
            asyb=asyb,
            asx=max(asxt, asxb),
            asy=max(asyt, asyb),
            asvx=asvx,
            asvx0=asvx0,
            asvy=asvy,
            asvy0=asvy0,
            asvjx=asvjx,
            asvjy=asvjy,
            uc=uc,
            rs=rs,
            rsv=rsv,
            node_i=node_i,
            node_j=node_j,
            source=path.name,
            raw_note=raw_note,
        )
        rec.finalize_envelopes(include_joint_stirrup=include_joint_stirrup)
        records.append(rec)

    return records


def load_from_wpj(
    wpj_path: Path,
    floors: Optional[Sequence[str]] = None,
    include_joint_stirrup: bool = False,
) -> List[ColumnRecord]:
    """Load columns from a single wpj*.out file or a directory containing wpj*.out files."""
    files: List[Path] = []
    if wpj_path.is_dir():
        cand = sorted(
            wpj_path.glob("wpj*.out"),
            key=lambda p: int(re.search(r"(\d+)", p.stem).group(1))
            if re.search(r"(\d+)", p.stem)
            else 0,
        )
        files.extend(cand)
    else:
        files.append(wpj_path)

    floor_filter = set()
    if floors:
        for f in floors:
            s = str(f).strip().upper()
            floor_filter.add(s)
            if s.isdigit():
                floor_filter.add(f"{s}F")
            elif s.endswith("F") and s[:-1].isdigit():
                floor_filter.add(s[:-1])

    all_records: List[ColumnRecord] = []
    for fpath in files:
        m = re.search(r"wpj(\d+)", fpath.stem, re.I)
        flr_num = m.group(1) if m else fpath.stem
        flr_name = f"{flr_num}F" if m else fpath.stem
        if floor_filter and flr_num.upper() not in floor_filter and flr_name.upper() not in floor_filter:
            continue
        all_records.extend(
            parse_wpj_file(fpath, floor_override=flr_name, include_joint_stirrup=include_joint_stirrup)
        )
    return all_records


def enrich_coordinates_from_ydb(records: List[ColumnRecord], ydb_path: Path) -> int:
    """Attach (x_mm, y_mm) coordinates from YJK SQLite .ydb when matching columns are found."""
    if not ydb_path.exists() or not records:
        return 0
    con = sqlite3.connect(str(ydb_path))
    try:
        tables = {
            r[0].lower(): r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "tblcolseg" not in tables or "tbljoint" not in tables:
            return 0

        tbl_joint = tables["tbljoint"]
        tbl_col = tables["tblcolseg"]
        tbl_flr = tables.get("tblfloor")

        j_cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl_joint})").fetchall()]
        c_cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl_col})").fetchall()]

        def _pick(cols: List[str], names: Sequence[str]) -> Optional[str]:
            low = {c.lower(): c for c in cols}
            for n in names:
                if n.lower() in low:
                    return low[n.lower()]
            return None

        jid_col = _pick(j_cols, ["ID", "JointID"])
        jx_col = _pick(j_cols, ["X", "CoordX"])
        jy_col = _pick(j_cols, ["Y", "CoordY"])
        cid_col = _pick(c_cols, ["ID", "ColID"])
        cj_col = _pick(c_cols, ["JtID", "JointID", "NodeID"])
        cflr_col = _pick(c_cols, ["StdFlrID", "FloorID"])

        if not (jid_col and jx_col and jy_col and cj_col):
            return 0

        joints: Dict[int, Tuple[float, float]] = {}
        for row in con.execute(f"SELECT {jid_col}, {jx_col}, {jy_col} FROM {tbl_joint}"):
            joints[int(row[0])] = (float(row[1]), float(row[2]))

        # Map floor No -> StdFlrID if tblFloor exists
        flr_to_std: Dict[int, int] = {}
        if tbl_flr:
            f_cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl_flr})").fetchall()]
            fno = _pick(f_cols, ["No", "FloorNo", "ID"])
            fstd = _pick(f_cols, ["StdFlrID"])
            if fno and fstd:
                for row in con.execute(f"SELECT {fno}, {fstd} FROM {tbl_flr}"):
                    flr_to_std[int(row[0])] = int(row[1])

        # Build stdflr -> ordered list of (col_id, x, y) and joint_id -> (x, y)
        std_cols: Dict[int, List[Tuple[int, float, float]]] = {}
        sel = f"SELECT {cid_col or cj_col}, {cj_col}" + (f", {cflr_col}" if cflr_col else "")
        for row in con.execute(f"{sel} FROM {tbl_col} ORDER BY {cid_col or cj_col}"):
            cid = int(row[0])
            jid = int(row[1])
            std_id = int(row[2]) if cflr_col and row[2] is not None else 0
            if jid in joints:
                std_cols.setdefault(std_id, []).append((cid, joints[jid][0], joints[jid][1]))

        matched = 0
        for rec in records:
            # Strategy 1: direct node_i / node_j lookup
            for nid in (rec.node_i, rec.node_j):
                if nid is not None and nid in joints:
                    rec.x_mm, rec.y_mm = joints[nid]
                    matched += 1
                    break
            if rec.x_mm is not None:
                continue
            # Strategy 2: match N-C index inside floor's StdFlrID
            m_flr = re.search(r"(\d+)", rec.floor)
            m_nc = re.search(r"C(\d+)$", rec.col_id, re.I)
            if m_flr and m_nc:
                fno = int(m_flr.group(1))
                nc_idx = int(m_nc.group(1)) - 1
                std_id = flr_to_std.get(fno)
                if std_id in std_cols and 0 <= nc_idx < len(std_cols[std_id]):
                    _, x, y = std_cols[std_id][nc_idx]
                    rec.x_mm, rec.y_mm = x, y
                    matched += 1
        return matched
    finally:
        con.close()


_FIELD_ALIASES: Dict[str, Tuple[str, ...]] = {
    "col_id": ("col_id", "column_id", "id", "member_id", "nc", "n_c", "n-c", "name", "柱号", "构件号", "构件编号"),
    "floor": ("floor", "story", "flr", "level", "楼层", "层号"),
    "section": ("section", "sec", "size", "截面", "柱截面", "截面尺寸"),
    "b_mm": ("b_mm", "b", "width", "bx", "截面宽", "宽", "b边"),
    "h_mm": ("h_mm", "h", "height", "depth", "hy", "截面高", "高", "h边"),
    "diameter": ("diameter", "dr", "d_mm", "直径"),
    "steel_profile": ("steel_profile", "src", "型钢", "型钢规格"),
    "concrete": ("concrete", "conc", "rcc", "混凝土", "砼等级"),
    "cover_mm": ("cover_mm", "cover", "保护层"),
    "fy_mpa": ("fy_mpa", "fy", "纵筋强度"),
    "fyv_mpa": ("fyv_mpa", "fyv", "箍筋强度"),
    "asc": ("asc", "corner_rebar", "as_corner", "角筋", "角筋面积"),
    "asxt": ("asxt", "asx_top", "asx_up", "x向纵筋上", "b边纵筋上"),
    "asxb": ("asxb", "asx_bot", "asx_down", "x向纵筋下", "b边纵筋下"),
    "asyt": ("asyt", "asy_top", "asy_up", "y向纵筋上", "h边纵筋上"),
    "asyb": ("asyb", "asy_bot", "asy_down", "y向纵筋下", "h边纵筋下"),
    "asx": ("asx", "as_x", "x_rebar", "x向纵筋", "b边纵筋", "asx_max"),
    "asy": ("asy", "as_y", "y_rebar", "y向纵筋", "h边纵筋", "asy_max"),
    "asvx": ("asvx", "asv_x", "stirrup_x", "x向箍筋", "b边箍筋", "箍筋x", "asv", "箍筋", "箍筋面积"),
    "asvy": ("asvy", "asv_y", "stirrup_y", "y向箍筋", "h边箍筋", "箍筋y"),
    "asvx0": ("asvx0", "asv_x0", "非加密箍筋x", "asv0"),
    "asvy0": ("asvy0", "asv_y0", "非加密箍筋y"),
    "uc": ("uc", "axial_ratio", "轴压比"),
    "rs": ("rs", "rebar_ratio", "配筋率"),
    "rsv": ("rsv", "vol_stirrup_ratio", "体积配箍率"),
    "x_mm": ("x_mm", "x", "coord_x", "x坐标"),
    "y_mm": ("y_mm", "y", "coord_y", "y坐标"),
}


def _lookup_alias(row: Dict[str, Any], canonical: str) -> Any:
    lower_map = {str(k).strip().lower(): v for k, v in row.items()}
    for alias in _FIELD_ALIASES.get(canonical, (canonical,)):
        if alias.lower() in lower_map and lower_map[alias.lower()] not in (None, ""):
            return lower_map[alias.lower()]
    return None


def _max_from_station_value(val: Any) -> float:
    if isinstance(val, (list, tuple)) and val:
        return max(_safe_float(v, 0.0) for v in val)
    return _safe_float(val, 0.0)


def _row_to_record(row: Dict[str, Any], idx: int, source: str) -> Optional[ColumnRecord]:
    col_id = str(_lookup_alias(row, "col_id") or f"C{idx + 1}").strip()
    floor = str(_lookup_alias(row, "floor") or "1F").strip()

    sec_type = "rect"
    b_mm = _safe_float(_lookup_alias(row, "b_mm"), 0.0)
    h_mm = _safe_float(_lookup_alias(row, "h_mm"), 0.0)
    diam = _safe_float(_lookup_alias(row, "diameter"), 0.0)
    steel_profile = str(_lookup_alias(row, "steel_profile") or "").strip()

    sec_str = str(_lookup_alias(row, "section") or "").strip()
    if diam > 0.0:
        sec_type = "circle"
        b_mm = h_mm = diam
    elif (b_mm <= 0.0 or h_mm <= 0.0) and sec_str:
        m_d = re.match(r"^[dDφΦ]\s*(\d+(?:\.\d+)?)$", sec_str)
        m_bh = re.search(r"(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)", sec_str)
        if m_d:
            sec_type = "circle"
            b_mm = h_mm = float(m_d.group(1))
        elif m_bh:
            b_mm = float(m_bh.group(1))
            h_mm = float(m_bh.group(2))
            if "src" in sec_str.lower() or "型钢" in sec_str:
                sec_type = "src"

    if steel_profile:
        sec_type = "src"
    if b_mm <= 0.0:
        return None
    if h_mm <= 0.0:
        h_mm = b_mm

    asc = _max_from_station_value(_lookup_alias(row, "asc"))
    asxt = _safe_float(_lookup_alias(row, "asxt"), 0.0)
    asxb = _safe_float(_lookup_alias(row, "asxb"), 0.0)
    asyt = _safe_float(_lookup_alias(row, "asyt"), 0.0)
    asyb = _safe_float(_lookup_alias(row, "asyb"), 0.0)
    asx = _max_from_station_value(_lookup_alias(row, "asx")) or max(asxt, asxb)
    asy = _max_from_station_value(_lookup_alias(row, "asy")) or max(asyt, asyb)

    # Support Y-GAMA station lists like asx_stations / asv_stations
    for k, v in row.items():
        kl = str(k).lower()
        if "asx" in kl and isinstance(v, list) and asx <= 0:
            asx = _max_from_station_value(v)
        elif "asy" in kl and isinstance(v, list) and asy <= 0:
            asy = _max_from_station_value(v)

    asvx = _max_from_station_value(_lookup_alias(row, "asvx"))
    asvy = _max_from_station_value(_lookup_alias(row, "asvy")) or asvx
    asvx0 = _max_from_station_value(_lookup_alias(row, "asvx0"))
    asvy0 = _max_from_station_value(_lookup_alias(row, "asvy0")) or asvx0

    x_val = _lookup_alias(row, "x_mm")
    y_val = _lookup_alias(row, "y_mm")
    x_mm = _safe_float(x_val) if x_val is not None else None
    y_mm = _safe_float(y_val) if y_val is not None else None

    # Support Y-GAMA element line: {"line": [[x1,y1,z1], [x2,y2,z2]]} or {"start": [x,y,z]}
    if x_mm is None:
        line = row.get("line") or row.get("element_line")
        if isinstance(line, list) and len(line) >= 1 and isinstance(line[0], (list, tuple)) and len(line[0]) >= 2:
            x_mm, y_mm = float(line[0][0]), float(line[0][1])
        elif isinstance(row.get("start"), (list, tuple)) and len(row["start"]) >= 2:
            x_mm, y_mm = float(row["start"][0]), float(row["start"][1])

    conc_raw = _lookup_alias(row, "concrete")
    concrete = str(conc_raw).strip().upper() if conc_raw else "C35"
    if concrete.isdigit():
        concrete = f"C{concrete}"

    rec = ColumnRecord(
        col_id=col_id,
        floor=floor,
        section_type=sec_type,
        b_mm=b_mm,
        h_mm=h_mm,
        steel_profile=steel_profile,
        concrete=concrete,
        cover_mm=_safe_float(_lookup_alias(row, "cover_mm"), 30.0),
        fy_mpa=_safe_float(_lookup_alias(row, "fy_mpa"), 360.0),
        fyv_mpa=_safe_float(_lookup_alias(row, "fyv_mpa"), 360.0),
        asc=asc,
        asxt=asxt,
        asxb=asxb,
        asyt=asyt,
        asyb=asyb,
        asx=asx,
        asy=asy,
        asvx=asvx,
        asvx0=asvx0,
        asvy=asvy,
        asvy0=asvy0,
        uc=_safe_float(_lookup_alias(row, "uc"), 0.0),
        rs=_safe_float(_lookup_alias(row, "rs"), 0.0),
        rsv=_safe_float(_lookup_alias(row, "rsv"), 0.0),
        x_mm=x_mm,
        y_mm=y_mm,
        source=source,
    )
    rec.finalize_envelopes()
    return rec


def load_from_json(json_path: Path) -> List[ColumnRecord]:
    """Load columns from Y-GAMA JSON, NSMcp tool JSON wrapper, or generic JSON array."""
    payload = json.loads(_read_text_auto(json_path))

    # Unwrap MCP / JSON-RPC wrappers
    if isinstance(payload, dict):
        if "result" in payload and isinstance(payload["result"], (dict, list)):
            payload = payload["result"]
        if isinstance(payload, dict) and "content" in payload and isinstance(payload["content"], list):
            for item in payload["content"]:
                if isinstance(item, dict) and item.get("type") == "text":
                    try:
                        payload = json.loads(item["text"])
                        break
                    except Exception:
                        pass

    rows: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        rows = [r for r in payload if isinstance(r, dict)]
    elif isinstance(payload, dict):
        for key in ("columns", "results", "data", "members", "items"):
            if key in payload and isinstance(payload[key], list):
                rows = [r for r in payload[key] if isinstance(r, dict)]
                break

    records: List[ColumnRecord] = []
    for idx, row in enumerate(rows):
        rec = _row_to_record(row, idx, json_path.name)
        if rec is not None:
            records.append(rec)
    return records


def load_from_csv(csv_path: Path) -> List[ColumnRecord]:
    """Load columns from a CSV table."""
    text = _read_text_auto(csv_path)
    reader = csv.DictReader(text.splitlines())
    records: List[ColumnRecord] = []
    for idx, row in enumerate(reader):
        rec = _row_to_record(row, idx, csv_path.name)
        if rec is not None:
            records.append(rec)
    return records


def load_from_excel(excel_path: Path, sheet_name: Optional[str] = None) -> List[ColumnRecord]:
    """Load columns from an Excel (.xlsx) workbook."""
    import openpyxl

    wb = openpyxl.load_workbook(str(excel_path), data_only=True, read_only=True)
    ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb.active
    rows_iter = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(rows_iter, ())]
    records: List[ColumnRecord] = []
    for idx, vals in enumerate(rows_iter):
        if not any(v is not None and str(v).strip() != "" for v in vals):
            continue
        row = {headers[i]: vals[i] for i in range(min(len(headers), len(vals))) if headers[i]}
        rec = _row_to_record(row, idx, excel_path.name)
        if rec is not None:
            records.append(rec)
    wb.close()
    return records


def filter_columns(
    records: Iterable[ColumnRecord],
    section_filter: Optional[Sequence[str]] = None,
    floors: Optional[Sequence[str]] = None,
    merge_rotated: bool = False,
) -> List[ColumnRecord]:
    """Optionally normalize rotated rectangular columns and filter by section/floor."""
    sec_set = {s.strip().lower().replace("×", "x").replace("*", "x") for s in (section_filter or []) if s.strip()}
    flr_set = set()
    for f in floors or []:
        s = str(f).strip().upper()
        flr_set.add(s)
        if s.isdigit():
            flr_set.add(f"{s}F")
        elif s.endswith("F") and s[:-1].isdigit():
            flr_set.add(s[:-1])

    out: List[ColumnRecord] = []
    for rec in records:
        if merge_rotated:
            rec.normalize_rotation()
        if sec_set:
            sk = rec.section_key().lower()
            if sk not in sec_set and f"{int(round(rec.b_mm))}x{int(round(rec.h_mm))}" not in sec_set:
                continue
        if flr_set and rec.floor.upper() not in flr_set:
            continue
        out.append(rec)
    return out
