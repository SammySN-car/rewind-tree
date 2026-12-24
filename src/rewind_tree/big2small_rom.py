"""What the player of the real Big2Small and the model of its rules both need.

The game is GPL-3.0-or-later and is not part of this repository. Put the official
v1.0.0 release at roms/big2small/big2small.gb. Puzzles are read from it at run time.

The addresses here and in `big2small`, and the layout of a puzzle, come from the
game's source and from the symbol file made by building v1.0.0 with RGBDS 0.4.2. That
build differs from the release in one music note (stored twice) and the header
checksum, so its symbols are valid for the release.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import ROOT

ROM = ROOT / "roms" / "big2small" / "big2small.gb"
ROM_SHA256 = "59c096333f93c12c8eb25a5fcffa2be15001abcd5d20b9a82c2bc2dae7e625b2"
ROM_URL = "https://github.com/mdsteele/big2small/releases/download/v1.0.0/big2small.gb"

PUZZLES = 40
PUZZLE_POINTERS = 0xE615  # file offset of DataX_Puzzles_puzz_ptr_arr (03:6615)
PUZZLE_SIZE = 138

# A cell is 16 * row + column. The bytes after each row of ten hold other data.
ROWS, COLUMNS = 9, 10
CELLS = tuple(16 * row + column for row in range(ROWS) for column in range(COLUMNS))
ANIMALS = ("elephant", "goat", "mouse")
ELEPHANT, GOAT, MOUSE = range(3)
ANIMAL_AT = (0x0A, 0x1A, 0x2A)  # where each animal's cell is kept
CAUGHT = 0x2B  # the mouse's "cell" once a trap has closed on it
DIRECTIONS = ("up", "down", "right", "left")
DIRECTION_BITS = (8, 4, 2, 1)

ACTIONS = tuple((animal, way) for animal in range(3) for way in range(4))
ACTION_NAMES = tuple(f"{ANIMALS[animal]} {DIRECTIONS[way]}" for animal, way in ACTIONS)

Key = tuple[int, int, int, bytes]  # the three animals' cells, then the terrain


def read_rom(path: Path = ROM) -> bytes:
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != ROM_SHA256:
        raise ValueError(f"{path} is not Big2Small v1.0.0; addresses would differ")
    return data


def make_key(puzzle_state: bytes) -> Key:
    """Everything that decides what can happen next, and nothing else.

    Left out: which animal is selected, which way animals face, and the move count.
    """
    elephant, goat, mouse = (puzzle_state[at] for at in ANIMAL_AT)
    return elephant, goat, mouse, bytes(puzzle_state[cell] for cell in CELLS)
