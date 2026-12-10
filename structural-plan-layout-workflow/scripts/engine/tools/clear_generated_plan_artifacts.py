import argparse
import os
import sys
import time
from pathlib import Path

from pyautocad import Autocad


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


from tools.draw_axes_and_columns import OUTPUT_LAYERS as AXES_OUTPUT_LAYERS
from tools.draw_main_beams import LEGACY_CLEAR_LAYERS, OUTPUT_LAYERS, clear_layers
from tools.draw_slab_wall_debug import DEBUG_LAYERS as SLAB_WALL_DEBUG_LAYERS, LEGACY_CLEAR_LAYERS as DEBUG_LEGACY_CLEAR_LAYERS


DEFAULT_FLOORS = ["2F", "3F", "4F", "5F", "6F", "7F"]
EXTRA_GENERATED_LAYERS = [
    "slab_thickness_auto",
]
COM_RETRY_COUNT = 8
COM_RETRY_DELAY_SEC = 1.0


def parse_csv(text, default):
    items = [item.strip() for item in str(text or "").split(",") if item.strip()]
    return items or list(default)


def normalize_document_name(name):
    text = str(name or "").strip().lower()
    if text.endswith(".dwg"):
        text = text[:-4]
    return text


def retry_com(action, label):
    last_error = None
    for _ in range(COM_RETRY_COUNT):
        try:
            return action()
        except Exception as exc:
            last_error = exc
            time.sleep(COM_RETRY_DELAY_SEC)
    raise RuntimeError("%s failed after %s retries: %s" % (label, COM_RETRY_COUNT, last_error))


def build_generated_layer_names():
    layer_names = [cfg["name"] for cfg in AXES_OUTPUT_LAYERS.values()]
    layer_names.extend(cfg["name"] for cfg in OUTPUT_LAYERS.values())
    layer_names.extend(LEGACY_CLEAR_LAYERS)
    layer_names.extend(cfg["name"] for cfg in SLAB_WALL_DEBUG_LAYERS.values())
    layer_names.extend(DEBUG_LEGACY_CLEAR_LAYERS)
    layer_names.extend(EXTRA_GENERATED_LAYERS)
    return sorted(set(layer_names))


def resolve_or_open_document(acad, floor_name):
    target = normalize_document_name(floor_name)
    documents = retry_com(lambda: acad.app.Documents, "get AutoCAD documents")
    for doc in documents:
        try:
            if normalize_document_name(getattr(doc, "Name", "")) == target:
                retry_com(lambda doc=doc: doc.Activate(), "activate %s" % floor_name)
                return doc
        except Exception:
            continue

    drawing_path = Path(PROJECT_ROOT) / ("%s.dwg" % floor_name)
    if not drawing_path.is_file():
        raise FileNotFoundError(str(drawing_path))
    doc = retry_com(lambda: acad.app.Documents.Open(str(drawing_path)), "open %s" % floor_name)
    try:
        retry_com(lambda: doc.Activate(), "activate %s" % floor_name)
    except Exception:
        pass
    return doc


def unlock_layers(doc, layer_names):
    names = set(layer_names)
    for layer in doc.Layers:
        try:
            if getattr(layer, "Name", "") not in names:
                continue
        except Exception:
            continue
        for attr, value in (("LayerOn", True), ("Freeze", False), ("Lock", False)):
            try:
                setattr(layer, attr, value)
            except Exception:
                pass


def count_layer_entities(doc, layer_names):
    names = set(layer_names)
    model = doc.ModelSpace
    count = 0
    for idx in range(model.Count):
        try:
            entity = model.Item(idx)
            if getattr(entity, "Layer", "") in names:
                count += 1
        except Exception:
            continue
    return count


def clear_generated_plan_artifacts(doc, layer_names=None):
    layers = layer_names or build_generated_layer_names()
    before = retry_com(lambda: count_layer_entities(doc, layers), "count generated entities before clear")
    if before == 0:
        return {"before": 0, "removed": 0, "after": 0}
    retry_com(lambda: unlock_layers(doc, layers), "unlock generated layers")
    removed = retry_com(lambda: clear_layers(doc, layers), "clear generated entities")
    after = retry_com(lambda: count_layer_entities(doc, layers), "count generated entities after clear")
    try:
        retry_com(lambda: doc.Regen(1), "regen document")
    except Exception:
        pass
    return {"before": before, "removed": removed, "after": after}


def main():
    parser = argparse.ArgumentParser(description="Clear generated structural plan artifacts from floor DWGs.")
    parser.add_argument("--floors", default=",".join(DEFAULT_FLOORS), help="Comma-separated floor names, e.g. 2F,3F")
    parser.add_argument("--no-save", action="store_true", help="Clear without saving the DWG files.")
    args = parser.parse_args()

    floors = parse_csv(args.floors, DEFAULT_FLOORS)
    layer_names = build_generated_layer_names()
    acad = Autocad(create_if_not_exists=False, visible=False)
    print("layers", ",".join(layer_names))
    for floor_name in floors:
        doc = retry_com(lambda floor_name=floor_name: resolve_or_open_document(acad, floor_name), "resolve %s" % floor_name)
        report = retry_com(
            lambda doc=doc: clear_generated_plan_artifacts(doc, layer_names),
            "clear generated artifacts for %s" % floor_name,
        )
        if not args.no_save:
            retry_com(lambda doc=doc: doc.Save(), "save %s" % floor_name)
        doc_name = floor_name
        try:
            doc_name = retry_com(lambda doc=doc: getattr(doc, "Name", floor_name), "read document name for %s" % floor_name)
        except Exception:
            pass
        print(
            "floor=%s doc=%s before=%s removed=%s after=%s saved=%s"
            % (
                floor_name,
                doc_name,
                report["before"],
                report["removed"],
                report["after"],
                "no" if args.no_save else "yes",
            )
        )


if __name__ == "__main__":
    main()
