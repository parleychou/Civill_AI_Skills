from __future__ import annotations

"""insitu — bind EVERY in-situ (原位标注) text to the beam span it belongs to.

Rule enforced here (16G101-1):
  * an in-situ annotation always wins over the concentrated mark (集中标注);
  * therefore every in-situ annotation must end up attached to exactly one beam span,
    and any annotation that cannot be bound is reported as an orphan instead of being
    silently dropped.

In-situ annotations are drafted *beside* the beam edge, not on its centreline, so the
search is active and staged:
  pass 1  inside the span, small perpendicular offset, same rotation, same drawn width
  pass 2  same span containment, widened perpendicular offset and relaxed rotation
  pass 3  nearest width-compatible span (flagged weak=True for human review)

The drawn double-line gap is the beam's real width, so a section annotation whose
width differs from that gap belongs to another beam -- this single check removes most
cross-beam leakage.
"""

import io
import json
import math
import sys

from pingfa_config import load_config, out_path

from pingfa_config import ensure_utf8_stdout

ensure_utf8_stdout()

INSITU_KINDS = {"section_override", "stirrup", "longitudinal", "torsion_bar", "elevation_diff", "other"}


def angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def load_segments(cfg: dict) -> list[dict]:
    data = json.loads(out_path(cfg, "beam_centerline_result.json").read_text(encoding="utf-8"))
    segs = []
    for item in data.get("centerlines", []):
        start = item.get("start") or [0.0, 0.0]
        end = item.get("end") or [0.0, 0.0]
        dx = float(end[0]) - float(start[0])
        dy = float(end[1]) - float(start[1])
        length = math.hypot(dx, dy)
        if length < 200.0:
            continue
        segs.append({
            "id": item.get("id"),
            "start": (float(start[0]), float(start[1])),
            "end": (float(end[0]), float(end[1])),
            "angle": math.degrees(math.atan2(dy, dx)) % 180.0,
            "length": length,
            "width": float(item.get("width") or 0.0),
        })
    return segs


def is_insitu(item: dict) -> bool:
    """In-situ = anything that is not a concentrated beam mark."""
    if (item.get("mark") or "").strip():
        return False
    if item.get("kind") not in INSITU_KINDS:
        return False
    text = (item.get("cleaned") or "").strip()
    if not text:
        return False
    return True


def score_against(text: dict, seg: dict, cfg: dict) -> dict | None:
    """Geometric fit of one annotation against one beam span (None = not compatible)."""
    tol = cfg.get("tolerances") or {}
    width_tol = float(tol.get("insitu_width_tol", 60.0))

    section = text.get("section")
    if section and len(section) >= 2 and section[1] and seg["width"] > 0:
        if abs(float(section[0]) - seg["width"]) > width_tol:
            return None

    ax, ay = seg["start"]
    bx, by = seg["end"]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 0:
        return None
    px, py = float(text["point"][0]), float(text["point"][1])
    t = ((px - ax) * dx + (py - ay) * dy) / l2
    perp = abs((px - ax) * dy - (py - ay) * dx) / math.sqrt(l2)
    rot = text.get("rotation")
    # extract_beam_texts writes rotation in RADIANS
    rdiff = angle_diff(math.degrees(float(rot)), seg["angle"]) if rot is not None else 0.0
    return {"t": t, "perp": perp, "rot_diff": rdiff}


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    segs = load_segments(cfg)
    texts = json.loads(out_path(cfg, "beam_texts_result.json").read_text(encoding="utf-8")).get("items", [])
    tol = cfg.get("tolerances") or {}

    perp_base = float(tol.get("insitu_perp_base", 900.0))
    perp_max = float(tol.get("insitu_perp_max", 2200.0))
    ang_tol = float(tol.get("insitu_angle_tol", 20.0))

    passes = [
        ("span+offset", 0.0, 1.0, perp_base, ang_tol, False),
        ("widened", 0.0, 1.0, perp_max, 45.0, False),
        ("nearest", -0.15, 1.15, perp_max, 60.0, True),
    ]

    pending = [i for i, item in enumerate(texts) if is_insitu(item)]
    bound: dict[int, dict] = {}

    for name, t_lo, t_hi, perp_lim, rot_lim, weak in passes:
        for idx in pending:
            if idx in bound:
                continue
            item = texts[idx]
            best = None
            for seg in segs:
                fit = score_against(item, seg, cfg)
                if fit is None:
                    continue
                if fit["t"] < t_lo or fit["t"] > t_hi:
                    continue
                if fit["perp"] > perp_lim:
                    continue
                if fit["rot_diff"] > rot_lim:
                    continue
                # prefer sitting inside the span, then close to the beam edge
                outside = 0.0 if 0.0 <= fit["t"] <= 1.0 else min(abs(fit["t"]), abs(fit["t"] - 1.0))
                score = fit["perp"] + outside * 2000.0
                if best is None or score < best[0]:
                    best = (score, seg, fit)
            if best is None:
                continue
            _, seg, fit = best
            bound[idx] = {
                "segment_id": seg["id"],
                "method": name,
                "weak": weak,
                "perp": round(fit["perp"], 1),
                "t": round(fit["t"], 3),
            }

    # one section annotation per span: keep the closest, release the rest as orphans
    section_owner: dict[str, tuple[float, int]] = {}
    for idx, info in list(bound.items()):
        if (texts[idx].get("kind") or "") != "section_override" and not texts[idx].get("section"):
            continue
        sid = info["segment_id"]
        prev = section_owner.get(sid)
        if prev is None or info["perp"] < prev[0]:
            if prev is not None:
                bound.pop(prev[1], None)
            section_owner[sid] = (info["perp"], idx)
        else:
            bound.pop(idx, None)

    orphans = [i for i in pending if i not in bound]
    weak = [i for i, info in bound.items() if info["weak"]]

    bindings = []
    for idx, info in sorted(bound.items()):
        item = texts[idx]
        bindings.append({
            "text_index": idx,
            "kind": item.get("kind"),
            "text": (item.get("cleaned") or "")[:60],
            "point": [round(float(item["point"][0])), round(float(item["point"][1]))],
            "segment_id": info["segment_id"],
            "method": info["method"],
            "weak": info["weak"],
            "perp": info["perp"],
            "t": info["t"],
        })

    result = {
        "document": cfg.get("main_dwg") or "",
        "insitu_total": len(pending),
        "bound": len(bindings),
        "orphan_count": len(orphans),
        "weak_count": len(weak),
        "orphans": [
            {
                "text_index": i,
                "kind": texts[i].get("kind"),
                "text": (texts[i].get("cleaned") or "")[:60],
                "point": [round(float(texts[i]["point"][0])), round(float(texts[i]["point"][1]))],
            }
            for i in orphans
        ],
        "bindings": bindings,
    }
    dest = out_path(cfg, "insitu_match_result.json")
    dest.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print("insitu_annotations:", len(pending))
    print("bound:", len(bindings), "weak:", len(weak), "orphan:", len(orphans))
    for o in result["orphans"][:15]:
        print("  ORPHAN", o["kind"], repr(o["text"]), o["point"])
    print("json:", dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
