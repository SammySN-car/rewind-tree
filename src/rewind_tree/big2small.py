"""Big2Small, a sliding-animal puzzle, as a rewindable environment, and every position
of its puzzles.

Three animals slide until something stops them, and all three must stop on their
food. Nothing tells you when a puzzle can no longer be solved, except that a mouse
caught in a mousetrap is visibly gone.

`Big2SmallEnv` plays the real game in PyBoy. `Rules`, in `big2small_rules`, plays the
same puzzles in plain Python and never touches the emulator, so each can be checked
against the other. `explore` finds every position with `Rules`.

See `big2small_rom` for the game itself and where the addresses come from.
"""

from __future__ import annotations

import io
import logging
from array import array
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pyboy import PyBoy

from .big2small_rom import (
    ACTIONS,
    ANIMAL_AT,
    ANIMALS,
    CAUGHT,
    COLUMNS,
    DIRECTION_BITS,
    DIRECTIONS,
    MOUSE,
    PUZZLE_SIZE,
    PUZZLES,
    ROM,
    Key,
    make_key,
    read_rom,
)
from .big2small_rom import ROM_URL as ROM_URL  # for big2small_study
from .big2small_rules import Rules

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

STEP_LIMIT = 3_000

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

    Needs about 250 bytes and 50 microseconds a position.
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
