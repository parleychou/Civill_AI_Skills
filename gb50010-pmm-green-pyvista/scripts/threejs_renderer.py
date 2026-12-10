"""Standalone interactive HTML + Three.js 3D P-M-M viewer generator."""
from __future__ import annotations

import html as html_lib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
import numpy as np

from .pmm_green_solver import DemandCheckResult, GreenPMMSolver, PMMSliceCurve, PMMSurface


def _coolwarm_rgb(t: np.ndarray) -> np.ndarray:
    """Smooth scientific blue -> light-gray -> red colormap for t in [0, 1]."""
    t = np.clip(t, 0.0, 1.0)
    stops = np.array([0.0, 0.25, 0.5, 0.75, 1.0])
    r_s = np.array([0.230, 0.482, 0.865, 0.958, 0.706])
    g_s = np.array([0.299, 0.622, 0.865, 0.598, 0.016])
    b_s = np.array([0.754, 0.975, 0.865, 0.478, 0.150])
    r = np.interp(t, stops, r_s)
    g = np.interp(t, stops, g_s)
    b = np.interp(t, stops, b_s)
    return np.column_stack([r, g, b])


def build_threejs_payload(
    surface: PMMSurface,
    solver: Optional[GreenPMMSolver] = None,
    check_results: Optional[Sequence[DemandCheckResult]] = None,
    slice_curves: Optional[Sequence[PMMSliceCurve]] = None,
    section_title: str = "GB/T 50010 3D P-M-M Interaction Surface",
    meridian_step_deg: float = 45.0,
    show_critical_rays: int = 5,
) -> Dict[str, Any]:
    """Serialize PMM surface, contours, slices, member forces, and 2D section to JSON."""
    verts, faces = surface.to_triangulated_mesh()
    n_min = float(np.min(surface.N_grid))
    n_max = float(np.max(surface.N_grid))
    n_span = max(n_max - n_min, 1e-6)
    colors = _coolwarm_rgb((verts[:, 2] - n_min) / n_span)

    # Visual z-scale so 3D view is well-proportioned (Three.js scene uses Y-up: X=Mx, Y=N*zScale, Z=My)
    span_m = max(float(np.ptp(surface.Mx_grid)), float(np.ptp(surface.My_grid)), 1.0)
    z_scale = 1.25 * span_m / n_span

    # Meridians
    meridians: List[List[List[float]]] = []
    n_th = len(surface.thetas) - 1
    step_idx = max(1, int(round(meridian_step_deg / (360.0 / max(n_th, 1)))))
    for idx in range(0, n_th, step_idx):
        pts = np.column_stack([surface.Mx_grid[idx], surface.My_grid[idx], surface.N_grid[idx]])
        meridians.append(np.round(pts, 3).tolist())

    contours = surface.extract_iso_n_contours(n_levels=9, include_zero=True)

    slices_data = []
    for sc in (slice_curves or []):
        pts = np.column_stack([sc.Mx_kNm, sc.My_kNm, sc.N_kN])
        slices_data.append({
            "alpha_deg": float(sc.alpha_deg),
            "points": np.round(pts, 3).tolist(),
        })

    forces_data = []
    ranked = sorted(check_results or [], key=lambda r: r.dc_ratio, reverse=True)
    for rank_idx, r in enumerate(ranked):
        forces_data.append({
            "rank": rank_idx + 1,
            "case_id": r.force.case_id,
            "member_id": r.force.member_id,
            "station": r.force.station,
            "source": r.force.source,
            "N_kN": round(float(r.force.N_kN), 2),
            "Mx_kNm": round(float(r.force.Mx_kNm), 2),
            "My_kNm": round(float(r.force.My_kNm), 2),
            "dc_ratio": round(float(r.dc_ratio), 4) if np.isfinite(r.dc_ratio) else 999.0,
            "is_safe": bool(r.is_safe),
            "status": r.status,
            "mode": r.mode,
            "origin": np.round(r.origin_xyz, 3).tolist(),
            "demand": np.round(r.demand_xyz, 3).tolist(),
            "capacity": np.round(r.capacity_xyz, 3).tolist(),
            "is_critical_ray": rank_idx < show_critical_rays,
        })

    section_2d = None
    meta = {
        "title": section_title,
        "N_max_kN": round(float(surface.apex_top[2]), 2),
        "N_min_kN": round(float(surface.apex_bottom[2]), 2),
        "Mx_max_kNm": round(float(np.max(np.abs(surface.Mx_grid))), 2),
        "My_max_kNm": round(float(np.max(np.abs(surface.My_grid))), 2),
        "gamma_RE": float(surface.gamma_RE),
        "z_scale": float(z_scale),
        "span_m": float(span_m),
    }
    if solver is not None:
        meta.update({
            "concrete_grade": solver.concrete.grade,
            "fc_MPa": round(float(solver.concrete.fc), 2),
            "concrete_n": round(float(solver.concrete.n), 4),
            "rebar_grade": solver.rebars.grade,
            "rebar_count": int(len(solver.rebars.areas)),
            "rebar_area_mm2": round(float(np.sum(solver.rebars.areas)), 1),
            "area_mm2": round(float(solver.area), 1),
            "centroid_mm": [round(float(solver.ref_origin[0]), 2), round(float(solver.ref_origin[1]), 2)],
        })
        section_2d = {
            "edges": np.round(solver.raw_edges, 2).tolist(),
            "rebars": [
                {
                    "x": round(float(solver.rebars.xy[i, 0]), 2),
                    "y": round(float(solver.rebars.xy[i, 1]), 2),
                    "d": round(float(solver.rebars.diameters_mm[i]), 1),
                }
                for i in range(len(solver.rebars.areas))
            ],
            "ref_origin": [round(float(solver.ref_origin[0]), 2), round(float(solver.ref_origin[1]), 2)],
        }

    return {
        "meta": meta,
        "mesh": {
            "positions": np.round(verts, 3).ravel().tolist(),
            "indices": faces.ravel().astype(int).tolist(),
            "colors": np.round(colors, 4).ravel().tolist(),
        },
        "contours": contours,
        "meridians": meridians,
        "slices": slices_data,
        "forces": forces_data,
        "section_2d": section_2d,
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>__PAGE_TITLE__</title>
<style>
  :root {
    --bg: #0f172a; --panel: rgba(15, 23, 42, 0.90); --card: #1e293b;
    --border: #334155; --text: #f1f5f9; --muted: #94a3b8;
    --pass: #22c55e; --fail: #ef4444; --accent: #38bdf8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg); color: var(--text); overflow: hidden; height: 100vh; width: 100vw;
  }
  #canvas-container { position: fixed; inset: 0; }
  #sidebar {
    position: fixed; top: 14px; left: 14px; bottom: 14px; width: 340px;
    background: var(--panel); backdrop-filter: blur(12px);
    border: 1px solid var(--border); border-radius: 12px;
    display: flex; flex-direction: column; overflow: hidden; z-index: 10;
    box-shadow: 0 12px 32px rgba(0,0,0,0.45);
  }
  .header { padding: 14px 16px; border-bottom: 1px solid var(--border); }
  .header h1 { font-size: 15px; font-weight: 700; line-height: 1.35; color: #fff; }
  .header .sub { font-size: 11.5px; color: var(--muted); margin-top: 4px; }
  .scroll-body { flex: 1; overflow-y: auto; padding: 12px 14px; display: flex; flex-direction: column; gap: 12px; }
  .kpi-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .kpi { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
  .kpi .label { font-size: 11px; color: var(--muted); }
  .kpi .val { font-size: 15px; font-weight: 700; margin-top: 2px; }
  .kpi .val.pass { color: var(--pass); }
  .kpi .val.fail { color: var(--fail); }
  .section-box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 10px; }
  .section-title { font-size: 12px; font-weight: 600; color: var(--accent); margin-bottom: 8px; display: flex; justify-content: space-between; align-items: center; }
  .ctrl-row { display: flex; align-items: center; justify-content: space-between; font-size: 12px; margin: 5px 0; }
  .ctrl-row label { display: flex; align-items: center; gap: 6px; cursor: pointer; }
  .btn-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 6px; }
  button {
    background: #0f172a; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 5px 6px; font-size: 11px; cursor: pointer; transition: 0.15s;
  }
  button:hover { border-color: var(--accent); color: var(--accent); }
  #sec2d-canvas { width: 100%; height: 175px; background: #0b1120; border-radius: 6px; display: block; }
  .force-list { max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
  .force-item {
    display: flex; justify-content: space-between; align-items: center;
    padding: 6px 8px; border-radius: 6px; background: #0f172a; border: 1px solid transparent;
    font-size: 11.5px; cursor: pointer;
  }
  .force-item:hover, .force-item.active { border-color: var(--accent); background: #172554; }
  .badge { padding: 1px 6px; border-radius: 99px; font-size: 10.5px; font-weight: 700; }
  .badge.pass { background: rgba(34,197,94,0.18); color: var(--pass); }
  .badge.fail { background: rgba(239,68,68,0.22); color: var(--fail); }
  #tooltip {
    position: fixed; pointer-events: none; z-index: 20; display: none;
    background: rgba(15, 23, 42, 0.95); border: 1px solid var(--accent);
    border-radius: 8px; padding: 8px 10px; font-size: 12px; line-height: 1.5;
    box-shadow: 0 8px 24px rgba(0,0,0,0.5); max-width: 280px;
  }
  #legend-bar {
    position: fixed; right: 16px; bottom: 16px; z-index: 10;
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 12px; font-size: 11.5px; display: flex; flex-direction: column; gap: 6px;
  }
  .grad { width: 150px; height: 10px; border-radius: 4px; background: linear-gradient(90deg, #3b4cc0, #dddddd, #b40426); }
  .grad-labels { display: flex; justify-content: space-between; font-size: 10.5px; color: var(--muted); }
  .search-input {
    width: 100%; background: #0f172a; border: 1px solid var(--border); color: var(--text);
    border-radius: 6px; padding: 5px 8px; font-size: 11.5px; margin-bottom: 6px;
  }
  .slice-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .slice-chip {
    display: inline-flex; align-items: center; gap: 5px; font-size: 11px;
    padding: 2px 7px; border-radius: 99px; background: #0f172a; border: 1px solid var(--border);
  }
  .slice-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  #load-error {
    display: none; position: fixed; left: 50%; top: 50%; transform: translate(-50%, -50%);
    z-index: 50; background: #1e293b; border: 1px solid #ef4444; border-radius: 10px;
    padding: 18px 22px; max-width: 460px; font-size: 13px; line-height: 1.6;
    box-shadow: 0 16px 40px rgba(0,0,0,0.6);
  }
</style>
<script type="importmap">
{
  "imports": {
    "three": "https://cdn.jsdelivr.net/npm/three@0.164.1/build/three.module.js",
    "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.164.1/examples/jsm/"
  }
}
</script>
</head>
<body>
<div id="canvas-container"></div>
<div id="load-error">
  <div style="font-weight:700;color:#f87171;margin-bottom:6px;">3D 引擎加载失败（Three.js CDN 不可达或 WebGL 不可用）</div>
  <div style="color:#cbd5e1;">请检查网络连接（需访问 <code>cdn.jsdelivr.net</code> 加载 Three.js），或使用 <code>--renderer pyvista</code> 生成本地离线图像/VTK 视图。</div>
</div>

<aside id="sidebar">
  <div class="header">
    <h1 id="hdr-title">GB/T 50010 3D P-M-M</h1>
    <div class="sub" id="hdr-sub">Loading...</div>
  </div>
  <div class="scroll-body">
    <div class="kpi-grid" id="kpi-grid"></div>

    <div class="section-box" id="sec2d-box" style="display:none;">
      <div class="section-title">
        <span>2D 截面几何与配筋（CAD / Gmsh）</span>
        <span id="sec2d-info" style="color:var(--muted);font-weight:400;"></span>
      </div>
      <canvas id="sec2d-canvas" width="300" height="175"></canvas>
    </div>

    <div class="section-box">
      <div class="section-title"><span>3D 视图控制</span></div>
      <div class="ctrl-row">
        <span>包络面透明度</span>
        <input type="range" id="opacity-slider" min="0.05" max="0.95" step="0.05" value="0.42" style="width:140px;" />
      </div>
      <div class="ctrl-row">
        <label><input type="checkbox" id="chk-surface" checked /> PMM 曲面</label>
        <label><input type="checkbox" id="chk-wire" /> 三角线框</label>
      </div>
      <div class="ctrl-row">
        <label><input type="checkbox" id="chk-contours" checked /> 等轴力线</label>
        <label><input type="checkbox" id="chk-meridians" checked /> 中和轴经线</label>
      </div>
      <div class="ctrl-row">
        <label><input type="checkbox" id="chk-slices" checked /> α 方向切片</label>
        <label><input type="checkbox" id="chk-rays" checked /> 控制工况射线</label>
      </div>
      <div class="ctrl-row">
        <label><input type="checkbox" id="chk-forces" checked /> 构件内力点</label>
        <label><input type="checkbox" id="chk-spin" /> 自动旋转</label>
      </div>
      <div class="btn-row">
        <button id="cam-iso">轴测</button>
        <button id="cam-top">Mx-My</button>
        <button id="cam-front">N-Mx</button>
        <button id="cam-side">N-My</button>
      </div>
      <div class="slice-chips" id="slice-chips"></div>
    </div>

    <div class="section-box" id="forces-box" style="display:none;">
      <div class="section-title">
        <span>构件组合内力验算（按 D/C 排序）</span>
        <span id="forces-count" style="color:var(--muted);font-weight:400;"></span>
      </div>
      <input type="text" class="search-input" id="force-search" placeholder="筛选工况 / 构件号..." />
      <div class="force-list" id="force-list"></div>
    </div>
  </div>
</aside>

<div id="tooltip"></div>

<div id="legend-bar">
  <div style="font-weight:600;">轴力 N (kN)（受压为正）</div>
  <div class="grad"></div>
  <div class="grad-labels"><span id="lg-nmin"></span><span>0</span><span id="lg-nmax"></span></div>
  <div style="display:flex;gap:12px;margin-top:2px;">
    <span><span style="color:#22c55e;">●</span> 安全 (D/C≤1)</span>
    <span><span style="color:#ef4444;">●</span> 超限 (D/C&gt;1)</span>
  </div>
  <div style="font-size:10.5px;color:var(--muted);">轴色：红=Mx，绿=My，蓝=N（竖向）</div>
</div>

<script id="pmm-data" type="application/json">__PMM_JSON__</script>
<script>
  window.__PMM_THREE_LOADED__ = false;
  window.setTimeout(() => {
    if (!window.__PMM_THREE_LOADED__) {
      const el = document.getElementById('load-error');
      if (el) el.style.display = 'block';
    }
  }, 6000);
</script>
<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

window.__PMM_THREE_LOADED__ = true;

const escHtml = (s) => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const DATA = JSON.parse(document.getElementById('pmm-data').textContent);
const META = DATA.meta;
const zScale = META.z_scale;

// Right-handed mapping: engineering (Mx, My, N) -> Three.js Y-up (X = Mx, Y = N*zScale, Z = -My)
// Preserves +Mx x +My = +N so the Mx-My top view aligns with the 2D section (+X right, +Y up).
const toScene = (mx, my, n) => new THREE.Vector3(mx, n * zScale, -my);

// --- Populate HUD ---
document.getElementById('hdr-title').textContent = META.title;
const subParts = [];
if (META.concrete_grade) subParts.push(`混凝土 ${META.concrete_grade} (fc=${META.fc_MPa}MPa, n=${META.concrete_n})`);
if (META.rebar_grade) subParts.push(`纵筋 ${META.rebar_grade} (${META.rebar_count}根)`);
subParts.push(`γ_RE=${META.gamma_RE}`);
document.getElementById('hdr-sub').textContent = subParts.join(' | ');
document.getElementById('lg-nmin').textContent = `${META.N_min_kN.toFixed(0)}`;
document.getElementById('lg-nmax').textContent = `${META.N_max_kN.toFixed(0)}`;

const forces = DATA.forces || [];
const failCount = forces.filter(f => !f.is_safe).length;
const maxDC = forces.length ? forces[0].dc_ratio : null;

const kpis = [
  { label: '纯压极限 N_max', val: `${META.N_max_kN.toFixed(0)} kN`, cls: '' },
  { label: '纯拉极限 N_min', val: `${META.N_min_kN.toFixed(0)} kN`, cls: '' },
  {
    label: '最大超限比 D/C',
    val: maxDC !== null ? maxDC.toFixed(3) : 'N/A',
    cls: maxDC === null ? '' : (maxDC <= 1.0 ? 'pass' : 'fail')
  },
  {
    label: '工况验算结果',
    val: forces.length ? (failCount === 0 ? `全部通过 (${forces.length})` : `超限 ${failCount}/${forces.length}`) : '无内力工况',
    cls: forces.length ? (failCount === 0 ? 'pass' : 'fail') : ''
  },
];
document.getElementById('kpi-grid').innerHTML = kpis.map(k =>
  `<div class="kpi"><div class="label">${k.label}</div><div class="val ${k.cls}">${k.val}</div></div>`
).join('');

// --- 2D Cross-Section Canvas ---
if (DATA.section_2d && DATA.section_2d.edges.length) {
  document.getElementById('sec2d-box').style.display = 'block';
  document.getElementById('sec2d-info').textContent = META.area_mm2 ? `A=${(META.area_mm2/1e6).toFixed(3)}m²` : '';
  const cvs = document.getElementById('sec2d-canvas');
  const ctx = cvs.getContext('2d');
  const edges = DATA.section_2d.edges;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const [p1, p2] of edges) {
    minX = Math.min(minX, p1[0], p2[0]); maxX = Math.max(maxX, p1[0], p2[0]);
    minY = Math.min(minY, p1[1], p2[1]); maxY = Math.max(maxY, p1[1], p2[1]);
  }
  const pad = 16;
  const s = Math.min((cvs.width - 2*pad) / Math.max(maxX - minX, 1), (cvs.height - 2*pad) / Math.max(maxY - minY, 1));
  const ox = (cvs.width - (maxX - minX) * s) / 2;
  const oy = (cvs.height - (maxY - minY) * s) / 2;
  const mapX = x => ox + (x - minX) * s;
  const mapY = y => cvs.height - (oy + (y - minY) * s);

  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 1.8;
  ctx.beginPath();
  for (const [p1, p2] of edges) {
    ctx.moveTo(mapX(p1[0]), mapY(p1[1]));
    ctx.lineTo(mapX(p2[0]), mapY(p2[1]));
  }
  ctx.stroke();

  // Centroid crosshair
  const [cx, cy] = DATA.section_2d.ref_origin;
  ctx.strokeStyle = '#facc15'; ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.moveTo(mapX(cx) - 6, mapY(cy)); ctx.lineTo(mapX(cx) + 6, mapY(cy));
  ctx.moveTo(mapX(cx), mapY(cy) - 6); ctx.lineTo(mapX(cx), mapY(cy) + 6);
  ctx.stroke();

  // Rebars
  ctx.fillStyle = '#f97316';
  for (const rb of DATA.section_2d.rebars) {
    ctx.beginPath();
    ctx.arc(mapX(rb.x), mapY(rb.y), Math.max(2.3, rb.d * s * 0.45), 0, Math.PI * 2);
    ctx.fill();
  }
}

// --- Three.js Scene Setup ---
const container = document.getElementById('canvas-container');
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b1120);

const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 1, 1e6);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
container.appendChild(renderer.domElement);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.07;

scene.add(new THREE.AmbientLight(0xffffff, 0.72));
const dir1 = new THREE.DirectionalLight(0xffffff, 0.85);
dir1.position.set(1.5, 2.5, 1.8);
scene.add(dir1);
const dir2 = new THREE.DirectionalLight(0x93c5fd, 0.45);
dir2.position.set(-2.0, -1.0, -1.5);
scene.add(dir2);

// --- 1) PMM Surface Mesh ---
const rawPos = DATA.mesh.positions;
const nVerts = rawPos.length / 3;
const scenePos = new Float32Array(rawPos.length);
for (let i = 0; i < nVerts; i++) {
  scenePos[3*i]     = rawPos[3*i];               // X = Mx
  scenePos[3*i + 1] = rawPos[3*i + 2] * zScale;  // Y = N * zScale
  scenePos[3*i + 2] = -rawPos[3*i + 1];          // Z = -My (right-handed)
}
const rawIdx = DATA.mesh.indices;
const flippedIdx = new Uint32Array(rawIdx.length);
for (let i = 0; i < rawIdx.length; i += 3) {
  flippedIdx[i]     = rawIdx[i];
  flippedIdx[i + 1] = rawIdx[i + 2];
  flippedIdx[i + 2] = rawIdx[i + 1];
}
const pmmGeo = new THREE.BufferGeometry();
pmmGeo.setAttribute('position', new THREE.BufferAttribute(scenePos, 3));
pmmGeo.setAttribute('color', new THREE.Float32BufferAttribute(DATA.mesh.colors, 3));
pmmGeo.setIndex(new THREE.BufferAttribute(flippedIdx, 1));
pmmGeo.computeVertexNormals();

const pmmMat = new THREE.MeshPhongMaterial({
  vertexColors: true, transparent: true, opacity: 0.42,
  side: THREE.DoubleSide, shininess: 40, depthWrite: false
});
const pmmMesh = new THREE.Mesh(pmmGeo, pmmMat);
scene.add(pmmMesh);

const wireMat = new THREE.MeshBasicMaterial({ color: 0x94a3b8, wireframe: true, transparent: true, opacity: 0.18 });
const wireMesh = new THREE.Mesh(pmmGeo, wireMat);
wireMesh.visible = false;
scene.add(wireMesh);

// --- 2) Iso-N Contours ---
const contourGroup = new THREE.Group();
for (const c of DATA.contours) {
  const pts = c.points.map(p => toScene(p[0], p[1], p[2]));
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const mat = new THREE.LineBasicMaterial({
    color: c.is_zero ? 0xfacc15 : 0x64748b,
    transparent: true, opacity: c.is_zero ? 0.95 : 0.55
  });
  contourGroup.add(new THREE.Line(geo, mat));
}
scene.add(contourGroup);

// --- 3) Meridians ---
const meridianGroup = new THREE.Group();
for (const m of DATA.meridians) {
  const pts = m.map(p => toScene(p[0], p[1], p[2]));
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  meridianGroup.add(new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0x475569, transparent: true, opacity: 0.45 })));
}
scene.add(meridianGroup);

// --- 4) Arbitrary Moment-Angle Slices ---
const sliceGroup = new THREE.Group();
const slicePalette = [0xf43f5e, 0xf97316, 0xa855f7, 0x06b6d4];
const sliceHex = ['#f43f5e', '#f97316', '#a855f7', '#06b6d4'];
const sliceChipsEl = document.getElementById('slice-chips');
(DATA.slices || []).forEach((sl, idx) => {
  if (!sl.points || sl.points.length < 2) return;
  const pts = sl.points.map(p => toScene(p[0], p[1], p[2]));
  const curve = new THREE.CatmullRomCurve3(pts);
  const tubeGeo = new THREE.TubeGeometry(curve, Math.max(48, pts.length * 3), META.span_m * 0.0085, 8, false);
  const tubeMat = new THREE.MeshStandardMaterial({ color: slicePalette[idx % slicePalette.length], roughness: 0.35 });
  sliceGroup.add(new THREE.Mesh(tubeGeo, tubeMat));
  if (sliceChipsEl) {
    const col = sliceHex[idx % sliceHex.length];
    sliceChipsEl.insertAdjacentHTML(
      'beforeend',
      `<span class="slice-chip"><span class="slice-dot" style="background:${col};"></span>α=${sl.alpha_deg.toFixed(0)}° (${pts.length}pts)</span>`
    );
  }
});
scene.add(sliceGroup);

// --- 5) Reference Axes, Axis Sprites & N=0 Grid ---
const axSpan = META.span_m * 0.85;
const gridHelper = new THREE.GridHelper(axSpan * 2.2, 16, 0x334155, 0x1e293b);
scene.add(gridHelper);

const makeAxis = (a, b, color) => new THREE.Line(
  new THREE.BufferGeometry().setFromPoints([a, b]),
  new THREE.LineBasicMaterial({ color })
);
const makeAxisLabel = (text, colorHex, pos) => {
  const c = document.createElement('canvas');
  c.width = 256; c.height = 64;
  const ctx2 = c.getContext('2d');
  ctx2.font = 'bold 28px Segoe UI, sans-serif';
  ctx2.fillStyle = colorHex;
  ctx2.textAlign = 'center';
  ctx2.textBaseline = 'middle';
  ctx2.fillText(text, 128, 32);
  const tex = new THREE.CanvasTexture(c);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
  sp.position.copy(pos);
  sp.scale.set(META.span_m * 0.34, META.span_m * 0.085, 1);
  return sp;
};
scene.add(makeAxis(toScene(-axSpan, 0, 0), toScene(axSpan, 0, 0), 0xef4444)); // Mx
scene.add(makeAxis(toScene(0, -axSpan, 0), toScene(0, axSpan, 0), 0x22c55e)); // My
scene.add(makeAxis(toScene(0, 0, META.N_min_kN * 1.15), toScene(0, 0, META.N_max_kN * 1.15), 0x3b82f6)); // N
scene.add(makeAxisLabel('+Mx (kN·m)', '#f87171', toScene(axSpan * 1.12, 0, 0)));
scene.add(makeAxisLabel('+My (kN·m)', '#4ade80', toScene(0, axSpan * 1.12, 0)));
scene.add(makeAxisLabel('+N (kN)', '#60a5fa', toScene(0, 0, META.N_max_kN * 1.24)));

// --- 6) Member Forces & Critical Rays ---
const forceGroup = new THREE.Group();
const rayGroup = new THREE.Group();
const pickables = [];
const sphereGeoPass = new THREE.SphereGeometry(META.span_m * 0.022, 18, 18);
const sphereGeoFail = new THREE.SphereGeometry(META.span_m * 0.030, 18, 18);
const capGeo = new THREE.SphereGeometry(META.span_m * 0.016, 14, 14);

forces.forEach((f, idx) => {
  const pos = toScene(f.demand[0], f.demand[1], f.demand[2]);
  const mat = new THREE.MeshStandardMaterial({
    color: f.is_safe ? 0x22c55e : 0xef4444,
    emissive: f.is_safe ? 0x052e16 : 0x450a0a,
    roughness: 0.25, metalness: 0.15
  });
  const mesh = new THREE.Mesh(f.is_safe ? sphereGeoPass : sphereGeoFail, mat);
  mesh.position.copy(pos);
  mesh.userData = { force: f, idx };
  forceGroup.add(mesh);
  pickables.push(mesh);

  if (f.is_critical_ray) {
    const o = toScene(f.origin[0], f.origin[1], f.origin[2]);
    const c = toScene(f.capacity[0], f.capacity[1], f.capacity[2]);
    rayGroup.add(new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([o, pos]),
      new THREE.LineBasicMaterial({ color: f.is_safe ? 0xfacc15 : 0xef4444 })
    ));
    rayGroup.add(new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([pos, c]),
      new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.8 })
    ));
    const capMesh = new THREE.Mesh(capGeo, new THREE.MeshBasicMaterial({ color: 0x38bdf8 }));
    capMesh.position.copy(c);
    rayGroup.add(capMesh);
  }
});
scene.add(forceGroup);
scene.add(rayGroup);

// --- Force List Sidebar ---
if (forces.length) {
  document.getElementById('forces-box').style.display = 'block';
  document.getElementById('forces-count').textContent = `${forces.length} 组`;
  const listEl = document.getElementById('force-list');
  const renderList = (query = '') => {
    const q = query.trim().toLowerCase();
    const filtered = forces.filter(f =>
      !q || f.case_id.toLowerCase().includes(q) || (f.member_id || '').toLowerCase().includes(q)
    );
    listEl.innerHTML = filtered.map(f => `
      <div class="force-item" data-rank="${f.rank}">
        <div>
          <div style="font-weight:600;">${escHtml(f.case_id)}</div>
          <div style="color:var(--muted);font-size:10.5px;">N=${f.N_kN.toFixed(0)} | Mx=${f.Mx_kNm.toFixed(0)} | My=${f.My_kNm.toFixed(0)}</div>
        </div>
        <span class="badge ${f.is_safe ? 'pass' : 'fail'}">${f.dc_ratio.toFixed(2)}</span>
      </div>
    `).join('');
    listEl.querySelectorAll('.force-item').forEach(el => {
      el.addEventListener('click', () => {
        const rank = Number(el.dataset.rank);
        const f = forces.find(x => x.rank === rank);
        if (!f) return;
        listEl.querySelectorAll('.force-item').forEach(x => x.classList.remove('active'));
        el.classList.add('active');
        const target = toScene(f.demand[0], f.demand[1], f.demand[2]);
        controls.target.copy(target);
        camera.position.copy(target).add(new THREE.Vector3(axSpan * 0.9, axSpan * 0.65, axSpan * 0.9));
      });
    });
  };
  renderList();
  document.getElementById('force-search').addEventListener('input', e => renderList(e.target.value));
}

// --- Camera Presets ---
const centerY = 0.5 * (META.N_max_kN + META.N_min_kN) * zScale;
const camDist = META.span_m * 2.15;
const setCam = (dx, dy, dz) => {
  controls.target.set(0, centerY, 0);
  camera.position.set(dx, centerY + dy, dz);
  controls.update();
};
setCam(camDist * 0.85, camDist * 0.55, camDist * 0.85);
document.getElementById('cam-iso').onclick   = () => setCam(camDist * 0.85, camDist * 0.55, camDist * 0.85);
document.getElementById('cam-top').onclick   = () => setCam(0, camDist * 1.45, 0.01);
document.getElementById('cam-front').onclick = () => setCam(0, 0, camDist * 1.35);
document.getElementById('cam-side').onclick  = () => setCam(camDist * 1.35, 0, 0);

// --- UI Bindings ---
document.getElementById('opacity-slider').addEventListener('input', e => { pmmMat.opacity = parseFloat(e.target.value); });
document.getElementById('chk-surface').addEventListener('change', e => { pmmMesh.visible = e.target.checked; });
document.getElementById('chk-wire').addEventListener('change', e => { wireMesh.visible = e.target.checked; });
document.getElementById('chk-contours').addEventListener('change', e => { contourGroup.visible = e.target.checked; });
document.getElementById('chk-meridians').addEventListener('change', e => { meridianGroup.visible = e.target.checked; });
document.getElementById('chk-slices').addEventListener('change', e => { sliceGroup.visible = e.target.checked; });
document.getElementById('chk-rays').addEventListener('change', e => { rayGroup.visible = e.target.checked; });
document.getElementById('chk-forces').addEventListener('change', e => { forceGroup.visible = e.target.checked; });
document.getElementById('chk-spin').addEventListener('change', e => { controls.autoRotate = e.target.checked; });

// --- Raycaster Hover Tooltip ---
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
const tooltip = document.getElementById('tooltip');

window.addEventListener('pointermove', e => {
  pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
  pointer.y = -(e.clientY / window.innerHeight) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(pickables, false);
  if (hits.length && forceGroup.visible) {
    const f = hits[0].object.userData.force;
    tooltip.style.display = 'block';
    tooltip.style.left = `${Math.min(e.clientX + 14, window.innerWidth - 290)}px`;
    tooltip.style.top = `${Math.min(e.clientY + 14, window.innerHeight - 150)}px`;
    tooltip.innerHTML = `
      <div style="font-weight:700;color:${f.is_safe ? '#22c55e' : '#ef4444'};">${escHtml(f.case_id)} (${escHtml(f.status)})</div>
      <div>构件: ${escHtml(f.member_id || '-')} ${f.station ? '@ ' + escHtml(f.station) : ''} | 来源: ${escHtml(f.source)}</div>
      <div>N = <b>${f.N_kN.toFixed(1)} kN</b></div>
      <div>Mx = <b>${f.Mx_kNm.toFixed(1)} kN·m</b>, My = <b>${f.My_kNm.toFixed(1)} kN·m</b></div>
      <div>D/C 比 = <b>${f.dc_ratio.toFixed(4)}</b> (${escHtml(f.mode)})</div>
    `;
  } else {
    tooltip.style.display = 'none';
  }
});

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

(function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderer.render(scene, camera);
})();
</script>
</body>
</html>
"""


def render_pmm_threejs_html(
    surface: PMMSurface,
    out_html_path: str | Path,
    solver: Optional[GreenPMMSolver] = None,
    check_results: Optional[Sequence[DemandCheckResult]] = None,
    slice_curves: Optional[Sequence[PMMSliceCurve]] = None,
    section_title: str = "GB/T 50010 3D P-M-M Interaction Surface",
    export_json_path: Optional[str | Path] = None,
) -> Path:
    """
    Generate a self-contained interactive HTML + Three.js 3D P-M-M model viewer.
    """
    payload = build_threejs_payload(
        surface=surface,
        solver=solver,
        check_results=check_results,
        slice_curves=slice_curves,
        section_title=section_title,
    )
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    if export_json_path is not None:
        jp = Path(export_json_path)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    html = (
        _HTML_TEMPLATE
        .replace("__PAGE_TITLE__", html_lib.escape(section_title))
        .replace("__PMM_JSON__", payload_json)
    )
    out = Path(out_html_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
