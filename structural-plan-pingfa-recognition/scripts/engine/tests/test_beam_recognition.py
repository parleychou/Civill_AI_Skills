from beam_recognition import BeamCenterline, BeamLine, pair_beam_lines, pair_orthogonal_lines, snap_centerline_to_columns


def test_pair_horizontal_lines():
    raw = [
        BeamLine((0, 200), (1000, 200)),
        BeamLine((0, -200), (1000, -200)),
    ]
    got = pair_orthogonal_lines(raw, width_min=100, width_max=500, tol_len=10)
    assert len(got) == 1
    beam = got[0]
    assert beam.orientation == "horizontal"
    assert beam.start == (0, 0.0)
    assert beam.end == (1000, 0.0)
    assert beam.width == 400


def test_pair_vertical_lines():
    raw = [
        BeamLine((200, 0), (200, 1000)),
        BeamLine((-200, 0), (-200, 1000)),
    ]
    got = pair_orthogonal_lines(raw, width_min=100, width_max=500, tol_len=10)
    assert len(got) == 1
    beam = got[0]
    assert beam.orientation == "vertical"
    assert round(beam.start[0], 6) == 0.0
    assert round(beam.start[1], 6) == 0.0
    assert round(beam.end[0], 6) == 0.0
    assert round(beam.end[1], 6) == 1000.0


def test_snap_centerline_to_columns():
    beam = BeamCenterline((100, 0), (900, 0), 400, "horizontal", 0.0, [0, 1])
    columns = [
        {
            "bbox": [0, -300, 200, 300],
            "beam_support_point": {"point": [100, 0]},
        },
        {
            "bbox": [800, -300, 1000, 300],
            "beam_support_point": {"point": [900, 0]},
        },
    ]
    got = snap_centerline_to_columns(beam, columns)
    assert got.start == (100.0, 0.0)
    assert got.end == (900.0, 0.0)


def test_pair_diagonal_lines():
    raw = [
        BeamLine((0, 0), (1000, 1000)),
        BeamLine((-200, 200), (800, 1200)),
    ]
    got = pair_beam_lines(raw, width_min=100, width_max=400, tol_len=20, tol_angle=2.0)
    assert len(got) == 1
    beam = got[0]
    assert beam.orientation == "angled"
    assert round(beam.angle_deg, 1) == 45.0
    assert round(beam.width, 1) == 282.8
    assert beam.source_indices == [0, 1]


if __name__ == "__main__":
    test_pair_horizontal_lines()
    test_pair_vertical_lines()
    test_snap_centerline_to_columns()
    test_pair_diagonal_lines()
    print("ok")
