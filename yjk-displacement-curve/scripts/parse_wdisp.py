"""YJK 层间位移角解析与网页生成脚本。"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime


LIMIT_RATIO = 300
LIMIT_VALUE = 1.0 / LIMIT_RATIO

CASE_NAME_MAP = {
    "5": "+X 风荷载",
    "6": "-X 风荷载",
    "7": "+Y 风荷载",
    "8": "-Y 风荷载",
    "16": "X+ 偶然偏心地震",
    "17": "X- 偶然偏心地震",
    "18": "Y+ 偶然偏心地震",
    "19": "Y- 偶然偏心地震",
    "20": "X 方向地震作用",
    "21": "X 双向地震",
    "22": "Y 方向地震作用",
    "23": "Y 双向地震",
    "24": "风荷载 30度",
    "25": "风荷载 120度",
    "26": "风荷载 60度",
    "27": "风荷载 150度",
    "28": "竖向地震 174.9",
    "29": "竖向地震 264.9",
}


def case_sort_value(case_id: str) -> tuple[int, str]:
    return (int(case_id), "") if case_id.isdigit() else (9999, case_id)


def infer_model_name(file_path: str) -> str:
    design_result_dir = os.path.dirname(file_path)
    project_dir = os.path.dirname(design_result_dir)
    return os.path.basename(project_dir)


def find_wdisp_files(search_path: str) -> list[str]:
    if os.path.isfile(search_path):
        return [search_path]

    pattern = os.path.join(search_path, "**", "设计结果", "wdisp.out")
    files = sorted(glob.glob(pattern, recursive=True))
    if not files:
        raise FileNotFoundError(f"在 {search_path} 中未找到 设计结果/wdisp.out")
    return files


def read_text(file_path: str) -> str:
    with open(file_path, "rb") as file:
        return file.read().decode("gb18030", errors="replace")


def parse_case_header(line: str) -> tuple[str | None, str | None]:
    if "===" not in line:
        return None, None

    match = re.search(r"(\d+)", line)
    if not match:
        return None, None

    case_id = match.group(1)
    case_name = CASE_NAME_MAP.get(case_id, f"工况{case_id}")
    return case_id, case_name


def find_story_height(parts: list[str]) -> int | None:
    for token in reversed(parts):
        try:
            value = int(token)
        except ValueError:
            continue

        if 3000 <= value <= 15000:
            return value
    return None


def parse_ratio(line: str) -> int | None:
    match = re.search(r"1/\s*(\d+)", line)
    if not match:
        return None

    ratio = int(match.group(1))
    if ratio <= 0:
        return None
    return ratio


def parse_wdisp_records(file_path: str) -> list[dict]:
    text = read_text(file_path)
    lines = text.splitlines()
    model_name = infer_model_name(file_path)

    records: list[dict] = []
    current_case_id = ""
    current_case_name = ""
    current_case_key = ""

    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        case_id, case_name = parse_case_header(stripped)
        if case_id and case_name:
            current_case_id = case_id
            current_case_name = case_name
            current_case_key = f"{case_id}|{case_name}"
            continue

        parts = stripped.split()
        if len(parts) < 6 or not current_case_key or not parts[0].isdigit() or not parts[1].isdigit():
            continue

        floor = int(parts[0])
        tower = int(parts[1])
        story_height = find_story_height(parts)
        if story_height is None or not (0 < floor <= 100) or not (0 < tower <= 10):
            continue

        if index + 1 >= len(lines):
            continue

        ratio = parse_ratio(lines[index + 1])
        if ratio is None:
            continue

        records.append(
            {
                "caseKey": current_case_key,
                "caseId": current_case_id,
                "caseName": current_case_name,
                "model": model_name,
                "floor": floor,
                "tower": tower,
                "h": story_height,
                "ratio": ratio,
                "value": 1.0 / ratio,
            }
        )

    return records


def aggregate_records(records: list[dict]) -> dict:
    if not records:
        raise ValueError("未解析到任何层间位移角数据")

    projects_in_order: list[str] = []
    grouped_by_floor: dict[tuple[str, str, int], dict] = {}

    for record in records:
        if record["model"] not in projects_in_order:
            projects_in_order.append(record["model"])

        key = (record["caseKey"], record["model"], record["floor"])
        existing = grouped_by_floor.get(key)
        if existing is None or record["value"] > existing["value"]:
            grouped_by_floor[key] = record

    case_map: dict[str, dict] = {}
    series_points: dict[tuple[str, str], list[dict]] = defaultdict(list)
    max_floor = 0

    for record in grouped_by_floor.values():
        case_key = record["caseKey"]
        case_map[case_key] = {
            "key": case_key,
            "id": record["caseId"],
            "name": record["caseName"],
        }
        series_points[(case_key, record["model"])] .append(
            {
                "x": record["value"],
                "y": record["floor"],
                "ratio": record["ratio"],
                "tower": record["tower"],
                "h": record["h"],
            }
        )
        max_floor = max(max_floor, record["floor"])

    sorted_cases = sorted(case_map.values(), key=lambda item: case_sort_value(item["id"]))
    case_name_lookup = {case["key"]: case["name"] for case in sorted_cases}
    case_id_lookup = {case["key"]: case["id"] for case in sorted_cases}

    series = []
    for case in sorted_cases:
        case_key = case["key"]
        for model in projects_in_order:
            points = series_points.get((case_key, model))
            if not points:
                continue

            ordered_points = sorted(points, key=lambda point: point["y"])
            peak_point = max(ordered_points, key=lambda point: point["x"])
            series.append(
                {
                    "seriesKey": f"{case_key}|||{model}",
                    "caseKey": case_key,
                    "caseId": case_id_lookup[case_key],
                    "caseName": case_name_lookup[case_key],
                    "model": model,
                    "maxValue": peak_point["x"],
                    "maxFloor": peak_point["y"],
                    "points": ordered_points,
                }
            )

    mode = "compare" if len(projects_in_order) > 1 else "single"
    project_label = " vs ".join(projects_in_order) if mode == "compare" else projects_in_order[0]

    return {
        "metadata": {
            "mode": mode,
            "projectNames": projects_in_order,
            "projectLabel": project_label,
            "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "caseCount": len(sorted_cases),
            "maxFloor": max_floor,
            "limitRatio": LIMIT_RATIO,
            "limitValue": LIMIT_VALUE,
        },
        "cases": sorted_cases,
        "series": series,
    }


def load_template() -> str:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    template_path = os.path.join(script_dir, "..", "references", "html_template.html")
    with open(template_path, "r", encoding="utf-8") as file:
        return file.read()


def render_html(payload: dict) -> str:
    template = load_template()
    embedded_json = json.dumps(payload, ensure_ascii=False)
    return template.replace("__DATA_PLACEHOLDER__", embedded_json)


def write_outputs(payload: dict, output_dir: str) -> tuple[str, str]:
    os.makedirs(output_dir, exist_ok=True)

    json_path = os.path.join(output_dir, "displacement_data.json")
    html_path = os.path.join(output_dir, "index.html")

    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    with open(html_path, "w", encoding="utf-8") as file:
        file.write(render_html(payload))

    return json_path, html_path


def build_payload(search_path: str) -> dict:
    files = find_wdisp_files(search_path)
    all_records: list[dict] = []
    for file_path in files:
        all_records.extend(parse_wdisp_records(file_path))
    return aggregate_records(all_records)


def resolve_output_dir(search_path: str) -> str:
    if os.path.isfile(search_path):
        return os.path.join(os.path.dirname(os.path.dirname(search_path)), "web")
    return os.path.join(search_path, "web")


def main() -> int:
    search_path = sys.argv[1] if len(sys.argv) > 1 else "."
    payload = build_payload(search_path)
    output_dir = resolve_output_dir(search_path)
    json_path, html_path = write_outputs(payload, output_dir)

    print(f"输出模式: {payload['metadata']['mode']}")
    print(f"项目: {payload['metadata']['projectLabel']}")
    print(f"工况数量: {payload['metadata']['caseCount']}")
    print(f"系列数量: {len(payload['series'])}")
    print(f"JSON: {json_path}")
    print(f"HTML: {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())