"""Analytical Green's theorem 3D P-M-M solver and 3D ray-casting D/C checker."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np
from scipy.optimize import brentq, root

from .materials import GB50010Concrete, RebarGroup
from .section_gmsh import compute_section_properties
from .forces_extractor import MemberForce

_GL4_X, _GL4_W = np.polynomial.legendre.leggauss(4)
_GL4_S = 0.5 * (_GL4_X + 1.0)
_GL4_SW = 0.5 * _GL4_W


@dataclass
class PMMSurface:
    """Structured 3D P-M-M interaction surface (Mx in kN·m, My in kN·m, N in kN)."""
    N_grid: np.ndarray      # (N_theta + 1, N_lam)
    Mx_grid: np.ndarray     # (N_theta + 1, N_lam)
    My_grid: np.ndarray     # (N_theta + 1, N_lam)
    thetas: np.ndarray      # (N_theta + 1,)
    lambdas: np.ndarray     # (N_lam,)
    gamma_RE: float = 1.0
    axial_cap_kN: Optional[float] = None

    @property
    def apex_top(self) -> np.ndarray:
        return np.array([
            float(np.mean(self.Mx_grid[:, 0])),
            float(np.mean(self.My_grid[:, 0])),
            float(np.mean(self.N_grid[:, 0])),
        ], dtype=np.float64)

    @property
    def apex_bottom(self) -> np.ndarray:
        return np.array([
            float(np.mean(self.Mx_grid[:, -1])),
            float(np.mean(self.My_grid[:, -1])),
            float(np.mean(self.N_grid[:, -1])),
        ], dtype=np.float64)

    def to_triangulated_mesh(self) -> Tuple[np.ndarray, np.ndarray]:
        nt, nl = self.N_grid.shape
        n_ring = nt - 1
        pts = np.stack(
            [self.Mx_grid[:n_ring], self.My_grid[:n_ring], self.N_grid[:n_ring]],
            axis=-1,
        ).reshape(-1, 3)

        tris: List[Tuple[int, int, int]] = []
        for i in range(n_ring):
            i_next = (i + 1) % n_ring
            for j in range(nl - 1):
                v00 = i * nl + j
                v10 = i_next * nl + j
                v11 = i_next * nl + (j + 1)
                v01 = i * nl + (j + 1)
                tris.append((v00, v10, v11))
                tris.append((v00, v11, v01))

        top_r = np.hypot(
            self.Mx_grid[:n_ring, 0] - self.apex_top[0],
            self.My_grid[:n_ring, 0] - self.apex_top[1],
        )
        if float(np.max(top_r)) > 1e-3:
            center_idx = len(pts)
            pts = np.vstack([pts, self.apex_top[None, :]])
            for i in range(n_ring):
                i_next = (i + 1) % n_ring
                tris.append((center_idx, i_next * nl, i * nl))

        return pts, np.array(tris, dtype=np.int64)

    def extract_iso_n_contours(self, n_levels: int = 9, include_zero: bool = True) -> List[Dict[str, Any]]:
        """Extract horizontal iso-N contour loops across meridians (exact linear interpolation)."""
        n_min = float(np.min(self.N_grid))
        n_max = float(np.max(self.N_grid))
        levels = list(np.linspace(n_min * 0.90, n_max * 0.90, n_levels))
        if include_zero and (n_min < 0.0 < n_max):
            levels.append(0.0)
        # Deduplicate & sort
        levels = sorted({round(float(lv), 2) for lv in levels})

        n_ring = len(self.thetas) - 1
        contours = []
        for lv in levels:
            loop_pts = []
            for i in range(n_ring):
                n_row = self.N_grid[i]
                mx_row = self.Mx_grid[i]
                my_row = self.My_grid[i]
                # Find crossing along monotonically decreasing N(lam)
                for j in range(len(n_row) - 1):
                    n1, n2 = n_row[j], n_row[j + 1]
                    if (n1 >= lv >= n2) or (n2 >= lv >= n1):
                        denom = n2 - n1
                        t = 0.0 if abs(denom) < 1e-12 else (lv - n1) / denom
                        mx = float(mx_row[j] + t * (mx_row[j + 1] - mx_row[j]))
                        my = float(my_row[j] + t * (my_row[j + 1] - my_row[j]))
                        loop_pts.append([mx, my, float(lv)])
                        break
            if len(loop_pts) >= 3:
                loop_pts.append(loop_pts[0])  # Close ring
                contours.append({"N_kN": float(lv), "is_zero": abs(lv) < 1e-6, "points": loop_pts})
        return contours


@dataclass
class PMMSliceCurve:
    """Exact P-M curve along a specified bending moment direction angle alpha."""
    alpha_deg: float
    N_kN: np.ndarray
    Mx_kNm: np.ndarray
    My_kNm: np.ndarray
    M_alpha_kNm: np.ndarray


@dataclass
class DemandCheckResult:
    """Verification result for one member internal force state against the 3D PMM surface."""
    force: MemberForce
    dc_ratio: float
    is_safe: bool
    mode: str
    origin_xyz: np.ndarray      # [Mx0, My0, N0]
    demand_xyz: np.ndarray      # [Mxd, Myd, Nd]
    capacity_xyz: np.ndarray    # [Mxc, Myc, Nc]
    status: str


def _ray_mesh_intersect_mt(
    origin: np.ndarray,
    direction: np.ndarray,
    v0: np.ndarray,
    v1: np.ndarray,
    v2: np.ndarray,
    eps: float = 1e-10,
    use_farthest: bool = False,
) -> Optional[float]:
    """Vectorized Möller–Trumbore ray-triangle intersection."""
    e1 = v1 - v0
    e2 = v2 - v0
    h = np.cross(direction, e2)
    a = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(a) > eps
    if not np.any(valid):
        return None

    f = np.zeros_like(a)
    f[valid] = 1.0 / a[valid]
    s = origin - v0
    u = f * np.einsum("ij,ij->i", s, h)
    valid &= (u >= -1e-7) & (u <= 1.0 + 1e-7)
    if not np.any(valid):
        return None

    q = np.cross(s, e1)
    v = f * np.einsum("j,ij->i", direction, q)
    valid &= (v >= -1e-7) & ((u + v) <= 1.0 + 1e-7)
    if not np.any(valid):
        return None

    t = f * np.einsum("ij,ij->i", e2, q)
    valid &= t > eps
    if not np.any(valid):
        return None
    return float(np.max(t[valid]) if use_farthest else np.min(t[valid]))


def _is_point_inside_closed_mesh(
    pt: np.ndarray, v0: np.ndarray, v1: np.ndarray, v2: np.ndarray
) -> bool:
    """Quick star-domain enclosure test: all 6 axis rays must intersect the surface."""
    dirs = (
        np.array([1.0, 0.0, 0.0]),
        np.array([-1.0, 0.0, 0.0]),
        np.array([0.0, 1.0, 0.0]),
        np.array([0.0, -1.0, 0.0]),
        np.array([0.0, 0.0, 1.0]),
        np.array([0.0, 0.0, -1.0]),
    )
    for d in dirs:
        t = _ray_mesh_intersect_mt(pt, d, v0, v1, v2)
        if t is None or t <= 1e-6:
            return False
    return True


class GreenPMMSolver:
    """Analytical Green's theorem 3D P-M-M solver per GB/T 50010-2010 (2024)."""

    def __init__(
        self,
        boundary_edges: np.ndarray,
        concrete: GB50010Concrete,
        rebars: RebarGroup,
        use_plastic_centroid: bool = False,
        gamma_RE: float = 1.0,
        axial_cap_factor: Optional[float] = None,
    ) -> None:
        self.concrete = concrete
        self.rebars = rebars
        self.gamma_RE = float(gamma_RE)
        self.axial_cap_factor = axial_cap_factor

        area, geom_c, Ix, Iy, Ixy = compute_section_properties(boundary_edges)
        self.area = area
        self.geom_centroid = geom_c
        self.Ix = Ix
        self.Iy = Iy
        self.Ixy = Ixy

        if use_plastic_centroid and len(rebars.areas) > 0:
            fc_A = concrete.fc * area
            sig_s0 = float(rebars.stress(np.array([concrete.eps0]))[0])
            net_s_w = (sig_s0 - concrete.fc) * rebars.areas
            denom_pc = fc_A + float(np.sum(net_s_w))
            if abs(denom_pc) > 1e-9:
                ref = (
                    fc_A * geom_c + np.sum(net_s_w[:, None] * rebars.xy, axis=0)
                ) / denom_pc
            else:
                ref = geom_c
        else:
            ref = geom_c

        self.ref_origin = ref
        self.raw_edges = np.asarray(boundary_edges, dtype=np.float64)
        self.edges = self.raw_edges - ref[None, None, :]
        self.rebar_xy = rebars.xy - ref[None, :]

    @staticmethod
    def _clip_edges_v(
        u1: np.ndarray,
        v1: np.ndarray,
        u2: np.ndarray,
        v2: np.ndarray,
        v_low: float,
        v_high: float,
    ) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        dv = v2 - v1
        valid = np.abs(dv) > 1e-12
        if not np.any(valid):
            return None
        u1, v1, u2, v2, dv = u1[valid], v1[valid], u2[valid], v2[valid], dv[valid]

        sa = (v_low - v1) / dv
        sb = (v_high - v1) / dv
        s_min = np.maximum(0.0, np.minimum(sa, sb))
        s_max = np.minimum(1.0, np.maximum(sa, sb))
        keep = s_max > (s_min + 1e-12)
        if not np.any(keep):
            return None

        s_min, s_max = s_min[keep], s_max[keep]
        du = u2[keep] - u1[keep]
        dv_k = dv[keep]
        return (
            u1[keep] + s_min * du,
            v1[keep] + s_min * dv_k,
            u1[keep] + s_max * du,
            v1[keep] + s_max * dv_k,
        )

    @staticmethod
    def _integrate_const_edges(
        u1: np.ndarray, v1: np.ndarray, u2: np.ndarray, v2: np.ndarray, sigma_const: float
    ) -> Tuple[float, float, float]:
        dv = v2 - v1
        N = sigma_const * float(np.sum(dv * 0.5 * (u1 + u2)))
        Mu = sigma_const * float(
            np.sum((dv / 6.0) * (2.0 * u1 * v1 + u1 * v2 + u2 * v1 + 2.0 * u2 * v2))
        )
        Mv = sigma_const * float(np.sum((dv / 6.0) * (u1 * u1 + u1 * u2 + u2 * u2)))
        return N, Mu, Mv

    def _integrate_parabolic_edges(
        self,
        u1: np.ndarray,
        v1: np.ndarray,
        u2: np.ndarray,
        v2: np.ndarray,
        vb: float,
        L: float,
    ) -> Tuple[float, float, float]:
        fc = self.concrete.fc
        n = self.concrete.n
        N_c, Mu_c, Mv_c = self._integrate_const_edges(u1, v1, u2, v2, fc)

        t1 = np.clip((vb - v1) / L, 0.0, 1.0)
        t2 = np.clip((vb - v2) / L, 0.0, 1.0)
        dt = t2 - t1

        N_sub, Mu_sub, Mv_sub = 0.0, 0.0, 0.0

        m_ana = np.abs(dt) >= 1e-4
        if np.any(m_ana):
            ua1, ua2 = u1[m_ana], u2[m_ana]
            ta1, ta2, dta = t1[m_ana], t2[m_ana], dt[m_ana]
            B = (ua2 - ua1) / dta
            A = ua1 - B * ta1

            I0 = (np.power(ta2, n + 1.0) - np.power(ta1, n + 1.0)) / (n + 1.0)
            I1 = (np.power(ta2, n + 2.0) - np.power(ta1, n + 2.0)) / (n + 2.0)
            I2 = (np.power(ta2, n + 3.0) - np.power(ta1, n + 3.0)) / (n + 3.0)

            N_sub += -fc * L * float(np.sum(A * I0 + B * I1))
            Mu_sub += -fc * L * float(np.sum(A * vb * I0 + (B * vb - A * L) * I1 - B * L * I2))
            Mv_sub += -0.5 * fc * L * float(np.sum(A * A * I0 + 2.0 * A * B * I1 + B * B * I2))

        m_gl = ~m_ana
        if np.any(m_gl):
            ug1, vg1, ug2, vg2 = u1[m_gl], v1[m_gl], u2[m_gl], v2[m_gl]
            dvg = (vg2 - vg1)[:, None]
            us = ug1[:, None] + _GL4_S[None, :] * (ug2 - ug1)[:, None]
            vs = vg1[:, None] + _GL4_S[None, :] * dvg
            ts = np.clip((vb - vs) / L, 0.0, 1.0)
            sig_sub = fc * np.power(ts, n)
            w = _GL4_SW[None, :] * dvg

            N_sub += float(np.sum(w * us * sig_sub))
            Mu_sub += float(np.sum(w * us * vs * sig_sub))
            Mv_sub += float(np.sum(w * 0.5 * us * us * sig_sub))

        return N_c - N_sub, Mu_c - Mu_sub, Mv_c - Mv_sub

    def evaluate_state(
        self,
        theta: float,
        phi: float,
        v0: float,
        eps_uniform: Optional[float] = None,
    ) -> Tuple[float, float, float]:
        c, s = math.cos(theta), math.sin(theta)
        x1, y1 = self.edges[:, 0, 0], self.edges[:, 0, 1]
        x2, y2 = self.edges[:, 1, 0], self.edges[:, 1, 1]
        u1 = x1 * s - y1 * c
        v1 = x1 * c + y1 * s
        u2 = x2 * s - y2 * c
        v2 = x2 * c + y2 * s

        Nc, Mc_u, Mc_v = 0.0, 0.0, 0.0
        if eps_uniform is not None:
            sig_u = float(self.concrete.stress(np.array([eps_uniform]))[0])
            if sig_u > 0.0:
                Nc, Mc_u, Mc_v = self._integrate_const_edges(u1, v1, u2, v2, sig_u)
        else:
            va = v0
            L = self.concrete.eps0 / phi
            vb = v0 + L

            seg1 = self._clip_edges_v(u1, v1, u2, v2, va, vb)
            if seg1 is not None:
                n1, mu1, mv1 = self._integrate_parabolic_edges(*seg1, vb=vb, L=L)
                Nc += n1
                Mc_u += mu1
                Mc_v += mv1

            seg2 = self._clip_edges_v(u1, v1, u2, v2, vb, 1e30)
            if seg2 is not None:
                n2, mu2, mv2 = self._integrate_const_edges(*seg2, sigma_const=self.concrete.fc)
                Nc += n2
                Mc_u += mu2
                Mc_v += mv2

        Mc_x = -Mc_v * c + Mc_u * s
        Mc_y = Mc_v * s + Mc_u * c

        if len(self.rebar_xy) > 0:
            rx, ry = self.rebar_xy[:, 0], self.rebar_xy[:, 1]
            if eps_uniform is not None:
                eps_s = np.full(len(rx), eps_uniform, dtype=np.float64)
            else:
                vr = rx * c + ry * s
                eps_s = phi * (vr - v0)
            sig_s = self.rebars.stress(eps_s)
            sig_c_deduct = self.concrete.stress(eps_s)
            F_s = (sig_s - sig_c_deduct) * self.rebars.areas
            Ns = float(np.sum(F_s))
            Ms_x = float(np.sum(F_s * ry))
            Ms_y = float(np.sum(F_s * rx))
        else:
            Ns = Ms_x = Ms_y = 0.0

        inv_re = 1.0 / self.gamma_RE
        return (
            (Nc + Ns) * 1e-3 * inv_re,
            (Mc_x + Ms_x) * 1e-6 * inv_re,
            (Mc_y + Ms_y) * 1e-6 * inv_re,
        )

    def strain_state_from_lambda(
        self, theta: float, lam: float
    ) -> Tuple[float, float, Optional[float]]:
        c, s = math.cos(theta), math.sin(theta)
        v_conc = self.edges[:, 0, 0] * c + self.edges[:, 0, 1] * s
        v_max = float(np.max(v_conc))
        v_min_c = float(np.min(v_conc))
        if len(self.rebar_xy) > 0:
            v_rebar = self.rebar_xy[:, 0] * c + self.rebar_xy[:, 1] * s
            v_min_s = float(np.min(v_rebar))
        else:
            v_min_s = v_min_c

        eps0 = self.concrete.eps0
        eps_cu = self.concrete.eps_cu
        eps_tu = self.rebars.eps_tu

        lam = float(np.clip(lam, 0.0, 3.0))
        if lam <= 1e-12:
            return 0.0, 0.0, eps0
        if lam >= 3.0 - 1e-12:
            return 0.0, 0.0, -eps_tu

        if lam <= 1.0:
            v_C = v_max - (1.0 - eps0 / eps_cu) * (v_max - v_min_c)
            eps_bot = eps0 * (1.0 - lam)
            phi = (eps0 - eps_bot) / max(v_C - v_min_c, 1e-9)
            v0 = v_C - eps0 / phi
            return phi, v0, None
        elif lam <= 2.0:
            t = lam - 1.0
            eps_s_start = eps_cu * (v_min_s - v_min_c) / max(v_max - v_min_c, 1e-9)
            eps_s = eps_s_start + t * (-eps_tu - eps_s_start)
            phi = (eps_cu - eps_s) / max(v_max - v_min_s, 1e-9)
            v0 = v_max - eps_cu / phi
            return phi, v0, None
        else:
            t = lam - 2.0
            eps_top = eps_cu + t * (-eps_tu - eps_cu)
            phi = (eps_top - (-eps_tu)) / max(v_max - v_min_s, 1e-9)
            v0 = v_max - eps_top / phi
            return phi, v0, None

    def generate_3d_pmm_surface(self, n_theta: int = 72, n_seg: int = 14) -> PMMSurface:
        thetas = np.linspace(0.0, 2.0 * math.pi, n_theta + 1)
        l1 = np.linspace(0.0, 1.0, n_seg, endpoint=False)
        l2 = 1.0 + np.power(np.linspace(0.0, 1.0, n_seg * 2, endpoint=False), 1.3)
        l3 = np.linspace(2.0, 3.0, n_seg + 1)
        lambdas = np.concatenate([l1, l2, l3])

        N_grid = np.zeros((len(thetas), len(lambdas)), dtype=np.float64)
        Mx_grid = np.zeros_like(N_grid)
        My_grid = np.zeros_like(N_grid)

        for i, th in enumerate(thetas):
            for j, lam in enumerate(lambdas):
                phi, v0, eps_u = self.strain_state_from_lambda(th, lam)
                N_grid[i, j], Mx_grid[i, j], My_grid[i, j] = self.evaluate_state(th, phi, v0, eps_u)

        cap_kN = None
        if self.axial_cap_factor is not None:
            N_pure_comp = float(np.mean(N_grid[:, 0]))
            cap_kN = N_pure_comp * float(self.axial_cap_factor)
            for i in range(len(thetas)):
                above = N_grid[i] > cap_kN
                if np.any(above) and not np.all(above):
                    idx = int(np.argmax(~above))
                    if idx > 0:
                        N1, N2 = N_grid[i, idx - 1], N_grid[i, idx]
                        frac = (cap_kN - N2) / max(N1 - N2, 1e-12)
                        mx_c = Mx_grid[i, idx] + frac * (Mx_grid[i, idx - 1] - Mx_grid[i, idx])
                        my_c = My_grid[i, idx] + frac * (My_grid[i, idx - 1] - My_grid[i, idx])
                        N_grid[i, :idx] = cap_kN
                        Mx_grid[i, :idx] = mx_c
                        My_grid[i, :idx] = my_c

        return PMMSurface(
            N_grid=N_grid,
            Mx_grid=Mx_grid,
            My_grid=My_grid,
            thetas=thetas,
            lambdas=lambdas,
            gamma_RE=self.gamma_RE,
            axial_cap_kN=cap_kN,
        )

    def _eval_at_theta_lam(self, theta: float, lam: float) -> Tuple[float, float, float]:
        phi, v0, eps_u = self.strain_state_from_lambda(theta, lam)
        return self.evaluate_state(theta, phi, v0, eps_u)

    def _solve_lambda_for_N(
        self,
        theta: float,
        target_N: float,
        N_max: Optional[float] = None,
        N_min: Optional[float] = None,
    ) -> Tuple[float, float, float, float]:
        """Solve N(theta, lam) = target_N monotonically for lam in [0, 3] via brentq."""
        if N_max is None:
            N_max = self._eval_at_theta_lam(theta, 0.0)[0]
        if N_min is None:
            N_min = self._eval_at_theta_lam(theta, 3.0)[0]
        if target_N >= N_max - 1e-9:
            N_v, Mx_v, My_v = self._eval_at_theta_lam(theta, 0.0)
            return 0.0, N_v, Mx_v, My_v
        if target_N <= N_min + 1e-9:
            N_v, Mx_v, My_v = self._eval_at_theta_lam(theta, 3.0)
            return 3.0, N_v, Mx_v, My_v

        def f_lam(lam_val: float) -> float:
            return self._eval_at_theta_lam(theta, lam_val)[0] - target_N

        lam_opt = float(brentq(f_lam, 0.0, 3.0, xtol=1e-9, rtol=1e-9, maxiter=80))
        N_v, Mx_v, My_v = self._eval_at_theta_lam(theta, lam_opt)
        return lam_opt, N_v, Mx_v, My_v

    def solve_for_moment_angle(
        self,
        alpha_rad: float,
        target_N: float,
        init_theta: Optional[float] = None,
        init_lam: float = 1.35,
    ) -> dict:
        """
        Robustly solve for the PMM surface point at axial force `target_N` whose
        moment vector points strictly along direction `alpha_rad` (M_alpha >= 0).
        Uses nested 1D brentq (lam in [0, 3], then theta bracketed on [0, 2*pi])
        so convergence is guaranteed whenever the ray intersects the iso-N loop.
        """
        ca, sa = math.cos(alpha_rad), math.sin(alpha_rad)
        N_max = self._eval_at_theta_lam(0.0, 0.0)[0]
        N_min = self._eval_at_theta_lam(0.0, 3.0)[0]

        if target_N > N_max + 1e-6 or target_N < N_min - 1e-6:
            return {
                "success": False,
                "N_kN": target_N,
                "Mx_kNm": 0.0,
                "My_kNm": 0.0,
                "M_alpha_kNm": -1.0,
                "neutral_axis_angle_deg": 0.0,
                "lambda": float(init_lam),
            }

        def eval_theta(th: float) -> Tuple[float, float, float, float, float, float]:
            lam_v, N_v, Mx_v, My_v = self._solve_lambda_for_N(th, target_N, N_max=N_max, N_min=N_min)
            perp = Mx_v * sa - My_v * ca
            m_al = Mx_v * ca + My_v * sa
            return perp, m_al, lam_v, N_v, Mx_v, My_v

        # 1) Fast local bracket around init_theta (for continuation along slices)
        th_seed = (math.pi / 2.0 - alpha_rad) if init_theta is None else float(init_theta)
        bracket: Optional[Tuple[float, float]] = None
        for half_w in (0.12, 0.35, 0.75):
            ta, tb = th_seed - half_w, th_seed + half_w
            pa, ma, *_ = eval_theta(ta)
            pb, mb, *_ = eval_theta(tb)
            if pa * pb <= 0.0 and (ma > -1e-6 or mb > -1e-6):
                pm, mm, *_ = eval_theta(0.5 * (ta + tb))
                if mm >= -1e-3:
                    bracket = (ta, tb)
                    break

        # 2) Global 24-sector scan over [0, 2*pi] if local bracket missed
        if bracket is None:
            n_scan = 24
            scan_ths = np.linspace(0.0, 2.0 * math.pi, n_scan + 1)
            scan_vals = [eval_theta(float(th)) for th in scan_ths[:-1]]
            scan_vals.append(scan_vals[0])
            best_m = -1e30
            for k in range(n_scan):
                pa, ma = scan_vals[k][0], scan_vals[k][1]
                pb, mb = scan_vals[k + 1][0], scan_vals[k + 1][1]
                if pa * pb <= 0.0:
                    th_a, th_b = float(scan_ths[k]), float(scan_ths[k + 1])
                    pm, mm, *_ = eval_theta(0.5 * (th_a + th_b))
                    if max(ma, mb, mm) > 0.0 and mm > best_m:
                        best_m = mm
                        bracket = (th_a, th_b)

        if bracket is None:
            return {
                "success": False,
                "N_kN": target_N,
                "Mx_kNm": 0.0,
                "My_kNm": 0.0,
                "M_alpha_kNm": -1.0,
                "neutral_axis_angle_deg": math.degrees(th_seed) % 360.0,
                "lambda": float(init_lam),
            }

        th_opt = float(
            brentq(lambda t: eval_theta(t)[0], bracket[0], bracket[1], xtol=1e-7, rtol=1e-7, maxiter=60)
        )
        perp_v, M_alpha, lam_opt, N_v, Mx_v, My_v = eval_theta(th_opt)
        ok = abs(perp_v) <= max(1e-2, 1e-4 * abs(M_alpha)) and M_alpha >= -1e-3
        return {
            "success": bool(ok),
            "N_kN": N_v,
            "Mx_kNm": Mx_v,
            "My_kNm": My_v,
            "M_alpha_kNm": M_alpha,
            "neutral_axis_angle_deg": math.degrees(th_opt) % 360.0,
            "lambda": lam_opt,
        }

    def compute_moment_angle_slice(self, alpha_deg: float, n_points: int = 29) -> PMMSliceCurve:
        alpha_rad = math.radians(alpha_deg)
        N_max, Mx_top, My_top = self.evaluate_state(0.0, 0.0, 0.0, self.concrete.eps0)
        N_min, Mx_bot, My_bot = self.evaluate_state(0.0, 0.0, 0.0, -self.rebars.eps_tu)
        has_cap = self.axial_cap_factor is not None
        N_max_eff = N_max * float(self.axial_cap_factor) if has_cap else N_max

        N_targets = np.linspace(N_min * 0.98, N_max_eff * (1.0 if has_cap else 0.98), n_points)
        Ns: List[float] = []
        Mxs: List[float] = []
        Mys: List[float] = []
        Mas: List[float] = []

        # Include exact tension apex if it lies on the N-axis (or very close)
        if math.hypot(Mx_bot, My_bot) < 1e-2:
            Ns.append(N_min)
            Mxs.append(Mx_bot)
            Mys.append(My_bot)
            Mas.append(0.0)

        last_th: Optional[float] = math.pi / 2.0 - alpha_rad
        last_lam = 2.4

        for target_N in N_targets:
            res = self.solve_for_moment_angle(
                alpha_rad, float(target_N), init_theta=last_th, init_lam=last_lam
            )
            if res["success"]:
                Ns.append(res["N_kN"])
                Mxs.append(res["Mx_kNm"])
                Mys.append(res["My_kNm"])
                Mas.append(res["M_alpha_kNm"])
                last_th = math.radians(res["neutral_axis_angle_deg"])
                last_lam = res["lambda"]

        # Close to compression apex / axial cap center if on N-axis (or on flat cap)
        if has_cap:
            Ns.append(N_max_eff)
            Mxs.append(0.0 if math.hypot(Mx_top, My_top) < 1e-2 else Mx_top)
            Mys.append(0.0 if math.hypot(Mx_top, My_top) < 1e-2 else My_top)
            Mas.append(0.0)
        elif math.hypot(Mx_top, My_top) < 1e-2:
            Ns.append(N_max_eff)
            Mxs.append(Mx_top)
            Mys.append(My_top)
            Mas.append(0.0)

        return PMMSliceCurve(
            alpha_deg=alpha_deg,
            N_kN=np.array(Ns, dtype=np.float64),
            Mx_kNm=np.array(Mxs, dtype=np.float64),
            My_kNm=np.array(Mys, dtype=np.float64),
            M_alpha_kNm=np.array(Mas, dtype=np.float64),
        )

    @staticmethod
    def check_member_forces(
        surface: PMMSurface,
        forces: Sequence[MemberForce],
        mode: str = "radial_3d",
    ) -> List[DemandCheckResult]:
        if mode not in ("radial_3d", "constant_N"):
            raise ValueError(f"Unsupported mode '{mode}'. Use 'radial_3d' or 'constant_N'.")

        verts, faces = surface.to_triangulated_mesh()
        v0 = verts[faces[:, 0]]
        v1 = verts[faces[:, 1]]
        v2 = verts[faces[:, 2]]

        top = surface.apex_top
        bot = surface.apex_bottom
        denom = max(top[2] - bot[2], 1e-9)
        frac_zero = np.clip((0.0 - bot[2]) / denom, 0.0, 1.0)
        center_zero = bot + frac_zero * (top - bot)
        center_zero[2] = 0.0

        # Prefer true engineering origin (0, 0, 0) for radial_3d whenever it lies inside the surface
        zero_pt = np.zeros(3, dtype=np.float64)
        radial_origin = zero_pt if _is_point_inside_closed_mesh(zero_pt, v0, v1, v2) else center_zero

        results: List[DemandCheckResult] = []
        for f in forces:
            demand = np.array([f.Mx_kNm, f.My_kNm, f.N_kN], dtype=np.float64)

            if mode == "radial_3d":
                origin = radial_origin.copy()
                vec = demand - origin
                if float(np.linalg.norm(vec)) < 1e-9:
                    results.append(
                        DemandCheckResult(
                            force=f, dc_ratio=0.0, is_safe=True, mode=mode,
                            origin_xyz=origin, demand_xyz=demand, capacity_xyz=origin,
                            status="PASS (Zero Demand)",
                        )
                    )
                    continue
                t_hit = _ray_mesh_intersect_mt(origin, vec, v0, v1, v2, use_farthest=True)
                if t_hit is None or t_hit <= 0.0:
                    dc = float("inf")
                    cap = origin.copy()
                    status = "FAIL (Ray Miss / Outside)"
                else:
                    dc = 1.0 / t_hit
                    cap = origin + t_hit * vec
                    status = "PASS" if dc <= 1.0 + 1e-6 else "FAIL (Over-Limit)"
                results.append(
                    DemandCheckResult(
                        force=f, dc_ratio=dc, is_safe=(dc <= 1.0 + 1e-6), mode=mode,
                        origin_xyz=origin, demand_xyz=demand, capacity_xyz=cap,
                        status=status,
                    )
                )
            else:
                if f.N_kN > top[2] + 1e-6:
                    dc = f.N_kN / max(top[2], 1e-9)
                    results.append(
                        DemandCheckResult(
                            force=f, dc_ratio=dc, is_safe=False, mode=mode,
                            origin_xyz=top.copy(), demand_xyz=demand, capacity_xyz=top.copy(),
                            status="FAIL (Axial Compression Exceeded)",
                        )
                    )
                    continue
                if f.N_kN < bot[2] - 1e-6:
                    dc = abs(f.N_kN) / max(abs(bot[2]), 1e-9)
                    results.append(
                        DemandCheckResult(
                            force=f, dc_ratio=dc, is_safe=False, mode=mode,
                            origin_xyz=bot.copy(), demand_xyz=demand, capacity_xyz=bot.copy(),
                            status="FAIL (Axial Tension Exceeded)",
                        )
                    )
                    continue

                frac_n = np.clip((f.N_kN - bot[2]) / denom, 0.0, 1.0)
                origin = bot + frac_n * (top - bot)
                origin[2] = f.N_kN
                vec = demand - origin
                if float(np.linalg.norm(vec)) < 1e-9:
                    results.append(
                        DemandCheckResult(
                            force=f, dc_ratio=0.0, is_safe=True, mode=mode,
                            origin_xyz=origin, demand_xyz=demand, capacity_xyz=origin,
                            status="PASS (Pure Axial Within Limit)",
                        )
                    )
                    continue

                t_hit = _ray_mesh_intersect_mt(origin, vec, v0, v1, v2, use_farthest=True)
                if t_hit is None or t_hit <= 0.0:
                    dc = float("inf")
                    cap = origin.copy()
                    status = "FAIL (Outside Envelope)"
                else:
                    dc = 1.0 / t_hit
                    cap = origin + t_hit * vec
                    status = "PASS" if dc <= 1.0 + 1e-6 else "FAIL (Moment Over-Limit)"
                results.append(
                    DemandCheckResult(
                        force=f, dc_ratio=dc, is_safe=(dc <= 1.0 + 1e-6), mode=mode,
                        origin_xyz=origin, demand_xyz=demand, capacity_xyz=cap,
                        status=status,
                    )
                )
        return results
