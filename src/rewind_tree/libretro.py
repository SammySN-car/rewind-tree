"""A small headless front end for libretro emulator cores (GBA and DS).

It covers what a search needs: run frames, hold buttons, copy the whole machine
state in memory, and read RAM and the screen.
"""

from __future__ import annotations

import ctypes as C
from pathlib import Path

import numpy as np

BUTTONS = {
    name: index
    for index, name in enumerate("b y select start up down left right a x l r".split())
}
_RGB565, _XRGB8888 = 2, 1

_Env = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
_Video = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
_Audio = C.CFUNCTYPE(None, C.c_int16, C.c_int16)
_AudioBatch = C.CFUNCTYPE(C.c_size_t, C.c_void_p, C.c_size_t)
_Poll = C.CFUNCTYPE(None)
_Input = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)
_Log = C.CFUNCTYPE(None, C.c_int, C.c_char_p)


class _Game(C.Structure):
    _fields_ = [
        ("path", C.c_char_p),
        ("data", C.c_void_p),
        ("size", C.c_size_t),
        ("meta", C.c_char_p),
    ]


class _Variable(C.Structure):
    _fields_ = [("key", C.c_char_p), ("value", C.c_char_p)]


class _Descriptor(C.Structure):
    _fields_ = [
        ("flags", C.c_uint64),
        ("ptr", C.c_void_p),
        ("offset", C.c_size_t),
        ("start", C.c_size_t),
        ("select", C.c_size_t),
        ("disconnect", C.c_size_t),
        ("len", C.c_size_t),
        ("addrspace", C.c_char_p),
    ]


class _MemoryMap(C.Structure):
    _fields_ = [("descriptors", C.POINTER(_Descriptor)), ("count", C.c_uint)]


class Machine:
    """One running game. Cores keep global state, so use one per process."""

    def __init__(
        self,
        core: Path,
        rom: Path,
        options: dict[str, str] | None = None,
        work_dir: Path | None = None,
    ) -> None:
        self.held: set[int] = set()
        self.touch: tuple[int, int] | None = None  # pointer position, -32767..32767
        self._options = {k.encode(): v.encode() for k, v in (options or {}).items()}
        self._folder = str((work_dir or Path(core).parent).resolve()).encode()
        self._format = 0
        self._regions: list[tuple[int, int, int]] = []
        self._frame: np.ndarray | None = None
        self.want_picture = False
        self._film: list[np.ndarray] | None = None
        self._film_every = self._filmed = 0
        self._lib = lib = C.CDLL(str(Path(core).resolve()))
        lib.retro_serialize_size.restype = C.c_size_t
        lib.retro_serialize.argtypes = lib.retro_unserialize.argtypes = [
            C.c_void_p,
            C.c_size_t,
        ]
        lib.retro_serialize.restype = lib.retro_unserialize.restype = C.c_bool
        lib.retro_load_game.argtypes = [C.POINTER(_Game)]
        lib.retro_load_game.restype = C.c_bool
        # Keep references: ctypes callbacks are freed when Python forgets them.
        self._callbacks = (
            _Env(self._environment),
            _Video(self._video),
            _Audio(lambda left, right: None),
            _AudioBatch(lambda data, frames: frames),
            _Poll(lambda: None),
            _Input(self._input),
        )
        names = (
            "environment video_refresh audio_sample audio_sample_batch "
            "input_poll input_state"
        ).split()
        for name, callback in zip(names, self._callbacks, strict=True):
            getattr(lib, f"retro_set_{name}")(callback)
        lib.retro_init()
        self._rom = Path(rom).read_bytes()
        game = _Game(
            str(Path(rom).resolve()).encode(),
            C.cast(C.c_char_p(self._rom), C.c_void_p),
            len(self._rom),
            None,
        )
        if not lib.retro_load_game(C.byref(game)):
            raise RuntimeError(f"{core} could not load {rom}")

    def _environment(self, command: int, data: int) -> bool:
        command &= 0xFFFF
        if command == 3:  # may repeat frames
            C.cast(data, C.POINTER(C.c_bool))[0] = True
        elif command in (9, 31):  # system and save folders
            C.cast(data, C.POINTER(C.c_char_p))[0] = self._folder
        elif command == 10:
            self._format = C.cast(data, C.POINTER(C.c_int))[0]
        elif command == 15:
            variable = C.cast(data, C.POINTER(_Variable))[0]
            if variable.key not in self._options:
                return False
            C.cast(data, C.POINTER(_Variable))[0].value = self._options[variable.key]
        elif command == 17:  # options changed?
            C.cast(data, C.POINTER(C.c_bool))[0] = False
        elif command == 36:
            layout = C.cast(data, C.POINTER(_MemoryMap))[0]
            self._regions = [
                (d.start, d.len, d.ptr + d.offset)
                for d in layout.descriptors[: layout.count]
                if d.ptr and d.len
            ]
        else:
            return False
        return True

    def _video(self, data: int, width: int, height: int, pitch: int) -> None:
        if not data or not self.want_picture:
            return
        raw = np.frombuffer(C.string_at(data, pitch * height), np.uint8)
        if self._format == _XRGB8888:
            image = raw.reshape(height, pitch)[:, : width * 4]
            self._frame = image.reshape(height, width, 4)[:, :, 2::-1].copy()
        else:
            pixels = raw.view(np.uint16).reshape(height, pitch // 2)[:, :width]
            parts = (pixels >> 11) << 3, (pixels >> 5 & 63) << 2, (pixels & 31) << 3
            self._frame = np.stack(parts, axis=-1).astype(np.uint8)

    def _input(self, port: int, device: int, index: int, key: int) -> int:
        if port:
            return 0
        if device == 1:
            if key == 256:
                return sum(1 << button for button in self.held)
            return int(key in self.held)
        if device == 6 and self.touch and index == 0:
            return (*self.touch, 1)[key] if key < 3 else int(key == 3)
        return 0

    def run(self, frames: int = 1, *buttons: str) -> None:
        self.held = {BUTTONS[button] for button in buttons}
        for _ in range(frames):
            if self._film is None:
                self._lib.retro_run()
            else:
                self._run_filmed()
        self.held = set()

    def _run_filmed(self) -> None:
        self.want_picture = self._filmed % self._film_every == 0
        self._lib.retro_run()
        if self.want_picture and self._frame is not None:
            if not self._film or not np.array_equal(self._film[-1], self._frame):
                self._film.append(self._frame)
        self.want_picture = False
        self._filmed += 1

    def film(self, every: int = 12) -> None:
        """Keep every so many frames of what `run` shows, without running more."""
        self._film, self._film_every, self._filmed = [], every, 0

    def cut(self) -> list[np.ndarray]:
        """Stop filming and return the pictures, leaving out repeats."""
        film, self._film = self._film or [], None
        return film

    def save(self) -> bytes:
        size = self._lib.retro_serialize_size()
        buffer = C.create_string_buffer(size)
        if not self._lib.retro_serialize(buffer, size):
            raise RuntimeError("the core could not save its state")
        return buffer.raw

    def load(self, state: bytes) -> None:
        if not self._lib.retro_unserialize(state, len(state)):
            raise RuntimeError("the core rejected this state")

    def read(self, address: int, size: int) -> bytes:
        for start, length, pointer in self._regions:
            if start <= address and address + size <= start + length:
                return C.string_at(pointer + address - start, size)
        raise ValueError(f"no memory is mapped at {address:#x}")

    def write(self, address: int, data: bytes) -> None:
        for start, length, pointer in self._regions:
            if start <= address and address + len(data) <= start + length:
                C.memmove(pointer + address - start, data, len(data))
                return
        raise ValueError(f"no memory is mapped at {address:#x}")

    def uint(self, address: int, size: int = 4) -> int:
        return int.from_bytes(self.read(address, size), "little")

    def picture(self) -> np.ndarray:
        """The next frame as an RGB array. This advances the game one frame."""
        self.want_picture = True
        self._lib.retro_run()
        self.want_picture = False
        if self._frame is None:
            raise RuntimeError("the core has not drawn anything yet")
        return self._frame
