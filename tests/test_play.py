"""The step-by-step player, on the one game that may be shared."""

import json
import os

import numpy as np
import pytest

from rewind_tree import play as player
from rewind_tree.env import ROM

needs_core = pytest.mark.skipif(
    not (player.ROOT / "cores/mgba/mgba_libretro.dll").exists(),
    reason="the mGBA core is not downloaded",
)


def test_moves_are_parsed():
    assert player.parse("a b+up:32 .60") == [
        ("hold", ("a",), player.TAP),
        ("hold", (), player.GAP),
        ("hold", ("b", "up"), 32),
        ("hold", (), 60),
    ]
    assert player.parse("left#3") == [("hold", ("left",), 44), ("hold", (), 20)]
    assert player.parse("touch:128,96 !") == [("touch", 128, 96), ("picture",)]


@pytest.mark.parametrize("word", ["jump", "a:", "up#0", "a#2", "touch:1", "A"])
def test_unreadable_moves_are_rejected(word):
    with pytest.raises(ValueError):
        player.parse(word)


def test_states_survive_storage_as_changes(tmp_path):
    random = np.random.default_rng(0)
    state, saved = random.integers(0, 256, 5000, np.uint8), []
    for number in range(25):
        state = state.copy()
        state[random.integers(0, 5000, 20)] += 1
        saved.append(state.tobytes())
        player.write_state(tmp_path, number, number - 1, saved[-1])
    # A branch grown from the middle of a run of changes.
    player.write_state(tmp_path, 25, 7, saved[3])
    saved.append(saved[3])
    assert [player.read_state(tmp_path, n) for n in range(26)] == saved
    assert len(list(tmp_path.glob("*.state"))) == 3
    assert len(list(tmp_path.glob("*.delta"))) == 23


@needs_core
def test_rewinding_repeats_exactly_and_branches(tmp_path):
    player.play(tmp_path, ".700", None, ROM)
    first = player.play(tmp_path, "start .200 !", None, None)
    again = player.play(tmp_path, "start .200 !", 0, None)
    other = player.play(tmp_path, "select .200", 0, None)
    assert [first["parent"], again["parent"], other["parent"]] == [0, 0, 0]
    assert player.read_state(tmp_path, 1) == player.read_state(tmp_path, 2)
    assert player.read_state(tmp_path, 1) != player.read_state(tmp_path, 3)
    with pytest.raises(ValueError, match="does not exist"):
        player.play(tmp_path, "a", 9, None)
    log = (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["step"] for line in log] == [0, 1, 2, 3]


def test_a_busy_session_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(player, "ROOT", tmp_path)
    folder = tmp_path / "runs" / "play" / "busy"
    os.makedirs(folder)
    (folder / "lock").touch()
    assert player.main(["busy", "a"]) == 3
    assert "in use" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        player.main(["busy", " "])
