# -*- coding: utf-8 -*-
"""
ETABS COM live connection verification workflow.

No arguments runs a read-only local self-check and exits 0.
Pass --run to connect to an active ETABS instance (or launch one with --launch)
and run a verification portal frame test model.
"""

import argparse
import json
import os
import sys


def self_check():
    return {
        "status": "ok",
        "self_check": True,
        "vendor_process_required": True,
        "script": "verify_connection.py",
        "prog_id": "CSI.ETABS.API.ETABSObject",
        "helper": "ETABSv1.Helper",
    }


def run_live(launch=False):
    try:
        import comtypes.client
    except ImportError as exc:
        raise RuntimeError(f"comtypes package is required on Windows: {exc}") from exc

    comtypes.CoInitialize()
    helper = comtypes.client.CreateObject("ETABSv1.Helper")
    helper = helper.QueryInterface(comtypes.gen.ETABSv1.cHelper)

    if not launch:
        try:
            etabs_obj = helper.GetObject("CSI.ETABS.API.ETABSObject")
            if etabs_obj is None:
                raise RuntimeError("No running ETABS instance found. Start ETABS or pass --launch.")
        except (OSError, comtypes.COMError) as exc:
            raise RuntimeError(f"No running ETABS instance found: {exc}") from exc
    else:
        etabs_obj = helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject")
        etabs_obj.ApplicationStart()

    sap_model = etabs_obj.SapModel
    N_mm_C = 9  # N, mm, C
    sap_model.InitializeNewModel(N_mm_C)
    sap_model.File.NewBlank()

    sap_model.PropFrame.SetRectangle("ColumConc", "C30", 500, 500)
    sap_model.PropFrame.SetRectangle("BeamConc", "C30", 500, 500)
    mod_value = [1000, 0, 0, 1, 1, 1, 1, 1]
    sap_model.PropFrame.SetModifiers("ColumConc", mod_value)
    sap_model.PropFrame.SetModifiers("BeamConc", mod_value)

    col_names = []
    for idx, (x, y) in enumerate([(0, 0), (6000, 0), (0, 6000), (6000, 6000)], start=1):
        name, _ret = sap_model.FrameObj.AddByCoord(x, y, 0, x, y, 3000, " ", "ColumConc", str(idx), "Global")
        col_names.append(name)

    restraint = [True, True, True, True, True, True]  # fixed base support
    for frame_name in col_names:
        p1, p2, _ret = sap_model.FrameObj.GetPoints(frame_name, " ", " ")
        sap_model.PointObj.SetRestraint(p1, restraint)

    beam_coords = [
        ((0, 0, 3000), (6000, 0, 3000)),
        ((6000, 0, 3000), (6000, 6000, 3000)),
        ((6000, 6000, 3000), (0, 6000, 3000)),
        ((0, 6000, 3000), (0, 0, 3000)),
    ]
    beam_names = []
    for idx, (s, e) in enumerate(beam_coords, start=1):
        name, _ret = sap_model.FrameObj.AddByCoord(
            s[0], s[1], s[2], e[0], e[1], e[2], " ", "BeamConc", str(idx), "Global"
        )
        beam_names.append(name)

    sap_model.View.RefreshView(0, False)
    LTYPE_OTHER = 8
    sap_model.LoadPatterns.Add("1", LTYPE_OTHER, 1, True)
    sap_model.LoadPatterns.Add("2", LTYPE_OTHER, 0, True)
    p1, p2, _ret = sap_model.FrameObj.GetPoints(beam_names[0], " ", " ")
    sap_model.PointObj.SetLoadForce(p1, "2", [0, 0, -10, 0, 0, 0])
    sap_model.FrameObj.SetLoadDistributed(beam_names[0], "1", 1, 10, 0, 1, 1800, 1800)

    model_path = os.path.abspath("test_etabs_connection.edb")
    sap_model.File.Save(model_path)
    sap_model.Analyze.RunAnalysis()

    NumberResults = 0
    Obj, Elm, ACase, StepType, StepNum, U1, U2, U3, R1, R2, R3 = ([] for _ in range(11))
    sap_model.Results.Setup.DeselectAllCasesAndCombosForOutput()
    sap_model.Results.Setup.SetCaseSelectedForOutput("1")
    results = sap_model.Results.JointDispl(
        p2, 0, NumberResults, Obj, Elm, ACase, StepType, StepNum, U1, U2, U3, R1, R2, R3
    )
    print(json.dumps({"status": "ok", "model_path": model_path, "joint_displ_u3": results[8]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Attach to running ETABS and execute sample model")
    parser.add_argument("--launch", action="store_true", help="Start a new ETABS instance (use with --run)")
    args = parser.parse_args()
    if not args.run:
        print(json.dumps(self_check(), indent=2))
        return
    try:
        run_live(launch=args.launch)
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
