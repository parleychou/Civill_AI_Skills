---
name: sketchup
version: 1.0.4
display_name: SketchUp
display_name_en: SketchUp
description: Controls Trimble SketchUp via a Python-Ruby bridge for 3D architectural massing, column grids, walls, openings, slabs, roofs, curtain walls, interior layouts, scenes, section cuts, and daylight shadows, backed by an offline progressive SketchUp Ruby API query engine and 18 complete modeling patterns.
description_zh: Controls Trimble SketchUp via a Python-Ruby bridge for 3D architectural massing, column grids, walls, openings, slabs, roofs, curtain walls, interior layouts, scenes, section cuts, and daylight shadows, backed by an offline progressive SketchUp Ruby API query engine and 18 complete modeling patterns.
description_en: Controls Trimble SketchUp via a Python-Ruby bridge for 3D architectural massing, column grids, walls, openings, slabs, roofs, curtain walls, interior layouts, scenes, section cuts, and daylight shadows, backed by an offline progressive SketchUp Ruby API query engine and 18 complete modeling patterns.
license: Apache-2.0
---

# SketchUp 3D Modeling & Automation Guide

Connect to SketchUp from Python and send **SketchUp Ruby API** scripts to execute inside the live SketchUp host. Standard workflow: Connect (Section 1) -> Lookup Docs (Section 2) -> Execute Safely (Sections 3 & 4) -> Architectural Modeling & Delivery (Sections 5–7).

Reference assets and scripts:
- `references/common_examples.md`: Complete runnable examples for column grids, walls/openings, windows/doors, slabs, roofs, curtain walls, massing, multistory frames, tags/materials, scenes, section planes, shadows, rendering, CAD import, and saving.
- `references/interior_layout.md`: Furniture orientation, residential clearance dimensions, component detailing, and pre-delivery QA checks.
- `scripts/query_ruby_api.py`: Progressive offline lookup for SketchUp Ruby API classes, methods, parameters, rendering/shadow setting keys, and minimum supported versions.
- `scripts/verify_checklist.py`: Pre-execution checklist verifying the 18 silent-failure prevention rules (`python scripts/verify_checklist.py`).

## 1. Connecting to SketchUp

Always bind each session to its target `.skp` model path so the user can reopen and reuse the saved model:

```python
import os
from sketchup_bridge import get_sketchup

su = get_sketchup(os.path.join(os.getcwd(), "office_massing.skp"))
print(su)   # <SketchUp 26.0.429 pid=... file=...> (26 = SketchUp 2026)
```

| User Request | Python Call | Behavior |
|---|---|---|
| Open / edit specific `.skp` file | `get_sketchup(file_path)` | Attaches if already open in SketchUp, otherwise launches SketchUp with that file |
| Create a new model | `get_sketchup(os.path.join(os.getcwd(), "name.skp"))` | Creates from user template and opens it in SketchUp |
| Operate on "current model" without path | `get_sketchup()` | Attaches if a single instance is open; prompts on multiple; creates `sketchup_model.skp` if none |

Key connection rules:
- Connect **once** at the start of the session; reuse `su` across subsequent turns. Re-connect if SketchUp was closed.
- Starting a fresh SketchUp process can take 15 seconds to ~2 minutes; let `get_sketchup` finish waiting cleanly.
- New template files often contain a default scale figure component (e.g., `Sree`). Unless the user wants it retained, clear before modeling: `model.entities.erase_entities(model.entities.to_a)`, then `model.definitions.purge_unused` followed by `model.materials.purge_unused` (definitions must purge before materials can purge).
- First connection auto-installs the bridge extension; if SketchUp was already running prior to installation, ask the user to restart SketchUp once.
- Handle connection exceptions explicitly by reporting actionable guidance rather than force-killing user windows:
  - `SketchUpSelectionRequiredError`: Multiple SketchUp windows open—list candidates and ask the user which file to target (or save an unsaved document first).
  - `SketchUpUnavailableError`: Relay exact diagnostic (`starting`, `welcome screen`, `extension not loaded`) and wait for user readiness.

## 2. Progressive Ruby API Documentation Lookup

**Always verify classes, methods, parameter types, and setting keys before writing Ruby code.** Incorrect Ruby API calls frequently fail silently or corrupt model topology without raising exceptions.

All commands run via `scripts/query_ruby_api.py`:

```bash
python scripts/query_ruby_api.py catalog
```

### Step 1: Categories

| Category | Scope | Key Classes |
|---|---|---|
| `model` | Active model, open/save, import/export, undo, selection, options | `Sketchup`, `Model`, `Selection` |
| `entities` | Geometry creation: faces, edges, curves, guides, text, section planes | `Entities`, `Face`, `Edge`, `SectionPlane` |
| `components` | Groups, definitions, instances, attribute dictionaries | `Group`, `ComponentDefinition`, `ComponentInstance`, `AttributeDictionary` |
| `materials` | Materials, textures, colors, tags (`Layer`/`Layers`), line styles | `Material`, `Materials`, `Color`, `Layer`, `Layers` |
| `view` | Active view, screenshots, cameras, scenes (`Page`/`Pages`) | `View`, `Camera`, `Page`, `Pages` |
| `display` | Edge/face rendering, shadows/sun, visual styles | `RenderingOptions`, `ShadowInfo`, `Styles` |
| `geom` | Points, vectors, 3D transformations, bounding boxes, intersections | `Geom::Point3d`, `Geom::Vector3d`, `Geom::Transformation`, `Geom::BoundingBox` |
| `core` | Unit helpers (`Length`), arrays as points/vectors, global `ORIGIN` constants | `Numeric`, `Length`, `Array`, `TopLevel` |
| `guides` | Exporter/importer options and bulk geometry generation | `exporter_options`, `importer_options`, `generating_geometry` |

(`ui`, `observers`, `system`, and `layout` are excluded from core architectural modeling priority.)

### Step 2: List Classes in a Category

```bash
python scripts/query_ruby_api.py catalog components
python scripts/query_ruby_api.py catalog display
```

### Step 3: Inspect Class Overview, Keys & Methods

```bash
python scripts/query_ruby_api.py class Face
python scripts/query_ruby_api.py class Geom::Transformation
python scripts/query_ruby_api.py class RenderingOptions ShadowInfo
```

`RenderingOptions` and `ShadowInfo` include verified key-value notes detailing every display/shadow key and cross-key interactions.

### Step 4: Inspect Full Method Signatures & Options

```bash
python scripts/query_ruby_api.py method Face#pushpull
python scripts/query_ruby_api.py method Entities#add_group Entities#add_instance DefinitionList#remove
python scripts/query_ruby_api.py method Sketchup.active_model
python scripts/query_ruby_api.py guide exporter_options
```

### Fallback Keyword Search & Minimum Version Check

```bash
python scripts/query_ruby_api.py search section plane
python scripts/query_ruby_api.py search edge display
```

Always confirm minimum API version against the connected SketchUp version (`26` = 2026), or query live methods inside the session:
`su.run("Sketchup::Camera.instance_methods(false).sort", operation=None)`

## 3. Executing Ruby via `su.run`

```python
result = su.run("""
model = Sketchup.active_model
grid = model.entities.add_group
grid.name = "Column_Grid"
xs.product(ys).each { |x, y| ... }
{ id: grid.persistent_id, count: grid.entities.length }
""", vars={"xs": [0, 8400, 16800], "ys": [0, 6600]}, operation="Create Column Grid")
```

- **Return Value**: Evaluates to the last Ruby expression (hashes, arrays, primitives serialize cleanly; other Ruby objects return `inspect` strings). `puts`/`warn` stream to stdout; complete payload lives in `su.last_result`.
- **Pass Data via `vars` (Never f-strings)**: Each key in `vars` binds as a local Ruby variable—keys **must start with a lowercase letter or underscore** (uppercase keys become Ruby constants and fail). Pass plain millimeter numbers via `vars` and append `.mm` in Ruby. Never interpolate data with Python f-strings (`{ }` collides with Ruby blocks/hashes and breaks Windows paths).
- **Atomic Undo (`operation`)**: Every `su.run(..., operation="...")` wraps execution in a single atomic Undo transaction—syntax errors, exceptions, or timeouts roll back all geometry, definitions, materials, and tags created inside that call. Pass `operation=None` for read-only queries or display tweaks. Never call manual `start_operation`/`commit_operation`.
- **Execution Scope**: Every `su.run` runs cleanly without retaining previous locals or `def` helper functions. Define inline lambdas (`box = ->(x, y) { ... }`) since Ruby `def` hides outer `vars`. Top-level constants `ORIGIN`, `X_AXIS`, `Y_AXIS`, `Z_AXIS`, and `IDENTITY` need no `Geom::` prefix.
- **Errors & Timeouts**: `SketchUpRubyError` reports the exception class, `(agent):line`, and rollback status. Default `timeout` is 120s; on `SketchUpTimeoutError`, wait with `su.wait(job_id)` rather than resubmitting duplicate geometry code. Batch multistory work by element type or floor group so each `su.run` completes in a few seconds.

## 4. Coding Rules (18 Silent-Failure Guards)

Run `python scripts/verify_checklist.py` prior to modeling to review these rules—violating them corrupts geometry silently without raising Ruby errors:

### 4.1 Units & Dimensions
1. **Always Attach Unit Suffixes**: Bare numbers in SketchUp Ruby are **inches** (`3000` = 3000 in = 76.2 m!). Always write `3000.mm` or `3.m` (`0` may stay bare). Define `pt = ->(x, y, z = 0) { Geom::Point3d.new(x.mm, y.mm, z.mm) }` up front. Use `30.degrees` for angles.
2. **Convert Readback Values**: Lengths and coordinates read from `bounds` or vertices are inches—convert with `.to_mm` only when reading back from the model (never double-convert values already in mm). Convert `face.area` (`in^2`) via `* 0.0254**2` to square meters.
3. **Rotated Bounds**: `entity.bounds` returns a world axis-aligned box (larger when rotated); measure `entity.definition.bounds` for true local component dimensions.

### 4.2 Face Normals & Materials
4. **Extrusion Normal Alignment**: Any face drawn on `z = 0` always points `-Z` (`normal.z == -1`) regardless of vertex winding. Always call `face.reverse! if face.normal.z < 0` before `face.pushpull(h)` upward (and verify `face.normal` on vertical planes before push-pulling).
5. **Front vs Back Materials**: `face.material` paints the front face only; use `back_material` for back faces. Orient exterior glazing outward (`reverse!`) or paint both sides; assign group/component-level materials (`group.material = ...`) to color unpainted subfaces uniformly.
6. **Transparency**: Set `material.alpha` (`0.0–1.0`) directly on the material—do **not** confuse with `rendering_options["ModelTransparency"]` (X-Ray mode).

### 4.3 Geometry & Objects
7. **Always Draw Inside a New Group**: Call `group = model.entities.add_group` and add entities to `group.entities`; drawing straight onto `model.entities` merges and splits existing geometry destructively.
8. **Avoid Stale Face/Edge References After Booleans/Pushpull**: `pushpull`, `add_face`, `erase!`, and `intersect_with` can consume existing references (`reference to deleted DrawingElement`). Re-query surviving faces from `group.entities` by normal/area when needed, or keep one solid per group.
9. **Solid Booleans Replace Groups**: `subtract` and `union` generate a **new** group, delete both originals, and strip names, tags, attributes, and `persistent_id`. Always ensure both inputs report `manifold? == true` (otherwise returns `nil` silently) and re-apply metadata afterward. For walls with openings, drawing openings directly inside the wall profile beats Solid Booleans (Example 2).
10. **Reuse Component Definitions for Repeating Elements**: Use `model.definitions.add` + `add_instance` for columns, beams, doors, windows, and furniture; call `instance.make_unique` before altering one instance alone.
11. **Never Erase While Iterating**: Collect targets into an array first, then call `entities.erase_entities(list)`.

### 4.4 Cross-Call Persistence & Idempotency
12. **Retrieve Objects by `persistent_id` or Attribute**: Return `entity.persistent_id` and look up with `model.find_entity_by_persistent_id(id)`—never rely on `entityID` or prior `vars`.
13. **Support Idempotent Reruns**: Tag each generated batch (`group.set_attribute("cad_bridge", "batch", tag)`). Before rebuilding, erase groups matching that tag via `erase_entities` and remove dedicated definitions via `model.definitions.remove(d)` (which deletes all placed instances cleanly).

### 4.5 Section Planes, Scenes & Display Styles
14. **Deactivate Section Planes After Storing**: An active section plane cuts all subsequent screenshots. Either store it inside a scene (`page.update`) and immediately set `entities.active_section_plane = nil`, or use temporary `section_z=` inside `su.capture(...)`.
15. **Updating Scenes Correctly**: Configure camera with `SketchupBridge::SU.set_camera(...)`, fetch or add `page = pages[name] || pages.add(name)`, and call `page.update` ONLY on that page. Never call `pages.each(&:update)` or `pages.selected_page=` (use `SketchupBridge::SU.show_scene(name)` for immediate switch without animation lag).
16. **Persist Style/Shadow/Tag Edits With Scenes**: Once scenes exist, call `model.styles.update_selected_style` for `rendering_options`, set `page.shadow_info["DisplayShadows"]` per scene, and call `page.update(PAGE_USE_LAYER_VISIBILITY)` (with flag!) so camera positions aren't overwritten.

### 4.6 Zero Blocking UI Prompts
17. Never call `UI.messagebox`, `UI.inputbox`, `UI.openpanel`, `select_tool`, `Sketchup.open_file`, or `Sketchup.file_new`. Always pass `show_summary: false` when importing CAD files.
18. Read preselected user items non-blockingly with `model.selection`; if empty, terminate cleanly and ask the user to select targets in SketchUp.

## 5. Architectural Modeling Workflow

1. **Lock Dimensions Up Front**: Confirm explicit dimensions, drawing scale, or state default assumptions (story height, wall thickness, sill height) in the response.
2. **Trace CAD Plans Faithfully**: Inventory every drawing layer (structural walls, new partitions, doors/windows, furniture, fixtures), keep structural walls vs partitions in separate groups, and verify rough massing alignment before adding trim/details.
3. **Stage Batches Cleanly**: Grids & Columns -> Walls & Openings -> Slabs & Stairs -> Roofs -> Curtain Walls -> Tags & Materials. Verify bounding boxes, counts, and Z-elevations after each stage.
4. **Maintain Architect-Ready Hierarchy**: Name groups meaningfully (`KZ1`, `1F-SouthWall`, `C1518`) and assign discipline tags (`Structure-Column`, `Architecture-Wall`, `Doors-Windows`, `Furniture`).
5. **Parameterize Multi-Batch Models**: Centralize dimensions at the top of a workspace Python driver script and link dependent quantities cleanly (e.g., stair height = risers * riser height).

## 6. Verification & Delivery

1. **Programmatic Numerical Checks**: Every batch returns item counts, `bounds` extents, and Z elevations—compare programmatically rather than guessing from pixels.
2. **Deliver Requested Scope Only**: Do not spend time generating unrequested textures, backgrounds, or decorative scenes; list optional enhancements clearly in next steps.
3. **Targeted Captures**: Save the model (`model.save(path)`), keep final images (`kept = su.keep_captures([...])`), embed `![caption](path)`, and summarize key quantities and any drawing discrepancies.

Inspect full model metrics at any time with `info = su.summary()` / `su.summary(depth=2)`.

## 7. Screenshots, Cameras & Display Keys

`path = su.capture(view="iso")` renders and saves into the captures directory (auto-restoring temporary camera/edge/section overrides unless `scene=` is passed):

| Parameter | Usage |
|---|---|
| `view` | `iso`, `top`, `bottom`, `front`, `back`, `left`, `right`, or direction vector `[x, y, z]` (`current` keeps current camera) |
| `focus`, `isolate` | Focus camera onto named groups/components or `persistent_id`s; set `isolate=True` to hide surrounding context |
| `eye`, `target`, `fov` | Eye-level/interior perspective camera in mm (`fov` default `30`, interior `50–60`) |
| `section_z` | Temporary horizontal section cut at elevation Z (mm) paired with `view="top"` |
| `sections=False` | Temporarily ignore active section planes |
| `scene` | Switch to named scene and render with its stored camera, style, shadow, and tag state |
| `edges=False` | Suppress edge/profile blackouts on dense high-rise captures |
| `perspective`, `width`, `height`, `path` | Projection toggle, resolution (default `1280x800`), and output path |

Common display keys (`class RenderingOptions` / `class ShadowInfo`):
- Hide all edges permanently: `ro["EdgeDisplayMode"] = 0` and `ro["DrawSilhouettes"] = false`, then `model.styles.update_selected_style`.
- Accurate shadows: set `"Latitude"`, `"Longitude"`, `"TZOffset"`, `"DisplayShadows" = true`, and `"ShadowTime" = Time.utc(2026, 6, 22, 15)` (always UTC constructor matching local wall-clock hour!).

## 8. Session Utilities

| API | Description |
|---|---|
| `su.status()` | Active job execution queue and current document status |
| `su.wait(job_id)` | Resume waiting after `SketchUpTimeoutError` |
| `su.document` | Current model title, path, modified flag, and units |
| `su.dialog_titles()` | Open SketchUp dialog window titles outside main viewport |
| `list_sketchup_instances()` | Enumerate all running SketchUp processes and bridge state |
