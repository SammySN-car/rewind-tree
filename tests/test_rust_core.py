from __future__ import annotations

import copy
import os
import pickle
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


def public_roms() -> Path:
    folder = os.environ.get("REWIND_GB_TEST_ROMS")
    if not folder:
        pytest.skip("set REWIND_GB_TEST_ROMS to an unzipped game-boy-test-roms release")
    return Path(folder)


def test_a_missing_library_says_how_to_build_it(monkeypatch, tmp_path):
    monkeypatch.setattr(rust_core, "_library", None)
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path / "nothing.dll"))
    with pytest.raises(NotBuilt, match="REWIND_GB_LIB names .*cargo build --release"):
        Machine(ROM)


def test_a_file_that_is_not_the_library_is_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(rust_core, "_library", None)
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path))
    with pytest.raises(NotBuilt, match="REWIND_GB_LIB names .*, which is a folder"):
        Machine(ROM)
    monkeypatch.setenv("REWIND_GB_LIB", str(ROM))
    with pytest.raises(NotBuilt, match="libbet.gb, which cannot be loaded"):
        Machine(ROM)
    monkeypatch.setenv("REWIND_GB_LIB", np.random.mtrand.__file__)
    with pytest.raises(NotBuilt, match="which is another library"):
        Machine(ROM)


def test_an_installed_package_says_where_to_get_the_library(monkeypatch, tmp_path):
    """There `core` would be next to the installed files, where nothing is."""
    monkeypatch.setattr(rust_core, "_library", None)
    monkeypatch.setattr(rust_core, "CORE", tmp_path / "core")
    monkeypatch.delenv("REWIND_GB_LIB", raising=False)
    with pytest.raises(NotBuilt, match="project's source.* set REWIND_GB_LIB to"):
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
    folder = public_roms()
    with Machine(folder / rom) as game:
        game.run(60 * seconds, draw=True)
        with Image.open(folder / expected) as image:
            assert np.array_equal(game.picture(), np.array(image.convert("L")))


@built
@pytest.mark.parametrize(
    ("pattern", "ending", "color", "count", "known_wrong"),
    [
        ("mealybug-tearoom-tests/ppu/*", "_dmg_blob", False, 24, {}),
        ("mealybug-tearoom-tests/ppu/*", "_cgb_c", True, 27, {}),
        ("cgb-acid*/*", "", True, 2, {"cgb-acid-hell": 2}),
    ],
)
def test_reference_pictures_match_except_for_known_pixels(
    pattern, ending, color, count, known_wrong
):
    """Registers changed in mid-line, and the features of a Game Boy Color."""
    pictures = sorted(public_roms().glob(f"{pattern}{ending}.png"))
    assert len(pictures) == count
    wrong = {}
    for path in pictures:
        name = path.stem.removesuffix(ending)
        rom = path.with_name(name + (".gb" if ending else ".gbc"))
        with Machine(rom, color) as game, Image.open(path) as image:
            game.run(60, draw=True)
            different = game.color_picture() != np.array(image.convert("RGB"))
            if pixels := int(different.any(axis=2).sum()):
                wrong[name] = pixels
    assert wrong == known_wrong


@built
def test_libbet_has_colours_on_a_color_only():
    with Machine(ROM) as grey, Machine(ROM, color=True) as game:
        assert (grey.color, game.color) == (False, True)
        assert grey.state_size < 20_000 < game.state_size
        for machine in (grey, game):
            machine.run(600)
            machine.run(3, "start")
            machine.run(300, draw=True)
        assert np.ptp(game.color_picture().astype(int), axis=2).max() > 0
        assert np.ptp(grey.color_picture().astype(int), axis=2).max() == 0
        assert game.picture().shape == grey.picture().shape == (144, 160)
        saved = game.save()
        game.run(60, draw=True)
        after = game.save(), game.color_picture()
        game.load(saved)
        game.run(60, draw=True)
        assert game.save() == after[0]
        assert np.array_equal(game.color_picture(), after[1])
        with pytest.raises(ValueError, match="another game, model"):
            grey.load(saved)


def has_sound() -> bool:
    if not rust_core.library_path().is_file():
        return False
    return hasattr(rust_core._load_library(), "rgb_samples")


@pytest.mark.skipif(not has_sound(), reason="the Rust core is missing or too old")
def test_sound_can_be_fetched_and_changes_nothing():
    with Machine(ROM) as game, Machine(ROM) as silent:
        assert game.samples().shape == (0, 2)
        with pytest.raises(ValueError, match="not supported"):
            game.sound(10)
        game.sound(32_000)
        for machine in (game, silent):
            machine.run(600)
            machine.run(3, "start")
            machine.run(300)
        assert game.save() == silent.save()
        samples = game.samples()
        assert samples.dtype == np.int16
        # A frame takes 70224 of 4194304 clock ticks in a second.
        assert abs(len(samples) - 903 * 70_224 / 4_194_304 * 32_000) < 600
        assert np.abs(samples.astype(int)).max() > 500
        assert len(game.samples()) == 0
        game.sound(0)
        game.run(10)
        assert len(game.samples()) == 0


@built
def test_a_machine_cannot_be_copied():
    """Closing both copies would free the same memory twice."""
    with Machine(ROM) as game:
        for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
            with pytest.raises(TypeError, match="cannot be copied"):
                duplicate(game)
        game.run(1)


@built
def test_numbers_out_of_range_are_refused():
    """The library takes 32 and 16 bits, and `ctypes` would cut off the rest."""
    with Machine(ROM) as game:
        start = game.save()
        for frames in (-1, 2**32):
            with pytest.raises(ValueError, match="cannot run"):
                game.run(frames)
            with pytest.raises(ValueError, match="cannot run"):
                game.run_to(0x150, frames)
        for address in (-1, 0x10000, 0x1C000):
            with pytest.raises(IndexError, match="no memory"):
                game[address]
            with pytest.raises(ValueError, match="no memory"):
                game.run_to(address)
            with pytest.raises(ValueError, match="no memory"):
                game.write(address, b"x")
        game.run(0)
        assert game.save() == start
        assert game[0xFFFF] == game.read(0xFFFF, 1)[0]


@built
def test_random_bytes_are_never_a_state():
    with Machine(ROM) as game:
        good = game.save()
        for seed in range(50):
            noise = random.Random(seed).randbytes(len(good) - 16)
            with pytest.raises(ValueError, match="damaged"):
                game.load(good[:16] + noise)
        assert game.save() == good
