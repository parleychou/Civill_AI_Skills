from __future__ import annotations

from draw_beam_runs_from_rebuilt_spans import (
    clamp_point_to_bbox,
    column_support_target,
    intersect_support_point,
    maybe_apply_match_override,
)


def test_column_support_target_clamps_inside_bbox() -> None:
    column = {
        "bbox": [0.0, 0.0, 100.0, 100.0],
        "beam_support_point": {"point": [50.0, 120.0]},
        "center": [50.0, 50.0],
    }
    x, y = column_support_target(column, (80.0, 130.0))
    assert 0.0 <= x <= 100.0
    assert 0.0 <= y <= 100.0


def test_clamp_point_to_bbox_preserves_internal_point() -> None:
    x, y = clamp_point_to_bbox((40.0, 60.0), [0.0, 0.0, 100.0, 100.0])
    assert x == 40.0
    assert y == 60.0


def test_intersect_support_point_prefers_same_or_higher_beam_depth() -> None:
    centerlines = {
        "target": {"start": [10.0, 0.0], "end": [20.0, 0.0], "section": [300, 500]},
        "lower": {"start": [30.0, -50.0], "end": [30.0, 50.0], "section": [250, 450]},
        "higher": {"start": [40.0, -50.0], "end": [40.0, 50.0], "section": [300, 650]},
    }
    hit = intersect_support_point(
        point=(20.0, 0.0),
        other_point=(10.0, 0.0),
        seg_id="target",
        centerlines=centerlines,
        candidate_ids=["lower", "higher"],
        min_support_depth=500.0,
    )
    assert hit == (40.0, 0.0)


def test_intersect_support_point_allows_small_backtrack_to_higher_beam() -> None:
    centerlines = {
        "target": {"start": [0.0, 0.0], "end": [0.0, 100.0], "section": [300, 500]},
        "higher": {"start": [-50.0, 0.0], "end": [50.0, 0.0], "section": [300, 650]},
    }
    hit = intersect_support_point(
        point=(0.0, 100.0),
        other_point=(0.0, 0.0),
        seg_id="target",
        centerlines=centerlines,
        candidate_ids=["higher"],
        min_support_depth=500.0,
    )
    assert hit == (0.0, 0.0)


def test_match_override_uses_historical_draw_points_when_nearby() -> None:
    start, end = maybe_apply_match_override(
        seg_id="B001",
        source_start=(0.0, 0.0),
        source_end=(100.0, 0.0),
        start=(5.0, 0.0),
        end=(95.0, 0.0),
        match_overrides={
            "B001": {
                "draw_start": [10.0, 0.0],
                "draw_end": [90.0, 0.0],
            }
        },
    )
    assert start == (10.0, 0.0)
    assert end == (90.0, 0.0)


def main() -> None:
    test_column_support_target_clamps_inside_bbox()
    test_clamp_point_to_bbox_preserves_internal_point()
    test_intersect_support_point_prefers_same_or_higher_beam_depth()
    test_intersect_support_point_allows_small_backtrack_to_higher_beam()
    test_match_override_uses_historical_draw_points_when_nearby()
    print("ok")


if __name__ == "__main__":
    main()
