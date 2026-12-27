"""One running game, in a process of its own.

The server starts this program and talks to it through its standard input (one JSON
message per line, as they come from the page) and its standard output (see `send`).
When the input ends, also because the server or its window is gone, the game is saved
and the process stops. The rules are in the notes of `Player`.
"""

from __future__ import annotations

import base64
import faulthandler
import io
import json
import math
import os
import queue
import struct
import sys
import threading
import time
import traceback
import zlib
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from ..libretro import BUTTONS, Machine
from ..play import OPTIONS
from .history import History, Start
from .patches import KINDS, LARGEST, BadPatch, apply_patch
from .saves import (
    SLOTS,
    UNFINISHED,
    Damaged,
    Lock,
    Moments,
    SaveFile,
    list_saves,
    now,
    read_json,
    read_state,
    save_path,
    write_json,
    write_state,
    write_whole,
)

TEXT, BINARY = 1, 2
PICTURE, SOUND = 1, 2
MOST_BYTES = 280 << 20  # of history; the keys and small pictures come on top
MOST_SOUND = 65536  # samples a second
AHEAD = 10  # seconds that must be left behind before a moment is made of them
AUTOMATIC = 20  # such moments at most
THUMB_EVERY, THUMB_WIDTH = 5, 120  # seconds, pixels
LOOK_AHEAD = 15  # frames between two looks at the save memory while running ahead
MOST_AHEAD = 5  # seconds of the game to run ahead while closing
KEEP_EVERY = 30  # seconds between copies of the place where you are
LATE = 0.006  # seconds that a picture may come late while rewinding
LONG_WAIT = 20  # seconds for saving at the end before the process gives up


class System:
    """What differs between the kinds of game."""

    def __init__(self, spacing, pairs, minutes, warm, speeds, options) -> None:
        self.spacing = spacing  # frames between two states
        self.pairs = pairs  # whether each state is followed by one a frame later
        self.minutes = minutes  # of history at most
        self.warm = warm  # frames after loading that are not drawn right yet
        self.speeds = speeds  # of rewinding: (seconds held, frames per frame)
        self.options = options


FASTER = ((0, 1), (2, 2), (4, 4), (7, 8))
GAME_BOY = System(15, False, 20, 0, FASTER, {})
SYSTEMS = {
    "GB": GAME_BOY,
    "GBA": GAME_BOY,
    "DS": System(
        15,
        # A state of melonDS lacks some registers, such as those for dividing. If the
        # frame before it has just been run, they hold what they held at that time.
        True,
        10,
        1,  # the 3D picture is made one frame ahead and is not part of a state
        ((0, 1),),
        {
            **OPTIONS,
            "melonds_show_cursor": "disabled",
            # With it, replaying the same keys soon leads to other pictures.
            "melonds_jit_enable": "disabled",
        },
    ),
}


# --- Talking to the server ------------------------------------------------------------


class Outbox:
    """Sends in a thread of its own, so a slow page does not hold up the game."""

    def __init__(self, stream) -> None:
        self._stream = stream
        self._ready = threading.Condition()
        self._waiting: deque[tuple[int, bytes]] = deque()
        self._picture: bytes | None = None
        self._closed = False
        self.bytes = 0  # that wait, without the picture
        self._thread = threading.Thread(target=self._run, name="outbox", daemon=True)
        self._thread.start()

    def text(self, kind: str, **values) -> None:
        self._put(TEXT, json.dumps({"type": kind, **values}).encode())

    def sound(self, rate: int, samples: bytes) -> None:
        self._put(BINARY, struct.pack("<BBHI", SOUND, 0, 0, rate) + samples)

    def picture(self, pixels: np.ndarray, frame: int, back: bool) -> None:
        """A picture that is still waiting is dropped for the new one."""
        height, width = pixels.shape
        head = struct.pack(
            "<BBHHHI", PICTURE, back, width, height, 0, frame & 0xFFFFFFFF
        )
        with self._ready:
            self._picture = head + pixels.tobytes()
            self._ready.notify()

    def _put(self, kind: int, data: bytes) -> None:
        with self._ready:
            self._waiting.append((kind, data))
            self.bytes += len(data)
            self._ready.notify()

    def close(self, wait: float = 3) -> None:
        with self._ready:
            self._closed = True
            self._ready.notify()
        self._thread.join(wait)

    def _run(self) -> None:
        while True:
            with self._ready:
                while not self._waiting and self._picture is None:
                    if self._closed:
                        return
                    self._ready.wait()
                if self._waiting:
                    kind, data = self._waiting.popleft()
                    self.bytes -= len(data)
                else:
                    kind, data, self._picture = BINARY, self._picture, None
            try:
                self._stream.write(struct.pack("<IB", len(data), kind))
                self._stream.write(data)
                self._stream.flush()
            except (OSError, ValueError):
                self._stream = io.BytesIO()  # the server is gone; the game is saved


# --- The machine and what a core needs ----------------------------------------------

GBA_STATE, GB_STATE = 0x61000, 0x11800  # sizes in mGBA, before its extra blocks
SAVE_BLOCK = 2  # mGBA's number for the battery memory


def saved_memory(state: np.ndarray) -> bytes | None:
    """The battery memory inside a state of mGBA.

    After a state has been loaded, the game writes to a new copy of this memory, and
    the one that the core shows to the outside stays as it was. Only a new state has
    the truth.
    """
    data = memoryview(state)
    base = GBA_STATE if len(data) > GBA_STATE else GB_STATE
    for at in range(base, min(base + 16 * 16, len(data) - 15), 16):
        tag, size, offset = struct.unpack_from("<IiQ", data, at)
        if tag == 0:
            break
        if tag == SAVE_BLOCK and 0 < size and offset + size <= len(data):
            return bytes(data[offset : offset + size])
    return None


CART_BLOCK, CART_START = b"NDCS", 39  # in a state of melonDS, up to the save memory
CHIP = 10  # bytes: position, command, address, status


def save_chip(state: np.ndarray, size: int) -> int | None:
    """Where a state of melonDS has the registers of the chip with the save memory.

    They follow that memory, and its length comes before it. The address moves on with
    every byte that a game reads or writes there, and stands still otherwise.
    """
    data = state.tobytes()
    at = data.rfind(CART_BLOCK)
    while at >= 0:
        if _is_save_memory(state, at + CART_START, size):
            return at + CART_START + 4 + size
        at = data.rfind(CART_BLOCK, 0, at)
    return None


def _is_save_memory(state: np.ndarray, at: int, size: int) -> bool:
    head = state[at - CART_START : at - CART_START + 8].tobytes()
    block = int.from_bytes(head[4:], "little")
    return (
        head[:4] == CART_BLOCK
        and state[at : at + 4].tobytes() == size.to_bytes(4, "little")
        and block >= CART_START + 4 + size + CHIP
    )


def _bcd(value: int) -> int:
    return value // 10 << 4 | value % 10


def set_ds_clock(state: np.ndarray, seconds: float) -> bool:
    """Put the clock inside a DS state to the time of this PC.

    The clock is part of the machine and stands still while the game is closed. The
    block begins with its name and size, and the date is 46 bytes after that start.
    """
    data = state.tobytes()
    at = data.rfind(b"RTC.")
    if at < 0 or len(data) < at + 53:
        return False
    old = data[at + 46 : at + 53]
    year, month, day, weekday, hour, minute, second = old
    fits = (
        all(byte & 15 < 10 for byte in (year, month, day, minute, second))
        and 1 <= month <= 0x12
        and 1 <= day <= 0x31
        and weekday < 7
        and hour & 0x3F <= 0x23
        and max(minute, second) < 0x60
    )
    if not fits:
        return False
    time_now = time.localtime(seconds)
    whole_day = data[at + 44] & 2  # else the clock counts to twelve twice
    afternoon = 0x40 if time_now.tm_hour >= 12 else 0
    hours = time_now.tm_hour if whole_day else time_now.tm_hour % 12
    new = (
        _bcd(time_now.tm_year % 100),
        _bcd(time_now.tm_mon),
        _bcd(time_now.tm_mday),
        (time_now.tm_wday + 1) % 7,
        _bcd(hours) | afternoon,
        _bcd(time_now.tm_min),
        _bcd(min(time_now.tm_sec, 59)),
    )
    state[at + 46 : at + 53] = new
    return True


def png(pixels: np.ndarray, width: int | None = None) -> bytes:
    height, wide = pixels.shape
    image = Image.frombytes("RGBA", (wide, height), pixels.tobytes()).convert("RGB")
    if width and width < wide:
        image = image.resize((width, height * width // wide), Image.Resampling.BOX)
    file = io.BytesIO()
    image.save(file, "PNG", compress_level=6)
    return file.getvalue()


def turned_round(sound: bytes) -> bytes:
    return np.frombuffer(sound, np.int32)[::-1].tobytes()  # left and right stay


class Row:
    """What went into one frame."""

    __slots__ = ("held", "touch", "clock")

    def __init__(self, held: int, touch: tuple[int, int] | None, clock: int) -> None:
        self.held, self.touch, self.clock = held, touch, clock


class Shown:
    """A frame that was shown, or that is ready to be shown while rewinding."""

    __slots__ = ("frame", "pixels", "sound")

    def __init__(self, frame: int, pixels: np.ndarray, sound: bytes) -> None:
        self.frame, self.pixels, self.sound = frame, pixels, sound


# --- The game -----------------------------------------------------------------------


class Stop(Exception):
    """The game cannot go on. The message is for the player."""


class Player:
    """The game loop.

    `frame` is where the machine is, `newest` the end of the history. They differ
    after a rewind or a jump on the timeline, until the game goes on from there.

    Rewinding goes to an older state, plays its frames again with the recorded keys,
    and shows them last one first. The last two seconds are kept ready, so that it
    begins at once.
    """

    def __init__(self, game: dict, outbox: Outbox, machine: Machine | None = None):
        self.game, self.outbox = game, outbox
        self.folder = Path(game["folder"])
        self.system = SYSTEMS[game["system"]]
        self.inbox: queue.SimpleQueue = queue.SimpleQueue()
        self.is_mgba = game["system"] != "DS"
        self.clock = int(time.time())
        self.moments = Moments(self.folder)
        self.machine = machine or self._machine()
        self.fps, self.rate = self.machine.timing()
        self.save_file = SaveFile(self.folder, self.fps)
        self.empty: bytes | None = None  # the save memory of a new cartridge
        self.left_saving = False  # the newest frame is in or just after a save
        self.fold = max(1, math.ceil(self.rate / MOST_SOUND))
        self.disk = ThreadPoolExecutor(1, "disk")
        self.stopping = threading.Event()
        self.held, self.touch = 0, None
        self.paused = self.rewinding = False
        self.speed, self.sound_on = 1, True
        self.rows: list[Row] = []  # rows[i] leads from frame first_row + i to the next
        self.frame = self.newest = self.first_row = 0
        self.last_state = 0  # the frame of the newest state
        self.pair_next = False
        self.recent: deque[Shown] = deque(maxlen=round(2 * self.fps))
        self.pixels: np.ndarray | None = None  # what is on the screen
        self.newest_pixels: np.ndarray | None = None
        self.thumbs: list[int] = []  # their frames
        self.played = 0  # frames of play in this session
        self.next_keep = 0.0
        self.chip_at: int | None = None  # see `save_chip`; -1 if this core has none
        self.keeping: Future | None = None
        self.deadline = 0.0
        self.told: tuple | None = None
        self.told_at = 0.0
        self.warned = False
        self.complained = -math.inf
        self.info: dict = read_json(self.folder / "info.json")
        self.back = Rewind(self)

    def _machine(self) -> Machine:
        core = Path(self.game["core"])
        work = self.folder / "core"
        work.mkdir(parents=True, exist_ok=True)
        try:
            machine = Machine(
                core,
                Path(self.game["rom"]),
                self.system.options,
                work,
                apply_options=True,
            )
        except (RuntimeError, OSError) as error:
            raise Stop(
                "The emulator cannot open this game. The file may be damaged. "
                f"({error})"
            ) from None
        if self.is_mgba:
            machine.use_clock(lambda: self.clock)
        return machine

    # --- Beginning and end

    def begin(self) -> None:
        """Resume where the game was closed, or switch it on."""
        self.machine.want_sound = self.machine.want_pixels = True
        if self.save_file.data is not None:
            self.machine.set_battery(self.save_file.data)
        # The core finishes setting itself up on its first frames.
        for _ in range(2):
            self.machine.step(0, None)
        self.history = History(
            self.machine.state_size(),
            MOST_BYTES,
            round(self.system.minutes * 60 * self.fps),
            self.system.warm,
        )
        if self.save_file.data is None:
            self.empty = self._battery()
        self._is_finished()
        left_over = self.save_file.left_over(self.folder / "place.state")
        resumed = self._resume()
        self.machine.sound()
        self.first_row = self.newest = self.last_state = self.frame
        self.pixels = self.newest_pixels = self._peek()
        memory = self._battery()
        self._went_back(memory)
        if self.save_file.pending:
            left_over = None  # the game is still in that save, and goes on with it
        if resumed:
            self._compare_saves(memory)
        if self.is_mgba and self.machine.battery() and memory is None:
            self.say(
                "This version of mGBA hides the save memory. Saves inside the game "
                "are not written to a file; use moments."
            )
        self._remember(jump=True)
        height, width = self.pixels.shape
        self.outbox.text(
            "ready",
            title=self.game["title"],
            system=self.game["system"],
            width=width,
            height=height,
            fps=round(self.fps, 4),
            resumed=resumed,
            unfinished=left_over,
        )
        if left_over:
            self.say(
                "Last time the player was stopped before your newest save was known to "
                "be whole, so the game goes on from before it. That save is kept, and "
                "you can start from it."
            )
        self._show(self.pixels)
        self._tell_moments()
        self._thumb()
        self._write_info()

    def _resume(self) -> bool:
        path = self.folder / "place.state"
        if not path.is_file():
            return False
        try:
            state, about = read_state(path)
            buffer = self._as_buffer(state, about)
            if about.get("save") != self.save_file.mark():
                # The save file is newer, after a crash or because it was put there.
                self._keep_as_moment(path)
                path.unlink()
                self.frame = int(about["frame"]) + 1
                self.say(
                    "The save file is newer than the place where you stopped, so the "
                    "game starts from it. That place is kept as a moment."
                )
                return False
            if not self.is_mgba:
                set_ds_clock(self.history.part(buffer), time.time())
            self.machine.load_from(self.history.part(buffer))
            if not about.get("saves"):
                self._is_finished()
        except (Damaged, OSError, RuntimeError, ValueError) as error:
            print(f"cannot resume: {error}", file=sys.stderr)
            aside = path.with_name(f"place.{int(time.time())}.old")
            os.replace(path, aside)
            self._switch_on()  # the machine may have read a part of it
            self.say(
                f"The place where you stopped cannot be opened: {error}. The game "
                f"starts from its save file; the place is kept as {aside.name}."
            )
            return False
        self.frame = int(about["frame"])
        return True

    def _as_buffer(self, state: bytes, about: dict) -> np.ndarray:
        if about.get("game", self.game["mark"]) != self.game["mark"]:
            raise Damaged("it was made before the patch or the game was changed")
        if len(state) != self.history.size:
            raise Damaged("it was made by another version of the emulator")
        buffer = self.history.buffer()
        self.history.part(buffer)[:] = np.frombuffer(state, np.uint8)
        return buffer

    def _keep_as_moment(self, path: Path) -> None:
        state, about = read_state(path)
        cover = self.folder / "cover.png"
        picture = (
            cover.read_bytes()
            if cover.is_file()
            else png(np.zeros((144, 160), np.uint32))
        )
        wanted = ("frame", "when", "game", "saves")
        about = {key: about[key] for key in wanted if key in about}
        self.moments.add(np.frombuffer(state, np.uint8), picture, about, AUTOMATIC)

    def finish(self) -> None:
        """Save everything. The game also ends here when the page is gone."""
        if self.rewinding:
            self._stop_rewinding()
        if self.frame < self.newest:
            self._drop_later()
        self.disk.shutdown(wait=True)
        # With a core that hides the chip, seeing the end of a save takes too long here.
        # Nothing is lost: the place is kept, and the game goes on from there.
        self._finish_saving(most=round(MOST_AHEAD * self.fps))
        self._keep_unfinished()
        state = self.history.part(self.history.buffer())
        self.machine.save_into(state)
        self._try_disk(lambda: self._write_place(state, self.frame))
        self._try_disk(self._write_cover)
        self._write_info()
        self.history.close()

    # --- The loop

    def run(self) -> None:
        self.deadline = time.perf_counter()
        while not self.stopping.is_set():
            idle = self.paused and not self.rewinding
            self._read_inbox(wait=0.25 if idle else 0)
            if self.stopping.is_set():
                break
            if self.paused and not self.rewinding:
                self._status()
                self.deadline = time.perf_counter()
                continue
            self._wait()
            if self.rewinding:
                self.back.tick()
            elif self.outbox.bytes < 2 * self.rate * 4 / self.fold:
                self._tick()
            # Otherwise the page is not taking the sound: wait for it.
            self._status()

    def _wait(self) -> None:
        self.deadline += 1 / self.fps
        left = self.deadline - time.perf_counter()
        if left < -0.1:  # too far behind to catch up
            self.deadline -= left
        while left > 0:
            time.sleep(left if left > 0.002 else 0)
            left = self.deadline - time.perf_counter()

    def _tick(self) -> None:
        if self.frame < self.newest:
            self._drop_later()
        self.clock = int(time.time())
        for left in range(self.speed - 1, -1, -1):
            self.machine.want_pixels = not left
            row = Row(self.held, self.touch, self.clock)
            self.rows.append(row)
            self.machine.step(row.held, row.touch)
            self.frame += 1
        self.newest = self.frame
        self.played += self.speed
        sound = self._sound()
        self.pixels = self.newest_pixels = self.machine.pixels()
        if self.speed == 1:
            if self.sound_on and sound:
                self.outbox.sound(round(self.rate / self.fold), sound)
            self.recent.append(Shown(self.frame, self.pixels, sound))
        self._show(self.pixels)
        since = self.frame - self.last_state
        if since >= self.system.spacing:
            self._remember(look=True)
            self.pair_next = self.system.pairs
        elif since == 1 and self.pair_next:
            self._remember()
            self.pair_next = False
        at = time.monotonic()
        if at >= self.next_keep:
            self._keep(at)
        if not self.thumbs or self.frame - self.thumbs[-1] >= THUMB_EVERY * self.fps:
            self._thumb()

    def _sound(self) -> bytes:
        """Sound since the last call. The one of a Game Boy has too many samples."""
        sound = self.machine.sound()
        if self.fold == 1:
            return sound
        parts = np.frombuffer(sound, np.int16)
        parts = parts[: len(parts) // (2 * self.fold) * 2 * self.fold]
        folded = parts.reshape(-1, self.fold, 2).mean(axis=1)
        return folded.astype(np.int16).tobytes()

    def _show(self, pixels: np.ndarray, frame: int | None = None) -> None:
        frame = self.frame if frame is None else frame
        self.outbox.picture(pixels, frame, self.rewinding)

    def _peek(self) -> np.ndarray:
        """A picture of the machine as it is. The state stays the same."""
        buffer = self.history.buffer()
        state = self.history.part(buffer)
        self.machine.save_into(state)
        self.machine.want_pixels = True
        for _ in range(1 + self.system.warm):
            self.machine.step(0, None)
        self.machine.load_from(state)
        self.machine.sound()
        self.history.give_back(buffer)
        return self.machine.pixels()

    # --- History

    def _remember(self, jump: bool = False, look: bool = False) -> None:
        """Add the machine as it is now to the history."""
        buffer = self.history.buffer()
        self.machine.save_into(self.history.part(buffer))
        if look:
            self._look_at_battery(self.history.part(buffer))
        self.history.add(self.frame, buffer, jump)
        self.last_state = self.frame
        drop = self.history.oldest - self.first_row
        if drop > 3600:  # not at every frame: this moves the whole list
            del self.rows[:drop]
            self.first_row += drop
        while len(self.thumbs) > 1 and self.thumbs[0] < self.history.oldest:
            del self.thumbs[0]

    def _drop_later(self) -> None:
        """The game goes on from an older frame: forget what came after it."""
        if self.left_saving:
            self._finish_newest_save()
        if (self.newest - self.frame) / self.fps > AHEAD:
            picture, newest = self.newest_pixels, self.history.newest()
            told = "The point you came from is kept as a moment."
            self._make_moment(newest, picture, auto=True, told=told)
        self.history.cut(self.frame)
        del self.rows[self.frame - self.first_row :]
        self.thumbs = [one for one in self.thumbs if one <= self.frame]
        self.newest = self.frame
        self._remember()

    def replay(self, start: Start) -> None:
        self.machine.load_from(self.history.part(start.state))
        self.machine.sound()
        self.history.give_back(start.state)

    def replay_frame(self, frame: int, draw: bool) -> None:
        """From this frame to the next, as it was played."""
        row = self.rows[frame - self.first_row]
        self.clock = row.clock
        self.machine.want_pixels = draw
        self.machine.step(row.held, row.touch)

    def _go_to(self, frame: int) -> None:
        """Put the machine at a frame of the history."""
        start = self.history.reach(frame).result()
        if start.lead is not None:
            self.replay(start._replace(state=start.lead))
            self.replay_frame(start.frame - 1, draw=False)
        self.replay(start)
        for at in range(start.frame, start.last):
            self.replay_frame(at, draw=at == start.last - 1)
        self.machine.sound()
        self.frame = start.last
        self.pixels = (
            self.machine.pixels() if start.frame < start.last else self._peek()
        )
        self._arrived()

    def _arrived(self) -> None:
        """The machine is now somewhere else, and so is its battery memory."""
        self.recent.clear()
        memory = self._battery()
        self._went_back(memory)
        self._compare_saves(memory)
        self.deadline = time.perf_counter()

    def _compare_saves(self, memory: bytes | None) -> None:
        saved = self.save_file.data
        if self.save_file.pending:
            return  # it is in the middle of a save, or just after one
        if saved is not None and memory != saved and not self.warned:
            self.warned = True
            self.say(
                "You are now before your last save in the game. The save file still "
                "has it, until you save in the game again."
            )
        elif memory == saved:
            self.warned = False

    def _leave_newest(self) -> None:
        """Before going back: the newest point must be a state, too, and what the
        game has saved must be in the file."""
        if self.frame == self.newest:
            if self.last_state != self.frame:
                self._remember()
            self._look_at_battery()
            self.left_saving = self.save_file.pending

    # --- Rewinding

    def _start_rewinding(self) -> None:
        if not self.rewinding:
            self._leave_newest()
            self.rewinding = True
            self.back.start()

    def _stop_rewinding(self) -> None:
        if self.rewinding:
            self.rewinding = False
            ready = self.back.stop()
            if self.back.shown != self.frame or self.back.moved:
                self._go_to(self.back.shown)
                # So that going back again begins at once, too.
                self.recent.extend(ready)
            self._show(self.pixels)

    # --- Saving

    def _battery(self) -> bytes | None:
        if not self.is_mgba:
            return self.machine.battery() or None
        buffer = self.history.buffer()
        state = self.history.part(buffer)
        self.machine.save_into(state)
        memory = saved_memory(state)
        self.history.give_back(buffer)
        return memory

    def _insert_battery(self) -> None:
        data = self.save_file.data
        if data is None:  # a new cartridge; mGBA only shows its memory once it is used
            data = self.empty or b"\xff" * len(self._battery() or b"")
        if data:
            self.machine.set_battery(data)

    def _save_memory(self, state=None) -> tuple[bytes | None, bytes | None]:
        """The memory, and what `SaveFile.look` wants to know of its chip."""
        buffer = None
        if state is None:
            buffer = self.history.buffer()
            state = self.history.part(buffer)
            self.machine.save_into(state)
        if self.is_mgba:
            memory, chip = saved_memory(state), b""
        else:
            memory, chip = self.machine.battery() or None, None
            size = len(memory or b"")
            at = self.chip_at
            if at is None or (
                at > 0 and not _is_save_memory(state, at - size - 4, size)
            ):
                at = self.chip_at = save_chip(state, size) or -1
            if at > 0:
                chip = state[at : at + CHIP].tobytes()
        if buffer is not None:
            self.history.give_back(buffer)
        return memory, chip

    def _look_at_battery(self, state: np.ndarray | None = None) -> None:
        memory, chip = self._save_memory(state)
        if memory is not None:
            self._try_disk(lambda: self._look(memory, chip))

    def _look(self, memory: bytes, chip: bytes | None) -> None:
        if self.save_file.look(memory, self.played, chip):
            self.next_keep = 0  # the place belongs to a save file
            self.warned = False

    def _went_back(self, memory: bytes | None) -> None:
        if memory is not None:
            self._try_disk(lambda: self.save_file.went_back(memory, self.played))

    def _is_finished(self) -> None:
        """What the machine holds now is not from the middle of a save."""
        memory = self._battery()
        if memory is not None:
            self._try_disk(lambda: self.save_file.know(memory))

    def _finish_saving(self, most: float = math.inf) -> None:
        """The game is left here, perhaps right after it has said "saved". A save counts
        when its memory stays as it is for a while: see by running a little ahead.
        """
        self._look_at_battery()
        if not self.save_file.pending or self.save_file.left(self.played) > most:
            return
        here = self.history.buffer()
        self.machine.save_into(self.history.part(here))
        self.machine.want_pixels = False
        memory = self._battery()
        if self.save_file.restless or self._stays_quiet():
            self._try_disk(lambda: self.save_file.finish(memory))
        self.machine.load_from(self.history.part(here))
        self.machine.sound()
        self.history.give_back(here)

    def _stays_quiet(self) -> bool:
        """Run on until the save counts as finished. Right after its last byte a game
        may still read it for a moment, but not longer."""
        (memory, chip), late = self._save_memory(), False
        left = self.save_file.left(self.played)
        while left > 0:
            for _ in range(LOOK_AHEAD):
                self.machine.step(0, None)
            left -= LOOK_AHEAD
            seen = self._save_memory()
            if seen[0] != memory or (seen[1] != chip and late):
                return False
            if seen[1] != chip:
                chip, late, left = seen[1], True, self.save_file.quiet
        return True

    def _finish_newest_save(self) -> None:
        """The same for the newest frame, which is about to be forgotten."""
        self.left_saving = False
        here = self.history.buffer()
        self.machine.save_into(self.history.part(here))
        _, newest = self.history.newest().result()
        self.machine.load_from(self.history.part(newest))
        self._went_back(self._battery())
        self._finish_saving()
        self.machine.load_from(self.history.part(here))
        self.machine.sound()
        self.history.give_back(newest)
        self.history.give_back(here)
        self._went_back(self._battery())

    def _keep_unfinished(self) -> bool:
        """What the game was still writing goes beside the save file."""
        if not self.save_file.pending:
            return False
        memory = self._battery()
        self._try_disk(lambda: self.save_file.keep_unfinished(memory))
        return True

    def _try_disk(self, write) -> None:
        try:
            write()
        except OSError as error:
            print(f"cannot save: {error}", file=sys.stderr)
            if time.monotonic() - self.complained > 20:
                self.complained = time.monotonic()
                self.say(f"Your save could not be written: {error}. It is tried again.")

    def _keep(self, at: float) -> None:
        """Now and then keep the place, for when the PC or this program breaks down."""
        if self.keeping and not self.keeping.done():
            return
        self.next_keep = at + KEEP_EVERY
        newest, mark = self.history.newest(), self.save_file.mark()

        def write() -> None:
            frame, buffer = newest.result()
            self._write_place(self.history.part(buffer), frame, mark)
            self.history.give_back(buffer)

        self.keeping = self._later(write)
        self._later(self._write_info)
        self._later(self._write_cover)

    def _write_place(self, state: np.ndarray, frame: int, mark=False) -> None:
        mark = self.save_file.mark() if mark is False else mark
        about = {"frame": frame, "when": now(), "save": mark, "game": self.game["mark"]}
        about["saves"] = True  # there may be an unfinished one in it
        write_state(self.folder / "place.state", state, about)

    def _write_cover(self) -> None:
        if self.pixels is not None:
            write_whole(self.folder / "cover.png", png(self.pixels))

    def _write_info(self) -> None:
        before = int(self.info.get("seconds_played", 0))
        info = {
            "title": self.game["title"],
            "last_played": now(),
            "seconds_played": before + round(self.played / self.fps),
        }
        self._try_disk(lambda: write_json(self.folder / "info.json", info))

    def _later(self, work) -> Future:
        """Do it in the thread for the disk, and say so if it fails."""

        def run() -> None:
            try:
                work()
            except Exception as error:
                print(f"cannot write: {error!r}", file=sys.stderr)
                self.say(f"Something could not be written: {error}")

        return self.disk.submit(run)

    # --- Moments

    def _make_moment(
        self, state: Future | np.ndarray, pixels, auto: bool, told: str = ""
    ) -> None:
        """`told` is said when it is safely written."""
        frame, when = self.newest if isinstance(state, Future) else self.frame, now()

        def write() -> None:
            buffer = state.result()[1] if isinstance(state, Future) else state
            mark = self.game["mark"]
            about = {"frame": frame, "when": when, "auto": auto, "game": mark}
            about["saves"] = True  # there may be an unfinished one in it
            part = self.history.part(buffer)
            self.moments.add(part, png(pixels), about, AUTOMATIC)
            self.history.give_back(buffer)
            self._tell_moments()
            if told:
                self.say(told)

        self._later(write)

    def _save_moment(self, auto: bool = False, told: str = "") -> None:
        buffer = self.history.buffer()
        self.machine.save_into(self.history.part(buffer))
        self._make_moment(buffer, self.pixels, auto, told)

    def _load_moment(self, number: int) -> None:
        # A moment that was made just now is still on its way to the disk.
        self.disk.submit(lambda: None).result()
        try:
            state, about = read_state(self.moments.state(number))
            buffer = self._as_buffer(state, about)
        except (OSError, Damaged) as error:
            self.say(f"This moment cannot be opened: {error}")
            return
        self._jump()
        if not self.is_mgba:
            set_ds_clock(self.history.part(buffer), time.time())
        before = self.history.buffer()
        self.machine.save_into(self.history.part(before))
        try:
            self.machine.load_from(self.history.part(buffer))
        except RuntimeError as error:
            self.machine.load_from(self.history.part(before))
            self.say(f"This moment cannot be opened: {error}")
            return
        finally:
            self.history.give_back(before)
            self.history.give_back(buffer)
        if not about.get("saves"):
            self._is_finished()
        self._landed_after_jump()

    def _jump(self) -> None:
        """Before the machine becomes one that did not grow from the last frame."""
        self._leave_newest()
        if self.frame < self.newest:
            self._drop_later()
        self._finish_saving()

    def _landed_after_jump(self) -> None:
        self.rows.append(Row(0, None, self.clock))  # nobody plays this one
        self.frame += 1
        self.newest = self.frame
        self.pixels = self.newest_pixels = self._peek()
        self._arrived()
        self._remember(jump=True)
        self._show(self.pixels)
        self._thumb()

    def _delete_moment(self, number: int) -> None:
        def delete() -> None:
            self.moments.delete(number)
            self._tell_moments()

        self._later(delete)

    def _tell_moments(self) -> None:
        address = f"/api/games/{self.game['id']}/moments"
        moments = [
            {
                "n": number,
                "frame": one["frame"],
                "when": one.get("when"),
                "picture": f"{address}/{number}.png",
                "auto": bool(one.get("auto")),
            }
            for number, one in sorted(self.moments.list.items())
        ]
        self.outbox.text("moments", list=moments)

    def _restart(self) -> None:
        """The power button. It starts from the save file, as a cartridge would."""
        self._jump()
        told = (
            "The game had not finished saving, so it starts from the last save "
            "that was finished. The place you left is kept as a moment."
        )
        self._save_moment(auto=True, told=told if self.save_file.pending else "")
        self._keep_unfinished()
        self._switch_on()
        self._landed_after_jump()

    def _restore(self, number: int, listed: object = None) -> None:
        """An older save becomes the save file, and the game starts from it. `listed` is
        its time in the list on the page: a new save gives others new numbers."""
        if isinstance(listed, str) and number != UNFINISHED:
            now = {one["n"]: one["when"] for one in list_saves(self.folder)}
            if now.get(number) != listed:
                same = [n for n, when in now.items() if when == listed]
                if not same:
                    return self.say(
                        "This save is no longer in the list. Open Moments again to see "
                        "the newest ones."
                    )
                number = same[0]
        path = save_path(self.folder, number)
        try:
            data, when = path.read_bytes(), path.stat().st_mtime
        except OSError:
            return self.say("This save is not there any more.")
        self._jump()  # this may write a new save file, and give others new numbers
        self._save_moment(auto=True)
        self._keep_unfinished()
        try:
            self.save_file.restore(data, when, unfinished=number == UNFINISHED)
        except OSError as error:
            return self.say(f"This save could not be put back: {error}")
        self.next_keep = 0
        self._switch_on()
        self._landed_after_jump()
        self.say(
            "The game starts from the save that you chose. The one from before is "
            "among the older saves now."
        )

    def _switch_on(self) -> None:
        # mGBA wants the memory before the reset, melonDS after it.
        self._insert_battery()
        self.machine.reset()
        self._insert_battery()
        self.machine.step(0, None)

    # --- Telling the page

    def say(self, text: str) -> None:
        self.outbox.text("note", text=text)

    def _thumb(self) -> None:
        frame, pixels = self.frame, self.pixels

        def make() -> None:
            address = base64.b64encode(png(pixels, THUMB_WIDTH)).decode()
            address = f"data:image/png;base64,{address}"
            self.outbox.text("thumb", frame=frame, png=address)

        self.thumbs.append(frame)
        self._later(make)

    def _status(self) -> None:
        what = (self.paused, self.rewinding, self.speed, self.sound_on)
        frame = self.back.shown if self.rewinding else self.frame
        values = (what, frame, self.newest)
        at = time.monotonic()
        if values == self.told:
            return
        if self.told and self.told[0] == what and at - self.told_at < 0.2:
            return
        self.told, self.told_at = values, at
        self.outbox.text(
            "status",
            paused=self.paused,
            rewinding=self.rewinding,
            speed=self.speed,
            sound=self.sound_on,
            frame=frame,
            oldest=self.history.oldest,
            newest=self.newest,
            history_bytes=self.history.bytes + 100 * len(self.rows),
        )

    # --- What the page asks for

    def _read_inbox(self, wait: float) -> None:
        messages = []
        try:
            if wait:
                messages.append(self.inbox.get(timeout=wait))
            while True:
                messages.append(self.inbox.get_nowait())
        except queue.Empty:
            pass
        for index, message in enumerate(messages):
            if message is None:
                self.stopping.set()
                return
            later = messages[index + 1] if index + 1 < len(messages) else None
            if later and message.get("type") == later.get("type") == "seek":
                continue  # only the last of many while the timeline is dragged
            self._answer(message)

    def _answer(self, message: dict) -> None:
        kind = message.get("type")
        on = message.get("on") is True
        if kind == "keys":
            held = message.get("held")
            names = held if isinstance(held, list) else []
            known = {name for name in names if isinstance(name, str)} & BUTTONS.keys()
            self.held = sum(1 << BUTTONS[name] for name in known)
        elif kind == "touch":
            self.touch = self._pointer(message.get("x"), message.get("y"))
        elif kind == "rewind":
            self._start_rewinding() if on else self._stop_rewinding()
        elif kind == "pause":
            self.paused = on
        elif kind == "speed" and message.get("value") in (1, 2, 4):
            self.speed = int(message["value"])
            self.recent.clear()
        elif kind == "sound":
            self.sound_on = on
        elif kind == "seek" and (frame := _whole(message.get("frame"))) is not None:
            self._stop_rewinding()
            self._leave_newest()
            self.paused = True
            self._go_to(min(max(frame, self.history.oldest), self.newest))
            self._show(self.pixels)
        elif kind == "moment":
            self._stop_rewinding()
            number = _whole(message.get("n"))
            what = message.get("do")
            if what == "save":
                self._save_moment(told="Moment kept.")
            elif what == "load" and number is not None:
                self._load_moment(number)
            elif what == "delete" and number is not None:
                self._delete_moment(number)
        elif kind == "restart":
            self._stop_rewinding()
            self._restart()
        elif kind == "restore" and _whole(message.get("n")) in (0, UNFINISHED, *SLOTS):
            self._stop_rewinding()
            self._restore(_whole(message["n"]), message.get("when"))

    def _pointer(self, x: object, y: object) -> tuple[int, int] | None:
        x, y = _whole(x), _whole(y)
        if self.game["system"] != "DS" or x is None or y is None:
            return None
        x, y = min(max(x, 0), 255), min(max(y, 0), 191)
        # The two 256x192 screens are stacked, and the pointer spans both.
        return (
            round((x + 0.5) / 256 * 65534 - 32767),
            round((y + 192.5) / 384 * 65534 - 32767),
        )


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if math.isfinite(value) else None


class Rewind:
    """The frames to show while rewinding. They are played again a little ahead."""

    def __init__(self, player: Player) -> None:
        self.player = player
        self.ready: deque[Shown] = deque()  # the right end is shown next
        self.shown = 0
        self.moved = False  # the machine is no longer where the player left it
        self._job: Future | None = None  # the next run of frames to play again
        self._start: Start | None = None  # the one that is played now
        self._made: list[Shown] = []
        self._at = 0
        self._begun = 0.0
        self._cost = 0.0  # seconds to play one frame again

    def start(self) -> None:
        player = self.player
        self.shown, self.moved = player.frame, False
        self.ready, self._start, self._cost = deque(), None, 0.004
        wanted = player.frame - 1
        for one in reversed(player.recent):
            if one.frame == wanted:
                self.ready.appendleft(one)
                wanted -= 1
        self._begun = time.monotonic()
        self._job = player.history.before(wanted + 1)

    def stop(self) -> list[Shown]:
        """Returns what is still ready: the frames just before the one shown."""
        if self._job and (start := self._job.result()):
            self.player.history.give_back(start.state)
        self._job = self._start = None
        self._made = []
        return list(self.ready)

    def tick(self) -> None:
        player = self.player
        held = time.monotonic() - self._begun
        speed = max(speed for after, speed in player.system.speeds if held >= after)
        one = None
        for _ in range(speed):
            while not self.ready and self._work():
                pass
            if not self.ready:
                break  # this is the oldest frame there is
            one = self.ready.pop()
        if one:
            self.shown, player.pixels = one.frame, one.pixels
            player._show(one.pixels, one.frame)
            if speed == 1 and player.sound_on and one.sound:
                rate = round(player.rate / player.fold)
                player.outbox.sound(rate, turned_round(one.sound))
        until = player.deadline + 1 / player.fps - 0.002
        if len(self.ready) < 40:
            # Rather show the next picture a little late than run out of them: often
            # one frame leaves time for most of a second one, but not for all of it.
            until += LATE
        while len(self.ready) < max(45, 12 * speed) and self._work(until):
            pass

    def _work(self, until: float | None = None) -> bool:
        """Load a state or play one frame again. False if there is nothing to do, or
        no time for it."""
        if self._start is None:
            if self._job is None or (until and not self._job.done()):
                return False
            self._start = self._job.result()
            if self._start is None:
                self._job = None
                return False
            self.moved = True
            self.player.replay(self._start)
            self._at, self._made = self._start.frame, []
            self._job = self.player.history.before(self._start.first)
            return True
        begun = time.perf_counter()
        if until and begun + self._cost > until:
            return False
        draw = self._at + 1 >= self._start.first
        self.player.replay_frame(self._at, draw)
        self._at += 1
        sound = self.player._sound()
        if draw:
            self._made.append(Shown(self._at, self.player.machine.pixels(), sound))
        if self._at == self._start.last:
            self.ready.extendleft(reversed(self._made))
            self._start = None
        self._cost = max(0.9 * self._cost, time.perf_counter() - begun)
        return True


# --- The process --------------------------------------------------------------------


def _streams(log):
    """Take the pipes of the server, and leave none to the core: some cores write
    messages of their own to the standard output."""
    source, target = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb", 1 << 20)
    nothing = os.open(os.devnull, os.O_RDWR)
    for number in range(3):
        os.dup2(nothing, number)
    sys.stdout = sys.stderr = log
    faulthandler.enable(log)
    return source, target


def _read(source, inbox: queue.SimpleQueue) -> None:
    """Put what the page says into the inbox. The end of the input is the end."""
    for line in source:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict):
            inbox.put(message)
    inbox.put(None)
    # Whatever happens, no process stays behind that nobody can see.
    time.sleep(LONG_WAIT)
    print("saving took too long", file=sys.stderr, flush=True)
    os._exit(3)


def _even_timing() -> None:
    sys.setswitchinterval(0.001)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.winmm.timeBeginPeriod(1)
        above_normal, kernel = 0x8000, ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), above_normal)


def make_patched(game: dict, outbox: Outbox) -> None:
    """Apply a patch to the original, unless it has been done before."""
    target, note = Path(game["rom"]), Path(game["folder"]) / "patched.json"
    done = read_json(note)
    if done.get("mark") == game["mark"] and target.is_file():
        data = target.read_bytes()
        if done.get("size") == len(data) and done.get("crc") == zlib.crc32(data):
            return
    outbox.text("note", text="The patch is applied to a copy of your game ...")
    patch = Path(game["patch"])
    try:
        data = apply_patch(
            KINDS[patch.suffix.lower()],
            patch.read_bytes(),
            Path(game["base"]).read_bytes(),
            LARGEST[game["system"]],
        )
        write_whole(target, data)
    except (BadPatch, OSError) as error:
        raise Stop(str(error)) from None
    about = {"mark": game["mark"], "size": len(data), "crc": zlib.crc32(data)}
    write_json(note, about)


def play(game: dict, source, outbox: Outbox) -> None:
    folder, inbox = Path(game["folder"]), queue.SimpleQueue()
    # First of all: a server that is gone must be noticed even if a core or a patch
    # never gets ready.
    threading.Thread(target=_read, args=(source, inbox), daemon=True).start()
    try:
        # The last player of this game may still be saving.
        lock = Lock(folder, wait=8)
    except OSError:
        raise Stop("This game is already open in another player window.") from None
    for part in folder.rglob("*.tmp"):  # from a write that was interrupted
        part.unlink(missing_ok=True)
    if game.get("patch"):
        make_patched(game, outbox)
    player = Player(game, outbox)
    player.inbox = inbox
    player.begin()
    try:
        player.run()
    finally:
        player.finish()
        lock.close()


def main() -> None:
    game = json.loads(sys.argv[1])
    folder = Path(game["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    code = 0
    with open(folder / "engine.log", "a", encoding="utf-8", buffering=1) as log:
        source, target = _streams(log)
        _even_timing()
        outbox = Outbox(target)
        try:
            play(game, source, outbox)
        except Stop as error:
            outbox.text("error", text=str(error))
            code = 1
        except Exception as error:
            traceback.print_exc()
            outbox.text("error", text=f"The player had to stop: {error}")
            code = 1
        outbox.close()
        log.flush()
        os._exit(code)  # cores do not always survive being put away


if __name__ == "__main__":
    main()
