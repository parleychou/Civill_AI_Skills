# Interior Layout & Furniture Modeling Reference

## 1. Orientation Conventions

Furniture orientation defines spatial usability: headboards against walls, TV screens facing seating/beds, dining chairs facing tables, cabinet doors opening into clear zones.

- Model each furniture assembly in its own local coordinate system (convention: front face aligned with local `-Y`), then translate and rotate the complete group/component instance into place. Keep legs, cushions, pulls, and panels inside the same parent group so they transform together.
- Store facing metadata explicitly, e.g. `set_attribute("cad_bridge", "facing", "bed")`, and verify actual world facing direction from the instance transform rather than assuming:
  `inst.transformation.yaxis.reverse.to_a` (for local `-Y` front) should match the room interior vector.
- Wall-mounted TVs and cabinets must verify both wall attachment plane and world normal facing into the room.

## 2. Standard Residential Clearances

| Element / Zone | Typical Dimension |
|---|---|
| Main circulation aisle clear width | `800–900 mm` |
| Door swing arc zone | Keep clear of fixed millwork and chair backs |
| Dining table edge to pulled-out chair back | `~600 mm` |
| Coffee table to sofa front edge | `350–500 mm` |
| Bedside walkway clearance | At least one side `>= 600 mm` |
| Toilet alcove clear width | `650–750 mm` |
| Double bed footprint | `1500` or `1800 x 2000 mm` |
| Dining table & desk height | `750 mm` |

## 3. Level of Detail

When the user requests detailed interior modeling, break monolithic boxes into named sub-components:
- **Cabinets / Millwork**: carcass box, doors, drawers, toe-kick, countertop, hardware pulls.
- **Sofas / Chairs**: base frame, seat cushions, backrest cushions, armrests, legs.
- **Beds**: bed frame, mattress, headboard, pillows, duvet.
- **Bathrooms**: vanity cabinet, countertop, basin, faucet, mirror, toilet.

Instantiate repeating small hardware (handles, chairs, luminaires) from shared `ComponentDefinition`s. Assign distinct materials across wood, fabric, stone, brushed metal, and glass.

## 4. Pre-Delivery Inspection Checklist

- Door swing arcs do not collide with adjacent furniture.
- Zero interpenetration between furniture items or walls/columns.
- Plumbing fixtures, lighting, and pulls are scaled realistically (never scaled 25.4x due to missing `.mm`).
- Window sill decor and drapery stay clear of exterior wall glazing planes.
- No floating fixtures and no duplicated overlapping instances from script reruns (see Rule 13 in `SKILL.md`).
