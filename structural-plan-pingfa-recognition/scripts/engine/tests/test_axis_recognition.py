from axis_recognition import alpha_label, build_axes, cluster_sorted


def test_cluster_sorted_merges_close_values():
    got = cluster_sorted([100, 101, 150, 300, 301], tol=5)
    assert len(got) == 3
    assert abs(got[0] - 100.5) < 1e-6
    assert got[1] == 150
    assert abs(got[2] - 300.5) < 1e-6


def test_alpha_label():
    assert alpha_label(0) == "A"
    assert alpha_label(3) == "D"
    assert alpha_label(25) == "Z"
    assert alpha_label(26) == "AA"


def test_build_axes_numbers_by_coordinate_order():
    raw_lines = [
        ((0, 0), (0, 100)),
        ((100, 0), (100, 100)),
        ((200, 0), (200, 100)),
        ((0, 0), (200, 0)),
        ((0, 100), (200, 100)),
        ((0, 200), (200, 200)),
    ]
    vertical, horizontal = build_axes(raw_lines, tol=1)
    assert [a.label for a in vertical] == ["1", "2", "3"]
    assert [a.label for a in horizontal] == ["A", "B", "C"]
    assert [round(a.coord) for a in vertical] == [0, 100, 200]
    assert [round(a.coord) for a in horizontal] == [0, 100, 200]


if __name__ == "__main__":
    test_cluster_sorted_merges_close_values()
    test_alpha_label()
    test_build_axes_numbers_by_coordinate_order()
    print("ok")
