// GAMA MCPScriptHostCard body for dwg-floor-to-gama-model.
// Replace __CSV_PATH__ with the absolute path of model_data.csv,
// __STOREY_HEIGHT__ with the storey height in mm (e.g. 4200.0).
// usings:
//   System, System.Collections.Generic, System.Globalization,
//   NSFramework.NSElement, NSFramework.NSModel, NSGeo.Geometry
// The card only builds an NSModel and exposes it on the outlet; it never calls
// NSYJKBuilder, so nothing is written into the open YJK project.
string csvPath = @"__CSV_PATH__";
string[] rows = System.IO.File.ReadAllLines(csvPath);
double H = __STOREY_HEIGHT__;
string mode = "";
var colRows = new List<double[]>();
var beamRows = new List<double[]>();
var slabRows = new List<double[]>();
for (int i = 0; i < rows.Length; i++)
{
    string line = rows[i].Trim();
    if (line.Length == 0) { continue; }
    if (line == "COLS") { mode = "C"; continue; }
    if (line == "BEAMS") { mode = "B"; continue; }
    if (line == "SLABS") { mode = "S"; continue; }
    string[] parts = line.Split(',');
    double[] vals = new double[parts.Length];
    for (int k = 0; k < parts.Length; k++) { vals[k] = double.Parse(parts[k], CultureInfo.InvariantCulture); }
    if (mode == "C") { colRows.Add(vals); }
    else if (mode == "B") { beamRows.Add(vals); }
    else { slabRows.Add(vals); }
}

var nsModel = new NSModel();
nsModel.BasePlane = Plane.WorldXY;
nsModel.ZeroPlane = Plane.WorldXY;
var refPlane = Plane.WorldXY;
refPlane.OriginZ = H;
var std = new NSStdFloor { Height = H, referencePlane = refPlane };

var secs = new Dictionary<string, RectangleSection>();
for (int i = 0; i < colRows.Count; i++)
{
    double[] r = colRows[i];
    string ckey = r[2].ToString("F0") + "x" + r[3].ToString("F0");
    if (!secs.ContainsKey(ckey)) { secs[ckey] = new RectangleSection { Width = r[2], Height = r[3] }; }
    RectangleSection csec = secs[ckey];
    if (csec == null) { throw new InvalidOperationException("missing column section " + ckey); }
    nsModel.AddElement(new NSColumn(true)
    {
        Parent = std,
        Curve = new LineCurve(new Point3d(r[0], r[1], 0.0), new Point3d(r[0], r[1], H)),
        Section = csec,
    });
}
for (int i = 0; i < beamRows.Count; i++)
{
    double[] r = beamRows[i];
    string bkey = r[4].ToString("F0") + "x" + r[5].ToString("F0");
    if (!secs.ContainsKey(bkey)) { secs[bkey] = new RectangleSection { Width = r[4], Height = r[5] }; }
    RectangleSection bsec = secs[bkey];
    if (bsec == null) { throw new InvalidOperationException("missing beam section " + bkey); }
    nsModel.AddElement(new NSBeam
    {
        Parent = std,
        Curve = new LineCurve(new Point3d(r[0], r[1], H), new Point3d(r[2], r[3], H)),
        Section = bsec,
    });
}
for (int i = 0; i < slabRows.Count; i++)
{
    double[] r = slabRows[i];
    nsModel.AddElement(new NSSlabDetails
    {
        Parent = std,
        CenterPoint = new Point3d(r[0], r[1], H),
        Thickness = (int)r[2],
    });
}

int classifyStatus = nsModel.ClassifyFloorByTower();
if (classifyStatus != 1)
{
    throw new InvalidOperationException("ClassifyFloorByTower failed with status " + classifyStatus);
}
NSModel splitModel = NSModel.SplitElements(nsModel);
if (splitModel == null) { throw new InvalidOperationException("SplitElements returned null"); }
nsModel = splitModel;
nsModel.GenerateSlabs();
nsModel.GenerateFloorElements();

int generatedSlabs = 0;
var elements = nsModel.Elements;
if (elements != null)
{
    foreach (var pair in elements)
    {
        if (pair.Value != null && pair.Value.Slabs != null) { generatedSlabs += pair.Value.Slabs.Count; }
    }
}
Print("cols=" + colRows.Count + " beams=" + beamRows.Count + " slabSeeds=" + slabRows.Count + " slabs=" + generatedSlabs);
model = nsModel;
