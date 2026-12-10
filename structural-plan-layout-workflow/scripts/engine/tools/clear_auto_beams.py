# -*- coding: utf-8 -*-
import os
import sys

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from tools.draw_axes_and_columns import TARGET_DWG_NAME, resolve_target_document
from tools.draw_main_beams import LEGACY_CLEAR_LAYERS, OUTPUT_LAYERS, clear_layers


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    removed = clear_layers(doc, [cfg["name"] for cfg in OUTPUT_LAYERS.values()] + LEGACY_CLEAR_LAYERS)
    try:
        doc.Regen(1)
    except Exception:
        pass
    print("doc", doc.Name)
    print("removed", removed)


if __name__ == "__main__":
    main()
