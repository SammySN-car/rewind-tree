"""Libbet and the Magic Floor, wrapped as a rewindable environment.

One step is one attempted move: press a direction, then run the emulator until
the character is standing still again. Addresses are for the v0.08 ROM and were
found by matching instruction patterns from the game's published source.
"""

from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass
from pathlib import Path

from pyboy import PyBoy


def bundled_rom(package: Path) -> Path:
    """Libbet is in roms/ in the repository, and inside the package once installed."""
    installed = package / "libbet" / "libbet.gb"
    if installed.is_file():
        return installed
    return package.parents[1] / "roms" / "libbet" / "libbet.gb"


ROM = bundled_rom(Path(__file__).resolve().parent)
ROM_SHA256 = "3607412031c8287cf878299ce96e581e85b852dde703806343b95576fa3ff1a9"

FLOOR_MAP = 0xC4A8  # 8x8 bytes, one per tile
WIDTH, HEIGHT = 0xC4E8, 0xC4E9
CURSOR_X, CURSOR_Y = 0xC4EA, 0xC4EB
MAX_SCORE, CUR_SCORE = 0xC4EC, 0xC4ED
EXIT_X, EXIT_OPEN = 0xC4EE, 0xC4EF
CUR_FLOOR = 0xC57F
ROLL_FRAME = 0xC599
NEW_FLOOR_CODE = 0x156B  # where the game starts building a floor

HOLE = 0x04  # tile flag: a trap door
ON_EXIT = 0xFF  # cursor_y once Libbet is leaving
FALL_ANIMATION = range(23, 33)
# Animation frames flagged "ready for input" in the ROM's own table at 0x1D54.
# The frame numbers in the game's source comments are two too low after jumps.
READY_FRAMES = frozenset({0, 10, 11, 21, 22, 33, 34})

MOVES = ("right", "left", "up", "down")
ACTIONS = tuple((m, jump) for jump in (False, True) for m in MOVES)
ACTION_NAMES = tuple(f"{'jump' if j else 'roll'} {m}" for m, j in ACTIONS)
FLOOR_NAMES = ("2x2", "2x7", "4x4", "6x4", "6x6", "8x6")

FALL_FRAMES = 14  # how much of a fall to play before ending the attempt
STEP_LIMIT = 400


@dataclass(frozen=True)
class Obs:
    """What the search is allowed to see, read from the game's memory."""

    x: int
    y: int
    score: int
    max_score: int
    exit_open: bool
    tiles: bytes

    @property
    def holes(self) -> int:
        return sum(tile != 0xFF and bool(tile & HOLE) for tile in self.tiles)

    def possible_tracks(self, falling: bool) -> int:
        """How many tracks this layout allows, with or without entering holes.

        Leaving a tile in one direction, by roll or jump, onto the next shade
        leaves one track. Every tile that is not a hole can be reached and left
        again, so without falls every track not into a hole is still available.
        """
        total = 0
        for index, tile in enumerate(self.tiles):
            if tile == 0xFF or tile & HOLE:
                continue
            y, x = divmod(index, 8)
            for dx, dy in ((1, 0), (-1, 0), (0, -1), (0, 1)):
                for length in (1, 2):
                    tx, ty = x + dx * length, y + dy * length
                    if not (0 <= tx < 8 and 0 <= ty < 8):
                        continue
                    target = self.tiles[8 * ty + tx]
                    if target == 0xFF or (target & HOLE and not falling):
                        continue
                    if (target - tile) % 4 == 1:
                        total += 1
                        break
        return total

    @property
    def clearable_without_falls(self) -> bool:
        """Whether the 90% needed to open the exit can be reached without a fall."""
        return 10 * self.possible_tracks(falling=False) >= 9 * self.max_score


@dataclass(frozen=True)
class Step:
    obs: Obs
    frames: int
    kind: str  # "blocked", "moved", "fell" or "won"


class LibbetEnv:
    """`flawless` ends an attempt at the first fall. The real game does not: it
    drops Libbet back at the entrance and keeps her score."""

    def __init__(
        self,
        floor: int = 2,
        seed: int = 0,
        flawless: bool = True,
        render: bool = False,
        rom: Path = ROM,
    ) -> None:
        digest = hashlib.sha256(Path(rom).read_bytes()).hexdigest()
        if digest != ROM_SHA256:
            raise ValueError(f"{rom} is not Libbet v0.08; addresses would differ")
        logging.getLogger("pyboy").setLevel(logging.ERROR)
        self.flawless = flawless
        self.render = render
        self.gb = PyBoy(
            str(rom),
            window="null",
            sound_emulated=False,
            cgb=False,
            log_level="ERROR",
        )
        self.gb.hook_register(0, NEW_FLOOR_CODE, self._choose_floor, floor)
        # The game mixes a frame counter into its shuffle, so waiting a different
        # number of frames on the title screen gives a different floor.
        self._tick(600 + seed)
        self.gb.button_press("start")
        self._tick(3)
        self.gb.button_release("start")
        for _ in range(STEP_LIMIT):
            self._tick(1)
            if self.gb.memory[WIDTH] and self.gb.memory[CUR_FLOOR] == floor:
                break
        self._tick(120)  # fade-in
        self.start_obs = self.observe()
        self.start = self.save()

    def _choose_floor(self, floor: int) -> None:
        self.gb.memory[CUR_FLOOR] = floor

    def _tick(self, count: int) -> None:
        self.gb.tick(count, self.render, False)

    def close(self) -> None:
        self.gb.stop(save=False)

    def observe(self) -> Obs:
        block = bytes(self.gb.memory[FLOOR_MAP : EXIT_OPEN + 1])
        at = lambda address: block[address - FLOOR_MAP]  # noqa: E731
        return Obs(
            at(CURSOR_X),
            at(CURSOR_Y),
            at(CUR_SCORE),
            at(MAX_SCORE),
            bool(at(EXIT_OPEN)),
            block[:64],
        )

    def save(self) -> bytes:
        buffer = io.BytesIO()
        self.gb.save_state(buffer)
        return buffer.getvalue()

    def load(self, state: bytes) -> None:
        self.gb.load_state(io.BytesIO(state))

    def ram_hash(self) -> str:
        """Hash of work RAM, video RAM, sprites and high RAM."""
        memory = self.gb.memory
        digest = hashlib.sha256()
        for start, end in (
            (0xC000, 0xE000),
            (0x8000, 0xA000),
            (0xFE00, 0xFEA0),
            (0xFF80, 0xFFFF),
        ):
            digest.update(bytes(memory[start:end]))
        return digest.hexdigest()

    def picture(self) -> bytes:
        """The current screen as a small PNG. Needs render=True."""
        out = io.BytesIO()
        image = self.gb.screen.image.convert("L").quantize(4)
        image.save(out, "PNG", optimize=True)
        return out.getvalue()

    def step(self, action: int) -> Step:
        memory = self.gb.memory
        before = (memory[CURSOR_X], memory[CURSOR_Y])
        direction, jump = ACTIONS[action]
        if jump:
            self.gb.button_press("a")
        self.gb.button_press(direction)
        self._tick(2)
        self.gb.button_release(direction)
        if jump:
            self.gb.button_release("a")
        x, y = memory[CURSOR_X], memory[CURSOR_Y]
        moved = (x, y) != before
        on_hole = moved and y != ON_EXIT and bool(memory[FLOOR_MAP + 8 * y + x] & HOLE)

        frames, ready, falling = 2, 0, 0
        while ready < 2:
            self._tick(1)
            frames += 1
            if frames > STEP_LIMIT:
                raise RuntimeError("the game never became ready for input")
            if memory[CURSOR_Y] == ON_EXIT:
                return Step(self.observe(), frames, "won")
            frame = memory[ROLL_FRAME]
            if on_hole and self.flawless and frame in FALL_ANIMATION:
                # Keep checking for the exit: dropping into a hole on the final
                # track wins, and the game may flag that a frame after the drop.
                falling += 1
                if falling == FALL_FRAMES:
                    return Step(self.observe(), frames, "fell")
            ready = ready + 1 if frame in READY_FRAMES else 0
        kind = "fell" if on_hole else "moved" if moved else "blocked"
        return Step(self.observe(), frames, kind)
