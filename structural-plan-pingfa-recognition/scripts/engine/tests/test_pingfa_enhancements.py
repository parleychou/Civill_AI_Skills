from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from pingfa_config import layer_matches, load_config, strip_layer_prefix  # noqa: E402
from pingfa_parser import (  # noqa: E402
    classify_beam_role,
    classify_draft_text,
    normalize_cad_text,
    parse_beam_annotation,
    parse_beam_longitudinal_area,
    parse_beam_stirrup_value,
    parse_slab_rebar_area_per_m,
    parse_slab_support_bar_text,
    parse_slab_xy_rebar,
)
from slab_rebar_check import compute_slab_edge_totals  # noqa: E402


def test_layer_prefix_stripping_and_matching():
    assert strip_layer_prefix("FLOOR-PLAN$0$S-BEAM-I") == "S-BEAM-I"
    assert strip_layer_prefix("XREF_GRID|DOTE") == "DOTE"
    assert layer_matches("FLOOR-PLAN$0$S-BEAM-I", ["S-BEAM", "BEAM-I"], ["TEXT", "AUTO"])
    assert not layer_matches("FLOOR-PLAN$0$S-BEAM-TEXT", ["S-BEAM"], ["TEXT", "AUTO"])
    assert not layer_matches("beam_centerline_auto", ["BEAM"], ["AUTO"])
    assert layer_matches("XREF|AXIS", ["AXIS", "DOTE"], ["TEXT"])


def test_cad_symbol_normalization():
    assert normalize_cad_text("3%%13222+(2%%13012)") == "3Φ22+(2Φ12)"
    assert normalize_cad_text("3C18;4E20") == "3Φ18;4Φ20"
    assert normalize_cad_text("C8@100/200(2)") == "Φ8@100/200(2)"
    assert normalize_cad_text("G4C12") == "G4Φ12"
    # Concrete grade C30 must NOT be turned into Φ30
    assert "C30" in normalize_cad_text("混凝土强度等级C30")


def test_16g101_beam_marks_and_sections():
    p1 = parse_beam_annotation("KL7(5A) 300x700 Y500x250 (-0.100)")
    assert p1["mark"] == "KL7"
    assert p1["role"] == "main"
    assert p1["normal_spans"] == 5 and p1["cantilever_ends"] == 1
    assert p1["section"] == [300, 700]
    assert p1["haunch"] == {"type": "vertical", "c1": 500, "c2": 250}
    assert p1["elevation_diff"] == -0.1

    p2 = parse_beam_annotation("Lg7(5) 250x500 PY400x200")
    assert p2["mark"] == "Lg7"
    assert p2["role"] == "secondary"
    assert p2["haunch"] == {"type": "horizontal", "c1": 400, "c2": 200}

    p3 = parse_beam_annotation("XL1 300x700/500")
    assert p3["mark"] == "XL1"
    assert p3["section"] == [300, 700]
    assert p3["end_height"] == 500

    p4 = parse_beam_annotation("JZLg2(2) 250x650")
    assert p4["mark"] == "JZLg2"
    assert p4["role"] == "secondary"
    assert classify_beam_role("KBL2") == "main"
    assert classify_beam_role("TZL1") == "main"

    # Additional stirrup vs longitudinal bar
    p5 = parse_beam_annotation("8Φ10(2)")
    assert p5["is_additional_stirrup"] is True
    assert p5["kind"] == "additional_stirrup"

    p6 = parse_beam_annotation("N6Φ22")
    assert p6["is_side_or_torsion"] is True
    assert p6["kind"] == "torsion_bar"


def test_16g101_beam_rebar_area_math():
    # 6Φ25 2(-2)/4 -> MUST be 6 bars of d=25, NOT 6+2+4!
    expected_6d25 = round(6 * math.pi * 25**2 / 4 / 100, 3)
    assert parse_beam_longitudinal_area("6Φ25 4/2") == expected_6d25
    assert parse_beam_longitudinal_area("6Φ25 2(-2)/4") == expected_6d25

    # Explicit multi-row mixed diameter with non-anchoring count: 2Φ25+3Φ22(-3)/5Φ25
    expected_mixed = round((7 * math.pi * 25**2 + 3 * math.pi * 22**2) / 4 / 100, 3)
    assert parse_beam_longitudinal_area("2Φ25+3Φ22(-3)/5Φ25") == expected_mixed

    # Erection bars & through bars
    expected_erect = round((2 * math.pi * 22**2 + 4 * math.pi * 12**2) / 4 / 100, 3)
    assert parse_beam_longitudinal_area("2Φ22+(4Φ12)") == expected_erect
    assert parse_beam_longitudinal_area("架立筋:(2Φ12)") == round(2 * math.pi * 12**2 / 4 / 100, 3)


def test_16g101_beam_stirrup_math():
    # Standard Φ10@100/200(4)
    s1 = parse_beam_stirrup_value("Φ10@100/200(4)")
    assert s1 is not None
    assert s1["dense"] == round(math.pi * 100 / 4 * 4 / 100, 3)
    assert s1["normal"] == round(math.pi * 100 / 4 * 4 / 200, 3)

    # Dual legs + end count prefix: 18Φ12@150(4)/200(2) (16G101-1 p. 28!)
    s2 = parse_beam_stirrup_value("18Φ12@150(4)/200(2)")
    assert s2 is not None
    assert s2["dense"] == round(math.pi * 144 / 4 * 4 / 150, 3)
    assert s2["normal"] == round(math.pi * 144 / 4 * 2 / 200, 3)
    assert s2["dense_legs"] == 4.0 and s2["normal_legs"] == 2.0


def test_16g101_slab_rebar_and_support_totals():
    # Single bar Φ10@150
    a10 = round(math.pi * 100 / 4 * 1000 / 150 / 100, 3)
    assert parse_slab_rebar_area_per_m("C10@150") == a10

    # Alternating bar (隔一布一) Φ10/12@100 (16G101-1 p. 40!)
    a_alt = round(((math.pi * 100 / 4 + math.pi * 144 / 4) / 2) * 1000 / 100 / 100, 3)
    assert parse_slab_rebar_area_per_m("Φ10/12@100") == a_alt

    # Separate X & Y bottom bars (16G101-1 p. 44 LB2)
    xy = parse_slab_xy_rebar("XΦ10@150; YΦ8@150")
    a8 = round(math.pi * 64 / 4 * 1000 / 150 / 100, 3)
    assert xy == {"x": a10, "y": a8}

    # Constructive Xc&Yc
    xy_c = parse_slab_xy_rebar("Xc&YcΦ8@200")
    a8_200 = round(math.pi * 64 / 4 * 1000 / 200 / 100, 3)
    assert xy_c == {"x": a8_200, "y": a8_200}

    # Circled support bar & reused mark
    sb1 = parse_slab_support_bar_text("⑦Φ12@100(5A)")
    assert sb1["bar_no"] == "7" and sb1["spec"] == "Φ12@100" and sb1["span_text"] == "5A"
    sb2 = parse_slab_support_bar_text("⑦(2)")
    assert sb2["bar_no"] == "7" and sb2["is_reused_ref"] is True

    # Support total uses TOP through rebar (T:) + support non-through rebar, with correct X/Y axis!
    # Left/right vertical edges -> X direction; Top/bottom horizontal edges -> Y direction
    bot_xy, edge_tot = compute_slab_edge_totals(
        bottom_rebar="XΦ10@150; YΦ8@150",
        top_rebar="XΦ8@200; YΦ10@200",
        support_rebars={"left": [{"top_support_rebar": "Φ10@200"}], "top": [{"top_support_rebar": "Φ12@200"}]},
    )
    a10_200 = round(math.pi * 100 / 4 * 1000 / 200 / 100, 3)
    a12_200 = round(math.pi * 144 / 4 * 1000 / 200 / 100, 3)
    assert bot_xy == {"x": a10, "y": a8}
    assert edge_tot["left"] == round(a8_200 + a10_200, 3)
    assert edge_tot["top"] == round(a10_200 + a12_200, 3)


def test_draft_classifier_and_config_loading():
    assert classify_draft_text("KL1(4) 300x700") == "beam:beam_mark"
    assert classify_draft_text("KZ3") == "column_mark:KZ"
    assert classify_draft_text("LB5") == "slab_mark:LB"
    assert classify_draft_text("SJB1") == "slab_detail:SJB"
    assert classify_draft_text("BD2") == "slab_detail:BD"

    with tempfile.TemporaryDirectory() as tmp:
        cfg_file = Path(tmp) / "pingfa_config.json"
        cfg_file.write_text(json.dumps({"project_name": "demo", "ydb_floor_no": 2, "layers": {"axis": ["MY-AXIS"]}}), encoding="utf-8")
        cfg = load_config(cfg_file)
        assert cfg["project_name"] == "demo"
        assert cfg["ydb_floor_no"] == 2
        assert cfg["layers"]["axis"] == ["MY-AXIS"]
        # Deep merge preserved other default layers
        assert "S-BEAM-TEXT" in cfg["layers"]["beam_text"]


def main() -> None:
    test_layer_prefix_stripping_and_matching()
    test_cad_symbol_normalization()
    test_16g101_beam_marks_and_sections()
    test_16g101_beam_rebar_area_math()
    test_16g101_beam_stirrup_math()
    test_16g101_slab_rebar_and_support_totals()
    test_draft_classifier_and_config_loading()
    print("ok")


if __name__ == "__main__":
    main()
