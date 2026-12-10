# -*- coding: utf-8 -*-
import os
import sys
from collections import Counter

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from tools.draw_axes_and_columns import TARGET_DWG_NAME, compose_transform, resolve_target_document


def iter_layer_counts(doc, container, transform, counts):
    count = getattr(container, "Count", 0)
    for idx in range(count):
        try:
            entity = container.Item(idx)
        except Exception:
            continue
        layer = str(getattr(entity, "Layer", "") or "")
        object_name = str(getattr(entity, "ObjectName", "") or "")
        counts[(layer, object_name)] += 1
        if object_name != "AcDbBlockReference":
            continue
        name = None
        for attr in ("EffectiveName", "Name"):
            try:
                value = getattr(entity, attr)
                if value:
                    name = str(value)
                    break
            except Exception:
                continue
        if not name:
            continue
        try:
            block = doc.Blocks.Item(name)
        except Exception:
            continue
        insertion = (float(entity.InsertionPoint[0]), float(entity.InsertionPoint[1]))
        rotation = float(getattr(entity, "Rotation", 0.0) or 0.0)
        scale_x = float(getattr(entity, "XScaleFactor", 1.0) or 1.0)
        scale_y = float(getattr(entity, "YScaleFactor", 1.0) or 1.0)
        nested = compose_transform(transform, insertion, rotation, scale_x, scale_y)
        iter_layer_counts(doc, block, nested, counts)


def main():
    acad = Autocad(create_if_not_exists=False, visible=False)
    doc = resolve_target_document(acad, TARGET_DWG_NAME)
    counts = Counter()
    base_transform = {"tx": 0.0, "ty": 0.0, "rotation": 0.0, "sx": 1.0, "sy": 1.0}
    iter_layer_counts(doc, doc.ModelSpace, base_transform, counts)
    print("doc", doc.Name)
    for (layer, object_name), count in sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1])):
        if "气体" in layer or "门窗" in layer or "墙" in layer or "隔" in layer or "结构" in layer:
            print(layer, object_name, count)


if __name__ == "__main__":
    main()
