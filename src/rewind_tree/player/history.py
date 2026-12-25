"""The last minutes of a game: machine states, and the keys pressed between them.

A state is kept as its difference from the one before, in pages of 256 bytes. This
works the same way forwards and backwards, so only the newest state is kept whole.
All the work on states is done by one thread, one job after the other, so that the
game goes on at an even pace meanwhile: numpy and zlib let other threads run.
"""

from __future__ import annotations

import threading
import zlib
from bisect import bisect_right
from concurrent.futures import Future, ThreadPoolExecutor
from typing import NamedTuple

import numpy as np

PAGE = 256


class Entry(NamedTuple):
    frame: int  # frames run before this state
    jump: bool  # it did not grow from the state before, as after loading a moment
    pages: np.ndarray | None  # which pages differ from the state before
    changes: bytes

    def bytes(self) -> int:
        return len(self.changes) + (0 if self.pages is None else self.pages.nbytes)


class Start(NamedTuple):
    """Where to begin to run frames again, and which of them to show."""

    frame: int
    state: np.ndarray
    first: int
    last: int
    lead: np.ndarray | None = None  # the state one frame before, if there is one


def _rows(state: np.ndarray) -> np.ndarray:
    return state.view(np.uint64).reshape(-1, PAGE // 8)


def difference(before: np.ndarray, after: np.ndarray) -> tuple[np.ndarray, bytes]:
    before, after = _rows(before), _rows(after)
    # Eight answers of one byte each are again read as one number.
    unlike = (before != after).view(np.uint64)
    pages = np.flatnonzero(np.bitwise_or.reduce(unlike, axis=1))
    changes = zlib.compress(before[pages] ^ after[pages], 1)
    return pages.astype(np.uint32), changes


def apply(state: np.ndarray, pages: np.ndarray, changes: bytes) -> None:
    """Turn a state into the one after it, or that one back into the first."""
    rows = np.frombuffer(zlib.decompress(changes), np.uint64)
    _rows(state)[pages] ^= rows.reshape(-1, PAGE // 8)


class History:
    """`warm` is the number of frames after a state whose picture is not right yet."""

    def __init__(self, size: int, most_bytes: int, most_frames: int, warm: int) -> None:
        self.size = size
        self._most_bytes, self._most_frames, self._warm = most_bytes, most_frames, warm
        self._entries: list[Entry] = []
        self._newest: np.ndarray | None = None
        self._here: np.ndarray | None = None  # a state somewhere in the history
        self._at = 0  # the frame of `_here`
        self._free: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._worker = ThreadPoolExecutor(1, "history")
        self.oldest = 0  # the first frame that can be reached
        self.bytes = 0

    # --- Buffers

    def buffer(self) -> np.ndarray:
        """Room for a state. Give it back: new memory is slow the first time."""
        with self._lock:
            if self._free:
                return self._free.pop()
        whole = np.zeros(-(-self.size // PAGE) * PAGE, np.uint8)
        return whole

    def give_back(self, buffer: np.ndarray) -> None:
        with self._lock:
            self._free.append(buffer)

    def part(self, buffer: np.ndarray) -> np.ndarray:
        """The buffer without the empty bytes at its end."""
        return buffer[: self.size]

    # --- What the game asks for

    def add(self, frame: int, buffer: np.ndarray, jump: bool = False) -> Future:
        """The history now owns the buffer."""
        if not self._entries and not self.oldest:
            self.oldest = frame
        return self._worker.submit(self._add, frame, buffer, jump)

    def cut(self, frame: int) -> Future:
        """Forget everything after a frame."""
        return self._worker.submit(self._cut, frame)

    def newest(self) -> Future:
        """A copy of the newest state: (frame, buffer)."""
        return self._worker.submit(self._copy_newest)

    def before(self, frame: int) -> Future:
        """How to show the frames before this one: a Start, or None at the oldest."""
        return self._worker.submit(self._before, frame)

    def reach(self, frame: int) -> Future:
        """How to get to exactly this frame: a Start whose last frame it is. If some
        states are only one frame apart, it begins at the second one of such a pair.
        """
        return self._worker.submit(self._reach, frame)

    def close(self) -> None:
        self._worker.shutdown(cancel_futures=True)

    # --- What the thread does

    def _frames(self) -> list[int]:
        return [entry.frame for entry in self._entries]

    def _add(self, frame: int, buffer: np.ndarray, jump: bool) -> None:
        if self._newest is None:
            entry = Entry(frame, True, None, b"")
        elif frame == self._entries[-1].frame:
            self.give_back(buffer)
            return
        else:
            entry = Entry(frame, jump, *difference(self._newest, buffer))
            self.give_back(self._newest)
        self._newest = buffer
        self._entries.append(entry)
        self.bytes += entry.bytes()
        while len(self._entries) > 2 and (
            self.bytes > self._most_bytes
            or frame - self._entries[1].frame >= self._most_frames
        ):
            self._drop_oldest()
        self.oldest = self._entries[0].frame

    def _drop_oldest(self) -> None:
        old, second = self._entries[:2]
        if self._here is not None and self._at == old.frame:
            self.give_back(self._here)
            self._here = None
        # Nothing comes before the second one now.
        self._entries[:2] = [Entry(second.frame, True, None, b"")]
        self.bytes -= old.bytes() + second.bytes()

    def _cut(self, frame: int) -> None:
        keep = bisect_right(self._frames(), frame)
        if keep == len(self._entries):
            return
        self._go(max(keep, 1) - 1)
        self._newest[:] = self._here
        for entry in self._entries[max(keep, 1) :]:
            self.bytes -= entry.bytes()
        del self._entries[max(keep, 1) :]

    def _copy_newest(self) -> tuple[int, np.ndarray]:
        buffer = self.buffer()
        buffer[:] = self._newest
        return self._entries[-1].frame, buffer

    def _go(self, index: int) -> None:
        """Bring `_here` to one of the entries, from there or from the newest."""
        frames = self._frames()
        at = frames.index(self._at) if self._here is not None else None
        if at is None or len(frames) - 1 - index < abs(at - index):
            if self._here is None:
                self._here = self.buffer()
            self._here[:] = self._newest
            at = len(frames) - 1
        while at > index:
            apply(self._here, self._entries[at].pages, self._entries[at].changes)
            at -= 1
        while at < index:
            at += 1
            apply(self._here, self._entries[at].pages, self._entries[at].changes)
        self._at = frames[index]

    def _start(self, index: int, first: int, last: int) -> Start:
        self._go(index)
        buffer = self.buffer()
        buffer[:] = self._here
        return Start(self._entries[index].frame, buffer, first, last)

    def _plan(self, last: int) -> tuple[int, int] | None:
        """The state from which to run up to a frame, and the first good picture."""
        index = bisect_right(self._frames(), last) - 1
        if index < 0:
            return None
        while (
            self._entries[index].frame > last - 1 - self._warm
            and not self._entries[index].jump
        ):
            index -= 1
        frame = self._entries[index].frame
        return None if frame >= last else (index, min(frame + 1 + self._warm, last))

    def _is_second(self, index: int) -> bool:
        """Whether this state and the one before it are a pair."""
        if index < 1 or self._entries[index].jump:
            return False
        return self._entries[index - 1].frame == self._entries[index].frame - 1

    def _before(self, frame: int) -> Start | None:
        last = frame - 1
        while last > self._entries[0].frame:
            if plan := self._plan(last):
                index, first = plan
                if self._is_second(index):
                    # Loading takes longer than some frames: do not do it a second
                    # time for the single picture between the two of a pair.
                    index, first = index - 1, first - 1
                return self._start(index, first, last)
            last -= 1  # that was a jump: nothing leads up to its picture
        return None

    def _reach(self, frame: int) -> Start:
        frame = max(frame, self._entries[0].frame)
        plan = self._plan(frame)
        if plan is None:
            return self._start(self._frames().index(frame), frame, frame)
        # A pair is at most a few entries back, if there are any pairs.
        for index in range(plan[0], max(plan[0] - 3, 0), -1):
            if self._entries[index].jump:
                break
            if self._is_second(index):
                lead = self._start(index - 1, 0, 0).state
                start = self._start(index, plan[1], frame)
                return start._replace(lead=lead)
        return self._start(*plan, frame)
