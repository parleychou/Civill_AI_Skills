"""Gmsh OCC arbitrary cross-section builder and oriented boundary extractor."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np


@dataclass
class SectionMeshData:
    """Meshed section data extracted from Gmsh (or analytical boundary fallback)."""
    nodes_xy: np.ndarray          # (N_nodes, 2) in mm
    triangles: np.ndarray         # (N_tris, 3) CCW node indices
    boundary_edges: np.ndarray    # (N_edges, 2, 2) oriented edges: outer CCW, holes CW
    area: float                   # mm^2
    centroid: np.ndarray          # (2,) [xc, yc] in mm


def extract_oriented_boundary_edges(
    nodes_xy: np.ndarray, triangles: np.ndarray
) -> np.ndarray:
    """
    Extract strictly oriented boundary edges via half-edge cancellation.
    All triangles are normalized to CCW first, so interior shared half-edges cancel out,
    leaving outer loops CCW and inner hole loops CW automatically.
    """
    directed_edges = set()
    for tri in triangles:
        i0, i1, i2 = int(tri[0]), int(tri[1]), int(tri[2])
        p0, p1, p2 = nodes_xy[i0], nodes_xy[i1], nodes_xy[i2]
        cross = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
        if cross < 0.0:
            i1, i2 = i2, i1
        for a, b in ((i0, i1), (i1, i2), (i2, i0)):
            if (b, a) in directed_edges:
                directed_edges.remove((b, a))
            else:
                directed_edges.add((a, b))

    if not directed_edges:
        raise ValueError("Boundary extraction produced empty edge set.")
    edge_idx = np.array(list(directed_edges), dtype=np.int64)
    return nodes_xy[edge_idx]


def compute_section_properties(edges: np.ndarray) -> Tuple[float, np.ndarray, float, float, float]:
    """
    Compute section area, centroid (xc, yc), and centroidal moments of inertia (Ix, Iy, Ixy)
    directly from oriented boundary edges via Green's theorem.
    """
    x1, y1 = edges[:, 0, 0], edges[:, 0, 1]
    x2, y2 = edges[:, 1, 0], edges[:, 1, 1]
    cross = x1 * y2 - x2 * y1
    area = 0.5 * float(np.sum(cross))
    if area <= 0.0:
        raise ValueError(f"Non-positive section area ({area:.3f}). Check boundary orientation.")
    xc = float(np.sum((x1 + x2) * cross)) / (6.0 * area)
    yc = float(np.sum((y1 + y2) * cross)) / (6.0 * area)

    dx1, dy1 = x1 - xc, y1 - yc
    dx2, dy2 = x2 - xc, y2 - yc
    dcross = dx1 * dy2 - dx2 * dy1
    Ix = float(np.sum((dy1 * dy1 + dy1 * dy2 + dy2 * dy2) * dcross)) / 12.0
    Iy = float(np.sum((dx1 * dx1 + dx1 * dx2 + dx2 * dx2) * dcross)) / 12.0
    Ixy = float(np.sum((dx1 * dy2 + 2.0 * dx1 * dy1 + 2.0 * dx2 * dy2 + dx2 * dy1) * dcross)) / 24.0
    return area, np.array([xc, yc], dtype=np.float64), Ix, Iy, Ixy


def _add_occ_polygon_surface(gmsh_mod: Any, pts: Sequence[Sequence[float]], mesh_size: float) -> int:
    pt_tags = [gmsh_mod.model.occ.addPoint(float(x), float(y), 0.0, mesh_size) for x, y in pts]
    n = len(pt_tags)
    lines = [gmsh_mod.model.occ.addLine(pt_tags[i], pt_tags[(i + 1) % n]) for i in range(n)]
    loop = gmsh_mod.model.occ.addCurveLoop(lines)
    return gmsh_mod.model.occ.addPlaneSurface([loop])


def _polygon_edges(pts: Sequence[Sequence[float]], ccw: bool = True) -> np.ndarray:
    arr = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    area = 0.5 * float(np.sum(arr[:, 0] * np.roll(arr[:, 1], -1) - np.roll(arr[:, 0], -1) * arr[:, 1]))
    if (ccw and area < 0.0) or ((not ccw) and area > 0.0):
        arr = arr[::-1]
    return np.stack([arr, np.roll(arr, -1, axis=0)], axis=1)


def _ellipse_edges(cx: float, cy: float, rx: float, ry: float, n_seg: int = 64, ccw: bool = True) -> np.ndarray:
    angles = np.linspace(0.0, 2.0 * math.pi, n_seg, endpoint=False)
    if not ccw:
        angles = angles[::-1]
    pts = np.column_stack([cx + rx * np.cos(angles), cy + ry * np.sin(angles)])
    return np.stack([pts, np.roll(pts, -1, axis=0)], axis=1)


def build_section_analytical_fallback(
    outer_polygon: Optional[Sequence[Sequence[float]]] = None,
    outer_circle: Optional[Dict[str, Any]] = None,
    holes: Optional[Sequence[Dict[str, Any]]] = None,
    curvature_elements_per_2pi: int = 64,
) -> SectionMeshData:
    """
    Pure-NumPy oriented boundary builder for non-overlapping outer + inner holes
    when Gmsh is not installed. (For boolean-intersecting holes/curves, use Gmsh OCC.)
    """
    edge_groups: List[np.ndarray] = []
    if outer_polygon is not None:
        edge_groups.append(_polygon_edges(outer_polygon, ccw=True))
    elif outer_circle is not None:
        cx, cy = outer_circle["center"]
        rx = float(outer_circle.get("rx", outer_circle["radius"]))
        ry = float(outer_circle.get("ry", outer_circle["radius"]))
        edge_groups.append(_ellipse_edges(cx, cy, rx, ry, n_seg=curvature_elements_per_2pi, ccw=True))
    else:
        raise ValueError("Either outer_polygon or outer_circle must be provided.")

    for hole in (holes or []):
        htype = hole.get("type", "polygon").lower()
        if htype == "circle":
            cx, cy = hole["center"]
            r = float(hole["radius"])
            edge_groups.append(_ellipse_edges(cx, cy, r, r, n_seg=curvature_elements_per_2pi, ccw=False))
        elif htype == "ellipse":
            cx, cy = hole["center"]
            edge_groups.append(_ellipse_edges(cx, cy, float(hole["rx"]), float(hole["ry"]), n_seg=curvature_elements_per_2pi, ccw=False))
        elif htype == "polygon":
            edge_groups.append(_polygon_edges(hole["points"], ccw=False))
        else:
            raise ValueError(f"Unsupported hole type: '{htype}'")

    boundary_edges = np.vstack(edge_groups)
    area, centroid, _, _, _ = compute_section_properties(boundary_edges)
    return SectionMeshData(
        nodes_xy=boundary_edges[:, 0, :].copy(),
        triangles=np.zeros((0, 3), dtype=np.int64),
        boundary_edges=boundary_edges,
        area=area,
        centroid=centroid,
    )


def build_section_with_gmsh(
    outer_polygon: Optional[Sequence[Sequence[float]]] = None,
    outer_circle: Optional[Dict[str, Any]] = None,
    holes: Optional[Sequence[Dict[str, Any]]] = None,
    mesh_size: float = 80.0,
    curvature_elements_per_2pi: int = 32,
    allow_fallback: bool = True,
) -> SectionMeshData:
    """
    Build an arbitrary 2D concrete section using Gmsh OpenCASCADE kernel and extract
    oriented boundary edges for Green's theorem integration.
    """
    try:
        import gmsh
    except ImportError:
        if allow_fallback:
            return build_section_analytical_fallback(
                outer_polygon=outer_polygon,
                outer_circle=outer_circle,
                holes=holes,
                curvature_elements_per_2pi=max(64, int(curvature_elements_per_2pi)),
            )
        raise

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("RC_Arbitrary_Section")

        if outer_polygon is not None:
            outer_surf = _add_occ_polygon_surface(gmsh, outer_polygon, mesh_size)
        elif outer_circle is not None:
            cx, cy = outer_circle["center"]
            rx = float(outer_circle.get("rx", outer_circle["radius"]))
            ry = float(outer_circle.get("ry", outer_circle["radius"]))
            outer_surf = gmsh.model.occ.addDisk(float(cx), float(cy), 0.0, rx, ry)
        else:
            raise ValueError("Either outer_polygon or outer_circle must be provided.")

        tool_dimtags: List[Tuple[int, int]] = []
        for hole in (holes or []):
            htype = hole.get("type", "polygon").lower()
            if htype == "circle":
                cx, cy = hole["center"]
                r = float(hole["radius"])
                tag = gmsh.model.occ.addDisk(float(cx), float(cy), 0.0, r, r)
                tool_dimtags.append((2, tag))
            elif htype == "ellipse":
                cx, cy = hole["center"]
                rx, ry = float(hole["rx"]), float(hole["ry"])
                tag = gmsh.model.occ.addDisk(float(cx), float(cy), 0.0, rx, ry)
                tool_dimtags.append((2, tag))
            elif htype == "polygon":
                tag = _add_occ_polygon_surface(gmsh, hole["points"], mesh_size)
                tool_dimtags.append((2, tag))
            else:
                raise ValueError(f"Unsupported hole type: '{htype}'")

        if tool_dimtags:
            out_dimtags, _ = gmsh.model.occ.cut([(2, outer_surf)], tool_dimtags)
        else:
            out_dimtags = [(2, outer_surf)]

        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", mesh_size * 0.2)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", mesh_size)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", int(curvature_elements_per_2pi))
        gmsh.model.mesh.generate(2)

        node_tags, node_coords, _ = gmsh.model.mesh.getNodes()
        nodes_xy = np.asarray(node_coords, dtype=np.float64).reshape(-1, 3)[:, :2]
        tag_to_idx = {int(t): i for i, t in enumerate(node_tags)}

        tris_list: List[Tuple[int, int, int]] = []
        for dim, tag in out_dimtags:
            if dim != 2:
                continue
            elem_types, _, elem_node_tags = gmsh.model.mesh.getElements(dim, tag)
            for etype, enodes in zip(elem_types, elem_node_tags):
                if etype == 2:
                    tri_tags = np.asarray(enodes, dtype=np.int64).reshape(-1, 3)
                    for n0, n1, n2 in tri_tags:
                        i0, i1, i2 = tag_to_idx[int(n0)], tag_to_idx[int(n1)], tag_to_idx[int(n2)]
                        p0, p1, p2 = nodes_xy[i0], nodes_xy[i1], nodes_xy[i2]
                        cross = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
                        if cross < 0.0:
                            i1, i2 = i2, i1
                        tris_list.append((i0, i1, i2))

        if not tris_list:
            raise RuntimeError("Gmsh generated zero 2D triangular elements.")

        triangles = np.array(tris_list, dtype=np.int64)
        boundary_edges = extract_oriented_boundary_edges(nodes_xy, triangles)
        area, centroid, _, _, _ = compute_section_properties(boundary_edges)
        return SectionMeshData(
            nodes_xy=nodes_xy,
            triangles=triangles,
            boundary_edges=boundary_edges,
            area=area,
            centroid=centroid,
        )
    finally:
        gmsh.finalize()


def build_section_from_config(cfg: Dict[str, Any], allow_fallback: bool = True) -> SectionMeshData:
    opts = cfg.get("options", {})
    return build_section_with_gmsh(
        outer_polygon=cfg.get("outer_polygon"),
        outer_circle=cfg.get("outer_circle"),
        holes=cfg.get("holes", []),
        mesh_size=float(opts.get("mesh_size", 80.0)),
        curvature_elements_per_2pi=int(opts.get("curvature_elements_per_2pi", 32)),
        allow_fallback=allow_fallback,
    )
