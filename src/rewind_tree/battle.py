"""Single battles in FireRed (US, revision 0), played one decision at a time.

Everything is read from the game's own memory, using addresses from the pret/
pokefirered decompilation. Two things are written: the options menu's text speed and
battle animations, so fights run faster, and the random number seed, to replay a
position with different luck.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from .libretro import Machine

GAME = b"BPRE"
MONS, MON_SIZE = 0x02023BE4, 0x58
WAITING, CONTROLLER = 0x02023BC8, 0x03004FE0
OUTCOME = 0x02023E8A
ACTION_CURSOR, MOVE_CURSOR = 0x02023FF8, 0x02023FFC
OPTIONS_POINTER = 0x0300500C
RANDOM_SEED = 0x03005000
PARTY_COUNT, FOE_PARTY = 0x02024029, 0x0202402C
# The battle script command being run. B refuses to forget a move for a new one, but
# the game then asks whether to stop learning it, and B there asks it all again.
SCRIPT_POINTER, STOP_LEARNING = 0x02023D74, 0x5B

# The routine waiting for the player, in normal battles and in the first rival
# battle, which Professor Oak narrates and which has its own copies.
CHOOSE_ACTION = {0x0802E439, 0x080E763D}
CHOOSE_MOVE = {0x0802EA11, 0x080E7989}
OUTCOMES = {1: "won", 2: "lost", 3: "draw", 4: "ran"}
# Skipping the processor's idle loops is about 1.7 times faster. It gave the same
# battles, turn by turn, as running without it.
OPTIONS = {"mgba_idle_optimization": "Detect and Remove"}
# The opponent picks its move just before the player is asked, so a position saved at
# the question already contains the answer. `Battle.undecided` is saved 8 to 16
# frames earlier: a new seed there makes the opponent choose again.
SAVE_EVERY = 8
BATTLE_LIMIT = 10_000  # frames without a decision before giving up; most take 500


@dataclass(frozen=True)
class Mon:
    species: int
    level: int
    hp: int
    max_hp: int
    moves: tuple[int, ...]
    pp: tuple[int, ...]
    stages: tuple[int, ...]  # attack, defence, speed, sp. attack, sp. defence, ...
    status: int


@dataclass(frozen=True)
class Turn:
    """The position at a decision, or at the end of the battle."""

    me: Mon
    foe: Mon
    result: str | None = None
    foe_left: int = 0  # HP left in the opponent's whole team


def read_mon(machine: Machine, index: int) -> Mon:
    raw = machine.read(MONS + index * MON_SIZE, MON_SIZE)
    half = lambda at: struct.unpack_from("<H", raw, at)[0]  # noqa: E731
    moves = tuple(half(0x0C + 2 * slot) for slot in range(4))
    known = sum(move != 0 for move in moves)
    return Mon(
        species=half(0),
        level=raw[0x2A],
        hp=half(0x28),
        max_hp=half(0x2C),
        moves=moves[:known],
        pp=tuple(raw[0x24 : 0x24 + known]),
        stages=tuple(stage - 6 for stage in raw[0x19:0x20]),
        status=struct.unpack_from("<I", raw, 0x4C)[0],
    )


class Battle:
    def __init__(self, core: Path, rom: Path, work_dir: Path) -> None:
        self.machine = Machine(core, rom, OPTIONS, work_dir)
        self.machine.run(2)
        self.undecided: bytes | None = None
        if self.machine.read(0x080000AC, 4) != GAME:
            raise ValueError("battles are only supported in FireRed (US)")
        if self.machine.read(0x080000BC, 1) != b"\0":
            raise ValueError("this is not revision 0 of FireRed")

    def quick(self) -> None:
        """Fast text and no battle animations. Animations are only read when a
        battle begins, so call this before one."""
        options = self.machine.uint(OPTIONS_POINTER) + 0x14
        speed, flags = self.machine.read(options, 2)
        self.machine.write(options, bytes([speed & ~7 | 2, flags | 4]))

    def _waiting_in(self, routines: set[int]) -> bool:
        machine = self.machine
        return machine.uint(CONTROLLER) in routines and machine.uint(WAITING) & 1

    def _result(self) -> str | None:
        code = self.machine.uint(OUTCOME, 1)
        return OUTCOMES.get(code, f"ended ({code})") if code else None

    def look(self) -> Turn:
        mons = read_mon(self.machine, 0), read_mon(self.machine, 1)
        # The game clears unused places, and does not count a trainer's team.
        left = sum(self.machine.uint(FOE_PARTY + 100 * i + 86, 2) for i in range(6))
        return Turn(*mons, self._result(), left)

    def party_size(self) -> int:
        return self.machine.uint(PARTY_COUNT, 1)

    def _answer(self) -> str:
        """The button that moves the messages on without changing anything."""
        script = self.machine.uint(SCRIPT_POINTER)
        in_rom = 0x08000000 <= script < 0x09000000
        stop = in_rom and self.machine.uint(script, 1) == STOP_LEARNING
        return "a" if stop else "b"

    def reseed(self, seed: int) -> None:
        self.machine.write(RANDOM_SEED, (seed & 0xFFFFFFFF).to_bytes(4, "little"))

    def advance(self, remember: bool = False) -> Turn:
        """Go through messages until a decision is needed or it is over. New moves
        are refused when four are known.
        `remember` also keeps the position from before the opponent chose."""
        older = newer = None
        for frame in range(BATTLE_LIMIT):
            if self._result() or self._waiting_in(CHOOSE_ACTION):
                self.undecided = older
                return self.look()
            if remember and frame % SAVE_EVERY == 0:
                older, newer = newer, self.machine.save()
            self.machine.run(1, *((self._answer(),) if frame % 8 < 4 else ()))
        raise RuntimeError("the battle never reached a decision")

    def _tap(self, button: str) -> None:
        self.machine.run(4, button)
        self.machine.run(6)

    def use(self, slot: int, remember: bool = False) -> Turn:
        """Use a move and go on to the next decision."""
        machine = self.machine
        if not self._waiting_in(CHOOSE_ACTION):
            raise RuntimeError("the game is not waiting for an action")
        machine.run(4)
        for _ in range(4):
            cursor = machine.uint(ACTION_CURSOR, 1)
            if cursor == 0:
                break
            self._tap("up" if cursor & 2 else "left")
        for _ in range(30):
            if self._waiting_in(CHOOSE_MOVE):
                break
            self._tap("a")
        else:
            raise RuntimeError("the move menu never opened")
        for _ in range(4):
            wrong = machine.uint(MOVE_CURSOR, 1) ^ slot
            if not wrong:
                break
            if wrong & 1:
                self._tap("right" if slot & 1 else "left")
            else:
                self._tap("down" if slot & 2 else "up")
        if machine.uint(MOVE_CURSOR, 1) != slot:
            raise RuntimeError(f"could not select move {slot}")
        for _ in range(30):
            if not self._waiting_in(CHOOSE_MOVE):
                return self.advance(remember)
            self._tap("a")
        raise RuntimeError(f"move {slot} was not accepted")
