"""Single battles in Platinum (US, revision 1) and SoulSilver (US), played one
decision at a time.

The same interface as `battle.Battle`. Everything is read from the game's own memory,
using structures from the pret decompilations of both games. Two things are written:
the options menu's text speed and battle animations, so fights run faster, and the
battle's random number seed, to replay a position with different luck. The screens are
also blanked in saved positions, which the game cannot notice.

A battle has its own random number generator, inside its own data on the heap. The
game's other generator, at a fixed address, has no say in a battle.

When the opponent chooses: the game goes through a step of its own, `NOT_ASKED`, just
before both sides are asked. In the first turn it asks us only once the opponent has
chosen; later it asks both at once, and the opponent answers within a few frames.
`DSBattle.undecided` is saved in that step, so a new seed there makes the opponent
choose again.
"""

from __future__ import annotations

import ctypes as C
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .battle import Mon, Turn
from .libretro import Machine
from .play import OPTIONS


@dataclass(frozen=True)
class Layout:
    """Where one game keeps what is needed. The battle is found by following
    pointers: field system, its process manager, the running program, its data."""

    name: str
    texts: int  # the ROM file with all messages, then two of its parts
    move_names: int
    species_names: int
    field_system: int
    battle_program: int  # the running program's main routine during a battle


GAMES = {
    (b"CPUE", 1): Layout(
        name="Platinum",
        texts=404,
        move_names=647,
        species_names=412,
        field_system=0x021C07DC,
        battle_program=0x0203D1BD,
    ),
    (b"IPGE", 0): Layout(
        name="SoulSilver",
        texts=156,
        move_names=750,
        species_names=237,
        field_system=0x021D4158,
        battle_program=0x0203E3AD,
    ),
}
RAM = range(0x02000000, 0x02400000)

# Inside the battle's data, then inside its context. Both games agree on these.
CONTEXT, PARTIES, OPTIONS_POINTER, OUTCOME, SEED = 0x30, 0x68, 0x1B4, 0x2420, 0x2448
SIDES, STEP, MONS, MON_SIZE = 0x00, 0x08, 0x2D40, 0xC0
EXPERIENCE_TASK, TASK_STAGE = 0x178, 0x28
FOE_SLOT = 0x219D
PARTY_MON, PARTY_STATS = 236, 0x88

# Steps of the battle: about to ask both sides what to do, and waiting for them.
# Step 0 is its set-up.
NOT_ASKED, ASKING = 4, 5
# How far each side has got with answering.
CHOOSE_ACTION, CHOOSE_MOVE, WARNING, CHOSEN = 1, 4, 15, 14
# The question whether to stop learning a new move: yes there, no everywhere else.
STOP_LEARNING = 34
OUTCOMES = {1: "won", 2: "lost", 3: "draw", 4: "caught", 5: "ran", 6: "foe ran"}

# The parts of a saved state for each screen, whose first word can blank the screen.
SCREENS, BLANK = (b"GP2A", b"GP2B"), 0x80

# Places on the touch screen. FIGHT's lies between the buttons of the move menu, so a
# touch too many does nothing.
FIGHT = (128, 84)
MOVES = (64, 52), (192, 52), (64, 116), (192, 116)
YES, NO = (128, 68), (128, 140)
HOLD, LET_GO = 2, 2  # frames; the game misses presses of a single frame
LOADING_LIMIT = 1200  # frames for a battle to load
MENU_LIMIT = 240  # frames for a menu to open or close
BATTLE_LIMIT = 20_000  # frames without a decision before giving up; most take 300


class _Logger(C.Structure):
    _fields_ = [("log", C.c_void_p)]


@C.CFUNCTYPE(None, C.c_int, C.c_char_p)
def _ignore(level: int, message: bytes) -> None:
    pass


class DSMachine(Machine):
    """The DS core reads its options only if its list of them is accepted. Its
    recompiler, on by default, is then used: about 1.5 times faster, same battles.
    It also writes many lines each time a state is loaded; they are dropped here.

    Most of the work left is drawing. The screens can be blanked with `draw`, which
    doubles the speed. The game does not notice: only the picture is missing."""

    def _environment(self, command: int, data: int) -> bool:
        if command & 0xFFFF == 16:
            return True
        if command & 0xFFFF == 27:
            C.cast(data, C.POINTER(_Logger))[0].log = C.cast(_ignore, C.c_void_p)
            return True
        return super()._environment(command, data)

    def draw(self, wanted: bool) -> None:
        """Turn drawing on or off. Saved positions keep this setting."""
        state = bytearray(self.save())
        self._set_drawing(state, wanted)
        self.load(bytes(state))

    def _set_drawing(self, state: bytearray, wanted: bool) -> None:
        for at in screens(state):
            state[at] = state[at] & ~BLANK | (0 if wanted else BLANK)

    def _dark(self) -> bool:
        state = self.save()
        return any(state[at] & BLANK for at in screens(state))

    def picture(self) -> np.ndarray:
        """The next frame as an RGB array, also when drawing is turned off."""
        if not self._dark():
            return super().picture()
        self.draw(True)
        picture = super().picture()
        self.draw(False)
        return picture


def screens(state: bytes) -> list[int]:
    """Where a saved state keeps each screen's settings."""
    found, at = [], 16
    while at + 8 <= len(state) and len(found) < len(SCREENS):
        size = int.from_bytes(state[at + 4 : at + 8], "little")
        if bytes(state[at : at + 4]) in SCREENS:
            found.append(at + 16)
        if size < 16:
            break
        at += size
    return found


class Texts:
    """The game's own names of moves and species, read from the ROM."""

    def __init__(self, rom: Path, layout: Layout) -> None:
        with rom.open("rb") as file:
            file.seek(0x48)
            files = int.from_bytes(file.read(4), "little")
            file.seek(files + 8 * layout.texts)
            start, end = struct.unpack("<II", file.read(8))
            file.seek(start)
            self._data = file.read(end - start)

    def __call__(self, part: int, index: int) -> str:
        data, table = self._data, 0x10  # an archive: list of parts, names, the parts
        start = struct.unpack_from("<I", data, table + 12 + 8 * part)[0]
        images = table + struct.unpack_from("<I", data, table + 4)[0]
        images += struct.unpack_from("<I", data, images + 4)[0] + 8
        at = images + start
        seed = struct.unpack_from("<H", data, at + 2)[0]
        key = seed * 0x2FD * (index + 1) & 0xFFFF
        offset, length = struct.unpack_from("<II", data, at + 4 + 8 * index)
        offset, length = offset ^ key * 0x10001, length ^ key * 0x10001
        letters, key = [], 0x91BD3 * (index + 1)
        for code in struct.unpack_from(f"<{length}H", data, at + offset):
            letters.append(letter(code ^ key & 0xFFFF))
            key += 0x493D
        return "".join(letters)


def header(rom: Path) -> tuple[bytes, int]:
    """Which game a ROM file is, and its revision."""
    with Path(rom).open("rb") as file:
        start = file.read(0x20)
    return start[0x0C:0x10], start[0x1E]


def letter(code: int) -> str:
    for first, start, count in ((0x121, "0", 10), (0x12B, "A", 26), (0x145, "a", 26)):
        if first <= code < first + count:
            return chr(code - first + ord(start))
    marks = {0x1DE: " ", 0x1BE: "-", 0x1AE: ".", 0x1B3: "'", 0xFFFF: ""}
    return marks.get(code, "?")


def read_mon(machine: Machine, address: int) -> Mon:
    raw = machine.read(address, MON_SIZE)
    moves = struct.unpack_from("<4H", raw, 0x0C)
    known = sum(move != 0 for move in moves)
    return Mon(
        species=struct.unpack_from("<H", raw)[0],
        level=raw[0x34],
        hp=struct.unpack_from("<i", raw, 0x4C)[0],
        max_hp=struct.unpack_from("<I", raw, 0x50)[0],
        moves=moves[:known],
        pp=tuple(raw[0x2C : 0x2C + known]),
        stages=tuple(stage - 6 for stage in raw[0x19:0x20]),
        status=struct.unpack_from("<I", raw, 0x6C)[0],
        speed=struct.unpack_from("<H", raw, 0x06)[0],
    )


def party_hp(raw: bytes) -> int:
    """The HP of a party member, whose stats the game keeps scrambled."""
    personality, flags = struct.unpack_from("<IH", raw)
    hp = struct.unpack_from("<H", raw, PARTY_STATS + 6)[0]
    if flags & 1:
        return hp
    key = personality
    for _ in range(4):  # HP is the fourth half-word
        key = (key * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
    return hp ^ key >> 16


class DSBattle:
    def __new__(cls, core: Path, rom: Path, work_dir: Path) -> DSBattle:
        """Black has another engine, and so a class of its own."""
        from . import battle_gen5

        if cls is DSBattle and header(rom) in battle_gen5.GAMES:
            cls = battle_gen5.Gen5Battle
        return super().__new__(cls)

    def __init__(self, core: Path, rom: Path, work_dir: Path) -> None:
        layout = GAMES.get(header(rom))
        if not layout:
            known = ", ".join(sorted(game.name for game in GAMES.values()))
            raise ValueError(f"DS battles are only supported in Black, {known} (US)")
        self.layout = layout
        self.machine = DSMachine(core, rom, OPTIONS, work_dir)
        self.machine.run(2)
        self.undecided: bytes | None = None
        self._texts = Texts(Path(rom), layout)

    def move_name(self, move: int) -> str:
        return self._texts(self.layout.move_names, move)

    def species_name(self, species: int) -> str:
        return self._texts(self.layout.species_names, species).title()

    def _follow(self, address: int, *offsets: int) -> int | None:
        """The end of a chain of pointers, or None if one of them is not set."""
        for offset in offsets:
            address = self.machine.uint(address + offset)
            if address not in RAM:
                return None
        return address

    def _program(self) -> int | None:
        """The running program, if it is a battle."""
        program = self._follow(self.layout.field_system, 0, 0, 4)
        main = self.machine.uint(program + 4) if program else None
        return program if main == self.layout.battle_program else None

    def _find(self) -> tuple[int, int] | None:
        """The battle's data and context, once they are loaded."""
        program = self._program()
        battle = program and self._follow(program, 0x1C)
        context = battle and self._follow(battle, CONTEXT)
        return (battle, context) if context else None

    def _place(self) -> tuple[int, int]:
        found = self._find()
        if not found:
            raise RuntimeError("there is no battle")
        return found

    def in_battle(self) -> bool:
        return self._program() is not None

    def settle(self) -> None:
        """Wait for a battle that is still loading."""
        for _ in range(LOADING_LIMIT):
            found = self._find()
            if not self._program() or found and self.machine.uint(found[1] + STEP):
                return
            self.machine.run(1)

    def quick(self) -> None:
        """Fast text, no battle animations and blank screens. `machine.picture` still
        works; `machine.draw(True)` undoes the last of these."""
        self.settle()
        options = self.machine.uint(self._place()[0] + OPTIONS_POINTER)
        flags = self.machine.uint(options, 2)
        self.machine.write(options, (flags & ~15 | 2 | 0x80).to_bytes(2, "little"))
        self.machine.draw(False)

    def _result(self, battle: int) -> str | None:
        code = self.machine.uint(battle + OUTCOME, 1) & 0x3F
        return OUTCOMES.get(code, f"ended ({code})") if code else None

    def _party(self, side: int) -> int:
        battle, _ = self._place()
        return self.machine.uint(battle + PARTIES + 4 * side)

    def party_size(self) -> int:
        self.settle()
        return self.machine.uint(self._party(0) + 4)

    def look(self) -> Turn:
        machine, (battle, context) = self.machine, self._place()
        me, foe = (read_mon(machine, context + MONS + i * MON_SIZE) for i in range(2))
        # The team's own record of the one that is fighting can be a moment behind.
        party, out = self._party(1), machine.uint(context + FOE_SLOT, 1)
        waiting = sum(
            party_hp(machine.read(party + 8 + PARTY_MON * slot, PARTY_MON))
            for slot in range(machine.uint(party + 4))
            if slot != out
        )
        return Turn(me, foe, self._result(battle), max(0, foe.hp) + waiting)

    def reseed(self, seed: int) -> None:
        battle, _ = self._place()
        self.machine.write(battle + SEED, (seed & 0xFFFFFFFF).to_bytes(4, "little"))

    def _answers(self, context: int) -> tuple[int, int, int]:
        step = self.machine.uint(context + STEP)
        mine, theirs = self.machine.read(context + SIDES, 2)
        return step, mine, theirs

    def _asked(self, context: int) -> bool:
        """Is it our turn to choose, with the opponent's choice already made?"""
        return self._answers(context) == (ASKING, CHOOSE_ACTION, CHOSEN)

    def _touch(self, place: tuple[int, int]) -> None:
        # The two 256x192 screens are stacked, and the pointer spans both.
        x, y = place
        self.machine.touch = (
            round((x + 0.5) / 256 * 65534 - 32767),
            round((y + 192.5) / 384 * 65534 - 32767),
        )

    def _prompt(self, context: int) -> tuple[int, int] | None:
        """Where to touch to move on from what is on the screen, if it waits for a
        touch. New moves are refused."""
        task = self.machine.uint(context + EXPERIENCE_TASK)
        if task in RAM:
            stage = self.machine.uint(task + TASK_STAGE)
            return YES if stage == STOP_LEARNING else NO
        return NO if self._answers(context)[:2] == (ASKING, WARNING) else None

    def advance(self, remember: bool = False) -> Turn:
        """Go through messages until a decision is needed or it is over. New moves
        are refused when four are known.
        `remember` also keeps the position from before the opponent chose."""
        machine, saved, before = self.machine, None, None
        for frame in range(BATTLE_LIMIT):
            battle, context = self._place()
            if self._result(battle) or self._asked(context):
                self.undecided = saved
                return self.look()
            step = machine.uint(context + STEP)
            if remember and step == NOT_ASKED and step != before:
                saved = machine.save()
            before = step
            place, buttons = self._prompt(context), ()
            if frame % (HOLD + LET_GO) < HOLD:
                if place:
                    self._touch(place)
                elif step != ASKING:  # B cuts short the pause after a message
                    buttons = ("b",)
            machine.run(1, *buttons)
            machine.touch = None
        raise RuntimeError("the battle never reached a decision")

    def _choose(self, place: tuple[int, int], menu: int) -> int:
        """Touch a button until its menu is left, and return what comes next."""
        _, context = self._place()
        for frame in range(MENU_LIMIT):
            if frame % (HOLD + LET_GO) < HOLD:
                self._touch(place)
            self.machine.run(1)
            self.machine.touch = None
            step, mine, _ = self._answers(context)
            if step != ASKING or mine != menu:
                return mine
        raise RuntimeError("a menu did not react")

    def use(self, slot: int, remember: bool = False) -> Turn:
        """Use a move and go on to the next decision."""
        _, context = self._place()
        if not self._asked(context):
            raise RuntimeError("the game is not waiting for an action")
        pp = self.look().me.pp
        if any(pp):  # otherwise the game uses Struggle by itself
            if not (0 <= slot < len(pp) and pp[slot]):
                raise RuntimeError(f"move {slot} cannot be used")
        self._choose(FIGHT, CHOOSE_ACTION)
        if any(pp):
            for _ in range(MENU_LIMIT):
                if self._answers(context)[1] == CHOOSE_MOVE:
                    break
                self.machine.run(1)
            if self._choose(MOVES[slot], CHOOSE_MOVE) == WARNING:
                raise RuntimeError(f"move {slot} was not accepted")
        return self.advance(remember)
