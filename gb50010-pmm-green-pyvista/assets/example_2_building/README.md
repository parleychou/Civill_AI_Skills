# Real-World Case Study: 2#楼 Column Layout DWG × Live NSMcp 3D P-M-M Verification

This example package captures the end-to-end production workflow combining:
1. **`pyautocad` (`ObjectDBXClient`)**: Headless in-memory extraction of all **11 column section detail drafts** (224 longitudinal rebar `DONUT` polylines + 2 chamfered right-trapezoid irregular sections `2-KZ-3` + 41 floor-plan column instances) from `S-2-32-01 2#楼 柱定位图（一） -0.050~4.750.dwg` without interfering with the running AutoCAD window.
2. **Live `NSMcp` (`NSMcpLiveClient`)**: Connected to running YJK/Y-GAMA (`penguin-nsmcp v5.0.2612`, `2.yjk`), loaded `NSModel`, matched **236 / 236** tower columns across Floors 1–6 by coordinates (median offset error 50 mm), and retrieved live `混凝土柱配筋`, `柱轴压比`, and `柱基本荷载组合` (**16,815 ULS combinations / 27,848 matched column-end states**).
3. **`gb50010-pmm-green-pyvista` (`GreenPMMSolver` + `render_multi_section_pmm_html`)**: Solved exact GB/T 50010-2010 (2024) 3D P-M-M interaction surfaces via Green's theorem integration, verified every ULS state via Möller–Trumbore 3D ray intersection with GB 50011 $\gamma_{RE}=0.80$ (seismic) / $1.00$ (non-seismic), and rendered both individual 3D PMM drafts and a unified 11-section interactive HTML dashboard.

## Included Assets

| File | Description |
| :--- | :--- |
| `sample_trapezoid_2KZ3_section.json` | Extracted `700×824.5` chamfered right-trapezoid column `2-KZ-3` (`C35`, `20C20`, $A=533,564\text{ mm}^2$) ready for `run_pmm_pipeline.py --section`. |
| `sample_overlimit_2KZ2_F1_section.json` | Extracted `#02 2-KZ-2/2-KZ-2b` (`-0.050~4.750`, `C35`, `700×700`, `20C20`) where independent 3D PMM caught $\text{D/C}=1.044$ matching live NSMcp `mainBar=6,737 > 6,283 mm²`. |
| `sample_nsmcp_live_excerpt.json` | Real live NSMcp JSON response schema excerpt (`混凝土柱配筋`, `柱轴压比`, `柱基本荷载组合`) for `FemId=4594` (`2-KZ-2b`) and `FemId=4619` (`2-KZ-3`). |
| `all_11_sections_summary.json` | Complete verified 11-section benchmark metrics across all 236 matched columns and 27,848 ULS states. |
| `nsview_cards/pmm_nsview_geometry.cs` | Live-verified C# Script Card (`int sectionIndex`: `0` = all 11 gallery, `1..11` = single section; `DataContainer<object>`, 3,719 native primitives) with modular render functions (`RenderTransparentSurfaceBands`, `RenderMeridiansAndContours`, `RenderAxesAndZeroGrid`, `RenderForcePointsAndRays`) emitting raw `NurbsSurface` (`Surface`, zero mesh edges, translucent `A=85`), raw `Point3d` + `Sphere` force markers, `PolylineCurve` meridians/contours/slices/HUD, `Line` axes/rays/framed 2D section inset (zero axis overlap), and `Box` status bar (NO `Brep`s!). |
| `nsview_cards/pmm_nsview_colors.cs` | Paired 1-to-1 RGBA Color C# Script Card (`int sectionIndex`: `0` = all, `1..11` = single; `DataContainer<Color>`, exact 3,719/3,719 match) assigning translucent `A=85` coolwarm surface colors and opaque vivid element colors matching the HTML Three.js palette. |
| `nsview_cards/pmm_nsview_direct_nsrender.cs` | Optional direct `NSGraphicManager.NSRender` + `RenderingManager.RenderMap` reference class for native Y-GAMA `CSharpScriptCard` users who add `NSGraphicManager.dll` in Assembly References. |
| `nsview_cards/pmm_nsview_data_sample.txt` | Compact 2-section structured NURBS + meridians + contours + slices + forces sample (`#02 2-KZ-2/2b` over-limit + `#03 2-KZ-3` trapezoid). |

## Quick Verification Commands (Choose NSView Preferred vs HTML vs Both)

```bash
# 1. Preferred: Push single irregular trapezoid section (2-KZ-3) directly to live NSMcp NSView
python scripts/run_pmm_pipeline.py \
  --section assets/example_2_building/sample_trapezoid_2KZ3_section.json \
  --slice-angle 0 --slice-angle 45 --slice-angle 90 \
  --renderer nsview --output-dir output_test_2kz3

# 2. Alternative: Generate browser HTML report (or --renderer nsview+html for both)
python scripts/run_pmm_pipeline.py \
  --section assets/example_2_building/sample_trapezoid_2KZ3_section.json \
  --slice-angle 0 --slice-angle 45 --slice-angle 90 \
  --renderer html --output-dir output_test_2kz3

# 3. Full batch CAD ObjectDBX + Live NSMcp (default --renderer nsview; switch to html or both)
python scripts/run_batch_cad_nsmcp_pmm.py \
  --dwg "F:/.../S-2-32-01 2#楼 柱定位图（一） -0.050~4.750.dwg" \
  --detail-scale 3.0 \
  --plan-block 2-KZ \
  --renderer nsview \
  --output-dir output_pmm_2#
```

## Key Benchmark Findings (2#楼)

- **Cross-Validation Accuracy**: On `#02 2-KZ-2/2-KZ-2b` (`-0.050~4.750`, `20C20`, $A_{s,\text{prov}}=6,283\text{ mm}^2$), live NSMcp reported required rebar `6,737 mm²` (+7.2%), and independent Green's theorem 3D PMM caught the exact same governing column (`FemId=4594`, seismic combo `F2-C29-Btm`) with $\text{D/C}=1.044$ (4 failing states). On `#05` (`600×600`, `16C20`), $A_{s,\text{req}}/A_{s,\text{prov}} = 4540/5027 = 0.903$ vs 3D PMM $\text{D/C} = 0.908$.
- **Irregular Geometry Advantage**: `2-KZ-3` was modeled in YJK as `700×700`, whereas the CAD detail is a `700×824.5` chamfered trapezoid ($A=533,564\text{ mm}^2$); exact polygonal Green's theorem integration verified $\text{D/C}=0.662$ (Floors 1–4) and $0.324$ (Basement).
- **CAD Drawing Audit**: Detected copied elevation labels (`-0.050~4.750` / `-0.050~17.350`) left unchanged on basement Row 3 cells `#09–#11` (`20C22`/`28C32`, `A8`/`A10`).
