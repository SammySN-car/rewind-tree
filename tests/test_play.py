"""The step-by-step player, on the one game that may be shared."""

import json
import os

import numpy as np
import pytest

from rewind_tree import BadInput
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


@pytest.mark.parametrize("left", ["state", "delta"])
def test_what_an_interrupted_step_left_behind_is_replaced(tmp_path, left):
    """Its number is used again. An old full state used to win over new changes."""
    first, wrong, right = bytes(3000), b"\1" * 3000, b"\2" * 3000
    player.write_state(tmp_path, 0, -1, first)
    if left == "delta":
        player.write_state(tmp_path, 1, 0, wrong)
    else:
        player.write_state(tmp_path, 1, -1, wrong)
    assert (tmp_path / f"1.{left}").exists()
    player.write_state(tmp_path, 1, 0, right)
    assert player.read_state(tmp_path, 1) == right
    player.write_state(tmp_path, 1, -1, right)
    assert player.read_state(tmp_path, 1) == right
    assert len(list(tmp_path.glob("1.*"))) == 1


def test_a_file_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    path = tmp_path / "0.state"
    player.write_file(path, b"old")

    def stop(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(player.os, "replace", stop)
        with pytest.raises(KeyboardInterrupt):
            player.write_file(path, b"new")
    assert path.read_bytes() == b"old"
    player.write_file(path, b"newer")
    assert path.read_bytes() == b"newer"
    assert [one.name for one in tmp_path.iterdir()] == ["0.state"]


class Counter:
    """Stands in for a game: its state is the number of frames it has run."""

    def __init__(self, *_):
        self.frames = 0

    def run(self, frames, *_):
        self.frames += frames

    def picture(self):
        self.frames += 1
        return np.zeros((144, 160, 3), np.uint8)

    def save(self):
        return self.frames.to_bytes(4, "little") * 500

    def load(self, state):
        self.frames = int.from_bytes(state[:4], "little")


@pytest.mark.parametrize("at", ["1.delta", "1.png", "log.jsonl"])
def test_a_step_that_was_interrupted_never_happened(tmp_path, monkeypatch, at):
    monkeypatch.setattr(player, "Machine", Counter)
    monkeypatch.setattr(player, "find_core", lambda rom: rom)
    player.play(tmp_path, ".10", None, ROM)
    log = (tmp_path / "log.jsonl").read_bytes()
    write_file = player.write_file

    def stop(path, data):
        if path.name == at:
            raise KeyboardInterrupt
        write_file(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(player, "write_file", stop)
        with pytest.raises(KeyboardInterrupt):
            player.play(tmp_path, ".20", None, None)
    assert (tmp_path / "log.jsonl").read_bytes() == log
    step = player.play(tmp_path, ".30", None, None)
    assert (step["step"], step["parent"]) == (1, 0)
    # 2 to settle, 10 and a picture; then 30 and a picture.
    assert (
        player.read_state(tmp_path, 1)
        == (2 + 10 + 1 + 30 + 1).to_bytes(4, "little") * 500
    )


def test_a_log_from_an_older_version_goes_on(tmp_path, monkeypatch):
    """Those were written with the line ends of Windows."""
    monkeypatch.setattr(player, "Machine", Counter)
    monkeypatch.setattr(player, "find_core", lambda rom: rom)
    player.play(tmp_path, ".10", None, ROM)
    log = tmp_path / "log.jsonl"
    log.write_bytes(log.read_bytes().replace(b"\n", b"\r\n"))
    player.play(tmp_path, ".10", None, None)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["step"] for line in lines] == [0, 1]
    log.write_bytes(log.read_bytes()[:-20])
    with pytest.raises(BadInput, match="damaged"):
        player.play(tmp_path, ".10", None, None)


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


def test_a_game_that_cannot_be_played_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(player, "ROOT", tmp_path)
    game = tmp_path / "game.gba"

    def error(*arguments) -> str:
        assert player.main(["new", *map(str, arguments)]) == 2
        text = capsys.readouterr().err
        assert len(text.splitlines()) == 1
        return text

    assert "needs --rom" in error("a")
    assert "there is no game" in error("a", "--rom", game)
    game.touch()
    assert "mgba_libretro.dll is missing" in error("a", "--rom", game)
    assert ".nds files are supported" in error("a", "--rom", tmp_path / "game.zip")
    assert "cannot read the move" in error("jump5", "--rom", game)
    # None of these began a session.
    folder = tmp_path / "runs" / "play" / "new"
    assert not folder.parent.exists()
    # The game may also have gone after the session was begun.
    folder.mkdir(parents=True)
    step = {"step": 0, "parent": -1, "rom": str(tmp_path / "gone.gba")}
    (folder / "log.jsonl").write_text(json.dumps(step) + "\n", encoding="utf-8")
    assert "there is no game" in error("a")
    assert not (folder / "lock").exists()


def test_a_busy_session_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(player, "ROOT", tmp_path)
    folder = tmp_path / "runs" / "play" / "busy"
    os.makedirs(folder)
    (folder / "lock").touch()
    assert player.main(["busy", "a"]) == 3
    assert "in use" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        player.main(["busy", " "])
