# -*- coding: utf-8 -*-
"""Read-only Abaqus CAE MDB, Job, and ODB state extractor (Python 2/3 compatible)."""

import os


def _safe_get(obj, attr, fallback=None):
    if obj is None:
        return fallback
    try:
        return getattr(obj, attr)
    except Exception:
        return fallback


def _safe_count(collection):
    if collection is None:
        return 0
    try:
        return len(collection)
    except Exception:
        return 0


def _sorted_keys(mapping):
    try:
        return sorted(str(k) for k in mapping.keys())
    except Exception:
        return []


def _cls_tag(val):
    cls = getattr(val, "__class__", None)
    return cls.__name__ if cls is not None else type(val).__name__


class CaeReadOnlyProbe(object):
    """Collects non-mutating metadata from active Abaqus models, jobs, and ODB archives."""

    def __init__(self, max_items=200, max_log_lines=40):
        self.limit = max(1, min(int(max_items), 1000))
        self.log_limit = max(1, min(int(max_log_lines), 200))

    def _cap(self, items):
        vals = list(items)
        return {"count": len(vals), "items": vals[: self.limit], "truncated": len(vals) > self.limit}

    @staticmethod
    def _entity_counts(container):
        attrs = (
            ("vertices", "vertices"),
            ("edges", "edges"),
            ("faces", "faces"),
            ("cells", "cells"),
            ("nodes", "nodes"),
            ("elements", "elements"),
            ("sets", "sets"),
            ("surfaces", "surfaces"),
        )
        return dict((k, _safe_count(_safe_get(container, a))) for k, a in attrs)

    def _summarize_regions(self, repo):
        rows = []
        names = _sorted_keys(repo)
        for name in names[: self.limit]:
            reg = repo[name]
            rows.append(
                {
                    "name": name,
                    "type": _cls_tag(reg),
                    "counts": dict(
                        (k, _safe_count(_safe_get(reg, k)))
                        for k in ("vertices", "edges", "faces", "cells", "nodes", "elements")
                    ),
                }
            )
        return {"count": len(names), "items": rows, "truncated": len(names) > self.limit}

    def _summarize_typed_repo(self, repo):
        rows = []
        names = _sorted_keys(repo)
        for name in names[: self.limit]:
            item = repo[name]
            entry = {"name": name, "type": _cls_tag(item)}
            for attr, key in (("suppressed", "suppressed"), ("createStepName", "create_step")):
                val = _safe_get(item, attr)
                if val is not None:
                    entry[key] = str(val) if key == "create_step" else bool(val)
            rows.append(entry)
        return {"count": len(names), "items": rows, "truncated": len(names) > self.limit}

    def _tally_element_types(self, part):
        elems = _safe_get(part, "elements", ())
        total = _safe_count(elems)
        cap = max(10000, self.limit * 1000)
        counts = {}
        scanned = 0
        err = ""
        try:
            for el in elems:
                if scanned >= cap:
                    break
                code = str(_safe_get(el, "type", "")) or "UNKNOWN"
                counts[code] = counts.get(code, 0) + 1
                scanned += 1
        except Exception as exc:
            err = str(exc)
        out = {
            "total_elements": total,
            "scanned_elements": scanned,
            "items": [{"type": k, "count": counts[k]} for k in sorted(counts)],
            "truncated": scanned < total,
        }
        if err:
            out["error"] = err
        return out

    def _mesh_controls_and_stats(self, part):
        cells = _safe_get(part, "cells", ())
        faces = _safe_get(part, "faces", ())
        if _safe_count(cells):
            kind, regs = "CELL", cells
        elif _safe_count(faces):
            kind, regs = "FACE", faces
        else:
            return (
                {"status": "EMPTY", "region_kind": "NONE", "region_count": 0},
                {"status": "EMPTY", "region_kind": "NONE", "region_count": 0},
            )

        ctrl_fn = _safe_get(part, "getMeshControl")
        ctrl_rep = {"status": "UNAVAILABLE"}
        if callable(ctrl_fn):
            try:
                from abaqusConstants import ALGORITHM, ELEM_SHAPE, MIN_TRANSITION, TECHNIQUE

                spec = (
                    ("elem_shape", ELEM_SHAPE),
                    ("technique", TECHNIQUE),
                    ("algorithm", ALGORITHM),
                    ("min_transition", MIN_TRANSITION),
                )
                combos = {}
                errs = []
                n_checked = 0
                for idx, r in enumerate(regs):
                    if n_checked >= self.limit:
                        break
                    try:
                        tup = tuple(str(ctrl_fn(region=r, attribute=a)) for _, a in spec)
                        combos[tup] = combos.get(tup, 0) + 1
                    except Exception as exc:
                        errs.append({"region_index": idx, "error": str(exc)})
                    n_checked += 1
                items = [
                    dict([(spec[i][0], k[i]) for i in range(len(spec))] + [("region_count", combos[k])])
                    for k in sorted(combos)
                ]
                ctrl_rep = {
                    "status": "OK" if not errs else "PARTIAL",
                    "region_kind": kind,
                    "region_count": _safe_count(regs),
                    "inspected_regions": n_checked,
                    "items": items,
                    "truncated": n_checked < _safe_count(regs),
                }
                if errs:
                    ctrl_rep["errors"] = errs[: self.limit]
            except Exception as exc:
                ctrl_rep = {"status": "UNAVAILABLE", "error": str(exc)}

        stats_fn = _safe_get(part, "getMeshStats")
        stats_rep = {"status": "UNAVAILABLE"}
        if callable(stats_fn):
            try:
                st = stats_fn(regions=regs)
                stats_rep = {
                    "status": "OK",
                    "region_kind": kind,
                    "region_count": _safe_count(regs),
                    "num_nodes": _safe_get(st, "numNodes"),
                    "num_elems": _safe_get(st, "numElems"),
                    "num_hex_elems": _safe_get(st, "numHexElems"),
                    "num_wedge_elems": _safe_get(st, "numWedgeElems"),
                    "num_tet_elems": _safe_get(st, "numTetElems"),
                    "num_quad_elems": _safe_get(st, "numQuadElems"),
                    "num_tri_elems": _safe_get(st, "numTriElems"),
                    "num_line_elems": _safe_get(st, "numLineElems"),
                    "num_point_elems": _safe_get(st, "numPointElems"),
                    "num_meshed_regions": _safe_get(st, "numMeshedRegions"),
                }
            except Exception as exc:
                stats_rep = {"status": "ERROR", "region_kind": kind, "error": str(exc)}
        return ctrl_rep, stats_rep

    def probe_model(self, mdb, model_name):
        names = _sorted_keys(_safe_get(mdb, "models", {}))
        out = {"available_models": names, "selected_model": None}
        if not model_name:
            out["status"] = "LISTED"
            return out
        if model_name not in names:
            out.update({"status": "NOT_FOUND", "error": "model not found: %s" % model_name})
            return out

        mdl = mdb.models[model_name]
        repo_keys = (
            "materials", "sections", "steps", "boundaryConditions", "loads",
            "interactions", "interactionProperties", "constraints",
            "fieldOutputRequests", "historyOutputRequests", "amplitudes",
        )
        repos = dict((k, self._summarize_typed_repo(_safe_get(mdl, k, {}))) for k in repo_keys)

        part_names = _sorted_keys(_safe_get(mdl, "parts", {}))
        parts = {}
        for pname in part_names[: self.limit]:
            p = mdl.parts[pname]
            ctrl_rep, stats_rep = self._mesh_controls_and_stats(p)
            sa = [
                {
                    "section_name": str(_safe_get(a, "sectionName", "")),
                    "region_name": str(_safe_get(_safe_get(a, "region"), "name", "")),
                }
                for a in list(_safe_get(p, "sectionAssignments", ()) or ())[: self.limit]
            ]
            parts[pname] = {
                "type": _cls_tag(p),
                "dimensionality": str(_safe_get(p, "dimensionality", "")),
                "body_type": str(_safe_get(p, "type", "")),
                "counts": self._entity_counts(p),
                "sets": self._summarize_regions(_safe_get(p, "sets", {})),
                "surfaces": self._summarize_regions(_safe_get(p, "surfaces", {})),
                "section_assignments": sa,
                "mesh": {
                    "mesh_stats": stats_rep,
                    "element_types": self._tally_element_types(p),
                    "mesh_controls": ctrl_rep,
                },
            }

        asm = _safe_get(mdl, "rootAssembly")
        inst_names = _sorted_keys(_safe_get(asm, "instances", {}))
        insts = {}
        for iname in inst_names[: self.limit]:
            ins = asm.instances[iname]
            insts[iname] = {
                "type": _cls_tag(ins),
                "part_name": str(_safe_get(ins, "partName", "")),
                "dependent": str(_safe_get(ins, "dependent", "")),
                "counts": self._entity_counts(ins),
                "sets": self._summarize_regions(_safe_get(ins, "sets", {})),
                "surfaces": self._summarize_regions(_safe_get(ins, "surfaces", {})),
            }

        out.update({
            "status": "OK",
            "selected_model": model_name,
            "repositories": repos,
            "parts": {"count": len(part_names), "items": parts, "truncated": len(part_names) > self.limit},
            "root_assembly": {
                "instances": {"count": len(inst_names), "items": insts, "truncated": len(inst_names) > self.limit},
                "sets": self._summarize_regions(_safe_get(asm, "sets", {})),
                "surfaces": self._summarize_regions(_safe_get(asm, "surfaces", {})),
            },
        })
        return out

    def _read_tail(self, filepath):
        if not os.path.isfile(filepath):
            return {"exists": False, "path": filepath}
        try:
            size = os.path.getsize(filepath)
            with open(filepath, "rb") as fh:
                if size > 65536:
                    fh.seek(size - 65536)
                raw = fh.read()
            decoded = ""
            for enc in ("utf-8", "gbk", "latin-1"):
                try:
                    decoded = raw.decode(enc)
                    break
                except Exception:
                    continue
            lines = (decoded or raw.decode("utf-8", "replace")).splitlines()
            return {"exists": True, "path": filepath, "size_bytes": size, "tail": lines[-self.log_limit :]}
        except Exception as exc:
            return {"exists": True, "path": filepath, "error": str(exc)}

    def probe_job(self, mdb, job_name, workspace_dir):
        names = _sorted_keys(_safe_get(mdb, "jobs", {}))
        out = {"available_jobs": names, "selected_job": None}
        if not job_name:
            out["status"] = "LISTED"
            return out
        if job_name not in names:
            out.update({"status": "NOT_FOUND", "error": "job not found: %s" % job_name})
            return out

        job = mdb.jobs[job_name]
        wdir = os.path.abspath(workspace_dir or os.getcwd())
        diag_files = dict((ext, self._read_tail(os.path.join(wdir, "%s.%s" % (job_name, ext)))) for ext in ("sta", "msg", "dat", "log"))
        try:
            raw_msgs = list(job.messages)[-self.log_limit :]
        except Exception:
            raw_msgs = []
        msgs = [
            {"type": str(_safe_get(m, "type", "")), "text": str(_safe_get(m, "data", _safe_get(m, "message", m)))}
            for m in raw_msgs
        ]
        out.update({
            "status": "OK",
            "selected_job": job_name,
            "job_status": str(_safe_get(job, "status", "UNKNOWN")),
            "model": str(_safe_get(job, "model", "")),
            "type": _cls_tag(job),
            "num_cpus": _safe_get(job, "numCpus"),
            "memory": _safe_get(job, "memory"),
            "memory_units": str(_safe_get(job, "memoryUnits", "")),
            "messages": msgs,
            "diagnostic_files": diag_files,
        })
        return out

    def probe_odb(self, odb_path, open_odb_fn):
        abs_path = os.path.abspath(odb_path)
        if not os.path.isfile(abs_path):
            return {"status": "NOT_FOUND", "path": abs_path, "error": "ODB file absent"}
        odb = open_odb_fn(path=abs_path, readOnly=True)
        try:
            step_names = _sorted_keys(_safe_get(odb, "steps", {}))
            step_items = []
            for sname in step_names[: self.limit]:
                step = odb.steps[sname]
                frames = list(_safe_get(step, "frames", ()) or ())
                samples = []
                if frames:
                    for f_idx, fr in ((0, frames[0]),) + (((len(frames) - 1, frames[-1]),) if len(frames) > 1 else ()):
                        samples.append({
                            "index": f_idx,
                            "frame_id": _safe_get(fr, "frameId"),
                            "increment_number": _safe_get(fr, "incrementNumber"),
                            "frame_value": _safe_get(fr, "frameValue"),
                            "mode": _safe_get(fr, "mode"),
                            "frequency": _safe_get(fr, "frequency"),
                            "description": str(_safe_get(fr, "description", "")),
                        })
                fcat = {}
                for fi, fr in enumerate(frames):
                    fos = _safe_get(fr, "fieldOutputs", {})
                    for fname in _sorted_keys(fos):
                        fld = fos[fname]
                        rec = fcat.setdefault(fname, {"frame_count": 0, "first_frame": fi, "last_frame": fi, "types": set(), "component_labels": set(), "valid_invariants": set(), "positions": set()})
                        rec["frame_count"] += 1
                        rec["last_frame"] = fi
                        rec["types"].add(str(_safe_get(fld, "type", "")))
                        for lb in list(_safe_get(fld, "componentLabels", ()) or ()):
                            rec["component_labels"].add(str(lb))
                        for inv in list(_safe_get(fld, "validInvariants", ()) or ()):
                            rec["valid_invariants"].add(str(inv))
                        for loc in list(_safe_get(fld, "locations", ()) or ()):
                            rec["positions"].add(str(_safe_get(loc, "position", "")))
                fields_list = [
                    {
                        "name": fn,
                        "frame_count": fcat[fn]["frame_count"],
                        "first_frame": fcat[fn]["first_frame"],
                        "last_frame": fcat[fn]["last_frame"],
                        "types": sorted(fcat[fn]["types"]),
                        "component_labels": sorted(fcat[fn]["component_labels"]),
                        "valid_invariants": sorted(fcat[fn]["valid_invariants"]),
                        "positions": sorted(fcat[fn]["positions"]),
                    }
                    for fn in sorted(fcat)[: self.limit]
                ]
                h_repo = _safe_get(step, "historyRegions", {})
                h_names = _sorted_keys(h_repo)
                h_list = [
                    {"name": hn, "history_outputs": self._cap(_sorted_keys(_safe_get(h_repo[hn], "historyOutputs", {})))}
                    for hn in h_names[: self.limit]
                ]
                step_items.append({
                    "name": sname,
                    "procedure": str(_safe_get(step, "procedure", "")),
                    "domain": str(_safe_get(step, "domain", "")),
                    "time_period": _safe_get(step, "timePeriod"),
                    "frame_count": len(frames),
                    "frame_samples": samples,
                    "field_outputs": {"count": len(fcat), "items": fields_list, "truncated": len(fcat) > self.limit},
                    "history_regions": {"count": len(h_names), "items": h_list, "truncated": len(h_names) > self.limit},
                })

            diag = _safe_get(odb, "diagnosticData")
            diag_map = {}
            for dk in ("jobStatus", "analysisErrors", "analysisWarnings", "numberOfAnalysisErrors", "numberOfAnalysisWarnings"):
                dv = _safe_get(diag, dk)
                if dv is not None:
                    diag_map[dk] = str(dv)

            asm = odb.rootAssembly
            inst_repo = _safe_get(asm, "instances", {})
            inst_names = _sorted_keys(inst_repo)
            inst_map = dict((inm, {"node_count": _safe_count(_safe_get(inst_repo[inm], "nodes")), "element_count": _safe_count(_safe_get(inst_repo[inm], "elements"))}) for inm in inst_names[: self.limit])
            return {
                "status": "OK",
                "path": abs_path,
                "name": str(_safe_get(odb, "name", "")),
                "analysis_title": str(_safe_get(odb, "analysisTitle", "")),
                "description": str(_safe_get(odb, "description", "")),
                "diagnostic_data": diag_map,
                "root_assembly": {
                    "instances": {"count": len(inst_names), "items": inst_map, "truncated": len(inst_names) > self.limit},
                    "node_sets": self._cap(_sorted_keys(_safe_get(asm, "nodeSets", {}))),
                    "element_sets": self._cap(_sorted_keys(_safe_get(asm, "elementSets", {}))),
                    "surfaces": self._cap(_sorted_keys(_safe_get(asm, "surfaces", {}))),
                },
                "steps": {"count": len(step_names), "items": step_items, "truncated": len(step_names) > self.limit},
            }
        finally:
            odb.close()


def inspect_abaqus(request):
    from abaqus import mdb

    probe = CaeReadOnlyProbe(request.get("max_items", 200), request.get("max_log_lines", 40))
    rep = {
        "read_only": True,
        "model": probe.probe_model(mdb, request.get("model")),
        "job": probe.probe_job(mdb, request.get("job"), request.get("workspace_dir")),
        "odb": {"status": "NOT_REQUESTED"},
    }
    if request.get("odb_path"):
        from odbAccess import openOdb

        rep["odb"] = probe.probe_odb(request["odb_path"], openOdb)
    rep["status"] = "PARTIAL" if "NOT_FOUND" in (rep["model"]["status"], rep["job"]["status"], rep["odb"]["status"]) else "OK"
    return rep


if "inspection_request" in globals():
    result = inspect_abaqus(globals()["inspection_request"])
