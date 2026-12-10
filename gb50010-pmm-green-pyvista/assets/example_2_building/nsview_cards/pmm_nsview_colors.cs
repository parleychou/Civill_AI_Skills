using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using NSDataContainer;

// Paired 1-to-1 RGBA Color Card for GB/T 50010 3D P-M-M NSView Visualization
// Reads the exact same data file as Geometry Card to guarantee 100% element-to-color parity.

string dataPath = "F:\\venchycode\\20261206_03thape_AI_tutorials\\output_pmm_2#\\nsview_cards\\pmm_nsview_data.txt";
var inv = CultureInfo.InvariantCulture;

Color[] bandColors = new Color[]
{
    Color.FromArgb(85, 180, 4, 38),
    Color.FromArgb(85, 217, 86, 73),
    Color.FromArgb(85, 242, 146, 116),
    Color.FromArgb(85, 245, 196, 173),
    Color.FromArgb(85, 214, 220, 230),
    Color.FromArgb(85, 152, 185, 255),
    Color.FromArgb(85, 98, 130, 234),
    Color.FromArgb(85, 59, 76, 192)
};

// Same glyph table to count exact PolylineCurve strokes emitted per text label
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

Action<List<Color>, string, Color> addTextColors = (List<Color> cols, string txt, Color c) =>
{
    if (string.IsNullOrEmpty(txt)) return;
    string up = txt.ToUpperInvariant();
    for (int ci = 0; ci < up.Length; ci++)
    {
        string? def;
        if (!glyphSegs.TryGetValue(up[ci], out def) || def == null) continue;
        foreach (string poly in def.Split(','))
        {
            if (poly.Split('-').Length >= 2) cols.Add(c);
        }
    }
};

string[] allLines = File.ReadAllLines(dataPath);
var secBlocks = new List<List<string>>();
List<string>? curBlock = null;
for (int i = 1; i < allLines.Length; i++)
{
    string ln = allLines[i];
    if (ln.StartsWith("SEC|")) { curBlock = new List<string> { ln }; secBlocks.Add(curBlock); }
    else if (ln == "ENDSEC") { curBlock = null; }
    else if (curBlock != null) { curBlock.Add(ln); }
}

Func<int, DataContainer<Color>> BuildPMMColors = (int requestedSec) =>
{
    // Integer selector: 0 (or <=0) renders ALL PMM surfaces; 1..N renders ONLY that single 1-based section
    bool galleryMode = (requestedSec <= 0);
    int clampedOneBased = galleryMode ? 0 : Math.Min(requestedSec, secBlocks.Count);
    int startIdx = galleryMode ? 0 : (clampedOneBased - 1);
    int endIdx = galleryMode ? (secBlocks.Count - 1) : (clampedOneBased - 1);
    var cols = new List<Color>();

    Color cMeridian     = Color.FromArgb(220, 115, 140, 178);  // Steel blue vertical meridians
    Color cContourZero  = Color.FromArgb(255, 250, 204, 21);   // Bright gold N=0 ring
    Color cContourOther = Color.FromArgb(200, 105, 126, 158);  // Slate iso-N rings
    Color cSlice0       = Color.FromArgb(255, 244, 63, 94);    // Rose alpha=0
    Color cSlice45      = Color.FromArgb(255, 249, 115, 22);   // Orange alpha=45
    Color cSlice90      = Color.FromArgb(255, 6, 182, 212);    // Cyan alpha=90
    Color cAxisX        = Color.FromArgb(255, 239, 68, 68);    // Red +Mx
    Color cAxisY        = Color.FromArgb(255, 34, 197, 94);    // Green +My
    Color cAxisZ        = Color.FromArgb(255, 59, 130, 246);   // Blue +N
    Color cGrid         = Color.FromArgb(130, 71, 85, 105);    // Subtle N=0 grid
    Color cForceSafe    = Color.FromArgb(255, 34, 197, 94);    // Emerald green safe force point
    Color cForceFail    = Color.FromArgb(255, 239, 68, 68);    // Vivid red over-limit force point
    Color cRaySafe      = Color.FromArgb(255, 250, 204, 21);   // Gold ray (safe)
    Color cRayFail      = Color.FromArgb(255, 239, 68, 68);    // Red ray (fail)
    Color cCapCyan      = Color.FromArgb(255, 56, 189, 248);   // Sky cyan capacity hit & ray ext
    Color cSecOutline   = Color.FromArgb(255, 56, 189, 248);   // Sky blue 2D concrete outline
    Color cSecCentroid  = Color.FromArgb(255, 250, 204, 21);   // Gold centroid crosshair
    Color cSecRebar     = Color.FromArgb(255, 249, 115, 22);   // Vivid orange rebars
    Color cHudText      = Color.FromArgb(255, 241, 245, 249);  // Pure white HUD text

    for (int si = startIdx; si <= endIdx; si++)
    {
        var blk = secBlocks[si];
        string[] sh = blk[0].Split('|');
        string titleStr = sh[2];
        string elevStr = sh[3];
        string specStr = sh[4];
        double nMax = double.Parse(sh[6], inv);
        double dcCode = double.Parse(sh[10], inv);
        int failCnt = int.Parse(sh[11], inv);
        string asReq = sh[12];
        string asProv = sh[13];
        string ucMax = sh[14];
        int statusCode = int.Parse(sh[15], inv);

        // 1) 8 Smooth Coolwarm NURBS Surface Bands
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("G|")) continue;
            string[] gp = ln.Split('|');
            int nLam = int.Parse(gp[2], inv);
            for (int b = 0; b < 8; b++)
            {
                int j0 = (int)Math.Floor((double)b * (nLam - 1) / 8);
                int j1 = (b == 7) ? (nLam - 1) : (int)Math.Floor((double)(b + 1) * (nLam - 1) / 8);
                if (j1 - j0 + 1 >= 2) cols.Add(bandColors[b]);
            }
        }

        // 2) Vertical Meridians
        foreach (string ln in blk)
            if (ln.StartsWith("M|") && ln.Substring(2).Split(',').Length >= 6) cols.Add(cMeridian);

        // 3) Horizontal Iso-N Contours
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("C|")) continue;
            string[] p0 = ln.Split('|');
            if (p0[2].Split(',').Length >= 6) cols.Add(p0[1] == "1" ? cContourZero : cContourOther);
        }

        // 4) Alpha Slice Curves
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("S|")) continue;
            string[] p0 = ln.Split('|');
            if (p0[2].Split(',').Length >= 6)
            {
                int sIdx = int.Parse(p0[1], inv);
                cols.Add(sIdx == 0 ? cSlice0 : (sIdx == 1 ? cSlice45 : cSlice90));
            }
        }

        // 5) 3D Axes + N=0 Reference Grid
        cols.Add(cAxisX); cols.Add(cAxisY); cols.Add(cAxisZ);
        int gHalfCnt = galleryMode ? 2 : 4;
        for (int g = -gHalfCnt; g <= gHalfCnt; g++) { cols.Add(cGrid); cols.Add(cGrid); }

        // 6) Demand Force Points (Point3d + Sphere) + Top-5 Critical Rays & Cyan Capacity Hits (Point3d + Sphere)
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("D|")) continue;
            string[] items = ln.Substring(2).Split(';');
            int maxPts = galleryMode ? Math.Min(items.Length, 55) : items.Length;
            for (int k = 0; k < maxPts; k++)
            {
                string[] v = items[k].Split(',');
                if (v.Length < 11) continue;
                bool safe = (v[3] == "1");
                bool isRay = (v[4] == "1");
                Color fc = safe ? cForceSafe : cForceFail;
                cols.Add(fc);  // Point3d marker
                cols.Add(fc);  // 3D Sphere
                if (isRay)
                {
                    cols.Add(safe ? cRaySafe : cRayFail); // Origin -> Demand ray
                    cols.Add(cCapCyan);                   // Demand -> Capacity extension
                    cols.Add(cCapCyan);                   // Capacity hit Point3d
                    cols.Add(cCapCyan);                   // Capacity hit Sphere
                }
            }
        }

        // 7) 2D Cross-Section Inset Frame + Label + Outline + Centroid Crosshair & Longitudinal Rebars
        Color cSecFrame = Color.FromArgb(180, 100, 116, 139);
        foreach (string ln in blk)
        {
            if (!ln.StartsWith("E|")) continue;
            // 4 border lines + "SEC 2D" label
            cols.Add(cSecFrame); cols.Add(cSecFrame); cols.Add(cSecFrame); cols.Add(cSecFrame);
            addTextColors(cols, "SEC 2D", cSecOutline);
            string[] c = ln.Substring(2).Split(',');
            for (int k = 0; k + 3 < c.Length; k += 4) cols.Add(cSecOutline);
            cols.Add(cSecCentroid); cols.Add(cSecCentroid);
            foreach (string rln in blk)
            {
                if (!rln.StartsWith("R|")) continue;
                string[] rc = rln.Substring(2).Split(',');
                for (int k = 0; k + 2 < rc.Length; k += 3) cols.Add(cSecRebar);
            }
        }

        // 8) Status Bar + 3D HUD Text + Axis Labels
        Color cStatus = (statusCode == 2)
            ? Color.FromArgb(255, 239, 68, 68)
            : (statusCode == 1 ? Color.FromArgb(255, 245, 158, 11) : Color.FromArgb(255, 34, 197, 94));
        cols.Add(cStatus);

        string stTag = (failCnt > 0) ? ("FAIL(" + failCnt + ")") : "PASS";
        addTextColors(cols, titleStr, cHudText);
        addTextColors(cols, elevStr + "  " + specStr, cHudText);
        addTextColors(cols, "DC=" + dcCode.ToString("F3", inv) + " " + stTag + "  NMAX=" + nMax.ToString("F0", inv) + "KN", cHudText);
        addTextColors(cols, "NSMCP AS=" + asReq + "/" + asProv + "  UC=" + ucMax, cHudText);
        addTextColors(cols, "+MX", cAxisX);
        addTextColors(cols, "+MY", cAxisY);
        addTextColors(cols, "+N", cAxisZ);
    }

    Print($"PMM NSView Colors: sectionIndex={requestedSec}, count={cols.Count}");
    var tree = new DataContainer<Color>();
    tree.AddDataRange(cols, new Cindex(0));
    return tree;
};

model = BuildPMMColors(0);
