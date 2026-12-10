"""PyVista 3D interactive & off-screen renderer for 3D P-M-M surface and member internal forces."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence, Tuple
import numpy as np

from .pmm_green_solver import DemandCheckResult, PMMSliceCurve, PMMSurface


def build_pyvista_pmm_grid(surface: PMMSurface, z_scale: float = 1.0):
    import pyvista as pv

    x = surface.Mx_grid[:, :, None]
    y = surface.My_grid[:, :, None]
    z = (surface.N_grid * z_scale)[:, :, None]
    grid = pv.StructuredGrid(x, y, z)
    grid["N_kN"] = surface.N_grid.ravel(order="F")
    grid["M_total_kNm"] = np.hypot(surface.Mx_grid, surface.My_grid).ravel(order="F")
    return grid


def _compute_visual_scale(surface: PMMSurface) -> Tuple[float, float, float]:
    span_x = float(np.ptp(surface.Mx_grid))
    span_y = float(np.ptp(surface.My_grid))
    span_z = float(np.ptp(surface.N_grid))
    span_m = max(span_x, span_y, 1.0)
    if span_z < 1e-6:
        return (1.0, 1.0, 1.0)
    return (1.0, 1.0, 1.05 * span_m / span_z)


def _extract_surface_compat(grid):
    try:
        return grid.extract_surface(algorithm="dataset_surface")
    except TypeError:
        return grid.extract_surface()


def _vtk_safe_ascii(text: str) -> str:
    """Replace Unicode symbols that VTK's built-in bitmap font drops or misinterprets."""
    return (
        text.replace("|", " - ")
        .replace("α", "alpha")
        .replace("γ", "gamma")
        .replace("·", "*")
        .replace("°", " deg")
        .replace("²", "^2")
    )


def _scale_pt(pt: np.ndarray, sz: float) -> np.ndarray:
    arr = np.asarray(pt, dtype=np.float64).copy()
    arr[..., 2] *= sz
    return arr


def render_pmm_pyvista(
    surface: PMMSurface,
    check_results: Optional[Sequence[DemandCheckResult]] = None,
    slice_curves: Optional[Sequence[PMMSliceCurve]] = None,
    section_title: str = "GB/T 50010 3D P-M-M Interaction Surface",
    auto_aspect_scale: bool = True,
    show_iso_n_contours: bool = True,
    n_iso_contours: int = 10,
    show_meridians: bool = True,
    meridian_step_deg: float = 45.0,
    show_critical_rays: int = 3,
    off_screen: bool = False,
    screenshot_path: Optional[str | Path] = None,
    export_html_path: Optional[str | Path] = None,
    export_vtp_path: Optional[str | Path] = None,
    window_size: Tuple[int, int] = (1440, 960),
    background: str = "white",
):
    import pyvista as pv

    # Export VTP in true unscaled engineering coordinates (Mx [kN*m], My [kN*m], N [kN])
    if export_vtp_path is not None:
        raw_grid = build_pyvista_pmm_grid(surface, z_scale=1.0)
        raw_poly = _extract_surface_compat(raw_grid).compute_normals(
            point_normals=True, cell_normals=False, auto_orient_normals=True
        )
        Path(export_vtp_path).parent.mkdir(parents=True, exist_ok=True)
        raw_poly.save(str(export_vtp_path))

    # Scale visual Z explicitly so VTK bounds, camera, and 2D point labels align identically
    # while `show_bounds(..., axes_ranges=...)` displays true unscaled N (kN) tick values.
    _, _, sz = _compute_visual_scale(surface) if auto_aspect_scale else (1.0, 1.0, 1.0)
    grid = build_pyvista_pmm_grid(surface, z_scale=sz)
    surf_poly = _extract_surface_compat(grid).compute_normals(
        point_normals=True, cell_normals=False, auto_orient_normals=True
    )

    plotter = pv.Plotter(off_screen=off_screen, window_size=window_size)
    plotter.set_background(background)
    txt_color = "#1A202C" if background == "white" else "white"

    plotter.add_mesh(
        surf_poly,
        scalars="N_kN",
        cmap="coolwarm",
        opacity=0.38,
        smooth_shading=True,
        show_edges=False,
        scalar_bar_args={
            "title": "Axial Force N (kN)\n",
            "vertical": True,
            "position_x": 0.86,
            "position_y": 0.08,
            "height": 0.50,
            "width": 0.045,
            "color": txt_color,
            "title_font_size": 14,
            "label_font_size": 12,
        },
        name="pmm_surface",
    )

    if show_iso_n_contours:
        n_min, n_max = float(np.min(surface.N_grid)), float(np.max(surface.N_grid))
        iso_vals = np.linspace(n_min * 0.92, n_max * 0.92, n_iso_contours)
        contours = surf_poly.contour(isosurfaces=iso_vals.tolist(), scalars="N_kN")
        if contours.n_points > 0:
            plotter.add_mesh(contours, color="#4A5568", line_width=1.4, opacity=0.60)
        if n_min < 0.0 < n_max:
            zero_contour = surf_poly.contour(isosurfaces=[0.0], scalars="N_kN")
            if zero_contour.n_points > 0:
                plotter.add_mesh(
                    zero_contour,
                    color="#1A202C",
                    line_width=3.2,
                    label="N = 0 (Pure Bending)",
                )

    if show_meridians:
        n_th = len(surface.thetas) - 1
        step_idx = max(1, int(round(meridian_step_deg / (360.0 / max(n_th, 1)))))
        for idx in range(0, n_th, step_idx):
            pts = np.column_stack(
                [surface.Mx_grid[idx], surface.My_grid[idx], surface.N_grid[idx] * sz]
            )
            plotter.add_mesh(pv.lines_from_points(pts), color="#718096", line_width=1.0, opacity=0.40)

    span_x = max(float(np.max(np.abs(surface.Mx_grid))), 100.0) * 1.08
    span_y = max(float(np.max(np.abs(surface.My_grid))), 100.0) * 1.08
    z_min_ax = float(np.min(surface.N_grid)) * 1.06 * sz
    z_max_ax = float(np.max(surface.N_grid)) * 1.06 * sz
    plotter.add_mesh(pv.Line((-span_x, 0, 0), (span_x, 0, 0)), color="#E53E3E", line_width=2.0)
    plotter.add_mesh(pv.Line((0, -span_y, 0), (0, span_y, 0)), color="#38A169", line_width=2.0)
    plotter.add_mesh(pv.Line((0, 0, z_min_ax), (0, 0, z_max_ax)), color="#3182CE", line_width=2.0)

    slice_colors = ["#D53F8C", "#DD6B20", "#805AD5", "#00B5D8"]
    for s_idx, sc in enumerate(slice_curves or []):
        if len(sc.N_kN) < 2:
            continue
        s_pts = np.column_stack([sc.Mx_kNm, sc.My_kNm, sc.N_kN * sz])
        plotter.add_mesh(
            pv.lines_from_points(s_pts),
            color=slice_colors[s_idx % len(slice_colors)],
            line_width=4.5,
            label=f"Slice alpha={sc.alpha_deg:.0f} deg",
        )

    summary_lines = [
        _vtk_safe_ascii(section_title),
        f"N_max = {surface.apex_top[2]:.1f} kN,  N_min = {surface.apex_bottom[2]:.1f} kN,  gamma_RE = {surface.gamma_RE:.2f}",
    ]
    if surface.axial_cap_kN is not None:
        summary_lines[-1] += f",  N_cap = {surface.axial_cap_kN:.1f} kN"

    if check_results:
        safe_pts = np.array([_scale_pt(r.demand_xyz, sz) for r in check_results if r.is_safe], dtype=np.float64).reshape(-1, 3)
        fail_pts = np.array([_scale_pt(r.demand_xyz, sz) for r in check_results if not r.is_safe], dtype=np.float64).reshape(-1, 3)

        if len(safe_pts) > 0:
            plotter.add_mesh(
                pv.PolyData(safe_pts),
                color="#2F855A",
                point_size=12.0,
                render_points_as_spheres=True,
                label=f"Safe Forces ({len(safe_pts)})",
            )
        if len(fail_pts) > 0:
            plotter.add_mesh(
                pv.PolyData(fail_pts),
                color="#E53E3E",
                point_size=16.0,
                render_points_as_spheres=True,
                label=f"Over-Limit ({len(fail_pts)})",
            )

        ranked = sorted(check_results, key=lambda r: r.dc_ratio, reverse=True)
        max_res = ranked[0]
        n_fail = len(fail_pts)
        overall = "PASS" if n_fail == 0 else f"FAIL ({n_fail}/{len(check_results)} over-limit)"
        summary_lines.append(
            _vtk_safe_ascii(
                f"Member Forces: {len(check_results)} cases,  Max D/C = {max_res.dc_ratio:.3f} ({max_res.force.case_id}),  {overall}"
            )
        )

        label_pts, label_texts = [], []
        for res in ranked[: max(0, show_critical_rays)]:
            o_s = _scale_pt(res.origin_xyz, sz)
            d_s = _scale_pt(res.demand_xyz, sz)
            c_s = _scale_pt(res.capacity_xyz, sz)
            ray_col = "#E53E3E" if not res.is_safe else "#D69E2E"
            plotter.add_mesh(pv.Line(o_s, d_s), color=ray_col, line_width=3.0)
            plotter.add_mesh(pv.Line(d_s, c_s), color="#2B6CB0", line_width=2.0, opacity=0.85)
            plotter.add_mesh(
                pv.PolyData(c_s.reshape(1, 3)),
                color="#2B6CB0",
                point_size=10.0,
                render_points_as_spheres=True,
            )
            label_pts.append(d_s)
            label_texts.append(
                _vtk_safe_ascii(
                    f"{res.force.case_id} (D/C={res.dc_ratio:.2f})\n"
                    f"N={res.force.N_kN:.0f}, Mx={res.force.Mx_kNm:.0f}, My={res.force.My_kNm:.0f}"
                )
            )

        if label_pts:
            plotter.add_point_labels(
                np.array(label_pts, dtype=np.float64),
                label_texts,
                font_size=10,
                point_size=1,
                shape_opacity=0.86,
                text_color="#1A202C",
                shape_color="#EDF2F7",
                always_visible=True,
            )

    # Match scene bounds exactly so PyVista's update_bounds_axes() preserves true N (kN) ranges
    sb = plotter.bounds
    bx0, bx1, by0, by1 = float(sb[0]), float(sb[1]), float(sb[2]), float(sb[3])
    bz0_s, bz1_s = float(sb[4]), float(sb[5])
    bz0, bz1 = bz0_s / sz, bz1_s / sz

    cube_axes = plotter.show_bounds(
        bounds=[bx0, bx1, by0, by1, bz0_s, bz1_s],
        axes_ranges=[bx0, bx1, by0, by1, bz0, bz1],
        grid="back",
        location="outer",
        xtitle="Mx (kN*m)",
        ytitle="My (kN*m)",
        ztitle="N (kN)",
        color=txt_color,
        font_size=11,
        use_3d_text=False,
    )
    if hasattr(cube_axes, "UseBoundsOff"):
        cube_axes.UseBoundsOff()
    if hasattr(cube_axes, "x_axis_range"):
        cube_axes.x_axis_range = (bx0, bx1)
        cube_axes.y_axis_range = (by0, by1)
        cube_axes.z_axis_range = (bz0, bz1)
    # Lock ranges against PyVista's pre-render update_bounds_axes() overwrite
    orig_update = getattr(cube_axes, "update_bounds", None)
    if orig_update is not None:
        def _locked_update_bounds(bounds):
            orig_update(bounds)
            if hasattr(cube_axes, "UseBoundsOff"):
                cube_axes.UseBoundsOff()
            cube_axes.x_axis_range = (float(bounds[0]), float(bounds[1]))
            cube_axes.y_axis_range = (float(bounds[2]), float(bounds[3]))
            cube_axes.z_axis_range = (float(bounds[4]) / sz, float(bounds[5]) / sz)
        cube_axes.update_bounds = _locked_update_bounds
    plotter.add_text(
        "\n".join(summary_lines),
        position=(0.015, 0.90),
        viewport=True,
        font_size=10,
        color=txt_color,
    )
    try:
        plotter.add_legend(
            loc="upper right",
            bcolor=(0.96, 0.97, 0.98),
            border=True,
            size=(0.21, 0.22),
            face="line",
        )
    except ValueError:
        pass
    plotter.add_axes()

    cx = 0.5 * (bx0 + bx1)
    cy = 0.5 * (by0 + by1)
    cz = 0.5 * (bz0 + bz1) * sz
    diag = float(np.linalg.norm([bx1 - bx0, by1 - by0, (bz1 - bz0) * sz]))
    dist = max(diag * 1.90, 100.0)
    az = np.radians(40.0)
    el = np.radians(20.0)
    cam_pos = (
        cx + dist * np.cos(el) * np.cos(az),
        cy + dist * np.cos(el) * np.sin(az),
        cz + dist * np.sin(el),
    )
    plotter.camera_position = [cam_pos, (cx, cy, cz), (0.0, 0.0, 1.0)]

    if export_html_path is not None:
        Path(export_html_path).parent.mkdir(parents=True, exist_ok=True)
        plotter.export_html(str(export_html_path))

    if screenshot_path is not None:
        Path(screenshot_path).parent.mkdir(parents=True, exist_ok=True)
        plotter.show(screenshot=str(screenshot_path), auto_close=off_screen)
    elif not off_screen:
        plotter.show()
    else:
        plotter.close()

    return plotter
