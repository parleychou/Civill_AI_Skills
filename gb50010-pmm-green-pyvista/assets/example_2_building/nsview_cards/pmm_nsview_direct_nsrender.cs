// Optional Direct NSGraphicManager.NSRender Reference for Native Y-GAMA CSharpScriptCard
// NOTE: NSMcp's MCPScriptHostCard Roslyn compiler does NOT include NSGraphicManager.dll
// (and forbids commit-stage assembly references or reflection), so live NSMcp workflows use
// pmm_nsview_geometry.cs + pmm_nsview_colors.cs -> 预览几何 (CustomizeRenderingCard) emitting
// raw NurbsSurface + Point3d + Sphere + PolylineCurve + Line + Box (NEVER Brep!).
//
// If you paste this into a native Y-GAMA CSharpScriptCard and add `NSGraphicManager.dll`
// in the card's Assembly References dialog, it renders directly via RenderingManager.RenderMap
// with zero external preview cards.

using System;
using System.Collections.Generic;
using System.Drawing;
using NSGeo.Geometry;
using NSGraphicManager;
using ProjectPenguin.Cards;
using ProjectPenguin.Managers;

public sealed class PmmSurfaceItem
{
    public Surface Surface;
    public Color Color;
    public PmmSurfaceItem(Surface s, Color c) { Surface = s; Color = c; }
}

public sealed class PmmCurveItem
{
    public PolylineCurve Curve;
    public Color Color;
    public LineWeight Weight;
    public PmmCurveItem(PolylineCurve c, Color col, LineWeight w) { Curve = c; Color = col; Weight = w; }
}

public sealed class PmmLineItem
{
    public Line Line;
    public Color Color;
    public LineWeight Weight;
    public PmmLineItem(Line l, Color col, LineWeight w) { Line = l; Color = col; Weight = w; }
}

public sealed class PmmPointItem
{
    public Point3d Point;
    public Color Color;
    public PointWeight Size;
    public PmmPointItem(Point3d p, Color col, PointWeight sz) { Point = p; Color = col; Size = sz; }
}

public sealed class PmmSphereItem
{
    public Sphere Sphere;
    public Color Color;
    public PmmSphereItem(Sphere s, Color col) { Sphere = s; Color = col; }
}

public sealed class PmmDirectScene
{
    public List<PmmSurfaceItem> Surfaces { get; } = new List<PmmSurfaceItem>();
    public List<PmmCurveItem> Curves { get; } = new List<PmmCurveItem>();
    public List<PmmLineItem> Lines { get; } = new List<PmmLineItem>();
    public List<PmmPointItem> Points { get; } = new List<PmmPointItem>();
    public List<PmmSphereItem> Spheres { get; } = new List<PmmSphereItem>();
}

public static class PmmDirectNSRenderer
{
    public static void Register(ICardBase card)
    {
        var handler = new RenderExecutionHandler(RenderScene);
        RenderingManager.RenderMap[typeof(PmmDirectScene)] = handler;
        RenderingManager.RenderTypeDirectionCache[typeof(PmmDirectScene)] = handler;
        if (card != null) card.PreviewEnabled = true;
    }

    public static IEnumerable<IntPtr> RenderScene(NSRender renderer, object obj)
    {
        var scene = obj as PmmDirectScene;
        if (scene == null || renderer == null) yield break;
        var doc = RenderingManager.RenderingTarget;

        // 1. Translucent smooth NURBS PMM surface bands (ShowOutline=false, Color.A sets Transparency=A/255!)
        //    IMPORTANT: Never call prop.Transparency = ... after prop.Color = ... (set_Color already sets Transparency!)
        foreach (var s in scene.Surfaces)
        {
            var prop = new NSRenderMeshProperty { ShowOutline = false, Visibility = true, Selectable = true };
            prop.Color = s.Color;
            var ptr = renderer.RenderSurface(s.Surface, 120.0, 120.0, prop, doc);
            if (ptr != IntPtr.Zero) yield return ptr;
        }
        // 2. Vertical meridians, iso-N contours, golden N=0 ring, alpha slices & HUD strokes
        foreach (var c in scene.Curves)
        {
            var prop = new NSRenderCurveProperty { Visibility = true, LineWeight = c.Weight };
            prop.Color = c.Color;
            var ptr = renderer.RenderPolyLineCurve(c.Curve, prop, doc);
            if (ptr != IntPtr.Zero) yield return ptr;
        }
        // 3. Axes, N=0 grid & Top-5 critical demand rays
        foreach (var l in scene.Lines)
        {
            var prop = new NSRenderCurveProperty { Visibility = true, LineWeight = l.Weight };
            prop.Color = l.Color;
            var ptr = renderer.RenderLine(l.Line, prop, doc);
            if (ptr != IntPtr.Zero) yield return ptr;
        }
        // 4. Demand force points (large PointWeight markers visible at all zoom levels)
        foreach (var p in scene.Points)
        {
            var prop = new NSRenderPointProperty { Visibility = true, Size = p.Size };
            prop.Color = p.Color;
            var ptr = renderer.RenderPoint(p.Point, prop, doc);
            if (ptr != IntPtr.Zero) yield return ptr;
        }
        // 5. Demand force 3D spheres, capacity hits & 2D rebar markers
        foreach (var sp in scene.Spheres)
        {
            var prop = new NSRenderMeshProperty { ShowOutline = false, Visibility = true };
            prop.Color = sp.Color;
            var ptr = renderer.RenderSphere(sp.Sphere, prop, doc);
            if (ptr != IntPtr.Zero) yield return ptr;
        }
    }
}
