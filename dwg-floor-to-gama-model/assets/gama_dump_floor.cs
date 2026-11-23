// GAMA host section: print one standard floor's beams and columns.
// Replace __TARGET_Z__ with the standard-floor reference plane Z (mm, e.g. 17400.0).
// Store as hostCode; hostUsings must be a string of using directives:
//   using System;
//   using System.Globalization;
//   using PenguinNewCards.Utilities;
//   using NSFemBuilder.YJKBuilder;
//   using NSFramework.NSElement;
//   using NSFramework.NSModel;
//   using NSGeo.Geometry;
//
// Rules that this snippet already obeys:
//  * host API call sits lexically inside the lambda passed to ExecuteFunctionInYJK
//  * no System.IO (banned in host script code) - data leaves through Print
//  * nullable-safe: `as` results go into var and are null-checked
// Output lines:
//   B|<i>|x1|y1|x2|y2|b|h
//   C|<i>|x|y|b|h
UnsafeNativeFunctions.ExecuteFunctionInYJK(obj =>
{
    try
    {
        NSModel m = NSYJKReader.GetYJKModel();
        if (m == null) { Print("READ_NULL"); return; }
        var elements = m.Elements;
        if (elements == null) { Print("ELEMENTS_NULL"); return; }
        foreach (var pair in elements)
        {
            NSStdFloor std = pair.Key;
            NSStdFloorElements coll = pair.Value;
            if (std == null || coll == null) { continue; }
            if (Math.Abs(std.referencePlane.OriginZ - __TARGET_Z__) > 1.0) { continue; }
            var beams = coll.Beams;
            if (beams != null)
            {
                int i = 0;
                foreach (NSBeam b in beams)
                {
                    if (b == null) { continue; }
                    var lc = b.Curve as LineCurve;
                    if (lc == null) { continue; }
                    Line ln = lc.Line;
                    var rs = b.Section as RectangleSection;
                    double bw = rs == null ? 0.0 : rs.Width;
                    double bh = rs == null ? 0.0 : rs.Height;
                    Print("B|" + i + "|" + ln.FromX.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + ln.FromY.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + ln.ToX.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + ln.ToY.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + bw.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + bh.ToString("F1", CultureInfo.InvariantCulture));
                    i++;
                }
                Print("TOTALB|" + i);
            }
            var columns = coll.Columns;
            if (columns != null)
            {
                int j = 0;
                foreach (NSColumn c in columns)
                {
                    if (c == null) { continue; }
                    var lcc = c.Curve as LineCurve;
                    if (lcc == null) { continue; }
                    Line lc2 = lcc.Line;
                    var rsc = c.Section as RectangleSection;
                    double cw = rsc == null ? 0.0 : rsc.Width;
                    double ch = rsc == null ? 0.0 : rsc.Height;
                    Print("C|" + j + "|" + lc2.FromX.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + lc2.FromY.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + cw.ToString("F1", CultureInfo.InvariantCulture)
                        + "|" + ch.ToString("F1", CultureInfo.InvariantCulture));
                    j++;
                }
                Print("TOTALC|" + j);
            }
        }
    }
    catch (System.Exception ex) { Print("READ_ERROR " + ex.Message); }
});
