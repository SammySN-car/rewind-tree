"""The looping picture in the README and the script that makes it."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from rewind_tree import demo
from rewind_tree.search import search

GAME = (0, 0, *demo.GAME)


@pytest.fixture(scope="module")
def film():
    result = search("undo", demo.FLOOR, demo.SEED, core="auto")
    assert result.won
    return result, list(demo.scenes(result))


def game(image: Image.Image) -> bytes:
    return image.crop(GAME).convert("L").tobytes()


def test_every_fall_is_shown_and_then_runs_backwards(film):
    result, scenes = film
    pictures = [game(image) for image, _ in scenes]
    pauses = [i for i, (_, milliseconds) in enumerate(scenes) if milliseconds == 700]
    assert len(pauses) == result.falls == 5
    for at in pauses:
        assert len(set(pictures[at - 8 : at])) > 3  # something moves
        before, after = pictures[at - 8 : at - 1], pictures[at + 1 : at + 8]
        assert after == before[::-1]


def test_the_published_picture_shows_this_run(film):
    """The words are left out: other versions of Pillow draw them differently."""
    result, scenes = film
    if result.core != "rust":
        pytest.skip("made with the Rust core; PyBoy's screen is a frame behind")
    gif, still = demo.OUT, demo.OUT.with_suffix(".png")
    assert gif.stat().st_size < 1_500_000
    with Image.open(gif) as moving, Image.open(still) as image:
        assert moving.info["loop"] == 0  # for ever
        assert moving.size == image.size == demo.SIZE
        assert game(moving) == game(scenes[0][0])
        assert game(image) == game(scenes[-1][0])
        moving.seek(moving.n_frames - 1)
        assert game(moving) == game(image)


def test_each_move_has_its_own_place_in_the_tree(film):
    places = np.array(demo.positions(film[0].nodes))
    assert len(np.unique(places, axis=0)) == len(places)
    assert (places > 8).all() and (places < np.array(demo.SIZE) - 8).all()
    x, y = places[-1]
    assert film[1][-1][0].getpixel((int(x) + 8, int(y))) == demo.HERE


def test_a_new_picture_does_not_replace_the_published_one(monkeypatch):
    made = []
    monkeypatch.setattr(demo, "make", lambda out, *_: made.append(out))
    demo.main([])
    demo.main(["--out", "other.gif"])
    assert made[0].parts[-2:] == ("runs", "demo.gif")
    assert made[1].name == "other.gif"
