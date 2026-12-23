from __future__ import annotations

import os
import random
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from rewind_tree import rust_core, search
from rewind_tree.env import ACTIONS, ROM
from rewind_tree.rust_core import Machine, NotBuilt, RustLibbetEnv

built = pytest.mark.skipif(
    not rust_core.library_path().is_file(),
    reason="the Rust core is not built: run `cargo build --release` in core/",
)


def test_a_missing_library_says_how_to_build_it(monkeypatch, tmp_path):
    monkeypatch.setattr(rust_core, "_library", None)
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path / "nothing.dll"))
    with pytest.raises(NotBuilt, match="cargo build --release"):
        Machine(ROM)


@built
def test_a_loaded_state_replays_exactly_and_drawing_changes_nothing():
    with Machine(ROM) as game:
        game.run(600)
        game.run(3, "start")
        game.run(200)
        saved = game.save()

        def play(draw: bool) -> bytes:
            game.load(saved)
            rng = random.Random(1)
            for _ in range(40):
                game.run(7, rng.choice(["right", "left", "up", "down"]), draw=draw)
            return game.save()

        assert len(saved) == game.state_size
        assert play(draw=True) == play(draw=False) != saved
        assert len(np.unique(game.picture())) > 1


@built
def test_foreign_states_and_roms_are_refused():
    with pytest.raises(ValueError, match="cannot run this ROM"):
        Machine(b"not a game")
    with Machine(ROM) as game:
        good = game.save()
        for bad in (b"", good[:-1], b"x" + good[1:]):
            with pytest.raises(ValueError, match="another game"):
                game.load(bad)
        assert game.save() == good
    with pytest.raises(ValueError, match="closed"):
        game.run()


@built
@pytest.mark.parametrize(("floor", "seed"), [(2, 0), (3, 3)])
def test_moves_match_pyboy_step_for_step(boot, floor, seed):
    """Same tiles, score, kind of move and number of frames after every move."""
    pyboy, rust = boot(floor, seed, flawless=False), RustLibbetEnv(floor, seed, False)
    assert rust.start_obs == pyboy.start_obs
    rng = random.Random(99)
    for _ in range(80):
        action = rng.randrange(len(ACTIONS))
        assert rust.step(action) == pyboy.step(action)
    rust.close()


@built
def test_a_whole_search_matches_pyboy_and_its_route_wins(monkeypatch):
    expected = search.search("undo", floor=0, seed=1)
    monkeypatch.setattr(search, "LibbetEnv", RustLibbetEnv)
    result = search.search("undo", floor=0, seed=1)
    assert result.won
    assert result.nodes == expected.nodes
    assert search.replay(result)


@built
@pytest.mark.parametrize(
    ("rom", "expected", "seconds"),
    [
        ("dmg-acid2/dmg-acid2.gb", "dmg-acid2/dmg-acid2-dmg.png", 1),
        ("blargg/halt_bug.gb", "blargg/halt_bug-dmg-cgb.png", 3),
        (
            "mooneye-test-suite/manual-only/sprite_priority.gb",
            "mooneye-test-suite/manual-only/sprite_priority-dmg.png",
            1,
        ),
    ],
)
def test_public_test_roms_draw_the_reference_picture(rom, expected, seconds):
    folder = os.environ.get("REWIND_GB_TEST_ROMS")
    if not folder:
        pytest.skip("set REWIND_GB_TEST_ROMS to an unzipped game-boy-test-roms release")
    with Machine(Path(folder) / rom) as game:
        game.run(60 * seconds, draw=True)
        with Image.open(Path(folder) / expected) as image:
            assert np.array_equal(game.picture(), np.array(image.convert("L")))
