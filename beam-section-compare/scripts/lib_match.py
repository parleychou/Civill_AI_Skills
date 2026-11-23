"""Matching and comparison core for beam sections.

Both sides are normalised to:
    {"name": str, "beams": [ {id, mark, section, source, start, end, angle_deg, width, orig_candidates} ],
     "columns": [ {center:[x,y], b, h} ]}
"""
from __future__ import annotations

import math
from collections import Counter

STATUS_ORDER = ["FAIL", "CONFLICT", "REVIEW", "UNMATCHED", "PASS"]


def seg_vec(s):
    x1, y1 = s["start"]
    x2, y2 = s["end"]
    L = math.hypot(x2 - x1, y2 - y1) or 1e-9
    return x1, y1, (x2 - x1) / L, (y2 - y1) / L, L


def project(seg, pt):
    x1, y1, ux, uy, _ = seg_vec(seg)
    dx, dy = pt[0] - x1, pt[1] - y1
    return dx * ux + dy * uy, abs(-dx * uy + dy * ux)


def angle_gap(a, b):
    d = abs((a % 180.0) - (b % 180.0))
    return min(d, 180.0 - d)


def align_by_columns(ref_columns, tgt_columns, size_tol=25.0, hit_tol=120.0):
    """Translation that maps reference coordinates onto target coordinates."""
    cand = []
    for rc in ref_columns:
        for tc in tgt_columns:
            if abs(rc["b"] - tc["b"]) <= size_tol and abs(rc["h"] - tc["h"]) <= size_tol:
                cand.append((tc["center"][0] - rc["center"][0],
                             tc["center"][1] - rc["center"][1]))
    if not cand:
        raise ValueError("No same-section column pairs found for alignment; check inputs or supply manual translation.")
    best = None
    for tx, ty in cand:
        hits = 0
        for rc in ref_columns:
            px, py = rc["center"][0] + tx, rc["center"][1] + ty
            if any(math.hypot(px - tc["center"][0], py - tc["center"][1]) < hit_tol
                   for tc in tgt_columns):
                hits += 1
        if best is None or hits > best[0]:
            best = (hits, tx, ty)
    _, tx, ty = best
    res = sorted(min(math.hypot(rc["center"][0] + tx - tc["center"][0],
                                rc["center"][1] + ty - tc["center"][1])
                     for tc in tgt_columns) for rc in ref_columns)
    stats = {
        "column_count": len(ref_columns),
        "matched_columns": sum(1 for v in res if v < hit_tol),
        "mean_mm": round(sum(res) / len(res), 1),
        "median_mm": round(res[len(res) // 2], 1),
        "max_mm": round(res[-1], 1),
    }
    return tx, ty, stats


def local_section(draw_seg, ref_seg, ref_len):
    """Drawing section at the reference beam's midpoint: original note first."""
    x1, y1, ux, uy, _ = seg_vec(draw_seg)
    mx = (ref_seg["start"][0] + ref_seg["end"][0]) / 2.0
    my = (ref_seg["start"][1] + ref_seg["end"][1]) / 2.0
    t_mid = (mx - x1) * ux + (my - y1) * uy
    local, best = None, 1e9
    for c in draw_seg.get("orig_candidates", []):
        gap = abs(c["t"] - t_mid)
        if gap <= ref_len / 2.0 + 400.0 and gap < best:
            best, local = gap, c["section"]
    return local, t_mid


def compare(ref, tgt, translation, matching, tolerance):
    """Match every reference beam against target beams and compare b×h."""
    tx, ty = translation
    angle_tol = matching["angle_tol"]
    perp_tol = matching["perp_tol"]
    overlap_min = matching["overlap_min"]

    tgt_segs = []
    for s in tgt["beams"]:
        x1, y1, ux, uy, L = seg_vec(s)
        tgt_segs.append({**s, "_x1": x1, "_y1": y1, "_ux": ux, "_uy": uy, "_L": L})

    rows = []
    for r in ref["beams"]:
        px, py = r["start"][0] + tx, r["start"][1] + ty
        qx, qy = r["end"][0] + tx, r["end"][1] + ty
        _, _, ux, uy, L = seg_vec({"start": [px, py], "end": [qx, qy]})
        mx, my = (px + qx) / 2.0, (py + qy) / 2.0
        ang = math.degrees(math.atan2(qy - py, qx - px)) % 180.0

        cands = []
        for s in tgt_segs:
            if angle_gap(ang, s["angle_deg"]) > angle_tol:
                continue
            perp = abs(-(mx - s["_x1"]) * s["_uy"] + (my - s["_y1"]) * s["_ux"])
            if perp > perp_tol:
                continue
            t1 = (s["_x1"] - px) * ux + (s["_y1"] - py) * uy
            t2 = (s["end"][0] - px) * ux + (s["end"][1] - py) * uy
            ov = max(0.0, min(L, max(t1, t2)) - max(0.0, min(t1, t2)))
            if ov <= 1.0:
                continue
            cands.append({"seg": s, "perp": perp, "ov": ov})
        # a beam whose width already disagrees is a weaker candidate than a
        # width-compatible neighbour; otherwise a parallel 200-wide beam can
        # steal a 400-wide beam's match in dense areas.
        ref_b = (r.get("section") or [None])[0]
        def width_ok(c):
            tw = c["seg"].get("width")
            return ref_b is None or tw is None or abs(tw - ref_b) <= 60.0
        cands.sort(key=lambda c: (0 if width_ok(c) else 1, -c["ov"], c["perp"]))

        match, status = None, "UNMATCHED"
        if cands:
            usable = [c for c in cands if width_ok(c)] or cands
            cover = min(sum(c["ov"] for c in usable), L) / L
            main = usable[0]["seg"]
            if cover >= overlap_min:
                local, _ = local_section(main, {"start": [px, py], "end": [qx, qy]}, L)
                tsec = local or main.get("section")
                src = "in_situ" if local else main.get("source", "")
                match = {
                    "target_id": main["id"], "target_mark": main.get("mark", ""),
                    "target_section": tsec, "target_source": src,
                    "overlap": round(cover, 2), "perp_mm": round(usable[0]["perp"], 1),
                    "pieces": len(cands),
                }
                if not tsec:
                    status = "REVIEW"
                else:
                    db = r["section"][0] - tsec[0]
                    dh = r["section"][1] - tsec[1]
                    match["delta"] = [round(db, 1), round(dh, 1)]
                    status = "PASS" if abs(db) <= tolerance and abs(dh) <= tolerance else "FAIL"
        rows.append({
            "ref_id": r["id"], "ref_mark": r.get("mark", ""),
            "ref_section": r.get("section"), "ref_source": r.get("source", ""),
            "ref_start": [round(px, 1), round(py, 1)],
            "ref_end": [round(qx, 1), round(qy, 1)],
            "status": status, "match": match,
        })
    return rows


def aggregate_by_target(rows, tgt, tolerance):
    """Roll reference beams up to the target beam they land on."""
    per = {}
    for s in tgt["beams"]:
        per[s["id"]] = {
            "target_id": s["id"], "mark": s.get("mark", ""),
            "target_section": s.get("section"), "source": s.get("source", ""),
            "start": s["start"], "end": s["end"],
            "ref_ids": [], "ref_sections": Counter(), "status": "UNMATCHED",
        }
    for r in rows:
        m = r["match"]
        if not m:
            continue
        rec = per[m["target_id"]]
        rec["ref_ids"].append(r["ref_id"])
        rec["ref_sections"][tuple(r["ref_section"]) if r["ref_section"] else None] += 1
    for rec in per.values():
        if not rec["ref_ids"]:
            continue
        if not rec["target_section"]:
            rec["status"] = "REVIEW"
            continue
        secs = [k for k in rec["ref_sections"] if k]
        if not secs:
            rec["status"] = "REVIEW"
            continue
        if len(secs) > 1:
            ok = all(abs(k[0] - rec["target_section"][0]) <= tolerance and
                     abs(k[1] - rec["target_section"][1]) <= tolerance for k in secs)
            rec["status"] = "PASS" if ok else "CONFLICT"
        else:
            k = secs[0]
            ok = (abs(k[0] - rec["target_section"][0]) <= tolerance and
                  abs(k[1] - rec["target_section"][1]) <= tolerance)
            rec["status"] = "PASS" if ok else "FAIL"
    out = list(per.values())
    for rec in out:
        rec["ref_sections"] = [{"section": list(k) if k else None, "count": v}
                               for k, v in rec["ref_sections"].items()]
    return out


def section_matrix(rows):
    """(reference section, target section, source) -> count, for the diff summary."""
    c = Counter()
    for r in rows:
        m = r["match"]
        if not m or r["status"] != "FAIL":
            continue
        rs = tuple(r["ref_section"]) if r["ref_section"] else ("?", "?")
        ts = tuple(m["target_section"]) if m["target_section"] else ("?", "?")
        c[(rs, ts, m["target_source"])] += 1
    out = []
    for (rs, ts, src), n in c.most_common():
        out.append({"ref_section": list(rs), "target_section": list(ts),
                    "target_source": src, "count": n})
    return out


def family_matrix(target_rows, ref_rows):
    """Per mark family: which sections appear on each side."""
    fam = {}
    for rec in target_rows:
        key = rec["mark"].split("-")[0] if rec["mark"] else ""
        if not key:
            continue
        entry = fam.setdefault(key, {"family": key, "target": Counter(), "ref": Counter()})
        if rec["target_section"]:
            entry["target"][tuple(rec["target_section"])] += 1
    for r in ref_rows:
        key = (r["ref_mark"] or "").split("-")[0]
        if not key or not r["ref_section"]:
            continue
        entry = fam.setdefault(key, {"family": key, "target": Counter(), "ref": Counter()})
        entry["ref"][tuple(r["ref_section"])] += 1
    out = []
    for key in sorted(fam):
        e = fam[key]
        out.append({
            "family": key,
            "target": [{"section": list(k), "count": v} for k, v in e["target"].most_common()],
            "reference": [{"section": list(k), "count": v} for k, v in e["ref"].most_common()],
        })
    return out
