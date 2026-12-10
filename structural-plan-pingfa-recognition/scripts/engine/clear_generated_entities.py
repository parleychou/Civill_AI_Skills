from __future__ import annotations

import io
import json
import sys
import time

import comtypes.client

from pingfa_config import load_config

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()


def list_docs(app, attempts: int = 10):
    last_error = None
    for idx in range(attempts):
        try:
            return list(app.Documents)
        except Exception as exc:
            last_error = exc
            time.sleep(0.5 * (idx + 1))
    raise last_error


def clear_doc_auto_entities(doc) -> dict:
    deleted = 0
    layer_counts: dict[str, int] = {}
    for attempt in range(8):
        try:
            doomed = []
            for obj in doc.ModelSpace:
                try:
                    layer = str(getattr(obj, "Layer", "") or "")
                except Exception:
                    continue
                if layer.lower().endswith("_auto"):
                    doomed.append((obj, layer))
            for obj, layer in doomed:
                try:
                    obj.Delete()
                    deleted += 1
                    layer_counts[layer] = layer_counts.get(layer, 0) + 1
                except Exception:
                    continue
            return {
                "document": doc.Name,
                "deleted_count": deleted,
                "deleted_by_layer": dict(sorted(layer_counts.items())),
            }
        except Exception:
            time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"无法清理文档中的 _auto 图元: {doc.Name}")


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    app = comtypes.client.GetActiveObject("AutoCAD.Application")
    docs = list_docs(app)

    target_keys = [
        str(k).strip().lower()
        for k in (
            cfg.get("main_dwg"),
            cfg.get("main_dwg_match"),
            cfg.get("beam_calc_dwg"),
            cfg.get("slab_calc_dwg"),
        )
        if str(k or "").strip()
    ]

    summary = []
    for doc in docs:
        try:
            name = doc.Name
        except Exception:
            continue
        if target_keys:
            low = name.lower()
            if not any(key in low or low in key for key in target_keys):
                continue
        summary.append(clear_doc_auto_entities(doc))

    # If filter matched nothing, clear ActiveDocument
    if not summary and docs:
        summary.append(clear_doc_auto_entities(app.ActiveDocument))

    print(json.dumps({"cleared_documents": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
