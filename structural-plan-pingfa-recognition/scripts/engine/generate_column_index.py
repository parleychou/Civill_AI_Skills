from __future__ import annotations

import json
import sys

from pingfa_config import load_config, out_path


def point_in_bbox(pt: tuple[float, float], bbox: list[float], tol: float = 1e-3) -> bool:
    return bbox[0] - tol <= pt[0] <= bbox[2] + tol and bbox[1] - tol <= pt[1] <= bbox[3] + tol


def build_column_index(data: dict) -> dict:
    columns = []
    for col in data.get("columns", []):
        bbox = col["bbox"]
        x_axis = col.get("x_axis")
        y_axis = col.get("y_axis")
        if x_axis and y_axis:
            axis_pt = (float(x_axis["coord"]), float(y_axis["coord"]))
            axis_inside = point_in_bbox(axis_pt, bbox)
        else:
            axis_pt = tuple(col["center"])
            axis_inside = False

        preferred_pt = list(axis_pt) if axis_inside else list(col["center"])
        preferred_source = "axis_intersection" if axis_inside else "column_center"

        columns.append(
            {
                "id": col["id"],
                "mark": col.get("mark"),
                "grid": col.get("grid", ""),
                "size": col["size"],
                "angle_deg": col["angle_deg"],
                "center": col["center"],
                "bbox": bbox,
                "x_axis": x_axis,
                "y_axis": y_axis,
                "axis_intersection": {
                    "point": [round(axis_pt[0], 2), round(axis_pt[1], 2)],
                    "inside_column": axis_inside,
                },
                "beam_support_point": {
                    "source": preferred_source,
                    "point": [round(preferred_pt[0], 2), round(preferred_pt[1], 2)],
                    "fallback": col["center"],
                },
            }
        )

    return {
        "document": data.get("document", ""),
        "column_count": len(columns),
        "support_rule": "Prefer axis intersection when it falls inside column section; otherwise fall back to column center.",
        "columns": columns,
    }


def write_markdown(index_data: dict, out_md) -> None:
    lines = [
        "# Column Index For Beam Recognition",
        "",
        f"- Document: `{index_data['document']}`",
        f"- Column count: `{index_data['column_count']}`",
        f"- Support rule: {index_data['support_rule']}",
        "",
        "| ID | Mark | Grid | Size | Center | Axis Intersection | Inside | Preferred Support Point | Source |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for col in index_data["columns"]:
        lines.append(
            f"| {col['id']} | {col.get('mark') or '-'} | {col['grid']} | {col['size'][0]}x{col['size'][1]} | "
            f"{col['center'][0]}, {col['center'][1]} | "
            f"{col['axis_intersection']['point'][0]}, {col['axis_intersection']['point'][1]} | "
            f"{'yes' if col['axis_intersection']['inside_column'] else 'no'} | "
            f"{col['beam_support_point']['point'][0]}, {col['beam_support_point']['point'][1]} | "
            f"{col['beam_support_point']['source']} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    col_json = out_path(cfg, "column_recognition_result.json")
    out_json = out_path(cfg, "column_index_for_beams.json")
    out_md = out_path(cfg, "column_index_for_beams.md")

    data = json.loads(col_json.read_text(encoding="utf-8"))
    index_data = build_column_index(data)
    out_json.write_text(json.dumps(index_data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(index_data, out_md)
    print("column_count:", index_data["column_count"])
    print("json:", out_json)
    print("md:", out_md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
