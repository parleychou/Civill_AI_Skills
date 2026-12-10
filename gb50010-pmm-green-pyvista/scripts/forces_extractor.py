"""
Multi-source member internal force extractor:
  1. y-gama-mcp (MCP tool JSON payload parser + HTTP/Stdio JSON-RPC client)
  2. Live SAP2000 OAPI (COM)
  3. Live ETABS OAPI (COM, Frame & Pier)
  4. Exported CSV / JSON files (generic, yjk, ygama_mcp, etabs, sap2000)
"""
from __future__ import annotations

import csv
import json
import os
import shlex
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np


@dataclass
class MemberForce:
    """
    Normalized member internal force state:
      - N_kN  : Axial force (kN), COMPRESSION POSITIVE, TENSION NEGATIVE
      - Mx_kNm: Bending moment about section x-axis (kN·m)
      - My_kNm: Bending moment about section y-axis (kN·m)
    """
    case_id: str
    N_kN: float
    Mx_kNm: float
    My_kNm: float
    member_id: str = ""
    station: str = ""
    source: str = "file"
    raw_meta: Optional[Dict[str, Any]] = None


SOFTWARE_PRESETS: Dict[str, Dict[str, Any]] = {
    "generic": {
        "case_cols": ["case_id", "combo", "combination", "load_case", "name", "组合", "组合号", "工况"],
        "member_cols": ["member_id", "element_id", "element", "frame", "构件号", "柱号", "墙肢号"],
        "station_cols": ["station", "loc", "location", "section", "截面", "截面位置"],
        "n_cols": ["N_kN", "N", "P", "Axial", "axial_force", "轴力"],
        "mx_cols": ["Mx_kNm", "Mx", "M_x", "M3", "moment_x"],
        "my_cols": ["My_kNm", "My", "M_y", "M2", "moment_y"],
        "compression_positive": True,
        "force_scale": 1.0,
        "moment_scale": 1.0,
        "flip_mx": False,
        "flip_my": False,
        "swap_moments": False,
    },
    "ygama_mcp": {
        "case_cols": ["case_id", "combo_id", "combo", "combination", "load_case", "组合号", "工况"],
        "member_cols": ["member_id", "elem_id", "column_id", "wall_id", "构件号", "id"],
        "station_cols": ["station", "section_pos", "position", "floor", "截面", "楼层"],
        "n_cols": ["N_kN", "N", "axial_kN", "axial", "P", "轴力"],
        "mx_cols": ["Mx_kNm", "Mx", "M_x", "moment_x_kNm", "M3"],
        "my_cols": ["My_kNm", "My", "M_y", "moment_y_kNm", "M2"],
        "compression_positive": True,
        "force_scale": 1.0,
        "moment_scale": 1.0,
        "flip_mx": False,
        "flip_my": False,
        "swap_moments": False,
    },
    "yjk": {
        "case_cols": ["组合号", "荷载组合", "工况", "Case", "Combo", "case_id"],
        "member_cols": ["构件号", "柱号", "墙肢号", "ID", "member_id"],
        "station_cols": ["截面", "位置", "层号", "station"],
        "n_cols": ["N", "N(kN)", "轴力", "N_kN"],
        "mx_cols": ["Mx", "Mx(kN.m)", "Mx(kN·m)", "Mx_kNm"],
        "my_cols": ["My", "My(kN.m)", "My(kN·m)", "My_kNm"],
        "compression_positive": True,
        "force_scale": 1.0,
        "moment_scale": 1.0,
        "flip_mx": False,
        "flip_my": False,
        "swap_moments": False,
    },
    "etabs": {
        "case_cols": ["OutputCase", "Combo", "LoadCase", "Case"],
        "member_cols": ["UniqueName", "Frame", "Column", "Pier"],
        "station_cols": ["Station", "Location"],
        "n_cols": ["P", "P_kN", "N"],
        "mx_cols": ["M3", "M3_kNm", "Mx"],
        "my_cols": ["M2", "M2_kNm", "My"],
        "compression_positive": False,
        "force_scale": 1.0,
        "moment_scale": 1.0,
        "flip_mx": False,
        "flip_my": False,
        "swap_moments": False,
    },
    "sap2000": {
        "case_cols": ["OutputCase", "LoadCase", "Case"],
        "member_cols": ["Frame", "UniqueName", "Elem"],
        "station_cols": ["Station", "ElmSta"],
        "n_cols": ["P", "P_kN"],
        "mx_cols": ["M3", "M3_kNm"],
        "my_cols": ["M2", "M2_kNm"],
        "compression_positive": False,
        "force_scale": 1.0,
        "moment_scale": 1.0,
        "flip_mx": False,
        "flip_my": False,
        "swap_moments": False,
    },
}


def _find_key(row: Dict[str, Any], candidates: Sequence[str]) -> Optional[str]:
    lower_map = {str(k).strip().lower(): k for k in row.keys()}
    for cand in candidates:
        c = cand.strip().lower()
        if c in lower_map:
            return lower_map[c]
    return None


def _normalize_rows(
    rows: Sequence[Dict[str, Any]],
    preset: str = "generic",
    compression_positive: Optional[bool] = None,
    force_scale: Optional[float] = None,
    moment_scale: Optional[float] = None,
    flip_mx: Optional[bool] = None,
    flip_my: Optional[bool] = None,
    swap_moments: Optional[bool] = None,
    member_filter: Optional[str] = None,
    default_member_id: str = "",
    source: str = "file",
) -> List[MemberForce]:
    preset_key = preset.strip().lower()
    if preset_key not in SOFTWARE_PRESETS:
        raise ValueError(f"Unknown preset '{preset}'. Available: {list(SOFTWARE_PRESETS)}")
    cfg = dict(SOFTWARE_PRESETS[preset_key])
    if compression_positive is not None:
        cfg["compression_positive"] = bool(compression_positive)
    if force_scale is not None:
        cfg["force_scale"] = float(force_scale)
    if moment_scale is not None:
        cfg["moment_scale"] = float(moment_scale)
    if flip_mx is not None:
        cfg["flip_mx"] = bool(flip_mx)
    if flip_my is not None:
        cfg["flip_my"] = bool(flip_my)
    if swap_moments is not None:
        cfg["swap_moments"] = bool(swap_moments)

    if not rows:
        return []

    n_sign = 1.0 if cfg["compression_positive"] else -1.0
    mx_sign = -1.0 if cfg["flip_mx"] else 1.0
    my_sign = -1.0 if cfg["flip_my"] else 1.0

    results: List[MemberForce] = []
    for idx, row in enumerate(rows, start=1):
        k_case = _find_key(row, cfg["case_cols"])
        k_mem = _find_key(row, cfg["member_cols"])
        k_sta = _find_key(row, cfg["station_cols"])
        k_n = _find_key(row, cfg["n_cols"])
        k_mx = _find_key(row, cfg["mx_cols"])
        k_my = _find_key(row, cfg["my_cols"])

        if k_n is None or k_mx is None or k_my is None:
            raise KeyError(
                f"Missing required force columns in row {idx}. Found keys: {list(row.keys())}"
            )

        mem_val = str(row.get(k_mem, default_member_id)).strip() if k_mem else default_member_id
        if member_filter is not None and mem_val and mem_val != str(member_filter):
            continue

        case_val = str(row.get(k_case, f"LC-{idx}")).strip() if k_case else f"LC-{idx}"
        sta_val = str(row.get(k_sta, "")).strip() if k_sta else ""

        n_val = float(row[k_n]) * n_sign * cfg["force_scale"]
        raw_mx = float(row[k_mx]) * cfg["moment_scale"]
        raw_my = float(row[k_my]) * cfg["moment_scale"]
        if cfg["swap_moments"]:
            raw_mx, raw_my = raw_my, raw_mx
        mx_val = raw_mx * mx_sign
        my_val = raw_my * my_sign

        results.append(
            MemberForce(
                case_id=case_val,
                N_kN=n_val,
                Mx_kNm=mx_val,
                My_kNm=my_val,
                member_id=mem_val,
                station=sta_val,
                source=source,
                raw_meta=dict(row),
            )
        )
    return results


# =============================================================================
# 1. y-gama-mcp Payload Parser & Active MCP Clients (HTTP / Stdio)
# =============================================================================
def parse_ygama_mcp_payload(
    payload: Any,
    compression_positive: Optional[bool] = None,
    swap_moments: bool = False,
    member_filter: Optional[str] = None,
) -> List[MemberForce]:
    """
    Parse member internal forces returned by `y-gama-mcp` tools.
    Handles standard MCP wrappers (`result.content[0].text`), JSON-RPC envelopes,
    or raw dict/list payloads from Y-GAMA / YJK.
    """
    data = payload
    if isinstance(data, str):
        data = json.loads(data)

    # Unwrap JSON-RPC 2.0 envelope
    if isinstance(data, dict) and "result" in data:
        data = data["result"]

    # Unwrap MCP ToolResult content blocks: {"content": [{"type": "text", "text": "..."}]}
    if isinstance(data, dict) and "content" in data and isinstance(data["content"], list):
        for item in data["content"]:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                data = json.loads(item["text"])
                break

    default_member = ""
    sign_hint: Optional[bool] = compression_positive
    force_scale = 1.0
    moment_scale = 1.0

    rows: List[Dict[str, Any]] = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        default_member = str(data.get("member_id", data.get("element_id", "")))
        sign_conv = str(data.get("sign_convention", "")).lower()
        if sign_hint is None and sign_conv:
            if "tension_positive" in sign_conv:
                sign_hint = False
            elif "compression_positive" in sign_conv:
                sign_hint = True

        units = data.get("units", {})
        if isinstance(units, dict):
            f_u = str(units.get("force", "kN")).strip().lower()
            m_u = (
                str(units.get("moment", "kN·m"))
                .strip()
                .lower()
                .replace(" ", "")
                .replace("·", ".")
                .replace("*", ".")
                .replace("-", ".")
            )
            if f_u == "n":
                force_scale = 1e-3
            elif f_u == "mn":
                force_scale = 1e3
            # Check kN/MN prefixes BEFORE bare N so "kn.mm" never matches "n.mm"
            if m_u in ("kn.mm", "knmm"):
                moment_scale = 1e-3
            elif m_u in ("kn.cm", "kncm"):
                moment_scale = 1e-2
            elif m_u in ("kn.m", "knm"):
                moment_scale = 1.0
            elif m_u in ("mn.m", "mnm"):
                moment_scale = 1e3
            elif m_u in ("n.mm", "nmm"):
                moment_scale = 1e-6
            elif m_u in ("n.m", "nm"):
                moment_scale = 1e-3

        for key in ("forces", "combinations", "internal_forces", "records", "data", "items"):
            if key in data and isinstance(data[key], list):
                rows = data[key]
                break
        if not rows and any(k in data for k in ("N", "N_kN", "P", "轴力")):
            rows = [data]

    return _normalize_rows(
        rows=rows,
        preset="ygama_mcp",
        compression_positive=sign_hint,
        force_scale=force_scale,
        moment_scale=moment_scale,
        swap_moments=swap_moments,
        member_filter=member_filter,
        default_member_id=default_member,
        source="y-gama-mcp",
    )


def _parse_mcp_http_response(raw: str) -> Dict[str, Any]:
    if raw.lstrip().startswith("event:") or "\ndata:" in raw or raw.lstrip().startswith("data:"):
        data_lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:") and ln[5:].strip()]
        if not data_lines:
            raise RuntimeError("Empty SSE response from MCP HTTP server.")
        return json.loads(data_lines[-1])
    return json.loads(raw)


def extract_from_ygama_mcp_http(
    endpoint_url: str,
    tool_name: str = "get_member_forces",
    arguments: Optional[Dict[str, Any]] = None,
    timeout_sec: float = 30.0,
    headers: Optional[Dict[str, str]] = None,
    compression_positive: Optional[bool] = None,
    swap_moments: bool = False,
) -> List[MemberForce]:
    """
    Actively invoke a `y-gama-mcp` / Streamable HTTP MCP server via JSON-RPC 2.0.
    Performs an `initialize` handshake (preserving `Mcp-Session-Id` if issued) before `tools/call`.
    """
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if headers:
        req_headers.update(headers)

    def _post(body: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        req = urllib.request.Request(
            endpoint_url,
            data=json.dumps(body).encode("utf-8"),
            headers=req_headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
            raw = resp.read().decode("utf-8").strip()
            return (_parse_mcp_http_response(raw) if raw else None), sid

    # Optional Streamable HTTP initialize handshake (gracefully ignored by stateless endpoints)
    try:
        init_body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "gb50010-pmm-skill", "version": "2.1"},
            },
        }
        _, session_id = _post(init_body)
        if session_id:
            req_headers["Mcp-Session-Id"] = session_id
            try:
                _post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            except Exception:
                pass
    except Exception:
        pass

    rpc_body = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments or {},
        },
    }
    payload, _ = _post(rpc_body)
    if payload is None:
        raise RuntimeError("Empty JSON-RPC response from y-gama-mcp HTTP server.")
    if isinstance(payload, dict) and "error" in payload:
        raise RuntimeError(f"y-gama-mcp returned JSON-RPC error: {payload['error']}")

    return parse_ygama_mcp_payload(
        payload,
        compression_positive=compression_positive,
        swap_moments=swap_moments,
    )


def extract_from_ygama_mcp_stdio(
    server_command: str,
    tool_name: str = "get_member_forces",
    arguments: Optional[Dict[str, Any]] = None,
    timeout_sec: float = 30.0,
    compression_positive: Optional[bool] = None,
    swap_moments: bool = False,
) -> List[MemberForce]:
    """
    Actively invoke a local `y-gama-mcp` MCP server over stdio JSON-RPC 2.0.
    """
    cmd = shlex.split(server_command, posix=(os.name != "nt"))
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "gb50010-pmm-skill", "version": "2.1"},
            },
        }
        inited_notif = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        call_req = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments or {}},
        }
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()

        # Wait briefly for initialize response before sending tools/call
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == 1:
                if "error" in msg:
                    raise RuntimeError(f"y-gama-mcp stdio initialize error: {msg['error']}")
                break

        proc.stdin.write(json.dumps(inited_notif) + "\n")
        proc.stdin.write(json.dumps(call_req) + "\n")
        proc.stdin.flush()
        proc.stdin.close()

        stdout_text, stderr_text = proc.communicate(timeout=timeout_sec)
        for line in stdout_text.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == 2:
                if "error" in msg:
                    raise RuntimeError(f"y-gama-mcp stdio error: {msg['error']}")
                return parse_ygama_mcp_payload(
                    msg,
                    compression_positive=compression_positive,
                    swap_moments=swap_moments,
                )
        raise RuntimeError(f"No matching tool response from y-gama-mcp stdio. stderr={stderr_text[:400]}")
    finally:
        if proc.poll() is None:
            proc.terminate()


# =============================================================================
# 2. Live SAP2000 & ETABS OAPI Connectors (Windows COM)
# =============================================================================
def _attach_csi_model(app_progid: str, helper_progid: str, product_label: str):
    try:
        import comtypes.client  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "Live SAP2000/ETABS OAPI requires `comtypes` on Windows (`pip install comtypes`)."
        ) from exc

    app = None
    last_exc: Optional[Exception] = None
    try:
        app = comtypes.client.GetActiveObject(app_progid)
    except Exception as exc:
        last_exc = exc
        try:
            helper = comtypes.client.CreateObject(helper_progid)
            app = helper.GetObject(app_progid)
        except Exception as exc2:
            last_exc = exc2

    if app is None:
        raise RuntimeError(
            f"Unable to attach to running {product_label} instance (`{app_progid}`). "
            f"Ensure {product_label} is running with an analyzed model on Windows."
        ) from last_exc
    return app.SapModel


def extract_from_sap2000_oapi(
    member_name: str,
    load_combos: Optional[Sequence[str]] = None,
    station_filter: Optional[float] = None,
    swap_moments: bool = False,
    flip_mx: bool = False,
    flip_my: bool = False,
) -> List[MemberForce]:
    """
    Extract FrameForce internal forces directly from a running SAP2000 instance via OAPI.
    Converts SAP2000 tension-positive P to solver compression-positive N = -P (kN),
    and maps M3 -> Mx, M2 -> My (kN·m).
    """
    sap_model = _attach_csi_model(
        "CSI.SAP2000.API.SapObject", "SAP2000v1.Helper", "SAP2000"
    )

    prev_units = sap_model.GetPresentUnits()
    # eUnits.kN_m_C == 6 in SAP2000 OAPI
    sap_model.SetPresentUnits(6)
    try:
        sap_model.Results.Setup.DeselectAllCasesAndCombosForOutput()
        if load_combos:
            for c in load_combos:
                sap_model.Results.Setup.SetComboSelectedForOutput(str(c))
                sap_model.Results.Setup.SetCaseSelectedForOutput(str(c))
        else:
            ret_combos = sap_model.RespCombo.GetNameList()
            combo_names = ret_combos[1] if len(ret_combos) > 1 and ret_combos[1] else []
            for c in combo_names:
                sap_model.Results.Setup.SetComboSelectedForOutput(str(c))

        # ObjectElm = 0 (Object name)
        res = sap_model.Results.FrameForce(str(member_name), 0)
        # Standard OAPI tuple return:
        # [NumberResults, Obj, ObjSta, Elm, ElmSta, LoadCase, StepType, StepNum, P, V2, V3, T, M2, M3, ret]
        num = int(res[0])
        if num <= 0:
            return []
        obj_sta, load_cases, step_types = res[2], res[5], res[6]
        P_arr, M2_arr, M3_arr = res[8], res[12], res[13]

        rows = []
        for i in range(num):
            sta = float(obj_sta[i])
            if station_filter is not None and abs(sta - station_filter) > 1e-3:
                continue
            st_tag = f" ({step_types[i]})" if step_types[i] else ""
            rows.append({
                "OutputCase": f"{load_cases[i]}{st_tag}@{sta:.2f}m",
                "Frame": str(member_name),
                "Station": f"{sta:.3f}m",
                "P": float(P_arr[i]),
                "M3": float(M3_arr[i]),
                "M2": float(M2_arr[i]),
            })
        return _normalize_rows(
            rows=rows,
            preset="sap2000",
            swap_moments=swap_moments,
            flip_mx=flip_mx,
            flip_my=flip_my,
            source="SAP2000_OAPI",
        )
    finally:
        sap_model.SetPresentUnits(prev_units)


def extract_from_etabs_oapi(
    member_name: str,
    element_type: str = "frame",
    story_filter: Optional[str] = None,
    load_combos: Optional[Sequence[str]] = None,
    swap_moments: bool = False,
    flip_mx: bool = False,
    flip_my: bool = False,
) -> List[MemberForce]:
    """
    Extract FrameForce (columns) or PierForce (shear wall piers) directly from a running
    ETABS instance via OAPI. Automatically converts tension-positive P to N = -P (kN).
    """
    sap_model = _attach_csi_model(
        "CSI.ETABS.API.ETABSObject", "ETABSv1.Helper", "ETABS"
    )

    prev_units = sap_model.GetPresentUnits()
    # eUnits.kN_m_C == 6 in ETABS OAPI
    sap_model.SetPresentUnits(6)
    try:
        sap_model.Results.Setup.DeselectAllCasesAndCombosForOutput()
        if load_combos:
            for c in load_combos:
                sap_model.Results.Setup.SetComboSelectedForOutput(str(c))
                sap_model.Results.Setup.SetCaseSelectedForOutput(str(c))
        else:
            ret_combos = sap_model.RespCombo.GetNameList()
            combo_names = ret_combos[1] if len(ret_combos) > 1 and ret_combos[1] else []
            for c in combo_names:
                sap_model.Results.Setup.SetComboSelectedForOutput(str(c))

        rows = []
        if element_type.lower() == "pier":
            # PierForce() returns all piers across all stories
            res = sap_model.Results.PierForce()
            # [NumberResults, StoryName, PierName, LoadCase, Location, P, V2, V3, T, M2, M3, ret]
            num = int(res[0])
            stories, piers, cases, locs = res[1], res[2], res[3], res[4]
            P_arr, M2_arr, M3_arr = res[5], res[9], res[10]
            for i in range(num):
                if str(piers[i]) != str(member_name):
                    continue
                if story_filter is not None and str(stories[i]) != str(story_filter):
                    continue
                rows.append({
                    "OutputCase": f"{cases[i]}@{stories[i]}-{locs[i]}",
                    "Pier": str(piers[i]),
                    "Station": f"{stories[i]}-{locs[i]}",
                    "P": float(P_arr[i]),
                    "M3": float(M3_arr[i]),
                    "M2": float(M2_arr[i]),
                })
        else:
            res = sap_model.Results.FrameForce(str(member_name), 0)
            num = int(res[0])
            obj_sta, load_cases, step_types = res[2], res[5], res[6]
            P_arr, M2_arr, M3_arr = res[8], res[12], res[13]
            for i in range(num):
                sta = float(obj_sta[i])
                st_tag = f" ({step_types[i]})" if step_types[i] else ""
                rows.append({
                    "OutputCase": f"{load_cases[i]}{st_tag}@{sta:.2f}m",
                    "Frame": str(member_name),
                    "Station": f"{sta:.3f}m",
                    "P": float(P_arr[i]),
                    "M3": float(M3_arr[i]),
                    "M2": float(M2_arr[i]),
                })

        return _normalize_rows(
            rows=rows,
            preset="etabs",
            swap_moments=swap_moments,
            flip_mx=flip_mx,
            flip_my=flip_my,
            source=f"ETABS_OAPI({element_type})",
        )
    finally:
        sap_model.SetPresentUnits(prev_units)


# =============================================================================
# 3. File Loader (CSV / JSON)
# =============================================================================
def load_member_forces(
    path: str | Path,
    preset: str = "generic",
    compression_positive: Optional[bool] = None,
    force_scale: Optional[float] = None,
    moment_scale: Optional[float] = None,
    flip_mx: Optional[bool] = None,
    flip_my: Optional[bool] = None,
    swap_moments: Optional[bool] = None,
    member_filter: Optional[str] = None,
) -> List[MemberForce]:
    """Load member internal forces from CSV or JSON file (including y-gama-mcp JSON dumps)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Member force file not found: {p}")

    if p.suffix.lower() == ".json":
        with p.open("r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        if preset.strip().lower() == "ygama_mcp" or (
            isinstance(raw, dict) and ("jsonrpc" in raw or "content" in raw or "result" in raw)
        ):
            return parse_ygama_mcp_payload(
                raw,
                compression_positive=compression_positive,
                swap_moments=bool(swap_moments),
                member_filter=member_filter,
            )
        rows = raw if isinstance(raw, list) else raw.get("forces", raw.get("combinations", []))
    else:
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            rows = [dict(r) for r in csv.DictReader(f)]

    return _normalize_rows(
        rows=rows,
        preset=preset,
        compression_positive=compression_positive,
        force_scale=force_scale,
        moment_scale=moment_scale,
        flip_mx=flip_mx,
        flip_my=flip_my,
        swap_moments=swap_moments,
        member_filter=member_filter,
        source=f"File:{p.name}",
    )


def member_forces_to_arrays(forces: Sequence[MemberForce]) -> np.ndarray:
    if not forces:
        return np.zeros((0, 3), dtype=np.float64)
    return np.array([[f.Mx_kNm, f.My_kNm, f.N_kN] for f in forces], dtype=np.float64)


# =============================================================================
# 4. Live NSMcp (Y-GAMA / YJK) Client & CAD-to-NSMcp Coordinate Matcher
# =============================================================================
class NSMcpLiveClient:
    """Production client for live local/tunneled Y-GAMA / YJK NSMcp Streamable HTTP server.

    Implements the verified NSMcp v5 binding contract:
    - Auto-discovers `%LOCALAPPDATA%\\NSMcp\\session.endpoint.json` and reads the token
      content from `tokenPath` (never passing the path string as `X-NSMCP-Token`).
    - Forwards LongTail tools via `execute_tool`.
    - Enforces mutually exclusive identity contracts:
        * `host-lifecycle` tools (`query_model_elements`, `get_active_project_context`,
          `list_model_sections`): pass `expectedHostProjectPath` + `expectedHostProjectGeneration`
          at `execute_tool` top level.
        * `yjk-native-open` tools (`read_yjk_model`, `read_yjk_live_results`,
          `get_concrete_column_result_summary`, `get_column_axial_compression_summary`):
          pass `expectedOpenProjectRoot` inside nested `arguments`.
    - Transparently loads `LargeResult.Path` cache JSON files when responses exceed 40k chars.
    - Converts YJK live `柱基本荷载组合` axial force `fz` (compression negative) to
      compression-positive `N_kN = -fz`, expanding both Top (`_0`) and Bottom (`_1`) stations.
    """

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        token: Optional[str] = None,
        endpoint_json_path: Optional[str | Path] = None,
        timeout_s: float = 120.0,
    ):
        self.timeout_s = float(timeout_s)
        self._rid = 1

        if endpoint_url and token:
            self.url = endpoint_url.rstrip("/")
            if not self.url.endswith("/mcp"):
                self.url += "/mcp"
            self.token = token.strip()
        else:
            ep_path = Path(
                endpoint_json_path
                or (Path(os.environ.get("LOCALAPPDATA", "")) / "NSMcp" / "session.endpoint.json")
            )
            if not ep_path.exists():
                raise FileNotFoundError(
                    f"NSMcp session endpoint not found: {ep_path}. Ensure Y-GAMA/YJK NSMcp is running "
                    "or pass explicit endpoint_url and token."
                )
            ep = json.loads(ep_path.read_text(encoding="utf-8"))
            self.url = ep["baseUrl"].rstrip("/") + "/mcp"
            tok_path = Path(ep["tokenPath"])
            self.token = tok_path.read_text(encoding="utf-8").strip()

        self.project_root: Optional[str] = None
        self.project_generation: int = 1

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        body = {
            "jsonrpc": "2.0",
            "id": self._rid,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        self._rid += 1
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "X-NSMCP-Token": self.token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        envelope: Optional[Dict[str, Any]] = None
        for line in raw.splitlines():
            if line.startswith("data:"):
                envelope = json.loads(line[5:].strip())
        if envelope is None:
            envelope = json.loads(raw)

        txt = "".join(c.get("text", "") for c in envelope.get("result", {}).get("content", []))
        if not txt.strip():
            return envelope
        obj = json.loads(txt)
        # Automatically load LargeResult cache JSON when NSMcp spills >40k chars to disk
        if isinstance(obj, dict) and "LargeResult" in obj and obj["LargeResult"].get("Path"):
            cache_p = Path(obj["LargeResult"]["Path"])
            if cache_p.exists():
                obj = json.loads(cache_p.read_text(encoding="utf-8"))
        return obj

    def discover_project_identity(self) -> Tuple[str, int]:
        """Probe active project identity (`expectedHostProjectPath`, `expectedHostProjectGeneration`)."""
        import re as _re

        probe = self.call_tool("get_active_project_context", {})
        # If probe rejected due to missing identity, parse authoritative values from Diagnostics
        for diag in probe.get("Diagnostics", []):
            msg = str(diag.get("Message", ""))
            m_path = _re.search(r'expectedHostProjectPath="([^"]+)"', msg)
            m_gen = _re.search(r"expectedHostProjectGeneration=(\d+)", msg)
            if m_path:
                self.project_root = m_path.group(1).replace("\\\\", "\\")
                self.project_generation = int(m_gen.group(1)) if m_gen else 1
                return self.project_root, self.project_generation

        # If succeeded directly, read from Servers.This
        proj_file = probe.get("Servers", {}).get("This", {}).get("ProjectPath", "")
        if proj_file:
            p = Path(proj_file)
            self.project_root = str(p.with_suffix("")) if p.suffix.lower() == ".yjk" else str(p)
            return self.project_root, self.project_generation
        raise RuntimeError(f"Could not determine NSMcp active project identity: {probe}")

    def ensure_session_model(self) -> Dict[str, Any]:
        """Ensure the open YJK project's NSModel is loaded into the NSMcp session."""
        if not self.project_root:
            self.discover_project_identity()
        return self.call_tool(
            "execute_tool",
            {
                "toolName": "read_yjk_model",
                "arguments": {
                    "AllowNativeRefresh": True,
                    "expectedOpenProjectRoot": self.project_root,
                },
            },
        )

    def query_columns(self) -> List[Dict[str, Any]]:
        """Return all `NSColumn` elements (`femId`, `std_floor`, `x`, `y`, `z1`, `z2`) across floors."""
        import re as _re

        if not self.project_root:
            self.discover_project_identity()
        columns: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while True:
            inner: Dict[str, Any] = {"Kind": "column", "MaxItems": 200}
            if cursor:
                inner["Cursor"] = cursor
            res = self.call_tool(
                "execute_tool",
                {
                    "toolName": "query_model_elements",
                    "expectedHostProjectPath": self.project_root,
                    "expectedHostProjectGeneration": self.project_generation,
                    "arguments": inner,
                },
            )
            plog = res.get("PLog", [])
            next_cur = None
            for line in plog:
                if line.startswith("el["):
                    m = _re.search(
                        r"floor=(\S+).*?femId=(\d+).*?curve=\(([-\d.]+),([-\d.]+),([-\d.]+)\)-\(([-\d.]+),([-\d.]+),([-\d.]+)\)",
                        line,
                    )
                    if m:
                        flr, fid, x1, y1, z1, x2, y2, z2 = m.groups()
                        columns.append({
                            "std_floor": flr,
                            "femId": int(fid),
                            "x": float(x1),
                            "y": float(y1),
                            "z1": float(z1),
                            "z2": float(z2),
                        })
                elif line.startswith("nextCursor="):
                    next_cur = line.split("=", 1)[1].strip()
            if not next_cur:
                break
            cursor = next_cur
        return columns

    def read_live_floor_results(
        self,
        floor_id: int,
        result_type: str,
        page_size: int = 500,
    ) -> List[Dict[str, Any]]:
        """Page through `read_yjk_live_results` for a floor and column `ResultType`.

        Verified `result_type` values for columns:
          - `"混凝土柱配筋"` (rebar design areas, ratios, corner bar, axialX/Y, hoopX)
          - `"柱轴压比"` (axialCompressionRatio, axialCompressionLimit, force, combinationId)
          - `"柱基本荷载组合"` (all ULS basic combinations fx/fy/fz/mx/my/mz at Top `_0` & Bottom `_1`)
          - `"柱标准荷载组合"` (all SLS standard combinations)
        """
        if not self.project_root:
            self.discover_project_identity()
        rows: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while True:
            args: Dict[str, Any] = {
                "expectedOpenProjectRoot": self.project_root,
                "Limit": int(page_size),
                "Requests": [{
                    "ElementKind": "column",
                    "ResultType": result_type,
                    "RequestType": "构件",
                    "FloorId": int(floor_id),
                }],
            }
            if cursor:
                args["Cursor"] = cursor
            res = self.call_tool("execute_tool", {"toolName": "read_yjk_live_results", "arguments": args})
            yr = res.get("YjkResult", {})
            batch = yr.get("Items", [])
            for item in batch:
                rows.append(item.get("Values", item))
            cursor = yr.get("NextCursor")
            if not cursor or not batch:
                break
        return rows

    @staticmethod
    def basic_combos_to_member_forces(
        combo_rows: Sequence[Dict[str, Any]],
        floor_no: int,
        femid_filter: Optional[set[int]] = None,
        femid_to_mark: Optional[Dict[int, str]] = None,
    ) -> Tuple[List[MemberForce], List[bool]]:
        """Convert live NSMcp `柱基本荷载组合` rows into `MemberForce` objects (N>0 compression)
        and parallel `is_seismic` flags (for GB 50011 γ_RE=0.80 seismic adjustment).
        """
        forces: List[MemberForce] = []
        is_seismic_flags: List[bool] = []
        for cb in combo_rows:
            fid = int(cb.get("femId", 0))
            if femid_filter is not None and fid not in femid_filter:
                continue
            mark = (femid_to_mark or {}).get(fid, f"C{fid}")
            lc = str(cb.get("loadCase", ""))
            lc_id = lc.split(":", 1)[0] if ":" in lc else lc
            is_seis = "地震" in lc
            for end_idx, end_tag in ((0, "Top"), (1, "Btm")):
                N_kN = -float(cb.get(f"fz_{end_idx}", 0.0))  # YJK fz < 0 is compression -> N > 0
                Mx_kNm = float(cb.get(f"mx_{end_idx}", 0.0))
                My_kNm = float(cb.get(f"my_{end_idx}", 0.0))
                forces.append(
                    MemberForce(
                        case_id=f"F{floor_no}-C{lc_id}-{end_tag} ({lc[:28]})",
                        N_kN=N_kN,
                        Mx_kNm=Mx_kNm,
                        My_kNm=My_kNm,
                        member_id=f"{mark} [FemId={fid}]",
                        station=f"F{floor_no}-{end_tag}",
                        source="NSMcp-Live",
                        raw_meta={"femId": fid, "floor_no": floor_no, "is_seismic": is_seis, "loadCase": lc},
                    )
                )
                is_seismic_flags.append(is_seis)
        return forces, is_seismic_flags


def match_cad_columns_to_nsmcp(
    cad_plan_cols: Sequence[Dict[str, Any]],
    nsmcp_ref_floor_cols: Sequence[Dict[str, Any]],
    nsmcp_all_cols: Sequence[Dict[str, Any]],
    max_tol_mm: float = 500.0,
) -> Dict[int, Dict[str, Any]]:
    """Geometrically match CAD plan columns (`cx`, `cy`, `mark`) to NSMcp column `femId`s
    across all floors using centroid alignment refined by median `(dx, dy)` offset.
    """
    import math as _math

    if not cad_plan_cols or not nsmcp_ref_floor_cols:
        return {}
    dx0 = (sum(c["cx"] for c in cad_plan_cols) / len(cad_plan_cols)) - (
        sum(n["x"] for n in nsmcp_ref_floor_cols) / len(nsmcp_ref_floor_cols)
    )
    dy0 = (sum(c["cy"] for c in cad_plan_cols) / len(cad_plan_cols)) - (
        sum(n["y"] for n in nsmcp_ref_floor_cols) / len(nsmcp_ref_floor_cols)
    )
    dxs, dys = [], []
    for c in cad_plan_cols:
        best = min(nsmcp_ref_floor_cols, key=lambda n: _math.hypot((c["cx"] - dx0) - n["x"], (c["cy"] - dy0) - n["y"]))
        dxs.append(c["cx"] - best["x"])
        dys.append(c["cy"] - best["y"])
    dxs.sort()
    dys.sort()
    dx_med, dy_med = dxs[len(dxs) // 2], dys[len(dys) // 2]

    femid_map: Dict[int, Dict[str, Any]] = {}
    for n in nsmcp_all_cols:
        best_c = min(cad_plan_cols, key=lambda c: _math.hypot((c["cx"] - dx_med) - n["x"], (c["cy"] - dy_med) - n["y"]))
        err = _math.hypot((best_c["cx"] - dx_med) - n["x"], (best_c["cy"] - dy_med) - n["y"])
        if err <= max_tol_mm:
            femid_map[int(n["femId"])] = {
                "mark": best_c["mark"],
                "std_floor": n.get("std_floor", ""),
                "x": round(float(n["x"]), 1),
                "y": round(float(n["y"]), 1),
                "err_mm": round(err, 1),
            }
    return femid_map
