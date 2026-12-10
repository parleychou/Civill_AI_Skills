"""GB/T 50010-2010 (2024 edition) concrete and reinforcing steel material models."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple
import numpy as np

# GB/T 50010-2010 Table 4.1.4-1: grade -> (fcu_k [MPa], fc [MPa])
GB50010_CONCRETE_TABLE: Dict[str, Tuple[float, float]] = {
    "C15": (15.0, 7.2),
    "C20": (20.0, 9.6),
    "C25": (25.0, 11.9),
    "C30": (30.0, 14.3),
    "C35": (35.0, 16.7),
    "C40": (40.0, 19.1),
    "C45": (45.0, 21.1),
    "C50": (50.0, 23.1),
    "C55": (55.0, 25.3),
    "C60": (60.0, 27.5),
    "C65": (65.0, 29.7),
    "C70": (70.0, 31.8),
    "C75": (75.0, 33.8),
    "C80": (80.0, 35.9),
}

# GB/T 50010-2010 (2024) Table 4.2.3-1: grade -> (fy [MPa], fy_prime [MPa], Es [MPa])
GB50010_REBAR_TABLE: Dict[str, Tuple[float, float, float]] = {
    "HPB300": (270.0, 270.0, 2.1e5),
    "HRB335": (300.0, 300.0, 2.0e5),
    "HRB400": (360.0, 360.0, 2.0e5),
    "HRB400E": (360.0, 360.0, 2.0e5),
    "HRBF400": (360.0, 360.0, 2.0e5),
    "HRBF400E": (360.0, 360.0, 2.0e5),
    "RRB400": (360.0, 360.0, 2.0e5),
    "HRB500": (435.0, 410.0, 2.0e5),
    "HRB500E": (435.0, 410.0, 2.0e5),
    "HRBF500": (435.0, 410.0, 2.0e5),
    "HRBF500E": (435.0, 410.0, 2.0e5),
}


@dataclass
class GB50010Concrete:
    """GB/T 50010-2010 (2024) uniaxial compression stress-strain model (compression positive)."""
    fcu_k: float
    fc: float
    grade: str = "Custom"

    def __post_init__(self) -> None:
        self.fcu_k = float(self.fcu_k)
        self.fc = float(self.fc)
        self.n: float = min(2.0, 2.0 - (self.fcu_k - 50.0) / 60.0)
        self.eps0: float = max(0.002, 0.002 + 0.5 * (self.fcu_k - 50.0) * 1e-5)
        self.eps_cu: float = min(0.0033, 0.0033 - (self.fcu_k - 50.0) * 1e-5)

    @classmethod
    def from_grade(cls, grade: str) -> "GB50010Concrete":
        key = grade.strip().upper()
        if key not in GB50010_CONCRETE_TABLE:
            raise ValueError(
                f"Unsupported concrete grade '{grade}'. Available: {list(GB50010_CONCRETE_TABLE)}"
            )
        fcu_k, fc = GB50010_CONCRETE_TABLE[key]
        return cls(fcu_k=fcu_k, fc=fc, grade=key)

    def stress(self, eps: np.ndarray) -> np.ndarray:
        eps_arr = np.asarray(eps, dtype=np.float64)
        sig = np.zeros_like(eps_arr, dtype=np.float64)
        m_rise = (eps_arr > 0.0) & (eps_arr <= self.eps0)
        m_plat = eps_arr > self.eps0
        if np.any(m_rise):
            sig[m_rise] = self.fc * (
                1.0 - np.power(1.0 - eps_arr[m_rise] / self.eps0, self.n)
            )
        if np.any(m_plat):
            sig[m_plat] = self.fc
        return sig


class RebarGroup:
    """Longitudinal reinforcement group (ideal elastic-plastic, compression positive)."""

    def __init__(
        self,
        coords_xy: np.ndarray,
        areas: np.ndarray,
        fy: float = 360.0,
        fy_prime: float = 360.0,
        Es: float = 2.0e5,
        eps_tu: float = 0.01,
        grade: str = "HRB400",
        diameters_mm: np.ndarray | None = None,
    ) -> None:
        self.xy = np.asarray(coords_xy, dtype=np.float64).reshape(-1, 2)
        self.areas = np.asarray(areas, dtype=np.float64).reshape(-1)
        if len(self.xy) != len(self.areas):
            raise ValueError("coords_xy and areas must have the same length.")
        self.fy = float(fy)
        self.fy_prime = float(fy_prime)
        self.Es = float(Es)
        self.eps_tu = float(eps_tu)
        self.grade = grade
        if diameters_mm is not None:
            self.diameters_mm = np.asarray(diameters_mm, dtype=np.float64).reshape(-1)
        else:
            self.diameters_mm = 2.0 * np.sqrt(np.maximum(self.areas, 0.0) / np.pi)

    @classmethod
    def from_grade_and_diameters(
        cls,
        coords_xy: np.ndarray,
        diameters_mm: np.ndarray,
        grade: str = "HRB400",
        eps_tu: float = 0.01,
    ) -> "RebarGroup":
        key = grade.strip().upper()
        if key not in GB50010_REBAR_TABLE:
            raise ValueError(
                f"Unsupported rebar grade '{grade}'. Available: {list(GB50010_REBAR_TABLE)}"
            )
        fy, fy_prime, Es = GB50010_REBAR_TABLE[key]
        d = np.asarray(diameters_mm, dtype=np.float64).reshape(-1)
        areas = 0.25 * np.pi * d * d
        return cls(
            coords_xy=coords_xy,
            areas=areas,
            fy=fy,
            fy_prime=fy_prime,
            Es=Es,
            eps_tu=eps_tu,
            grade=key,
            diameters_mm=d,
        )

    def stress(self, eps: np.ndarray) -> np.ndarray:
        eps_arr = np.asarray(eps, dtype=np.float64)
        return np.clip(self.Es * eps_arr, -self.fy, self.fy_prime)
