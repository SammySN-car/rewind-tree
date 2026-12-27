"""The local player. Its games here are the libre ones, and made-up machines."""

from __future__ import annotations

import base64
import json
import lzma
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from rewind_tree.env import ROM
from rewind_tree.play import ROOT, find_core
from rewind_tree.player import engine, saves, server
from rewind_tree.player.__main__ import main
from rewind_tree.player.engine import GBA_STATE, Player, set_ds_clock
from rewind_tree.player.history import History
from rewind_tree.player.library import (
    PATCHES,
    Library,
    clean_name,
    ds_icon,
    read_header,
)
from rewind_tree.player.patches import BadPatch, apply_patch
from rewind_tree.player.saves import (
    Damaged,
    Lock,
    Moments,
    SaveFile,
    list_saves,
    read_state,
    write_state,
    write_whole,
)

SOURCE = Path(__file__).resolve().parents[1] / "src"


class Page:
    """A small WebSocket client that talks as the page does."""

    def __init__(self, port: int, game: str, **headers) -> None:
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=20)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = {
            "Host": f"127.0.0.1:{port}",
            "Origin": f"http://127.0.0.1:{port}",
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": key,
            **{name.replace("_", "-"): value for name, value in headers.items()},
        }
        head = "".join(f"{name}: {value}\r\n" for name, value in lines.items())
        self.socket.sendall(f"GET /ws/{game} HTTP/1.1\r\n{head}\r\n".encode())
        self._file = self.socket.makefile("rb", buffering=1 << 20)
        self.status = int(self._file.readline().split()[1])
        while self._file.readline().strip():
            pass
        self.code = None  # with which the server closed

    def frame(self, code: int, data: bytes, last=True, masked=True) -> bytes:
        size, mask = len(data), os.urandom(4) if masked else b""
        head = bytes([(128 if last else 0) | code])
        bit = 128 if masked else 0
        if size < 126:
            head += bytes([bit | size])
        elif size < 1 << 16:
            head += struct.pack("!BH", bit | 126, size)
        else:
            head += struct.pack("!BQ", bit | 127, size)
        if masked:
            data = bytes(value ^ mask[i % 4] for i, value in enumerate(data))
        return head + mask + data

    def say(self, kind: str, **values) -> None:
        self.socket.sendall(
            self.frame(1, json.dumps({"type": kind, **values}).encode())
        )

    def read(self):
        """The next message: a dict, bytes, or None at the end."""
        try:
            head = self._file.read(2)
            if len(head) < 2:
                return None
            code, size = head[0] & 15, head[1]
            if size == 126:
                size = int.from_bytes(self._file.read(2), "big")
            elif size == 127:
                size = int.from_bytes(self._file.read(8), "big")
            data = self._file.read(size)
        except ConnectionError:
            return None
        if code == 8:
            self.code = int.from_bytes(data, "big")
            return None
        if code in (9, 10):
            return {"type": "ping" if code == 9 else "pong", "data": data}
        return json.loads(data) if code == 1 else data

    def until(self, kind: str, test=lambda message: True, seconds=20):
        """Skip to a message of one kind that passes a test."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            message = self.read()
            assert message is not None, f"the connection ended before {kind}"
            if isinstance(message, dict) and message["type"] == kind and test(message):
                return message
        raise AssertionError(f"no {kind} in {seconds} seconds")

    def rest(self) -> list:
        """Everything that still comes."""
        messages = []
        while (message := self.read()) is not None:
            messages.append(message)
        return messages

    def close(self) -> None:
        self._file.close()
        self.socket.close()


# --- What is kept on the disk ---------------------------------------------------------


def test_a_file_is_whole_whatever_happens_in_between(tmp_path, monkeypatch):
    path = tmp_path / "battery.sav"
    write_whole(path, b"old")
    for name in ("replace", "fsync"):

        def stop(*_):
            raise KeyboardInterrupt

        with monkeypatch.context() as patch:
            patch.setattr(saves.os, name, stop)
            with pytest.raises(KeyboardInterrupt):
                write_whole(path, b"new")
        assert path.read_bytes() == b"old"
    assert [one.name for one in tmp_path.iterdir()] == ["battery.sav"]


def play_saves(file: SaveFile, *steps) -> list[bytes | None]:
    """Look at a memory at a second, and tell what the file holds after each."""
    held = []
    for at, memory in steps:
        file.look(memory, round(at * 60))
        held.append(file.path.read_bytes() if file.path.exists() else None)
    return held


def finished(file: SaveFile, memory: bytes, at: float) -> None:
    if file._seen is None:
        file.look(file.data or b"a new cartridge", 0)
    play_saves(file, (at, memory), (at + 3, memory))
    assert file.path.read_bytes() == memory


def held(file: SaveFile) -> list[bytes]:
    """The save file and its older versions."""
    paths = [file.path, *map(file.older, saves.SLOTS)]
    return [path.read_bytes() for path in paths if path.exists()]


def test_a_save_is_written_when_the_game_is_done_with_it(tmp_path):
    file = SaveFile(tmp_path)
    file.know(b"--")
    steps = [(0, b"--"), (1, b"a-"), (1.25, b"ab"), (2.5, b"ab"), (2.75, b"ab")]
    assert play_saves(file, *steps) == [None, None, None, None, b"ab"]
    assert file.mark() == SaveFile(tmp_path).mark() is not None


def long_save(at: float) -> list[tuple[float, bytes]]:
    """A save of 20 seconds that stands still for up to a second in between."""
    parts, second = [], 0.0
    while second < 20:
        parts.append((at + second, b"%05.1f of a save" % second))
        second += 1 if int(second) % 5 == 0 else 0.25
    return [(at + step / 4, part_at(parts, at + step / 4)) for step in range(81)]


def part_at(parts, at: float) -> bytes:
    return [memory for when, memory in parts if when <= at][-1]


def test_a_long_save_with_breaks_is_not_in_the_file_before_it_is_finished(tmp_path):
    file = SaveFile(tmp_path)
    finished(file, b"first", 0)
    finished(file, b"second", 10)
    save = long_save(20)
    assert set(play_saves(file, *save)) == {b"second"}
    assert file.unfinished.read_bytes() in dict((one, 0) for _, one in save[-8:])
    last = save[-1][1]
    assert play_saves(file, (41, last), (42, last)) == [b"second", last]
    # Only whole ones are older versions, and nothing unfinished stays.
    assert held(file) == [last, b"second", b"first"]
    assert not file.unfinished.exists()


def test_what_a_crash_left_unfinished_is_kept_beside_the_save(tmp_path):
    for number in range(4):
        file = SaveFile(tmp_path)  # the process was killed, and here is the next one
        if number == 0:
            for save in (b"1", b"2", b"3", b"4"):
                finished(file, save, 10 * int(save))
        file.went_back(b"4", 6000)
        assert number == 0 or file.unfinished.read_bytes() == b"half %d" % (number - 1)
        play_saves(file, (110, b"begun"), (111.5, b"half %d" % number))
        assert held(file) == [b"4", b"3", b"2", b"1"]
    listed = saves.list_saves(tmp_path)
    assert [(one["n"], one["unfinished"]) for one in listed] == [
        (0, False),
        (4, True),
        (1, False),
        (2, False),
        (3, False),
    ]
    assert all(datetime.fromisoformat(one["when"]).tzinfo for one in listed)
    assert set(listed[0]) == {"n", "when", "unfinished"}


def test_a_crash_while_saving_loses_no_complete_save(tmp_path, monkeypatch):
    """Whichever of the steps is the last one, all is there, and later in order."""
    replace, done = os.replace, 0
    for steps in range(20):
        for kind in ("save", "restore 1", "restore 2", "restore 3", "restore 4"):
            folder = tmp_path / f"{kind} {steps}"
            folder.mkdir()
            file = SaveFile(folder)
            for number in range(1, 5):
                finished(file, b"%d" % number, 10 * number)
            left = [steps]

            def crash(old, new, left=left):
                if left[0] == 0:
                    raise KeyboardInterrupt
                left[0] -= 1
                replace(old, new)

            version = int(kind[-1]) if kind != "save" else 0
            with monkeypatch.context() as patch:
                patch.setattr(saves.os, "replace", crash)
                try:
                    if version == 4:
                        file.keep_unfinished(b"5")
                        left[0] = steps
                        file.restore(b"5", 1e9, unfinished=True)
                    elif version:
                        file.restore(b"%d" % (4 - version), 1e9)
                    else:
                        play_saves(file, (50, b"5"), (53, b"5"))
                    done += 1
                except KeyboardInterrupt:
                    pass
            assert file.path.read_bytes() in (b"4", b"5", b"%d" % abs(4 - version))
            wanted = [b"4", b"3", b"2", b"1"]
            if steps and version == 4:  # nothing goes for it
                wanted = [b"5", *wanted]
            elif steps:  # the new file was there, so the next start completes it
                new = wanted.pop(version) if version else b"5"
                wanted = [new, *wanted][:4]
            assert held(SaveFile(folder)) == wanted
            assert not (folder / "battery.new.sav").exists()
            assert not (folder / "battery.chosen.sav").exists()
    assert done > 4


def test_rewinding_leaves_the_save_file_alone(tmp_path):
    file = SaveFile(tmp_path)
    finished(file, b"old", 1)
    finished(file, b"new", 5)
    file.went_back(b"old", 600)
    assert not file.pending
    play_saves(file, (11, b"old"), (19, b"old"))
    assert held(file) == [b"new", b"old"]
    # Also if it is a moment from another day.
    file = SaveFile(tmp_path)
    for number in range(5):
        finished(file, b"%d" % number, 10 * number)
    file = SaveFile(tmp_path)
    file.went_back(b"old", 0)
    play_saves(file, (1, b"old"), (9, b"old"))
    assert file.path.read_bytes() == b"4"
    # But a save after that is one like any other.
    finished(file, b"next", 10)
    assert file.older(1).read_bytes() == b"4"


def test_the_middle_of_a_save_never_becomes_the_save(tmp_path):
    file = SaveFile(tmp_path)
    finished(file, b"good", 0)
    save = long_save(10)
    play_saves(file, *save, (33, save[-1][1]))
    assert held(file) == [save[-1][1], b"good"]
    file.went_back(save[30][1], 40 * 60)  # into the middle of it
    assert file.pending
    play_saves(file, (40.5, save[31][1]), (41, save[32][1]), (42.25, save[32][1]))
    assert held(file) == [save[-1][1], b"good"]
    # The game goes on with it, and is done.
    play_saves(file, *[(44 + n / 4, save[n][1]) for n in range(33, 81)])
    play_saves(file, (67, save[-1][1]))
    assert held(file) == [save[-1][1], b"good"] and not file.pending


def test_a_save_that_was_rewound_half_way_never_happened(tmp_path):
    file = SaveFile(tmp_path)
    finished(file, b"11", 0)
    play_saves(file, *[(10 + i / 4, bytes([65 + i])) for i in range(9)])
    assert file.unfinished.exists() and file.path.read_bytes() == b"11"
    file.went_back(b"11", 900)
    assert not file.unfinished.exists() and not file.pending


def test_a_game_that_never_leaves_the_memory_alone(tmp_path):
    """Some old games use it for everything. The file follows, two minutes later."""
    file = SaveFile(tmp_path)
    finished(file, b"before", 0)
    play_saves(file, *[(10 + i / 4, b"%d" % i) for i in range(600)])
    assert int(file.path.read_bytes()) >= 590
    assert held(file)[1:] == [b"before"]
    file = SaveFile(tmp_path)
    file.went_back(b"599", 0)
    play_saves(file, *[(i / 4, b"%d" % (600 + i)) for i in range(20)])
    assert int(file.path.read_bytes()) >= 610 and len(held(file)) == 3


def test_an_older_save_can_be_put_back(tmp_path):
    file = SaveFile(tmp_path)
    for number in range(1, 5):
        finished(file, b"%d" % number, 10 * number)
    for number in range(4):
        when = 1_700_000_000 + number
        os.utime(saves.save_path(tmp_path, number), (when, when))
    file.restore(file.older(2).read_bytes(), file.older(2).stat().st_mtime)
    assert held(file) == [b"2", b"4", b"3", b"1"]
    whens = [saves.save_path(tmp_path, n).stat().st_mtime for n in range(4)]
    assert [round(when) - 1_700_000_000 for when in whens] == [2, 0, 1, 3]
    file.restore(b"4", 5.0)
    assert held(file) == [b"4", b"2", b"3", b"1"]


def test_an_unfinished_save_can_be_chosen_and_no_other_one_goes_for_it(tmp_path):
    file = SaveFile(tmp_path)
    for number in range(1, 5):
        finished(file, b"%d" % number, 10 * number)
    for number in (5, 6):
        file.keep_unfinished(b"%d" % number)
        file.restore(b"%d" % number, 5.0, unfinished=True)
        assert not file.unfinished.exists()
        file.went_back(b"%d" % number, 60 * 60)
        assert not file.pending
    assert held(file) == [b"6", b"5", b"4", b"3", b"2", b"1"]
    assert [one["n"] for one in saves.list_saves(tmp_path)] == [0, 1, 2, 3, 5, 6]
    finished(file, b"7", 70)
    assert (
        held(file) == held(SaveFile(tmp_path)) == [b"7", b"6", b"5", b"4", b"3", b"2"]
    )


def test_a_save_goes_on_while_its_chip_is_busy(tmp_path):
    """The same bytes once more: the memory rests, only the address moves on."""
    file = SaveFile(tmp_path)
    file.know(b"old")
    file.look(b"old", 0, b"0")
    file.look(b"new", 15, b"1")
    for at in range(30, 465, 15):
        assert not file.look(b"new", at, b"%d" % at)
    assert file.unfinished.read_bytes() == b"new" and not file.path.exists()
    assert not file.look(b"newer", 465, b"x")
    assert [file.look(b"newer", at, b"x") for at in (540, 554, 555)] == [False] * 2 + [
        True
    ]


def test_after_going_back_the_chip_may_be_anywhere(tmp_path):
    file = SaveFile(tmp_path)
    file.know(b"old")
    file.look(b"old", 0, b"0")
    file.went_back(b"new", 100)
    looks = [file.look(b"new", at, b"9") for at in (105, 180, 189, 190)]
    assert looks == [False] * 3 + [True]


def test_an_unfinished_save_is_written_once(tmp_path, monkeypatch):
    file, written = SaveFile(tmp_path), []
    file.know(b"old")
    keep = file.keep_unfinished
    file.keep_unfinished = lambda memory: (written.append(memory), keep(memory))
    file.look(b"old", 0, b"0")
    for at in range(15, 600, 15):
        file.look(b"new", at, b"%d" % at)
    assert written == [b"new"]


def test_without_word_of_the_chip_a_save_takes_half_a_minute_more(tmp_path):
    for chip in (lambda at: None, lambda at: b"%d" % at):  # or if it never rests
        file = SaveFile(tmp_path / str(chip(0)))
        file.look(b"old", 0, chip(0))
        assert not any(file.look(b"new", at, chip(at)) for at in range(15, 1815, 15))
        assert file.look(b"new", 1815, chip(1815))


def test_what_is_not_finished_is_kept_as_soon_as_it_rests(tmp_path):
    """So that it is the whole save, if the player is stopped just after it."""
    file = SaveFile(tmp_path)
    finished(file, b"old", 0)
    play_saves(file, (10, b"half"), (10.25, b"whole"), (10.5, b"whole"))
    assert file.unfinished.read_bytes() == b"whole"
    assert file.path.read_bytes() == b"old"


def test_damaged_states_are_noticed(tmp_path):
    path = tmp_path / "place.state"
    state = np.arange(5000).astype(np.uint8)
    write_state(path, state, {"frame": 7})
    data, about = read_state(path)
    assert (data, about["frame"]) == (state.tobytes(), 7)
    good = path.read_bytes()
    changed = good[:-1] + bytes([good[-1] ^ 1])
    for bad in (b"", good[:3], good[:20], good[:-5], changed, b"X" + good[1:]):
        path.write_bytes(bad)
        with pytest.raises(Damaged):
            read_state(path)


def test_old_automatic_moments_go_and_yours_stay(tmp_path):
    moments = Moments(tmp_path)
    state = np.zeros(100, np.uint8)
    for number in range(1, 9):
        moments.add(state, b"png", {"frame": number, "auto": number != 2}, most=3)
    assert sorted(moments.list) == [2, 6, 7, 8]
    again = Moments(tmp_path)
    assert again.list.keys() == moments.list.keys()
    assert {one.stem for one in again.folder.iterdir()} == {"2", "6", "7", "8"}
    # A number is not used again, or the browser would show the old picture.
    moments.delete(8)
    assert moments.add(state, b"png", {"frame": 1}, most=3) == 9


def test_only_one_player_has_a_game(tmp_path):
    lock = Lock(tmp_path)
    with pytest.raises(BlockingIOError):
        Lock(tmp_path, wait=0.2)
    lock.close()
    Lock(tmp_path).close()


# --- History --------------------------------------------------------------------------


def some_states(count: int, size=5003) -> list[np.ndarray]:
    random = np.random.default_rng(0)
    state, states = random.integers(0, 256, size, np.uint8), []
    for _ in range(count):
        state = state.copy()
        state[random.integers(0, size, 9)] += 1
        states.append(state)
    return states


def filled(states, warm=0, jumps=(), **limits) -> History:
    """A history with a state at every tenth frame."""
    limits = {"most_bytes": 1 << 30, "most_frames": 1 << 30, **limits}
    history = History(states[0].nbytes, warm=warm, **limits)
    for number, state in enumerate(states):
        buffer = history.buffer()
        history.part(buffer)[:] = state
        history.add(number * 10, buffer, number in jumps)
    return history


def test_every_state_of_the_history_comes_back():
    states = some_states(30)
    history = filled(states)
    random = np.random.default_rng(1)
    for number in [0, 29, 1, 28, *random.integers(0, 30, 40)]:
        start = history.reach(int(number) * 10 + 1).result()
        assert (start.frame, start.last) == (number * 10, number * 10 + 1)
        assert np.array_equal(history.part(start.state), states[number])
        history.give_back(start.state)
    frame, newest = history.newest().result()
    assert frame == 290 and np.array_equal(history.part(newest), states[29])
    history.close()


@pytest.mark.parametrize("warm", [0, 1])
def test_going_back_shows_every_frame_once(warm):
    history = filled(some_states(6), warm=warm)
    shown, end = [], 50
    while start := history.before(end).result():
        assert start.first > start.frame + warm or start.frame == 0
        shown += range(start.last, start.first - 1, -1)
        end = start.first
    # Only the oldest state has nothing before it to make its first picture right.
    assert shown == list(range(49, warm, -1)) + [1] * warm
    history.close()


def test_going_back_loads_once_for_each_pair():
    history = History(some_states(1)[0].nbytes, 1 << 30, 1 << 30, warm=1)
    for frame, state in zip((0, 1, 15, 16, 30, 31), some_states(6), strict=True):
        buffer = history.buffer()
        history.part(buffer)[:] = state
        history.add(frame, buffer)
    runs, end = [], 46
    while start := history.before(end).result():
        runs.append((start.frame, start.first, start.last))
        end = start.first
    assert runs == [(30, 32, 45), (15, 17, 31), (0, 2, 16), (0, 1, 1)]
    history.close()


def test_a_landing_goes_by_way_of_the_frame_before():
    states = some_states(8)
    history = History(states[0].nbytes, 1 << 30, 1 << 30, warm=1)
    for frame, state in zip((0, 10, 11, 20, 21, 27, 30, 31), states, strict=True):
        buffer = history.buffer()
        history.part(buffer)[:] = state
        history.add(frame, buffer, jump=frame == 30)
    for frame, begin in ((28, 21), (22, 11), (21, 11), (13, 11), (12, 10), (32, 30)):
        start = history.reach(frame).result()
        assert (start.frame, start.last) == (begin, frame)
        if begin in (11, 21):
            number = 2 if begin == 11 else 4
            assert np.array_equal(history.part(start.lead), states[number - 1])
            assert np.array_equal(history.part(start.state), states[number])
        else:
            assert start.lead is None
    history.close()


def test_nothing_is_played_across_a_jump():
    """The state at frame 30 did not grow from frame 29, so no keys lead there."""
    history = filled(some_states(6), jumps={3})
    start = history.before(32).result()
    assert (start.frame, start.first, start.last) == (30, 31, 31)
    start = history.before(31).result()
    assert (start.frame, start.first, start.last) == (20, 21, 29)
    start = history.reach(30).result()
    assert start.frame == start.last == 30
    history.close()


def test_a_jump_right_after_a_state_is_no_pair():
    """So it is when a moment is loaded: a state before it, and one a frame later."""
    history = History(some_states(1)[0].nbytes, 1 << 30, 1 << 30, warm=1)
    for frame, state in zip((0, 30, 31), some_states(3), strict=True):
        buffer = history.buffer()
        history.part(buffer)[:] = state
        history.add(frame, buffer, jump=frame == 31)
    start = history.before(46).result()
    assert (start.frame, start.first, start.last) == (31, 33, 45)
    start = history.reach(40).result()
    assert (start.frame, start.lead) == (31, None)
    history.close()


def test_the_later_part_can_be_forgotten():
    states = some_states(20)
    history = filled(states)
    history.reach(155).result()  # the thread is somewhere else in the history
    history.cut(74).result()
    frame, newest = history.newest().result()
    assert frame == 70 and np.array_equal(history.part(newest), states[7])
    size = history.bytes
    buffer = history.buffer()
    history.part(buffer)[:] = states[19]
    history.add(75, buffer).result()
    assert history.bytes > size
    start = history.reach(76).result()
    assert start.frame == 75
    assert np.array_equal(history.part(start.state), states[19])
    start = history.reach(33).result()
    assert np.array_equal(history.part(start.state), states[3])
    history.close()


@pytest.mark.parametrize("limit", [{"most_bytes": 5_000}, {"most_frames": 100}])
def test_the_oldest_goes_first(limit):
    states = some_states(60)
    history = filled(states, **limit)
    history.newest().result()
    if "most_bytes" in limit:
        assert history.bytes <= 5_000 and 0 < history.oldest < 590
    else:
        assert history.oldest == 490
    start = history.reach(0).result()
    assert start.frame == history.oldest
    assert np.array_equal(history.part(start.state), states[start.frame // 10])
    assert history.before(history.oldest + 1).result() is None
    history.close()


# --- The list of games ----------------------------------------------------------------


def ds_game(title="Some Game\nThe Second\nMaker", size=0x4000) -> bytearray:
    """A header and a banner, as in a real one. There is no program behind them."""
    game = bytearray(size)
    game[0x68:0x6C] = (0x1000).to_bytes(4, "little")
    game[0x80:0x84] = (0x3000).to_bytes(4, "little")
    banner = bytearray(0x840)
    banner[0x20] = 0x21  # the first two dots have the colours 1 and 2
    banner[0x20 + 32 * 5] = 0x03  # tile 5 is the second one in the second row
    banner[0x222:0x228] = struct.pack("<3H", 31, 31 << 5, 31 << 10)
    banner[0x340 : 0x340 + 2 * len(title)] = title.encode("utf-16-le")
    game[0x1000:0x1840] = banner
    crc = 0xFFFF
    for byte in game[:0x15E]:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0xA001 if crc & 1 else 0)
    game[0x15E:0x160] = crc.to_bytes(2, "little")
    return game


def gba_game(size=0x1000, code=b"XXXX", seed=0) -> bytearray:
    game = bytearray(np.random.default_rng(seed).integers(0, 256, size, np.uint8))
    game[0xAC:0xB0], game[0xB2] = code, 0x96
    return game


@pytest.fixture
def shelf(tmp_path, monkeypatch) -> Library:
    """An empty folder for games. Any emulator core counts as there."""
    monkeypatch.setattr("rewind_tree.player.library.find_core", lambda path: path)
    (tmp_path / "roms").mkdir()
    return Library(tmp_path / "roms", tmp_path / "data")


def test_titles_come_from_the_game_or_its_file(shelf):
    (shelf.roms / "deep").mkdir()
    (shelf.roms / "deep" / "a.nds").write_bytes(ds_game())
    (shelf.roms / "b.gba").write_bytes(gba_game(code=b"XMPL"))
    (shelf.roms / "0123 - Other Thing (U)[!].gba").write_bytes(gba_game(seed=1))
    (shelf.roms / "libbet.gb").write_bytes(ROM.read_bytes())
    (shelf.roms / "notes.txt").write_text("no game")
    games = {game["file"]: game for game in shelf.describe()["games"]}
    assert {name: (game["title"], game["system"]) for name, game in games.items()} == {
        "deep/a.nds": ("Some Game The Second", "DS"),
        "b.gba": ("B", "GBA"),
        "0123 - Other Thing (U)[!].gba": ("Other Thing", "GBA"),
        "libbet.gb": ("Libbet and the Magic Floor", "GB"),
    }
    assert all(game["playable"] for game in games.values())
    assert clean_name("some_game (Europe)") == "Some Game"


def test_the_owner_can_give_names_in_a_private_file(shelf):
    (shelf.roms / "a.nds").write_bytes(ds_game())
    (shelf.roms / "b.gba").write_bytes(gba_game(code=b"XMPL"))
    before = shelf.games()
    names = shelf.roms / "names.json"

    def titles():
        return [game.title for game in shelf.games()]

    names.write_text('{"XMPL": " Très Example ", "ABCE": "Mine"}', encoding="utf-8")
    code = bytes(ds_game()[12:16]).decode("ascii", "replace")
    assert code != "XMPL" and titles() == ["Some Game The Second", "Très Example"]
    for nonsense in ('{"XMPL": 5}', '{"XMPL": " "}', "[1]", "{", ""):
        names.write_text(nonsense)
        assert titles() == ["B", "Some Game The Second"]
    names.unlink()
    assert shelf.games() == before


def test_no_code_or_test_of_the_player_names_a_commercial_game():
    """Codes from the headers are fine. Titles belong into the owner's own file."""
    folder = ROOT / "src" / "rewind_tree" / "player"
    for path in (*folder.rglob("*.py"), Path(__file__)):
        text = path.read_text(encoding="utf-8").casefold()
        assert "pok" + "emon" not in text and "pok" + "émon" not in text, path


def test_the_icon_of_a_ds_game(tmp_path):
    from io import BytesIO

    from PIL import Image

    path = tmp_path / "a.nds"
    path.write_bytes(ds_game())
    icon = Image.open(BytesIO(ds_icon(path)))
    assert (icon.size, icon.mode) == ((32, 32), "RGBA")
    assert icon.getpixel((0, 0)) == (255, 0, 0, 255)
    assert icon.getpixel((1, 0)) == (0, 255, 0, 255)
    assert icon.getpixel((2, 0))[3] == 0
    assert icon.getpixel((8, 8)) == (0, 0, 255, 255)


def test_a_game_keeps_its_saves_when_its_file_gets_another_name(shelf):
    path = shelf.roms / "first name.gba"
    path.write_bytes(gba_game())
    game = shelf.games()[0]
    shelf.folder(game).mkdir(parents=True)
    path.rename(shelf.roms / "second.gba")
    (shelf.roms / "copy.gba").write_bytes(gba_game())
    assert [one.id for one in shelf.games()] == [game.id]


def test_damaged_games_say_so(shelf):
    good = ROM.read_bytes()
    (shelf.roms / "header.gb").write_bytes(good[:0x140] + b"??" + good[0x142:])
    (shelf.roms / "short.gb").write_bytes(good[:-1000])
    (shelf.roms / "short.nds").write_bytes(ds_game()[:0x2000])
    (shelf.roms / "empty.nds").write_bytes(b"")
    (shelf.roms / "noise.gba").write_bytes(bytes(5000))
    games = shelf.describe()["games"]
    assert len(games) == 5
    for game in games:
        assert not game["playable"] and "damaged" in game["problem"], game


def test_a_missing_core_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr("rewind_tree.play.ROOT", tmp_path)
    (tmp_path / "a.gba").write_bytes(gba_game())
    game = Library(tmp_path, tmp_path / "data").describe()["games"][0]
    assert not game["playable"]
    assert "mgba_libretro.dll is missing. Download" in game["problem"]


# --- Patches --------------------------------------------------------------------------


def beat(value: int) -> bytes:
    out = bytearray()
    while True:
        low, value = value & 127, value >> 7
        if not value:
            return bytes([*out, low | 128])
        out.append(low)
        value -= 1


def big(value: int) -> bytes:
    out = [value & 127]
    while value := value >> 7:
        out.append(value & 127 | 128)
    return bytes(out[::-1])


def checked(patch: bytes, source: bytes, target: bytes) -> bytes:
    for data in (source, target):
        patch += zlib.crc32(data).to_bytes(4, "little")
    return patch + zlib.crc32(patch).to_bytes(4, "little")


def make_ups(source: bytes, target: bytes) -> bytes:
    size = max(len(source), len(target))
    mixed = np.frombuffer(source.ljust(size, b"\0"), np.uint8) ^ np.frombuffer(
        target.ljust(size, b"\0"), np.uint8
    )
    patch, at = b"UPS1" + beat(len(source)) + beat(len(target)), 0
    while (left := np.flatnonzero(mixed[at:])).size:
        start = at + int(left[0])
        same = np.flatnonzero(mixed[start:] == 0)
        end = start + int(same[0]) if same.size else size
        patch += beat(start - at) + mixed[start:end].tobytes() + b"\0"
        at = end + 1
    return checked(patch, source, target)


def bps(source: bytes, target: bytes, *actions: tuple) -> bytes:
    """Actions: (0, count), (1, bytes), (2 or 3, count, jump)."""
    patch = b"BPS1" + beat(len(source)) + beat(len(target)) + beat(4) + b"note"
    for what, value, *jump in actions:
        count = len(value) if what == 1 else value
        patch += beat((count - 1) << 2 | what)
        if what == 1:
            patch += value
        elif what > 1:
            patch += beat(abs(jump[0]) << 1 | (jump[0] < 0))
    return checked(patch, source, target)


def vcdiff(*windows, compressor=None, notes=b"") -> bytes:
    flags = (compressor is not None) | (4 if notes else 0)
    patch = b"\xd6\xc3\xc4\0" + bytes([flags])
    if compressor is not None:
        patch += bytes([compressor])
    if notes:
        patch += big(len(notes)) + notes
    return patch + b"".join(windows)


def window(size, parts, base=None, made=None, packed=0, kind=1) -> bytes:
    """One window: data, codes and addresses; `base` is (size, offset)."""
    flags = (kind if base else 0) | (4 if made is not None else 0)
    head = bytes([flags])
    if base:
        head += big(base[0]) + big(base[1])
    body = big(size) + bytes([packed]) + b"".join(big(len(part)) for part in parts)
    if made is not None:
        body += zlib.adler32(made).to_bytes(4, "big")
    body += b"".join(parts)
    return head + big(len(body)) + body


NOISE = np.random.default_rng(3).integers(0, 256, 300_000, np.uint8).tobytes()
OLD = NOISE[:4000]
MB = 1 << 20


def test_ips():
    patch = (
        b"PATCH"
        + b"\0\0\x05\0\x03abc"  # three bytes at 5
        + b"\0\x10\0\0\0\0\x04z"  # four times z at 4096, after the end
        + b"EOF"
    )
    new = apply_patch("IPS", patch, OLD, MB)
    assert new == OLD[:5] + b"abc" + OLD[8:] + bytes(96) + b"zzzz"
    assert apply_patch("IPS", patch + b"\0\0\x07", OLD, MB) == OLD[:5] + b"ab"
    # "EOF" is also an offset, and then more follows.
    long = bytes(0x454F46 + 10)
    odd = b"PATCH" + b"EOF" + b"\0\x01!" + b"EOF"
    assert apply_patch("IPS", odd, long, 16 * MB)[0x454F46] == ord("!")
    for bad in (patch[:-3], patch[:12], b"PATCH", b"WHAT!" + patch[5:]):
        with pytest.raises(BadPatch, match="damaged"):
            apply_patch("IPS", bad, OLD, MB)
    with pytest.raises(BadPatch, match="more than 1 MB"):
        apply_patch("IPS", b"PATCH" + b"\xff\0\0\0\x01!" + b"EOF", OLD, MB)


@pytest.mark.parametrize("size", [3000, 4000, 6000])
def test_ups(size):
    new = bytearray(NOISE[1000 : 1000 + size])
    new[:900], new[2000:2500] = OLD[:900], OLD[2000:2500]
    patch = make_ups(OLD, bytes(new))
    assert apply_patch("UPS", patch, OLD, MB) == bytes(new)


def test_bps():
    new = OLD[:100] + b"hello" + OLD[500:600] + b"hello" + b"ab" * 50 + OLD[50:60]
    patch = bps(
        OLD,
        new,
        (0, 100),
        (1, b"hello"),
        (2, 100, 500),
        (3, 5, 100),
        (1, b"ab"),
        (3, 98, 105),  # overlaps with what it writes
        (2, 10, -550),
    )
    assert apply_patch("BPS", patch, OLD, MB) == new


@pytest.mark.parametrize("kind", ["UPS", "BPS"])
def test_a_patch_with_checksums_refuses_everything_else(kind):
    new = OLD[:-1] + b"!"
    make = make_ups if kind == "UPS" else lambda a, b: bps(a, b, (1, b))
    patch = make(OLD, new)
    assert apply_patch(kind, patch, OLD, MB) == new
    other = OLD[:-2] + b"??"
    with pytest.raises(BadPatch) as error:
        apply_patch(kind, patch, other, MB)
    for source in (OLD, other):
        assert f"{zlib.crc32(source):08X}" in str(error.value)
    assert "another version" in str(error.value)
    for at in range(0, len(patch), max(1, len(patch) // 40)):
        bad = patch[:at] + bytes([patch[at] ^ 0x55]) + patch[at + 1 :]
        with pytest.raises(BadPatch):
            apply_patch(kind, bad, OLD, MB)
    with pytest.raises(BadPatch, match="damaged"):
        apply_patch(kind, patch[:-7], OLD, MB)
    # All as it should be, but for the checksum of the patched game.
    with pytest.raises(BadPatch, match="patched game is not what it should be"):
        apply_patch(kind, checked(patch[:-12], OLD, other), OLD, MB)
    # It says itself that it makes 200 MB. Nothing of that size may be made.
    huge = checked(patch[:4] + beat(len(OLD)) + beat(200 * MB) + b"\x80", OLD, new)
    with pytest.raises(BadPatch, match="more than 1 MB"):
        apply_patch(kind, huge, OLD, MB)


@pytest.mark.parametrize(
    "size, action, text",
    [
        (5000, (0, 5000), "past the end of the original"),
        (50, (2, 10, 3995), "past the end of the original"),
        (50, (2, 10, -1), "past the end of the original"),
        (50, (3, 5, 0), "damaged"),
        (50, (3, 5, -3), "damaged"),
        (50, (1, b"x" * 60), "makes more than it says"),
    ],
)
def test_a_bps_patch_that_reaches_too_far(size, action, text):
    """Its checksums are right: somebody made it like this."""
    with pytest.raises(BadPatch, match=text):
        apply_patch("BPS", bps(OLD, bytes(size), action), OLD, MB)


def test_vcdiff():
    """A bit of everything, worked out by hand with the table of RFC 3284."""
    base = OLD[100:300]
    new = b"abc" + base[10:14] + b"zzzzz" + base[10:30] + b"abc" + b"Q" + base[14:18]
    new += b"xy" * 7 + base[10:14]
    codes = bytes(
        [
            163 + 2 * 3,  # add 3, copy 4 at an address
            0, 5,  # run of 5
            19 + 2 * 16, 20,  # copy with a size, near address 0
            20 + 16 - 1, 3,  # copy with a size, counted back from here
            163 + 0,  # add 1, copy 4 at an address
            3,  # add 2
            19 + 9,  # copy 12 that overlaps with itself
            19 + 16 * 6 + 1,  # copy 4 from the cache of same addresses
        ]
    )  # fmt: skip
    here = 200 + 3 + 4 + 5 + 20
    places = big(10) + big(0) + big(here - 200) + big(14)
    places += big(200 + 3 + 4 + 5 + 20 + 3 + 1 + 4) + bytes([10])
    parts = (b"abczQxy", codes, places)
    one = window(len(new), parts, (200, 100), new)
    # The second window copies from what the first one has made.
    two = window(8, (b"", bytes([19 + 5]), big(2)), (20, 0), new[2:10], kind=2)
    patch = vcdiff(one, two, notes=b"old//new/")
    assert apply_patch("VCDIFF", patch, OLD, MB) == new + new[2:10]


def test_vcdiff_with_lzma_goes_on_from_window_to_window():
    """Each window has the next piece of one single stream."""
    data = NOISE[: 3 << 16]
    stream = lzma.compress(data, lzma.FORMAT_XZ, lzma.CHECK_NONE)
    # Noise is stored as it is, in pieces with a head of 3 bytes: a kind and a size.
    at, begin, windows = stream.index(data[:16]) - 3, 0, []
    while stream[at]:
        size = int.from_bytes(stream[at + 1 : at + 3], "big") + 1
        at += 3 + size
        part = big(size) + stream[begin:at]
        windows.append(window(size, (part, b"\x01" + big(size), b""), packed=1))
        begin = at
    assert len(windows) > 2
    assert apply_patch("VCDIFF", vcdiff(*windows, compressor=2), b"", MB) == data
    for bad in (windows[1:], [windows[0][:-9]]):
        with pytest.raises(BadPatch, match="damaged"):
            apply_patch("VCDIFF", vcdiff(*bad, compressor=2), b"", MB)
    # One that unpacks to far more than it says.
    bomb = lzma.compress(bytes(50 * MB), lzma.FORMAT_XZ, lzma.CHECK_NONE)
    parts = (big(100) + bomb, b"\x01" + big(100), b"")
    with pytest.raises(BadPatch, match="longer than it says"):
        patch = vcdiff(window(100, parts, packed=1), compressor=2)
        apply_patch("VCDIFF", patch, b"", MB)


def test_vcdiff_that_cannot_be_used():
    def fails(patch, text):
        with pytest.raises(BadPatch, match=text):
            apply_patch("VCDIFF", patch, OLD, MB)

    add = (b"abc", bytes([4]), b"")
    good = window(3, add, made=b"abc")
    assert apply_patch("VCDIFF", vcdiff(good), OLD, MB) == b"abc"
    fails(vcdiff(window(3, add, packed=1), compressor=1), "DJW.*-S none")
    fails(vcdiff(window(3, add, made=b"abd")), "another version")
    fails(vcdiff(window(3, add, (4000, 1))), "another version")
    fails(vcdiff(window(9 * MB, add)), "more than 1 MB")
    fails(vcdiff(window(4, add)), "damaged")
    fails(vcdiff(window(2, add)), "makes more than it says")
    fails(vcdiff(window(3, (b"ab", bytes([4]), b""))), "damaged")
    fails(vcdiff(window(4, (b"", bytes([20]), big(7)))), "damaged")
    fails(vcdiff(good)[:-2], "damaged")
    fails(b"\xd6\xc3\xc4\0\x02" + good, "table of codes")
    fails(b"\xd6\xc3\xc4S\0" + good, "version")


def test_noise_is_never_believed():
    """Whatever the bytes are, there is an answer, and it comes soon."""
    random = np.random.default_rng(5)
    for kind in ("IPS", "VCDIFF"):
        start = b"PATCH" if kind == "IPS" else b"\xd6\xc3\xc4\0\0"
        for _ in range(300):
            noise = random.integers(0, 256, 200, np.uint8).tobytes()
            try:
                assert len(apply_patch(kind, start + noise, OLD, MB)) <= MB
            except BadPatch:
                pass


@pytest.fixture
def patches(shelf) -> Path:
    (shelf.roms / "My Game (U).gba").write_bytes(OLD_GAME)
    (shelf.roms / "Other.gba").write_bytes(gba_game(0x2000, seed=9))
    folder = shelf.roms / PATCHES
    folder.mkdir()
    return folder


OLD_GAME = bytes(gba_game())
NEW_GAME = OLD_GAME[:2000] + b"something else" + OLD_GAME[2014:]
IPS = b"PATCH" + (2000).to_bytes(3, "big") + b"\0\x0esomething elseEOF"


def test_a_patch_is_listed_with_its_original(shelf, patches):
    (patches / "Fan Version 1.2.ups").write_bytes(make_ups(OLD_GAME, NEW_GAME))
    (patches / "named.for.My Game (U).ips").write_bytes(IPS)
    (patches / "my game (u)").mkdir()
    (patches / "my game (u)" / "in_a_folder.ips").write_bytes(IPS)
    (patches / "lost.ips").write_bytes(IPS)
    (patches / "gone.for.Nothing.ips").write_bytes(IPS)
    (patches / "wrong.for.Other.bps").write_bytes(bps(OLD, OLD, (0, 4000)))
    (patches / "broken.ups").write_bytes(make_ups(OLD_GAME, NEW_GAME)[:-1])
    revision = OLD_GAME[:-1] + b"?"  # as large as the owner's, but not the same
    (patches / "revision.ups").write_bytes(make_ups(revision, NEW_GAME))
    games = {one["title"]: one for one in shelf.describe()["games"]}
    for title in ("Fan Version 1.2", "Named", "In A Folder"):
        assert games[title]["playable"], games[title]
        assert (games[title]["base"], games[title]["system"]) == ("My Game", "GBA")
    assert games["Fan Version 1.2"]["patch"] == "Fan Version 1.2.ups"
    assert games["Fan Version 1.2"]["file"] == "patches/Fan Version 1.2.ups"
    assert games["My Game"]["patch"] is games["My Game"]["base"] is None
    problems = {one["title"]: one["problem"] for one in games.values()}
    assert "NAME.for.ORIGINAL.ips" in problems["Lost"]
    assert "Nothing, which is not among your games" in problems["Gone"]
    assert f"expects CRC32 {zlib.crc32(OLD):08X}" in problems["Wrong"]
    other = zlib.crc32(gba_game(0x2000, seed=9))
    assert f"yours is {other:08X}" in problems["Wrong"]
    assert "damaged" in problems["Broken"]
    assert f"expects CRC32 {zlib.crc32(revision):08X}" in problems["Revision"]
    assert f"yours is {zlib.crc32(OLD_GAME):08X}" in problems["Revision"]
    assert not any(
        games[one]["playable"] for one in ("Lost", "Gone", "Wrong", "Revision")
    )
    assert len({one["id"] for one in games.values()}) == len(games) == 10


def test_an_archive_says_that_it_must_be_unpacked(shelf, patches):
    for name in ("One.zip", "Two.7z", "Three.RAR", "Four.7z"):
        (patches / name).write_bytes(b"whatever is in there")
    (patches / "Four.ups").write_bytes(make_ups(OLD_GAME, NEW_GAME))
    (shelf.roms / "Not a patch.zip").write_bytes(b"x")
    games = {one["title"]: one for one in shelf.describe()["games"] if one["patch"]}
    assert sorted(games) == ["Four", "One", "Three", "Two"]
    for title in ("One", "Two", "Three"):
        assert games[title]["playable"] is False
        assert games[title]["problem"] == "Take the patch out of this archive first."
    # Here it has been done, and the archive is still beside it.
    assert games["Four"]["patch"] == "Four.ups" and games["Four"]["playable"]


def start_of(shelf, title: str) -> dict:
    """What the server gives to the process of a game."""
    game = next(one for one in shelf.games() if one.title == title)
    folder = shelf.folder(game)
    folder.mkdir(parents=True, exist_ok=True)
    return {
        "id": game.id,
        "title": game.title,
        "system": game.system,
        "mark": game.mark,
        "rom": str(game.path),
        "folder": str(folder),
        "patch": str(game.patch),
        "base": str(game.original.path),
    }


def test_the_patched_game_is_made_once_and_again_after_a_change(shelf, patches):
    patch = patches / "fan.for.My Game (U).ips"
    patch.write_bytes(IPS)
    said, about = Said(), start_of(shelf, "Fan")
    rom = Path(about["rom"])
    engine.make_patched(about, said)
    assert rom.read_bytes() == NEW_GAME and len(said.texts) == 1
    assert (shelf.roms / "My Game (U).gba").read_bytes() == OLD_GAME
    engine.make_patched(about, said)
    assert len(said.texts) == 1
    rom.write_bytes(NEW_GAME[:-1])  # damaged by something
    engine.make_patched(about, said)
    assert rom.read_bytes() == NEW_GAME
    patch.write_bytes(IPS.replace(b"thing", b"where"))
    again = start_of(shelf, "Fan")
    assert again["id"] == about["id"] and again["mark"] != about["mark"]
    engine.make_patched(again, said)
    assert b"somewhere else" in rom.read_bytes()
    patch.write_bytes(IPS[:-4])
    with pytest.raises(engine.Stop, match="damaged"):
        engine.make_patched(start_of(shelf, "Fan"), said)
    assert b"somewhere else" in rom.read_bytes()


# --- The game loop, with a made-up machine --------------------------------------------


class Said:
    """Keeps what would go to the page."""

    def __init__(self) -> None:
        self.texts, self.pictures, self.sounds, self.bytes = [], [], [], 0

    def text(self, kind, **values):
        self.texts.append({"type": kind, **values})

    def picture(self, pixels, frame, back):
        self.pictures.append((frame, back, int(pixels[0, 0])))

    def sound(self, rate, samples):
        self.sounds.append(samples)

    def notes(self) -> str:
        return " ".join(one["text"] for one in self.texts if one["type"] == "note")

    def last(self, kind) -> dict:
        return [one for one in self.texts if one["type"] == kind][-1]


class Toy:
    """A machine whose state depends on every key, touch and second so far.

    Its states are laid out as those of mGBA. And as there, `battery` goes on
    showing the old memory once a state has been loaded. Start saves in the game.
    """

    ROOM, SYSTEM = 64, "GBA"

    def __init__(self) -> None:
        self.player = None
        self.value, self.frames, self.shown = 1, 0, bytearray(b"\xff" * self.ROOM)
        self.inside = self.shown
        self.want_pixels = self.want_sound = True

    def timing(self):
        return 60.0, 600.0

    def state_size(self):
        return GBA_STATE + 48 + self.ROOM

    def step(self, held, touch):
        clock = self.player.clock if self.player else 0
        new = (self.value, held, touch, clock)
        self.value = zlib.crc32(repr(new).encode())
        self.frames += 1
        if held == 1 << 3:
            self.inside[:4] = self.frames.to_bytes(4, "little")

    def pixels(self):
        return np.full((2, 3), self.value, np.uint32)

    def sound(self):
        return struct.pack("<hhhh", self.frames, 1, self.frames, 2)

    def save_into(self, buffer):
        buffer[:] = 0
        buffer[:12] = np.frombuffer(struct.pack("<QI", self.value, self.frames), "u1")
        head = struct.pack("<IiQiiQ", 2, self.ROOM, GBA_STATE + 48, 0, 0, 0)
        buffer[GBA_STATE : GBA_STATE + 32] = np.frombuffer(head, "u1")
        buffer[GBA_STATE + 48 :] = np.frombuffer(bytes(self.inside), "u1")

    def load_from(self, buffer):
        self.value, self.frames = struct.unpack("<QI", buffer[:12].tobytes())
        self.inside = bytearray(buffer[GBA_STATE + 48 :].tobytes())

    def battery(self):
        return bytes(self.shown)

    def set_battery(self, data):
        self.shown[:] = data

    def reset(self):
        self.value, self.frames, self.inside = 1, 0, self.shown


START = 1 << 3


class Desk:
    """A player with the toy machine, run frame by frame without waiting."""

    def __init__(self, folder: Path, mark="one") -> None:
        folder.mkdir(exist_ok=True)
        self.said, self.toy = Said(), Toy()
        game = {"id": "toy", "title": "Toy", "system": Toy.SYSTEM, "mark": mark}
        game = {**game, "folder": str(folder)}
        self.player = self.toy.player = Player(game, self.said, self.toy)
        self.states: dict[int, bytes] = {}
        self.now, self.ticks = 1000.0, 0
        self.player.begin()

    def state(self) -> bytes:
        buffer = np.zeros(self.toy.state_size(), np.uint8)
        self.toy.save_into(buffer)
        return buffer.tobytes()

    def play(self, frames: int, keys=None) -> None:
        for number in range(frames):
            held = keys[number] if keys else (self.player.frame * 7) % 5
            self.player.held = held
            self.player._tick()
            self.states[self.player.frame] = self.state()

    def play_on(self, frames: int, held=0) -> None:
        """As the real loop: at some speed, with a look every quarter of a second."""
        end = self.player.frame + frames
        while self.player.frame < end:
            self.player.held = held
            self.player._tick()
            self.ticks += 1
            if self.ticks % 15 == 0:
                self.player._look_at_battery()

    def save(self) -> bytes | None:
        path = self.player.save_file.path
        return path.read_bytes() if path.exists() else None

    def ask(self, kind, **values) -> None:
        self.player._answer({"type": kind, **values})

    def rewind_to(self, frame: int) -> None:
        self.ask("rewind", on=True)
        while self.player.back.shown > frame:
            self.player.deadline = time.perf_counter()
            self.player.back.tick()
        self.ask("rewind", on=False)

    def disk(self) -> None:
        """Wait for what is still on its way to the disk."""
        self.player.disk.submit(lambda: None).result()

    def keep_place(self, frames: int) -> None:
        """Have the place kept in the next frames, and wait until it is written. While a
        slow disk is still busy with the last one, no new one is begun."""
        self.disk()
        self.player.next_keep = 0
        self.play_on(frames)
        self.disk()


@pytest.fixture
def desk(tmp_path, monkeypatch) -> Desk:
    clock = [1_700_000_000.0]

    def tick():
        clock[0] += 0.37  # every frame at another second of the PC
        return clock[0]

    monkeypatch.setattr(engine.time, "time", tick)
    monkeypatch.setattr(engine.GAME_BOY, "speeds", ((0, 1),))
    return Desk(tmp_path / "toy")


def test_rewinding_shows_what_was_there(desk):
    desk.play(400)
    shown = {frame: value for frame, back, value in desk.said.pictures}
    desk.said.pictures.clear()
    desk.said.sounds.clear()
    desk.rewind_to(33)
    back = [one for one in desk.said.pictures if one[1]]
    assert [frame for frame, _, _ in back] == list(range(399, 32, -1))
    assert all(shown[frame] == value for frame, _, value in back)
    # The sound of each frame is turned round, but left stays left.
    first = struct.unpack("<hhhh", desk.said.sounds[0])
    assert first[1::2] == (2, 1) and first[0] == first[2]
    assert desk.state() == desk.states[33]
    frame, back, value = desk.said.pictures[-1]
    assert (frame, back, value) == (33, False, shown[33])


def test_a_ds_game_keeps_its_states_in_pairs(desk, monkeypatch):
    assert engine.SYSTEMS["DS"].pairs and not engine.SYSTEMS["GBA"].pairs
    monkeypatch.setattr(desk.player.system, "pairs", True)
    begin = desk.player.frame
    desk.play(50)
    start = desk.player.history.reach(begin + 40).result()
    first = desk.player.history.part(start.lead).tobytes()
    assert first == desk.states[start.frame - 1]
    assert desk.player.history.part(start.state).tobytes() == desk.states[start.frame]
    desk.rewind_to(begin + 40)
    assert desk.state() == desk.states[begin + 40]


def test_the_same_keys_lead_to_the_same_state(desk):
    """The machine reads the clock, so what it was told then is told again."""
    keys = [number % 7 for number in range(300)]
    desk.play(300, keys)
    states = dict(desk.states)
    desk.rewind_to(120)
    rows = [row.clock for row in desk.player.rows[120:]]
    engine.time.time = iter([float(clock) for clock in rows]).__next__
    desk.play(180, keys[120:])
    assert desk.states == states


def test_the_part_after_a_rewind_is_forgotten(desk):
    desk.play(300)
    desk.rewind_to(200)
    desk.play(50, [6] * 50)
    assert desk.player.newest == 250
    later = dict(desk.states)
    desk.rewind_to(150)
    assert desk.state() == desk.states[150]
    desk.ask("seek", frame=250)
    assert desk.player.paused and desk.state() == later[250]
    desk.ask("seek", frame=10**12)
    assert desk.player.frame == 250
    desk.ask("seek", frame=-5)
    assert desk.player.frame == 0
    desk.disk()
    assert not desk.player.moments.list  # nothing was more than 10 seconds ahead


def test_a_point_far_ahead_is_kept_as_a_moment(desk):
    desk.play(700)
    left = desk.states[700]
    desk.rewind_to(40)
    desk.play(5)
    desk.disk()
    listed = desk.said.last("moments")["list"]
    assert [(one["n"], one["frame"], one["auto"]) for one in listed] == [(1, 700, True)]
    assert read_state(desk.player.moments.state(1))[0] == left
    assert listed[0]["picture"] == "/api/games/toy/moments/1.png"


def test_a_moment_is_a_jump_that_can_be_rewound(desk):
    desk.play(100)
    desk.ask("moment", do="save")
    desk.play(100)
    before = desk.states[200]
    desk.ask("moment", do="load", n=1)
    assert desk.state() == desk.states[100]
    assert desk.player.frame == desk.player.newest == 201
    desk.play(30)
    desk.rewind_to(190)
    assert desk.state() == desk.states[190]
    desk.ask("seek", frame=200)
    assert desk.state() == before
    desk.ask("seek", frame=210)
    assert desk.state() == desk.states[210]
    desk.ask("moment", do="delete", n=1)
    desk.disk()
    assert desk.said.last("moments")["list"] == []
    desk.ask("moment", do="load", n=1)
    assert "cannot be opened" in desk.said.notes()


def save_in_the_game(desk: Desk) -> bytes:
    desk.play(1, [START])
    memory = bytes(desk.toy.inside)
    for _ in range(4):
        desk.play(60)
        desk.player._look_at_battery()  # the loop does so four times a second
    return memory


def test_a_save_after_a_rewind_reaches_the_file(desk):
    """The memory that the core shows is a stale copy then."""
    file = desk.player.save_file.path
    desk.play(50)
    first = save_in_the_game(desk)
    assert file.read_bytes() == first
    desk.play(50)
    desk.rewind_to(20)
    assert "before your last save" in desk.said.notes()
    for _ in range(5):
        desk.play(60)
        desk.player._look_at_battery()
    assert file.read_bytes() == first  # rewinding alone changes nothing
    second = save_in_the_game(desk)
    assert second != first and file.read_bytes() == second
    assert desk.player.save_file.older(1).read_bytes() == first


def test_the_power_button_starts_from_the_save_file(desk):
    desk.play(50)
    saved = save_in_the_game(desk)
    desk.rewind_to(20)  # before the save, which is still in the file
    desk.ask("restart")
    assert bytes(desk.toy.inside) == saved and desk.toy.frames == 1
    desk.disk()
    assert desk.player.moments.list[1]["auto"]
    assert read_state(desk.player.moments.state(1))[0] == desk.states[20]
    assert desk.player.newest == 21
    desk.play(10)
    desk.rewind_to(15)
    assert desk.state() == desk.states[15]


def test_closing_keeps_the_place(desk, tmp_path):
    desk.play(77)
    desk.toy.inside[5] = 9  # the game was just saving
    state = desk.state()
    desk.player.finish()
    again = Desk(tmp_path / "toy")
    assert again.said.last("ready")["resumed"]
    assert again.state() == state and again.player.frame == 77
    # Nothing changed after that, so it was a whole save.
    assert again.player.save_file.path.read_bytes()[5] == 9
    info = json.loads((tmp_path / "toy" / "info.json").read_text("utf-8"))
    assert info["seconds_played"] == 1 and info["last_played"]
    assert (tmp_path / "toy" / "cover.png").read_bytes().startswith(b"\x89PNG")
    # A place in the past is one like any other.
    again.play(50)
    again.rewind_to(90)
    state = again.state()
    again.player.finish()
    assert Desk(tmp_path / "toy").state() == state


def test_a_newer_save_file_wins_over_an_older_place(desk, tmp_path):
    """As after a crash, or when the owner has put a save file there."""
    desk.play(50)
    desk.player.finish()
    state = desk.states[50]
    (tmp_path / "toy" / "battery.sav").write_bytes(b"mine" * 16)
    again = Desk(tmp_path / "toy")
    assert not again.said.last("ready")["resumed"]
    assert bytes(again.toy.inside) == b"mine" * 16
    assert "save file is newer" in again.said.notes()
    assert read_state(again.player.moments.state(1))[0] == state
    again.play(10)
    again.player.finish()
    assert Desk(tmp_path / "toy").said.last("ready")["resumed"]


@pytest.mark.parametrize("harm", ["damaged", "other game"])
def test_a_place_that_cannot_be_opened_is_kept(desk, tmp_path, harm):
    desk.play(50)
    save_in_the_game(desk)
    saved = bytes(desk.toy.inside)
    desk.player.finish()
    path = tmp_path / "toy" / "place.state"
    data = path.read_bytes()
    if harm == "damaged":
        path.write_bytes(data[:-3])
    again = Desk(tmp_path / "toy", mark="one" if harm == "damaged" else "two")
    assert not again.said.last("ready")["resumed"]
    assert bytes(again.toy.inside) == saved
    old = list((tmp_path / "toy").glob("place.*.old"))
    assert len(old) == 1 and old[0].read_bytes()[:50] == data[:50]
    assert "cannot be opened" in again.said.notes()


def test_the_place_is_also_kept_while_playing(desk):
    desk.play(100)
    desk.disk()  # the first one, which a slow disk may still be writing
    desk.player.next_keep = 0
    desk.play(1)
    desk.disk()
    state, about = read_state(desk.player.folder / "place.state")
    assert state == desk.states[about["frame"]] and about["frame"] >= 85


def test_a_full_disk_is_told_and_tried_again(desk, monkeypatch):
    desk.play(50)

    def full(*_):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(saves, "write_whole", full)
        save_in_the_game(desk)
    assert "No space left" in desk.said.notes()
    assert not desk.player.save_file.path.exists()
    desk.player._look_at_battery()
    assert desk.player.save_file.path.read_bytes() == bytes(desk.toy.inside)


def test_a_moment_is_only_called_kept_when_it_is(desk, monkeypatch):
    def full(*_, **__):
        raise OSError(28, "No space left on device")

    desk.play(700)
    with monkeypatch.context() as patch:
        patch.setattr(desk.player.moments, "add", full)
        desk.ask("moment", do="save")
        desk.rewind_to(40)
        desk.play(5)
        desk.disk()
    assert "No space left" in desk.said.notes() and "kept" not in desk.said.notes()
    desk.ask("moment", do="save")
    desk.disk()
    assert "Moment kept." in desk.said.notes()


def test_no_message_from_the_page_does_harm(desk):
    desk.play(20)
    odd = [None, True, -1, 1e400, float("nan"), "x", [], {}, [[]], [{"a": 1}], 10**30]
    for kind in "keys touch rewind pause speed sound seek moment what".split():
        for value in odd:
            for name in ("held", "x", "on", "value", "frame", "do", "n"):
                desk.ask(kind, **{name: value, "y": value} | {name: value})
    desk.ask("touch", x=10**9, y=-3)
    desk.ask("rewind", on=False)
    desk.ask("keys", held=["up", "a", "jump", 3])
    assert desk.player.held == 1 << 4 | 1 << 8
    desk.player._tick()


def test_the_page_gets_the_loop_with_its_speeds(desk):
    desk.player.speed = 4
    desk.player._tick()
    assert desk.player.frame == 4 and not desk.said.sounds
    assert desk.said.pictures[-1][0] == 4
    assert desk.states == {}
    desk.play(20)
    desk.rewind_to(3)
    assert desk.player.frame == 3


class SlowToy(Toy):
    """It saves for 20 seconds, with a break of a second in every five. If the power
    goes off before the end, its save is of no use."""

    LONG = 1200
    FOLLOWS = False  # melonDS: there the shown memory is the one that is used

    def __init__(self) -> None:
        super().__init__()
        self.at = 0  # how far it is

    def step(self, held, touch):
        super().step(held & ~START, touch)
        if held == START and not self.at:
            self.at = 1
            self.inside[4:8] = self.frames.to_bytes(4, "little")
        elif self.at:
            self.at = (self.at + 1) % (self.LONG + 1)
        if self.at % 300 > 60 or self.at == self.LONG:
            self.inside[:4] = self.at.to_bytes(4, "little")

    def save_into(self, buffer):
        super().save_into(buffer)
        buffer[12:14] = np.frombuffer(self.at.to_bytes(2, "little"), "u1")

    def load_from(self, buffer):
        super().load_from(buffer)
        self.at = int.from_bytes(buffer[12:14].tobytes(), "little")
        if self.FOLLOWS:
            self.shown = self.inside

    def reset(self):
        super().reset()
        self.at = 0


class ChipToy(SlowToy):
    """A DS game that writes the same bytes once more for 800 frames in the middle of a
    save, so that only the address in the chip of its memory moves on. Like the real
    ones it reads what it has written at the end."""

    LONG, SYSTEM, FOLLOWS = 900, "DS", True
    KNOWN = True  # whether this core tells about the chip

    def __init__(self) -> None:
        super().__init__()
        self.address = 0

    def state_size(self):
        return 100 + 39 + 4 + self.ROOM + 10 + 50

    def step(self, held, touch):
        super(SlowToy, self).step(held & ~START, touch)
        if held == START and not self.at:
            self.at = 1
            self.shown[4:8] = self.frames.to_bytes(4, "little")
        elif self.at:
            self.at = (self.at + 1) % (self.LONG + 1)
        self.address += self.at > 0
        if 0 < self.at < 50 or 850 < self.at <= 890:  # then it reads it once more
            self.shown[:4] = self.at.to_bytes(4, "little")

    def save_into(self, buffer):
        buffer[:] = 0
        head = struct.pack("<QIH", self.value, self.frames, self.at)
        cart = (b"NDCS" if self.KNOWN else b"????") + struct.pack("<I", 53 + self.ROOM)
        cart += bytes(31) + struct.pack("<I", self.ROOM) + self.shown
        cart += struct.pack("<IBIB", 0, 2, self.address, 0)
        name = b"NDCS".ljust(50)  # it can be elsewhere too
        data = head.ljust(50) + name + cart + name
        buffer[:] = np.frombuffer(data, "u1")

    def load_from(self, buffer):
        data = buffer.tobytes()
        self.value, self.frames, self.at = struct.unpack_from("<QIH", data)
        self.inside = self.shown = bytearray(data[143 : 143 + self.ROOM])
        self.address = int.from_bytes(data[-55:-51], "little")


def is_whole(memory) -> bool:
    return bytes(memory[:4]) == SlowToy.LONG.to_bytes(4, "little")


@pytest.fixture
def slow(tmp_path, monkeypatch):
    """A player whose game saves slowly, with one good save, and one point in the
    middle of that save: at frame 700. The save is finished at frame 1300."""
    monkeypatch.setattr(engine.time, "time", lambda: 1_700_000_000)
    monkeypatch.setattr(engine.GAME_BOY, "speeds", ((0, 1),))
    monkeypatch.setitem(globals(), "Toy", SlowToy)
    desk = Desk(tmp_path / "toy")
    desk.play_on(100)
    desk.play_on(1, START)
    desk.play_on(1500)
    desk.good = desk.save()
    assert is_whole(desk.good)
    return desk


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("speed", [1, 4])
@pytest.mark.parametrize("way", ["restart", "close", "restore", "play on"])
def test_the_same_bytes_once_more_are_no_end_of_a_save(
    tmp_path, monkeypatch, way, speed, known
):
    monkeypatch.setattr(ChipToy, "KNOWN", known)
    monkeypatch.setitem(globals(), "Toy", ChipToy)
    desk = Desk(tmp_path / "toy")
    desk.play_on(100)
    desk.play_on(1, START)
    desk.play_on(1100 if known else 2800)
    good = desk.save()
    assert good[:4] == (890).to_bytes(4, "little")
    desk.play_on(1, START)
    desk.player.speed = speed
    desk.play_on(780)  # 730 of them without another byte
    assert 0 < desk.toy.at < 850 and desk.save() == good
    if way == "play on":
        desk.play_on(120 + (120 if known else 1840))
        assert desk.save() == desk.toy.battery() != good
        return
    WAYS[way](desk)
    assert desk.save() == good != desk.player.save_file.unfinished.read_bytes()


def test_a_save_that_is_only_read_once_more_is_finished(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "Toy", ChipToy)
    desk = Desk(tmp_path / "toy")
    desk.play_on(1, START)
    desk.play_on(891)
    assert desk.save() is None and desk.toy.at == 892
    desk.player.finish()
    assert desk.save() == desk.toy.battery()


def test_closing_does_not_wait_for_a_core_that_hides_the_chip(tmp_path, monkeypatch):
    monkeypatch.setattr(ChipToy, "KNOWN", False)
    monkeypatch.setitem(globals(), "Toy", ChipToy)
    desk = Desk(tmp_path / "toy")
    desk.play_on(1, START)
    desk.play_on(51)  # it has just begun with the bytes that stay the same
    steps, step = [], desk.toy.step
    desk.toy.step = lambda *keys: (steps.append(keys), step(*keys))
    desk.player.finish()
    assert len(steps) < 400 and desk.save() is None
    desk = Desk(tmp_path / "toy")  # it goes on, and finishes
    desk.play_on(900 + 1830)
    assert desk.save()[:4] == (890).to_bytes(4, "little")


def test_a_chip_that_never_rests_does_not_hold_up_the_end(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "Toy", ChipToy)
    desk = Desk(tmp_path / "toy")
    step, steps = desk.toy.step, []

    def busy(held, touch):
        steps.append(held)
        assert len(steps) < 1200
        desk.toy.address += 1
        step(held, touch)

    desk.toy.step = busy
    desk.play_on(1, START)
    desk.play_on(920)
    desk.player.finish()
    assert desk.save() is None and desk.player.save_file.unfinished.exists()


def into_the_middle(desk: Desk) -> None:
    desk.ask("seek", frame=700)
    assert desk.toy.at == 600 and not is_whole(desk.toy.inside)
    desk.ask("pause", on=False)


WAYS = {
    "restart": lambda desk: desk.ask("restart"),
    "close": lambda desk: desk.player.finish(),
    "kill": lambda desk: desk.player.disk.shutdown(),
    "restore": lambda desk: desk.ask("restore", n=0),
    "load": lambda desk: desk.ask("moment", do="load", n=1),
}


@pytest.mark.parametrize("speed", [1, 2, 4])
@pytest.mark.parametrize("frames", [0, 60, 130, 200])
@pytest.mark.parametrize("way", WAYS)
def test_no_way_out_of_a_save_harms_the_last_one(slow, tmp_path, way, frames, speed):
    """Rewind into the middle of a save, play on for a while, and leave there."""
    slow.ask("moment", do="save")
    into_the_middle(slow)
    slow.player.speed = speed
    slow.play_on(frames)
    WAYS[way](slow)
    assert slow.save() == slow.good
    if way in ("restart", "restore"):
        assert bytes(slow.toy.inside) == slow.good
    if way == "kill":
        return
    if way == "close":  # which goes on in the middle of it, the next time
        slow = Desk(tmp_path / "toy")
        assert 0 <= slow.toy.at - 600 - frames < speed
    slow.play_on(1800)
    assert is_whole(slow.save())
    kept = [path.read_bytes() for path in (tmp_path / "toy").glob("battery.[123].sav")]
    assert all(map(is_whole, kept))


@pytest.mark.parametrize("follows", [False, True])
def test_the_first_save_of_a_game_can_be_left_half_way(
    tmp_path, slow, monkeypatch, follows
):
    monkeypatch.setattr(SlowToy, "FOLLOWS", follows)
    desk = Desk(tmp_path / "new")
    desk.play_on(50)
    desk.play_on(1, START)
    desk.play_on(700)
    desk.ask("restart")
    assert not desk.player.save_file.path.exists()
    assert set(desk.toy.inside) == {255}  # as a new cartridge, not a broken one
    desk.disk()
    assert "had not finished saving" in desk.said.notes()
    listed = saves.list_saves(tmp_path / "new")
    assert [(one["n"], one["unfinished"]) for one in listed] == [(4, True)]
    # The place is a moment, from which the game can finish it.
    desk.ask("moment", do="load", n=1)
    desk.play_on(1500)
    assert is_whole(desk.save())
    assert not desk.player.save_file.unfinished.exists()


@pytest.mark.parametrize("way", ["restart", "close", "load", "seek"])
def test_a_save_counts_at_once_when_the_game_is_done_with_it(slow, tmp_path, way):
    """Nobody has to wait for some seconds after the game has said "saved"."""
    slow.ask("moment", do="save")
    slow.play_on(1, START)
    slow.play_on(1210)
    memory = bytes(slow.toy.inside)
    assert is_whole(memory) and memory != slow.good and slow.save() == slow.good
    if way == "seek":  # and from there the game goes on, before that save
        slow.ask("seek", frame=1590)
        slow.ask("pause", on=False)
        slow.play_on(1)
    else:
        WAYS[way](slow)
    assert slow.save() == memory
    assert slow.player.save_file.older(1).read_bytes() == slow.good


def saved_just_now(slow, after=30) -> bytes:
    """The game has said "saved", and the player does not know yet that it is whole."""
    slow.play_on(1, START)
    slow.play_on(1200 + after)
    assert slow.save() == slow.good and is_whole(slow.toy.inside)
    return bytes(slow.toy.inside)


def test_a_save_that_was_cut_off_is_offered_at_the_next_start(slow, tmp_path):
    for number in range(3):  # there are as many older ones as there can be
        slow.player.save_file.finish(slow.good[:-1] + b"%d" % number)
    slow.player.save_file.finish(slow.good)
    slow.keep_place(1)
    slow.player.next_keep = float("inf")  # the place was kept before that save
    os.utime(tmp_path / "toy" / "place.state", (1e9, 1e9))
    memory = saved_just_now(slow, 20)
    folder, before = tmp_path / "toy", held(slow.player.save_file)
    assert (folder / "battery.unfinished.sav").read_bytes() == memory
    slow = Desk(folder)
    ready, note = slow.said.last("ready"), slow.said.notes()
    listed = {one["n"]: one for one in saves.list_saves(folder)}
    assert ready["unfinished"] == listed[4]["when"] and listed[4]["unfinished"]
    assert "you can start from it" in note
    slow.ask("restore", n=4)
    assert held(slow.player.save_file) == [memory, *before] and len(before) == 4
    assert slow.toy.inside == memory and not slow.player.save_file.unfinished.exists()
    slow.player.finish()
    ready = Desk(folder).said.last("ready")
    assert ready["resumed"] and ready["unfinished"] is None


@pytest.mark.parametrize("how", ["close", "crash", "restart", "known"])
def test_a_save_that_goes_on_or_is_known_is_not_offered(slow, tmp_path, how):
    into_the_middle(slow)
    slow.keep_place(30)
    if how == "crash":  # after the place was kept, and in the same save
        slow.play_on(100)
        place = tmp_path / "toy" / "place.state"
        os.utime(place, (1e9, 1e9))
    elif how == "restart":
        slow.ask("restart")
        slow.play_on(100)
    if how != "crash":
        slow.player.finish()
    if how == "known":
        unfinished = slow.player.save_file.unfinished
        unfinished.write_bytes(slow.good)
        os.utime(unfinished, (4e9, 4e9))
        (tmp_path / "toy" / "place.state").unlink()
    again = Desk(tmp_path / "toy")
    assert again.player.save_file.unfinished.exists()
    assert again.said.last("ready")["unfinished"] is None
    assert not again.said.notes()


@pytest.mark.parametrize("how", ["place", "moment", "place as moment"])
def test_a_save_that_ended_just_before_a_crash_still_counts(slow, tmp_path, how):
    memory = saved_just_now(slow)
    if how == "moment":
        slow.ask("moment", do="save")
    else:
        slow.keep_place(1)
    slow.disk()  # and here the PC breaks down
    if how == "place as moment":
        (tmp_path / "toy" / "battery.sav").write_bytes(slow.good[:-1] + b"?")
    slow = Desk(tmp_path / "toy")
    if how != "place":
        slow.ask("moment", do="load", n=1)
    slow.play_on(300)
    assert slow.save() == memory


@pytest.mark.parametrize("how", ["place", "moment"])
def test_what_an_older_version_kept_never_touches_the_save(slow, tmp_path, how):
    """It does not say whether there may be an unfinished save in it."""
    saved_just_now(slow)
    slow.ask("moment", do="save")
    slow.disk()
    place, moment = tmp_path / "toy" / "place.state", slow.player.moments.state(1)
    state, about = read_state(moment)
    assert about.pop("saves")
    about["save"] = slow.player.save_file.mark()
    write_state(moment, np.frombuffer(state, np.uint8), about)
    place.unlink()
    if how == "place":
        place.write_bytes(moment.read_bytes())
    good, slow = slow.good, Desk(tmp_path / "toy")
    assert slow.said.last("ready")["resumed"] is (how == "place")
    if how == "moment":
        slow.ask("moment", do="load", n=1)
    slow.play_on(300)
    assert slow.save() == good


def test_older_versions_are_known_without_the_notes(tmp_path):
    file = SaveFile(tmp_path)
    for number in range(4):
        finished(file, b"%d" % number, 10 * number)
    (tmp_path / "battery.json").unlink()
    file = SaveFile(tmp_path)
    for number in range(4):
        file.went_back(b"%d" % number, 0)
        assert not file.pending
    file.went_back(b"half", 0)
    assert file.pending


def test_time_is_counted_in_frames_of_the_game(slow):
    """At 4x the loop looks at the memory only once in 60 frames, and a break does not
    make a half-finished save a whole one."""
    slow.play_on(1, START)
    slow.player.speed = 4
    slow.play_on(960)
    slow.ask("pause", on=True)
    for _ in range(100):
        slow.player._look_at_battery()
        slow.now += 1
    assert slow.save() == slow.good
    slow.play_on(600)
    assert is_whole(slow.save()) and slow.save() != slow.good


def test_a_moment_from_the_middle_of_a_save(slow, tmp_path):
    into_the_middle(slow)
    slow.ask("moment", do="save")
    slow.player.finish()
    slow = Desk(tmp_path / "toy")
    slow.ask("moment", do="load", n=1)
    slow.play_on(100)
    good = slow.save()
    slow.ask("restart")
    assert slow.save() == good and is_whole(good)
    slow.ask("moment", do="load", n=1)
    slow.play_on(1500)
    assert is_whole(slow.save())


def test_an_old_moment_never_replaces_a_newer_save(slow, tmp_path):
    slow.ask("moment", do="save")
    slow.play_on(1, START)
    slow.play_on(1500)
    newer = slow.save()
    assert newer != slow.good
    slow.player.finish()
    slow = Desk(tmp_path / "toy")
    slow.ask("moment", do="load", n=1)
    slow.play_on(1000)
    slow.ask("restart")
    assert slow.save() == newer and bytes(slow.toy.inside) == newer


def test_an_older_save_is_put_back(slow):
    slow.play_on(1, START)
    slow.play_on(1500)
    newer = slow.save()
    slow.play_on(1, START)
    slow.play_on(1210)  # and one more, that is not in the file yet
    newest = bytes(slow.toy.inside)
    slow.ask("restore", n=1)  # as the list was when the page asked for it
    assert slow.save() == bytes(slow.toy.inside) == slow.good
    file = slow.player.save_file
    assert file.older(1).read_bytes() == newest and file.older(2).read_bytes() == newer
    slow.play_on(400)
    slow.disk()
    assert slow.save() == slow.good
    assert read_state(slow.player.folder / "place.state")[1]["save"] == file.mark()
    frame = slow.player.frame
    for number in (3, 9, -1, None, "1", True):
        slow.ask("restore", n=number)
    assert slow.player.frame in (frame, frame + 1) and slow.save() == slow.good

    # A page goes by the time of the save, as its list may be an old one.
    for number in (1, 2):
        os.utime(file.older(number), (1e9 - number, 1e9 - number))
    listed = list_saves(slow.player.folder)
    assert [one["n"] for one in listed] == [0, 1, 2]
    slow.ask("restore", n=1, when=listed[2]["when"])
    assert slow.save() == newer
    slow.ask("restore", n=1, when="2020-01-01T00:00:00+00:00")
    assert slow.save() == newer and "no longer in the list" in slow.said.notes()


def test_rewinding_a_slow_game_never_runs_out_of_pictures(tmp_path, monkeypatch):
    """As a DS game: a frame takes 8.5 ms, so two are a little too long for one tick.
    Before 15 of them come two states and two frames that are not shown, 59 ms. The
    clock here goes on only when the toy works or waits."""
    now = [100.0]
    monkeypatch.setattr(engine.time, "perf_counter", lambda: now[0])
    monkeypatch.setattr(
        engine.time, "sleep", lambda s: now.append(now.pop() + s + 1e-5)
    )
    desk = Desk(tmp_path / "toy")
    player, toy = desk.player, desk.toy
    desk.play(900)
    step, load = toy.step, toy.load_from

    def slow(work, seconds):
        def slowed(*values):
            now[0] += seconds
            return work(*values)

        return slowed

    toy.step, toy.load_from = slow(step, 0.0085), slow(load, 0.059)
    left = []
    # Only what is counted here may take time, not the thread that unpacks states.
    before = player.history.before

    def at_once(frame):
        job = before(frame)
        job.result()
        return job

    monkeypatch.setattr(player.history, "before", at_once)
    monkeypatch.setitem(player.system.__dict__, "speeds", ((0, 1),))
    player.deadline = now[0]
    desk.ask("rewind", on=True)
    for _ in range(600):
        player._wait()
        player.back.tick()
        left.append(len(player.back.ready))
    assert player.back.shown == 300
    assert min(left) > 20


def test_melonds_draws_without_a_thread_and_without_its_jit():
    """With the first it hangs now and then when a state is loaded, which takes too
    long to try here; with the second it does not go the same way twice."""
    options = engine.SYSTEMS["DS"].options
    assert options["melonds_threaded_renderer"] == "disabled"
    assert options["melonds_jit_enable"] == "disabled"
    core = ROOT / "cores" / "melondsds" / "melondsds_libretro.dll"
    if core.is_file():  # an option with a wrong name would do nothing
        data = core.read_bytes()
        assert all(name.encode() + b"\0" in data for name in options)


def test_the_clock_inside_a_ds_state_is_set():
    state = np.zeros(300, np.uint8)
    state[100:104] = np.frombuffer(b"RTC.", np.uint8)
    state[144] = 2  # the 24-hour clock
    state[146:153] = 0x26, 0x12, 0x24, 4, 0x61, 0x32, 0x10
    when = time.mktime((2027, 1, 3, 9, 5, 7, 0, 0, -1))
    assert set_ds_clock(state, when)
    assert state[146:153].tolist() == [0x27, 0x01, 0x03, 0, 0x09, 0x05, 0x07]
    assert set_ds_clock(state, when + 6 * 3600)
    assert state[150] == 0x15 | 0x40
    state[147] = 0x13  # no month: this is not the clock that we know
    before = state.copy()
    assert not set_ds_clock(state, when) and np.array_equal(state, before)


# --- The server -----------------------------------------------------------------------


@pytest.fixture
def served(shelf, monkeypatch):
    """The real server with one game, whose connection only repeats what it is told."""
    (shelf.roms / "libbet.gb").write_bytes(ROM.read_bytes())
    host = server.Server(shelf, 0)

    def repeat(game, page):
        for text in page.messages():
            page.send(server.TEXT, json.dumps({"type": "said", "text": text}).encode())

    host.play = repeat
    host.port, host.game = host.server_address[1], shelf.games()[0].id
    thread = threading.Thread(target=host.serve_forever, args=(0.05,))
    thread.start()
    yield host
    host.shutdown()
    host.end()
    thread.join()


def ask(port: int, path: str, *lines: str, host="", method="GET") -> tuple[int, bytes]:
    """The path goes out exactly as it is, which no browser would do."""
    host = host or f"127.0.0.1:{port}"
    lines = [f"Host: {one}" for one in host.split("|") if one != "-"] + [*lines]
    head = "".join(line + "\r\n" for line in (*lines, "Connection: close"))
    with socket.create_connection(("127.0.0.1", port), timeout=10) as line:
        line.sendall(f"{method} {path} HTTP/1.1\r\n{head}\r\n".encode())
        answer = b"".join(iter(lambda: line.recv(65536), b""))
    return int(answer.split()[1]), answer


def test_the_page_and_its_files_are_served(served, monkeypatch, tmp_path):
    page = tmp_path / "page"
    (page / "more").mkdir(parents=True)
    (page / "index.html").write_text("<p>Hello")
    (page / "more" / "a.js").write_text("1")
    (page / "a.py").write_text("no")
    monkeypatch.setattr(server, "PAGE", page)
    for path, kind in (("/", b"text/html"), ("/more/a.js?1", b"text/javascript")):
        status, answer = ask(served.port, path)
        assert status == 200 and b"Content-Type: " + kind in answer
        assert b"frame-ancestors 'none'" in answer and b"nosniff" in answer
        assert b"Access-Control" not in answer
    assert ask(served.port, "/a.py")[0] == 404
    status, answer = ask(served.port, "/api/games")
    games = json.loads(answer.split(b"\r\n\r\n")[1])
    assert status == 200 and games["games"][0]["id"] == served.game
    assert ask(served.port, "/", method="POST")[0] == 501


@pytest.mark.parametrize(
    "path",
    [
        "/../server.py",
        "/..%2fserver.py",
        "/%2e%2e/server.py",
        "/..\\server.py",
        "/page/../../server.py",
        "//server.py",
        "/C:/Windows/win.ini",
        "C:/Windows/win.ini",
        "/index.html/../../saves.py",
        "/api/games/../../../roms/libbet.gb",
        "/api/games/GAME/../library.png",
        "/api/games/GAME/moments/../cover.png",
        "/api/games/GAME/moments/..%5ccover.png",
        "/api/games/nothing/cover.png",
        "/api/games/GAME/place.state",
    ],
)
def test_nothing_else_can_be_read(served, path):
    folder = served.library.data / served.game
    folder.mkdir(parents=True)
    for name in ("cover.png", "../library.png", "place.state"):
        (folder / name).write_bytes(b"secret")
    status, answer = ask(served.port, path.replace("GAME", served.game))
    assert status == 404 and b"secret" not in answer and len(answer) < 1500
    good = ask(served.port, f"/api/games/{served.game}/cover.png")
    assert good[0] == 200 and b"secret" in good[1]


def test_the_saves_of_a_game_can_be_listed_and_taken_away(served):
    folder, address = served.library.data / served.game, f"/api/games/{served.game}"
    empty = ask(served.port, f"{address}/saves")
    assert empty[0] == 200 and empty[1].endswith(b"\r\n\r\n[]")
    folder.mkdir(parents=True)
    names = {0: "battery", 1: "battery.1", 4: "battery.unfinished"}
    for number, name in names.items():
        (folder / f"{name}.sav").write_bytes(b"save %d" % number)
    (folder / "battery.json").write_text("{}")
    _, answer = ask(served.port, f"{address}/saves")
    listed = json.loads(answer.split(b"\r\n\r\n")[1])
    assert [one["n"] for one in listed] == [0, 4, 1]
    for number in names:
        status, answer = ask(served.port, f"{address}/saves/{number}.sav")
        assert status == 200 and answer.endswith(b"\r\n\r\nsave %d" % number)
        assert b'attachment; filename="libbet-and-the-magic-floor.sav"' in answer
    for name in ("2.sav", "7.sav", "10.sav", "json", "../battery.sav", ""):
        assert ask(served.port, f"{address}/saves/{name}")[0] == 404
    assert ask(served.port, "/api/games/nothing/saves")[0] == 404
    assert ask(served.port, f"{address}/saves", "Origin: http://evil.example")[0] == 403


@pytest.mark.parametrize("path", ["/", "/api/games", "/ws/GAME"])
def test_other_web_sites_are_refused(served, path):
    path, port = path.replace("GAME", served.game), served.port
    # A name that somebody else's DNS server points to this PC.
    for host in ("evil.example", f"evil.example:{port}", "127.0.0.1", "-"):
        assert ask(port, path, host=host)[0] in (400, 403), host
    assert ask(port, path, host=f"127.0.0.1:{port}|evil.example")[0] == 403
    for line in (
        "Origin: http://evil.example",
        "Origin: null",
        f"Origin: https://127.0.0.1:{port}",
        "Origin: http://127.0.0.1:1",
        "Sec-Fetch-Site: cross-site",
        "Sec-Fetch-Site: same-site",
    ):
        assert ask(port, path, line)[0] == 403, line


def test_a_game_only_talks_to_its_own_page(served):
    port, game = served.port, served.game
    for origin in ("http://evil.example", "http://127.0.0.1", "null"):
        assert Page(port, game, Origin=origin).status == 403
    assert ask(port, f"/ws/{game}", "Upgrade: websocket")[0] == 403  # no Origin
    assert Page(port, game, Host="evil.example").status == 403
    assert Page(port, game, Upgrade="h2c").status == 400
    assert Page(port, game, Sec_WebSocket_Version="8").status == 400
    name = f"localhost:{port}"
    page = Page(port, game, Host=name, Origin=f"http://{name}")
    assert page.status == 101
    page.say("hello")
    assert "hello" in page.read()["text"]


def test_messages_come_whole(served):
    page = Page(served.port, served.game)
    # In two parts with a ping in between, and one byte at a time.
    data = page.frame(1, b"\xc3", last=False) + page.frame(9, b"are you there")
    data += page.frame(0, b"\xa9", last=True)
    for at in range(len(data)):
        page.socket.sendall(data[at : at + 1])
    assert page.read() == {"type": "pong", "data": b"are you there"}
    assert page.read() == {"type": "said", "text": "é"}
    long = "x" * 60_000
    page.socket.sendall(page.frame(1, long.encode()) + page.frame(8, b"\x03\xe8"))
    assert page.read()["text"] == long
    assert page.read() is None and page.code == 1000


@pytest.mark.parametrize(
    "code, frame",
    [
        (1002, lambda page: page.frame(1, b"{}", masked=False)),
        (1002, lambda page: bytes([0x91]) + page.frame(1, b"{}")[1:]),
        (1002, lambda page: page.frame(3, b"")),
        (1002, lambda page: page.frame(0, b"no beginning")),
        (1002, lambda page: page.frame(9, b"", last=False)),
        (1002, lambda page: page.frame(9, b"x" * 126)),
        (1002, lambda page: page.frame(1, b"a", last=False) + page.frame(1, b"b")),
        (1003, lambda page: page.frame(2, b"binary")),
        (1007, lambda page: page.frame(1, b"\xff\xff")),
        (1009, lambda page: page.frame(1, b"x" * 70_000)),
        (1009, lambda page: b"\x81\xff" + b"\x7f" + b"\xff" * 7),
        (1009, lambda page: page.frame(1, b"x" * 40_000, last=False)
         + page.frame(0, b"x" * 40_000)),
    ],
)  # fmt: skip
def test_what_no_browser_sends_ends_the_connection(served, code, frame):
    page = Page(served.port, served.game)
    page.socket.sendall(frame(page))
    assert page.read() is None and page.code == code


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows allows this at all")
def test_no_other_program_can_take_the_port_as_well(served):
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", served.port))


def test_a_page_that_says_nothing_is_asked_and_then_given_up(served, monkeypatch):
    monkeypatch.setattr(server, "SILENCE", 0.3)
    page = Page(served.port, served.game)
    begun = time.monotonic()
    for _ in range(3):
        assert page.read()["type"] == "ping"
        page.socket.sendall(page.frame(10, b""))
    assert page.read()["type"] == "ping"
    assert page.read() is None and time.monotonic() - begun < 5


def test_a_port_is_only_used_once(served, shelf, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    folder = ["--roms", str(shelf.roms), "--data", str(shelf.data)]
    assert main([*folder, "--port", str(served.port)]) == 0
    assert "already running" in capsys.readouterr().out
    assert opened == [f"http://127.0.0.1:{served.port}/"]
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        assert main([*folder, "--port", str(port), "--no-browser"]) == 3
    text = capsys.readouterr().err
    assert f"port {port} cannot be used" in text and "--port" in text
    assert main(["--roms", str(shelf.roms / "nowhere")]) == 2


def test_an_installed_package_has_the_page_too():
    tomllib = pytest.importorskip("tomllib")
    text = (SOURCE.parent / "pyproject.toml").read_text(encoding="utf-8")
    tools = tomllib.loads(text)["tool"]["setuptools"]
    made = {
        ".".join(one.parent.relative_to(SOURCE).parts)
        for one in SOURCE.rglob("__init__.py")
    }
    assert made <= set(tools["packages"])
    files = [one for one in server.PAGE.rglob("*") if one.is_file()]
    patterns = tools["package-data"]["rewind_tree.player"]
    packed = {one for pattern in patterns for one in server.PAGE.parent.glob(pattern)}
    assert files and set(files) <= packed
    assert {one.suffix for one in files} <= server.KINDS.keys()


# --- Everything together --------------------------------------------------------------

LIBBET = "libbet-and-the-magic-floor-bc173e97"
needs_mgba = pytest.mark.skipif(
    not (ROOT / "cores/mgba/mgba_libretro.dll").is_file(),
    reason="the mGBA core is not downloaded",
)


class Running:
    """The command itself, in a process of its own."""

    def __init__(self, roms: Path, data: Path) -> None:
        command = [sys.executable, "-m", "rewind_tree.player", "--no-browser"]
        command += ["--port", "0", "--roms", str(roms), "--data", str(data)]
        self.process = subprocess.Popen(
            command,
            env={**os.environ, "PYTHONPATH": str(SOURCE)},
            stdout=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        line = self.process.stdout.readline()
        self.port = int(line.rstrip("/\n").rsplit(":", 1)[1])
        self.folder = data / LIBBET

    def page(self) -> Page:
        return Page(self.port, LIBBET)

    def close(self) -> None:
        self.process.kill()
        self.process.wait()
        self.process.stdout.close()


@pytest.fixture
def running(tmp_path):
    (tmp_path / "roms").mkdir()
    (tmp_path / "roms" / "libbet.gb").write_bytes(ROM.read_bytes())
    program = Running(tmp_path / "roms", tmp_path / "data")
    yield program
    program.close()
    wait_until_free(program.folder)


def wait_until_free(folder: Path) -> None:
    """Until no process has the game any more."""
    if folder.exists():
        Lock(folder, wait=15).close()


def wait_until_ended(folder: Path) -> None:
    """Until the process itself is gone. Windows moves no file that is still open, and
    its log is open from the beginning to the end."""
    wait_until_free(folder)
    end = time.monotonic() + 10
    while sys.platform == "win32":
        try:
            return os.replace(folder / "engine.log", folder / "ended.log")
        except PermissionError:
            assert time.monotonic() < end, "the process of the game is still there"
            time.sleep(0.1)


HANGING = """
import sys, time
from rewind_tree.player import engine

class Hanging:
    def __init__(self, *_):
        print("made", file=sys.stderr, flush=True)
        WHERE == "loading" and time.sleep(100)
    def begin(self): pass
    def run(self): WHERE == "playing" and time.sleep(100)
    def finish(self): time.sleep(100)

engine.Player, engine.LONG_WAIT = Hanging, 1
engine.main()
"""


@pytest.mark.parametrize("where", ["loading", "playing", "saving"])
def test_a_core_that_hangs_leaves_no_process_behind(where, tmp_path):
    about = json.dumps({"folder": str(tmp_path / "game")})
    process = subprocess.Popen(
        [sys.executable, "-c", HANGING.replace("WHERE", repr(where)), about],
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    )
    try:
        log, end = tmp_path / "game" / "engine.log", time.monotonic() + 20
        while not (log.exists() and "made" in log.read_text()):
            assert time.monotonic() < end
            time.sleep(0.05)
        assert process.poll() is None
        process.stdin.close()  # which is all that is seen of a server that dies
        assert process.wait(10) == 3
    finally:
        process.kill()
        process.wait()


def picture_head(data: bytes) -> tuple:
    return struct.unpack_from("<BBHHHI", data)


@needs_mgba
def test_libbet_is_played_rewound_and_resumed(running):
    page = running.page()
    ready = page.until("ready")
    assert (ready["width"], ready["height"], ready["system"]) == (160, 144, "GB")
    assert 59 < ready["fps"] < 60 and ready["resumed"] is False
    begun, frames, sound = time.monotonic(), [], 0
    page.say("keys", held=["start"])
    while time.monotonic() - begun < 2:
        message = page.read()
        if isinstance(message, bytes) and message[0] == 1:
            kind, back, width, height, zero, frame = picture_head(message)
            assert (back, width, height, zero) == (0, 160, 144, 0)
            assert len(message) == 12 + 160 * 144 * 4 and message[15::4].count(255)
            frames.append(frame)
        elif isinstance(message, bytes):
            kind, _, _, rate = struct.unpack_from("<BBHI", message)
            assert (kind, rate) == (2, 65536)
            sound += (len(message) - 8) / 4 / rate
    assert 100 < len(frames) < 135 and frames == sorted(frames)
    assert 1.8 < sound < 2.3
    page.say("rewind", on=True)
    page.until("status", lambda one: one["rewinding"])
    back = []
    while len(back) < 40:
        message = page.read()
        if isinstance(message, bytes) and message[0] == 1 and message[1] == 1:
            back.append(picture_head(message)[5])
    assert back == sorted(back, reverse=True) and back[0] - back[-1] == 39
    page.say("rewind", on=False)
    page.say("pause", on=True)
    status = page.until("status", lambda one: one["paused"] and not one["rewinding"])
    assert status["oldest"] <= status["frame"] < status["newest"]
    page.close()  # without a word, as when the browser is ended
    wait_until_free(running.folder)
    about = read_state(running.folder / "place.state")[1]
    assert abs(about["frame"] - status["frame"]) < 5
    page = running.page()
    assert page.until("ready")["resumed"] is True
    status = page.until("status")
    assert 0 <= status["frame"] - about["frame"] < 30
    # The page is loaded again somewhere else, and takes the game with it.
    other = running.page()
    reason = page.until("closed")["reason"]
    assert "another window" in reason and page.read() is None
    assert other.until("ready")["resumed"] is True


@needs_mgba
def test_the_game_is_saved_when_the_program_is_killed(running):
    """As when its window is closed or the program crashes."""
    page = running.page()
    page.until("status", lambda one: one["frame"] > 100)
    running.process.kill()
    running.process.wait()
    wait_until_ended(running.folder)
    assert read_state(running.folder / "place.state")[1]["frame"] > 100
    assert not list(running.folder.rglob("*.tmp"))


@needs_mgba
def test_the_game_is_saved_when_the_program_is_stopped(running):
    """Windows tells every program in the terminal, but the game must end in peace."""
    page = running.page()
    page.until("status", lambda one: one["frame"] > 100)
    stop = getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM)
    try:
        running.process.send_signal(stop)
    except OSError:
        pytest.skip("there is no terminal here")
    # The page takes nothing any more, as a tab that sleeps. Nobody waits for it.
    assert running.process.wait(8) == 0
    wait_until_ended(running.folder)
    assert read_state(running.folder / "place.state")[1]["frame"] > 100


@pytest.fixture
def host(tmp_path):
    """The server in this process, so that its game can be reached."""
    (tmp_path / "roms").mkdir()
    (tmp_path / "roms" / "libbet.gb").write_bytes(ROM.read_bytes())
    host = server.Server(Library(tmp_path / "roms", tmp_path / "data"), 0)
    thread = threading.Thread(target=host.serve_forever, args=(0.05,))
    thread.start()
    host.port, host.folder = host.server_address[1], tmp_path / "data" / LIBBET
    yield host
    host.shutdown()
    host.end()
    thread.join()


@needs_mgba
def test_a_sleeping_page_does_not_keep_the_game(host):
    page = Page(host.port, LIBBET)
    page.until("status", lambda one: one["frame"] > 30)
    time.sleep(1.5)  # until everything on the way to it is full
    begun = time.monotonic()
    assert Page(host.port, LIBBET).until("ready")["resumed"] is True
    assert time.monotonic() - begun < 8


@needs_mgba
def test_a_crash_of_the_emulator_is_told(host):
    page = Page(host.port, LIBBET)
    page.until("status", lambda one: one["frame"] > 60)
    host._session.process.kill()
    assert "stopped by itself" in page.until("error")["text"]
    assert page.read() is None
    wait_until_free(host.folder)
    assert Page(host.port, LIBBET).until("ready")


@needs_mgba
def test_a_game_in_another_player_is_left_alone(host, monkeypatch):
    host.folder.mkdir(parents=True)
    lock = Lock(host.folder)
    page = Page(host.port, LIBBET)
    assert "already open" in page.until("error")["text"]
    assert page.read() is None
    lock.close()


def test_a_game_that_cannot_be_played_says_why(host, tmp_path):
    path = tmp_path / "roms" / "libbet.gb"
    path.write_bytes(path.read_bytes()[:-100])
    name = host.library.games()[0].id
    assert "damaged" in Page(host.port, name).until("error")["text"]
    assert "no such game" in Page(host.port, "nothing").until("error")["text"]
    # And one that has been played here, but whose file was taken away.
    folder = tmp_path / "data" / "my-game-12345678"
    folder.mkdir(parents=True)
    (folder / "info.json").write_text('{"title": "My Game"}')
    text = Page(host.port, "my-game-12345678").until("error")["text"]
    assert "The file of My Game is not in" in text and "saves are kept" in text


# --- Going back exactly, with the real games ------------------------------------------

# By the code in the header. The last five are the owner's own files, if they are here.
GAMES = ("LIBBET", "BIG2SMALL", "BPRE", "BPEE", "CPUE", "IPGE", "IRBO")


def real_game(code: str) -> Path | None:
    for path in sorted((ROOT / "roms").rglob("*")):
        if path.suffix in (".gb", ".gba", ".nds") and read_header(path)[1] == code:
            return path
    return None


# mGBA does not keep all of its sound generators in a state. These bytes hold them.
SOUND = {
    "GB": [(0x38, 0xB0), (0x1E0, 0x260), (0x310, 0x340)],
    "GBA": [(0x130, 0x180), (0x2C4, 0x2C8), (0x380, 0x3A0)],
    "DS": [],
}


def replay(game: str, folder: str, frames: int = 900, back: int = 260) -> dict:
    """Play with some keys, rewind, and play the same keys again."""
    import random

    path = real_game(game)
    system = {".gb": "GB", ".gba": "GBA", ".nds": "DS"}[path.suffix]
    about = {"id": game, "title": game, "system": system, "mark": "", "rom": str(path)}
    about |= {"core": str(find_core(path)), "folder": folder}
    engine.GAME_BOY.speeds = ((0, 1),)
    said = Said()
    player = Player(about, said)
    player.begin()
    random = random.Random(4)
    keys, touches = [], []
    for number in range(frames):
        if number % 10 == 0:
            held = random.choice([0, 1, 1 << 3, 1 << 4, 1 << 5, 1 << 7, 1 << 8, 1 << 8])
            on = random.random() < 0.3
            touch = player._pointer(random.randrange(256), 90) if on else None
        keys.append(held)
        touches.append(touch)

    def play(numbers) -> None:
        for number in numbers:
            player.held, player.touch = keys[number], touches[number]
            player._tick()

    def state() -> np.ndarray:
        buffer = np.zeros(player.machine.state_size(), np.uint8)
        player.machine.save_into(buffer)
        return buffer

    def differ(one, two) -> list[int]:
        unlike = one != two
        for first, last in SOUND[system]:
            unlike[first:last] = False
        return np.flatnonzero(unlike).tolist()

    shown = {}
    said.picture = lambda pixels, frame, back: shown.setdefault(
        (frame, back), zlib.crc32(pixels.tobytes())
    )
    begin = player.frame
    play(range(frames - back))
    middle = state()
    play(range(frames - back, frames))
    end = state()
    player._answer({"type": "rewind", "on": True})
    while player.back.shown > begin + frames - back:
        player.deadline = time.perf_counter()
        player.back.tick()
    player._answer({"type": "rewind", "on": False})
    result = {"landed": differ(state(), middle)}
    first = {frame: value for (frame, back), value in shown.items() if not back}
    turned = {frame: value for (frame, back), value in shown.items() if back}
    result["backwards"] = len(turned)
    result["pictures"] = sum(first[frame] != turned[frame] for frame in turned)
    shown.clear()
    play(range(frames - back, frames))
    again = {frame: value for (frame, back), value in shown.items()}
    result["again"] = sum(first[frame] != again[frame] for frame in again)
    result["end"] = differ(state(), end)
    result["distinct"] = len(set(first.values()))
    player.finish()
    return result


@pytest.mark.parametrize("game", GAMES)
def test_going_back_is_exact(game, tmp_path):
    path = real_game(game)
    if path is None:
        pytest.skip("this game is not here")
    if not find_core_file(path).is_file():
        pytest.skip("its emulator core is not downloaded")
    # A core keeps global state, so every game gets a process of its own.
    done = subprocess.run(
        [sys.executable, __file__, game, str(tmp_path)],
        env={**os.environ, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.splitlines()[-1])
    assert result["backwards"] == 260 and result["distinct"] > 20
    assert result["again"] == 0
    # This intro mixes each picture into the next one, so the first one after
    # a state, which melonDS draws wrongly, shines through for a while.
    assert result["pictures"] == 0 or game == "IRBO"
    # A few bytes of melonDS can differ, see `engine.SYSTEMS`.
    most = 64 if path.suffix == ".nds" else 0
    assert len(result["landed"]) <= most and len(result["end"]) <= most, result


def find_core_file(rom: Path) -> Path:
    name = "melondsds" if rom.suffix == ".nds" else "mgba"
    return ROOT / "cores" / name / f"{name}_libretro.dll"


if __name__ == "__main__":
    kept = os.dup(1)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)  # some cores talk a lot
    answer = json.dumps(replay(*sys.argv[1:3]))
    os.write(kept, answer.encode() + b"\n")
    os._exit(0)
