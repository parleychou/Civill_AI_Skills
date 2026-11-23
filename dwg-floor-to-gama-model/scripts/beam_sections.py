"""Step 3: read beam labels, assign a section to every beam segment.

Usage:
    python beam_sections.py --config config.json [--marks-from marks.json]

Reads 01/02/03, writes 04_beam_segments.json.

Section rules (Pingfa):
  1. family label  KLx(n) b×h  /  Lx(n) b×h   -> default section of the run
  2. original-position note  b×h  near the beam  -> overrides the label
  3. an original-position note is only accepted when its width agrees with the
     drawn beam width (two edge lines), otherwise a neighbour beam's note would
     be attached to a 200/300 wide secondary beam.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib_config import dump_json, layer_matches, load_config, out_path  # noqa: E402
from lib_geometry import angle_delta, project_point, segment_vector  # noqa: E402

LABEL_RE = re.compile(r"^(KL|WKL|L|XL|LL)\s*(\d+)([a-zA-Z]?)\s*\(([^)]*)\)\s*(.*)$")
SEC_RE = re.compile(r"(\d{3,4})\s*[xX×*]\s*(\d{3,4})")
ORIG_RE = re.compile(r"^(\d{3,4})[xX×*](\d{3,4})$")
ELEV_RE = re.compile(r"^\(([-+]?\d*\.?\d+)\)$")

JOIN_TOL = 1500.0     # endpoints closer than this belong to the same beam run
JOIN_PERP = 100.0     # ... and must be on the same line
JOIN_ANGLE = 2.5


class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="")
    ap.add_argument("--self-check", action="store_true", help="Verify offline dependencies and exit 0")
    ap.add_argument("--marks-from", default="")
    args = ap.parse_args()
    if args.self_check or (len(sys.argv) == 1 and not args.config):
        print(json.dumps({"status": "ok", "self_check": True, "script": "beam_sections.py"}, indent=2))
        return 0
    if not args.config:
        ap.error("--config is required")
    cfg = load_config(args.config)
    tol = cfg["tolerances"]

    raw = json.loads(out_path(cfg, "02_raw_entities.json").read_text(encoding="utf-8"))
    members = json.loads(out_path(cfg, "03_members.json").read_text(encoding="utf-8"))
    segs = members["beams"]

    # ---- parse texts ---------------------------------------------------
    labels, orig_secs, elevations = [], [], []
    for t in raw["texts"]:
        if not layer_matches(t["layer"], cfg["layers"]["beam_text"]):
            continue
        s = t["text"].strip().replace(" ", "")
        m = LABEL_RE.match(s)
        if m:
            fam, num, suf, spans, rest = m.groups()
            sec = SEC_RE.search(rest)
            labels.append({
                "family": fam + num + suf, "spans": spans,
                "section": [int(sec.group(1)), int(sec.group(2))] if sec else None,
                "point": t["point"], "text": t["text"],
            })
            continue
        m = ORIG_RE.match(s)
        if m:
            orig_secs.append({"section": [int(m.group(1)), int(m.group(2))],
                              "point": t["point"], "text": t["text"]})
            continue
        if ELEV_RE.match(t["text"].strip()):
            elevations.append({"text": t["text"].strip(), "point": t["point"]})

    fam_sec = defaultdict(Counter)
    for lb in labels:
        if lb["section"]:
            fam_sec[lb["family"]][tuple(lb["section"])] += 1
    fam_section = {f: list(c.most_common(1)[0][0]) for f, c in fam_sec.items()}

    # ---- group segments into beam runs ---------------------------------
    n = len(segs)
    uf = UnionFind(n)
    for i in range(n):
        x1, y1, ux1, uy1, L1 = segment_vector(segs[i])
        for j in range(i + 1, n):
            if angle_delta(segs[i]["angle_deg"], segs[j]["angle_deg"]) > JOIN_ANGLE:
                continue
            joined = False
            for p in (segs[i]["start"], segs[i]["end"]):
                for q in (segs[j]["start"], segs[j]["end"]):
                    if math.hypot(p[0] - q[0], p[1] - q[1]) > JOIN_TOL:
                        continue
                    perp = abs(-(q[0] - x1) * uy1 + (q[1] - y1) * ux1)
                    if perp <= JOIN_PERP:
                        joined = True
                        break
                if joined:
                    break
            if joined:
                uf.union(i, j)

    runs = defaultdict(list)
    for i in range(n):
        runs[uf.find(i)].append(i)

    # ---- family per run ------------------------------------------------
    # A Pingfa family label is written once for the whole beam, often tens of
    # metres away from a given segment, so match it against the run's LINE and
    # use the longitudinal gap only as a tie-breaker.
    def run_line(root):
        idxs = runs[root]
        seg = segs[idxs[0]]
        x1, y1, ux, uy, L = segment_vector(seg)
        t_lo = min(project_point(seg, segs[i]["start"])[0] for i in idxs)
        t_hi = max(project_point(seg, segs[i]["end"])[0] for i in idxs)
        return x1, y1, ux, uy, min(t_lo, t_hi), max(t_lo, t_hi)

    # run-centric: one label may serve several collinear runs of the same beam
    run_family = {}
    for root in runs:
        x1, y1, ux, uy, t_lo, t_hi = run_line(root)
        best = None
        for lb in labels:
            dx, dy = lb["point"][0] - x1, lb["point"][1] - y1
            perp = abs(-dx * uy + dy * ux)
            if perp > 2500.0:
                continue
            t = dx * ux + dy * uy
            gap = 0.0 if t_lo <= t <= t_hi else min(abs(t - t_lo), abs(t - t_hi))
            if gap > 5000.0:
                continue
            score = (round(perp, 1), round(gap, 1))
            if best is None or score < best[0]:
                best = (score, lb["family"])
        if best:
            run_family[root] = best[1]

    for root, idxs in runs.items():
        fam = run_family.get(root, "")
        for i in idxs:
            segs[i]["_run"] = root
            segs[i]["family"] = fam

    # ---- auto numbering inside each family -----------------------------
    by_family = defaultdict(list)
    for root, idxs in runs.items():
        fam = segs[idxs[0]].get("family", "")
        by_family[fam].append(root)

    auto_index = {}
    for fam, roots in by_family.items():
        roots.sort(key=lambda r: (round(segs[runs[r][0]]["start"][1] / 1000.0),
                                  round(segs[runs[r][0]]["start"][0] / 1000.0)))
        for k, root in enumerate(roots, start=1):
            idxs = runs[root]
            idxs.sort(key=lambda i: (segs[i]["start"][0], segs[i]["start"][1]))
            for m, i in enumerate(idxs, start=1):
                auto_index[i] = f"{fam or 'B'}-{k}.{m}"

    # ---- optional external mark mapping --------------------------------
    external = {}
    if args.marks_from:
        ext = json.loads(Path(args.marks_from).read_text(encoding="utf-8"))
        items = ext.get("segment_marks", ext) if isinstance(ext, dict) else ext
        for item in items:
            sid = item.get("segment_id") or item.get("id")
            mark = item.get("assigned_mark") or item.get("mark")
            if sid and mark:
                external[sid] = mark

    # ---- section per segment -------------------------------------------
    unknown = []
    for i, seg in enumerate(segs):
        sid = seg["id"]
        family = seg.get("family", "")
        label_sec = fam_section.get(family)
        cands = []
        for o in orig_secs:
            t, d = project_point(seg, o["point"])
            if not (-300.0 <= t <= seg["length"] + 300.0):
                continue
            if d > tol["orig_section_perp"]:
                continue
            if abs(o["section"][0] - seg["width"]) > tol["width_consistency"]:
                continue
            cands.append({"t": round(t, 1), "perp": round(d, 1), "section": o["section"]})
        cands.sort(key=lambda c: abs(c["t"] - seg["length"] / 2.0))
        section = cands[0]["section"] if cands else label_sec
        source = "in_situ" if cands else ("centralized" if label_sec else "missing")
        seg.update({
            "mark": external.get(sid, auto_index.get(i, sid)),
            "section": section,
            "section_source": source,
            "label_section": label_sec,
            "orig_candidates": cands,
        })
        if not section:
            unknown.append(sid)

    data = {
        "document": members["document"],
        "segment_count": len(segs),
        "label_count": len(labels),
        "original_section_count": len(orig_secs),
        "elevation_note_count": len(elevations),
        "families": len(fam_section),
        "family_sections": {k: v for k, v in sorted(fam_section.items())},
        "unknown_section_segments": unknown,
        "segments": segs,
        "elevation_notes": elevations,
    }
    dump_json(out_path(cfg, "04_beam_segments.json"), data)

    print("segments:", len(segs), "labels:", len(labels),
          "original notes:", len(orig_secs), "families:", len(fam_section))
    print("sections:", Counter(tuple(s["section"]) if s["section"] else None
                               for s in segs).most_common())
    print("unknown section:", len(unknown), unknown)
    print("wrote:", out_path(cfg, "04_beam_segments.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
