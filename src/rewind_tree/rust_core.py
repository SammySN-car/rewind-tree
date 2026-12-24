"""The project's own Game Boy core, whose save states cost microseconds.

Build it once with `cargo build --release` in the `core` folder of the project. It
runs Game Boy and Game Boy Color games: plain cartridges, MBC1, MBC3 and MBC5.
"""

from __future__ import annotations

import ctypes as C
import hashlib
import io
import os
import sys
from pathlib import Path
from typing import NoReturn

import numpy as np
from PIL import Image

from . import BadInput, env
from .env import CUR_FLOOR, NEW_FLOOR_CODE, ROM, ROM_SHA256, LibbetEnv

# Only a checkout of the project has this folder, an installed package does not.
CORE = Path(__file__).resolve().parents[2] / "core"
BUTTONS = {
    name: 1 << bit
    for bit, name in enumerate("right left up down a b select start".split())
}
WIDTH, HEIGHT = 160, 144
SHADES = np.array([255, 170, 85, 0], np.uint8)
MOST_FRAMES = 2**32 - 1  # what fits in the number the library takes

_library: C.CDLL | None = None


class NotBuilt(BadInput):
    """The Rust library is missing or cannot be used."""


def _file_name() -> str:
    names = {"win32": "rewind_gb.dll", "darwin": "librewind_gb.dylib"}
    return names.get(sys.platform, "librewind_gb.so")


def library_path() -> Path:
    """`REWIND_GB_LIB`, or where cargo puts a release build."""
    if chosen := os.environ.get("REWIND_GB_LIB"):
        return Path(chosen)
    return CORE / "target" / "release" / _file_name()


def _how_to_build(path: Path, problem: str) -> str:
    chosen = os.environ.get("REWIND_GB_LIB")
    if (CORE / "Cargo.toml").is_file():
        help = f"run `cargo build --release` in {CORE}"
        if chosen:
            help += " and unset REWIND_GB_LIB"
    else:
        help = (
            "run `cargo build --release` in the `core` folder of a copy of the "
            "project's source, which is not part of the installed package, and set "
            f"REWIND_GB_LIB to the {_file_name()} it puts into `target/release`"
        )
    if chosen:
        reason = f"REWIND_GB_LIB names {path}, which {problem}."
    else:
        reason = f"The Rust core is not built: {path} {problem}."
    return f"{reason} Install Rust from https://rustup.rs, then {help}"


def _load_library() -> C.CDLL:
    global _library
    if _library is not None:
        return _library
    path = library_path()
    if not path.is_file():
        problem = "is a folder" if path.is_dir() else "does not exist"
        raise NotBuilt(_how_to_build(path, problem))
    try:
        lib = C.CDLL(str(path.resolve()))
    except OSError as error:
        problem = f"cannot be loaded as a library ({error})"
        raise NotBuilt(_how_to_build(path, problem)) from None
    if not hasattr(lib, "rgb_new"):
        raise NotBuilt(_how_to_build(path, "is another library"))
    handle, size = C.c_void_p, C.c_size_t
    for name, result, *arguments in (
        ("new", handle, C.c_char_p, size, C.c_char_p, size),
        ("free", None, handle),
        ("run", None, handle, C.c_uint32, C.c_uint8, C.c_bool),
        ("run_to", C.c_bool, handle, C.c_uint16, C.c_uint32),
        ("state", handle, handle),
        ("state_len", size, handle),
        ("load", C.c_bool, handle, C.c_char_p, size),
        ("read", None, handle, C.c_uint16, C.c_char_p, size),
        ("peek", C.c_uint8, handle, C.c_uint16),
        ("poke", None, handle, C.c_uint16, C.c_uint8),
        ("screen", handle, handle),
        ("serial", size, handle, C.c_char_p, size),
    ):
        function = getattr(lib, f"rgb_{name}")
        function.restype, function.argtypes = result, arguments
    if hasattr(lib, "rgb_new_on"):  # missing in builds without Game Boy Color
        lib.rgb_new_on.restype = handle
        lib.rgb_new_on.argtypes = (C.c_char_p, size, C.c_bool, C.c_char_p, size)
        lib.rgb_colors.restype, lib.rgb_colors.argtypes = handle, (handle,)
    if hasattr(lib, "rgb_samples"):  # missing in builds without sound
        lib.rgb_set_sound.restype = None
        lib.rgb_set_sound.argtypes = (handle, C.c_uint32)
        lib.rgb_samples.restype = size
        lib.rgb_samples.argtypes = (handle, C.c_void_p, size)
    _library = lib
    return lib


def _check_frames(frames: int) -> None:
    if not 0 <= frames <= MOST_FRAMES:
        raise ValueError(f"cannot run {frames} frames")


class Machine:
    """One running game. The same inputs always give the same run.

    Python's global lock is released while a game runs, so machines in different
    threads run at the same time. Do not share one machine between threads.

    `color` picks a Game Boy Color or an original Game Boy. Without it, only games
    that need a Color get one, as the original is faster and its states smaller.
    """

    def __init__(self, rom: Path | str | bytes, color: bool | None = None) -> None:
        self._handle = None
        self._lib = lib = _load_library()
        data = rom if isinstance(rom, bytes) else Path(rom).read_bytes()
        error = C.create_string_buffer(200)
        if color is None:
            self._handle = lib.rgb_new(data, len(data), error, len(error))
        elif hasattr(lib, "rgb_new_on"):
            self._handle = lib.rgb_new_on(data, len(data), color, error, len(error))
        else:
            raise NotBuilt(
                f"{library_path()} is too old to choose a model. Run "
                f"`cargo build --release` in {CORE}"
            )
        if not self._handle:
            raise ValueError(f"cannot run this ROM: {error.value.decode()}")
        # The state never moves, so saving is one copy from a fixed address.
        self._state = lib.rgb_state(self._handle)
        self.state_size: int = lib.rgb_state_len(self._handle)
        #: Whether this is a Game Boy Color.
        self.color = hasattr(lib, "rgb_colors") and bool(lib.rgb_colors(self._handle))

    def close(self) -> None:
        if self._handle:
            self._lib.rgb_free(self._handle)
            self._handle = None

    def __enter__(self) -> Machine:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def __del__(self) -> None:
        self.close()

    def __reduce__(self) -> NoReturn:
        # Two objects with one handle would free it twice. This also stops `copy`.
        raise TypeError("a Machine cannot be copied or pickled. Load its `save()`")

    def _open(self) -> int:
        if not self._handle:
            raise ValueError("this machine is closed")
        return self._handle

    def run(self, frames: int = 1, *buttons: str, draw: bool = False) -> None:
        """Run to the `frames`-th vertical blank with these buttons held.

        `draw=True` draws the last frame for `picture`. It never changes the game.
        """
        held = 0
        for button in buttons:
            held |= BUTTONS[button]
        _check_frames(frames)
        self._lib.rgb_run(self._open(), frames, held, draw)

    def run_to(self, address: int, frames: int = 600) -> bool:
        """Run until the instruction at `address` is next, or give up."""
        _check_frames(frames)
        if not 0 <= address <= 0xFFFF:
            raise ValueError(f"no memory is mapped at {address:#x}")
        return self._lib.rgb_run_to(self._open(), address, frames)

    def save(self) -> bytes:
        """Everything about this moment except the picture."""
        self._open()
        return C.string_at(self._state, self.state_size)

    def load(self, state: bytes) -> None:
        """Go back to a saved moment. Draw a frame before using `picture` again."""
        if not self._lib.rgb_load(self._open(), state, len(state)):
            raise ValueError(
                "this state is damaged or from another game, model or core version"
            )

    def read(self, address: int, size: int) -> bytes:
        """Memory as the game's program sees it. No time passes."""
        if not (0 <= address and 0 <= size and address + size <= 0x10000):
            raise ValueError(f"no memory is mapped at {address:#x}+{size:#x}")
        out = C.create_string_buffer(size)
        self._lib.rgb_read(self._open(), address, out, size)
        return out.raw

    def write(self, address: int, data: bytes) -> None:
        if not (0 <= address and address + len(data) <= 0x10000):
            raise ValueError(f"no memory is mapped at {address:#x}")
        for offset, value in enumerate(data):
            self._lib.rgb_poke(self._open(), address + offset, value)

    def __getitem__(self, address: int) -> int:
        """One byte, much cheaper than `read`."""
        if not 0 <= address <= 0xFFFF:
            raise IndexError(f"no memory is mapped at {address:#x}")
        return self._lib.rgb_peek(self._open(), address)

    def picture(self) -> np.ndarray:
        """The last drawn frame as 144 rows of 160 grey levels."""
        if self.color:
            red, green, blue = np.moveaxis(self.color_picture().astype(np.uint32), 2, 0)
            return ((299 * red + 587 * green + 114 * blue + 500) // 1000).astype("u1")
        screen = C.string_at(self._lib.rgb_screen(self._open()), WIDTH * HEIGHT)
        return SHADES[np.frombuffer(screen, np.uint8).reshape(HEIGHT, WIDTH)]

    def color_picture(self) -> np.ndarray:
        """The same as red, green and blue levels: 144 rows of 160 times three.

        These are the plain colours the game asked for. The original screen showed
        them darker and less vivid.
        """
        if not self.color:
            return np.repeat(self.picture()[:, :, None], 3, axis=2)
        size = 2 * WIDTH * HEIGHT
        screen = C.string_at(self._lib.rgb_colors(self._open()), size)
        colors = np.frombuffer(screen, "<u2").reshape(HEIGHT, WIDTH, 1)
        levels = colors >> np.array([0, 5, 10], np.uint16) & 31
        return (levels << 3 | levels >> 2).astype(np.uint8)

    def sound(self, rate: int = 48_000) -> None:
        """Make sound from now on, this many samples per second, or none with 0.

        It is off at first. Sound never changes the game and is not part of a state.
        """
        if not hasattr(self._lib, "rgb_set_sound"):
            raise NotBuilt(
                f"{library_path()} is too old for sound. Build the Rust core again"
            )
        if rate and not 1_000 <= rate <= 192_000:
            raise ValueError(f"{rate} samples per second are not supported")
        self._lib.rgb_set_sound(self._open(), rate)

    def samples(self) -> np.ndarray:
        """The sound since the last call: 16-bit rows of left and right.

        Fetch it at least once a minute of game time, as later sound is dropped.
        """
        if not hasattr(self._lib, "rgb_samples"):
            return np.zeros((0, 2), np.int16)
        count = self._lib.rgb_samples(self._open(), None, 0)
        out = np.empty(count, np.int16)
        self._lib.rgb_samples(self._handle, out.ctypes.data, count)
        return out.reshape(-1, 2)

    def serial(self) -> bytes:
        """The first 64 KiB the game sent through the link port, rewinds included."""
        size = self._lib.rgb_serial(self._open(), None, 0)
        out = C.create_string_buffer(size)
        self._lib.rgb_serial(self._handle, out, size)
        return out.raw


class _PyBoyStyle:
    """Lets `LibbetEnv` drive this core with the few PyBoy calls it makes."""

    def __init__(self, machine: Machine) -> None:
        self.machine = machine
        self.held: set[str] = set()
        self.memory = self

    def button_press(self, button: str) -> None:
        self.held.add(button)

    def button_release(self, button: str) -> None:
        self.held.discard(button)

    def __getitem__(self, where: int | slice) -> int | bytes:
        if isinstance(where, slice):
            return self.machine.read(where.start, where.stop - where.start)
        return self.machine[where]


class RustLibbetEnv(LibbetEnv):
    """The same environment on this core, with the same moves and rules.

    PyBoy spends 64 frames on its boot program and lets the title screen notice
    Start one frame later. `BOOT_FRAMES` makes up for both, so a seed gives the
    same floor in both.
    """

    BOOT_FRAMES = 65

    def __init__(
        self,
        floor: int = 2,
        seed: int = 0,
        flawless: bool = True,
        render: bool = False,
        rom: Path = ROM,
    ) -> None:
        data = Path(rom).read_bytes()
        if hashlib.sha256(data).hexdigest() != ROM_SHA256:
            raise ValueError(f"{rom} is not Libbet v0.08; addresses would differ")
        self.flawless = flawless
        self.render = render
        self.machine = Machine(data)
        self.gb = _PyBoyStyle(self.machine)
        self._tick(600 + seed - self.BOOT_FRAMES)
        self.machine.run(3, "start")
        if not self.machine.run_to(NEW_FLOOR_CODE):
            raise RuntimeError("the game never started a floor")
        self.machine.write(CUR_FLOOR, bytes([floor]))
        while not (self.machine[env.WIDTH] and self.machine[CUR_FLOOR] == floor):
            self._tick(1)
        self._tick(120)  # fade-in
        self.start_obs = self.observe()
        self.start = self.save()

    def _tick(self, count: int) -> None:
        self.machine.run(count, *self.gb.held, draw=self.render)

    def close(self) -> None:
        self.machine.close()

    def save(self) -> bytes:
        return self.machine.save()

    def load(self, state: bytes) -> None:
        self.machine.load(state)

    def picture(self) -> bytes:
        out = io.BytesIO()
        image = Image.fromarray(self.machine.picture()).quantize(4)
        image.save(out, "PNG", optimize=True)
        return out.getvalue()
