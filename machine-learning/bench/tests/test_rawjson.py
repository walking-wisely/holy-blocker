import json

from nsfwbench.rawjson import to_json


def test_round_trips_with_one_row_per_line():
    data = {"a": "x", "rows": [{"op": 1}, {"op": 2}], "empty": [], "n": [1, 2]}
    text = to_json(data)
    assert json.loads(text) == data
    assert '  {"op": 1},\n  {"op": 2}\n' in text
