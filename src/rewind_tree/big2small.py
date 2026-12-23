"""Big2Small, a sliding-animal puzzle, as a rewindable environment and as a model.

Three animals slide until something stops them, and all three must stop on their
food. Nothing tells you when a puzzle can no longer be solved, except that a mouse
caught in a mousetrap is visibly gone.

`Big2SmallEnv` plays the real game in PyBoy. `Rules` plays the same puzzles in plain
Python and never touches the emulator, so each can be checked against the other.

The game is GPL-3.0-or-later and is not part of this repository. Put the official
v1.0.0 release at roms/big2small/big2small.gb. Puzzles are read from it at run time.

The addresses come from the symbol file made by building the v1.0.0 source with
RGBDS 0.4.2. That build differs from the release in one music note (stored twice)
and the header checksum, so its symbols are valid for the release.
"""

from __future__ import annotations

import hashlib
import io
import logging
from array import array
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pyboy import PyBoy

ROM = Path(__file__).resolve().parents[2] / "roms" / "big2small" / "big2small.gb"
ROM_SHA256 = "59c096333f93c12c8eb25a5fcffa2be15001abcd5d20b9a82c2bc2dae7e625b2"
ROM_URL = "https://github.com/mdsteele/big2small/releases/download/v1.0.0/big2small.gb"

PUZZLES = 40
PUZZLE_POINTERS = 0xE615  # file offset of DataX_Puzzles_puzz_ptr_arr (03:6615)
PUZZLE_SIZE = 138

# Work RAM
PUZZLE_STATE = 0xC100  # Ram_PuzzleState_puzz: terrain, animals and settings
SELECTED = 0xC18C  # Ram_SelectedAnimal_u8
MOVE_DIRS = 0xC18D  # Ram_MoveDirs_u8: where the selected animal can go
PUZZLE_STATUS = 0xC200  # Ram_Progress_file: one byte of flags per puzzle
CURRENT_PUZZLE = 0xC278  # its FILE_CurrentPuzzleNumber_u8
SOLVED_FLAG = 0x02

# Code, all in bank 0
BEGIN_PUZZLE = 0x217A  # Main_BeginPuzzle
AT_REST = 0x21FE  # Main_PuzzleCommand: runs once per frame while waiting for input
MOVE_BEGINS = 0x166B  # Main_AnimalMoving
VICTORY = 0x2982  # Main_Victory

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
STEP_LIMIT = 3_000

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


# --- The real game ----------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    key: Key
    frames: int
    kind: str  # "blocked", "moved", "caught" (the mouse, in a trap) or "solved"


class Big2SmallEnv:
    """One puzzle in the emulator. One step moves one animal until all is at rest.

    Two bytes of the game's memory are written, once, as it begins the first puzzle
    of a new game, and none after that:

    - the current puzzle number, because a new game has only puzzle 0 unlocked;
    - that puzzle's "solved" flag, which makes the game skip its dialogue, as it
      does for a player returning to a solved puzzle.

    The game itself then loads the puzzle, so terrain, animals and rules are its own.
    """

    def __init__(self, puzzle: int = 0, render: bool = False, rom: Path = ROM) -> None:
        if not 0 <= puzzle < PUZZLES:
            raise ValueError(f"puzzle must be from 0 to {PUZZLES - 1}")
        read_rom(rom)
        logging.getLogger("pyboy").setLevel(logging.ERROR)
        self.puzzle = puzzle
        self.render = render
        self.gb = PyBoy(
            str(rom),
            window="null",
            sound_emulated=False,
            cgb=False,
            log_level="ERROR",
            ram_file=io.BytesIO(bytes(0x2000)),  # ignore any save beside the ROM
        )
        self._begun = self._moving = self._solved = False
        self._rested = 0
        self.gb.hook_register(0, BEGIN_PUZZLE, self._on_begin, None)
        self.gb.hook_register(0, AT_REST, self._on_rest, None)
        self.gb.hook_register(0, MOVE_BEGINS, self._on_move, None)
        self.gb.hook_register(0, VICTORY, self._on_victory, None)
        for _ in range(100):  # through the title, menu and maps to the first puzzle
            self.gb.button_press("a")
            self._tick(4)
            self.gb.button_release("a")
            for _ in range(26):
                self._tick(1)
            if self._begun:
                break
        self._wait()
        self.start = self.save()

    def _on_begin(self, _: object) -> None:
        if not self._begun:
            self.gb.memory[CURRENT_PUZZLE] = self.puzzle
            self.gb.memory[PUZZLE_STATUS + self.puzzle] |= SOLVED_FLAG
            self._begun = True

    def _on_rest(self, _: object) -> None:
        self._rested += 1

    def _on_move(self, _: object) -> None:
        self._moving, self._rested = True, 0

    def _on_victory(self, _: object) -> None:
        self._solved = True

    def _tick(self, count: int) -> None:
        self.gb.tick(count, self.render, False)

    def _wait(self) -> int:
        """Run until the game waits for input. It must be seen waiting for two
        frames, or a button released during the move would still count as held."""
        frames = 0
        while self._rested < 2 and not self._solved:
            self._tick(1)
            frames += 1
            if frames > STEP_LIMIT:
                raise RuntimeError("the game never came to rest")
        return frames

    def _press(self, button: str) -> int:
        self._moving, self._rested = False, 0
        self.gb.button_press(button)
        self._tick(2)
        self.gb.button_release(button)
        self._rested = 0
        return 2 + self._wait()

    def _select(self, animal: int) -> int:
        frames = 0
        for _ in range(3):
            if self.gb.memory[SELECTED] == animal:
                break
            frames += self._press("a")
        return frames

    def close(self) -> None:
        self.gb.stop(save=False)

    def save(self) -> bytes:
        buffer = io.BytesIO()
        self.gb.save_state(buffer)
        return buffer.getvalue()

    def load(self, state: bytes) -> None:
        self.gb.load_state(io.BytesIO(state))
        self._solved = False

    @property
    def solved(self) -> bool:
        return self._solved

    @property
    def key(self) -> Key:
        end = PUZZLE_STATE + PUZZLE_SIZE
        return make_key(bytes(self.gb.memory[PUZZLE_STATE:end]))

    def playable(self) -> list[int]:
        """The animals that are in this puzzle and have not been caught."""
        memory = self.gb.memory
        cells = [memory[PUZZLE_STATE + at] for at in ANIMAL_AT]
        return [animal for animal, cell in enumerate(cells) if cell & 0x0F < COLUMNS]

    def legal_moves(self) -> list[int]:
        """Moves the game allows now. Selects each animal in turn, as a player
        would, and reads the arrows the game draws around it."""
        moves = []
        for animal in self.playable():
            self._select(animal)
            open_ways = self.gb.memory[MOVE_DIRS]
            moves += [
                4 * animal + way
                for way, bit in enumerate(DIRECTION_BITS)
                if open_ways & bit
            ]
        return moves

    def step(self, action: int) -> Step:
        if self._solved:
            raise RuntimeError("the puzzle is solved; load a saved state first")
        animal, way = ACTIONS[action]
        if animal not in self.playable():
            return Step(self.key, 0, "blocked")
        had_mouse = MOUSE in self.playable()
        frames = self._select(animal) + self._press(DIRECTIONS[way])
        if self._solved:
            kind = "solved"
        elif had_mouse and MOUSE not in self.playable():
            kind = "caught"
        else:
            kind = "moved" if self._moving else "blocked"
        return Step(self.key, frames, kind)

    def picture(self) -> bytes:
        """The current screen as a small PNG. Needs render=True."""
        out = io.BytesIO()
        image = self.gb.screen.image.convert("L").quantize(4)
        image.save(out, "PNG", optimize=True)
        return out.getvalue()


# --- The rules, without the game ----------------------------------------------------

# Terrain codes. Those from WATER up are water, then mouse holes, then walls.
EMPTY, STUMP = 0, 8
FOOD = (11, 12, 13)  # peanut, apple, cheese
BUSH = 14
TRAP = 15
PIPE_WEST, PIPE_EAST = 16, 17  # the end of a pipe sticking out of a wall
ARROWS = {18: 0, 19: 1, 20: 2, 21: 3}  # up, down, right, left
# Which animal a teleporter takes, and which byte after its row says where to.
TELEPORTERS = {
    22: (ELEPHANT, 0x0F),
    23: (GOAT, 0x0E),
    24: (MOUSE, 0x0E),
    25: (MOUSE, 0x0F),
}
WATER, MOUSE_HOLE, WALL = 26, 53, 56
OFFSETS = (-16, 16, 1, -1)
EAST, WEST = 2, 3


class Rules:
    """One puzzle's rules in plain Python, written from the game's source.

    A state is one integer: the three animals' cells and the number of a terrain
    layout, since only bushes, pipes and traps ever change the terrain.
    """

    def __init__(self, puzzle: int, rom: Path = ROM) -> None:
        data = read_rom(rom)
        at = PUZZLE_POINTERS + 2 * puzzle
        begin = int.from_bytes(data[at : at + 2], "little")  # bank 1: same offset
        layout = data[begin : begin + PUZZLE_SIZE]
        self.puzzle = puzzle
        self.layouts = [layout]
        self.numbers = {layout: 0}
        self.start = self._pack([layout[at] for at in ANIMAL_AT], 0)
        par = layout[0x7A:0x7C]
        self.par = int(f"{par[1]:02x}{par[0]:02x}")

    @staticmethod
    def _pack(cells: list[int], layout: int) -> int:
        return cells[0] | cells[1] << 8 | cells[2] << 16 | layout << 24

    def _changed(self, layout: int, *changes: tuple[int, int]) -> int:
        new = bytearray(self.layouts[layout])
        for cell, value in changes:
            new[cell] = value
        number = self.numbers.setdefault(bytes(new), len(self.layouts))
        if number == len(self.layouts):
            self.layouts.append(bytes(new))
        return number

    @staticmethod
    def cells(state: int) -> list[int]:
        return [state & 0xFF, state >> 8 & 0xFF, state >> 16 & 0xFF]

    def key(self, state: int) -> Key:
        terrain = self.layouts[state >> 24]
        return (*self.cells(state), bytes(terrain[cell] for cell in CELLS))

    def on_food(self, state: int) -> int:
        """How many animals are on their own food. One that is not in this puzzle
        counts, as in the game: its cell points at a byte holding its food."""
        terrain = self.layouts[state >> 24]
        return sum(
            terrain[cell] == food
            for cell, food in zip(self.cells(state), FOOD, strict=True)
        )

    @staticmethod
    def _target(
        terrain: bytes, cells: list[int], animal: int, cell: int, way: int
    ) -> int | None:
        """The cell the animal moves to next, or None if it is stopped."""
        row, column = divmod(cell, 16)
        leaping = False
        while True:
            if (0, ROWS - 1, COLUMNS - 1, 0)[way] == (row, row, column, column)[way]:
                return None
            cell += OFFSETS[way]
            row, column = divmod(cell, 16)
            kind = terrain[cell]
            if kind >= WALL:
                return None
            if kind >= MOUSE_HOLE:
                if animal != MOUSE:
                    return None
                break
            if kind < WATER:
                break
            if animal != GOAT or leaping:  # only a goat leaps, over one cell
                return None
            leaping = True
        must_be_free = cell
        if kind in (PIPE_WEST, PIPE_EAST):
            push = EAST if kind == PIPE_WEST else WEST
            if animal != ELEPHANT or way != push:
                return None
            must_be_free = cell + 2 * OFFSETS[way]
        elif kind == BUSH and animal != GOAT:
            return None
        return None if must_be_free in cells else cell

    def move(self, state: int, action: int) -> tuple[int, str]:
        """The state after a move, and what kind of move it was, as in `Step`."""
        animal, way = ACTIONS[action]
        cells, number = self.cells(state), state >> 24
        if cells[animal] & 0x0F >= COLUMNS:
            return state, "blocked"
        kind = "blocked"
        slid = set()
        while True:
            terrain = self.layouts[number]
            cell = self._target(terrain, cells, animal, cells[animal], way)
            if cell is None:
                break
            kind = "moved"
            cells[animal] = cell
            here = terrain[cell]
            if here in (PIPE_WEST, PIPE_EAST):
                other_end = PIPE_EAST if here == PIPE_WEST else PIPE_WEST
                far = cell + 2 * OFFSETS[way]
                number = self._changed(number, (cell, EMPTY), (far, other_end))
            elif here in ARROWS:
                way = ARROWS[here]
            elif here in TELEPORTERS:
                rider, column = TELEPORTERS[here]
                exit_cell = terrain[cell & 0xF0 | column]
                if rider == animal and exit_cell not in cells:
                    cells[animal] = exit_cell
            elif here == TRAP and animal == MOUSE:
                cells[MOUSE] = CAUGHT
                number = self._changed(number, (cell, EMPTY), (CAUGHT, 0))
                return self._pack(cells, number), "caught"
            elif here == BUSH:
                number = self._changed(number, (cell, STUMP))
            now = (cells[animal], way, number)
            if now in slid:
                raise RuntimeError("this move never ends")
            slid.add(now)
        after = self._pack(cells, number)
        if kind == "moved" and self.on_food(after) == 3:
            kind = "solved"
        return after, kind


# --- Every position of a puzzle -------------------------------------------------------


class TooManyPositions(Exception):
    pass


@dataclass(frozen=True)
class Graph:
    """Every position that can be reached from the start of one puzzle.

    Positions are numbered in breadth-first order, so 0 is the start. The game stops
    when a puzzle is solved, so solved positions lead nowhere.
    """

    puzzle: int
    par: int
    states: np.ndarray  # as in `Rules`
    moves: np.ndarray  # row per position, column per action; -1 where blocked
    depth: np.ndarray  # fewest moves from the start
    food: np.ndarray  # animals on their food; 3 means solved
    caught: np.ndarray  # whether the mouse is gone
    to_go: np.ndarray  # fewest moves to the solution; -1 at a dead end

    @property
    def solved(self) -> np.ndarray:
        return self.food == len(ANIMALS)

    @property
    def alive(self) -> np.ndarray:
        """Whether the puzzle can still be solved from here."""
        return self.to_go >= 0

    @property
    def shortest(self) -> int | None:
        return int(self.depth[self.solved].min()) if self.solved.any() else None

    @property
    def silent(self) -> np.ndarray:
        """Dead ends that nothing on the screen gives away."""
        return ~self.alive & ~self.caught

    def route(self, position: int) -> list[int]:
        """A shortest list of actions from the start to a position."""
        actions: list[int] = []
        while position:
            rows, columns = np.nonzero(self.moves[:position] == position)
            actions.append(int(columns[0]))
            position = int(rows[0])  # the earliest, so the least deep
        return actions[::-1]


def explore(puzzle: int, limit: int = 3_000_000, rom: Path = ROM) -> Graph:
    """Find every reachable position of a puzzle by breadth-first search.

    Needs about 250 bytes and 70 microseconds a position.
    """
    rules = Rules(puzzle, rom)
    has_mouse = rules.cells(rules.start)[MOUSE] & 0x0F < COLUMNS
    number = {rules.start: 0}
    states, depth = array("q", [rules.start]), array("i", [0])
    moves, food, caught = array("i"), bytearray(), bytearray()
    position = 0
    while position < len(states):
        state = states[position]
        food.append(rules.on_food(state))
        caught.append(has_mouse and rules.cells(state)[MOUSE] == CAUGHT)
        for action in range(len(ACTIONS)):
            if food[-1] == len(ANIMALS):
                moves.append(-1)
                continue
            after, kind = rules.move(state, action)
            if kind == "blocked":
                moves.append(-1)
                continue
            to = number.setdefault(after, len(states))
            if to == len(states):
                states.append(after)
                depth.append(depth[position] + 1)
            moves.append(to)
        position += 1
        if len(states) > limit:
            raise TooManyPositions(f"puzzle {puzzle} has more than {limit:,}")
    del number
    table = np.frombuffer(moves, np.int32).reshape(-1, len(ACTIONS))
    food_array = np.frombuffer(bytes(food), np.uint8)
    return Graph(
        puzzle,
        rules.par,
        np.frombuffer(states, np.int64),
        table,
        np.frombuffer(depth, np.int32),
        food_array,
        np.frombuffer(bytes(caught), np.bool_),
        moves_to_go(table, food_array == len(ANIMALS)),
    )


def moves_to_go(moves: np.ndarray, goal: np.ndarray) -> np.ndarray:
    """The fewest moves from each position to a goal, or -1 if there is no way.

    Grows backwards from the goals, one move at a time.
    """
    to_go = np.where(goal, 0, -1).astype(np.int16)
    waiting = np.flatnonzero(~goal)
    distance = 0
    while waiting.size:
        # A blocked move, -1, reads the extra last entry, which is never reached.
        leads = np.append(to_go >= 0, False)[moves[waiting]].any(axis=1)
        if not leads.any():
            break
        distance += 1
        to_go[waiting[leads]] = distance
        waiting = waiting[~leads]
    return to_go
