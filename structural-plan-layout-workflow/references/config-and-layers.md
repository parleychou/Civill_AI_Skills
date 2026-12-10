# Project Configuration, Slab Beam Patterns, and CAD Layers

## `layout_config.json` Schema

Place one `layout_config.json` inside each project folder (for example `框架结构/layout_config.json`). Generate a starter file with `scripts/inspect_project.py --project-dir "<dir>" --inspect-cad --init-config layout_config.json`, then confirm and edit the fields below.

```json
{
  "project_name": "框架结构",
  "structural_system": "frame",
  "project_dir": ".",
  "dwg_dir": ".",
  "output_dir": "outputs",
  "base_elevation_mm": -50.0,
  "default_height_mm": 3000,
  "layers": {
    "axis": ["AXIS", "通-轴网-轴线"],
    "column": ["COL", "建-结构-钢砼"],
    "look_lines": ["建-看线-平剖面", "建-看线1", "建-看线-楼板开洞"],
    "roof_look_lines": ["建-看线3"],
    "opening": ["建-看线-楼板开洞"],
    "stair": ["楼梯间轮廓线"],
    "wall": ["建-结构-气体", "建-结构-砌体"],
    "door_window": ["建-饰材-平面门窗"]
  },
  "slab_beam_layout": {
    "mode": "auto",
    "direction": "short_span",
    "trigger_span_mm": 6000,
    "target_slab_span_mm": 4000,
    "min_beam_length_mm": 2000,
    "min_beam_spacing_mm": 1000,
    "aspect_ratio_one_way": 1.5,
    "double_count": 2,
    "grid_counts": [2, 2],
    "apply_to_roof": true
  },
  "floors": [
    {"name": "1F", "dwg": "1F.dwg", "height": 4500, "std_flr": "1F", "is_roof": false},
    {"name": "2F", "dwg": "2F.dwg", "height": 4200, "std_flr": "2F", "is_roof": false, "region_bbox": null},
    {"name": "3F", "dwg": "3F.dwg", "height": 3300, "std_flr": "3F", "is_roof": false},
    {"name": "4F", "dwg": "3F.dwg", "height": 3300, "std_flr": "3F", "is_roof": false},
    {"name": "5F", "dwg": "5F.dwg", "height": 3350, "std_flr": "5F", "is_roof": false},
    {"name": "R1F", "dwg": "R1F.dwg", "height": 2850, "std_flr": "R1F", "is_roof": true}
  ],
  "targets": ["1F", "2F", "3F", "5F", "R1F"]
}
```

> **Tip for combined multi-floor sheets:** Set `"region_bbox": [xmin, ymin, xmax, ymax]` on a floor entry (or pass `--region-bbox xmin,ymin,xmax,ymax` on CLI) to extract only that floor's frame from a multi-floor DWG/DXF. XREF layer prefixes (`$0$` and `|`) are stripped automatically.

### `slab_beam_layout` Options

Controls open-slab secondary-beam placement after wall-aligned secondary beams have been placed:

| Field | Values | Meaning |
|---|---|---|
| `mode` | `auto` / `one_way` (`单向次梁`) / `double` (`双梁`) / `one_way_multi` (`单向多次梁`) / `cross` (`十字梁`) / `grid` (`井字梁`) / `none` (`无`) | Slab secondary-beam pattern. `auto` chooses based on span & aspect ratio. |
| `direction` | `short_span` (default) / `long_span` / `x` / `y` | Span direction of one-way / double / multi beams (`short_span` places shorter beams across the longer bay). |
| `trigger_span_mm` | number (default `6000`) | Minimum slab span in mm that triggers open-slab secondary beams. |
| `target_slab_span_mm` | number (default `4000`) | Target maximum sub-slab span in mm for `auto` and `one_way_multi` modes. |
| `min_beam_length_mm` | number (default `2000`) | Minimum allowed secondary beam length in mm. |
| `min_beam_spacing_mm` | number (default `1000`) | Minimum clearance in mm from parallel primary beams. |
| `double_count` | int (default `2`) | Number of parallel beams in `double` (`双梁`) mode. |
| `grid_counts` | `[nx, ny]` or `"2x2"` | Orthogonal beam counts in `grid` (`井字梁`) mode (`nx` along short span, `ny` along long span). |
| `apply_to_roof` | bool (default `true`) | Also apply this pattern as roof fallback when lower floor has no secondary beams in a roof slab. |

CLI override examples on `run_layout.py`:
- `--slab-beam-mode one_way --slab-beam-direction short_span` (单向次梁)
- `--slab-beam-mode double` (双梁 — 2 parallel beams at 1/3 and 2/3)
- `--slab-beam-mode cross` (十字梁)
- `--slab-beam-mode grid --slab-grid 2x2` (井字梁)
- `--slab-beam-mode auto --slab-trigger-span 5000 --slab-target-span 3600` (自适应)

## Input Layer Confirmation Checklist

| Config Key | Structural Meaning | Legacy Default Example | Required |
|---|---|---|---|
| `axis` | Structural grid axes | `通-轴网-轴线` | Yes |
| `column` | Concrete column outlines (lines or closed polylines) | `建-结构-钢砼` | Yes |
| `look_lines` | Architectural floor outline / slab edge lines | `建-看线-平剖面`, `建-看线1` | Yes |
| `opening` | Slab opening boundary lines/polylines | `建-看线-楼板开洞` | Yes |
| `stair` | Stairwell outline regions | `楼梯间轮廓线` | Yes |
| `wall` | Partition / infill wall outlines (for secondary beams) | `建-结构-气体`, `建-结构-砌体` | Yes |
| `door_window` | Door/window openings cutting walls | `建-饰材-平面门窗` | Recommended |
| `roof_look_lines` | Roof plan scope boundary (only if roof uses a separate layer) | `建-看线3` | Only on roof |

## Auto-Generated Output Layers

`run_layout.py` writes only to `*_auto` layers and never edits source architectural layers:

| Layer Name | Content | Read by `--source drawn` |
|---|---|---|
| `project_boundary_auto` | Offset axis boundary polygon | No |
| `grid_axis_auto` / `grid_axis_id_auto` | Normalized axes & IDs | Yes (`grid_axis_auto`) |
| `column_outline_auto` / `column_mark_auto` / `column_id_auto` | Columns (incl. inherited), marks, IDs | Yes (`column_outline_auto`) |
| `main_beam_line_auto` / `main_beam_id_auto` | Main beams & IDs | Yes (`main_beam_line_auto`) |
| `main_beam_validation_auto` / `main_beam_validation_id_auto` / `beam_validation_name_auto` | Axis-validation repair beams | Yes (`main_beam_validation_auto`) |
| `cantilever_beam_line_auto` / `cantilever_beam_id_auto` | Cantilever beams & IDs | Yes (`cantilever_beam_line_auto`) |
| `edge_beam_line_auto` / `edge_beam_id_auto` | Edge beams & IDs | Yes (`edge_beam_line_auto`) |
| `secondary_beam_line_auto` / `secondary_beam_id_auto` | Secondary beams & IDs | Yes (`secondary_beam_line_auto`) |
| `beam_name_auto` | Beam section labels (`bxh`) | No |
| `wall_centerline_auto` / `wall_id_auto` | Filtered wall centerlines & IDs | No |
| `slab_outline_auto` / `slab_id_auto` / `slab_thickness_auto` | Closed slabs, IDs, thickness (`h=…`) | Yes (`slab_outline_auto`) |
