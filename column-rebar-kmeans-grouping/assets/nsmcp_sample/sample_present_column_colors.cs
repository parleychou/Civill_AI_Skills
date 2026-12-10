// USINGS:
using System;
using System.Collections.Generic;
using System.Drawing;
using NSDataContainer;

// INPUT SCHEMA:
// {"version": 1, "inputs": [{"id": "group_index", "name": "groupIndex", "displayName": "GroupIndex (0..18, -1=All)", "type": "int", "default": 0, "optional": true, "widget": "number"}]}

// CODE:
// Paired Color Card for Native 预览几何 (CustomizeRenderingCard)
// Emits 1-to-1 System.Drawing.Color for every Mesh in 聪明的企鹅:
//   - Single group (0..K-1): referenced columns = VIVID HIGHLIGHT COLOR, other columns = muted translucent gray
//   - All groups (-1): every column rendered in its cluster's distinct RGB color at its original location

int clusterCount = 19;
var clusterColors = new Color[]
{
    Color.FromArgb(255, 37, 99, 235), // {0} KZ1
    Color.FromArgb(255, 14, 165, 233), // {1} KZ2
    Color.FromArgb(255, 6, 182, 212), // {2} KZ3
    Color.FromArgb(255, 20, 184, 166), // {3} KZ4
    Color.FromArgb(255, 99, 102, 241), // {4} KZ5
    Color.FromArgb(255, 22, 163, 74), // {5} KZ6
    Color.FromArgb(255, 101, 163, 13), // {6} KZ7
    Color.FromArgb(255, 234, 179, 8), // {7} KZ8
    Color.FromArgb(255, 245, 158, 11), // {8} KZ9
    Color.FromArgb(255, 249, 115, 22), // {9} KZ10
    Color.FromArgb(255, 239, 68, 68), // {10} KZ11
    Color.FromArgb(255, 220, 38, 38), // {11} KZ12
    Color.FromArgb(255, 219, 39, 119), // {12} KZ13
    Color.FromArgb(255, 168, 85, 247), // {13} KZ14
    Color.FromArgb(255, 126, 34, 206), // {14} KZ15
    Color.FromArgb(255, 244, 114, 182), // {15} KZ16
    Color.FromArgb(255, 180, 83, 9), // {16} KZ17
    Color.FromArgb(255, 120, 113, 108), // {17} KZ18
    Color.FromArgb(255, 15, 118, 110), // {18} KZ19
};
var columnClusterIds = new int[] { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 7, 7, 7, 7, 7, 7, 8, 8, 9, 10, 10, 11, 11, 12, 12, 13, 14, 14, 14, 15, 15, 15, 16, 16, 17, 17, 18 };

DataContainer<Color> BuildClusterColors(int requestedGroup)
{
    int activeGroup = requestedGroup;
    if (activeGroup < -1) activeGroup = -1;
    if (activeGroup >= clusterCount) activeGroup = clusterCount - 1;

    var cols = new List<Color>(columnClusterIds.Length + 160);
    // Vivid crimson-orange highlight for selected group, soft translucent cool gray for non-selected columns
    Color cHighlight = Color.FromArgb(255, 239, 58, 36);
    Color cContext = Color.FromArgb(70, 180, 192, 208);

    foreach (int cid in columnClusterIds)
    {
        if (activeGroup == -1)
        {
            cols.Add(clusterColors[cid % clusterColors.Length]);
        }
        else if (cid == activeGroup)
        {
            cols.Add(cHighlight);
        }
        else
        {
            cols.Add(cContext);
        }
    }

    Color cConc = Color.FromArgb(255, 228, 234, 242);
    Color cDark = Color.FromArgb(255, 24, 34, 52);
    Color cWhite = Color.FromArgb(255, 255, 255, 255);
    Color cGreen = Color.FromArgb(255, 22, 163, 74);
    Color cRed = Color.FromArgb(255, 220, 38, 38);
    Color cOrange = Color.FromArgb(255, 234, 88, 12);
    Color cCyan = Color.FromArgb(255, 6, 182, 212);
    Color cBlue = Color.FromArgb(255, 37, 99, 235);

    if (activeGroup >= 0)
    {
        Color cBanner = clusterColors[activeGroup % clusterColors.Length];
        cols.AddRange(new[] { cConc, cDark, cBanner, cWhite, cGreen, cRed, cOrange, cCyan, cBlue });
    }
    else
    {
        for (int i = 0; i < clusterCount; i++)
        {
            Color cBanner = clusterColors[i % clusterColors.Length];
            cols.AddRange(new[] { cConc, cDark, cBanner, cWhite, cGreen, cRed, cOrange, cCyan });
        }
    }
    var tree = new DataContainer<Color>();
    tree.AddDataRange(cols, new Cindex(0));
    return tree;
}

model = BuildClusterColors(0);
