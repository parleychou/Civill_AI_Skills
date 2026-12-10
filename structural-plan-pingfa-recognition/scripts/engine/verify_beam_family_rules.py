from __future__ import annotations

import json
import re
import sys
from collections import defaultdict

from pingfa_config import load_config, out_path


def parse_label(label: str) -> tuple[str, str]:
    if "-a" in label:
        mark, suffix = label.rsplit("-a", 1)
        return mark, f"a{suffix}"
    if "-b" in label:
        mark, suffix = label.rsplit("-b", 1)
        return mark, f"b{suffix}"
    if "-" in label:
        mark, suffix = label.rsplit("-", 1)
        return mark, suffix
    return label, ""


def parse_span_text(span_text: str) -> tuple[int | None, str]:
    if not span_text:
        return None, ""
    m = re.match(r"(\d+)([ab]?)", span_text.strip(), re.IGNORECASE)
    return (int(m.group(1)), m.group(2).lower()) if m else (None, "")


def expected_run_count(span_num: int, span_flag: str) -> int:
    if span_flag == "a":
        return span_num + 1
    if span_flag == "b":
        return span_num + 2
    return span_num


def main(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    span_json = out_path(cfg, "beam_span_rule_rebuild_result.json")
    out_json = out_path(cfg, "beam_family_verification.json")
    data = json.loads(span_json.read_text(encoding="utf-8"))

    families: dict[str, list[dict]] = defaultdict(list)
    for run in data.get("runs", []):
        mark = run.get("mark") or ""
        if mark:
            families[mark].append(run)

    results = []
    for mark, fam_runs in sorted(families.items()):
        span_text = next((r.get("span_text", "") for r in fam_runs if r.get("span_text")), "")
        span_num, span_flag = parse_span_text(span_text)
        if span_num is None:
            continue
        labels = [g.get("label", "") for r in fam_runs for g in r.get("span_groups", [])]
        mark_labels = [lbl for lbl in labels if parse_label(lbl)[0] == mark]
        unique_suffixes = sorted({parse_label(lbl)[1] for lbl in mark_labels if parse_label(lbl)[1]})
        numeric = sorted({int(suf) for _, suf in map(parse_label, mark_labels) if suf.isdigit()})
        cantilevers = sorted({suf for _, suf in map(parse_label, mark_labels) if suf.startswith(("a", "b"))})

        issues = []
        if numeric and numeric != list(range(1, len(numeric) + 1)):
            issues.append(f"numeric_labels_nonconsecutive:{numeric}")
        if span_flag == "a" and "a1" not in cantilevers:
            issues.append("missing_a1")
        if span_flag == "b":
            if "a1" not in cantilevers:
                issues.append("missing_a1")
            if "b1" not in cantilevers and "a2" not in cantilevers:
                issues.append("missing_b1")
        expected = expected_run_count(span_num, span_flag)
        if len(unique_suffixes) < expected:
            issues.append(f"label_count_short:{len(unique_suffixes)}/{expected}")

        results.append(
            {
                "mark": mark,
                "span_text": span_text,
                "expected_span_groups": expected,
                "actual_unique_suffixes": unique_suffixes,
                "issues": issues,
            }
        )

    payload = {
        "document": data.get("document", ""),
        "total_segment_count": data.get("total_segment_count", 0),
        "formal_segment_count": data.get("formal_segment_count", 0),
        "family_count": len(results),
        "problem_count": sum(1 for r in results if r["issues"]),
        "families": results,
        "problems": [r for r in results if r["issues"]],
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("total_segment_count", "formal_segment_count", "family_count", "problem_count")}, ensure_ascii=False, indent=2))
    print("json:", out_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
