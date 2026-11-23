# Abaqus Meshing Reference

## Element Type Quick Reference

| Application | Recommended Element | Integration |
|---|---|---|
| General 3D linear elasticity | `C3D8R` | Reduced integration (hourglass control) |
| High-accuracy 3D bending | `C3D20R` | Quadratic + reduced integration |
| Nearly incompressible 3D | `C3D8H` | Hybrid formulation |
| General shells | `S4R` | 4-node reduced integration |
| Timoshenko beams | `B31` | Shear deformable |
| Plane strain | `CPE4R` / `CPE8R` | — |
| Tetrahedra | `C3D10` | Quadratic (far superior to `C3D4`) |

## Abaqus Python API

### Basic Meshing Sequence

```python
from abaqus import mdb
from abaqusConstants import *
from mesh import ElemType

part = mdb.models['Model-1'].parts['Beam']

# 1. Seed global element size
part.seedPart(size=5.0)
# For local seeding, first obtain target edges via named Set or getByBoundingBox,
# then call seedEdgeBySize.

# 2. Set mesh shape and technique before assigning element type
part.setMeshControls(
    regions=part.cells,
    elemShape=HEX,
    technique=STRUCTURED,
)

# 3. Assign element types matching target shape
part.setElementType(
    regions=(part.cells,),
    elemTypes=(ElemType(elemCode=C3D8R, elemLibrary=STANDARD),),
)

# 4. Generate mesh
part.generateMesh()
```

`setElementType` assigns element codes only to matching shape slots—it does not convert an existing `TET + FREE` mesh control into hexahedra. When `analysis_spec.mesh` requires an all-hex mesh, apply `HEX + STRUCTURED` controls first (CAE may report back `HEX_DOMINATED + STRUCTURED`) and regenerate the mesh.

### Structured Hexahedral Meshing

```python
# Structured HEX requires mappable topology; setElementType alone will not switch technique.
part.setMeshControls(
    regions=part.cells,
    elemShape=HEX,
    technique=STRUCTURED,
)
part.setElementType(
    regions=(part.cells,),
    elemTypes=(ElemType(elemCode=C3D8R, elemLibrary=STANDARD),),
)
part.generateMesh()
```

Never claim a partitioned body cannot be hex-meshed merely from cell face counts, edge counts, or "tetrahedral appearance". On partitioned geometry, attempt `HEX + STRUCTURED` in Abaqus first; only add partitions or evaluate `SWEEP` if `STRUCTURED` fails or generated mesh quality/element types violate criteria. When full hex meshing is required, never silently fall back to `TET + FREE`.

### Post-Mesh Readback (Mandatory)

A successful `generateMesh()` call does not prove the intended element shapes were produced. Return a compact readback inside the same Abaqus script:

```python
controls = []
for cell in part.cells:
    controls.append({
        'elem_shape': str(part.getMeshControl(region=cell, attribute=ELEM_SHAPE)),
        'technique': str(part.getMeshControl(region=cell, attribute=TECHNIQUE)),
    })

stats = part.getMeshStats(regions=(part.cells,))
actual_types = {}
for element in part.elements:
    actual_types[element.type] = actual_types.get(element.type, 0) + 1

result = {
    'controls': controls,
    'element_types': actual_types,
    'num_hex': stats.numHexElems,
    'num_wedge': stats.numWedgeElems,
    'num_pyramid': stats.numPyramidElems,
    'num_tet': stats.numTetElems,
}
```

An all-hex intent requires at minimum: every target region has technique `STRUCTURED` (or `SWEEP` if allowed by spec), generated `element.type` matches only target hex codes, `numHexElems == len(part.elements)`, and wedge/pyramid/tet counts are zero. `getElementType` inspects slot assignment only and cannot replace auditing generated `element.type`.

### Local Refinement

```python
# Local refinement near holes or slots
edges_near_hole = part.edges.getByBoundingBox(
    xMin=x_min, yMin=y_min, zMin=z_min,
    xMax=x_max, yMax=y_max, zMax=z_max,
)
if not edges_near_hole:
    raise ValueError('Local refinement edge selection is empty')
part.seedEdgeBySize(edges=edges_near_hole, size=1.0)
```

## Mesh Quality Acceptance

Valid element shapes alone do not imply adequate mesh quality. Aspect ratio, distortion/skewness, Jacobian, stable time increment, through-thickness element count, and mesh-convergence tolerances must come from `analysis_spec.acceptance_criteria`, project standards, or an approved strategy—never substitute generic ungrounded numbers.

## Verification Checklist

- [ ] Element size resolves key geometric features (holes, slots, thin walls)
- [ ] Adequate element layers through wall thickness
- [ ] Element library matches solver procedure (`STANDARD` vs. `EXPLICIT`)
- [ ] Actual mesh controls, `element.type`, and `MeshStats` match mesh intent
- [ ] Zero wedge/pyramid/tet elements confirmed whenever full-HEX is specified
- [ ] Stress concentration zones refined appropriately
