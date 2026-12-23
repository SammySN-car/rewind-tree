from __future__ import annotations

import base64
import io
import json
from dataclasses import replace

import pytest
from PIL import Image

from rewind_tree.export import to_dict
from rewind_tree.search import Result, replay, search
from rewind_tree.viewer import write_html


@pytest.fixture(scope="module")
def winner() -> Result:
    """A small run that rewound, then won, with a picture of every move."""
    result = search("archive-progress", floor=1, seed=9, budget=6500, pictures=True)
    assert result.won and result.rewinds
    return result


@pytest.fixture(scope="module")
def tree(winner) -> dict:
    return to_dict(winner)


def test_the_export_survives_json(tree):
    assert json.loads(json.dumps(tree, allow_nan=False)) == tree


def test_nodes_match_the_search(winner, tree):
    assert len(tree["nodes"]) == len(winner.nodes)
    for shown, node in zip(tree["nodes"], winner.nodes, strict=True):
        assert shown["blocked"] + 1 == max(1, len(node.inputs))
        for name in ("parent", "x", "y", "score", "kind", "depth", "spent"):
            assert shown[name] == getattr(node, name)


def test_every_node_points_at_its_own_picture(winner, tree):
    shots = [node["shot"] for node in tree["nodes"]]
    assert set(shots) == set(range(len(tree["pictures"])))
    prefix = "data:image/png;base64,"
    decoded = []
    for picture in tree["pictures"]:
        assert picture.startswith(prefix)
        png = base64.b64decode(picture.removeprefix(prefix), validate=True)
        assert Image.open(io.BytesIO(png)).size == (160, 144)
        decoded.append(png)
    assert [decoded[shot] for shot in shots] == winner.pictures


def test_the_winning_path_is_one_chain_from_the_start(tree):
    nodes = tree["nodes"]
    path = [index for index, node in enumerate(nodes) if node["winning"]]
    assert path[0] == 0
    assert path[-1] == len(nodes) - 1
    assert nodes[path[-1]]["kind"] == "won"
    assert [nodes[index]["parent"] for index in path] == [-1, *path[:-1]]
    assert len(path) < len(nodes)  # the discarded attempts are not on it


def test_a_lost_run_has_no_winning_path(winner):
    assert not any(
        node["winning"] for node in to_dict(replace(winner, won=False))["nodes"]
    )


def test_a_route_found_while_taking_pictures_replays_without_them(winner):
    """Replay draws nothing, so drawing must not have changed the game."""
    assert replay(winner)


def test_a_run_without_pictures_exports_none(winner):
    plain = to_dict(replace(winner, pictures=[]))
    assert plain["pictures"] == []
    assert all(node["shot"] is None for node in plain["nodes"])


def test_the_page_contains_the_exact_data(tree, tmp_path):
    hostile = {**tree, "game": "</script><!-- <b>"}
    page = tmp_path / "tree.html"
    write_html(hostile, page)
    html = page.read_text(encoding="utf-8")
    assert hostile["game"] not in html
    start = html.index('{"game":')
    data, _ = json.JSONDecoder().raw_decode(html[start:])
    assert data == hostile
