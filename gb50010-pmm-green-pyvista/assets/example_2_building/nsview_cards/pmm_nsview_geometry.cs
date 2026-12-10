using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using NSDataContainer;
using NSGeo.Geometry;

// GB/T 50010 3D P-M-M Smooth Transparent Surface + Vertical Meridians + Force Points/Spheres Card
// Modular Render Functions Written Directly on This Card (emits native CustomizeRenderingCard primitives):
//   - RenderTransparentSurfaceBands : 8 smooth coolwarm NurbsSurface bands (Surface, ZERO mesh edges, A=85!)
//   - RenderMeridiansAndContours    : 8 vertical meridian grids (every 45 deg) + iso-N rings + golden N=0 + slices
//   - RenderAxesAndZeroGrid         : RGB axes (+Mx/+My/+N) + N=0 reference grid
//   - RenderForcePointsAndRays      : BOTH Point3d (qPtWt500) + Sphere (Green Safe / Red Fail) + Top-5 Rays & Cyan Hits
//   - RenderSection2DAndHUD         : 2D concrete cross-section, orange rebar Spheres, status Box & 3D vector HUD

string dataPath = "F:\\venchycode\\20261206_03thape_AI_tutorials\\output_pmm_2#\\nsview_cards\\pmm_nsview_data.txt";
var inv = CultureInfo.InvariantCulture;

// Vector Stroke Font (crisp native PolylineCurve strokes, zero polygon artifacts)
var glyphSegs = new Dictionary<char, string>
{
    ['0']="00-40-46-06-00", ['1']="20-26,15-26,00-40", ['2']="05-16-36-45-44-00-40",
    ['3']="05-16-36-45-44-23-42-41-30-10-01", ['4']="30-36-02-42", ['5']="46-06-03-33-42-41-30-00",
    ['6']="46-16-05-01-10-30-41-42-33-03", ['7']="06-46-10", ['8']="13-04-05-16-36-45-44-33-13-02-01-10-30-41-42-33",
    ['9']="43-13-04-05-16-36-45-41-30-00", ['A']="00-04-26-44-40,02-42", ['B']="00-06-36-45-44-33-03,33-42-41-30-00",
    ['C']="45-36-16-05-01-10-30-41", ['D']="00-06-26-44-42-20-00", ['E']="46-06-00-40,03-33",
    ['F']="46-06-00,03-33", ['G']="45-36-16-05-01-10-30-41-43-23", ['H']="00-06,40-46,03-43",
    ['I']="16-36,26-20,10-30", ['J']="01-10-30-41-46", ['K']="00-06,46-03-40", ['L']="06-00-40",
    ['M']="00-06-23-46-40", ['N']="00-06-40-46", ['O']="10-30-41-45-36-16-05-01-10",
    ['P']="00-06-36-45-44-33-03", ['Q']="10-30-41-45-36-16-05-01-10,22-40", ['R']="00-06-36-45-44-33-03,23-40",
    ['S']="45-36-16-05-04-13-33-42-41-30-10-01", ['T']="06-46,26-20", ['U']="06-01-10-30-41-46",
    ['V']="06-20-46", ['W']="06-00-23-40-46", ['X']="06-40,00-46", ['Y']="06-23-46,23-20",
    ['Z']="06-46-00-40", ['-']="03-43", ['+']="03-43,21-25", ['=']="02-42,04-44",
    ['/']="00-46", ['.']="10-20-21-11-10", [':']="21-22,24-25", ['#']="10-16,30-36,02-42,04-44",
    ['(']="36-14-12-30", [')']="16-34-32-10", ['~']="03-14-32-43", ['_']="00-40",
};

Action<List<object>, string, Point3d, Vector3d, Vector3d, double> RenderStrokeText =
    (List<object> list, string txt, Point3d org, Vector3d xDir, Vector3d yDir, double charH) =>
{
    if (string.IsNullOrEmpty(txt)) return;
    double s = charH / 6.0;
    double stepX = 5.4 * s;
    string up = txt.ToUpperInvariant();
    for (int ci = 0; ci < up.Length; ci++)
    {
        string? def;
        if (!glyphSegs.TryGetValue(up[ci], out def) || def == null) continue;
        Point3d chOrg = org + xDir * (ci * stepX);
        foreach (string poly in def.Split(','))
        {
            string[] pts = poly.Split('-');
            var plPts = new List<Point3d>(pts.Length);
            for (int k = 0; k < pts.Length; k++)
            {
                double gx = (pts[k][0] - '0') * s, gy = (pts[k][1] - '0') * s;
                plPts.Add(chOrg + xDir * gx + yDir * gy);
            }
            if (plPts.Count >= 2) list.Add(new PolylineCurve(plPts));
        }
    }
};

// Render Function 1: Smooth Transparent Coolwarm NURBS Surface Bands (raw Surface, ZERO mesh edges!)
Func<List<string>, Func<double, double, double, Point3d>, List<object>, int> RenderTransparentSurfaceBands =
    (List<string> blk, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{
    int count = 0;
    foreach (string ln in blk)
    {
        if (!ln.StartsWith("G|")) continue;
        string[] gp = ln.Split('|');
        int nuRaw = int.Parse(gp[1], inv);
        int nLam = int.Parse(gp[2], inv);
        string[] coords = gp[3].Split(',');
        int nuClosed = nuRaw + 1;

        int nBands = 8;
        for (int b = 0; b < nBands; b++)
        {
            int j0 = (int)Math.Floor((double)b * (nLam - 1) / nBands);
            int j1 = (int)Math.Floor((double)(b + 1) * (nLam - 1) / nBands);
            if (b == nBands - 1) j1 = nLam - 1;
            int nv = j1 - j0 + 1;
            if (nv < 2) continue;

            int ordU = Math.Min(3, nuClosed);
            int ordV = Math.Min(3, nv);
            var ns = NurbsSurface.Create(3, false, ordU, ordV, nuClosed, nv);
            if (ns != null)
            {
                ns.KnotsU.CreateUniformKnots(1.0);
                ns.KnotsV.CreateUniformKnots(1.0);
                for (int iu = 0; iu < nuClosed; iu++)
                {
                    int srcU = iu % nuRaw;
                    for (int iv = 0; iv < nv; iv++)
                    {
                        int jl = j0 + iv;
                        int baseI = (srcU * nLam + jl) * 3;
                        Point3d p = mapPt(
                            double.Parse(coords[baseI], inv),
                            double.Parse(coords[baseI + 1], inv),
                            double.Parse(coords[baseI + 2], inv)
                        );
                        ns.Points.SetPoint(iu, iv, p);
                    }
                }
                // Emit raw NurbsSurface (Surface) directly -> rendered transparently by NSRender.RenderSurface!
                outGeom.Add(ns);
                count++;
            }
        }
    }
    return count;
};

// Render Function 2: 8 Vertical Meridian Grids + Horizontal Iso-N Contours + Alpha Slices
Func<List<string>, Func<double, double, double, Point3d>, List<object>, int> RenderMeridiansAndContours =
    (List<string> blk, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{
    int count = 0;
    foreach (string ln in blk)
    {
        if (!ln.StartsWith("M|")) continue;
        string[] c = ln.Substring(2).Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) { outGeom.Add(new PolylineCurve(pts)); count++; }
    }
    foreach (string ln in blk)
    {
        if (!ln.StartsWith("C|")) continue;
        string[] p0 = ln.Split('|');
        string[] c = p0[2].Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) { outGeom.Add(new PolylineCurve(pts)); count++; }
    }
    foreach (string ln in blk)
    {
        if (!ln.StartsWith("S|")) continue;
        string[] p0 = ln.Split('|');
        string[] c = p0[2].Split(',');
        var pts = new List<Point3d>(c.Length / 3);
        for (int k = 0; k + 2 < c.Length; k += 3)
            pts.Add(mapPt(double.Parse(c[k], inv), double.Parse(c[k+1], inv), double.Parse(c[k+2], inv)));
        if (pts.Count >= 2) { outGeom.Add(new PolylineCurve(pts)); count++; }
    }
    return count;
};

// Render Function 3: 3D Principal Axes (+Mx Red, +My Green, +N Blue) & N=0 Reference Grid
Action<double, double, double, bool, Func<double, double, double, Point3d>, List<object>> RenderAxesAndZeroGrid =
    (double axSpan, double nMin, double nMax, bool galleryMode, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{
    outGeom.Add(new Line(mapPt(-axSpan, 0, 0), mapPt(axSpan, 0, 0)));
    outGeom.Add(new Line(mapPt(0, -axSpan, 0), mapPt(0, axSpan, 0)));
    outGeom.Add(new Line(mapPt(0, 0, nMin * 1.12), mapPt(0, 0, nMax * 1.15)));

    int gHalfCnt = galleryMode ? 2 : 4;
    double gSpan = axSpan * 0.95;
    for (int g = -gHalfCnt; g <= gHalfCnt; g++)
    {
        double d = g * (gSpan / gHalfCnt);
        outGeom.Add(new Line(mapPt(-gSpan, d, 0), mapPt(gSpan, d, 0)));
        outGeom.Add(new Line(mapPt(d, -gSpan, 0), mapPt(d, gSpan, 0)));
    }
};

// Render Function 4: Demand Force Points (Point3d + 3D Sphere) + Top-5 Critical Rays & Cyan Capacity Hits
Func<List<string>, double, double, bool, Func<double, double, double, Point3d>, List<object>, int> RenderForcePointsAndRays =
    (List<string> blk, double spanM, double xyScale, bool galleryMode, Func<double, double, double, Point3d> mapPt, List<object> outGeom) =>
{
    int count = 0;
    foreach (string ln in blk)
    {
        if (!ln.StartsWith("D|")) continue;
        string[] items = ln.Substring(2).Split(';');
        int maxPts = galleryMode ? Math.Min(items.Length, 55) : items.Length;
        for (int k = 0; k < maxPts; k++)
        {
            string[] v = items[k].Split(',');
            if (v.Length < 11) continue;
            Point3d dm = mapPt(double.Parse(v[0], inv), double.Parse(v[1], inv), double.Parse(v[2], inv));
            bool safe = (v[3] == "1");
            bool isRay = (v[4] == "1");
            double rSph = (safe ? spanM * 0.022 : spanM * 0.036) * xyScale;
            // Emit BOTH native Point3d (crisp qPtWt500 marker at any zoom) AND raw Sphere (3D volume)!
            outGeom.Add(dm);
            outGeom.Add(new Sphere(dm, rSph));
            count++;
            if (isRay)
            {
                Point3d og = mapPt(double.Parse(v[5], inv), double.Parse(v[6], inv), double.Parse(v[7], inv));
                Point3d cp = mapPt(double.Parse(v[8], inv), double.Parse(v[9], inv), double.Parse(v[10], inv));
                outGeom.Add(new Line(og, dm));
                outGeom.Add(new Line(dm, cp));
                outGeom.Add(cp);
                outGeom.Add(new Sphere(cp, spanM * 0.018 * xyScale));
            }
        }
    }
    return count;
};

string[] allLines = File.ReadAllLines(dataPath);
string[] hdr = allLines[0].Split('|');
double gOrgX = double.Parse(hdr[2], inv);
double gOrgY = double.Parse(hdr[3], inv);
double gOrgZ = double.Parse(hdr[4], inv);
double boxSz = double.Parse(hdr[5], inv);
int gridCols = int.Parse(hdr[6], inv);

var secBlocks = new List<List<string>>();
List<string>? curBlock = null;
for (int i = 1; i < allLines.Length; i++)
{
    string ln = allLines[i];
    if (ln.StartsWith("SEC|")) { curBlock = new List<string> { ln }; secBlocks.Add(curBlock); }
    else if (ln == "ENDSEC") { curBlock = null; }
    else if (curBlock != null) { curBlock.Add(ln); }
}

Func<int, DataContainer<object>> BuildPMMGeometry = (int requestedSec) =>
{
    // Integer selector: 0 (or <=0) renders ALL PMM surfaces; 1..N renders ONLY that single 1-based section
    bool galleryMode = (requestedSec <= 0);
    int clampedOneBased = galleryMode ? 0 : Math.Min(requestedSec, secBlocks.Count);
    int startIdx = galleryMode ? 0 : (clampedOneBased - 1);
    int endIdx = galleryMode ? (secBlocks.Count - 1) : (clampedOneBased - 1);

    var outGeom = new List<object>();
    double strideX = boxSz * 2.40;
    double strideY = boxSz * 2.35;

    int totalSurfaces = 0, totalCurves = 0, totalForcePts = 0;

    for (int si = startIdx; si <= endIdx; si++)
    {
        var blk = secBlocks[si];
        string[] sh = blk[0].Split('|');
        string titleStr = sh[2];
        string elevStr = sh[3];
        string specStr = sh[4];
        double nMin = double.Parse(sh[5], inv);
        double nMax = double.Parse(sh[6], inv);
        double spanM = double.Parse(sh[9], inv);
        double dcCode = double.Parse(sh[10], inv);
        int failCnt = int.Parse(sh[11], inv);
        string asReq = sh[12];
        string asProv = sh[13];
        string ucMax = sh[14];
        double xyScale = double.Parse(sh[16], inv);
        double zScale = double.Parse(sh[17], inv);
        double zZero = double.Parse(sh[18], inv);

        double ox = gOrgX, oy = gOrgY, oz = gOrgZ;
        if (galleryMode)
        {
            int col = si % gridCols;
            int row = si / gridCols;
            ox = gOrgX + col * strideX;
            oy = gOrgY - row * strideY;
        }

        Func<double, double, double, Point3d> mapPt = (double mx, double my, double n) =>
            new Point3d(ox + mx * xyScale, oy + my * xyScale, oz + zZero + n * zScale);

        double axSpan = spanM * 0.68;

        // 1..4) Call Modular Direct Render-Builder Functions
        totalSurfaces += RenderTransparentSurfaceBands(blk, mapPt, outGeom);
        totalCurves   += RenderMeridiansAndContours(blk, mapPt, outGeom);
        RenderAxesAndZeroGrid(axSpan, nMin, nMax, galleryMode, mapPt, outGeom);
        totalForcePts += RenderForcePointsAndRays(blk, spanM, xyScale, galleryMode, mapPt, outGeom);

        // 5) Dedicated 2D Cross-Section Inset Panel (cleanly separated to the RIGHT of +Mx axis & +MX label!)
        //    Zone A (PMM + Axes + +MX label) ends at ox + 0.76*boxSz; Zone B starts at ox + 0.87*boxSz!
        Vector3d xU = new Vector3d(1, 0, 0), yU = new Vector3d(0, 1, 0);
        double th1 = boxSz * 0.048, th2 = boxSz * 0.034;
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("E|")) continue;
            string[] c = ln.Substring(2).Split(',');
            var ePts = new List<double>();
            double minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9;
            for (int k = 0; k + 3 < c.Length; k += 4)
            {
                double x0 = double.Parse(c[k], inv), y0 = double.Parse(c[k+1], inv);
                double x1 = double.Parse(c[k+2], inv), y1 = double.Parse(c[k+3], inv);
                minx = Math.Min(minx, Math.Min(x0, x1)); maxx = Math.Max(maxx, Math.Max(x0, x1));
                miny = Math.Min(miny, Math.Min(y0, y1)); maxy = Math.Max(maxy, Math.Max(y0, y1));
                ePts.Add(x0); ePts.Add(y0); ePts.Add(x1); ePts.Add(y1);
            }
            double secSpan = Math.Max(maxx - minx, Math.Max(maxy - miny, 1.0));
            double secScale = (boxSz * 0.34) / secSpan;
            double px = ox + boxSz * 1.08, py = oy + boxSz * 0.02, pz = oz + zZero;
            double cx = 0.5 * (minx + maxx), cy = 0.5 * (miny + maxy);
            // Subtle inset border frame cleanly isolating the 2D section from the 3D PMM axes
            double frm = boxSz * 0.21;
            Point3d f0 = new Point3d(px - frm, py - frm, pz);
            Point3d f1 = new Point3d(px + frm, py - frm, pz);
            Point3d f2 = new Point3d(px + frm, py + frm, pz);
            Point3d f3 = new Point3d(px - frm, py + frm, pz);
            outGeom.Add(new Line(f0, f1));
            outGeom.Add(new Line(f1, f2));
            outGeom.Add(new Line(f2, f3));
            outGeom.Add(new Line(f3, f0));
            RenderStrokeText(outGeom, "SEC 2D", new Point3d(px - boxSz * 0.11, py + frm + boxSz * 0.03, pz), xU, yU, th2 * 0.90);
            for (int k = 0; k + 3 < ePts.Count; k += 4)
            {
                Point3d a0 = new Point3d(px + (ePts[k] - cx) * secScale, py + (ePts[k+1] - cy) * secScale, pz);
                Point3d b0 = new Point3d(px + (ePts[k+2] - cx) * secScale, py + (ePts[k+3] - cy) * secScale, pz);
                outGeom.Add(new Line(a0, b0));
            }
            double ch = boxSz * 0.03;
            outGeom.Add(new Line(new Point3d(px - ch, py, pz), new Point3d(px + ch, py, pz)));
            outGeom.Add(new Line(new Point3d(px, py - ch, pz), new Point3d(px, py + ch, pz)));
            foreach (string rln in blk)
            {
                if (!rln.StartsWith("R|")) continue;
                string[] rc = rln.Substring(2).Split(',');
                for (int k = 0; k + 2 < rc.Length; k += 3)
                {
                    double rx = double.Parse(rc[k], inv), ry = double.Parse(rc[k+1], inv), rd = double.Parse(rc[k+2], inv);
                    Point3d rp = new Point3d(px + (rx - cx) * secScale, py + (ry - cy) * secScale, pz);
                    double rr = Math.Max(rd * secScale * 0.65, boxSz * 0.010);
                    outGeom.Add(new Sphere(rp, rr));
                }
            }
        }

        // 6) Status Accent Bar (raw Box!) + Crisp 3D Vector HUD Labels (cleanly BELOW -My axis tip oy - 0.612*boxSz!)
        double barY = oy - boxSz * 0.76;
        double leftX = ox - boxSz * 0.60;
        outGeom.Add(new Box(new BoundingBox(
            new Point3d(leftX, barY - boxSz * 0.020, oz + zZero - boxSz * 0.01),
            new Point3d(ox + boxSz * 1.29, barY + boxSz * 0.020, oz + zZero + boxSz * 0.02)
        )));

        string stTag = (failCnt > 0) ? ("FAIL(" + failCnt + ")") : "PASS";
        RenderStrokeText(outGeom, titleStr, new Point3d(leftX, barY - boxSz * 0.11, oz + zZero), xU, yU, th1);
        RenderStrokeText(outGeom, elevStr + "  " + specStr, new Point3d(leftX, barY - boxSz * 0.18, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "DC=" + dcCode.ToString("F3", inv) + " " + stTag + "  NMAX=" + nMax.ToString("F0", inv) + "KN", new Point3d(leftX, barY - boxSz * 0.25, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "NSMCP AS=" + asReq + "/" + asProv + "  UC=" + ucMax, new Point3d(leftX, barY - boxSz * 0.32, oz + zZero), xU, yU, th2);
        RenderStrokeText(outGeom, "+MX", mapPt(axSpan * 1.05, 0, 0), xU, yU, th2);
        RenderStrokeText(outGeom, "+MY", mapPt(0, axSpan * 1.05, 0), xU, yU, th2);
        RenderStrokeText(outGeom, "+N", mapPt(0, 0, nMax * 1.18), xU, new Vector3d(0, 0, 1), th2);
    }

    Print($"PMM NSView Render: sectionIndex={requestedSec}, mode={(galleryMode ? "ALL_GALLERY(0)" : "SINGLE_#" + clampedOneBased)}, surfaces={totalSurfaces}, curves={totalCurves}, forcePts={totalForcePts}, totalObjects={outGeom.Count}");
    var tree = new DataContainer<object>();
    tree.AddDataRange(outGeom, new Cindex(0));
    return tree;
};

model = BuildPMMGeometry(0);
