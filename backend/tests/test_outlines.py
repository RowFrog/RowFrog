import json
import os

from rowfrog import outlines


def test_load_keeps_the_parsed_outline_but_hands_out_fresh_lists(tmp_path):
    square = {"type": "Polygon", "coordinates": [[[11.0, 47.0], [11.1, 47.0], [11.1, 47.1], [11.0, 47.0]]]}
    path = tmp_path / "pond.geojson"
    path.write_text(json.dumps(square))
    first = outlines.load("pond", tmp_path)
    first[0].append((0.0, 0.0))  # a caller changing its copy
    second = outlines.load("pond", tmp_path)
    assert second == [[(11.0, 47.0), (11.1, 47.0), (11.1, 47.1)]]
    # A changed file is read again.
    square["coordinates"][0][1] = [11.2, 47.0]
    path.write_text(json.dumps(square))
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000))
    assert outlines.load("pond", tmp_path)[0][1] == (11.2, 47.0)
    assert outlines.load("missing", tmp_path) is None
