# Shear-Wall Configuration Schema and CAD Layers

## `shear_layout_config.json` Schema

Generate a starter file with `scripts/inspect_project.py --project-dir "<dir>" --dxf "<file.dxf>" --init-config shear_layout_config.json`, then verify layer mappings and floor parameters:

```json
{
  "project_name": "剪力墙结构",
  "structural_system": "shear_wall",
  "project_dir": ".",
  "dwg_dir": ".",
  "output_dir": "outputs",
  "base_elevation_mm": 0.0,
  "default_height_mm": 3000,
  "layers": {
    "axis": ["0-AD-AXIS-AXIS", "AD-AXIS-AXIS", "通-轴网-轴线"],
    "shear_wall": ["0-S_WALL", "S_WALL", "AI-剪力墙"],
    "column": ["S_COLU", "AI-柱"],
    "look_lines": ["FrameLine_Room", "AE-ELEV-4", "建-看线-平剖面", "建-看线1"],
    "roof_look_lines": ["建-看线3", "AE-ROOF-RIDG"],
    "opening": ["AE-HOLE", "S_HOLE", "W-HOLE", "电井留洞", "建-看线-楼板开洞"],
    "stair": ["0-AE-STAR-LT", "楼梯间轮廓线"],
    "infill_wall": ["0-AE-WALL", "AE-WALL", "建-结构-砌体"],
    "door_window": ["0-AE-DOOR-INSD", "0-AE-WIND", "建-饰材-平面门窗"],
    "room_text": ["0-AD-NAME-ROOM", "AD-NAME-ROOM"]
  },
  "shear_wall_params": {
    "min_thickness_mm": 120.0,
    "max_thickness_mm": 450.0,
    "min_wall_length_mm": 350.0,
    "junction_extend_tol_mm": 260.0,
    "column_min_dim_mm": 150.0,
    "column_max_aspect_ratio": 4.0,
    "column_max_dim_mm": 2000.0,
    "promote_short_thick_limb_as_column": true,
    "short_thick_limb_max_len_mm": 1000.0,
    "short_thick_limb_min_thk_mm": 400.0,
    "short_thick_limb_max_ratio": 2.0,
    "joint_merge_col_factor": 2.0,
    "joint_merge_max_mm": 1200.0,
    "column_node_unify_tol_mm": 300.0,
    "loop_closure_gap_tol_mm": 350.0,
    "loop_closure_recovery_gap_tol_mm": 600.0,
    "min_slab_area_coverage_ratio": 0.85,
    "min_frame_loop_closure_ratio": 0.80,
    "axis_parallel_hard_tol_deg": 5.0,
    "min_beam_wall_clearance_mm": 350.0,
    "min_beam_beam_clearance_mm": 350.0,
    "link_beam_min_span_mm": 400.0,
    "link_beam_max_span_mm": 3800.0,
    "main_beam_min_span_mm": 800.0,
    "main_beam_max_span_mm": 9000.0,
    "cantilever_min_span_mm": 700.0,
    "cantilever_max_span_mm": 3500.0,
    "prune_unclosed_cantilevers": true,
    "opening_min_area_mm2": 180000.0,
    "stair_cluster_gap_mm": 700.0
  },
  "slab_beam_layout": {
    "mode": "auto",
    "direction": "short_span",
    "trigger_span_mm": 5400.0,
    "target_slab_span_mm": 3900.0,
    "min_beam_length_mm": 1500.0,
    "min_beam_spacing_mm": 900.0,
    "hole_skip_coverage": 0.85,
    "stair_skip_coverage": 0.85,
    "apply_to_roof": true
  },
  "loads": {
    "concrete_unit_weight_kn_m3": 25.0,
    "finish_kpa": 1.5,
    "roof_finish_kpa": 2.5,
    "ceiling_kpa": 0.4,
    "partition_unit_kpa": 2.2,
    "default_live_kpa": 2.0,
    "balcony_live_kpa": 2.5,
    "partition_beam_max_ratio": 0.90,
    "beam_wall_lateral_tol_mm": 300.0,
    "beam_wall_angle_tol_deg": 12.0,
    "allow_beam_replacing_wall": true,
    "multi_wall_on_beam_mode": "max"
  },
  "floors": [
    {"name": "4F", "dwg": "18#楼平面图-报审_t8.dwg", "height": 3000, "std_flr": "STD2", "is_roof": false, "region_bbox": [278000, 637000, 322000, 660000]}
  ],
  "targets": ["4F"]
}
```

## Auto-Generated Output Layers (`*_auto`)

Source architectural layers are never modified; all output is written strictly to `*_auto` layers:

| Layer | ACI Color | Content |
|---|---|---|
| `project_boundary_auto` | 3 | Offset convex hull boundary |
| `grid_axis_auto` / `grid_axis_id_auto` | 5 | Normalized grid axes & IDs |
| `shear_wall_outline_auto` | 1 | Retrieved RC shear-wall contours |
| `shear_wall_centerline_auto` / `shear_wall_id_auto` | 1 / 2 | Shear-wall FE centerlines (width = wall thickness) & `SW-###(Q200)` |
| `column_outline_auto` / `column_mark_auto` / `column_id_auto` | 1 / 1 / 2 | Retrieved RC columns |
| `link_beam_line_auto` / `link_beam_id_auto` | 6 | Coupling/link beams (`LL-###`) |
| `main_beam_line_auto` / `main_beam_id_auto` | 1 / 4 | Main beams (`MB-###`) |
| `main_beam_validation_auto` / `main_beam_validation_id_auto` | 6 | Validation repair beams (`MBV-###`) |
| `cantilever_beam_line_auto` / `cantilever_beam_id_auto` | 3 | Cantilever beams (`CB-###`) |
| `edge_beam_line_auto` / `edge_beam_id_auto` | 4 | Perimeter edge beams (`EB-###`) |
| `secondary_beam_line_auto` / `secondary_beam_id_auto` | 30 | Recursive sub-beams (`SB-###`: hole/stair trimmers, wall sub-beams, open-slab beams) |
| `beam_name_auto` | 2 | Beam section labels (`bxh`) |
| `infill_wall_centerline_auto` / `infill_wall_id_auto` | 8 | Non-structural infill wall centerlines |
| `slab_outline_auto` / `slab_id_auto` / `slab_thickness_auto` | 141 / 141 / 2 | Closed slabs, `SLAB-###` / `(HOLE)` / `(STAIR)`, thickness (`h=…`) |
