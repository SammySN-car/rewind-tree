"""What is kept of a game: its save file, the place where you stopped, and moments.

Every file is written whole or not at all. Only the game itself makes a new save
file, once it has finished saving: rewinding, or loading a moment, never touches the
one on the disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

OLDER = 3  # versions of the save file that are kept besides the newest
# Their numbers, from the newest to the oldest, if there is ever room for more.
SLOTS, UNFINISHED = (1, 2, 3, 5, 6, 7, 8, 9), 4
# A save is finished when all is quiet for QUIET seconds of the game: the memory, and
# the chip it is in. In five games that were measured, the longest break inside a save
# was 5 frames, and the longest save took 37 s. The memory alone can stay as it is for
# 13 s in the middle of a save, when a game writes the same bytes once more. So only if
# a core does not tell about the chip, or the chip never rests, the memory alone counts,
# after SURE seconds.
QUIET, SURE, ENDLESS = 1.5, 30, 120
STILL, LONGEST = 0.25, 1.4  # when to keep what is not finished yet
MOST_NAMES = 2000
MARK = b"RTS1"


class Damaged(Exception):
    """A file that this player wrote cannot be read any more."""


def write_whole(path: Path, *parts: bytes) -> None:
    """The whole file or none of it, also if the power goes off half way."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with part.open("wb") as file:
            for data in parts:
                file.write(data)
            file.flush()
            os.fsync(file.fileno())
        move(part, path)
    finally:
        part.unlink(missing_ok=True)


def move(old: Path, new: Path) -> None:
    for wait in (0.02, 0.1, 0.3, None):
        try:
            return os.replace(old, new)
        except PermissionError:  # a virus scanner is reading one of them
            if wait is None:
                raise
            time.sleep(wait)


def read_json(path: Path) -> dict:
    """A small file about a game. It is no loss if it is gone or damaged."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=1)
    write_whole(path, text.encode("utf-8"))


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# --- The save file ------------------------------------------------------------------


class SaveFile:
    """`battery.sav`: the memory that a cartridge keeps while the power is off.

    A game may take half a minute to save, and until then the memory is of no use. So
    this file only ever holds saves that are finished: see QUIET. Time is counted in
    frames of the game, as it stands still in a break and runs four times as fast at
    4x. What is not finished yet goes into
    `battery.unfinished.sav`, in case the PC breaks down just now.

    After a rewind the memory is either one that has been finished before, and then
    nothing is written, or one from the middle of a save, which the game may go on
    with. `battery.json` has the names of all memories that were finished, so that
    this is also known of a moment from last week.
    """

    def __init__(self, folder: Path, fps: float = 60) -> None:
        self.path = folder / "battery.sav"
        self.unfinished = folder / "battery.unfinished.sav"
        # A new file on its way: from the game, or an unfinished one that was chosen.
        self._new = folder / "battery.new.sav"
        self._chosen = folder / "battery.chosen.sav"
        self._notes = folder / "battery.json"
        self.quiet, self._sure = round(QUIET * fps), round(SURE * fps)
        self._still, self._longest = round(STILL * fps), round(LONGEST * fps)
        self._endless = round(ENDLESS * fps)
        self.pending = False  # the memory is newer than the file, but not finished
        self._seen: bytes | None = None
        self._chip: bytes | None = b""
        self._is_back = False  # the next look is the first one after going back
        # When the memory began to change, last changed, and was last written; and when
        # it or the chip was last busy.
        self._first = self._last = self._written = self._busy = 0
        self._is_kept = True  # in the unfinished file, as it is now
        notes = read_json(self._notes)
        names = notes.get("finished")
        self._finished = dict.fromkeys(names if isinstance(names, list) else [])
        # Some games use this memory all the time, and never leave it alone. Then the
        # file just follows it, and what was there before is kept once in a session.
        self.restless = notes.get("restless") is True
        self._follows = False
        self._is_ours = False  # the unfinished file is from what goes on now
        for new in (self._new, self._chosen):
            if new.is_file():
                self._put(new)  # the last time, something came in between
        self.data = self.path.read_bytes() if self.path.is_file() else None
        for path in (self.path, *map(self.older, SLOTS)):
            if path.is_file():
                self._finished[name_of(path.read_bytes())] = None

    def older(self, number: int) -> Path:
        return self.path.with_name(f"battery.{number}.sav")

    def mark(self) -> str | None:
        """Which save file this is, for the place where you stopped."""
        return hashlib.sha1(self.data).hexdigest() if self.data is not None else None

    # --- While the game runs. `at` is the number of frames played so far.

    def look(self, memory: bytes, at: int, chip: bytes | None = b"") -> bool:
        """Call this a few times a second. True if there is a new save file.

        `chip` changes while the game uses the chip of the memory, also if the bytes
        stay the same. It is None if nobody knows, and empty if there is no need: the
        chips of a GBA are erased before they are written, which shows.
        """
        if self._seen is None:
            self._seen, self._chip = memory, chip
        if self._is_back:
            self._chip, self._is_back = chip, False
        if memory != self._seen:
            self._seen, self._last, self._busy = memory, at, at
            self._is_kept = False
            if not self.pending:
                self.pending, self._first, self._written = True, at, at
        if chip != self._chip:
            self._chip, self._busy = chip, at
        if not self.pending:
            return False
        if self.left(at) <= 0:
            return self.finish(memory)
        if at - self._first >= self._endless and not self.restless:
            self.restless = True
            self._write_notes()
            return self.finish(memory)
        if not self._is_kept and (
            at - self._busy >= self._still or at - self._written >= self._longest
        ):
            self.keep_unfinished(memory)
            self._written, self._is_ours, self._is_kept = at, True, True
        return False

    def left(self, at: int) -> int:
        """For how many frames all must still stay as it is."""
        if self.restless:
            return self._longest - (at - self._first)
        sure = self._sure - (at - self._last)
        if self._chip is None:
            return sure
        return min(sure, self.quiet - (at - self._busy))

    def finish(self, memory: bytes) -> bool:
        """This memory is a whole save. After an error it is tried again."""
        is_new = memory != self.data
        if is_new and self._follows:
            write_whole(self.path, memory)
        elif is_new:
            write_whole(self._new, memory)
            self._put(self._new)
        self.data = memory
        self._follows = self.restless
        if not self.restless:
            self.know(memory)
        self.pending = False
        self.unfinished.unlink(missing_ok=True)
        return is_new

    def keep_unfinished(self, memory: bytes) -> None:
        """Beside the save file, until the next save is finished."""
        write_whole(self.unfinished, memory)
        self._is_ours = False

    def went_back(self, memory: bytes, at: int) -> None:
        """The machine now holds another memory, and has not written it just now."""
        self._seen, self._follows, self._is_back = memory, False, True
        self._first = self._last = self._written = self._busy = at
        self._is_kept = True
        self.pending = not self.restless and name_of(memory) not in self._finished
        if not self.pending and self._is_ours:
            self.unfinished.unlink(missing_ok=True)  # that save never happened

    def know(self, memory: bytes) -> None:
        """This memory is not from the middle of a save."""
        name = name_of(memory)
        if name not in self._finished or not self._notes.is_file():
            self._finished[name] = None
            self._write_notes()

    def left_over(self, place: Path) -> str | None:
        """When a save was made that the last session did not get to the end of, as the
        player or the PC broke down. None if the place that was kept is a later one."""
        try:
            when = self.unfinished.stat().st_mtime
            if place.is_file() and place.stat().st_mtime >= when:
                return None
            is_known = name_of(self.unfinished.read_bytes()) in self._finished
        except OSError:
            return None
        return None if is_known else as_text(when)

    def _write_notes(self) -> None:
        names = list(self._finished)[-MOST_NAMES:]
        write_json(self._notes, {"finished": names, "restless": self.restless})

    # --- Older versions

    def restore(self, data: bytes, when: float, unfinished: bool = False) -> None:
        """An older version becomes the present one, and that one an older version. The
        unfinished one can be chosen too. As nobody knows if it is any good, no other
        one goes for it: from then on there is room for one more."""
        if data != self.data:
            new = self._chosen if unfinished else self._new
            write_whole(new, data)
            os.utime(new, (when, when))
            self._put(new)
            self.data = data
            self.know(data)
        if unfinished and self.unfinished.is_file():
            if self.unfinished.read_bytes() == data:
                self.unfinished.unlink()

    def _put(self, new: Path) -> None:
        """Put a new file in its place, and the present file with the older ones.
        Wherever this ends too early, doing it once more completes it."""
        present = self.path.read_bytes() if self.path.is_file() else None
        data, first = new.read_bytes(), self.older(1)
        if present not in (None, data) and not (
            first.is_file() and first.read_bytes() == present
        ):
            # Only one version has to go: the one that is the new file, or the oldest.
            used = [slot for slot in SLOTS if self.older(slot).is_file()]
            most = max(OLDER, len(used) + (new == self._chosen))
            slots = SLOTS[:most]
            last = 0
            while last < most - 1:
                path = self.older(slots[last])
                if not path.is_file() or path.read_bytes() == data:
                    break
                last += 1
            for index in range(last, 0, -1):
                move(self.older(slots[index - 1]), self.older(slots[index]))
            when = self.path.stat().st_mtime
            write_whole(first, present)
            os.utime(first, (when, when))
        move(new, self.path)


def name_of(memory: bytes) -> str:
    return hashlib.sha1(memory).hexdigest()[:16]


def as_text(when: float) -> str:
    when = datetime.fromtimestamp(when, timezone.utc).astimezone()
    return when.isoformat(timespec="seconds")


def save_path(folder: Path, number: int) -> Path:
    name = {0: "", UNFINISHED: ".unfinished"}.get(number, f".{number}")
    return folder / f"battery{name}.sav"


def list_saves(folder: Path) -> list[dict]:
    """The save file, then one that was not finished, then the older versions."""
    found = []
    for number in (0, UNFINISHED, *SLOTS):
        try:
            when = save_path(folder, number).stat().st_mtime
        except OSError:
            continue
        one = {"n": number, "when": as_text(when), "unfinished": number == UNFINISHED}
        found.append(one)
    return found


# --- Machine states -----------------------------------------------------------------


def write_state(path: Path, state: np.ndarray, about: dict) -> None:
    data = zlib.compress(state, 1)
    about = {**about, "size": state.nbytes, "check": zlib.crc32(data)}
    head = json.dumps(about).encode()
    write_whole(path, MARK, len(head).to_bytes(4, "little"), head, data)


def _read_head(path: Path, file) -> dict:
    if file.read(4) != MARK:
        raise Damaged(f"{path} is damaged")
    size = int.from_bytes(file.read(4), "little")
    try:
        about = json.loads(file.read(min(size, 10_000)))
    except ValueError:
        raise Damaged(f"{path} is damaged") from None
    if not isinstance(about, dict) or not {"size", "check", "frame"} <= about.keys():
        raise Damaged(f"{path} is damaged")
    return about


def state_about(path: Path) -> dict:
    with path.open("rb") as file:
        return _read_head(path, file)


def read_state(path: Path) -> tuple[bytes, dict]:
    with path.open("rb") as file:
        about = _read_head(path, file)
        data = file.read()
    if zlib.crc32(data) != about["check"]:
        raise Damaged(f"{path} is damaged")
    state = zlib.decompress(data)
    if len(state) != about["size"]:
        raise Damaged(f"{path} is damaged")
    return state, about


class Moments:
    """Numbered states with a picture, in `moments/`. Numbers are not used again."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder / "moments"
        self.list: dict[int, dict] = {}
        for path in self.folder.glob("*.state"):
            if re.fullmatch(r"[1-9]\d{0,8}", path.stem):
                try:
                    self.list[int(path.stem)] = state_about(path)
                except (OSError, Damaged):
                    continue
        self._next = max(self.list, default=0) + 1

    def state(self, number: int) -> Path:
        return self.folder / f"{number}.state"

    def picture(self, number: int) -> Path:
        return self.folder / f"{number}.png"

    def add(self, state: np.ndarray, picture: bytes, about: dict, most: int) -> int:
        """Of the automatic ones only the newest `most` are kept."""
        number, self._next = self._next, self._next + 1
        write_whole(self.picture(number), picture)
        write_state(self.state(number), state, about)
        self.list[number] = about
        automatic = [n for n, one in sorted(self.list.items()) if one.get("auto")]
        for old in automatic[: max(0, len(automatic) - most)]:
            self.delete(old)
        return number

    def delete(self, number: int) -> None:
        self.state(number).unlink(missing_ok=True)
        self.picture(number).unlink(missing_ok=True)
        self.list.pop(number, None)


# --- One player at a time -----------------------------------------------------------


class Lock:
    """Held by the running game. The system lets go of it when the process ends,
    however that happens, so nothing has to be cleaned up by hand."""

    def __init__(self, folder: Path, wait: float = 0) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._file = (folder / "lock").open("ab")
        end = time.monotonic() + wait
        while not self._try():
            if time.monotonic() >= end:
                self._file.close()
                raise BlockingIOError("this game is open in another player")
            time.sleep(0.1)

    def _try(self) -> bool:
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def close(self) -> None:
        self._file.close()
