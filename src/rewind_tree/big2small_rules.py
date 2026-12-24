"""The rules of Big2Small in plain Python, without the game or an emulator.

Written from a description of the game and from experiments with it, by an author who
had not seen the game's source. The numbers that stand for each terrain, and the
addresses in `big2small_rom`, do come from the source and its symbol file.

An earlier model, written after reading the source, was used for the published runs
and then replaced by this one. The two were compared move by move on every position
of 39 puzzles. That showed one mistake here, about an animal that meets both others
in one slide. The real game confirmed it, and it was corrected; after that the two
agreed everywhere. See docs/results/big2small.md.

`big2small.Big2SmallEnv` plays the real game; the tests play both side by side.

What the experiments showed, beyond what a player sees at once:

- A teleporter only takes the kind of animal it belongs to; others walk over it. If
  another animal is on the exit, the traveller walks over it too. The animal comes
  out in the direction it went in, and the terrain of the exit has no effect on it.
- A pipe cannot be pushed if an animal stands where its end would come out. It
  replaces whatever terrain is there, and leaves open floor behind.
- The goat's landing cell counts as entered: it eats the bush, turns on the arrow
  or takes the teleporter there.

One thing the game does is left out, because it depends on more than the position.
When a trap closes, the game selects another animal and works out its ways as if the
mouse were still in the trap. If that animal stands beside the trap, it cannot move
onto it until the player selects an animal again.
"""

from __future__ import annotations

from pathlib import Path

from .big2small_rom import (
    ACTIONS,
    ANIMAL_AT,
    CAUGHT,
    CELLS,
    COLUMNS,
    ELEPHANT,
    GOAT,
    MOUSE,
    PUZZLE_POINTERS,
    PUZZLE_SIZE,
    PUZZLES,
    ROM,
    Key,
    make_key,
    read_rom,
)

FLOOR = 0
STUMP = 8
FOOD = (11, 12, 13)  # of the elephant, the goat and the mouse
BUSH = 14
TRAP = 15
PIPE_WEST, PIPE_EAST = 16, 17  # the side of the wall on which the end sticks out
ARROWS = range(18, 22)  # in the order of DIRECTIONS
WATER = range(26, 53)
MOUSE_HOLES = range(53, 56)
WALL = 255  # any number from 56; the table below is filled with it off the board

# Whom a teleporter takes, and the column of its row in which the exit is stored.
TELEPORTERS = {
    22: (ELEPHANT, 15),
    23: (GOAT, 14),
    24: (MOUSE, 14),
    25: (MOUSE, 15),
}

UP, DOWN, RIGHT, LEFT = range(4)
STRIDE = (-16, 16, 1, -1)
PAR_AT = 0x7A
CELL_BITS = 24  # of a state: three cells of eight bits. The terrain is above them.
SLIDE_LIMIT = 2_000  # cells; there are only 360 pairs of a cell and a direction
CACHE_LIMIT = 500_000  # slides


def _can_enter(animal: int, terrain: int, way: int) -> bool:
    if terrain < BUSH or terrain == TRAP or 18 <= terrain < 26:
        return True
    if animal == ELEPHANT:
        return (terrain, way) in ((PIPE_WEST, RIGHT), (PIPE_EAST, LEFT))
    if animal == GOAT:
        return terrain == BUSH
    return terrain in MOUSE_HOLES


def _possible_terrain(block: bytes) -> dict[int, list[int]]:
    """Every terrain that each cell of the board can ever have, the first one first.

    Bushes and traps change once. A pipe goes back and forth, over anything.
    """
    terrain = {cell: [block[cell]] for cell in CELLS}
    todo = list(CELLS)

    def add(cell: int, new: int) -> None:
        if cell in terrain and new not in terrain[cell]:
            terrain[cell].append(new)
            todo.append(cell)

    while todo:
        cell = todo.pop()
        for old in tuple(terrain[cell]):
            if old == BUSH:
                add(cell, STUMP)
            elif old == TRAP:
                add(cell, FLOOR)
            elif old == PIPE_WEST:
                add(cell, FLOOR)
                add(cell + 2, PIPE_EAST)
            elif old == PIPE_EAST:
                add(cell, FLOOR)
                add(cell - 2, PIPE_WEST)
    return terrain


class Rules:
    """One puzzle. A state is an integer: the three cells, then a few bits for each
    cell of which the terrain can change, saying which terrain it has now.

    `block` holds the bytes the puzzle was made from.
    """

    def __init__(self, puzzle: int, rom: Path = ROM) -> None:
        if not 0 <= puzzle < PUZZLES:
            raise ValueError(f"puzzle must be from 0 to {PUZZLES - 1}")
        data = read_rom(rom)
        pointer = PUZZLE_POINTERS + 2 * puzzle
        at = int.from_bytes(data[pointer : pointer + 2], "little")
        self._set_up(puzzle, data[at : at + PUZZLE_SIZE])

    @classmethod
    def from_block(cls, block: bytes, puzzle: int = -1) -> Rules:
        """Rules for a puzzle that need not be in the game."""
        rules = cls.__new__(cls)
        rules._set_up(puzzle, bytes(block))
        return rules

    def _set_up(self, puzzle: int, block: bytes) -> None:
        if len(block) != PUZZLE_SIZE:
            raise ValueError(f"a puzzle has {PUZZLE_SIZE} bytes, not {len(block)}")
        self.puzzle = puzzle
        self.par = int(f"{block[PAR_AT + 1]:02x}{block[PAR_AT]:02x}")
        self.block = block

        self._changing: list[tuple[int, int, int, list[int]]] = []
        self._code: dict[tuple[int, int], int] = {}  # (cell, terrain) as state bits
        shift = CELL_BITS
        for cell, options in _possible_terrain(block).items():
            if len(options) > 1:
                bits = (len(options) - 1).bit_length()
                self._changing.append((cell, shift, (1 << bits) - 1, options))
                for number, terrain in enumerate(options):
                    self._code[cell, terrain] = number << shift
                shift += bits
        if shift > 63:
            raise ValueError("too much of this board can change for a 64-bit state")

        table = bytearray([WALL]) * 256
        for cell in CELLS:
            table[cell] = block[cell]
        self._tables = {0: bytes(table)}
        self._exits: dict[tuple[int, int], int] = {}  # (cell, animal) to cell
        for cell in CELLS[:-COLUMNS]:  # the block ends before the last row's exits
            if block[cell] in TELEPORTERS:
                animal, column = TELEPORTERS[block[cell]]
                self._exits[cell, animal] = block[(cell & 0xF0) + column]
        # For each action: its slides so far, the bits of a state that decide them
        # if no other animal is near, and where in a state those others are.
        self._slides: list[tuple[dict, int, int, int]] = []
        for animal, _ in ACTIONS:
            near, far = (8 * other for other in range(3) if other != animal)
            self._slides.append(({}, ~(0xFF << near | 0xFF << far), near, far))
        self._cached = 0
        self.start = sum(block[at] << 8 * n for n, at in enumerate(ANIMAL_AT))

    def _table(self, state: int) -> bytes:
        """The terrain at every cell number, with walls all around the board."""
        layout = state >> CELL_BITS
        table = self._tables.get(layout)
        if table is None:
            new = bytearray(self._tables[0])
            for cell, shift, mask, options in self._changing:
                new[cell] = options[state >> shift & mask]
            table = self._tables[layout] = bytes(new)
        return table

    def cells(self, state: int) -> list[int]:
        return [state & 0xFF, state >> 8 & 0xFF, state >> 16 & 0xFF]

    def key(self, state: int) -> Key:
        block = bytearray(self._table(state))
        for at, cell in zip(ANIMAL_AT, self.cells(state), strict=True):
            block[at] = cell
        return make_key(block)

    def on_food(self, state: int) -> int:
        """How many animals are on their food. The cell of an animal that is not in
        the puzzle is a spare byte of the block, which holds its food."""
        table = self._table(state)
        return sum(
            (table[cell] if cell in CELLS else self.block[cell]) == food
            for cell, food in zip(self.cells(state), FOOD, strict=True)
        )

    def move(self, state: int, action: int) -> tuple[int, str]:
        slides, mask, near, far = self._slides[action]
        alone = state & mask
        slide = slides.get(alone)
        if slide is None:
            slide = self._remember(slides, alone, action, alone, frozenset())
        others = {state >> near & 0xFF, state >> far & 0xFF}
        met = frozenset()
        # Twice if the first animal it meets turns it into the way of the second.
        while not others.isdisjoint(slide[0] - met):
            met |= others & slide[0]
            slide = slides.get((alone, met))
            if slide is None:
                slide = self._remember(slides, (alone, met), action, alone, met)
        _, change, kind = slide
        if kind == "endless":
            raise RuntimeError("this move would never end")
        state += change
        if kind == "solved" and self.on_food(state) < 3:
            kind = "moved"
        return state, kind

    def _remember(
        self, slides: dict, name: object, action: int, state: int, others: frozenset
    ) -> tuple[frozenset, int, str]:
        if self._cached >= CACHE_LIMIT:
            for known, *_ in self._slides:
                known.clear()
            self._cached = 0
        self._cached += 1
        slide = slides[name] = self._slide(state, action, others)
        return slide

    def _slide(
        self, state: int, action: int, others: frozenset
    ) -> tuple[frozenset, int, str]:
        """Slide one animal, with other animals on the given cells.

        Returns the cells where another animal would have mattered, what to add to
        the state, and the kind of move: "solved" if this animal ends on its food,
        "endless" if it goes round for ever.
        """
        animal, way = ACTIONS[action]
        start = cell = state >> 8 * animal & 0xFF
        if cell not in CELLS:
            return frozenset(), 0, "blocked"
        table = self._table(state)
        touched = set()
        change = 0
        kind = "blocked"

        def put(at: int, new: int) -> None:
            nonlocal table, change
            change += self._code[at, new] - self._code[at, table[at]]
            table = table[:at] + bytes([new]) + table[at + 1 :]

        for _ in range(SLIDE_LIMIT):
            ahead = cell + STRIDE[way]
            if animal == GOAT and table[ahead] in WATER:
                ahead += STRIDE[way]
            terrain = table[ahead]
            if not _can_enter(animal, terrain, way):
                break
            touched.add(ahead)
            if ahead in others:
                break
            if terrain in (PIPE_WEST, PIPE_EAST):
                out = ahead + 2 * STRIDE[way]
                touched.add(out)
                if out in others:
                    break
                put(ahead, FLOOR)
                if out in CELLS:
                    put(out, PIPE_EAST if terrain == PIPE_WEST else PIPE_WEST)
            cell = ahead
            kind = "moved"
            if terrain == BUSH:
                put(cell, STUMP)
            elif terrain == TRAP and animal == MOUSE:
                put(cell, FLOOR)
                cell = CAUGHT
                kind = "caught"
                break
            elif terrain in ARROWS:
                way = terrain - ARROWS[0]
            elif (cell, animal) in self._exits and terrain in TELEPORTERS:
                out = self._exits[cell, animal]
                touched.add(out)
                if out not in others:
                    cell = out
        else:
            kind = "endless"
        if kind == "moved" and table[cell] == FOOD[animal]:
            kind = "solved"
        return frozenset(touched), change + (cell - start << 8 * animal), kind
