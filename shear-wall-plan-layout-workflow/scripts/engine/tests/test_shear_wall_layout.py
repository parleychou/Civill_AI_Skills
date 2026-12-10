# -*- coding: utf-8 -*-
"""Regression test suite for shear-wall-plan-layout-workflow engine & NSModel codegen."""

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

from build_nsmodel import generate_shear_nsmodel_csharp
from floor_propagation import propagate_columns_and_check_walls_upward
from geometry_utils import segment_intersects_polygon_interior
from joint_review import audit_beam_wall_overlaps, prevent_overlapping_beams_and_walls, review_and_merge_close_joints
from shear_layout_pipeline import build_shear_floor_layout, validate_shear_layout
from shear_wall_extractor import classify_shear_wall_assemblies, decompose_shear_wall_polygon, retrieve_shear_walls_and_columns


def _rect(x0, y0, x1, y1, layer="0-S_WALL"):
    return {"layer": layer, "closed": True, "points": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


class TestShearWallLayout(unittest.TestCase):
    def test_l_and_u_core_wall_decomposition_and_junction_closure(self):
        # 6-vertex L-wall (200mm thick): horizontal [0..2400] at y=0, vertical [0..3000] at x=0
        l_poly = [[-100, -100], [2400, -100], [2400, 100], [100, 100], [100, 3000], [-100, 3000]]
        limbs = decompose_shear_wall_polygon(l_poly, min_thickness=120.0, max_thickness=450.0)
        self.assertEqual(len(limbs), 2)
        for lb in limbs:
            self.assertAlmostEqual(lb["thickness"], 200.0, delta=2.0)
        # Watertight L-corner: both limbs must meet at (0, 0)
        endpoints = {tuple(round(v, 0) for v in p) for lb in limbs for p in (lb["start"], lb["end"])}
        self.assertIn((0.0, 0.0), endpoints)

    def test_full_pipeline_holes_stairs_surrounded_never_inside(self):
        l_wall = {"layer": "0-S_WALL", "closed": True, "points": [[-100, -100], [2400, -100], [2400, 100], [100, 100], [100, 3000], [-100, 3000]]}
        # U-shaped elevator core pocket at top-middle (top limb centered on AX-002 y=9000; doorway on bottom -> link beam + auto core shaft)
        u_core = {
            "layer": "0-S_WALL",
            "closed": True,
            "points": [
                [3800, 6600], [4200, 6600], [4200, 6800], [4000, 6800],
                [4000, 8900], [5800, 8900], [5800, 6800], [5600, 6800],
                [5600, 6600], [6000, 6600], [6000, 9100], [3800, 9100],
            ],
        }
        geom = {
            "doc_name": "unit_test_shear.dxf",
            "axes": [
                {"id": "AX-001", "start": [0.0, 0.0], "end": [12000.0, 0.0]},
                {"id": "AX-002", "start": [0.0, 9000.0], "end": [12000.0, 9000.0]},
                {"id": "AX-003", "start": [0.0, 0.0], "end": [0.0, 9000.0]},
                {"id": "AX-004", "start": [6000.0, 0.0], "end": [6000.0, 9000.0]},
                {"id": "AX-005", "start": [12000.0, 0.0], "end": [12000.0, 9000.0]},
            ],
            "shear_wall_polylines": [
                l_wall,
                u_core,
                _rect(-100, 4600, 100, 9000),
                _rect(5900, 0, 6100, 3500),
                _rect(11900, 0, 12100, 9000),
                _rect(9800, 8800, 10200, 9200),  # 400x400 RC column pier
            ],
            "shear_wall_lines": [],
            "columns": [],
            "look_lines": [
                {"layer": "FrameLine_Room", "start": [0.0, -1500.0], "end": [12000.0, -1500.0]},
                {"layer": "FrameLine_Room", "start": [0.0, 0.0], "end": [0.0, -1500.0]},
                {"layer": "FrameLine_Room", "start": [12000.0, 0.0], "end": [12000.0, -1500.0]},
            ],
            "opening_regions": [{"polygon": [[0.0, 7500.0], [2000.0, 7500.0], [2000.0, 9000.0], [0.0, 9000.0]], "center": [1000.0, 8250.0]}],
            "stair_regions": [{"polygon": [[9600.0, 0.0], [12000.0, 0.0], [12000.0, 3600.0], [9600.0, 3600.0]], "center": [10800.0, 1800.0]}],
            "infill_wall_polylines": [_rect(0.0, 3900.0, 6000.0, 4100.0, layer="0-AE-WALL")],
            "infill_wall_lines": [],
            "door_window_segments": [],
            "room_texts": [],
        }

        lay = build_shear_floor_layout(geom, floor_prefix="2F")
        val = validate_shear_layout(lay, geom)

        self.assertTrue(val["passed"], msg=f"Validation failed: {val}")
        self.assertEqual(val["stair_interior_violations"], 0)
        self.assertEqual(val["opening_interior_violations"], 0)
        self.assertGreaterEqual(len(lay["shear_walls"]), 7)
        self.assertGreaterEqual(len(lay["columns"]), 1)
        self.assertGreaterEqual(len(lay["link_beams"]), 2)
        self.assertGreaterEqual(len(lay["core_shaft_openings"]), 1, "Expected U-shaped core pocket detected as shaft")

        sec_sources = [b["generation_source"] for b in lay["secondary_beams"]]
        self.assertGreaterEqual(sec_sources.count("hole_perimeter_beam"), 2)
        self.assertGreaterEqual(sec_sources.count("stair_perimeter_beam"), 2)
        self.assertIn("wall_centerline", sec_sources)

        for b in lay["beams"]:
            self.assertFalse(segment_intersects_polygon_interior(b["start"], b["end"], geom["opening_regions"][0]["polygon"]))
            self.assertFalse(segment_intersects_polygon_interior(b["start"], b["end"], geom["stair_regions"][0]["polygon"]))
            for cs in lay["core_shaft_openings"]:
                self.assertFalse(segment_intersects_polygon_interior(b["start"], b["end"], cs["polygon"]))

        self.assertGreaterEqual(sum(1 for s in lay["slabs"] if s["room_is_hole"]), 2)
        self.assertEqual(sum(1 for s in lay["slabs"] if s["is_stair"]), 1)

        # Verify NSMcp C# emission includes NSWallSection + NSWall + NSColumn + NSBeam + NSSlabDetails
        cs_code, stats = generate_shear_nsmodel_csharp(
            {
                "project_name": "unit_test",
                "base_elevation_mm": 0.0,
                "floors": [{"floor_name": "2F", "std_flr": "2F", "height": 3000, **lay}],
            }
        )
        self.assertIn("new NSWallSection", cs_code)
        self.assertIn("new NSWall {", cs_code)
        self.assertIn("new NSColumn(true)", cs_code)
        self.assertIn("new NSBeam {", cs_code)
        self.assertIn("RoomIsHole = true", cs_code)
        self.assertEqual(stats["authored_shear_walls"], len(lay["shear_walls"]))

    def test_cross_floor_column_propagation_and_wall_continuity(self):
        axes = [{"id": "AX-1", "start": [0.0, 0.0], "end": [6000.0, 0.0]}]
        sw1 = [{"id": "1F-SW-001", "start": [0.0, 0.0], "end": [2000.0, 0.0], "thickness": 200}]
        cols1 = [{"id": "C001", "center": [6000.0, 0.0], "width": 400, "height": 400}]
        states = [
            {"floor_name": "1F", "axes": axes, "columns": cols1, "shear_walls": sw1, "is_roof": False},
            {"floor_name": "2F", "axes": axes, "columns": [], "shear_walls": sw1, "is_roof": False},
        ]
        res = propagate_columns_and_check_walls_upward(states)
        self.assertEqual(res[1]["inherited_columns"], 1)
        self.assertEqual(len(res[1]["columns"]), 1)
        self.assertAlmostEqual(res[1]["wall_continuity_ratio"], 1.0)

    def test_mixed_frame_shear_wall_axes_and_empty_validation_gate(self):
        # Mixed frame-shear-wall bay: 600x800 columns + offset shear wall (no arch axis along wall)
        geom = {
            "doc_name": "mixed_frame_shear.dxf",
            "axes": [
                {"id": "AX-001", "start": [0.0, 0.0], "end": [12000.0, 0.0]},
                {"id": "AX-002", "start": [0.0, 7200.0], "end": [12000.0, 7200.0]},
                {"id": "AX-003", "start": [0.0, 0.0], "end": [0.0, 7200.0]},
                {"id": "AX-004", "start": [12000.0, 0.0], "end": [12000.0, 7200.0]},
            ],
            "shear_wall_polylines": [
                _rect(-300, -400, 300, 400),        # 600x800 column at (0, 0)
                _rect(-300, 6800, 300, 7600),       # 600x800 column at (0, 7200)
                _rect(11700, -400, 12300, 400),     # 600x800 column at (12000, 0)
                _rect(11700, 6800, 12300, 7600),    # 600x800 column at (12000, 7200)
                _rect(5850, 400, 6150, 4000),       # Q300 vertical shear wall at x=6000 (no arch axis at x=6000, 400mm offset from y=0)
                _rect(5700, 6900, 6300, 7500),      # 600x600 column at (6000, 7200) aligned with wall axis!
            ],
            "shear_wall_lines": [],
            "columns": [],
            "look_lines": [],
            "opening_regions": [],
            "stair_regions": [],
            "infill_wall_polylines": [],
            "infill_wall_lines": [],
            "door_window_segments": [],
            "room_texts": [],
        }
        lay = build_shear_floor_layout(geom, floor_prefix="2F")
        val = validate_shear_layout(lay, geom)
        self.assertTrue(val["passed"], msg=f"Mixed frame-shear-wall validation failed: {val}")
        self.assertEqual(val["wall_interior_violations"], 0)
        # Shear-wall axis generated along x=6000
        self.assertGreaterEqual(len(lay["shear_wall_axes"]), 1)
        self.assertEqual(len(lay["columns"]), 5)
        self.assertEqual(len(lay["shear_walls"]), 1)
        # Main beams connect both sides of the offset shear wall to columns AND along the wall axis to top column
        self.assertGreaterEqual(len(lay["main_beams"]), 6)
        self.assertGreaterEqual(val["slab_area_m2"], 80.0)

        # Empty layout must fail validation gate (D2)
        empty_val = validate_shear_layout({"axes": [], "shear_walls": [], "columns": [], "beams": [], "slabs": []}, {})
        self.assertFalse(empty_val["passed"])
        self.assertGreaterEqual(len(empty_val["validation_errors"]), 3)

    def test_embedded_end_column_wall_reset_and_axis_adaptation(self):
        # 8-vertex hammerhead polygon: 300mm vertical shear wall at x=6000 (y=600..4500) + 600x600 end column at bottom (y=0..600)
        # Architectural south axis AX-001 sits at y=100 (flush eccentricity: actual_y=300 -> loc_y=100, ecc_y=+200)
        hammerhead = {
            "layer": "0-S_WALL",
            "closed": True,
            "points": [
                [5850, 600], [5700, 600], [5700, 0], [6300, 0],
                [6300, 600], [6150, 600], [6150, 4500], [5850, 4500],
            ],
        }
        # Left 600x800 flush column: x=-100..500 (actual_x=200), y=0..800 (actual_y=400) near axis intersection (0, 100)
        geom = {
            "doc_name": "end_column_test.dxf",
            "axes": [
                {"id": "AX-001", "start": [0.0, 100.0], "end": [12000.0, 100.0]},
                {"id": "AX-002", "start": [0.0, 7200.0], "end": [12000.0, 7200.0]},
                {"id": "AX-003", "start": [0.0, 100.0], "end": [0.0, 7200.0]},
                {"id": "AX-004", "start": [6000.0, 100.0], "end": [6000.0, 7200.0]},
                {"id": "AX-005", "start": [12000.0, 100.0], "end": [12000.0, 7200.0]},
            ],
            "shear_wall_polylines": [
                hammerhead,
                _rect(-100, 0, 500, 800),        # 600x800 column -> snaps to (0, 100) with ecc=(+200, +300)
                _rect(-100, 6800, 500, 7600),    # 600x800 column -> snaps to (0, 7200) with ecc=(+200, 0)
                _rect(5700, 6900, 6300, 7500),   # 600x600 column -> snaps to (6000, 7200)
                _rect(11700, 0, 12300, 600),     # 600x600 column -> snaps to (12000, 100) with ecc=(0, +200)
                _rect(11700, 6900, 12300, 7500), # 600x600 column -> snaps to (12000, 7200)
            ],
            "shear_wall_lines": [],
            "columns": [],
            "look_lines": [],
            "opening_regions": [],
            "stair_regions": [],
            "infill_wall_polylines": [],
            "infill_wall_lines": [],
            "door_window_segments": [],
            "room_texts": [],
        }
        lay = build_shear_floor_layout(geom, floor_prefix="2F")
        # End-column must be recognized (5 standalone + 1 embedded = 6 total columns)
        self.assertEqual(len(lay["columns"]), 6)
        end_cols = [c for c in lay["columns"] if c.get("is_end_column")]
        self.assertEqual(len(end_cols), 1)
        ec = end_cols[0]
        # Adapted to exact axis intersection (6000, 100) with EccY=+200
        self.assertEqual(ec["center"], [6000.0, 100.0])
        self.assertAlmostEqual(ec["ecc_x"], 0.0, delta=0.5)
        self.assertAlmostEqual(ec["ecc_y"], 200.0, delta=0.5)
        # Shear wall endpoint MUST be reset to the end-column's adapted location point (6000, 100)
        sw = lay["shear_walls"][0]
        self.assertIn([6000.0, 100.0], [sw["start"], sw["end"]])
        # Beams along AX-001 (y=100) must be perfectly horizontal (zero kink!)
        south_beams = [b for b in lay["main_beams"] if abs(b["start"][1] - 100.0) < 1.0 and abs(b["end"][1] - 100.0) < 1.0]
        self.assertEqual(len(south_beams), 2)
        # NSModel C# must emit Eccx / Eccy
        cs_code, _ = generate_shear_nsmodel_csharp(
            {"project_name": "ecc_test", "base_elevation_mm": 0.0, "floors": [{"floor_name": "2F", "std_flr": "2F", "height": 4500, **lay}]}
        )
        self.assertIn("Eccx = 200", cs_code)
        self.assertIn("Eccy = 200", cs_code)

    def test_non_parallel_beam_terminates_in_middle_of_shear_wall(self):
        # Horizontal axis AX-002 at y=6000 crosses the MIDDLE of a vertical shear wall (x=6000, y=5600..6800)
        # whose bottom endpoint is 400mm below y=6000 and top endpoint is 800mm above y=6000.
        # Beams from columns at (0, 6000) and (10000, 6000) MUST land squarely at (6000, 6000) in the middle of the wall,
        # NOT bend down to the wall's endpoint (6000, 5600)!
        geom = {
            "doc_name": "mid_wall_beam_test.dxf",
            "axes": [
                {"id": "AX-001", "start": [0.0, 0.0], "end": [10000.0, 0.0]},
                {"id": "AX-002", "start": [0.0, 6000.0], "end": [10000.0, 6000.0]},
                {"id": "AX-003", "start": [0.0, 0.0], "end": [0.0, 6000.0]},
                {"id": "AX-004", "start": [10000.0, 0.0], "end": [10000.0, 6000.0]},
            ],
            "shear_wall_polylines": [
                _rect(-250, -250, 250, 250),         # column at (0, 0)
                _rect(-250, 5750, 250, 6250),        # column at (0, 6000)
                _rect(9750, -250, 10250, 250),       # column at (10000, 0)
                _rect(9750, 5750, 10250, 6250),      # column at (10000, 6000)
                _rect(5850, 5600, 6150, 6800),       # vertical Q300 wall at x=6000, y=5600..6800 (crosses y=6000 in its middle!)
                _rect(5850, 0, 6150, 2000),          # vertical Q300 wall at bottom x=6000
            ],
            "shear_wall_lines": [],
            "columns": [],
            "look_lines": [],
            "opening_regions": [],
            "stair_regions": [],
            "infill_wall_polylines": [],
            "infill_wall_lines": [],
            "door_window_segments": [],
            "room_texts": [],
        }
        lay = build_shear_floor_layout(geom, floor_prefix="2F")
        val = validate_shear_layout(lay, geom)
        self.assertTrue(val["passed"], msg=f"Mid-wall validation failed: {val}")
        # Must have straight horizontal beams landing directly on (6000, 6000) in the middle of the vertical wall
        mid_hits = [
            b for b in lay["main_beams"]
            if (b["start"] == [6000.0, 6000.0] or b["end"] == [6000.0, 6000.0])
            and abs(b["start"][1] - 6000.0) < 1.0 and abs(b["end"][1] - 6000.0) < 1.0
        ]
        self.assertEqual(len(mid_hits), 2, f"Expected 2 dead-straight beams into wall middle (6000,6000), got: {lay['main_beams']}")

    def test_aspect_ratio_lt4_column_rule_joint_merge_and_overlap_prevention(self):
        # 1. L/B < 4 -> Column; L/B >= 4 -> Shear wall
        geom_aspect = {
            "axes": [],
            "shear_wall_polylines": [
                _rect(0, 0, 300, 1000),      # L/B = 3.33 < 4.0 -> MUST be Column!
                _rect(2000, 0, 2200, 500),   # L/B = 2.50 < 4.0 -> MUST be Column!
                _rect(5000, 0, 5200, 800),   # L/B = 4.00 >= 4.0 -> MUST be Shear Wall!
                _rect(8000, 0, 8300, 1500),  # L/B = 5.00 >= 4.0 -> MUST be Shear Wall!
            ],
            "shear_wall_lines": [],
            "columns": [],
        }
        res = retrieve_shear_walls_and_columns(geom_aspect, floor_prefix="2F")
        self.assertEqual(len(res["columns"]), 2)
        self.assertEqual(len(res["shear_walls"]), 2)

        # 2. Joint review & merging: beam & wall endpoints within < 2*col_dim merged onto column joint
        #    while preserving exact element directions and aligning offsets
        cols = [{"id": "C001", "center": [0.0, 0.0], "actual_center": [0.0, 0.0], "width": 600.0, "height": 600.0, "ecc_x": 0.0, "ecc_y": 0.0, "snapped_axes": ["AX-1", "AX-2"]}]
        walls = [{"id": "2F-SW-001", "start": [0.0, 350.0], "end": [0.0, 4000.0], "thickness": 200, "length": 3650.0, "direction": [0.0, 1.0], "angle_deg": 90.0}]
        beam_groups = {
            "link_beams": [],
            "main_beams": [
                {"id": "2F-MB-001", "beam_type": "main_beam_body", "start": [450.0, 120.0], "end": [6000.0, 120.0], "span": 5550.0, "section": {"width": 250, "depth": 550, "label": "250x550"}},
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        jrev = review_and_merge_close_joints(cols, walls, beam_groups)
        self.assertEqual(jrev["merged_joints_count"], 2)
        self.assertEqual(walls[0]["start"], [0.0, 0.0])  # axial merge, stays vertical
        self.assertEqual(beam_groups["main_beams"][0]["start"], [0.0, 0.0])  # parallel track aligned to y=0
        self.assertEqual(beam_groups["main_beams"][0]["end"], [6000.0, 0.0])  # exact horizontal direction preserved!
        self.assertAlmostEqual(beam_groups["main_beams"][0]["beam_ecc"], 120.0, delta=0.5)

        # 3. Overlap prevention: beam parallel within <350mm of shear wall or higher-priority beam MUST be removed/trimmed
        sw_ov = [{"id": "2F-SW-001", "start": [0.0, 0.0], "end": [4000.0, 0.0], "thickness": 200}]
        bg_ov = {
            "link_beams": [],
            "main_beams": [
                {"id": "2F-MB-001", "beam_type": "main_beam_body", "start": [0.0, 6000.0], "end": [6000.0, 6000.0], "span": 6000.0, "section": {"width": 250, "depth": 550, "label": "250x550"}},
                {"id": "2F-MB-002", "beam_type": "main_beam_body", "start": [500.0, 5800.0], "end": [3500.0, 5800.0], "span": 3000.0, "section": {"width": 200, "depth": 450, "label": "200x450"}},  # 200mm parallel to MB-001!
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [
                {"id": "2F-SB-001", "beam_type": "secondary_beam", "start": [200.0, 150.0], "end": [3800.0, 150.0], "span": 3600.0, "section": {"width": 200, "depth": 400, "label": "200x400"}},  # 150mm parallel to SW-001!
            ],
        }
        cleaned, stats = prevent_overlapping_beams_and_walls(sw_ov, bg_ov)
        self.assertEqual(len(cleaned["secondary_beams"]), 0)
        self.assertEqual(len(cleaned["main_beams"]), 1)
        bw_h, bb_h = audit_beam_wall_overlaps(sw_ov, cleaned["main_beams"] + cleaned["secondary_beams"])
        self.assertEqual(len(bw_h), 0)
        self.assertEqual(len(bb_h), 0)

    def test_l_shape_t_shape_and_end_column_assembly_recognition(self):
        # 1) L-shape wall (6-vertex), 2) T-shape wall (8-vertex), 3) I-wall with fused 600x600 end-column (8-vertex)
        l_poly = {"layer": "0-S_WALL", "closed": True, "points": [[0, 0], [2000, 0], [2000, 200], [200, 200], [200, 2200], [0, 2200]]}
        t_poly = {
            "layer": "0-S_WALL",
            "closed": True,
            "points": [
                [5000, 0], [8000, 0], [8000, 200], [6600, 200],
                [6600, 1800], [6400, 1800], [6400, 200], [5000, 200],
            ],
        }
        endcol_poly = {
            "layer": "0-S_WALL",
            "closed": True,
            "points": [
                [11850, 600], [11700, 600], [11700, 0], [12300, 0],
                [12300, 600], [12150, 600], [12150, 4000], [11850, 4000],
            ],
        }
        res = retrieve_shear_walls_and_columns(
            {"axes": [], "shear_wall_polylines": [l_poly, t_poly, endcol_poly], "shear_wall_lines": [], "columns": []},
            floor_prefix="2F",
        )
        from shear_wall_extractor import snap_wall_ends_to_end_columns

        walls, cols = snap_wall_ends_to_end_columns(res["shear_walls"], res["columns"])
        assemblies = classify_shear_wall_assemblies(walls, cols)
        shapes = sorted(a["shape_type"] for a in assemblies)
        self.assertEqual(shapes, ["I", "L", "T"], f"Expected I, L, T assemblies, got: {assemblies}")
        i_asm = [a for a in assemblies if a["shape_type"] == "I"][0]
        self.assertTrue(i_asm["has_end_column"])
        self.assertEqual(len(i_asm["end_column_ids"]), 1)

    def test_e1_e2_loads_dedup_csv_and_nsmcp50_contract(self):
        import tempfile
        from build_nsmodel import STANDALONE_USINGS, generate_shear_nsmodel_csharp
        from joint_review import audit_column_node_unification, unify_column_nodes
        from load_assignment import assign_floor_loads, collinear_projection_overlap, export_beam_loads_csv, validate_floor_loads

        # E1: short thick stair/core limb (Q450x800) attached to a 200mm wall -> promoted to column, thin 200mm stub kept
        l_thick = {
            "layer": "0-S_WALL",
            "closed": True,
            "points": [[0, 0], [800, 0], [800, 450], [200, 450], [200, 3200], [0, 3200]],
        }
        res_e1 = retrieve_shear_walls_and_columns(
            {"axes": [], "shear_wall_polylines": [l_thick], "shear_wall_lines": [], "columns": []},
            floor_prefix="2F",
        )
        self.assertGreaterEqual(len(res_e1["columns"]), 1, "Short thick 800x450 limb must be promoted to column (E1)")
        self.assertEqual(len(res_e1["shear_walls"]), 1, "200mm vertical limb stays a shear wall")

        # E2: column node unification within <= 300mm
        cols_u = [{"id": "C001", "center": [5000.0, 5000.0], "width": 600.0, "height": 600.0}]
        bgs_u = {
            "link_beams": [],
            "main_beams": [
                {"id": "2F-MB-001", "start": [5120.0, 5090.0], "end": [10000.0, 5090.0], "span": 4880.0, "section": {"width": 250, "depth": 550, "label": "250x550"}}
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        u_res = unify_column_nodes(cols_u, [], bgs_u, node_tol=300.0)
        self.assertEqual(u_res["snapped_beam_ends"], 1)
        self.assertEqual(bgs_u["main_beams"][0]["start"], [5000.0, 5000.0])
        self.assertEqual(audit_column_node_unification(cols_u, [], bgs_u["main_beams"], node_tol=300.0), [])

        # E7: orthogonal crossing wall must have ZERO collinear overlap with beam (never misclassified via midpoint!)
        ov_cross, iv_cross = collinear_projection_overlap([5000.0, 0.0], [5000.0, 4000.0], [0.0, 2000.0], [10000.0, 2000.0])
        self.assertEqual(ov_cross, 0.0)
        self.assertIsNone(iv_cross)

        # E3 + E4 + E5: 3-way partition dedup, stair live=3.5, slab Dead/Live, CSV export, E10 NSMcp 5.0 C#
        slabs = [
            {"id": "SLAB-001", "polygon": [[0, 0], [4000, 0], [4000, 4000], [0, 4000]], "center": [2000, 2000], "interior_point": [2000, 2000], "area": 16e6, "thickness": 110, "room_is_hole": False, "is_stair": False},
            {"id": "SLAB-002", "polygon": [[4000, 0], [7000, 0], [7000, 4000], [4000, 4000]], "center": [5500, 2000], "interior_point": [5500, 2000], "area": 12e6, "thickness": 120, "room_is_hole": False, "is_stair": True},
            {"id": "SLAB-003", "polygon": [[7000, 0], [9000, 0], [9000, 2000], [7000, 2000]], "center": [8000, 1000], "interior_point": [8000, 1000], "area": 4e6, "thickness": 110, "room_is_hole": True, "is_stair": False},
        ]
        beams = [
            {"id": "2F-MB-001", "start": [0.0, 0.0], "end": [4000.0, 0.0], "span": 4000.0, "section": {"width": 250, "depth": 500, "label": "250x500"}},
        ]
        infill = [
            {"id": "WALL-001", "start": [0.0, 100.0], "end": [4000.0, 100.0]},        # 100% covered by MB-001 -> replaced
            {"id": "WALL-002", "start": [2000.0, 500.0], "end": [2000.0, 3500.0]},   # 0% covered -> equiv slab dead on SLAB-001
        ]
        lres = assign_floor_loads(slabs, beams, infill, story_height_mm=4500.0)
        self.assertEqual(len(lres["replaced_infill_walls"]), 1)
        self.assertEqual(len(lres["active_infill_walls"]), 1)
        self.assertAlmostEqual(beams[0]["partition_load_kn_m"], 2.2 * 4.0, delta=0.05)  # 4.5 - 0.5 = 4.0m
        self.assertGreater(slabs[0]["dead"], 4.65)  # base 4.65 + WALL-002 equiv load
        self.assertEqual(slabs[0]["live"], 2.0)
        self.assertEqual(slabs[1]["live"], 3.5)     # stair live = 3.5 (E4)
        self.assertEqual(slabs[2]["dead"], 0.0)     # hole = 0
        vload = validate_floor_loads(slabs)
        self.assertTrue(vload["loads_passed"])

        with tempfile.TemporaryDirectory() as td:
            csv_p = export_beam_loads_csv(lres["partition_loads"], Path(td) / "beam_loads.csv")
            txt = csv_p.read_text(encoding="utf-8-sig")
            self.assertIn("wall_id,beam_id,overlap_mm,q_kN_per_m,total_kN", txt)
            self.assertIn("2F-MB-001", txt)

        # E10: NSMcp 5.0 C# includes using NSFramework.NSModel; and Dead/Live on NSSlabDetails
        self.assertIn("using NSFramework.NSModel;", STANDALONE_USINGS)
        cs_code, _ = generate_shear_nsmodel_csharp(
            {"base_elevation_mm": 0.0, "floors": [{"floor_name": "2F", "std_flr": "2F", "height": 4500, "shear_walls": [], "columns": [], "beams": beams, "slabs": slabs}]}
        )
        self.assertIn("Dead = ", cs_code)
        self.assertIn("Live = 3.5", cs_code)
        self.assertIn("RoomIsHole = true", cs_code)

    def test_slab_area_coverage_detects_and_repairs_disconnected_joints(self):
        from joint_review import close_disconnected_slab_loops, evaluate_slab_area_coverage
        from slab_topology import build_slab_topology

        # Two-bay frame where right bay has a 120mm corner gap AND a 90mm T-junction gap -> right bay fails to close!
        beam_groups = {
            "link_beams": [],
            "main_beams": [
                {"id": "MB-1", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [6000.0, 0.0], "span": 6000.0},
                {"id": "MB-2", "beam_type": "main_beam_body", "start": [6000.0, 0.0], "end": [6000.0, 6000.0], "span": 6000.0},
                {"id": "MB-3", "beam_type": "main_beam_body", "start": [6000.0, 6000.0], "end": [0.0, 6000.0], "span": 6000.0},
                {"id": "MB-4", "beam_type": "main_beam_body", "start": [0.0, 6000.0], "end": [0.0, 0.0], "span": 6000.0},
                # Right bay (6000..12000) has TWO disconnected gaps: 90mm at [6090, 0] and 120mm at [11880, 6000]
                {"id": "MB-5", "beam_type": "main_beam_body", "start": [6090.0, 0.0], "end": [12000.0, 0.0], "span": 5910.0},
                {"id": "MB-6", "beam_type": "main_beam_body", "start": [12000.0, 0.0], "end": [12000.0, 5880.0], "span": 5880.0},
                {"id": "MB-7", "beam_type": "main_beam_body", "start": [6000.0, 6000.0], "end": [11880.0, 6000.0], "span": 5880.0},
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        topo_before = build_slab_topology(beam_groups["main_beams"])
        cov_before = evaluate_slab_area_coverage(topo_before["slabs"], [], beam_groups["main_beams"])
        self.assertFalse(cov_before["slab_coverage_passed"], "Open right bay (50% coverage) must FAIL coverage gate before repair")
        self.assertLess(cov_before["slab_area_coverage_ratio"], 0.60)
        self.assertGreaterEqual(cov_before["remaining_disconnected_joints_count"], 2)

        rep = close_disconnected_slab_loops([], [], beam_groups, gap_tol=350.0)
        self.assertGreaterEqual(rep["repairs_count"], 2)
        topo_after = build_slab_topology(beam_groups["main_beams"])
        cov_after = evaluate_slab_area_coverage(topo_after["slabs"], [], beam_groups["main_beams"])
        self.assertTrue(cov_after["slab_coverage_passed"])
        self.assertAlmostEqual(cov_after["slab_area_m2"], 72.0, delta=0.5)
        self.assertEqual(cov_after["remaining_disconnected_joints_count"], 0)

    def test_roof_reviews_lower_walls_or_uses_cross_single_double_options(self):
        # Case A: Roof has NO walls above roof level, while lower_layout has a structural shear wall + infill wall below
        axes = [
            {"id": "AX-1", "start": [0.0, 0.0], "end": [9000.0, 0.0]},
            {"id": "AX-2", "start": [0.0, 7200.0], "end": [9000.0, 7200.0]},
            {"id": "AX-3", "start": [0.0, 0.0], "end": [0.0, 7200.0]},
            {"id": "AX-4", "start": [9000.0, 0.0], "end": [9000.0, 7200.0]},
        ]
        cols = [
            {"id": "C001", "center": [0.0, 0.0], "actual_center": [0.0, 0.0], "width": 500.0, "height": 500.0},
            {"id": "C002", "center": [9000.0, 0.0], "actual_center": [9000.0, 0.0], "width": 500.0, "height": 500.0},
            {"id": "C003", "center": [0.0, 7200.0], "actual_center": [0.0, 7200.0], "width": 500.0, "height": 500.0},
            {"id": "C004", "center": [9000.0, 7200.0], "actual_center": [9000.0, 7200.0], "width": 500.0, "height": 500.0},
        ]
        lower_layout = {
            "axes": axes,
            "shear_walls": [
                {"id": "1F-SW-001", "start": [3000.0, 0.0], "end": [3000.0, 7200.0], "thickness": 250, "direction": [0.0, 1.0], "length": 7200.0}
            ],
            "infill_wall_centerlines": [
                {"id": "WALL-001", "start": [6000.0, 0.0], "end": [6000.0, 7200.0], "thickness": 200.0, "direction": [0.0, 1.0], "length": 7200.0}
            ],
            "replaced_infill_wall_centerlines": [],
        }
        roof_geom = {
            "axes": axes,
            "shear_wall_polylines": [],
            "shear_wall_lines": [],
            "columns": cols,
            "look_lines": [],
            "opening_regions": [],
            "stair_regions": [],
            "infill_wall_lines": [],
            "door_window_segments": [],
            "room_texts": [],
        }
        roof_layout = build_shear_floor_layout(
            roof_geom,
            floor_prefix="RF",
            lower_layout=lower_layout,
            is_top_floor=True,
            slab_beam_config={"mode": "auto"},
        )
        main_srcs = [b.get("generation_source") for b in roof_layout["main_beams"]]
        sec_srcs = [b.get("generation_source") for b in roof_layout["secondary_beams"]]
        self.assertIn("roof_beam_above_lower_shear_wall", main_srcs, "Roof must place a main beam above the lower structural wall")
        self.assertIn("roof_wall_below_reference", sec_srcs, "Roof must place a secondary beam aligned above the lower partition wall")
        # Lower walls stand underneath the roof -> must NOT add partition dead load onto the roof slabs!
        for sl in roof_layout["slabs"]:
            self.assertEqual(sl.get("partition_equiv_kpa", 0.0), 0.0)
        val_a = validate_shear_layout(roof_layout, roof_geom)
        self.assertTrue(val_a["passed"], f"Roof validation failed: {val_a}")

        # Case B: Roof has NO reference walls at all -> verify 十字梁 / 单次梁 / 双次梁 options
        for mode_label, expected_count in [("十字梁", 2), ("单次梁", 1), ("双次梁", 2)]:
            open_roof = build_shear_floor_layout(
                roof_geom,
                floor_prefix="RF",
                lower_layout=None,
                is_top_floor=True,
                slab_beam_config={"mode": mode_label, "trigger_span_mm": 5400.0},
            )
            self.assertEqual(
                len(open_roof["secondary_beams"]),
                expected_count,
                f"Roof open-slab mode '{mode_label}' expected {expected_count} beams, got {open_roof['secondary_beams']}",
            )
            self.assertTrue(validate_shear_layout(open_roof, roof_geom)["passed"])

    def test_structural_section_harmonization_and_engineering_audit(self):
        from joint_review import harmonize_structural_sections, run_engineering_design_audit

        slabs = [
            {"id": "SLAB-001", "polygon": [[0, 0], [4500, 0], [4500, 4500], [0, 4500]], "area": 20.25e6, "short_span": 4500.0, "thickness": 110, "room_is_hole": False, "dead": 5.5, "live": 2.0}
        ]
        beam_groups = {
            "link_beams": [],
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
        harm = harmonize_structural_sections(slabs, beam_groups, is_roof=True)
        self.assertEqual(harm["bumped_primary_beams"], 1)
        self.assertGreaterEqual(beam_groups["main_beams"][0]["section"]["depth"], 550)  # >= SB depth (500) + 50
        self.assertEqual(harm["bumped_cantilever_beams"], 1)
        self.assertGreaterEqual(beam_groups["cantilever_beams"][0]["section"]["depth"], 500)  # >= 3000/6
        self.assertEqual(harm["bumped_slabs"], 1)
        self.assertGreaterEqual(slabs[0]["thickness"], 130)  # >= ceil10(4500/35)

        all_b = beam_groups["main_beams"] + beam_groups["cantilever_beams"] + beam_groups["secondary_beams"]
        audit = run_engineering_design_audit(slabs, [], [], all_b, {"beam_load_total_kn": 50.0}, is_roof=True)
        self.assertEqual(audit["secondary_deeper_than_primary_count"], 0)
        self.assertTrue(audit["min_roof_thickness_ok"])
        self.assertGreater(audit["total_floor_gravity_kn"], 0.0)

    def test_hard_rule_axis_parallel_within_5_deg(self):
        from joint_review import audit_axis_parallel_alignment, enforce_axis_parallel_alignment

        axes = [
            {"id": "AX-H", "start": [0.0, 0.0], "end": [10000.0, 0.0]},
            {"id": "AX-V", "start": [0.0, 0.0], "end": [0.0, 10000.0]},
        ]
        # Wall tilted 2.5 deg (<5), main beam tilted 3.8 deg (<5), intentional diagonal beam at 15 deg (>=5)
        walls = [
            {"id": "SW-1", "start": [0.0, 0.0], "end": [174.5, 4000.0], "thickness": 200},  # ~2.5 deg off vertical
        ]
        beam_groups = {
            "link_beams": [],
            "main_beams": [
                {"id": "MB-1", "beam_type": "main_beam_body", "start": [0.0, 0.0], "end": [6000.0, 398.0], "span": 6013.2},  # ~3.8 deg off horizontal
                {"id": "MB-DIAG", "beam_type": "main_beam_body", "start": [0.0, 4000.0], "end": [5000.0, 5340.0], "span": 5176.0},  # ~15 deg intentional diagonal
            ],
            "validation_beams": [],
            "cantilever_beams": [],
            "edge_beams": [],
            "secondary_beams": [],
        }
        before = audit_axis_parallel_alignment(walls, beam_groups["main_beams"], axes)
        self.assertEqual(len(before), 2, f"Expected SW-1 and MB-1 to fail <5 deg audit before repair, got {before}")

        rep = enforce_axis_parallel_alignment(walls, beam_groups, axes, max_angle_deg=5.0)
        self.assertEqual(rep["aligned_count"], 2)
        after = audit_axis_parallel_alignment(walls, beam_groups["main_beams"], axes)
        self.assertEqual(after, [], f"Expected 0 violations after alignment, got {after}")
        # Verify SW-1 is now strictly vertical and MB-1 strictly horizontal, while MB-DIAG stays 15 deg
        self.assertAlmostEqual(walls[0]["start"][0], walls[0]["end"][0], delta=0.1)
        self.assertAlmostEqual(beam_groups["main_beams"][0]["start"][1], beam_groups["main_beams"][0]["end"][1], delta=0.1)
        self.assertAlmostEqual(beam_groups["main_beams"][1]["end"][1], 5340.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
