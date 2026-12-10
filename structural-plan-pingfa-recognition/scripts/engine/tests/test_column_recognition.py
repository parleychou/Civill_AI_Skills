from column_recognition import infer_column_geometry, nearest_axis, sort_columns_for_numbering


def test_nearest_axis():
    axis = nearest_axis(101.0, [("1", 0.0), ("2", 100.0), ("3", 200.0)])
    assert axis.label == "2"
    assert axis.coord == 100.0
    assert round(axis.offset, 2) == 1.0


def test_infer_column_geometry_rect():
    points = [(0, 0), (600, 0), (600, 800), (0, 800)]
    size, angle = infer_column_geometry(points)
    assert size == (600.0, 800.0)
    assert angle == 0.0


def test_sort_columns_for_numbering():
    data = [
        {"center": (100, 100)},
        {"center": (50, 200)},
        {"center": (150, 200)},
    ]
    got = sort_columns_for_numbering(data)
    assert [item["center"] for item in got] == [(50, 200), (150, 200), (100, 100)]


if __name__ == "__main__":
    test_nearest_axis()
    test_infer_column_geometry_rect()
    test_sort_columns_for_numbering()
    print("ok")
