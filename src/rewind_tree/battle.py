"""Single battles in FireRed and Emerald (US), played one decision at a time.

Everything is read from the game's own memory, using addresses from the pret
decompilations of both games. Two things are written: the options menu's text speed and
battle animations, so fights run faster, and the random number seed, to replay a
position with different luck.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from .libretro import Machine

MON_SIZE = 0x58


@dataclass(frozen=True)
class Layout:
    """Where one game keeps its battle. The two routines are the ones that wait for
    the player to choose an action and a move."""

    name: str
    mons: int
    waiting: int
    controller: int
    outcome: int
    action_cursor: int
    move_cursor: int
    options_pointer: int
    random_seed: int
    party_count: int
    main: int
    foe_party: int
    script_pointer: int
    choose_action: frozenset[int]
    choose_move: frozenset[int]


# US versions, revision 0.
LAYOUTS = {
    b"BPRE": Layout(
        name="FireRed",
        mons=0x02023BE4,
        waiting=0x02023BC8,
        controller=0x03004FE0,
        outcome=0x02023E8A,
        action_cursor=0x02023FF8,
        move_cursor=0x02023FFC,
        options_pointer=0x0300500C,
        random_seed=0x03005000,
        party_count=0x02024029,
        main=0x030030F0,
        foe_party=0x0202402C,
        script_pointer=0x02023D74,
        # The first rival battle, which Professor Oak narrates, has its own copies.
        choose_action=frozenset({0x0802E439, 0x080E763D}),
        choose_move=frozenset({0x0802EA11, 0x080E7989}),
    ),
    b"BPEE": Layout(
        name="Emerald",
        mons=0x02024084,
        waiting=0x02024068,
        controller=0x03005D60,
        outcome=0x0202433A,
        action_cursor=0x020244AC,
        move_cursor=0x020244B0,
        options_pointer=0x03005D90,
        random_seed=0x03005D80,
        party_count=0x020244E9,
        main=0x030022C0,
        foe_party=0x02024744,
        script_pointer=0x02024214,
        choose_action=frozenset({0x08057589}),
        choose_move=frozenset({0x08057BFD}),
    ),
}

# The battle script command that asks whether to stop learning a move. B refuses to
# forget a move for a new one, but B at this question asks it all again.
STOP_LEARNING = 0x5B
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
    speed: int = 0  # before stages


@dataclass(frozen=True)
class Turn:
    """The position at a decision, or at the end of the battle."""

    me: Mon
    foe: Mon
    result: str | None = None
    foe_left: int = 0  # HP left in the opponent's whole team


def read_mon(machine: Machine, layout: Layout, index: int) -> Mon:
    raw = machine.read(layout.mons + index * MON_SIZE, MON_SIZE)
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
        speed=half(0x06),
    )


def encode(text: str) -> bytes:
    """Capital letters and spaces in the games' own character set."""
    return bytes(0 if letter == " " else ord(letter) + 0x7A for letter in text)


def decode(raw: bytes) -> str:
    letters = []
    for code in raw.split(b"\xff")[0]:
        if 0xBB <= code <= 0xD4:
            letters.append(chr(code - 0x7A))
        elif 0xD5 <= code <= 0xEE:
            letters.append(chr(code - 0xD5 + ord("a")))
        elif 0xA1 <= code <= 0xAA:
            letters.append(chr(code - 0xA1 + ord("0")))
        else:
            letters.append({0x00: " ", 0xAD: ".", 0xAE: "-", 0xB4: "'"}.get(code, "?"))
    return "".join(letters).title()


def find_names(rom: bytes, first: str, second: str, width: int) -> int:
    """Where a table of names starts, given its entries 1 and 2."""
    pad = lambda text: encode(text).ljust(width, b"\xff")[: len(text) + 1]  # noqa: E731
    at = rom.find(pad(first))
    while at >= 0:
        if rom.startswith(pad(second), at + width):
            return at - width
        at = rom.find(pad(first), at + 1)
    raise ValueError(f"no table of names starting with {first}")


class Battle:
    def __init__(self, core: Path, rom: Path, work_dir: Path) -> None:
        self.machine = Machine(core, rom, OPTIONS, work_dir)
        self.machine.run(2)
        self.undecided: bytes | None = None
        layout = LAYOUTS.get(self.machine.read(0x080000AC, 4))
        if not layout:
            raise ValueError("battles are only supported in FireRed and Emerald (US)")
        if self.machine.read(0x080000BC, 1) != b"\0":
            raise ValueError(f"this is not revision 0 of {layout.name}")
        self.layout = layout
        self._rom = Path(rom).read_bytes()
        self._moves = find_names(self._rom, "POUND", "KARATE CHOP", 13)
        self._species = find_names(self._rom, "BULBASAUR", "IVYSAUR", 11)

    def move_name(self, move: int) -> str:
        at = self._moves + 13 * move
        return decode(self._rom[at : at + 13])

    def species_name(self, species: int) -> str:
        at = self._species + 11 * species
        return decode(self._rom[at : at + 11])

    def quick(self) -> None:
        """Fast text and no battle animations. Animations are only read when a
        battle begins, so call this before one."""
        options = self.machine.uint(self.layout.options_pointer) + 0x14
        speed, flags = self.machine.read(options, 2)
        self.machine.write(options, bytes([speed & ~7 | 2, flags | 4]))

    def _waiting_in(self, routines: frozenset[int]) -> bool:
        machine = self.machine
        return (
            machine.uint(self.layout.controller) in routines
            and machine.uint(self.layout.waiting) & 1
        )

    def _result(self) -> str | None:
        code = self.machine.uint(self.layout.outcome, 1)
        return OUTCOMES.get(code, f"ended ({code})") if code else None

    def look(self) -> Turn:
        mons = (read_mon(self.machine, self.layout, i) for i in range(2))
        # The game clears unused places, and does not count a trainer's team.
        left = sum(
            self.machine.uint(self.layout.foe_party + 100 * i + 86, 2) for i in range(6)
        )
        return Turn(*mons, self._result(), left)

    def in_battle(self) -> bool:
        return bool(self.machine.uint(self.layout.main + 0x439, 1) & 2)

    def party_size(self) -> int:
        return self.machine.uint(self.layout.party_count, 1)

    def _answer(self) -> str:
        """The button that moves the messages on without changing anything."""
        script = self.machine.uint(self.layout.script_pointer)
        in_rom = 0x08000000 <= script < 0x09000000
        stop = in_rom and self.machine.uint(script, 1) == STOP_LEARNING
        return "a" if stop else "b"

    def settle(self) -> None:
        """While a battle loads, the last one's result is still in memory. Wait for
        the game to clear it."""
        for _ in range(600):
            if not self._result():
                return
            self.machine.run(1)

    def reseed(self, seed: int) -> None:
        self.machine.write(
            self.layout.random_seed, (seed & 0xFFFFFFFF).to_bytes(4, "little")
        )

    def advance(self, remember: bool = False) -> Turn:
        """Go through messages until a decision is needed or it is over. New moves
        are refused when four are known.
        `remember` also keeps the position from before the opponent chose."""
        older = newer = None
        for frame in range(BATTLE_LIMIT):
            if self._result() or self._waiting_in(self.layout.choose_action):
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
        if not self._waiting_in(self.layout.choose_action):
            raise RuntimeError("the game is not waiting for an action")
        machine.run(4)
        for _ in range(4):
            cursor = machine.uint(self.layout.action_cursor, 1)
            if cursor == 0:
                break
            self._tap("up" if cursor & 2 else "left")
        for _ in range(30):
            if self._waiting_in(self.layout.choose_move):
                break
            self._tap("a")
        else:
            raise RuntimeError("the move menu never opened")
        for _ in range(4):
            wrong = machine.uint(self.layout.move_cursor, 1) ^ slot
            if not wrong:
                break
            # With three moves the bottom right is empty, so go up before going
            # sideways, and sideways before going down.
            if wrong & 2 and not slot & 2:
                self._tap("up")
            elif wrong & 1:
                self._tap("right" if slot & 1 else "left")
            else:
                self._tap("down")
        if machine.uint(self.layout.move_cursor, 1) != slot:
            raise RuntimeError(f"could not select move {slot}")
        for _ in range(30):
            if not self._waiting_in(self.layout.choose_move):
                return self.advance(remember)
            self._tap("a")
        raise RuntimeError(f"move {slot} was not accepted")
