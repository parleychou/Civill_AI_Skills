# SketchUp Architectural Modeling Examples

`python` code runs in the persistent Python session (`su` connected); `ruby` code passes directly into `su.run(...)`. All dimensions are in **millimeters (mm)**—numbers passed via `vars` convert with `.mm` inside Ruby.
Verify unfamiliar classes or display keys via `python scripts/query_ruby_api.py` and review `python scripts/verify_checklist.py` (Sections 4 & 7 of `SKILL.md`) before scripting.

## Contents

1. Grid & Column Array (Component-Based, Idempotent)
2. Walls with Door & Window Openings (Clean Manifold Extrusion)
3. Window Components & Opening Schedule
4. Floor Slabs & Stairwell Openings
5. Pitched Gable Roof
6. Curtain Wall Mullions, Transoms & Glazing
7. Massing Study & Gross Floor Area Estimation
8. High-Rise Frame: Batched Story Ranges
9. Tags (Layers) & Material Assignment by Discipline
10. Move, Rotate & Linear Arrays
11. Inspect User Preselected Entities
12. Recursive Area Takeoff by Tag
13. Scenes & Saved Cameras
14. Section Planes for Floor Plans
15. Presentation Renders (Shadows, Eye-Level, Edgeless)
16. Hourly Solar & Shadow Study
17. Importing CAD (DWG/DXF) Underlays
18. Save & Save Copy

## 1. Grid & Column Array (Component-Based, Idempotent)

Columns share a single `ComponentDefinition`; re-running clears previous entities tagged with `"cad_bridge"` batch attributes cleanly.

```python
grid = {"xs": [0, 8400, 16800, 25200], "ys": [0, 6600, 13200], "b": 600, "h": 600, "height": 3900}
su.run("""
model = Sketchup.active_model
batch = "Column_Grid"
marked = ->(e) { e.get_attribute("cad_bridge", "batch") == batch }
model.entities.erase_entities(model.entities.select(&marked))
model.definitions.select(&marked).each { |d| model.definitions.remove(d) }

column = model.definitions.add("COL_#{grid['b']}x#{grid['h']}")
column.set_attribute("cad_bridge", "batch", batch)
b, h = grid["b"].mm, grid["h"].mm
face = column.entities.add_face([-b / 2, -h / 2, 0], [b / 2, -h / 2, 0], [b / 2, h / 2, 0], [-b / 2, h / 2, 0])
face.reverse! if face.normal.z < 0
face.pushpull(grid["height"].mm)

group = model.entities.add_group
group.name = batch
group.set_attribute("cad_bridge", "batch", batch)
tag = model.layers["Structure-Column"] || model.layers.add("Structure-Column")
grid["xs"].product(grid["ys"]).each do |x, y|
  group.entities.add_instance(column, Geom::Transformation.translation([x.mm, y.mm, 0])).layer = tag
end
{ id: group.persistent_id, columns: column.count_used_instances }
""", vars={"grid": grid}, operation="Create Column Grid")
```

## 2. Walls with Door & Window Openings (Clean Manifold Extrusion)

Sketch the elevation on `y = 0` (incorporating doors along `z = 0` and deleting inner window-pane faces before push-pull), then transform into world plan coordinates. Produces a guaranteed manifold solid without fragile Boolean cuts.

```python
wall = {
    "name": "1F-SouthWall", "p1": [0, 0], "p2": [8400, 0], "height": 3900, "thickness": 200,
    "openings": [
        {"at": 1500, "width": 1000, "sill": 0, "height": 2100},
        {"at": 5200, "width": 1800, "sill": 900, "height": 1800},
    ],
}
su.run("""
model = Sketchup.active_model
x0, y0 = wall["p1"]
x1, y1 = wall["p2"]
length = Math.hypot(x1 - x0, y1 - y0)
h, t = wall["height"], wall["thickness"]
doors, windows = wall["openings"].partition { |o| o["sill"] <= 0 }

group = model.entities.add_group
group.name = wall["name"]
ents = group.entities
outline = [[0, 0]]
doors.sort_by { |o| o["at"] }.each do |o|
  a, b = o["at"] - o["width"] / 2.0, o["at"] + o["width"] / 2.0
  outline += [[a, 0], [a, o["height"]], [b, o["height"]], [b, 0]]
end
outline += [[length, 0], [length, h], [0, h]]
ents.add_face(outline.map { |x, z| [x.mm, 0, z.mm] })
windows.each do |o|
  a, b = o["at"] - o["width"] / 2.0, o["at"] + o["width"] / 2.0
  z0, z1 = o["sill"], o["sill"] + o["height"]
  ents.add_face([[a.mm, 0, z0.mm], [b.mm, 0, z0.mm], [b.mm, 0, z1.mm], [a.mm, 0, z1.mm]])
end
faces = ents.grep(Sketchup::Face).sort_by(&:area)
faces[0...-1].each(&:erase!)
face = ents.grep(Sketchup::Face).first
face.reverse! if face.normal.y < 0
face.pushpull(t.mm)

angle = Math.atan2(y1 - y0, x1 - x0)
group.transform!(Geom::Transformation.translation([x0.mm, y0.mm, 0]) *
                 Geom::Transformation.rotation(ORIGIN, Z_AXIS, angle) *
                 Geom::Transformation.translation([0, -t.mm / 2, 0]))
group.layer = model.layers["Architecture-Wall"] || model.layers.add("Architecture-Wall")
{ id: group.persistent_id, solid: group.manifold?, length_mm: length.round }
""", vars={"wall": wall}, operation="Create Wall with Openings")
```

## 3. Window Components & Opening Schedule

```python
window = {"code": "C1518", "width": 1500, "height": 1800, "frame": 60, "depth": 80}
placements = [[1000, -2000, 900], [4000, -2000, 900]]
su.run("""
model = Sketchup.active_model
w, h, f, d = window["width"].mm, window["height"].mm, window["frame"].mm, window["depth"].mm
definition = model.definitions[window["code"]] || model.definitions.add(window["code"])
if definition.entities.length == 0
  definition.entities.add_face([0, 0, 0], [w, 0, 0], [w, 0, h], [0, 0, h])
  definition.entities.add_face([f, 0, f], [w - f, 0, f], [w - f, 0, h - f], [f, 0, h - f]).erase!
  frame = definition.entities.grep(Sketchup::Face).max_by(&:area)
  frame.reverse! if frame.normal.y < 0
  frame.pushpull(d)
  glass = model.materials["Glass"] || model.materials.add("Glass")
  glass.color = Sketchup::Color.new(150, 190, 220)
  glass.alpha = 0.35
  pane = definition.entities.add_face([f, d / 2, f], [w - f, d / 2, f], [w - f, d / 2, h - f], [f, d / 2, h - f])
  pane.material = glass
  pane.back_material = glass
end
tag = model.layers["Doors-Windows"] || model.layers.add("Doors-Windows")
placements.each do |x, y, z|
  model.entities.add_instance(definition, Geom::Transformation.translation([x.mm, y.mm, z.mm])).layer = tag
end
model.definitions.select { |dfn| dfn.name =~ /\\A[CM]\\d/ }.map { |dfn| [dfn.name, dfn.count_used_instances] }.to_h
""", vars={"window": window, "placements": placements}, operation="Place Windows")
```

## 4. Floor Slabs & Stairwell Openings

```python
slab = {"name": "2F-Slab", "level": 3900, "thickness": 120,
        "outline": [[0, 0], [25200, 0], [25200, 13200], [0, 13200]],
        "holes": [[[8400, 6600], [11000, 6600], [11000, 12000], [8400, 12000]]]}
su.run("""
model = Sketchup.active_model
z = slab["level"].mm
group = model.entities.add_group
group.name = slab["name"]
group.entities.add_face(slab["outline"].map { |x, y| [x.mm, y.mm, z] })
slab["holes"].each { |hole| group.entities.add_face(hole.map { |x, y| [x.mm, y.mm, z] }).erase! }
outer = group.entities.grep(Sketchup::Face).first
outer.reverse! if outer.normal.z < 0
outer.pushpull(-slab["thickness"].mm)
group.layer = model.layers["Structure-Slab"] || model.layers.add("Structure-Slab")
{ id: group.persistent_id, solid: group.manifold?,
  z_mm: [group.bounds.min.z, group.bounds.max.z].map { |v| v.to_mm.round } }
""", vars={"slab": slab}, operation="Create Slab")
```

## 5. Pitched Gable Roof

```python
roof = {"length": 12000, "span": 8000, "eave": 6000, "rise": 2500, "origin": [0, 20000]}
su.run("""
model = Sketchup.active_model
l, s = roof["length"].mm, roof["span"].mm
eave, ridge = roof["eave"].mm, (roof["eave"] + roof["rise"]).mm
x0, y0 = roof["origin"].map(&:mm)
group = model.entities.add_group
group.name = "Gable_Roof"
gable = group.entities.add_face([x0, y0, eave], [x0, y0 + s, eave], [x0, y0 + s / 2, ridge])
gable.reverse! if gable.normal.x < 0
gable.pushpull(l)
{ id: group.persistent_id, solid: group.manifold?, ridge_mm: group.bounds.max.z.to_mm.round }
""", vars={"roof": roof}, operation="Create Gable Roof")
```

## 6. Curtain Wall Mullions, Transoms & Glazing

```python
facade = {"name": "South_CurtainWall", "width": 25200, "height": 15600, "bay": 1400, "floor": 3900,
          "y": -3000, "mullion": [60, 150]}
su.run("""
model = Sketchup.active_model
width, height, bay, floor_h = facade["width"].mm, facade["height"].mm, facade["bay"].mm, facade["floor"].mm
mw, md = facade["mullion"].map(&:mm)
y = facade["y"].mm
bar = lambda do |name, sx, sy, sz|
  definition = model.definitions[name] || model.definitions.add(name)
  if definition.entities.length == 0
    face = definition.entities.add_face([0, 0, 0], [sx, 0, 0], [sx, sy, 0], [0, sy, 0])
    face.reverse! if face.normal.z < 0
    face.pushpull(sz)
  end
  definition
end
mullion = bar.call("Mullion_#{facade['mullion'].join('x')}_H#{facade['height']}", mw, md, height)
transom = bar.call("Transom_#{facade['mullion'].join('x')}_L#{facade['bay']}", bay, md, mw)

group = model.entities.add_group
group.name = facade["name"]
ents = group.entities
bays = (width / bay).round
(0..bays).each do |i|
  x = (i * bay - mw / 2).clamp(0, width - mw)
  ents.add_instance(mullion, Geom::Transformation.translation([x, y, 0]))
end
levels = (0..(height / floor_h).floor).map { |i| i * floor_h }
levels.each do |level|
  z = (level - mw / 2).clamp(0, height - mw)
  (0...bays).each { |i| ents.add_instance(transom, Geom::Transformation.translation([i * bay, y, z])) }
end
glass = model.materials["Glass"] || model.materials.add("Glass")
glass.color = Sketchup::Color.new(150, 190, 220)
glass.alpha = 0.35
pane = ents.add_face([0, y + md / 2, 0], [width, y + md / 2, 0], [width, y + md / 2, height], [0, y + md / 2, height])
pane.material = glass
pane.back_material = glass
{ id: group.persistent_id, mullions: bays + 1, transoms: levels.size * bays }
""", vars={"facade": facade}, operation="Create Curtain Wall")
```

## 7. Massing Study & Gross Floor Area Estimation

```python
buildings = [
    {"name": "Tower_1", "floors": 18, "floor_height": 3000,
     "footprint": [[0, 30000], [36000, 30000], [36000, 45000], [0, 45000]]},
    {"name": "Tower_2", "floors": 11, "floor_height": 3000,
     "footprint": [[50000, 30000], [86000, 30000], [86000, 45000], [50000, 45000]]},
]
su.run("""
model = Sketchup.active_model
tag = model.layers["Massing"] || model.layers.add("Massing")
buildings.map do |b|
  group = model.entities.add_group
  group.name = b["name"]
  group.layer = tag
  base = group.entities.add_face(b["footprint"].map { |x, y| [x.mm, y.mm, 0] })
  base.reverse! if base.normal.z < 0
  area_m2 = base.area * 0.0254**2
  base.pushpull((b["floors"] * b["floor_height"]).mm)
  (1...b["floors"]).each do |i|
    ring = b["footprint"].map { |x, y| [x.mm, y.mm, (i * b["floor_height"]).mm] }
    group.entities.add_edges(ring + [ring.first])
  end
  { name: b["name"], height_m: b["floors"] * b["floor_height"] / 1000.0,
    footprint_m2: area_m2.round(1), gfa_m2: (area_m2 * b["floors"]).round(1) }
end
""", vars={"buildings": buildings}, operation="Create Massing Blocks")
```

## 8. High-Rise Frame: Batched Story Ranges

Batch high-rise modeling into multi-story segments (`segment = 8`) to keep each `su.run` call fast and idempotent.

```python
tower = {"origin": [0, 60000], "floors": 24, "floor_height": 3600,
         "xs": [0, 8400, 16800, 25200, 33600], "ys": [0, 8400, 16800, 25200],
         "column": [800, 800], "beam": [300, 700], "slab": 150}
code = """
model = Sketchup.active_model
box = lambda do |name, sx, sy, sz|
  definition = model.definitions[name] || model.definitions.add(name)
  if definition.entities.length == 0
    face = definition.entities.add_face([0, 0, 0], [sx, 0, 0], [sx, sy, 0], [0, sy, 0])
    face.reverse! if face.normal.z < 0
    face.pushpull(sz)
  end
  definition
end
h = tower["floor_height"].mm
cb, ch = tower["column"].map(&:mm)
bb, bh = tower["beam"].map(&:mm)
t = tower["slab"].mm
ox, oy = tower["origin"]
xs, ys = tower["xs"], tower["ys"]
column = box.call("COL_#{tower['column'].join('x')}_H#{tower['floor_height']}", cb, ch, h)
slab = box.call("SLAB_#{xs.last - xs.first}x#{ys.last - ys.first}_t#{tower['slab']}", (xs.last - xs.first).mm, (ys.last - ys.first).mm, t)
beam = ->(span) { box.call("BM_#{tower['beam'].join('x')}_L#{span}", span.mm, bb, bh) }
turn = Geom::Transformation.rotation(ORIGIN, Z_AXIS, 90.degrees)
move = ->(x, y, z) { Geom::Transformation.translation([(ox + x).mm, (oy + y).mm, z]) }

floors.map do |i|
  batch = "Frame-#{i + 1}F"
  old = model.entities.grep(Sketchup::Group).select { |g| g.get_attribute("cad_bridge", "batch") == batch }
  model.entities.erase_entities(old) unless old.empty?
  group = model.entities.add_group
  group.name = "#{i + 1}F Frame"
  group.set_attribute("cad_bridge", "batch", batch)
  ents = group.entities
  z, top = i * h, (i + 1) * h
  xs.product(ys).each { |x, y| ents.add_instance(column, move.(x, y, z) * Geom::Transformation.translation([-cb / 2, -ch / 2, 0])) }
  xs.each_cons(2) { |x0, x1| ys.each { |y| ents.add_instance(beam.(x1 - x0), move.(x0, y, top - bh) * Geom::Transformation.translation([0, -bb / 2, 0])) } }
  ys.each_cons(2) { |y0, y1| xs.each { |x| ents.add_instance(beam.(y1 - y0), move.(x, y0, top - bh) * Geom::Transformation.translation([bb / 2, 0, 0]) * turn) } }
  ents.add_instance(slab, move.(xs.first, ys.first, top - t))
  ents.length
end.sum
"""
segment = 8
for start in range(0, tower["floors"], segment):
    floors = list(range(start, min(start + segment, tower["floors"])))
    count = su.run(code, vars={"tower": tower, "floors": floors}, operation=f"Frame {floors[0] + 1}-{floors[-1] + 1}F")
    print(f"Stories {floors[0] + 1}-{floors[-1] + 1}F: {count} instances")
```

## 9. Tags (Layers) & Material Assignment by Discipline

Order specific regex keys before generic ones (e.g., `"CurtainWall"` before `"Wall"`). Note that SketchUp tags are exposed via `.layers` / `.layer=` in the Ruby API.

```ruby
model = Sketchup.active_model
rules = { /CurtainWall/ => "Architecture-CurtainWall", /\ACOL|Column/ => "Structure-Column", /Wall/ => "Architecture-Wall", /Slab/ => "Structure-Slab", /\A[CM]\d/ => "Doors-Windows" }
counts = Hash.new(0)
model.entities.each do |entity|
  next unless entity.is_a?(Sketchup::Group) || entity.is_a?(Sketchup::ComponentInstance)
  name = entity.is_a?(Sketchup::Group) ? entity.name : entity.definition.name
  rule = rules.find { |pattern, _| name =~ pattern }
  next unless rule
  entity.layer = model.layers[rule[1]] || model.layers.add(rule[1])
  counts[rule[1]] += 1
end
concrete = model.materials["Concrete"] || model.materials.add("Concrete")
concrete.color = Sketchup::Color.new(190, 190, 185)
model.entities.grep(Sketchup::Group).select { |g| g.layer.name == "Structure-Slab" }.each { |g| g.material = concrete }
furniture = model.layers["Furniture"] || model.layers.add("Furniture")
furniture.visible = false
counts
```

## 10. Move, Rotate & Linear Arrays

```ruby
model = Sketchup.active_model
unit = model.entities.add_group
unit.name = "Parking_Stall"
face = unit.entities.add_face([0, 0, 0], [2500.mm, 0, 0], [2500.mm, 5300.mm, 0], [0, 5300.mm, 0])
face.reverse! if face.normal.z < 0
unit.transform!(Geom::Transformation.translation([0, -15000.mm, 0]))
unit.transform!(Geom::Transformation.rotation(unit.bounds.center, Z_AXIS, 90.degrees))
copies = (1..9).map do |i|
  copy = unit.copy
  copy.transform!(Geom::Transformation.translation([(i * 2500).mm, 0, 0]))
  copy
end
{ count: copies.size + 1, last_id: copies.last.persistent_id }
```

## 11. Inspect User Preselected Entities

```ruby
selected = Sketchup.active_model.selection.to_a
if selected.empty?
  { selected: 0 }
else
  selected.first(50).map do |e|
    name = e.respond_to?(:name) ? e.name : nil
    name = e.definition.name if e.is_a?(Sketchup::ComponentInstance) && name.to_s.empty?
    { type: e.typename, id: e.persistent_id, name: name, tag: e.layer.name,
      size_mm: [e.bounds.width, e.bounds.height, e.bounds.depth].map { |v| v.to_mm.round } }
  end
end
```

## 12. Recursive Area Takeoff by Tag

Traverse nested groups/components accumulating transformations to compute true upward-facing horizontal surface areas in square meters:

```ruby
model = Sketchup.active_model
untagged = model.layers[0]
area = Hash.new(0.0)
walk = lambda do |entities, transformation, tag|
  entities.each do |entity|
    case entity
    when Sketchup::Face
      normal = entity.normal.transform(transformation)
      area[tag] += entity.area(transformation) if normal.z > 0.99
    when Sketchup::Group, Sketchup::ComponentInstance
      child_tag = entity.layer == untagged ? tag : entity.layer.name
      walk.call(entity.definition.entities, transformation * entity.transformation, child_tag)
    end
  end
end
walk.call(model.entities, Geom::Transformation.new, "Untagged")
area.transform_values { |v| (v * 0.0254**2).round(2) }
```

## 13. Scenes & Saved Cameras

```python
su.run("""
model = Sketchup.active_model
save_scene = lambda do |name, **camera|
  SketchupBridge::SU.set_camera(**camera)
  page = model.pages[name] || model.pages.add(name)
  page.update
end
save_scene.("01 Aerial", view: [-1.0, -1.4, 0.9])
save_scene.("02 Site Plan", view: "top")
save_scene.("03 South Elevation", view: "front")
save_scene.("04 Eye Level", eye: [-8000, -15000, 1600], target: [6000, 4000, 3000], fov: 50)
model.pages.map(&:name)
""", operation="Save Scenes")
print([su.capture(scene=name) for name in ("01 Aerial", "02 Site Plan", "03 South Elevation", "04 Eye Level")])
```

Switch to any saved scene programmatically via `SketchupBridge::SU.show_scene("01 Aerial")`.

## 14. Section Planes for Floor Plans

```ruby
model = Sketchup.active_model
section = model.entities.add_section_plane([0, 0, 1200.mm], [0, 0, -1])
section.name = "1F_Plan_Cut"
section.activate
SketchupBridge::SU.set_camera(view: "top")
page = model.pages["03 1F Plan"] || model.pages.add("03 1F Plan")
page.update
model.entities.active_section_plane = nil
{ scenes: model.pages.map(&:name), active: model.entities.active_section_plane }
```

Use `su.capture(view="top", section_z=1200)` for a quick ad-hoc cut without leaving section planes in the model.

## 15. Presentation Renders (Shadows, Eye-Level, Edgeless)

```python
su.run("""
info = Sketchup.active_model.shadow_info
info["Latitude"] = 31.2
info["Longitude"] = 121.5
info["TZOffset"] = 8
info["ShadowTime"] = Time.utc(2026, 6, 22, 15, 0, 0)
info["DisplayShadows"] = true
info["UseSunForAllShading"] = true
nil
""", operation=None)
bird = su.capture(view="iso", edges=False, width=1920, height=1080)
street = su.capture(eye=[-30000, -40000, 1600], target=[20000, 10000, 12000], width=1920, height=1080)
print(bird, street)
```

Permanently disable edges and profiles across scenes:

```ruby
model = Sketchup.active_model
ro = model.rendering_options
ro["EdgeDisplayMode"] = 0
ro["DrawSilhouettes"] = false
model.styles.update_selected_style
{ edges: ro["EdgeDisplayMode"], profiles: ro["DrawSilhouettes"] }
```

## 16. Hourly Solar & Shadow Study

```python
su.run("""
info = Sketchup.active_model.shadow_info
info["Latitude"] = 39.9
info["Longitude"] = 116.4
info["TZOffset"] = 8
info["DisplayShadows"] = true
nil
""", operation=None)
shots = []
for hour in range(8, 17, 2):
    su.run('Sketchup.active_model.shadow_info["ShadowTime"] = Time.utc(2026, 1, 20, hour, 0, 0)',
           vars={"hour": hour}, operation=None)
    shots.append(su.capture(view="top"))
print(shots)
```

## 17. Importing CAD (DWG/DXF) Underlays

```python
import os
dwg = os.path.join(os.getcwd(), "1F_plan.dwg")
su.run("""
model = Sketchup.active_model
before = model.entities.to_a
ok = model.import(path, { show_summary: false, preserve_origin: true, merge_coplanar_faces: false })
imported = model.entities.to_a - before
tag = model.layers["CAD-Underlay"] || model.layers.add("CAD-Underlay")
imported.each { |e| e.layer = tag if e.respond_to?(:layer=) }
{ ok: ok, imported: imported.map(&:typename) }
""", vars={"path": dwg}, operation="Import CAD Underlay")
```

Always pass `show_summary: false` so SketchUp never stalls on a modal import report dialog.

## 18. Save & Save Copy

```python
import os
path = os.path.join(os.getcwd(), "Scheme_A.skp")
copy_path = os.path.join(os.getcwd(), "Scheme_A_Backup.skp")
su.run("""
model = Sketchup.active_model
copied = model.save_copy(copy_path)
saved = model.save(path)
{ copied: copied, saved: saved, path: model.path }
""", vars={"path": path, "copy_path": copy_path}, operation=None)
```

Calling `model.save` without a path only works when `model.path` is non-empty; provide an explicit path for unsaved models.
