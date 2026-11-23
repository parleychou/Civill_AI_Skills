# Configuration Schema Reference

Every field in `config.example.json` is optional; omitted keys fall back to `DEFAULTS` in `scripts/lib_config.py`.

| Field | Default | Description |
|---|---|---|
| `drawing.name_contains` | `""` | Substring required in the active AutoCAD drawing filename; empty skips check. Fails fast on mismatch to prevent reading the wrong DWG. |
| `drawing.must_be_active` | `true` | Documentation flag; scripts always inspect the active AutoCAD document. |
| `blocks.beams` | auto | Block name containing beam lines, matched by block path suffix (e.g., `2#-5F-LB` matches `MODEL/2#-5F-LB`). |
| `blocks.columns` | auto | Block name containing column polylines. |
| `layers.beam_lines` | `["S-BEAM-I"]` | Beam edge layer keywords (case-insensitive substring OR match). |
| `layers.beam_text` | `["S-BEAM-TEXT"]` | Beam flat-method label layer keywords. |
| `layers.slab_text` | `["S-SLAB-TEXT"]` | Slab mark/thickness text layer keywords. |
| `layers.column_poly` | `["S-COLS"]` | Column polygon layer keywords; layer `0` polylines inside the column block are also collected. |
| `storey.height` | `4200` | Storey height (`mm`); columns span `0 -> height`, beams/slabs sit at `height`. |
| `storey.top_elevation` | `4200` | Recorded in `model_meta.json` for aligning with multi-storey models. |
| `storey.origin` | `null` | `[x, y]` or `null` (auto-computed from geometry min corner floored to `1000 mm`). |
| `model.default_slab_thickness` | `120` | Default slab thickness (`mm`). |
| `model.slab_thickness_table` | `{}` | Mark-to-thickness map, e.g., `{"LB1":120,"LB3":150}`; also augmented from drawing `"mark + number"` notes. |
| `tolerances.pair_width_min/max` | `150/800` | Valid double-line beam width range (`mm`); pairs outside are ignored. |
| `tolerances.pair_overlap` | `0.45` | Minimum longitudinal overlap ratio for pairing parallel beam lines. |
| `tolerances.width_consistency` | `60` | Max difference (`mm`) between in-situ label width and drawn beam width—**key guard against mis-assignment**. |
| `tolerances.orig_section_perp` | `950` | Max perpendicular distance (`mm`) from an in-situ label to beam centerline. |
| `tolerances.column_snap_perp` | `300` | Max perpendicular distance (`mm`) from column center to beam line when snapping beam ends. |
| `tolerances.column_snap_endpoint` | `1200` | Max distance (`mm`) from beam endpoint to column center for snapping. |
| `tolerances.beam_extend_perp` | `1200` | Max perpendicular gap (`mm`) when extending a secondary beam onto a girder face (gaps commonly reach `500–900 mm`). |
| `tolerances.beam_extend_max` | `1500` | Max endpoint extension travel (`mm`). |
| `tolerances.endpoint_merge` | `300` | Endpoint clustering radius (`mm`) prior to planar face tracing. |
| `tolerances.node_tol` | `60` | Node snap tolerance (`mm`) during closed-face tracing. |
| `tolerances.min_slab_area_m2` | `1.5` | Closed faces smaller than this area (`m^2`) are discarded as noise (shafts, notches). |
| `tolerances.match_perp` | `700` | Max perpendicular distance (`mm`) during section audit; widen if an inclined wing has large offset. |
| `output_dir` | `"build"` | Output folder; relative paths resolve from the config file directory. |
