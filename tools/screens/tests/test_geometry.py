from holy_screens.geometry import area, intersect, subtract, union_area


def test_intersect_of_disjoint_rects_is_none():
    assert intersect((0, 0, 10, 10), (10, 0, 5, 5)) is None


def test_intersect():
    assert intersect((0, 0, 10, 10), (5, 5, 10, 10)) == (5, 5, 5, 5)


def test_subtract_hole_leaves_disjoint_pieces_covering_the_rest():
    pieces = subtract((0, 0, 10, 10), [(2, 2, 4, 4)])
    assert sum(area(p) for p in pieces) == 84
    assert union_area(pieces) == 84


def test_subtract_full_cover_leaves_nothing():
    assert subtract((2, 2, 4, 4), [(0, 0, 10, 10)]) == []


def test_union_area_counts_overlap_once():
    assert union_area([(0, 0, 10, 10), (5, 0, 10, 10)]) == 150
    assert union_area([]) == 0
