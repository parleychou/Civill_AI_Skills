"""scikit-learn KMeans column classification & envelope grouping engine.

Supports:
- mode='by-section': partition columns by exact cross-section first, then cluster
  reinforcement results with sklearn.cluster.KMeans (recommended for CAD drafting).
- mode='joint': cluster jointly on weighted section dimensions + reinforcement results.
- Auto-K selection combining Silhouette Score + intra-cluster steel-waste ceiling.
- Strict governing envelope safety audit (never uses centroid means for reinforcement).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from column_io import ColumnRecord
from rebar_detailer import DetailingSpec, detail_column_envelope

DEFAULT_REBAR_WEIGHTS: Dict[str, float] = {
    "asc": 1.0,
    "asx": 1.2,
    "asy": 1.2,
    "asvx": 0.8,
    "asvy": 0.8,
    "uc": 0.6,
    "rs": 0.6,
}


@dataclass
class KDiagnostic:
    group_key: str
    k: int
    inertia: float
    silhouette: Optional[float]
    mean_waste_pct: float
    max_waste_pct: float
    selected: bool = False


@dataclass
class ClusterGroup:
    mark: str  # e.g. KZ1, KZ2 ...
    group_key: str  # section key (or "JOINT")
    section_label: str
    section_type: str
    mixed_sections: bool
    distinct_sections: List[str]
    b_mm: float
    h_mm: float
    steel_profile: str
    concrete: str
    cover_mm: float
    count: int
    member_ids: List[str]
    floors: List[str]

    # Strict governing envelope (max across all member columns — SAFE for drafting)
    asc_env: float
    asx_env: float
    asy_env: float
    asvx_env: float
    asvy_env: float
    as_total_env: float
    uc_max: float
    rs_max: float
    rsv_max: float

    # Centroid (mean) — for ML diagnostics ONLY, never for drafting
    asc_mean: float
    asx_mean: float
    asy_mean: float
    asvx_mean: float
    asvy_mean: float

    # Economy metrics
    mean_waste_pct: float
    max_waste_pct: float

    # 16G101-1 constructible detailing spec
    detailing: DetailingSpec


@dataclass
class ColumnAssignment:
    col_id: str
    floor: str
    section_key: str
    section_label: str
    b_mm: float
    h_mm: float
    concrete: str
    mark: str
    cluster_index: int
    asc: float
    asx: float
    asy: float
    asvx: float
    asvy: float
    uc: float
    rs: float
    calc_total_as: float
    env_total_as: float
    prov_total_as: float
    envelope_waste_pct: float
    detailing_waste_pct: float
    x_mm: Optional[float]
    y_mm: Optional[float]
    rotated_normalized: bool


@dataclass
class ClusteringResult:
    mode: str
    features_used: List[str]
    total_columns: int
    total_clusters: int
    compression_ratio: float
    distinct_sections: int
    overall_mean_waste_pct: float
    overall_max_waste_pct: float
    overall_mean_detailing_waste_pct: float
    under_reinforced_count: int
    silhouette_by_group: Dict[str, Optional[float]]
    k_by_group: Dict[str, int]
    diagnostics: List[KDiagnostic]
    clusters: List[ClusterGroup]
    assignments: List[ColumnAssignment]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "summary": {
                "mode": self.mode,
                "features_used": self.features_used,
                "total_columns": self.total_columns,
                "total_clusters": self.total_clusters,
                "compression_ratio": round(self.compression_ratio, 2),
                "distinct_sections": self.distinct_sections,
                "overall_mean_waste_pct": round(self.overall_mean_waste_pct, 2),
                "overall_max_waste_pct": round(self.overall_max_waste_pct, 2),
                "overall_mean_detailing_waste_pct": round(self.overall_mean_detailing_waste_pct, 2),
                "under_reinforced_count": self.under_reinforced_count,
                "silhouette_by_group": {
                    k: (round(v, 4) if v is not None else None)
                    for k, v in self.silhouette_by_group.items()
                },
                "k_by_group": self.k_by_group,
            },
            "diagnostics": [asdict(d) for d in self.diagnostics],
            "clusters": [
                {
                    **{k: v for k, v in asdict(c).items() if k != "detailing"},
                    "detailing": c.detailing.to_dict(),
                }
                for c in self.clusters
            ],
            "assignments": [asdict(a) for a in self.assignments],
        }


def _extract_feature_matrix(
    records: Sequence[ColumnRecord],
    mode: str,
    include_uc: bool,
    include_rs: bool,
    section_weight: float,
    feature_weights: Optional[Dict[str, float]] = None,
) -> Tuple[np.ndarray, List[str]]:
    w_map = dict(DEFAULT_REBAR_WEIGHTS)
    if feature_weights:
        w_map.update(feature_weights)

    feat_names: List[str] = []
    cols_raw: List[List[float]] = []
    weights: List[float] = []

    if mode == "joint":
        feat_names.extend(["b_mm", "h_mm", "area_mm2"])
        cols_raw.append([r.b_mm for r in records])
        cols_raw.append([r.h_mm for r in records])
        cols_raw.append([r.area_mm2 for r in records])
        weights.extend([section_weight, section_weight, section_weight * 0.8])

    rebar_fields = ["asc", "asx", "asy", "asvx", "asvy"]
    if include_uc:
        rebar_fields.append("uc")
    if include_rs:
        rebar_fields.append("rs")

    for fname in rebar_fields:
        feat_names.append(fname)
        cols_raw.append([float(getattr(r, fname, 0.0)) for r in records])
        weights.append(float(w_map.get(fname, 1.0)))

    raw = np.column_stack(cols_raw).astype(float)
    # Standardize non-constant columns; keep zero-variance columns at 0
    stds = np.std(raw, axis=0)
    scaled = np.zeros_like(raw)
    non_const = stds > 1e-9
    if np.any(non_const):
        scaler = StandardScaler()
        scaled[:, non_const] = scaler.fit_transform(raw[:, non_const])

    w_vec = np.array(weights, dtype=float)
    return scaled * w_vec, feat_names


def _compute_waste_for_labels(records: Sequence[ColumnRecord], labels: np.ndarray) -> Tuple[float, float]:
    """Compute mean and max envelope steel-waste percentage across all records."""
    wastes: List[float] = []
    for lbl in np.unique(labels):
        idxs = np.where(labels == lbl)[0]
        members = [records[i] for i in idxs]
        asc_env = max(m.asc for m in members)
        asx_env = max(m.asx for m in members)
        asy_env = max(m.asy for m in members)
        for m in members:
            if m.section_type == "circle":
                env_tot = max(asx_env, asy_env, 4.0 * asc_env, 1.0)
            else:
                env_tot = max(2.0 * asx_env + 2.0 * asy_env - 4.0 * asc_env, 4.0 * asc_env, asx_env, asy_env, 1.0)
            calc_tot = m.calc_total_as_mm2
            w_pct = max(0.0, (env_tot - calc_tot) / calc_tot * 100.0)
            wastes.append(w_pct)
    if not wastes:
        return 0.0, 0.0
    return float(np.mean(wastes)), float(np.max(wastes))


def _fit_group_kmeans(
    group_key: str,
    records: Sequence[ColumnRecord],
    X: np.ndarray,
    k_spec: str,
    k_min: int,
    k_max: int,
    max_waste_pct: float,
    random_state: int,
) -> Tuple[np.ndarray, int, Optional[float], List[KDiagnostic]]:
    """Fit sklearn KMeans on one group, supporting fixed k or auto-K selection."""
    n = len(records)
    # Count unique rows (rounded to 1e-4 to avoid floating noise)
    unique_rows = np.unique(np.round(X, 4), axis=0)
    n_unique = len(unique_rows)

    if n <= 1 or n_unique <= 1:
        labels = np.zeros(n, dtype=int)
        mw, xw = _compute_waste_for_labels(records, labels)
        diag = KDiagnostic(group_key, 1, 0.0, None, round(mw, 2), round(xw, 2), selected=True)
        return labels, 1, None, [diag]

    # Fixed K requested
    if k_spec != "auto":
        k_req = max(1, min(int(k_spec), n_unique))
        if k_req == 1:
            labels = np.zeros(n, dtype=int)
            mw, xw = _compute_waste_for_labels(records, labels)
            diag = KDiagnostic(group_key, 1, 0.0, None, round(mw, 2), round(xw, 2), selected=True)
            return labels, 1, None, [diag]
        km = KMeans(n_clusters=k_req, init="k-means++", n_init=20, random_state=random_state)
        labels = km.fit_predict(X)
        sil = float(silhouette_score(X, labels)) if (1 < k_req < n) else None
        mw, xw = _compute_waste_for_labels(records, labels)
        diag = KDiagnostic(
            group_key,
            k_req,
            round(float(km.inertia_), 3),
            round(sil, 4) if sil is not None else None,
            round(mw, 2),
            round(xw, 2),
            selected=True,
        )
        return labels, k_req, sil, [diag]

    # Auto-K mode: first check if k=1 is already within steel-waste ceiling
    labels_1 = np.zeros(n, dtype=int)
    mw1, xw1 = _compute_waste_for_labels(records, labels_1)
    inertia_1 = float(np.sum((X - np.mean(X, axis=0)) ** 2))
    diags: List[KDiagnostic] = [
        KDiagnostic(group_key, 1, round(inertia_1, 3), None, round(mw1, 2), round(xw1, 2), selected=False)
    ]

    if mw1 <= min(max_waste_pct * 0.6, 8.0) and xw1 <= max_waste_pct * 1.5:
        diags[0].selected = True
        return labels_1, 1, None, diags

    upper_k = min(k_max, n_unique, max(2, n // 2))
    lower_k = max(2, min(k_min, upper_k))

    candidates: List[Tuple[int, np.ndarray, float, Optional[float], float, float]] = []
    for k in range(lower_k, upper_k + 1):
        km = KMeans(n_clusters=k, init="k-means++", n_init=20, random_state=random_state)
        lbls = km.fit_predict(X)
        sil = float(silhouette_score(X, lbls)) if (1 < len(np.unique(lbls)) < n) else None
        mw, xw = _compute_waste_for_labels(records, lbls)
        candidates.append((k, lbls, float(km.inertia_), sil, mw, xw))
        diags.append(
            KDiagnostic(
                group_key=group_key,
                k=k,
                inertia=round(float(km.inertia_), 3),
                silhouette=round(sil, 4) if sil is not None else None,
                mean_waste_pct=round(mw, 2),
                max_waste_pct=round(xw, 2),
                selected=False,
            )
        )

    if not candidates:
        diags[0].selected = True
        return labels_1, 1, None, diags

    # Engineering selection: prefer candidates meeting mean_waste_pct <= max_waste_pct
    feasible = [c for c in candidates if c[4] <= max_waste_pct]
    if feasible:
        # Maximize silhouette with mild parsimony penalty (-0.03 per extra drafting type)
        best = max(feasible, key=lambda c: (c[3] if c[3] is not None else 0.0) - 0.03 * (c[0] - 2))
    else:
        # Otherwise pick lowest waste among strong-silhouette candidates (>= 85% of max silhouette)
        max_sil = max((c[3] if c[3] is not None else -1.0) for c in candidates)
        strong = [c for c in candidates if (c[3] if c[3] is not None else -1.0) >= max_sil * 0.85]
        best = min(strong or candidates, key=lambda c: (c[4], c[0]))

    best_k, best_labels, _, best_sil, _, _ = best
    for d in diags:
        if d.k == best_k:
            d.selected = True
    return best_labels, best_k, best_sil, diags


def classify_columns(
    records: Sequence[ColumnRecord],
    mode: str = "by-section",
    k_spec: str = "auto",
    k_map: Optional[Dict[str, int]] = None,
    k_min: int = 2,
    k_max: int = 8,
    max_waste_pct: float = 15.0,
    section_weight: float = 2.5,
    include_uc: bool = False,
    include_rs: bool = False,
    mark_prefix: str = "KZ",
    stirrup_unit_spacing: float = 100.0,
    random_state: int = 42,
) -> ClusteringResult:
    """Run scikit-learn KMeans clustering, compute safe envelopes, and detail 16G101-1 sections."""
    if not records:
        raise ValueError("No column records supplied for clustering.")

    k_map_norm = {k.strip().lower().replace("×", "x").replace("*", "x"): int(v) for k, v in (k_map or {}).items()}

    # Partition records into groups
    groups: List[Tuple[str, List[ColumnRecord]]] = []
    if mode == "by-section":
        buckets: Dict[str, List[ColumnRecord]] = {}
        for rec in records:
            buckets.setdefault(rec.section_key(), []).append(rec)
        # Deterministic section order: largest count first, then B*H descending
        groups = sorted(
            buckets.items(),
            key=lambda kv: (-len(kv[1]), -kv[1][0].area_mm2, kv[0]),
        )
    elif mode == "joint":
        groups = [("JOINT", list(records))]
    else:
        raise ValueError(f"Unsupported mode '{mode}'. Use 'by-section' or 'joint'.")

    all_diagnostics: List[KDiagnostic] = []
    clusters: List[ClusterGroup] = []
    assignments: List[ColumnAssignment] = []
    silhouette_by_group: Dict[str, Optional[float]] = {}
    k_by_group: Dict[str, int] = {}
    features_used: List[str] = []

    mark_counter = 1
    under_reinforced_count = 0

    for g_key, g_recs in groups:
        X, feat_names = _extract_feature_matrix(
            g_recs,
            mode=mode,
            include_uc=include_uc,
            include_rs=include_rs,
            section_weight=section_weight,
        )
        features_used = feat_names

        local_k_spec = str(k_map_norm[g_key.lower()]) if g_key.lower() in k_map_norm else k_spec
        labels, chosen_k, sil, diags = _fit_group_kmeans(
            group_key=g_key,
            records=g_recs,
            X=X,
            k_spec=local_k_spec,
            k_min=k_min,
            k_max=k_max,
            max_waste_pct=max_waste_pct,
            random_state=random_state,
        )
        all_diagnostics.extend(diags)
        silhouette_by_group[g_key] = sil
        k_by_group[g_key] = chosen_k

        # Gather sub-clusters and sort lightest -> heaviest reinforcement for clean KZ numbering
        raw_subclusters: List[Tuple[float, List[ColumnRecord]]] = []
        for lbl in np.unique(labels):
            members = [g_recs[i] for i in np.where(labels == lbl)[0]]
            sort_key = (
                max(m.calc_total_as_mm2 for m in members)
                + 2.0 * max(max(m.asvx, m.asvy) for m in members)
            )
            raw_subclusters.append((sort_key, members))
        raw_subclusters.sort(key=lambda item: item[0])

        for local_idx, (_, members) in enumerate(raw_subclusters, start=1):
            mark = f"{mark_prefix}{mark_counter}"
            mark_counter += 1

            distinct_secs = sorted({m.section_key() for m in members})
            mixed = len(distinct_secs) > 1
            rep = max(members, key=lambda m: (m.area_mm2, m.calc_total_as_mm2))

            asc_env = max(m.asc for m in members)
            asx_env = max(m.asx for m in members)
            asy_env = max(m.asy for m in members)
            asvx_env = max(m.asvx for m in members)
            asvy_env = max(m.asvy for m in members)
            uc_max = max(m.uc for m in members)
            rs_max = max(m.rs for m in members)
            rsv_max = max(m.rsv for m in members)

            if rep.section_type == "circle":
                as_total_env = max(asx_env, asy_env, 4.0 * asc_env, 1.0)
            else:
                as_total_env = max(
                    2.0 * asx_env + 2.0 * asy_env - 4.0 * asc_env,
                    4.0 * asc_env,
                    asx_env,
                    asy_env,
                    1.0,
                )

            detail = detail_column_envelope(
                section_type=rep.section_type,
                b_mm=rep.b_mm,
                h_mm=rep.h_mm,
                cover_mm=max(m.cover_mm for m in members),
                concrete=rep.concrete,
                fy_mpa=min(m.fy_mpa for m in members),
                asc_req=asc_env,
                asx_req=asx_env,
                asy_req=asy_env,
                asvx_req=asvx_env,
                asvy_req=asvy_env,
                rs_req_pct=max(rs_max, 0.6),
                rsv_req_pct=max(rsv_max, 0.4),
                steel_profile=rep.steel_profile,
                stirrup_unit_spacing=stirrup_unit_spacing,
            )

            member_wastes: List[float] = []
            for m in members:
                calc_tot = m.calc_total_as_mm2
                env_w = max(0.0, (as_total_env - calc_tot) / calc_tot * 100.0)
                det_w = max(0.0, (detail.as_total_prov - calc_tot) / calc_tot * 100.0)
                member_wastes.append(env_w)

                # Safety verification gate per column
                if (
                    detail.asc_prov < m.asc - 1e-3
                    or detail.asx_prov < m.asx - 1e-3
                    or detail.asy_prov < m.asy - 1e-3
                    or detail.asvx_prov < m.asvx - 1e-3
                    or detail.asvy_prov < m.asvy - 1e-3
                ):
                    under_reinforced_count += 1

                assignments.append(
                    ColumnAssignment(
                        col_id=m.col_id,
                        floor=m.floor,
                        section_key=m.section_key(),
                        section_label=m.section_label(),
                        b_mm=m.b_mm,
                        h_mm=m.h_mm,
                        concrete=m.concrete,
                        mark=mark,
                        cluster_index=local_idx,
                        asc=round(m.asc, 1),
                        asx=round(m.asx, 1),
                        asy=round(m.asy, 1),
                        asvx=round(m.asvx, 1),
                        asvy=round(m.asvy, 1),
                        uc=round(m.uc, 3),
                        rs=round(m.rs, 2),
                        calc_total_as=round(calc_tot, 1),
                        env_total_as=round(as_total_env, 1),
                        prov_total_as=round(detail.as_total_prov, 1),
                        envelope_waste_pct=round(env_w, 2),
                        detailing_waste_pct=round(det_w, 2),
                        x_mm=m.x_mm,
                        y_mm=m.y_mm,
                        rotated_normalized=m.rotated_normalized,
                    )
                )

            clusters.append(
                ClusterGroup(
                    mark=mark,
                    group_key=g_key,
                    section_label=rep.section_label() if not mixed else f"混合({','.join(distinct_secs)})",
                    section_type=rep.section_type,
                    mixed_sections=mixed,
                    distinct_sections=distinct_secs,
                    b_mm=rep.b_mm,
                    h_mm=rep.h_mm,
                    steel_profile=rep.steel_profile,
                    concrete=rep.concrete,
                    cover_mm=max(m.cover_mm for m in members),
                    count=len(members),
                    member_ids=[m.col_id for m in members],
                    floors=sorted({m.floor for m in members}),
                    asc_env=round(asc_env, 1),
                    asx_env=round(asx_env, 1),
                    asy_env=round(asy_env, 1),
                    asvx_env=round(asvx_env, 1),
                    asvy_env=round(asvy_env, 1),
                    as_total_env=round(as_total_env, 1),
                    uc_max=round(uc_max, 3),
                    rs_max=round(rs_max, 2),
                    rsv_max=round(rsv_max, 2),
                    asc_mean=round(float(np.mean([m.asc for m in members])), 1),
                    asx_mean=round(float(np.mean([m.asx for m in members])), 1),
                    asy_mean=round(float(np.mean([m.asy for m in members])), 1),
                    asvx_mean=round(float(np.mean([m.asvx for m in members])), 1),
                    asvy_mean=round(float(np.mean([m.asvy for m in members])), 1),
                    mean_waste_pct=round(float(np.mean(member_wastes)), 2),
                    max_waste_pct=round(float(np.max(member_wastes)), 2),
                    detailing=detail,
                )
            )

    all_env_w = [a.envelope_waste_pct for a in assignments]
    all_det_w = [a.detailing_waste_pct for a in assignments]
    distinct_all_secs = len({r.section_key() for r in records})

    return ClusteringResult(
        mode=mode,
        features_used=features_used,
        total_columns=len(records),
        total_clusters=len(clusters),
        compression_ratio=len(records) / max(len(clusters), 1),
        distinct_sections=distinct_all_secs,
        overall_mean_waste_pct=float(np.mean(all_env_w)) if all_env_w else 0.0,
        overall_max_waste_pct=float(np.max(all_env_w)) if all_env_w else 0.0,
        overall_mean_detailing_waste_pct=float(np.mean(all_det_w)) if all_det_w else 0.0,
        under_reinforced_count=under_reinforced_count,
        silhouette_by_group=silhouette_by_group,
        k_by_group=k_by_group,
        diagnostics=all_diagnostics,
        clusters=clusters,
        assignments=assignments,
    )
