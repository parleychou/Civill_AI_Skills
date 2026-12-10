"""Unified multi-section interactive HTML dashboard renderer for GB/T 50010 3D P-M-M reports.

Combines:
  1. Overview Gallery Mode — displays all column sections at once with offline 2D cross-section
     SVGs, 2D N-Mx envelope mini-plots, CAD vs live NSMcp rebar/Uc KPIs, audit callouts, and
     full comparison table.
  2. 3D Interactive Inspector Mode — 1-click section switcher, Three.js WebGL 3D PMM viewport,
     seismic γ_RE=0.80 vs raw γ_RE=1.00 live toggle, synchronized offline 2D N-Mx/N-My/Mx-My
     slice canvases, and live NSMcp column rebar/Uc & controlling force tables.
"""
from __future__ import annotations

import datetime
import html as html_lib
import json
from pathlib import Path
from typing import Any, Dict, Optional, Sequence


HTML_DOC = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>2#楼 柱截面 GB/T 50010 3D P-M-M 与 NSMcp 实时结果综合报告</title>
<style>
  :root {
    --bg: #0b1120; --bg2: #0f172a; --card: #162033; --card-hi: #1e293b;
    --border: #2c3b55; --text: #f1f5f9; --muted: #94a3b8;
    --accent: #38bdf8; --accent2: #818cf8; --pass: #22c55e; --warn: #f59e0b; --fail: #ef4444;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }

  /* Top Navigation Bar */
  #topbar {
    position: sticky; top: 0; z-index: 40; height: 60px; padding: 0 20px;
    background: rgba(11, 17, 32, 0.94); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .brand { display: flex; flex-direction: column; min-width: 0; }
  .brand h1 { font-size: 16px; font-weight: 700; color: #fff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .brand .sub { font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nav-tabs { display: flex; gap: 8px; flex-shrink: 0; }
  .tab-btn {
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 7px 14px; font-size: 12.5px; font-weight: 600; cursor: pointer; transition: 0.15s;
  }
  .tab-btn:hover { border-color: var(--accent); color: var(--accent); }
  .tab-btn.active { background: linear-gradient(135deg, #0284c7, #4f46e5); border-color: transparent; color: #fff; }

  /* Overview Mode */
  #view-overview { max-width: 1560px; margin: 0 auto; padding: 18px 20px 48px; }
  .kpi-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-bottom: 18px; }
  .kpi-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
    display: flex; flex-direction: column; gap: 4px;
  }
  .kpi-card .k-lbl { font-size: 11.5px; color: var(--muted); }
  .kpi-card .k-val { font-size: 22px; font-weight: 800; letter-spacing: -0.02em; }
  .kpi-card .k-sub { font-size: 11px; color: var(--muted); }
  .c-pass { color: var(--pass); } .c-warn { color: var(--warn); } .c-fail { color: var(--fail); } .c-acc { color: var(--accent); }

  .meta-banner {
    background: rgba(30, 41, 59, 0.72); border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 14px; font-size: 12px; color: #cbd5e1; margin-bottom: 18px;
    display: flex; flex-wrap: wrap; gap: 16px; justify-content: space-between; align-items: center;
  }

  .group-hdr {
    display: flex; align-items: center; justify-content: space-between;
    margin: 22px 0 12px; padding-bottom: 6px; border-bottom: 1px solid var(--border);
  }
  .group-hdr h2 { font-size: 14.5px; font-weight: 700; color: var(--accent); }
  .group-hdr span { font-size: 12px; color: var(--muted); }

  .cards-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(350px, 1fr)); gap: 14px; }
  .sec-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px;
    display: flex; flex-direction: column; gap: 10px; transition: 0.18s; cursor: pointer;
  }
  .sec-card:hover { border-color: var(--accent); transform: translateY(-2px); box-shadow: 0 10px 26px rgba(0,0,0,0.38); }
  .sec-card.has-fail { border-color: rgba(239, 68, 68, 0.55); }
  .card-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
  .card-title { font-size: 14px; font-weight: 700; color: #fff; line-height: 1.3; }
  .card-elev { font-size: 11.5px; color: var(--muted); margin-top: 2px; }
  .pill { padding: 3px 9px; border-radius: 99px; font-size: 11px; font-weight: 700; white-space: nowrap; }
  .pill.pass { background: rgba(34,197,94,0.16); color: var(--pass); border: 1px solid rgba(34,197,94,0.35); }
  .pill.fail { background: rgba(239,68,68,0.18); color: var(--fail); border: 1px solid rgba(239,68,68,0.45); }
  .pill.warn { background: rgba(245,158,11,0.16); color: var(--warn); border: 1px solid rgba(245,158,11,0.4); }

  .card-visuals { display: grid; grid-template-columns: 128px 1fr; gap: 10px; align-items: stretch; }
  .vis-box {
    background: #0b1120; border: 1px solid #223047; border-radius: 8px; padding: 6px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
  }
  .vis-box svg { width: 100%; height: 116px; display: block; }
  .vis-cap { font-size: 10px; color: var(--muted); margin-top: 3px; }

  .spec-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; font-size: 11px; }
  .spec-item { background: #0f172a; border: 1px solid #223047; border-radius: 6px; padding: 5px 7px; }
  .spec-item .sl { color: var(--muted); font-size: 10px; }
  .spec-item .sv { font-weight: 700; color: #e2e8f0; margin-top: 1px; }

  .audit-note {
    background: rgba(245, 158, 11, 0.10); border-left: 3px solid var(--warn);
    padding: 6px 8px; border-radius: 4px; font-size: 11px; color: #fde68a; line-height: 1.45;
  }
  .card-actions { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: auto; padding-top: 4px; }
  .btn-3d {
    flex: 1; background: linear-gradient(135deg, #0284c7, #2563eb); color: #fff; border: none;
    border-radius: 7px; padding: 7px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
  }
  .btn-3d:hover { filter: brightness(1.12); }
  .btn-link {
    background: #0f172a; color: var(--accent); border: 1px solid var(--border);
    border-radius: 7px; padding: 6px 9px; font-size: 11.5px; font-weight: 600;
  }

  /* Summary Table */
  .table-wrap { overflow-x: auto; background: var(--card); border: 1px solid var(--border); border-radius: 12px; margin-top: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { padding: 9px 10px; text-align: left; border-bottom: 1px solid #23324a; white-space: nowrap; }
  th { background: #0f172a; color: var(--muted); font-weight: 600; font-size: 11px; position: sticky; top: 0; }
  tbody tr:hover { background: rgba(56, 189, 248, 0.08); cursor: pointer; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }

  /* 3D Inspector Mode */
  #view-inspector {
    display: none; height: calc(100vh - 60px); width: 100%;
    grid-template-columns: 270px 1fr 370px; overflow: hidden;
  }
  #view-inspector.active { display: grid; }
  .insp-left {
    background: var(--bg2); border-right: 1px solid var(--border);
    display: flex; flex-direction: column; overflow: hidden;
  }
  .insp-left-hdr { padding: 10px 12px; border-bottom: 1px solid var(--border); font-size: 12px; font-weight: 700; color: var(--accent); }
  .sec-list { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .sec-nav-item {
    padding: 8px 10px; border-radius: 8px; background: var(--card); border: 1px solid var(--border);
    cursor: pointer; transition: 0.14s;
  }
  .sec-nav-item:hover { border-color: var(--accent); }
  .sec-nav-item.active { border-color: var(--accent); background: #172554; box-shadow: inset 3px 0 0 var(--accent); }
  .sec-nav-item .ni-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; }
  .sec-nav-item .ni-sub { font-size: 10.5px; color: var(--muted); margin-top: 3px; }

  .insp-center { position: relative; background: #080d1a; overflow: hidden; }
  #three-host { position: absolute; inset: 0; }
  #three-hud-top {
    position: absolute; top: 12px; left: 12px; right: 12px; pointer-events: none;
    display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; z-index: 10;
  }
  .hud-pill {
    pointer-events: auto; background: rgba(15, 23, 42, 0.88); backdrop-filter: blur(8px);
    border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; font-size: 12px;
  }
  #three-controls {
    position: absolute; left: 12px; bottom: 12px; z-index: 10;
    background: rgba(15, 23, 42, 0.90); backdrop-filter: blur(8px);
    border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; font-size: 11.5px;
    display: flex; flex-direction: column; gap: 6px; min-width: 245px;
  }
  .ctrl-line { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .ctrl-line label { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
  .cam-btns { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; margin-top: 2px; }
  .cam-btns button {
    background: #0f172a; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 5px 4px; font-size: 11px; cursor: pointer;
  }
  .cam-btns button:hover { border-color: var(--accent); color: var(--accent); }

  #three-legend {
    position: absolute; right: 12px; bottom: 12px; z-index: 10;
    background: rgba(15, 23, 42, 0.90); border: 1px solid var(--border); border-radius: 10px;
    padding: 9px 11px; font-size: 11px; display: flex; flex-direction: column; gap: 5px;
  }
  .grad { width: 140px; height: 9px; border-radius: 4px; background: linear-gradient(90deg, #3b4cc0, #dddddd, #b40426); }
  .grad-lbl { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); }
  #three-error {
    display: none; position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
    z-index: 25; background: #1e293b; border: 1px solid var(--fail); border-radius: 10px;
    padding: 16px 20px; max-width: 420px; font-size: 12.5px; line-height: 1.55;
  }

  .insp-right {
    background: var(--bg2); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; overflow-y: auto; padding: 12px; gap: 11px;
  }
  .r-box { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px; }
  .r-title { font-size: 12px; font-weight: 700; color: var(--accent); margin-bottom: 7px; display: flex; justify-content: space-between; align-items: center; }
  #insp-sec2d-canvas { width: 100%; height: 155px; background: #0b1120; border-radius: 6px; display: block; }
  #insp-pm2d-canvas { width: 100%; height: 185px; background: #0b1120; border-radius: 6px; display: block; }
  .pm2d-tabs { display: flex; gap: 5px; margin-bottom: 6px; }
  .mini-btn {
    background: #0f172a; color: var(--muted); border: 1px solid var(--border);
    border-radius: 5px; padding: 3px 8px; font-size: 11px; cursor: pointer;
  }
  .mini-btn.active { background: #0284c7; color: #fff; border-color: transparent; }

  .r-tabs { display: flex; gap: 6px; margin-bottom: 7px; }
  .r-list { max-height: 250px; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; }
  .f-row {
    background: #0f172a; border: 1px solid #223047; border-radius: 6px; padding: 6px 8px;
    font-size: 11px; display: flex; justify-content: space-between; align-items: center; gap: 6px; cursor: pointer;
  }
  .f-row:hover { border-color: var(--accent); background: #172554; }
  .search-box {
    width: 100%; background: #0f172a; border: 1px solid var(--border); color: var(--text);
    border-radius: 6px; padding: 5px 8px; font-size: 11.5px; margin-bottom: 6px;
  }
  #tooltip {
    position: fixed; pointer-events: none; z-index: 60; display: none;
    background: rgba(11, 17, 32, 0.96); border: 1px solid var(--accent);
    border-radius: 8px; padding: 8px 10px; font-size: 11.5px; line-height: 1.5;
    box-shadow: 0 10px 28px rgba(0,0,0,0.55); max-width: 320px;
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

<header id="topbar">
  <div class="brand">
    <h1 id="proj-title">2#楼 柱截面 GB/T 50010 3D P-M-M 综合报告</h1>
    <div class="sub" id="proj-sub"></div>
  </div>
  <div class="nav-tabs">
    <button class="tab-btn active" id="btn-tab-overview">全部 11 截面总览 (Gallery)</button>
    <button class="tab-btn" id="btn-tab-inspector">交互式 3D P-M-M 精查</button>
  </div>
</header>

<!-- MODE 1: OVERVIEW GALLERY -->
<main id="view-overview">
  <div class="kpi-strip" id="overview-kpis"></div>
  <div class="meta-banner" id="meta-banner"></div>
  <div id="gallery-container"></div>

  <div class="group-hdr" style="margin-top:28px;">
    <h2>全截面 CAD 配筋 × GB/T 50010 3D PMM × NSMcp 实时计算结果汇总表</h2>
    <span>点击任意行直接进入对应截面 3D P-M-M 交互视图</span>
  </div>
  <div class="table-wrap">
    <table id="summary-table">
      <thead>
        <tr>
          <th>#</th>
          <th>柱编号 (CAD)</th>
          <th>有效标高/楼层</th>
          <th>截面几何</th>
          <th>材料/配筋</th>
          <th class="num">面积 (mm²)</th>
          <th class="num">实配 As (mm²)</th>
          <th class="num">NSMcp 需配 (mm²)</th>
          <th class="num">NSMcp 最大轴压比</th>
          <th class="num">纯压 N_max (kN)</th>
          <th class="num">验算工况数</th>
          <th class="num">PMM D/C (规范)</th>
          <th class="num">PMM D/C (γ=1.0)</th>
          <th>结论</th>
          <th>独立大样</th>
        </tr>
      </thead>
      <tbody id="summary-tbody"></tbody>
    </table>
  </div>
</main>

<!-- MODE 2: 3D INTERACTIVE INSPECTOR -->
<section id="view-inspector">
  <aside class="insp-left">
    <div class="insp-left-hdr">全部 11 个柱截面大样切换</div>
    <div class="sec-list" id="insp-sec-list"></div>
  </aside>

  <div class="insp-center">
    <div id="three-host"></div>
    <div id="three-error">
      <div style="font-weight:700;color:#f87171;margin-bottom:6px;">Three.js 3D 引擎未能从 CDN 加载</div>
      <div style="color:#cbd5e1;">请确保网络可访问 <code>cdn.jsdelivr.net</code>；右侧 2D 截面图、2D N-Mx / N-My / Mx-My 相关曲线及全部 NSMcp 结果表均可离线正常查看。</div>
    </div>
    <div id="three-hud-top">
      <div class="hud-pill">
        <div id="hud-sec-title" style="font-weight:700;font-size:13.5px;color:#fff;"></div>
        <div id="hud-sec-sub" style="font-size:11px;color:var(--muted);margin-top:2px;"></div>
      </div>
      <div class="hud-pill" id="hud-dc-box" style="text-align:right;"></div>
    </div>

    <div id="three-controls">
      <div class="ctrl-line">
        <span>包络面透明度</span>
        <input type="range" id="c-opacity" min="0.05" max="0.95" step="0.05" value="0.40" style="width:125px;" />
      </div>
      <div class="ctrl-line">
        <label><input type="checkbox" id="c-surface" checked /> PMM 曲面</label>
        <label><input type="checkbox" id="c-wire" /> 三角线框</label>
      </div>
      <div class="ctrl-line">
        <label><input type="checkbox" id="c-contours" checked /> 等轴力线</label>
        <label><input type="checkbox" id="c-meridians" checked /> 经线</label>
      </div>
      <div class="ctrl-line">
        <label><input type="checkbox" id="c-slices" checked /> 0°/45°/90° 切片</label>
        <label><input type="checkbox" id="c-rays" checked /> 控制射线</label>
      </div>
      <div class="ctrl-line">
        <label><input type="checkbox" id="c-forces" checked /> NSMcp 内力点</label>
        <label><input type="checkbox" id="c-spin" /> 自动旋转</label>
      </div>
      <div class="ctrl-line" style="border-top:1px solid #223047;padding-top:5px;">
        <label title="按 GB 50011 表5.4.2，地震组合将需求乘以 γ_RE=0.80 投影至 R 包络面"><input type="checkbox" id="c-use-gamma" checked /> 地震工况按 γ_RE=0.80 折算</label>
      </div>
      <div class="cam-btns">
        <button id="cam-iso">轴测</button>
        <button id="cam-top">Mx-My</button>
        <button id="cam-front">N-Mx</button>
        <button id="cam-side">N-My</button>
      </div>
    </div>

    <div id="three-legend">
      <div style="font-weight:600;">轴力 N (kN，受压为正)</div>
      <div class="grad"></div>
      <div class="grad-lbl"><span id="lg-min"></span><span>0</span><span id="lg-max"></span></div>
      <div style="display:flex;gap:10px;">
        <span><span style="color:#22c55e;">●</span> 安全 (D/C≤1)</span>
        <span><span style="color:#ef4444;">●</span> 超限 (D/C&gt;1)</span>
      </div>
      <div style="font-size:10px;color:var(--muted);">红=+Mx · 绿=+My · 蓝=+N</div>
    </div>
  </div>

  <aside class="insp-right">
    <div class="r-box">
      <div class="r-title">
        <span>2D 截面与实配纵筋 (CAD 原图 1:3 还原)</span>
        <span id="insp-sec2d-meta" style="color:var(--muted);font-weight:400;"></span>
      </div>
      <canvas id="insp-sec2d-canvas" width="330" height="155"></canvas>
      <div id="insp-audit-box" style="margin-top:7px;"></div>
    </div>

    <div class="r-box">
      <div class="r-title">
        <span>2D 精确切片包络曲线 (离线可用)</span>
        <div class="pm2d-tabs">
          <button class="mini-btn active" data-pm="nmx">N-Mx</button>
          <button class="mini-btn" data-pm="nmy">N-My</button>
          <button class="mini-btn" data-pm="mxmy">Mx-My (N=0)</button>
        </div>
      </div>
      <canvas id="insp-pm2d-canvas" width="330" height="185"></canvas>
    </div>

    <div class="r-box" style="flex:1;display:flex;flex-direction:column;">
      <div class="r-tabs">
        <button class="mini-btn active" id="rtab-forces">控制组合内力 (Top D/C)</button>
        <button class="mini-btn" id="rtab-nsmcp">NSMcp 柱配筋/轴压比</button>
      </div>
      <input type="text" class="search-box" id="r-search" placeholder="筛选 FemId / 柱编号 / 工况..." />
      <div class="r-list" id="r-list"></div>
    </div>
  </aside>
</section>

<div id="tooltip"></div>

<script id="app-data" type="application/json">__APP_JSON__</script>
<script>
  window.__THREE_READY__ = false;
  window.setTimeout(() => {
    if (!window.__THREE_READY__) {
      const el = document.getElementById('three-error');
      if (el) el.style.display = 'block';
    }
  }, 6000);
</script>
<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

window.__THREE_READY__ = true;

const APP = JSON.parse(document.getElementById('app-data').textContent);
const SECTIONS = APP.sections;
const esc = (s) => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');

// Header & Meta
document.getElementById('proj-title').textContent = APP.project.title;
document.getElementById('proj-sub').textContent = `${APP.project.cad_source}  |  ${APP.project.nsmcp_source}`;

// Global KPIs
const totalCols = SECTIONS.reduce((a, s) => a + s.matched_col_instances, 0);
const totalStates = SECTIONS.reduce((a, s) => a + s.total_combo_states, 0);
const passSecs = SECTIONS.filter(s => s.fail_count_code === 0).length;
const worstSec = [...SECTIONS].sort((a, b) => b.max_dc_code - a.max_dc_code)[0];
const worstUcSec = [...SECTIONS].sort((a, b) => b.nsmcp_max_uc - a.nsmcp_max_uc)[0];
const rebarDeficitSecs = SECTIONS.filter(s => s.nsmcp_max_mainbar_mm2 > s.as_prov_mm2).length;

const kpis = [
  { lbl: 'CAD 柱截面大样总数', val: `${SECTIONS.length} 类`, sub: '含 2 类斜边梯形异形柱 (2-KZ-3)', cls: 'c-acc' },
  { lbl: '匹配 NSMcp 柱构件实例', val: `${totalCols} 根`, sub: '地下室至五层 (F1~F6) 100% 映射', cls: 'c-acc' },
  { lbl: '3D PMM 验算组合工况', val: totalStates.toLocaleString(), sub: '来自实时 NSMcp 柱基本荷载组合', cls: '' },
  { lbl: '3D PMM 截面通过率 (γ_RE)', val: `${passSecs} / ${SECTIONS.length}`, sub: `最不利: #0${worstSec.cell_index} ${worstSec.cad_mark.split('/')[0]} (D/C=${worstSec.max_dc_code.toFixed(3)})`, cls: passSecs === SECTIONS.length ? 'c-pass' : 'c-fail' },
  { lbl: 'NSMcp 最大轴压比 Uc', val: worstUcSec.nsmcp_max_uc.toFixed(2), sub: `限值 ${worstUcSec.nsmcp_uc_limit.toFixed(2)} (#${String(worstUcSec.cell_index).padStart(2,'0')} 地下室)`, cls: worstUcSec.nsmcp_max_uc > worstUcSec.nsmcp_uc_limit ? 'c-warn' : 'c-pass' },
  { lbl: 'NSMcp 需配筋 > CAD 实配', val: `${rebarDeficitSecs} 类`, sub: '#02 (一层 2-KZ-2/2b) 与 #09 (地下室)', cls: rebarDeficitSecs > 0 ? 'c-warn' : 'c-pass' },
];
document.getElementById('overview-kpis').innerHTML = kpis.map(k => `
  <div class="kpi-card">
    <div class="k-lbl">${k.lbl}</div>
    <div class="k-val ${k.cls}">${k.val}</div>
    <div class="k-sub">${k.sub}</div>
  </div>
`).join('');

document.getElementById('meta-banner').innerHTML = `
  <div><b>计算依据：</b>${esc(APP.project.code_ref)}</div>
  <div><b>生成日期：</b>${esc(APP.project.generated_date)} · <b>3D 引擎：</b>Gmsh/Green 解析积分 + Three.js</div>
`;

// --- Helper: Build Scaled 2D Cross-Section SVG for Overview Cards ---
function buildSectionSVG(sec) {
  const s2d = sec.scene_payload.section_2d;
  if (!s2d || !s2d.edges.length) return '';
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const [p1, p2] of s2d.edges) {
    minX = Math.min(minX, p1[0], p2[0]); maxX = Math.max(maxX, p1[0], p2[0]);
    minY = Math.min(minY, p1[1], p2[1]); maxY = Math.max(maxY, p1[1], p2[1]);
  }
  const W = 120, H = 116, pad = 12;
  const sc = Math.min((W - 2*pad) / Math.max(maxX - minX, 1), (H - 2*pad) / Math.max(maxY - minY, 1));
  const ox = (W - (maxX - minX)*sc)/2, oy = (H - (maxY - minY)*sc)/2;
  const mx = x => (ox + (x - minX)*sc).toFixed(1);
  const my = y => (H - (oy + (y - minY)*sc)).toFixed(1);

  const lines = s2d.edges.map(([p1, p2]) => `<line x1="${mx(p1[0])}" y1="${my(p1[1])}" x2="${mx(p2[0])}" y2="${my(p2[1])}" stroke="#38bdf8" stroke-width="1.7"/>`).join('');
  const bars = s2d.rebars.map(rb => `<circle cx="${mx(rb.x)}" cy="${my(rb.y)}" r="${Math.max(2.1, rb.d * sc * 0.45).toFixed(1)}" fill="#f97316"/>`).join('');
  const [cx, cy] = s2d.ref_origin;
  const cross = `<line x1="${Number(mx(cx))-4}" y1="${my(cy)}" x2="${Number(mx(cx))+4}" y2="${my(cy)}" stroke="#facc15" stroke-width="1"/><line x1="${mx(cx)}" y1="${Number(my(cy))-4}" x2="${mx(cx)}" y2="${Number(my(cy))+4}" stroke="#facc15" stroke-width="1"/>`;
  return `<svg viewBox="0 0 ${W} ${H}">${lines}${cross}${bars}</svg>`;
}

// --- Helper: Build Compact 2D N-Mx Envelope + Demand SVG for Overview Cards ---
function buildMiniPMMSVG(sec) {
  const s0 = sec.slice_2d['0'], s180 = sec.slice_2d['180'];
  const W = 190, H = 116, pad = 12;
  const allM = [...s0.Mx, ...s180.Mx];
  const allN = [...s0.N, ...s180.N];
  const maxM = Math.max(...allM.map(Math.abs), 100) * 1.08;
  const minN = Math.min(...allN) * 1.08;
  const maxN = Math.max(...allN) * 1.06;
  const mapX = m => (pad + (m + maxM) / (2 * maxM) * (W - 2*pad)).toFixed(1);
  const mapY = n => (H - pad - (n - minN) / (maxN - minN) * (H - 2*pad)).toFixed(1);

  // Build closed polygon path: s0 top->bottom, then s180 bottom->top
  const pts = [];
  for (let i = 0; i < s0.N.length; i++) pts.push(`${mapX(s0.Mx[i])},${mapY(s0.N[i])}`);
  for (let i = s180.N.length - 1; i >= 0; i--) pts.push(`${mapX(s180.Mx[i])},${mapY(s180.N[i])}`);

  const axes = `
    <line x1="${mapX(-maxM)}" y1="${mapY(0)}" x2="${mapX(maxM)}" y2="${mapY(0)}" stroke="#334155" stroke-width="0.8"/>
    <line x1="${mapX(0)}" y1="${mapY(minN)}" x2="${mapX(0)}" y2="${mapY(maxN)}" stroke="#334155" stroke-width="0.8"/>
  `;
  const env = `<polygon points="${pts.join(' ')}" fill="rgba(56,189,248,0.14)" stroke="#38bdf8" stroke-width="1.4"/>`;
  // Plot top 60 demand points (scaled by gamma_RE for seismic)
  const dots = (sec.scene_payload.forces || []).slice(0, 60).map(f => {
    const g = f.gamma_RE || 1.0;
    const m = f.Mx_kNm * g, n = f.N_kN * g;
    const col = f.is_safe_code ? '#22c55e' : '#ef4444';
    return `<circle cx="${mapX(m)}" cy="${mapY(n)}" r="${f.is_safe_code ? 1.8 : 2.6}" fill="${col}" fill-opacity="0.85"/>`;
  }).join('');
  return `<svg viewBox="0 0 ${W} ${H}">${axes}${env}${dots}</svg>`;
}

// --- Render Overview Gallery Grouped by Row ---
const groups = [];
const groupMap = new Map();
for (const s of SECTIONS) {
  if (!groupMap.has(s.row_group)) {
    const arr = [];
    groupMap.set(s.row_group, arr);
    groups.push([s.row_group, arr]);
  }
  groupMap.get(s.row_group).push(s);
}

const galleryEl = document.getElementById('gallery-container');
galleryEl.innerHTML = groups.map(([gName, items]) => `
  <div class="group-hdr">
    <h2>${esc(gName)}</h2>
    <span>${items.length} 个柱截面大样</span>
  </div>
  <div class="cards-grid">
    ${items.map(s => {
      const pmmOk = s.fail_count_code === 0;
      const asOk = s.as_prov_mm2 >= s.nsmcp_max_mainbar_mm2;
      const badgeCls = !pmmOk ? 'fail' : (!asOk ? 'warn' : 'pass');
      const badgeTxt = !pmmOk ? `PMM 超限 D/C=${s.max_dc_code.toFixed(3)}` : (!asOk ? `PMM 通过 · NSMcp需配偏大` : `通过 D/C=${s.max_dc_code.toFixed(3)}`);
      return `
      <div class="sec-card ${!pmmOk ? 'has-fail' : ''}" data-idx="${s.cell_index - 1}">
        <div class="card-top">
          <div>
            <div class="card-title">#${String(s.cell_index).padStart(2,'0')} ${esc(s.cad_mark)}</div>
            <div class="card-elev">${esc(s.effective_elev)} · ${esc(s.shape_desc)}</div>
          </div>
          <span class="pill ${badgeCls}">${badgeTxt}</span>
        </div>
        <div class="card-visuals">
          <div class="vis-box">
            ${buildSectionSVG(s)}
            <div class="vis-cap">${esc(s.concrete_grade)} · ${esc(s.rebar_spec)} (ρ=${s.rho_prov_pct.toFixed(2)}%)</div>
          </div>
          <div class="vis-box">
            ${buildMiniPMMSVG(s)}
            <div class="vis-cap">N-Mx 包络 (Nmax=${s.N_max_kN.toFixed(0)} kN)</div>
          </div>
        </div>
        <div class="spec-grid">
          <div class="spec-item"><div class="sl">NSMcp 需配 / 实配</div><div class="sv ${asOk ? 'c-pass' : 'c-fail'}">${s.nsmcp_max_mainbar_mm2.toFixed(0)} / ${s.as_prov_mm2.toFixed(0)}</div></div>
          <div class="spec-item"><div class="sl">NSMcp 最大轴压比</div><div class="sv ${s.nsmcp_max_uc > s.nsmcp_uc_limit ? 'c-warn' : ''}">${s.nsmcp_max_uc.toFixed(2)} / ${s.nsmcp_uc_limit.toFixed(2)}</div></div>
          <div class="spec-item"><div class="sl">匹配柱数 / 工况</div><div class="sv">${s.matched_col_instances} 根 / ${s.total_combo_states}</div></div>
        </div>
        ${s.audit_note ? `<div class="audit-note">${esc(s.audit_note)}</div>` : ''}
        <div class="card-actions">
          <button class="btn-3d" data-open3d="${s.cell_index - 1}">查看 3D P-M-M 交互模型</button>
          <a class="btn-link" href="${esc(s.standalone_html)}" target="_blank" onclick="event.stopPropagation();">独立页</a>
          <a class="btn-link" href="${esc(s.check_csv)}" target="_blank" onclick="event.stopPropagation();">CSV</a>
        </div>
      </div>`;
    }).join('')}
  </div>
`).join('');

// Render Summary Table
document.getElementById('summary-tbody').innerHTML = SECTIONS.map(s => {
  const pmmOk = s.fail_count_code === 0;
  const asOk = s.as_prov_mm2 >= s.nsmcp_max_mainbar_mm2;
  return `
  <tr data-open3d="${s.cell_index - 1}">
    <td><b>#${String(s.cell_index).padStart(2,'0')}</b></td>
    <td><b>${esc(s.cad_mark)}</b></td>
    <td>${esc(s.effective_elev)}</td>
    <td>${esc(s.shape_desc)}</td>
    <td>${esc(s.concrete_grade)} / ${esc(s.rebar_spec)} (${esc(s.stirrup_spec)})</td>
    <td class="num">${s.area_mm2.toLocaleString()}</td>
    <td class="num">${s.as_prov_mm2.toLocaleString()}</td>
    <td class="num ${asOk ? '' : 'c-fail'}"><b>${s.nsmcp_max_mainbar_mm2.toLocaleString()}</b></td>
    <td class="num ${s.nsmcp_max_uc > s.nsmcp_uc_limit ? 'c-warn' : ''}">${s.nsmcp_max_uc.toFixed(2)}</td>
    <td class="num">${s.N_max_kN.toLocaleString()}</td>
    <td class="num">${s.total_combo_states.toLocaleString()}</td>
    <td class="num ${pmmOk ? 'c-pass' : 'c-fail'}"><b>${s.max_dc_code.toFixed(3)}</b></td>
    <td class="num">${s.max_dc_raw.toFixed(3)}</td>
    <td><span class="pill ${pmmOk ? (asOk ? 'pass' : 'warn') : 'fail'}">${pmmOk ? (asOk ? '通过' : 'PMM通过/配筋核查') : `超限(${s.fail_count_code})`}</span></td>
    <td><a href="${esc(s.standalone_html)}" target="_blank" onclick="event.stopPropagation();">打开</a></td>
  </tr>`;
}).join('');

// --- Navigation between Overview and 3D Inspector ---
const viewOverview = document.getElementById('view-overview');
const viewInspector = document.getElementById('view-inspector');
const btnTabOverview = document.getElementById('btn-tab-overview');
const btnTabInspector = document.getElementById('btn-tab-inspector');

let currentIdx = 0;
let currentPM2D = 'nmx';
let currentRightTab = 'forces';
let threeInitDone = false;

function showMode(mode, idx = null) {
  if (idx !== null) currentIdx = idx;
  if (mode === 'overview') {
    viewOverview.style.display = 'block';
    viewInspector.classList.remove('active');
    btnTabOverview.classList.add('active');
    btnTabInspector.classList.remove('active');
  } else {
    viewOverview.style.display = 'none';
    viewInspector.classList.add('active');
    btnTabOverview.classList.remove('active');
    btnTabInspector.classList.add('active');
    if (!threeInitDone) initThree();
    loadSectionInInspector(currentIdx);
    requestAnimationFrame(resizeThree);
  }
}

btnTabOverview.onclick = () => showMode('overview');
btnTabInspector.onclick = () => showMode('inspector');

document.querySelectorAll('[data-open3d]').forEach(el => {
  el.addEventListener('click', (e) => {
    e.stopPropagation();
    showMode('inspector', Number(el.dataset.open3d));
  });
});
document.querySelectorAll('.sec-card').forEach(el => {
  el.addEventListener('click', () => showMode('inspector', Number(el.dataset.idx)));
});

// Build Left Rail Selector in Inspector
const secListEl = document.getElementById('insp-sec-list');
secListEl.innerHTML = SECTIONS.map((s, idx) => {
  const ok = s.fail_count_code === 0;
  return `
  <div class="sec-nav-item" data-nav="${idx}">
    <div class="ni-top">
      <span>#${String(s.cell_index).padStart(2,'0')} ${esc(s.cad_mark.split('/')[0].trim())}</span>
      <span class="pill ${ok ? 'pass' : 'fail'}" style="font-size:10px;padding:1px 6px;">${s.max_dc_code.toFixed(2)}</span>
    </div>
    <div class="ni-sub">${esc(s.effective_elev)} · ${esc(s.concrete_grade)} ${esc(s.rebar_spec)}</div>
    <div class="ni-sub">${esc(s.shape_desc)} · ${s.matched_col_instances}根</div>
  </div>`;
}).join('');
secListEl.querySelectorAll('.sec-nav-item').forEach(el => {
  el.addEventListener('click', () => loadSectionInInspector(Number(el.dataset.nav)));
});

// --- Three.js Interactive Viewport Engine ---
let scene, camera, renderer, controls, dynamicRoot;
let pmmMesh, pmmMat, wireMesh, contourGroup, meridianGroup, sliceGroup, forceGroup, rayGroup;
let pickables = [];
let curZScale = 1.0, curSpanM = 500, curCenterY = 0;

function initThree() {
  threeInitDone = true;
  const host = document.getElementById('three-host');
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x080d1a);

  camera = new THREE.PerspectiveCamera(45, Math.max(host.clientWidth, 1) / Math.max(host.clientHeight, 1), 1, 1e6);
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(host.clientWidth, host.clientHeight);
  host.appendChild(renderer.domElement);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;

  scene.add(new THREE.AmbientLight(0xffffff, 0.72));
  const d1 = new THREE.DirectionalLight(0xffffff, 0.85); d1.position.set(1.5, 2.5, 1.8); scene.add(d1);
  const d2 = new THREE.DirectionalLight(0x93c5fd, 0.45); d2.position.set(-2.0, -1.0, -1.5); scene.add(d2);

  dynamicRoot = new THREE.Group();
  scene.add(dynamicRoot);

  // Bind Controls
  document.getElementById('c-opacity').addEventListener('input', e => { if (pmmMat) pmmMat.opacity = parseFloat(e.target.value); });
  document.getElementById('c-surface').addEventListener('change', e => { if (pmmMesh) pmmMesh.visible = e.target.checked; });
  document.getElementById('c-wire').addEventListener('change', e => { if (wireMesh) wireMesh.visible = e.target.checked; });
  document.getElementById('c-contours').addEventListener('change', e => { if (contourGroup) contourGroup.visible = e.target.checked; });
  document.getElementById('c-meridians').addEventListener('change', e => { if (meridianGroup) meridianGroup.visible = e.target.checked; });
  document.getElementById('c-slices').addEventListener('change', e => { if (sliceGroup) sliceGroup.visible = e.target.checked; });
  document.getElementById('c-rays').addEventListener('change', e => { if (rayGroup) rayGroup.visible = e.target.checked; });
  document.getElementById('c-forces').addEventListener('change', e => { if (forceGroup) forceGroup.visible = e.target.checked; });
  document.getElementById('c-spin').addEventListener('change', e => { controls.autoRotate = e.target.checked; });
  document.getElementById('c-use-gamma').addEventListener('change', () => {
    rebuildForces3D(SECTIONS[currentIdx]);
    drawPM2D(SECTIONS[currentIdx]);
  });

  document.getElementById('cam-iso').onclick = () => setCam(curSpanM * 1.85, curSpanM * 1.2, curSpanM * 1.85);
  document.getElementById('cam-top').onclick = () => setCam(0, curSpanM * 3.1, 0.01);
  document.getElementById('cam-front').onclick = () => setCam(0, 0, curSpanM * 2.9);
  document.getElementById('cam-side').onclick = () => setCam(curSpanM * 2.9, 0, 0);

  // Raycaster Tooltip
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  const tooltip = document.getElementById('tooltip');
  renderer.domElement.addEventListener('pointermove', e => {
    if (!forceGroup || !forceGroup.visible) { tooltip.style.display = 'none'; return; }
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(pickables, false);
    if (hits.length) {
      const f = hits[0].object.userData.force;
      const useG = document.getElementById('c-use-gamma').checked;
      const dc = useG ? f.dc_code : f.dc_ratio;
      const ok = dc <= 1.0;
      tooltip.style.display = 'block';
      tooltip.style.left = `${Math.min(e.clientX + 14, window.innerWidth - 330)}px`;
      tooltip.style.top = `${Math.min(e.clientY + 14, window.innerHeight - 170)}px`;
      tooltip.innerHTML = `
        <div style="font-weight:700;color:${ok ? '#22c55e' : '#ef4444'};">${esc(f.case_id)} (${ok ? 'PASS' : 'FAIL'})</div>
        <div>构件: <b>${esc(f.member_id)}</b> · ${esc(f.station)}</div>
        <div>N = <b>${f.N_kN.toFixed(1)} kN</b> | Mx = <b>${f.Mx_kNm.toFixed(1)}</b> | My = <b>${f.My_kNm.toFixed(1)} kN·m</b></div>
        <div>规范 D/C (γ_RE=${f.gamma_RE.toFixed(2)}): <b>${f.dc_code.toFixed(4)}</b> | 原始 D/C (γ=1.0): ${f.dc_ratio.toFixed(4)}</div>
      `;
    } else {
      tooltip.style.display = 'none';
    }
  });
  renderer.domElement.addEventListener('pointerleave', () => { tooltip.style.display = 'none'; });

  window.addEventListener('resize', resizeThree);
  (function animate() {
    requestAnimationFrame(animate);
    if (viewInspector.classList.contains('active')) {
      controls.update();
      renderer.render(scene, camera);
    }
  })();
}

function resizeThree() {
  if (!renderer) return;
  const host = document.getElementById('three-host');
  const w = Math.max(host.clientWidth, 1), h = Math.max(host.clientHeight, 1);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
}

function setCam(dx, dy, dz) {
  controls.target.set(0, curCenterY, 0);
  camera.position.set(dx, curCenterY + dy, dz);
  controls.update();
}

const toScene = (mx, my, n) => new THREE.Vector3(mx, n * curZScale, -my);

function clearGroup(grp) {
  while (grp.children.length > 0) {
    const ch = grp.children[0];
    grp.remove(ch);
    if (ch.geometry) ch.geometry.dispose();
    if (ch.material) {
      if (Array.isArray(ch.material)) ch.material.forEach(m => m.dispose());
      else ch.material.dispose();
    }
  }
}

function makeAxisLabel(text, colorHex, pos, spanM) {
  const c = document.createElement('canvas'); c.width = 256; c.height = 64;
  const ctx = c.getContext('2d');
  ctx.font = 'bold 28px Segoe UI, sans-serif'; ctx.fillStyle = colorHex;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(text, 128, 32);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false }));
  sp.position.copy(pos);
  sp.scale.set(spanM * 0.34, spanM * 0.085, 1);
  return sp;
}

function rebuildForces3D(sec) {
  if (!dynamicRoot) return;
  if (forceGroup) { clearGroup(forceGroup); dynamicRoot.remove(forceGroup); }
  if (rayGroup) { clearGroup(rayGroup); dynamicRoot.remove(rayGroup); }

  const DATA = sec.scene_payload;
  const useG = document.getElementById('c-use-gamma').checked;
  forceGroup = new THREE.Group();
  rayGroup = new THREE.Group();
  pickables = [];

  const sPass = new THREE.SphereGeometry(curSpanM * 0.020, 14, 14);
  const sFail = new THREE.SphereGeometry(curSpanM * 0.029, 16, 16);
  const sCap = new THREE.SphereGeometry(curSpanM * 0.015, 12, 12);

  (DATA.forces || []).forEach((f, idx) => {
    const g = useG ? (f.gamma_RE || 1.0) : 1.0;
    const dc = useG ? f.dc_code : f.dc_ratio;
    const ok = dc <= 1.0;
    const pos = toScene(f.demand[0] * g, f.demand[1] * g, f.demand[2] * g);
    const mat = new THREE.MeshStandardMaterial({
      color: ok ? 0x22c55e : 0xef4444,
      emissive: ok ? 0x052e16 : 0x450a0a,
      roughness: 0.25, metalness: 0.15
    });
    const m = new THREE.Mesh(ok ? sPass : sFail, mat);
    m.position.copy(pos);
    m.userData = { force: f, idx };
    forceGroup.add(m);
    pickables.push(m);

    if (idx < 5) {
      const o = toScene(f.origin[0], f.origin[1], f.origin[2]);
      const cap = toScene(f.capacity[0], f.capacity[1], f.capacity[2]);
      rayGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([o, pos]), new THREE.LineBasicMaterial({ color: ok ? 0xfacc15 : 0xef4444 })));
      rayGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([pos, cap]), new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.78 })));
      const cm = new THREE.Mesh(sCap, new THREE.MeshBasicMaterial({ color: 0x38bdf8 }));
      cm.position.copy(cap);
      rayGroup.add(cm);
    }
  });

  forceGroup.visible = document.getElementById('c-forces').checked;
  rayGroup.visible = document.getElementById('c-rays').checked;
  dynamicRoot.add(forceGroup);
  dynamicRoot.add(rayGroup);
}

function loadSectionInInspector(idx) {
  currentIdx = idx;
  const sec = SECTIONS[idx];
  const DATA = sec.scene_payload;
  const META = DATA.meta;

  // Highlight left nav
  secListEl.querySelectorAll('.sec-nav-item').forEach(el => {
    el.classList.toggle('active', Number(el.dataset.nav) === idx);
  });

  // Update HUD
  document.getElementById('hud-sec-title').textContent = `#${String(sec.cell_index).padStart(2,'0')} ${sec.cad_mark} · ${sec.effective_elev}`;
  document.getElementById('hud-sec-sub').textContent = `${sec.shape_desc} | 混凝土 ${sec.concrete_grade} (fc=${META.fc_MPa}MPa) | 纵筋 ${sec.rebar_grade} ${sec.rebar_spec} (ρ=${sec.rho_prov_pct.toFixed(2)}%) | 箍筋 ${sec.stirrup_spec}`;
  const ok = sec.fail_count_code === 0;
  document.getElementById('hud-dc-box').innerHTML = `
    <div style="font-size:13px;font-weight:800;color:${ok ? '#22c55e' : '#ef4444'};">D/C = ${sec.max_dc_code.toFixed(3)} (${ok ? '安全 PASS' : '超限 ' + sec.fail_count_code + ' 组'})</div>
    <div style="font-size:11px;color:var(--muted);">NSMcp 需配 ${sec.nsmcp_max_mainbar_mm2.toFixed(0)} / 实配 ${sec.as_prov_mm2.toFixed(0)} mm² · Uc=${sec.nsmcp_max_uc.toFixed(2)}</div>
  `;
  document.getElementById('lg-min').textContent = `${META.N_min_kN.toFixed(0)}`;
  document.getElementById('lg-max').textContent = `${META.N_max_kN.toFixed(0)}`;

  // Build 3D scene
  clearGroup(dynamicRoot);
  curZScale = META.z_scale;
  curSpanM = META.span_m;
  curCenterY = 0.5 * (META.N_max_kN + META.N_min_kN) * curZScale;

  // Surface Mesh
  const rawPos = DATA.mesh.positions;
  const nV = rawPos.length / 3;
  const sPos = new Float32Array(rawPos.length);
  for (let i = 0; i < nV; i++) {
    sPos[3*i] = rawPos[3*i];
    sPos[3*i + 1] = rawPos[3*i + 2] * curZScale;
    sPos[3*i + 2] = -rawPos[3*i + 1];
  }
  const rawIdx = DATA.mesh.indices;
  const flipIdx = new Uint32Array(rawIdx.length);
  for (let i = 0; i < rawIdx.length; i += 3) {
    flipIdx[i] = rawIdx[i]; flipIdx[i+1] = rawIdx[i+2]; flipIdx[i+2] = rawIdx[i+1];
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(sPos, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(DATA.mesh.colors, 3));
  geo.setIndex(new THREE.BufferAttribute(flipIdx, 1));
  geo.computeVertexNormals();

  pmmMat = new THREE.MeshPhongMaterial({
    vertexColors: true, transparent: true, opacity: parseFloat(document.getElementById('c-opacity').value),
    side: THREE.DoubleSide, shininess: 40, depthWrite: false
  });
  pmmMesh = new THREE.Mesh(geo, pmmMat);
  pmmMesh.visible = document.getElementById('c-surface').checked;
  dynamicRoot.add(pmmMesh);

  wireMesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x94a3b8, wireframe: true, transparent: true, opacity: 0.18 }));
  wireMesh.visible = document.getElementById('c-wire').checked;
  dynamicRoot.add(wireMesh);

  // Contours
  contourGroup = new THREE.Group();
  for (const c of DATA.contours) {
    const pts = c.points.map(p => toScene(p[0], p[1], p[2]));
    contourGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({
      color: c.is_zero ? 0xfacc15 : 0x64748b, transparent: true, opacity: c.is_zero ? 0.95 : 0.55
    })));
  }
  contourGroup.visible = document.getElementById('c-contours').checked;
  dynamicRoot.add(contourGroup);

  // Meridians
  meridianGroup = new THREE.Group();
  for (const m of DATA.meridians) {
    const pts = m.map(p => toScene(p[0], p[1], p[2]));
    meridianGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0x475569, transparent: true, opacity: 0.42 })));
  }
  meridianGroup.visible = document.getElementById('c-meridians').checked;
  dynamicRoot.add(meridianGroup);

  // Slices
  sliceGroup = new THREE.Group();
  const sPal = [0xf43f5e, 0xf97316, 0x06b6d4];
  (DATA.slices || []).forEach((sl, si) => {
    if (!sl.points || sl.points.length < 2) return;
    const pts = sl.points.map(p => toScene(p[0], p[1], p[2]));
    const curve = new THREE.CatmullRomCurve3(pts);
    const tGeo = new THREE.TubeGeometry(curve, Math.max(48, pts.length*3), curSpanM * 0.008, 8, false);
    sliceGroup.add(new THREE.Mesh(tGeo, new THREE.MeshStandardMaterial({ color: sPal[si % sPal.length], roughness: 0.35 })));
  });
  sliceGroup.visible = document.getElementById('c-slices').checked;
  dynamicRoot.add(sliceGroup);

  // Axes & Grid
  const axSpan = curSpanM * 0.85;
  dynamicRoot.add(new THREE.GridHelper(axSpan * 2.2, 16, 0x334155, 0x1e293b));
  const mkAx = (a, b, col) => new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), new THREE.LineBasicMaterial({ color: col }));
  dynamicRoot.add(mkAx(toScene(-axSpan, 0, 0), toScene(axSpan, 0, 0), 0xef4444));
  dynamicRoot.add(mkAx(toScene(0, -axSpan, 0), toScene(0, axSpan, 0), 0x22c55e));
  dynamicRoot.add(mkAx(toScene(0, 0, META.N_min_kN * 1.15), toScene(0, 0, META.N_max_kN * 1.15), 0x3b82f6));
  dynamicRoot.add(makeAxisLabel('+Mx (kN·m)', '#f87171', toScene(axSpan * 1.12, 0, 0), curSpanM));
  dynamicRoot.add(makeAxisLabel('+My (kN·m)', '#4ade80', toScene(0, axSpan * 1.12, 0), curSpanM));
  dynamicRoot.add(makeAxisLabel('+N (kN)', '#60a5fa', toScene(0, 0, META.N_max_kN * 1.24), curSpanM));

  rebuildForces3D(sec);
  setCam(curSpanM * 1.85, curSpanM * 1.2, curSpanM * 1.85);

  // Update Right Panel 2D Drawings & Lists
  drawSec2D(sec);
  drawPM2D(sec);
  renderRightList();
}

// --- Right Panel 2D Cross-Section Canvas ---
function drawSec2D(sec) {
  document.getElementById('insp-sec2d-meta').textContent = `A=${(sec.area_mm2/1e6).toFixed(3)} m² | ${sec.rebar_count}根Φ${sec.rebar_diam_mm}`;
  document.getElementById('insp-audit-box').innerHTML = sec.audit_note ? `<div class="audit-note">${esc(sec.audit_note)}</div>` : '';
  const cvs = document.getElementById('insp-sec2d-canvas');
  const ctx = cvs.getContext('2d');
  ctx.clearRect(0, 0, cvs.width, cvs.height);
  const s2d = sec.scene_payload.section_2d;
  if (!s2d || !s2d.edges.length) return;

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const [p1, p2] of s2d.edges) {
    minX = Math.min(minX, p1[0], p2[0]); maxX = Math.max(maxX, p1[0], p2[0]);
    minY = Math.min(minY, p1[1], p2[1]); maxY = Math.max(maxY, p1[1], p2[1]);
  }
  const pad = 18;
  const s = Math.min((cvs.width - 2*pad)/Math.max(maxX-minX,1), (cvs.height - 2*pad)/Math.max(maxY-minY,1));
  const ox = (cvs.width - (maxX-minX)*s)/2, oy = (cvs.height - (maxY-minY)*s)/2;
  const mx = x => ox + (x - minX)*s, my = y => cvs.height - (oy + (y - minY)*s);

  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2;
  ctx.beginPath();
  for (const [p1, p2] of s2d.edges) { ctx.moveTo(mx(p1[0]), my(p1[1])); ctx.lineTo(mx(p2[0]), my(p2[1])); }
  ctx.stroke();

  const [cx, cy] = s2d.ref_origin;
  ctx.strokeStyle = '#facc15'; ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.moveTo(mx(cx)-6, my(cy)); ctx.lineTo(mx(cx)+6, my(cy));
  ctx.moveTo(mx(cx), my(cy)-6); ctx.lineTo(mx(cx), my(cy)+6);
  ctx.stroke();

  ctx.fillStyle = '#f97316';
  for (const rb of s2d.rebars) {
    ctx.beginPath(); ctx.arc(mx(rb.x), my(rb.y), Math.max(2.6, rb.d * s * 0.48), 0, Math.PI*2); ctx.fill();
  }
  ctx.fillStyle = '#94a3b8'; ctx.font = '10.5px sans-serif';
  ctx.fillText(`W=${(maxX-minX).toFixed(0)}mm  H=${(maxY-minY).toFixed(0)}mm`, 8, 14);
}

// --- Right Panel 2D PMM Slice Canvas (N-Mx / N-My / Mx-My) ---
function drawPM2D(sec) {
  const cvs = document.getElementById('insp-pm2d-canvas');
  const ctx = cvs.getContext('2d');
  const W = cvs.width, H = cvs.height, padL = 44, padR = 14, padT = 14, padB = 26;
  ctx.clearRect(0, 0, W, H);
  const useG = document.getElementById('c-use-gamma').checked;
  const forces = sec.scene_payload.forces || [];

  if (currentPM2D === 'mxmy') {
    const zeroC = (sec.scene_payload.contours || []).find(c => c.is_zero) || (sec.scene_payload.contours || [])[0];
    if (!zeroC) return;
    const pts = zeroC.points;
    const maxM = Math.max(...pts.map(p => Math.max(Math.abs(p[0]), Math.abs(p[1]))), 100) * 1.15;
    const sc = Math.min((W - padL - padR) / (2*maxM), (H - padT - padB) / (2*maxM));
    const cx = padL + (W - padL - padR)/2, cy = padT + (H - padT - padB)/2;
    const mapX = v => cx + v * sc, mapY = v => cy - v * sc;

    ctx.strokeStyle = '#334155'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padL, cy); ctx.lineTo(W-padR, cy); ctx.moveTo(cx, padT); ctx.lineTo(cx, H-padB); ctx.stroke();

    ctx.fillStyle = 'rgba(250,204,21,0.12)'; ctx.strokeStyle = '#facc15'; ctx.lineWidth = 1.8;
    ctx.beginPath();
    pts.forEach((p, i) => i === 0 ? ctx.moveTo(mapX(p[0]), mapY(p[1])) : ctx.lineTo(mapX(p[0]), mapY(p[1])));
    ctx.closePath(); ctx.fill(); ctx.stroke();

    for (const f of forces.slice(0, 120)) {
      const g = useG ? (f.gamma_RE || 1.0) : 1.0;
      const ok = (useG ? f.dc_code : f.dc_ratio) <= 1.0;
      ctx.fillStyle = ok ? 'rgba(34,197,94,0.75)' : '#ef4444';
      ctx.beginPath(); ctx.arc(mapX(f.Mx_kNm*g), mapY(f.My_kNm*g), ok ? 2.1 : 3.2, 0, Math.PI*2); ctx.fill();
    }
    ctx.fillStyle = '#94a3b8'; ctx.font = '10px sans-serif';
    ctx.fillText(`Mx-My (N≈${zeroC.N_kN.toFixed(0)} kN)`, 8, 12);
    ctx.fillText(`±${maxM.toFixed(0)} kN·m`, W - 64, H - 6);
    return;
  }

  const isX = (currentPM2D === 'nmx');
  const sPos = sec.slice_2d[isX ? '0' : '90'];
  const sNeg = sec.slice_2d[isX ? '180' : '270'];
  const mKey = isX ? 'Mx' : 'My';
  const allM = [...sPos[mKey], ...sNeg[mKey]];
  const allN = [...sPos.N, ...sNeg.N];
  const maxM = Math.max(...allM.map(Math.abs), 100) * 1.12;
  const minN = Math.min(...allN) * 1.10;
  const maxN = Math.max(...allN) * 1.08;
  const mapX = m => padL + (m + maxM) / (2*maxM) * (W - padL - padR);
  const mapY = n => H - padB - (n - minN) / (maxN - minN) * (H - padT - padB);

  // Grid & axes
  ctx.strokeStyle = '#334155'; ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, mapY(0)); ctx.lineTo(W-padR, mapY(0));
  ctx.moveTo(mapX(0), padT); ctx.lineTo(mapX(0), H-padB);
  ctx.stroke();

  // Envelope
  ctx.fillStyle = isX ? 'rgba(244,63,94,0.13)' : 'rgba(6,182,212,0.13)';
  ctx.strokeStyle = isX ? '#f43f5e' : '#06b6d4';
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  sPos.N.forEach((n, i) => i === 0 ? ctx.moveTo(mapX(sPos[mKey][i]), mapY(n)) : ctx.lineTo(mapX(sPos[mKey][i]), mapY(n)));
  for (let i = sNeg.N.length - 1; i >= 0; i--) ctx.lineTo(mapX(sNeg[mKey][i]), mapY(sNeg.N[i]));
  ctx.closePath(); ctx.fill(); ctx.stroke();

  // Demand points
  for (const f of forces.slice(0, 140)) {
    const g = useG ? (f.gamma_RE || 1.0) : 1.0;
    const ok = (useG ? f.dc_code : f.dc_ratio) <= 1.0;
    const mv = (isX ? f.Mx_kNm : f.My_kNm) * g;
    const nv = f.N_kN * g;
    ctx.fillStyle = ok ? 'rgba(34,197,94,0.78)' : '#ef4444';
    ctx.beginPath(); ctx.arc(mapX(mv), mapY(nv), ok ? 2.1 : 3.2, 0, Math.PI*2); ctx.fill();
  }

  ctx.fillStyle = '#94a3b8'; ctx.font = '10px sans-serif';
  ctx.fillText(`+${sec.N_max_kN.toFixed(0)}`, 3, padT + 8);
  ctx.fillText('0', 28, mapY(0) + 3);
  ctx.fillText(`${sec.N_min_kN.toFixed(0)}`, 3, H - padB);
  ctx.fillText(`-${maxM.toFixed(0)}`, padL, H - 7);
  ctx.fillText(`${isX ? 'Mx' : 'My'} (kN·m)`, W/2 - 18, H - 7);
  ctx.fillText(`+${maxM.toFixed(0)}`, W - 46, H - 7);
}

document.querySelectorAll('[data-pm]').forEach(btn => {
  btn.addEventListener('click', () => {
    currentPM2D = btn.dataset.pm;
    document.querySelectorAll('[data-pm]').forEach(b => b.classList.toggle('active', b === btn));
    drawPM2D(SECTIONS[currentIdx]);
  });
});

// --- Right Panel Lists (Top Forces vs NSMcp Live Column Results) ---
const rtabForces = document.getElementById('rtab-forces');
const rtabNsmcp = document.getElementById('rtab-nsmcp');
const rSearch = document.getElementById('r-search');
const rList = document.getElementById('r-list');

rtabForces.onclick = () => { currentRightTab = 'forces'; rtabForces.classList.add('active'); rtabNsmcp.classList.remove('active'); renderRightList(); };
rtabNsmcp.onclick = () => { currentRightTab = 'nsmcp'; rtabNsmcp.classList.add('active'); rtabForces.classList.remove('active'); renderRightList(); };
rSearch.addEventListener('input', renderRightList);

function renderRightList() {
  const sec = SECTIONS[currentIdx];
  const q = rSearch.value.trim().toLowerCase();
  if (currentRightTab === 'forces') {
    const arr = (sec.scene_payload.forces || []).filter(f =>
      !q || f.case_id.toLowerCase().includes(q) || f.member_id.toLowerCase().includes(q)
    );
    rList.innerHTML = arr.slice(0, 120).map(f => {
      const ok = f.is_safe_code;
      return `
      <div class="f-row" data-frank="${f.rank}">
        <div style="min-width:0;">
          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(f.member_id)} · ${esc(f.case_id)}</div>
          <div style="color:var(--muted);font-size:10px;">N=${f.N_kN.toFixed(0)} | Mx=${f.Mx_kNm.toFixed(0)} | My=${f.My_kNm.toFixed(0)} | γ=${f.gamma_RE.toFixed(2)}</div>
        </div>
        <span class="pill ${ok ? 'pass' : 'fail'}" style="font-size:10px;padding:1px 6px;">${f.dc_code.toFixed(3)}</span>
      </div>`;
    }).join('');
    rList.querySelectorAll('.f-row').forEach(row => {
      row.addEventListener('click', () => {
        const rk = Number(row.dataset.frank);
        const f = sec.scene_payload.forces.find(x => x.rank === rk);
        if (!f || !controls) return;
        const g = document.getElementById('c-use-gamma').checked ? (f.gamma_RE || 1.0) : 1.0;
        const target = toScene(f.demand[0]*g, f.demand[1]*g, f.demand[2]*g);
        controls.target.copy(target);
        camera.position.copy(target).add(new THREE.Vector3(curSpanM * 0.85, curSpanM * 0.65, curSpanM * 0.85));
      });
    });
  } else {
    const cols = (sec.col_summaries || []).filter(c =>
      !q || c.mark.toLowerCase().includes(q) || String(c.femId).includes(q) || c.floor_label.toLowerCase().includes(q)
    );
    rList.innerHTML = cols.map(c => {
      const asOk = sec.as_prov_mm2 >= c.mainBar_max;
      return `
      <div class="f-row" style="cursor:default;">
        <div>
          <div style="font-weight:600;">${esc(c.mark)} [FemId=${c.femId}] · F${c.floor_no}</div>
          <div style="color:var(--muted);font-size:10px;">As_req=${c.mainBar_max} (ρ=${c.mainRatio_pct}%) | 角筋=${c.corner} | Uc=${c.uc} (N=${c.uc_force_kN}kN)</div>
        </div>
        <span class="pill ${asOk ? 'pass' : 'fail'}" style="font-size:10px;padding:1px 6px;">${asOk ? '满足' : '超实配'}</span>
      </div>`;
    }).join('');
  }
}
</script>
</body>
</html>
"""


def render_multi_section_pmm_html(
    sections: Sequence[Dict[str, Any]],
    out_html_path: str | Path,
    project_meta: Optional[Dict[str, Any]] = None,
) -> Path:
    """Render a self-contained multi-section interactive 3D+2D PMM HTML report."""
    meta: Dict[str, Any] = {
        "title": "GB/T 50010 柱截面 3D P-M-M 与 NSMcp 实时结果综合报告",
        "cad_source": "AutoCAD ObjectDBX COM",
        "nsmcp_source": "Live NSMcp",
        "code_ref": "GB/T 50010-2010 (2024) 格林公式解析积分 + GB 50011 γ_RE=0.80/1.00",
        "generated_date": datetime.date.today().isoformat(),
    }
    if project_meta:
        meta.update(project_meta)

    payload = {"project": meta, "sections": list(sections)}
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html_text = (
        HTML_DOC
        .replace(
            "<title>2#楼 柱截面 GB/T 50010 3D P-M-M 与 NSMcp 实时结果综合报告</title>",
            f"<title>{html_lib.escape(str(meta['title']))}</title>",
        )
        .replace("__APP_JSON__", payload_json)
    )
    out = Path(out_html_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return out
