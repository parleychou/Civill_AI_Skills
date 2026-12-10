# -*- coding: utf-8 -*-
"""Regression test for hole & stair perimeter beam framing in structural-plan-layout-workflow."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ENGINE_DIR = TESTS_DIR.parent
SCRIPTS_DIR = ENGINE_DIR.parent
for p in (str(ENGINE_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from cad_axes_columns import adapt_columns_to_axes, detect_columns_from_polylines
from dxf_cad_io import _resolve_layer_sets_dxf
from run_layout import _validate_layout
from secondary_beam_layout import build_secondary_beams
from tools.validate_secondary_beams import segment_intersects_polygon


class TestFrameHoleStairPerimeter(unittest.TestCase):
    def test_holes_and_stairs_surrounded_without_interior_beams(self):
        primary = [
            {"id": "1F-MB-001", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [8000.0, 0.0], "centerline": [[0.0, 0.0], [8000.0, 0.0]]},
            {"id": "1F-MB-002", "beam_type": "main_beam_body", "start": [8000.0, 0.0], "end": [8000.0, 8000.0], "centerline": [[8000.0, 0.0], [8000.0, 8000.0]]},
            {"id": "1F-MB-003", "beam_type": "main_beam_body", "start": [8000.0, 8000.0], "end": [0.0, 8000.0], "centerline": [[8000.0, 8000.0], [0.0, 8000.0]]},
            {"id": "1F-MB-004", "beam_type": "main_beam_body", "start": [0.0, 8000.0], "end": [0.0, 0.0], "centerline": [[0.0, 8000.0], [0.0, 0.0]]},
        ]
        hole_reg = [{"polygon": [[0.0, 6000.0], [2000.0, 6000.0], [2000.0, 8000.0], [0.0, 8000.0]]}]
        stair_reg = [{"polygon": [[5500.0, 0.0], [8000.0, 0.0], [8000.0, 3000.0], [5500.0, 3000.0]]}]

        sec = build_secondary_beams(
            slabs=None,
            wall_centerlines=[],
            existing_beams=primary,
            stair_regions=stair_reg,
            opening_regions=hole_reg,
            floor_prefix="1F",
            slab_beam_config={"mode": "auto"},
        )
        sources = [b["generation_source"] for b in sec]
        self.assertGreaterEqual(sources.count("hole_perimeter_beam"), 2)
        self.assertGreaterEqual(sources.count("stair_perimeter_beam"), 2)
        for b in sec:
            self.assertFalse(segment_intersects_polygon((b["start"], b["end"]), hole_reg[0]["polygon"]))
            self.assertFalse(segment_intersects_polygon((b["start"], b["end"]), stair_reg[0]["polygon"]))

    def test_d1_look_lines_excluded_from_openings_and_d9_thin_column_filter(self):
        # D1: look_lines must NEVER be merged into active_opening
        ls = _resolve_layer_sets_dxf({"look_lines": ["0-AE-FLOR"], "opening": ["AE-HOLE"]}, is_roof=False)
        self.assertEqual(ls["active_opening"], {"AE-HOLE"})
        self.assertNotIn("0-AE-FLOR", ls["active_opening"])

        # D9 + L/B < 4 rule: reject thin 200x500 / 32x550 AND elongated L/B>=4 shear wall (300x1500)
        # while keeping 600x600, 800x600, and 300x1000 (L/B=3.33 < 4) columns
        polys = [
            {"closed": True, "points": [[0, 0], [600, 0], [600, 600], [0, 600]]},
            {"closed": True, "points": [[2000, 0], [2800, 0], [2800, 600], [2000, 600]]},
            {"closed": True, "points": [[3000, 0], [3300, 0], [3300, 1000], [3000, 1000]]},  # L/B=3.33 < 4 -> column
            {"closed": True, "points": [[4000, 0], [4500, 0], [4500, 200], [4000, 200]]},    # thin stub (<250mm)
            {"closed": True, "points": [[6000, 0], [6550, 0], [6550, 32], [6000, 32]]},      # thin frame
            {"closed": True, "points": [[8000, 0], [8300, 0], [8300, 1500], [8000, 1500]]},  # L/B=5.0 >= 4 -> wall
        ]
        cols = detect_columns_from_polylines(polys)
        self.assertEqual(len(cols), 3)

        # Column adaptation to axis intersections records exact EccX / EccY
        axes = [
            {"id": "AX-1", "start": [0.0, 100.0], "end": [6000.0, 100.0]},
            {"id": "AX-2", "start": [100.0, 0.0], "end": [100.0, 6000.0]},
        ]
        adapted = adapt_columns_to_axes([cols[0]], axes)
        self.assertEqual(adapted[0]["center"], [100.0, 100.0])
        self.assertAlmostEqual(adapted[0]["ecc_x"], 200.0, delta=0.5)
        self.assertAlmostEqual(adapted[0]["ecc_y"], 200.0, delta=0.5)

        # D2: empty layout must fail validation gate
        empty_res = _validate_layout(
            {"axes": [], "columns": [], "main_beams": [], "slabs": [], "secondary_beams": [], "wall_centerlines": [], "beams": []},
            {"stair_regions": [], "opening_regions": []},
        )
        self.assertFalse(empty_res["passed"])
        self.assertGreaterEqual(len(empty_res["validation_errors"]), 4)

    def test_frame_loads_e3_e4_e6_e7_and_nsmcp50_contract(self):
        from build_nsmodel import STANDALONE_USINGS, generate_nsmodel_csharp
        from load_assignment import assign_floor_loads, collinear_projection_overlap, validate_floor_loads

        # E7: orthogonal crossing wall must NOT match beam
        ov, _ = collinear_projection_overlap([4000.0, 0.0], [4000.0, 4000.0], [0.0, 2000.0], [8000.0, 2000.0])
        self.assertEqual(ov, 0.0)

        slabs = [
            {"id": "SLAB-001", "polygon": [[0, 0], [4000, 0], [4000, 2000], [0, 2000]], "center": [2000, 1000], "area": 8e6, "thickness": 120, "room_is_hole": False, "is_stair": False},
            {"id": "SLAB-002", "polygon": [[0, 2000], [4000, 2000], [4000, 4000], [0, 4000]], "center": [2000, 3000], "area": 8e6, "thickness": 120, "room_is_hole": False, "is_stair": True},
        ]
        beams = [
            {"id": "1F-SB-001", "beam_type": "secondary_beam", "generation_source": "wall_centerline", "start": [0.0, 2000.0], "end": [4000.0, 2000.0], "span": 4000.0, "section": {"width": 200, "depth": 450, "label": "200x450"}},
        ]
        walls = [{"id": "WALL-001", "start": [0.0, 2000.0], "end": [4000.0, 2000.0]}]
        lres = assign_floor_loads(slabs, beams, walls, story_height_mm=3600.0)
        self.assertEqual(len(lres["replaced_infill_walls"]), 1)
        self.assertEqual(len(lres["active_infill_walls"]), 0)
        self.assertTrue(validate_floor_loads(slabs)["loads_passed"])
        self.assertEqual(slabs[1]["live"], 3.5)

        # E6: _validate_layout must NOT fail wall_aligned_failures when WALL-001 was replaced by 1F-SB-001
        val = _validate_layout(
            {
                "axes": [{"id": "AX-1"}, {"id": "AX-2"}],
                "columns": [{"id": "C001"}],
                "main_beams": [{"id": "1F-MB-001", "section": {"label": "250x550"}}],
                "slabs": slabs,
                "secondary_beams": beams,
                "beams": beams,
                "wall_centerlines": lres["active_infill_walls"],
                "replaced_wall_centerlines": lres["replaced_infill_walls"],
                "load_summary": lres["load_summary"],
            },
            {"stair_regions": [], "opening_regions": []},
        )
        self.assertEqual(val["wall_aligned_failures"], 0)
        self.assertTrue(val["loads_passed"])
        self.assertTrue(val["passed"])

        # E10: NSMcp 5.0 C# includes using NSFramework.NSModel; and Dead/Live
        self.assertIn("using NSFramework.NSModel;", STANDALONE_USINGS)
        cs_code, _ = generate_nsmodel_csharp(
            {"base_elevation_mm": 0.0, "floors": [{"floor_name": "1F", "std_flr": "1F", "height": 3600, "columns": [], "beams": beams, "slabs": slabs}]}
        )
        self.assertIn("Dead = ", cs_code)
        self.assertIn("Live = 3.5", cs_code)

    def test_frame_slab_area_coverage_and_disconnected_joint_repair(self):
        from slab_closure_review import close_disconnected_frame_loops, evaluate_frame_slab_area_coverage
        from slab_topology import build_slab_topology

        beam_groups = {
            "main_beams": [
                {"id": "MB-1", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [6000.0, 0.0], "span": 6000.0},
                {"id": "MB-2", "beam_type": "main_beam_body", "start": [6000.0, 0.0], "end": [6000.0, 6000.0], "span": 6000.0},
                {"id": "MB-3", "beam_type": "main_beam_body", "start": [6000.0, 6000.0], "end": [0.0, 6000.0], "span": 6000.0},
                {"id": "MB-4", "beam_type": "main_beam_body", "start": [0.0, 6000.0], "end": [0.0, 0.0], "span": 6000.0},
                {"id": "MB-5", "beam_type": "main_beam_body", "start": [6100.0, 0.0], "end": [12000.0, 0.0], "span": 5900.0},
                {"id": "MB-6", "beam_type": "main_beam_body", "start": [12000.0, 0.0], "end": [12000.0, 5900.0], "span": 5900.0},
                {"id": "MB-7", "beam_type": "main_beam_body", "start": [6000.0, 6000.0], "end": [11900.0, 6000.0], "span": 5900.0},
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        cov_before = evaluate_frame_slab_area_coverage(build_slab_topology(beam_groups["main_beams"])["slabs"], beam_groups["main_beams"])
        self.assertFalse(cov_before["slab_coverage_passed"])
        self.assertLess(cov_before["slab_area_coverage_ratio"], 0.60)

        rep = close_disconnected_frame_loops([], beam_groups, gap_tol=350.0)
        self.assertGreaterEqual(rep["repairs_count"], 2)
        cov_after = evaluate_frame_slab_area_coverage(build_slab_topology(beam_groups["main_beams"])["slabs"], beam_groups["main_beams"])
        self.assertTrue(cov_after["slab_coverage_passed"])
        self.assertAlmostEqual(cov_after["slab_area_m2"], 72.0, delta=0.5)
        self.assertEqual(cov_after["remaining_disconnected_joints_count"], 0)

    def test_frame_roof_reviews_lower_walls_and_supports_single_double_cross_modes(self):
        from secondary_beam_layout import normalize_slab_beam_config
        from top_floor_beam_inheritance import apply_top_floor_secondary_beam_projection

        # Verify Chinese mode aliases: 单次梁, 双次梁, 十字梁
        self.assertEqual(normalize_slab_beam_config({"mode": "单次梁"})["mode"], "one_way")
        self.assertEqual(normalize_slab_beam_config({"mode": "双次梁"})["mode"], "double")
        self.assertEqual(normalize_slab_beam_config({"mode": "十字梁"})["mode"], "cross")

        axes = [
            {"id": "AX-1", "start": [0.0, 0.0], "end": [8400.0, 0.0]},
            {"id": "AX-2", "start": [0.0, 7200.0], "end": [8400.0, 7200.0]},
            {"id": "AX-3", "start": [0.0, 0.0], "end": [0.0, 7200.0]},
            {"id": "AX-4", "start": [8400.0, 0.0], "end": [8400.0, 7200.0]},
        ]
        primary = [
            {"id": "RF-MB-001", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [8400.0, 0.0], "span": 8400.0},
            {"id": "RF-MB-002", "beam_type": "main_beam_body", "start": [8400.0, 0.0], "end": [8400.0, 7200.0], "span": 7200.0},
            {"id": "RF-MB-003", "beam_type": "main_beam_body", "start": [8400.0, 7200.0], "end": [0.0, 7200.0], "span": 8400.0},
            {"id": "RF-MB-004", "beam_type": "main_beam_body", "start": [0.0, 7200.0], "end": [0.0, 0.0], "span": 7200.0},
        ]
        roof_base = {
            "floor_prefix": "RF",
            "axes": axes,
            "boundary_polygon": [[-500.0, -500.0], [8900.0, -500.0], [8900.0, 7700.0], [-500.0, 7700.0]],
            "main_beams": list(primary),
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
            "wall_centerlines": [],
            "look_line_regions": [],
        }

        # Case 1: Lower floor has a structural wall + partition wall, roof has NO walls above
        lower_with_walls = {
            "axes": axes,
            "shear_walls": [{"id": "SW-1", "start": [2800.0, 0.0], "end": [2800.0, 7200.0]}],
            "wall_centerlines": [{"id": "W-1", "start": [5600.0, 0.0], "end": [5600.0, 7200.0], "thickness": 200.0}],
            "replaced_wall_centerlines": [],
            "secondary_beams": [],
        }
        res_walls = apply_top_floor_secondary_beam_projection(roof_base, lower_with_walls)
        self.assertIn("roof_beam_above_lower_structural_wall", [b.get("generation_source") for b in res_walls["main_beams"]])
        self.assertIn("roof_wall_below_reference", [b.get("generation_source") for b in res_walls["secondary_beams"]])

        # Case 2: No reference walls at all -> 十字梁 / 单次梁 / 双次梁
        lower_empty = {"axes": axes, "shear_walls": [], "wall_centerlines": [], "replaced_wall_centerlines": [], "secondary_beams": []}
        for mode_label, exp_cnt in [("十字梁", 2), ("单次梁", 1), ("双次梁", 2)]:
            res_open = apply_top_floor_secondary_beam_projection(
                dict(roof_base, main_beams=list(primary), secondary_beams=[]),
                lower_empty,
                slab_beam_config={"mode": mode_label, "trigger_span_mm": 6000.0},
            )
            self.assertEqual(len(res_open["secondary_beams"]), exp_cnt, f"Frame roof mode '{mode_label}' expected {exp_cnt} beams")

    def test_frame_section_harmonization_and_engineering_audit(self):
        from slab_closure_review import harmonize_frame_structural_sections, run_frame_engineering_audit

        slabs = [
            {"id": "SLAB-001", "polygon": [[0, 0], [4500, 0], [4500, 4500], [0, 4500]], "area": 20.25e6, "short_span": 4500.0, "thickness": 110, "room_is_hole": False, "dead": 5.5, "live": 2.0}
        ]
        beam_groups = {
            "main_beams": [
                {"id": "MB-1", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [4500.0, 0.0], "span": 4500.0, "section": {"width": 250, "depth": 400, "label": "250x400"}},
            ],
            "validation_beams": [],
            "cantilever_beams": [
                {"id": "CB-1", "beam_type": "cantilever_beam", "start": [4500.0, 0.0], "end": [7500.0, 0.0], "span": 3000.0, "section": {"width": 250, "depth": 450, "label": "250x450"}},
            ],
            "edge_beams": [],
            "secondary_beams": [
                {"id": "SB-1", "beam_type": "secondary_beam", "start": [2250.0, 0.0], "end": [2250.0, 4500.0], "span": 4500.0, "section": {"width": 200, "depth": 500, "label": "200x500"}},
            ],
        }
        harm = harmonize_frame_structural_sections(slabs, beam_groups, is_roof=True)
        self.assertEqual(harm["bumped_primary_beams"], 1)
        self.assertGreaterEqual(beam_groups["main_beams"][0]["section"]["depth"], 550)
        self.assertGreaterEqual(slabs[0]["thickness"], 130)
        audit = run_frame_engineering_audit(
            slabs, [], beam_groups["main_beams"] + beam_groups["cantilever_beams"] + beam_groups["secondary_beams"], {"beam_load_total_kn": 40.0}, is_roof=True
        )
        self.assertEqual(audit["secondary_deeper_than_primary_count"], 0)
        self.assertTrue(audit["min_roof_thickness_ok"])

    def test_frame_hard_rule_axis_parallel_within_5_deg(self):
        from slab_closure_review import audit_frame_axis_parallel_alignment, enforce_frame_axis_parallel_alignment

        axes = [
            {"id": "AX-H", "start": [0.0, 0.0], "end": [10000.0, 0.0]},
            {"id": "AX-V", "start": [0.0, 0.0], "end": [0.0, 10000.0]},
        ]
        beam_groups = {
            "main_beams": [
                {"id": "MB-1", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [6000.0, 315.0], "span": 6008.3},  # ~3.0 deg
                {"id": "MB-DIAG", "beam_type": "main_beam_body", "start": [0.0, 4000.0], "end": [5000.0, 5340.0], "span": 5176.0},  # ~15 deg
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        self.assertEqual(len(audit_frame_axis_parallel_alignment(beam_groups["main_beams"], axes)), 1)
        rep = enforce_frame_axis_parallel_alignment(beam_groups, axes, max_angle_deg=5.0)
        self.assertEqual(rep["aligned_count"], 1)
        self.assertEqual(audit_frame_axis_parallel_alignment(beam_groups["main_beams"], axes), [])
        self.assertAlmostEqual(beam_groups["main_beams"][0]["start"][1], beam_groups["main_beams"][0]["end"][1], delta=0.1)
        self.assertAlmostEqual(beam_groups["main_beams"][1]["end"][1], 5340.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
