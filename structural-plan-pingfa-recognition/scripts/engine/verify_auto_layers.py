from __future__ import annotations

import io
import json
import sys

from pyautocad import Autocad

from pingfa_config import activate_main_doc, load_config

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    acad = Autocad()
    doc = activate_main_doc(acad, cfg)

    counts: dict[str, int] = {}
    colors: dict[str, int] = {}
    for layer in doc.Layers:
        try:
            name = str(layer.Name)
            if name.lower().endswith("_auto"):
                counts[name] = 0
                colors[name] = int(layer.Color)
        except Exception:
            continue

    for obj in doc.ModelSpace:
        try:
            lname = str(getattr(obj, "Layer", "") or "")
        except Exception:
            continue
        if lname.lower().endswith("_auto"):
            counts[lname] = counts.get(lname, 0) + 1

    print(
        json.dumps(
            {
                "document": doc.Name,
                "auto_layer_count": len(counts),
                "total_auto_entities": sum(counts.values()),
                "counts": dict(sorted(counts.items())),
                "colors": dict(sorted(colors.items())),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
