# -*- coding: utf-8 -*-
"""Read-only self-check and optional live ETABS COM portal-frame smoke test."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


class EtabsComPortalProbe:
    """Encapsulates COM attachment and 3D single-bay RC portal frame sanity check."""

    PROG_ID = "CSI.ETABS.API.ETABSObject"
    HELPER_ID = "ETABSv1.Helper"
    UNIT_N_MM_C = 9
    LOAD_TYPE_OTHER = 8
    FULL_FIXITY: Tuple[bool, ...] = (True, True, True, True, True, True)
    PIER_PLAN: Sequence[Tuple[int, int]] = ((0, 0), (6000, 0), (0, 6000), (6000, 6000))
    ROOF_LEVEL = 3000

    def __init__(self, launch: bool = False) -> None:
        self.launch = launch

    def attach(self):
        import comtypes.client

        comtypes.CoInitialize()
        helper = comtypes.client.CreateObject(self.HELPER_ID).QueryInterface(
            comtypes.gen.ETABSv1.cHelper
        )
        if self.launch:
            app = helper.CreateObjectProgID(self.PROG_ID)
            app.ApplicationStart()
            return app
        app = helper.GetObject(self.PROG_ID)
        if app is None:
            raise RuntimeError("No running ETABS process detected; start ETABS or use --launch.")
        return app

    def run_portal_benchmark(self, save_path: Optional[Path] = None) -> Dict[str, object]:
        app = self.attach()
        sap = app.SapModel
        sap.InitializeNewModel(self.UNIT_N_MM_C)
        sap.File.NewBlank()

        for section_tag in ("ColumConc", "BeamConc"):
            sap.PropFrame.SetRectangle(section_tag, "C30", 500, 500)
            sap.PropFrame.SetModifiers(section_tag, [1000, 0, 0, 1, 1, 1, 1, 1])

        column_ids: List[str] = []
        for idx, (px, py) in enumerate(self.PIER_PLAN, start=1):
            col_id, _ = sap.FrameObj.AddByCoord(
                px, py, 0, px, py, self.ROOF_LEVEL, " ", "ColumConc", f"C{idx}", "Global"
            )
            column_ids.append(col_id)
            base_pt, _, _ = sap.FrameObj.GetPoints(col_id, " ", " ")
            sap.PointObj.SetRestraint(base_pt, list(self.FULL_FIXITY))

        bay_spans = (
            ((0, 0, self.ROOF_LEVEL), (6000, 0, self.ROOF_LEVEL)),
            ((6000, 0, self.ROOF_LEVEL), (6000, 6000, self.ROOF_LEVEL)),
            ((6000, 6000, self.ROOF_LEVEL), (0, 6000, self.ROOF_LEVEL)),
            ((0, 6000, self.ROOF_LEVEL), (0, 0, self.ROOF_LEVEL)),
        )
        beam_ids: List[str] = []
        for idx, (start_pt, end_pt) in enumerate(bay_spans, start=1):
            beam_id, _ = sap.FrameObj.AddByCoord(
                *start_pt, *end_pt, " ", "BeamConc", f"B{idx}", "Global"
            )
            beam_ids.append(beam_id)

        sap.View.RefreshView(0, False)
        sap.LoadPatterns.Add("1", self.LOAD_TYPE_OTHER, 1, True)
        sap.LoadPatterns.Add("2", self.LOAD_TYPE_OTHER, 0, True)

        n1, n2, _ = sap.FrameObj.GetPoints(beam_ids[0], " ", " ")
        sap.PointObj.SetLoadForce(n1, "2", [0, 0, -10, 0, 0, 0])
        sap.FrameObj.SetLoadDistributed(beam_ids[0], "1", 1, 10, 0, 1, 1800, 1800)

        target_edb = (save_path or Path("test_etabs_connection.edb")).resolve()
        sap.File.Save(str(target_edb))
        sap.Analyze.RunAnalysis()

        sap.Results.Setup.DeselectAllCasesAndCombosForOutput()
        sap.Results.Setup.SetCaseSelectedForOutput("1")
        empty_lists = [[] for _ in range(11)]
        joint_res = sap.Results.JointDispl(n2, 0, 0, *empty_lists)
        return {"status": "ok", "model_path": str(target_edb), "joint_displ_u3": joint_res[8]}


def build_self_check() -> Dict[str, object]:
    return {
        "status": "ok",
        "self_check": True,
        "vendor_process_required": True,
        "script": "verify_connection.py",
        "prog_id": EtabsComPortalProbe.PROG_ID,
        "helper": EtabsComPortalProbe.HELPER_ID,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Attach to ETABS COM and solve portal test.")
    parser.add_argument("--launch", action="store_true", help="Launch new ETABS instance (requires --run).")
    args = parser.parse_args(argv)

    if not args.run:
        print(json.dumps(build_self_check(), indent=2))
        return 0

    try:
        outcome = EtabsComPortalProbe(launch=args.launch).run_portal_benchmark()
        print(json.dumps(outcome))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
