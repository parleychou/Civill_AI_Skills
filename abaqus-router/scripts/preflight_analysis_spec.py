# -*- coding: utf-8 -*-
"""Table-driven semantic preflight validator for Abaqus analysis specifications."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from normalize_analysis_spec import normalize_analysis_spec


_RIGID_TYPES: Set[str] = {"analyticalrigid", "discreterigid", "rigid", "rigidbody"}
_THERMAL_KW: Tuple[str, ...] = ("temperature", "heat", "film", "radiation", "thermal")
_MAT_ALIASES: Dict[str, Set[str]] = {
    "density": {"density", "rho"},
    "elasticity": {"elastic", "elasticity", "youngsmodulus"},
    "conductivity": {"conductivity", "thermalconductivity"},
    "specific_heat": {"specificheat", "heatcapacity"},
    "expansion": {"expansion", "thermalexpansion", "cte"},
    "plasticity": {"plastic", "plasticity", "plastictable"},
}


def _slug(val: Any) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(val or "").casefold())


def _walk_nested_keys(obj: Any) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield _slug(k)
            yield from _walk_nested_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_nested_keys(item)


def _lookup_nested(obj: Any, alias_set: Set[str]) -> Any:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _slug(k) in alias_set:
                return v
            hit = _lookup_nested(v, alias_set)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for item in obj:
            hit = _lookup_nested(item, alias_set)
            if hit is not None:
                return hit
    return None


def _has_prop(materials: Sequence[Dict[str, Any]], prop_key: str) -> bool:
    aliases = _MAT_ALIASES[prop_key]
    return any(
        _slug(m.get("kind")) in aliases or bool(aliases & set(_walk_nested_keys(m.get("properties", {}))))
        for m in materials
    )


def _step_param(step: Optional[Dict[str, Any]], param_name: str) -> Any:
    if not step:
        return None
    return _lookup_nested(step.get("parameters", {}), {_slug(param_name)})


def _as_bool_flag(val: Any) -> Optional[bool]:
    if val is True or _slug(val) in {"true", "on", "yes", "1", "enabled"}:
        return True
    if val is False or _slug(val) in {"false", "off", "no", "0", "disabled"}:
        return False
    return None


def _extract_names(entries: Any) -> Set[str]:
    out: Set[str] = set()
    if isinstance(entries, list):
        for e in entries:
            if isinstance(e, str) and e.strip():
                out.add(e.strip())
            elif isinstance(e, dict):
                cand = e.get("name") or e.get("id") or e.get("region")
                if isinstance(cand, str) and cand.strip():
                    out.add(cand.strip())
    return out


@dataclass(frozen=True)
class ProfileRule:
    step_check_id: str
    accepted_steps: Set[str]
    expected_step_name: str
    mesh_library: str = "STANDARD"
    thermal_mesh: bool = False
    coupled_mesh: bool = False
    required_props: Tuple[str, ...] = ()
    mat_check_id: str = ""
    check_contact: bool = True


_PROFILE_TABLE: Dict[str, ProfileRule] = {
    "static": ProfileRule(
        step_check_id="static.step",
        accepted_steps={"static", "staticstep", "staticgeneral"},
        expected_step_name="StaticStep",
    ),
    "modal": ProfileRule(
        step_check_id="modal.step",
        accepted_steps={"frequencystep", "frequency", "modal"},
        expected_step_name="FrequencyStep",
        required_props=("elasticity", "density"),
        mat_check_id="modal.material_properties",
        check_contact=False,
    ),
    "dynamic_implicit": ProfileRule(
        step_check_id="implicit_dynamic.step",
        accepted_steps={"implicitdynamicsstep", "dynamicimplicit", "dynamicstep", "implicitdynamic"},
        expected_step_name="ImplicitDynamicsStep",
        required_props=("density",),
        mat_check_id="implicit_dynamic.density",
    ),
    "dynamic_explicit": ProfileRule(
        step_check_id="explicit.step",
        accepted_steps={"explicitdynamicsstep", "dynamicexplicit", "dynamicexplicitstep", "explicit"},
        expected_step_name="ExplicitDynamicsStep",
        mesh_library="EXPLICIT",
        required_props=("density",),
        mat_check_id="explicit.density",
    ),
    "heat_transfer_steady": ProfileRule(
        step_check_id="heat.step",
        accepted_steps={"heattransferstep", "heattransfer", "steadyheattransfer", "transientheattransfer"},
        expected_step_name="HeatTransferStep",
        thermal_mesh=True,
        required_props=("conductivity",),
        mat_check_id="heat.material_properties",
        check_contact=False,
    ),
    "heat_transfer_transient": ProfileRule(
        step_check_id="heat.step",
        accepted_steps={"heattransferstep", "heattransfer", "steadyheattransfer", "transientheattransfer"},
        expected_step_name="HeatTransferStep",
        thermal_mesh=True,
        required_props=("conductivity", "density", "specific_heat"),
        mat_check_id="heat.material_properties",
        check_contact=False,
    ),
    "coupled_temp_displacement": ProfileRule(
        step_check_id="coupled.step",
        accepted_steps={"coupledtempdisplacementstep", "coupledtemperaturedisplacement", "coupledtempdisplacement"},
        expected_step_name="CoupledTempDisplacementStep",
        coupled_mesh=True,
    ),
}


class SpecPreflightAuditor:
    """Executes cross-reference, physics-profile, and contact readiness gates."""

    def __init__(self, spec: Dict[str, Any]) -> None:
        self.spec = spec
        self.findings: List[Dict[str, Any]] = []
        self.materials: List[Dict[str, Any]] = spec.get("materials", [])
        self.deformable_ids: Set[str] = {
            g["id"] for g in spec.get("geometry", []) if _slug(g.get("kind")) not in _RIGID_TYPES
        }
        self.out_vars: Set[str] = {
            str(v).upper() for o in spec.get("outputs", []) for v in o.get("variables", [])
        }

    def record(self, check_id: str, status: str, message: str, *ev: Any) -> None:
        self.findings.append(
            {
                "id": check_id,
                "status": status,
                "message": message,
                "evidence": [str(item) for item in ev if item is not None],
            }
        )

    def audit_cross_references(self) -> None:
        geom_ids = {g["id"] for g in self.spec.get("geometry", [])}
        step_ids = {s["id"] for s in self.spec.get("steps", [])} | {"Initial"}
        declared_regions = {
            reg for g in self.spec.get("geometry", []) for reg in _extract_names(g.get("regions", []))
        }

        orphan_mesh = [m["id"] for m in self.spec.get("mesh", []) if m.get("geometry") not in geom_ids]
        self.record(
            "references.mesh_geometry",
            "FAIL" if orphan_mesh else "PASS",
            "each mesh block must target a declared geometry entity",
            orphan_mesh or sorted(geom_ids),
        )

        bad_steps: List[str] = []
        for sec in ("boundary_conditions", "loads"):
            for entry in self.spec.get(sec, []):
                if entry.get("step") not in step_ids:
                    bad_steps.append(f"{sec}.{entry.get('id')}->{entry.get('step')}")
        for entry in self.spec.get("outputs", []):
            if entry.get("step") and entry.get("step") not in step_ids:
                bad_steps.append(f"outputs.{entry.get('id')}->{entry.get('step')}")
        self.record(
            "references.step",
            "FAIL" if bad_steps else "PASS",
            "all step references in BCs, loads, and outputs must resolve",
            bad_steps or sorted(step_ids),
        )

        global_aliases = {"model", "wholemodel", "assembly", "all"}
        reg_refs = [
            f"{sec}.{entry.get('id')}->{entry['region']}"
            for sec in ("boundary_conditions", "loads", "outputs")
            for entry in self.spec.get(sec, [])
            if isinstance(entry.get("region"), str) and _slug(entry["region"]) not in global_aliases
        ]
        if reg_refs and not declared_regions:
            self.record("references.region_catalog", "WARN", "geometry.regions empty; region references unverified", reg_refs)
        else:
            missing_regs = [r for r in reg_refs if r.rsplit("->", 1)[1] not in declared_regions]
            self.record(
                "references.region_catalog",
                "FAIL" if missing_regs else "PASS",
                "BC/load/output regions must exist on declared geometry",
                missing_regs or sorted(declared_regions),
            )

    def audit_material_assignments(self) -> None:
        if not self.deformable_ids:
            self.record("materials.deformable_assignment", "PASS", "rigid-only geometry; sections not required")
            return
        if not self.materials:
            self.record("materials.deformable_assignment", "FAIL", "deformable bodies require declared materials", sorted(self.deformable_ids))
            return
        assigned = [m["id"] for m in self.materials if m.get("assignments")]
        self.record(
            "materials.deformable_assignment",
            "PASS" if assigned else "FAIL",
            "materials must document target section/geometry assignments",
            assigned or [m["id"] for m in self.materials],
        )

    def audit_mesh(self, rule: ProfileRule) -> None:
        rel = [m for m in self.spec.get("mesh", []) if m.get("geometry") in self.deformable_ids]
        missing = sorted(self.deformable_ids - {m.get("geometry") for m in rel})
        wrong_lib = [f"{m.get('id')}={m.get('element_library')}" for m in rel if m.get("element_library") != rule.mesh_library]
        no_types = [m.get("id") for m in rel if not m.get("element_types")]
        errs = [*missing, *wrong_lib, *no_types]
        self.record(
            "mesh.coverage_and_library",
            "FAIL" if errs else "PASS",
            f"deformable bodies require {rule.mesh_library} elements",
            errs or [m.get("id") for m in rel],
        )
        codes = [_slug(et).upper() for m in rel for et in m.get("element_types", [])]
        if rule.thermal_mesh:
            bad = [c for c in codes if not c.startswith(("DC", "DS"))]
            self.record("mesh.thermal_family", "FAIL" if bad else "PASS", "heat transfer needs DC*/DS* elements", bad or codes)
        if rule.coupled_mesh:
            bad = [c for c in codes if c.startswith(("DC", "DS")) or "T" not in c]
            self.record("mesh.coupled_family", "FAIL" if bad else "PASS", "coupled analysis needs *T elements (e.g. C3D8T)", bad or codes)

    def _require_props(self, prop_names: Sequence[str], cid: str) -> None:
        missing = [p for p in prop_names if not _has_prop(self.materials, p)]
        self.record(cid, "FAIL" if missing else "PASS", "required constitutive parameters must be defined", missing or list(prop_names))

    def _audit_gravity_and_plasticity(self) -> None:
        grav = [ld["id"] for ld in self.spec.get("loads", []) if "gravity" in _slug(ld.get("kind"))]
        if grav:
            self.record("loads.gravity_density", "PASS" if _has_prop(self.materials, "density") else "FAIL", "gravity load requires material density", grav)
        for m in self.materials:
            if _slug(m.get("kind")) not in _MAT_ALIASES["plasticity"] and not _has_prop([m], "plasticity"):
                continue
            tbl = _lookup_nested(m.get("properties", {}), {"plastic", "plastictable", "table"})
            while isinstance(tbl, dict) and "table" in tbl:
                tbl = tbl["table"]
            e0 = tbl[0][1] if isinstance(tbl, list) and tbl and isinstance(tbl[0], (list, tuple)) and len(tbl[0]) >= 2 else None
            if isinstance(e0, (int, float)):
                self.record(f"materials.{m['id']}.plastic_origin", "PASS" if abs(float(e0)) <= 1e-12 else "FAIL", "plasticity curve must start at zero plastic strain", e0)
            else:
                self.record(f"materials.{m['id']}.plastic_origin", "WARN", "unable to verify initial zero plastic strain", m.get("properties"))

    def audit_contacts(self, step: Optional[Dict[str, Any]]) -> None:
        contacts = [c for c in self.spec.get("connections", []) if "contact" in _slug(c.get("kind"))]
        if not contacts:
            return
        for c in contacts:
            pfx = f"contact.{c['id']}"
            props = c.get("properties") or {}
            self.record(f"{pfx}.property", "PASS" if isinstance(c.get("properties"), dict) and props else "FAIL", "contact interaction properties missing", props)
            form = _lookup_nested(props, {"formulation", "type"})
            is_gen = any(any(t == _slug(v) or t in _slug(v) for t in ("general", "generalcontact")) for v in (c.get("kind"), form))
            is_pair = any(any(t == _slug(v) or t in _slug(v) for t in ("pair", "contactpair", "surfacetosurface")) for v in (c.get("kind"), form))
            if not is_gen and not is_pair:
                self.record(f"{pfx}.formulation", "FAIL", "contact must select general or surface-to-surface formulation", c.get("kind"), form)
            elif is_pair:
                roles = {_slug(r.get("role")): r.get("name") or r.get("region") for r in c.get("regions", []) if isinstance(r, dict)}
                role_ok = ({"main", "secondary"} <= set(roles)) or ({"master", "slave"} <= set(roles))
                names = {n for n in roles.values() if isinstance(n, str) and n}
                self.record(f"{pfx}.pair_regions", "PASS" if role_ok and len(names) >= 2 else "FAIL", "contact pair needs distinct main/secondary surfaces", c.get("regions"))
            else:
                self.record(f"{pfx}.formulation", "PASS", "general contact declared", c.get("kind"))

            clr = _lookup_nested(props, {"initialclearance", "initialgap", "overclosure", "clearancecheck"})
            self.record(f"{pfx}.initial_clearance", "PASS" if clr is not None else "WARN", "document initial clearance/overclosure inspection plan", clr)

            slide = _lookup_nested(props, {"sliding", "slidingformulation"})
            if _slug(slide) in {"finite", "finitesliding"}:
                nl = _step_param(step, "nlgeom")
                flag = _as_bool_flag(nl)
                if flag is False:
                    self.record(f"{pfx}.finite_sliding_nlgeom", "WARN", "finite sliding with nlgeom=OFF needs small-motion rationale", nl)
                elif flag is None:
                    self.record(f"{pfx}.finite_sliding_nlgeom", "WARN", "finite sliding lacks explicit nlgeom parameter", nl)
                else:
                    self.record(f"{pfx}.finite_sliding_nlgeom", "PASS", "finite sliding nlgeom decision explicit", nl)

        c_outs = self.out_vars & {"CSTRESS", "CDISP", "COPEN", "CSLIP"}
        self.record("contact.outputs", "PASS" if c_outs else "WARN", "request CSTRESS/CDISP/COPEN/CSLIP for contact diagnostics", sorted(c_outs))

    def _has_thermal_action(self) -> bool:
        return any(
            any(kw in _slug(it.get("kind")) for kw in _THERMAL_KW)
            for grp in ("boundary_conditions", "loads")
            for it in self.spec.get(grp, [])
        )

    def _verify_time_period(self, step: Optional[Dict[str, Any]], cid: str, msg: str) -> None:
        tp = _step_param(step, "timePeriod")
        ok = isinstance(tp, (int, float)) and not isinstance(tp, bool) and tp > 0
        self.record(cid, "PASS" if ok else "FAIL", msg, tp)

    def run_profile(self, atype: str) -> List[str]:
        self.audit_cross_references()
        rule = _PROFILE_TABLE.get(atype)
        if not rule:
            self.record("analysis.profile", "UNSUPPORTED", "no semantic rule registered", atype)
            return [atype]

        step = next((s for s in self.spec.get("steps", []) if _slug(s.get("kind")) in rule.accepted_steps), None)
        if step:
            self.record(rule.step_check_id, "PASS", f"step conforms to {rule.expected_step_name}", step.get("id"), step.get("kind"))
        else:
            self.record(rule.step_check_id, "FAIL", f"missing step of kind {rule.expected_step_name}", [s.get("kind") for s in self.spec.get("steps", [])])

        self.audit_material_assignments()
        self.audit_mesh(rule)
        if rule.required_props and self.deformable_ids:
            self._require_props(rule.required_props, rule.mat_check_id)

        bcs = self.spec.get("boundary_conditions", [])
        loads = self.spec.get("loads", [])

        if atype == "static":
            if self.deformable_ids:
                mech = _has_prop(self.materials, "elasticity") or any(
                    _slug(m.get("kind")) in {"hyperelastic", "userdefined", "usermaterial", "elasticisotropic"} for m in self.materials
                )
                self.record("static.constitutive_law", "PASS" if mech else "FAIL", "deformable static model requires mechanical constitutive law", [m.get("kind") for m in self.materials])
            irelief = _as_bool_flag(_step_param(step, "inertiaRelief")) is True
            self.record("static.rigid_body_control", "PASS" if (bcs or irelief or not self.deformable_ids) else "FAIL", "restrain rigid-body modes or enable inertiaRelief", [b.get("id") for b in bcs], f"inertia_relief={irelief}")
            driven = any(any(isinstance(v, (int, float)) and v != 0 for v in b.get("components", {}).values()) for b in bcs)
            self.record("static.excitation", "PASS" if (loads or driven) else "WARN", "no external load or nonzero prescribed displacement declared", [l.get("id") for l in loads])
            self._audit_gravity_and_plasticity()

        elif atype == "modal":
            bmode = _slug(_step_param(step, "boundary_mode"))
            if bmode in {"freefree", "free"}:
                st, msg = ("PASS" if not bcs else "FAIL"), "free-free modes require zero support BCs"
            elif bmode in {"constrained", "fixed", "supported"}:
                st, msg = ("PASS" if bcs else "FAIL"), "constrained modes require declared BCs"
            elif bcs:
                st, msg = "WARN", "explicitly tag boundary_mode='constrained'"
            else:
                st, msg = "FAIL", "unconstrained modal step must specify boundary_mode='free_free'"
            self.record("modal.boundary_intent", st, msg, bmode, [b.get("id") for b in bcs])
            self.record("modal.loads", "WARN" if loads else "PASS", "static loads do not drive eigenextraction" if loads else "no superfluous modal load", [l.get("id") for l in loads] if loads else None)
            self.record("modal.outputs", "PASS" if "U" in self.out_vars else "WARN", "request U for mode-shape verification", sorted(self.out_vars))

        elif atype in ("dynamic_implicit", "dynamic_explicit"):
            pfx = "explicit" if atype == "dynamic_explicit" else "implicit_dynamic"
            self._verify_time_period(step, f"{pfx}.time_period", "dynamic step requires positive timePeriod")
            self.record(f"{pfx}.excitation", "PASS" if (loads or any(b.get("components") for b in bcs)) else "FAIL", "dynamic simulation needs load or driven BC", [l.get("id") for l in loads])
            self._audit_gravity_and_plasticity()
            if atype == "dynamic_explicit":
                miss = sorted({"ALLKE", "ALLIE", "ETOTAL"} - self.out_vars)
                self.record("explicit.energy_outputs", "PASS" if not miss else "WARN", "explicit step should request ALLKE, ALLIE, ETOTAL", miss or ["ALLKE", "ALLIE", "ETOTAL"])
                ms = _step_param(step, "massScaling")
                if ms not in (None, False, "", []):
                    gates = {_slug(c.get("metric")) for c in self.spec.get("acceptance_criteria", [])}
                    self.record("explicit.mass_scaling", "PASS" if (gates & {"addedmass", "massincrease", "massscaling"}) else "WARN", "mass scaling needs added-mass criterion", ms)

        elif atype in ("heat_transfer_steady", "heat_transfer_transient"):
            self.record("heat.thermal_condition", "PASS" if self._has_thermal_action() else "FAIL", "heat transfer needs temperature/flux/convection/radiation condition")
            has_nt = bool(self.out_vars & {"NT", "NT11", "TEMP"})
            self.record("heat.outputs", "PASS" if has_nt else "FAIL", "request nodal temperature NT/NT11", sorted(self.out_vars))
            if atype == "heat_transfer_transient":
                self._verify_time_period(step, "heat.time_period", "transient thermal step needs positive timePeriod")

        elif atype == "coupled_temp_displacement":
            resp = _slug(_step_param(step, "response"))
            req = ["elasticity", "conductivity", "expansion"] + ([] if resp in {"steadystate", "steady"} else ["density", "specific_heat"])
            if self.deformable_ids:
                self._require_props(req, "coupled.material_properties")
            self.record("coupled.thermal_condition", "PASS" if self._has_thermal_action() else "FAIL", "coupled analysis needs thermal BC or source")
            mech_bcs = [b["id"] for b in bcs if not any(w in _slug(b.get("kind")) for w in _THERMAL_KW)]
            self.record("coupled.mechanical_constraint", "PASS" if mech_bcs else "FAIL", "coupled analysis needs structural rigid-body support", mech_bcs)
            miss_out = sorted({"U"} - self.out_vars)
            if not (self.out_vars & {"NT", "NT11"}):
                miss_out.append("NT")
            self.record("coupled.outputs", "PASS" if not miss_out else "FAIL", "request both U and NT/NT11 outputs", miss_out or sorted(self.out_vars))

        if rule.check_contact:
            self.audit_contacts(step)

        profiles = [atype]
        if any("contact" in _slug(c.get("kind")) for c in self.spec.get("connections", [])):
            profiles.append("contact")
        return profiles

    def compile_report(self, profiles: List[str], norm_warnings: List[Dict[str, str]]) -> Dict[str, Any]:
        for w in norm_warnings:
            self.record("contract.normalization", "WARN", w["message"], w["path"])
        counts = {s: sum(f["status"] == s for f in self.findings) for s in ("PASS", "WARN", "FAIL", "UNSUPPORTED")}
        overall = "FAIL" if counts["FAIL"] else ("UNSUPPORTED" if counts["UNSUPPORTED"] else ("WARN" if counts["WARN"] else "PASS"))
        return {"status": overall, "profiles": profiles, "summary": counts, "checks": self.findings, "analysis_spec": self.spec}


def semantic_preflight(raw: Any) -> Dict[str, Any]:
    norm = normalize_analysis_spec(raw)
    if norm["status"] == "FAIL":
        unsup = any(e["code"] == "UNSUPPORTED_ANALYSIS_TYPE" for e in norm["errors"])
        return {
            "status": "UNSUPPORTED" if unsup else "FAIL",
            "profiles": [],
            "summary": {
                "PASS": 0,
                "WARN": len(norm["warnings"]),
                "FAIL": 0 if unsup else len(norm["errors"]),
                "UNSUPPORTED": len(norm["errors"]) if unsup else 0,
            },
            "checks": [
                {
                    "id": "contract.structure",
                    "status": "UNSUPPORTED" if unsup else "FAIL",
                    "message": "Schema validation failed prior to semantic checks",
                    "evidence": [f"{e['code']} {e['path']}: {e['message']}" for e in norm["errors"]],
                }
            ],
            "analysis_spec": norm["analysis_spec"],
        }

    spec = norm["analysis_spec"]
    auditor = SpecPreflightAuditor(spec)
    profiles = auditor.run_profile(spec["analysis_type"])
    return auditor.compile_report(profiles, norm["warnings"])
