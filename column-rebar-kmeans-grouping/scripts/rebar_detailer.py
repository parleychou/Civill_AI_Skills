"""GB 50010 / 16G101-1 practical column reinforcement detailer.

Converts each cluster's strict governing reinforcement envelope (Asc, Asx, Asy,
Asvx, Asvy, Rs, Rsv) into constructible corner bars, B/H side mid-bars, stirrup
legs/spacing, exact 2D bar coordinates for SVG/DXF drafting, and 16G101-1 Pingfa
callout strings.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Tuple

LONG_BAR_DIAS: Tuple[int, ...] = (16, 18, 20, 22, 25, 28, 32)
STIRRUP_DIAS: Tuple[int, ...] = (8, 10, 12)
STIRRUP_SPACINGS: Tuple[Tuple[int, int], ...] = (
    (100, 200),
    (100, 150),
    (80, 150),
)


def bar_area_mm2(dia_mm: int) -> float:
    return 0.25 * math.pi * dia_mm * dia_mm


@dataclass
class RebarCoordinate:
    x_mm: float
    y_mm: float
    dia_mm: int
    role: str  # "corner" | "b_mid" | "h_mid" | "ring"


@dataclass
class DetailingSpec:
    """Constructible 16G101-1 reinforcement layout for one KZ column type."""

    section_type: str
    b_mm: float
    h_mm: float
    cover_mm: float
    concrete: str
    steel_profile: str
    bar_symbol: str  # "C" for HRB400, "D" for HRB500

    # Longitudinal bars
    corner_count: int
    corner_dia: int
    b_mid_count: int  # per B-side face (excluding corners)
    b_mid_dia: int
    h_mid_count: int  # per H-side face (excluding corners)
    h_mid_dia: int
    total_bar_count: int

    # Stirrups
    stirrup_dia: int
    stirrup_s_enc: int
    stirrup_s_non: int
    legs_x: int  # limbs parallel to B (resisting Vx / spanning B)
    legs_y: int  # limbs parallel to H (resisting Vy / spanning H)

    # Provided capacities & checks
    asc_prov: float
    asx_prov: float
    asy_prov: float
    as_total_prov: float
    asvx_prov: float
    asvy_prov: float
    rho_long_pct: float
    rsv_prov_pct: float
    satisfies_envelope: bool

    # Ready-to-draft 16G101-1 callouts
    pingfa_all_long: str
    pingfa_corner: str
    pingfa_b_side: str
    pingfa_h_side: str
    pingfa_stirrup: str
    pingfa_compact: str

    # Exact bar centers relative to section center (0, 0) in mm
    bars: List[RebarCoordinate] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["bars"] = [asdict(b) for b in self.bars]
        return d


def _bar_symbol(fy_mpa: float) -> str:
    return "D" if fy_mpa >= 420.0 else "C"


def _detail_circular_column(
    d_mm: float,
    cover_mm: float,
    concrete: str,
    fy_mpa: float,
    asc_req: float,
    as_total_req: float,
    asv_req: float,
    rs_req_pct: float,
    rsv_req_pct: float,
    stirrup_unit_spacing: float,
) -> DetailingSpec:
    sym = _bar_symbol(fy_mpa)
    ac = 0.25 * math.pi * d_mm * d_mm
    min_total = max(as_total_req, 0.006 * ac, (rs_req_pct / 100.0) * ac, 6.0 * asc_req)

    best = None
    for dia in LONG_BAR_DIAS:
        if bar_area_mm2(dia) < asc_req * 0.999:
            continue
        r_ring = max(0.5 * d_mm - cover_mm - 10.0 - 0.5 * dia, 40.0)
        circ = 2.0 * math.pi * r_ring
        n_min = max(6, int(math.ceil(circ / 250.0)))
        n_max = max(n_min, int(math.floor(circ / (dia + 50.0))))
        for n in range(n_min, min(n_max, 40) + 1):
            if n % 2 != 0:
                continue
            as_tot = n * bar_area_mm2(dia)
            if as_tot >= min_total - 1e-6:
                score = (as_tot, n)
                if best is None or score < best[0]:
                    best = (score, n, dia, as_tot, r_ring)
                break

    if best is None:
        dia = 32
        r_ring = max(0.5 * d_mm - cover_mm - 12.0 - 16.0, 40.0)
        n = max(8, int(math.ceil(min_total / bar_area_mm2(dia))))
        if n % 2 != 0:
            n += 1
        as_tot = n * bar_area_mm2(dia)
    else:
        _, n, dia, as_tot, r_ring = best

    # Circular spiral/hoop stirrup (2 legs across diameter)
    chosen_st = (10, 100, 200, 0.0, 0.0)
    d_core = max(d_mm - 2.0 * cover_mm, 100.0)
    for sd in STIRRUP_DIAS:
        for s_enc, s_non in STIRRUP_SPACINGS:
            asv_prov = 2.0 * bar_area_mm2(sd) * (stirrup_unit_spacing / s_enc)
            rsv_prov = (4.0 * bar_area_mm2(sd) / (d_core * s_enc)) * 100.0
            chosen_st = (sd, s_enc, s_non, asv_prov, rsv_prov)
            if asv_prov >= asv_req - 1e-6 and rsv_prov >= rsv_req_pct - 1e-6:
                break
        else:
            continue
        break

    sd, s_enc, s_non, asv_prov, rsv_prov = chosen_st
    bars = [
        RebarCoordinate(
            x_mm=round(r_ring * math.cos(2.0 * math.pi * k / n), 1),
            y_mm=round(r_ring * math.sin(2.0 * math.pi * k / n), 1),
            dia_mm=dia,
            role="ring",
        )
        for k in range(n)
    ]

    all_long = f"{n}{sym}{dia}"
    st_str = f"{sym}{sd}@{s_enc}/{s_non}"
    return DetailingSpec(
        section_type="circle",
        b_mm=d_mm,
        h_mm=d_mm,
        cover_mm=cover_mm,
        concrete=concrete,
        steel_profile="",
        bar_symbol=sym,
        corner_count=0,
        corner_dia=dia,
        b_mid_count=n,
        b_mid_dia=dia,
        h_mid_count=0,
        h_mid_dia=dia,
        total_bar_count=n,
        stirrup_dia=sd,
        stirrup_s_enc=s_enc,
        stirrup_s_non=s_non,
        legs_x=2,
        legs_y=2,
        asc_prov=round(bar_area_mm2(dia), 1),
        asx_prov=round(as_tot, 1),
        asy_prov=round(as_tot, 1),
        as_total_prov=round(as_tot, 1),
        asvx_prov=round(asv_prov, 1),
        asvy_prov=round(asv_prov, 1),
        rho_long_pct=round(as_tot / ac * 100.0, 2),
        rsv_prov_pct=round(rsv_prov, 2),
        satisfies_envelope=(as_tot >= min_total - 1e-6 and asv_prov >= asv_req - 1e-6),
        pingfa_all_long=all_long,
        pingfa_corner="-",
        pingfa_b_side="-",
        pingfa_h_side="-",
        pingfa_stirrup=st_str,
        pingfa_compact=f"全部纵筋 {all_long} | 箍筋 {st_str}",
        bars=bars,
    )


def detail_column_envelope(
    section_type: str,
    b_mm: float,
    h_mm: float,
    cover_mm: float,
    concrete: str,
    fy_mpa: float,
    asc_req: float,
    asx_req: float,
    asy_req: float,
    asvx_req: float,
    asvy_req: float,
    rs_req_pct: float = 0.6,
    rsv_req_pct: float = 0.4,
    steel_profile: str = "",
    stirrup_unit_spacing: float = 100.0,
) -> DetailingSpec:
    """Select practical GB 50010 / 16G101-1 bars & stirrups satisfying the cluster envelope."""
    if section_type == "circle":
        return _detail_circular_column(
            d_mm=b_mm,
            cover_mm=cover_mm,
            concrete=concrete,
            fy_mpa=fy_mpa,
            asc_req=asc_req,
            as_total_req=max(asx_req, asy_req),
            asv_req=max(asvx_req, asvy_req),
            rs_req_pct=rs_req_pct,
            rsv_req_pct=rsv_req_pct,
            stirrup_unit_spacing=stirrup_unit_spacing,
        )

    sym = _bar_symbol(fy_mpa)
    ac = b_mm * h_mm
    min_ratio_as = max(0.006 * ac, (rs_req_pct / 100.0) * ac, 4.0 * asc_req)

    def _valid_mid_counts(edge_mm: float, d_corner: int, d_side: int) -> List[int]:
        eff = max(edge_mm - 2.0 * (cover_mm + 10.0 + 0.5 * d_corner), 120.0)
        # GB 50010 §9.3.1: bar center spacing <= 300 mm (prefer <= 250 mm), clear spacing >= 50 mm
        # Prefer practical spacing >= 95 mm when possible to avoid congested 6x6 hoops on 600mm columns
        n_intervals_min = max(1, int(math.ceil(eff / 260.0)))
        n_intervals_max = max(n_intervals_min, int(math.floor(eff / (d_side + 50.0))))
        return list(range(max(0, n_intervals_min - 1), min(n_intervals_max - 1, 10) + 1))

    def _spacing_penalty(edge_mm: float, d_corner: int, n_mid: int) -> float:
        eff = max(edge_mm - 2.0 * (cover_mm + 10.0 + 0.5 * d_corner), 120.0)
        spacing = eff / max(n_mid + 1, 1)
        if spacing < 90.0:
            return 600.0 + (90.0 - spacing) * 15.0
        if spacing < 110.0:
            return 180.0 + (110.0 - spacing) * 5.0
        return 0.0

    best = None
    for d_c in LONG_BAR_DIAS:
        a_c = bar_area_mm2(d_c)
        if a_c < asc_req - 1e-6:
            continue
        side_dias = [d for d in LONG_BAR_DIAS if d_c - 6 <= d <= d_c]
        for d_b in side_dias:
            a_b = bar_area_mm2(d_b)
            b_counts = _valid_mid_counts(b_mm, d_c, d_b)
            valid_nb = [nb for nb in b_counts if 2.0 * a_c + nb * a_b >= asx_req - 1e-6]
            if not valid_nb:
                continue
            for d_h in side_dias:
                a_h = bar_area_mm2(d_h)
                h_counts = _valid_mid_counts(h_mm, d_c, d_h)
                valid_nh = [nh for nh in h_counts if 2.0 * a_c + nh * a_h >= asy_req - 1e-6]
                if not valid_nh:
                    continue
                for nb in valid_nb[:3]:
                    for nh in valid_nh[:3]:
                        as_tot = 4.0 * a_c + 2.0 * nb * a_b + 2.0 * nh * a_h
                        if as_tot < min_ratio_as - 1e-6:
                            continue
                        # Constructability penalties: strongly prefer clean uniform diameter,
                        # symmetric square counts, and non-congested spacing (>= 110 mm)
                        dia_penalty = 0.0 if (d_b == d_c and d_h == d_c) else 220.0
                        if d_b != d_h:
                            dia_penalty += 140.0
                        sym_penalty = 180.0 if (abs(b_mm - h_mm) < 1.0 and nb != nh) else 0.0
                        congestion = _spacing_penalty(b_mm, d_c, nb) + _spacing_penalty(h_mm, d_c, nh)
                        bar_count_pen = (4 + 2 * nb + 2 * nh) * 18.0
                        score = (as_tot + dia_penalty + sym_penalty + congestion + bar_count_pen, 4 + 2 * nb + 2 * nh)
                        if best is None or score < best[0]:
                            best = (score, d_c, nb, d_b, nh, d_h, as_tot)

    if best is None:
        # Heavy reinforcement fallback (e.g. mega-column with very high Asx/Asy)
        d_c = d_b = d_h = 32
        a_bar = bar_area_mm2(32)
        nb = max(1, int(math.ceil(max(asx_req - 2.0 * a_bar, 0.0) / a_bar)))
        nh = max(1, int(math.ceil(max(asy_req - 2.0 * a_bar, 0.0) / a_bar)))
        while (4 + 2 * nb + 2 * nh) * a_bar < min_ratio_as - 1e-6:
            if b_mm >= h_mm:
                nb += 1
            else:
                nh += 1
        as_tot = (4 + 2 * nb + 2 * nh) * a_bar
    else:
        _, d_c, nb, d_b, nh, d_h, as_tot = best

    a_c = bar_area_mm2(d_c)
    asx_prov = 2.0 * a_c + nb * bar_area_mm2(d_b)
    asy_prov = 2.0 * a_c + nh * bar_area_mm2(d_h)
    total_bars = 4 + 2 * nb + 2 * nh

    # Stirrup leg counts matched to longitudinal bar grid (capped at reasonable 2..6 legs)
    # legs_x resists shear along B (so limbs run along B, counted across H -> nh + 2)
    # Convention in Chinese Pingfa: (n_b × n_h) where n_b = limbs along B-face (crossing B = nb+2)
    legs_b = min(max(nb + 2, 2), 6)
    legs_h = min(max(nh + 2, 2), 6)
    # Ensure stirrup limb spacing <= 250 mm (GB 50010)
    b_core = max(b_mm - 2.0 * cover_mm, 100.0)
    h_core = max(h_mm - 2.0 * cover_mm, 100.0)
    if b_core / max(legs_b - 1, 1) > 260.0:
        legs_b = min(6, int(math.ceil(b_core / 250.0)) + 1)
    if h_core / max(legs_h - 1, 1) > 260.0:
        legs_h = min(6, int(math.ceil(h_core / 250.0)) + 1)

    chosen_st = (10, 100, 200, 0.0, 0.0, 0.0)
    for sd in STIRRUP_DIAS:
        a_sv1 = bar_area_mm2(sd)
        for s_enc, s_non in STIRRUP_SPACINGS:
            asvx_p = legs_h * a_sv1 * (stirrup_unit_spacing / s_enc)
            asvy_p = legs_b * a_sv1 * (stirrup_unit_spacing / s_enc)
            # Volumetric stirrup ratio ρ_sv = (Σl_i * A_sv1) / (A_cor * s)
            total_len = legs_h * b_core + legs_b * h_core
            rsv_p = (total_len * a_sv1) / (b_core * h_core * s_enc) * 100.0
            chosen_st = (sd, s_enc, s_non, asvx_p, asvy_p, rsv_p)
            if (
                asvx_p >= asvx_req - 1e-6
                and asvy_p >= asvy_req - 1e-6
                and rsv_p >= rsv_req_pct - 1e-6
            ):
                break
        else:
            continue
        break

    sd, s_enc, s_non, asvx_p, asvy_p, rsv_p = chosen_st

    # Compute exact 2D bar center coordinates relative to (0, 0)
    off_x = 0.5 * b_mm - cover_mm - sd - 0.5 * d_c
    off_y = 0.5 * h_mm - cover_mm - sd - 0.5 * d_c
    bars: List[RebarCoordinate] = [
        RebarCoordinate(-round(off_x, 1), -round(off_y, 1), d_c, "corner"),
        RebarCoordinate(round(off_x, 1), -round(off_y, 1), d_c, "corner"),
        RebarCoordinate(round(off_x, 1), round(off_y, 1), d_c, "corner"),
        RebarCoordinate(-round(off_x, 1), round(off_y, 1), d_c, "corner"),
    ]
    if nb > 0:
        for i in range(1, nb + 1):
            x = -off_x + (2.0 * off_x) * i / (nb + 1)
            bars.append(RebarCoordinate(round(x, 1), -round(off_y, 1), d_b, "b_mid"))
            bars.append(RebarCoordinate(round(x, 1), round(off_y, 1), d_b, "b_mid"))
    if nh > 0:
        for j in range(1, nh + 1):
            y = -off_y + (2.0 * off_y) * j / (nh + 1)
            bars.append(RebarCoordinate(-round(off_x, 1), round(y, 1), d_h, "h_mid"))
            bars.append(RebarCoordinate(round(off_x, 1), round(y, 1), d_h, "h_mid"))

    # 16G101-1 Pingfa strings
    uniform_dia = (d_b == d_c or nb == 0) and (d_h == d_c or nh == 0)
    pingfa_corner = f"4{sym}{d_c}"
    pingfa_b_side = f"{nb}{sym}{d_b}" if nb > 0 else "-"
    pingfa_h_side = f"{nh}{sym}{d_h}" if nh > 0 else "-"
    pingfa_stirrup = f"{sym}{sd}@{s_enc}/{s_non} ({legs_b}×{legs_h})"

    if uniform_dia and nb == nh:
        pingfa_all_long = f"{total_bars}{sym}{d_c}"
        pingfa_compact = f"全部纵筋 {pingfa_all_long} | 箍筋 {pingfa_stirrup}"
    else:
        pingfa_all_long = (
            f"角筋{pingfa_corner}"
            + (f" b边{pingfa_b_side}" if nb > 0 else "")
            + (f" h边{pingfa_h_side}" if nh > 0 else "")
        )
        pingfa_compact = f"{pingfa_all_long} | 箍筋 {pingfa_stirrup}"

    satisfies = (
        a_c >= asc_req - 1e-6
        and asx_prov >= asx_req - 1e-6
        and asy_prov >= asy_req - 1e-6
        and as_tot >= min_ratio_as - 1e-6
        and asvx_p >= asvx_req - 1e-6
        and asvy_p >= asvy_req - 1e-6
    )

    return DetailingSpec(
        section_type=section_type,
        b_mm=b_mm,
        h_mm=h_mm,
        cover_mm=cover_mm,
        concrete=concrete,
        steel_profile=steel_profile,
        bar_symbol=sym,
        corner_count=4,
        corner_dia=d_c,
        b_mid_count=nb,
        b_mid_dia=d_b,
        h_mid_count=nh,
        h_mid_dia=d_h,
        total_bar_count=total_bars,
        stirrup_dia=sd,
        stirrup_s_enc=s_enc,
        stirrup_s_non=s_non,
        legs_x=legs_b,
        legs_y=legs_h,
        asc_prov=round(a_c, 1),
        asx_prov=round(asx_prov, 1),
        asy_prov=round(asy_prov, 1),
        as_total_prov=round(as_tot, 1),
        asvx_prov=round(asvx_p, 1),
        asvy_prov=round(asvy_p, 1),
        rho_long_pct=round(as_tot / ac * 100.0, 2),
        rsv_prov_pct=round(rsv_p, 2),
        satisfies_envelope=satisfies,
        pingfa_all_long=pingfa_all_long,
        pingfa_corner=pingfa_corner,
        pingfa_b_side=pingfa_b_side,
        pingfa_h_side=pingfa_h_side,
        pingfa_stirrup=pingfa_stirrup,
        pingfa_compact=pingfa_compact,
        bars=bars,
    )
