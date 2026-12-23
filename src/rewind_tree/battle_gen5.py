"""Single battles in Pokemon Black (US and Europe), played one decision at a time.

The same interface as `battle_ds.DSBattle`, which hands this game over to here. The
fifth generation has another engine than the fourth, so the places in memory are
different too. They were found by watching the game's memory and reading its code while
it ran. The names of its source files are still in there: the ones below in quotes.

A battle is a "btl_server", which works out what happens, and one "btl_client" for each
side, which chooses or shows it. All of them are machines that go through numbered
steps, and everything here is read from those.

Two generators matter. The battle's own one decides damage, critical hits and
accuracy; the game starts it from the clock, when the battle begins. The opponent
chooses with the other, a Mersenne Twister that the whole game shares and that moves
on every frame. `reseed` sets both.

When the opponent chooses: at the start of each turn, a few frames before we are
asked. `undecided` is saved just before that, so a new seed there makes it choose again.
"""

from __future__ import annotations

import random
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .battle import Mon, Turn
from .battle_ds import (
    BATTLE_LIMIT,
    FIGHT,
    HOLD,
    LET_GO,
    LOADING_LIMIT,
    MENU_LIMIT,
    MOVES,
    DSBattle,
    DSMachine,
    header,
)
from .play import OPTIONS


@dataclass(frozen=True)
class Layout:
    """Where one game keeps what is needed. The last ones are routines, which tell
    what the server and the clients are doing."""

    name: str
    texts: int  # the ROM file with all names, then two of its parts
    move_names: int
    species_names: int
    program: int  # leads to the running program
    battle_overlay: int  # the part of the ROM that runs a battle
    battle_seed: int
    shared_generator: int
    turns: int  # server: taking turns
    endings: frozenset[int]  # server: the result is known
    choose_action: int  # our client
    choose_move: int
    opponent: int  # the other client: choosing
    experience: int  # our client: showing experience, level ups and new moves


GAMES = {
    (b"IRBO", 0): Layout(
        name="Black",
        texts=244,
        move_names=203,
        species_names=70,
        program=0x022161E0,
        battle_overlay=93,
        battle_seed=0x021F6368,
        shared_generator=0x02215354,
        turns=0x021BACAD,
        endings=frozenset(
            {0x021BB43D, 0x021BB485, 0x021BB3F9, 0x021BB369, 0x021BB3B1, 0x021BB321}
        ),
        choose_action=0x021CE4D1,
        choose_move=0x021CEA95,
        opponent=0x021D0771,
        experience=0x021D2A21,
    ),
}

# Inside the battle, its set-up, the server and a client.
SETUP, SERVER, OUR_CLIENT, THEIR_CLIENT = 0x00, 0x08, 0x10, 0x14
TEXT_SPEED, SETTINGS, ANIMATIONS = 0x43C, 0x473, 0x04
RULE, SINGLE = 0x04, 0
TEAMS, AFTER_TURN, RESULT = 0x10, 0x48, 0xAA
CLIENT_MESSAGE, CLIENT_STEP, CLIENT_CHOICE, CLIENT_SHOWS = 0x58, 0xC8, 0xD0, 0x17C
# A team is six pointers and a count. The first Pokemon is the one that is fighting.
FIRST_TEAM, TEAM_SIZE, COUNT = 0x04, 0x1C, 0x18
MON_SIZE, STATS, STAGES, MOVE_LIST, MOVE_SIZE = 0x142, 0xEE, 0xFC, 0x104, 14
CONDITIONS = 0x1C
# Paralysis, sleep, freeze, burn and poison, as the other games write them.
STATUS = {1: 0x40, 2: 0x07, 3: 0x20, 4: 0x10, 5: 0x08}

# Steps of a turn: beginning, waiting for both sides to choose, showing what happened.
NEW_TURN, WAITING, SHOWING = 0, 3, 7
ESCAPED = 5  # what comes after the turn: one of the two got away
READY = 4  # our client shows the main menu
MOVES_SHOWN = 3
CHOSEN = 3  # the opponent
# The question whether to give up on a new move, and its first answer. B refuses a new
# move, but at this question it would go back to the start.
QUESTION, GIVE_UP_MESSAGE, GIVE_UP = 12, 7, (128, 55)
RESULTS = {0: "lost", 1: "won", 2: "draw", 5: "caught"}

MULTIPLIER, INCREMENT = 0x5D588B656C078965, 0x269EC3


# Which parts of the console are on, counted back from the end of a saved state's first
# part, as it is while the game runs. One bit is the drawing of 3D scenes.
POWER, POWER_ON, DRAW_3D = 787, 0x820F, 0x04


class Gen5Machine(DSMachine):
    """The battles are 3D scenes, which are also drawn for a blank screen. Turning
    that off as well makes them another fifth faster. The game does not notice."""

    def _set_drawing(self, state: bytearray, wanted: bool) -> None:
        super()._set_drawing(state, wanted)
        at = 16 + int.from_bytes(state[20:24], "little") - POWER
        power = int.from_bytes(state[at : at + 2], "little")
        if power | DRAW_3D == POWER_ON:
            state[at] = power & 0xFF & ~DRAW_3D | (DRAW_3D if wanted else 0)

    def picture(self) -> np.ndarray:
        """What is on the screen, as an RGB array. While drawing is off the game stays
        where it is, as a 3D scene needs a few frames to appear."""
        if not self._dark():
            return super().picture()
        state = self.save()
        self.draw(True)
        self.run(3)
        picture = super().picture()
        self.load(state)
        return picture


class Gen5Texts:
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
        at += struct.unpack_from("<I", data, at + 12)[0]
        offset, length = struct.unpack_from("<IH", data, at + 4 + 8 * index)
        return decode(struct.unpack_from(f"<{length}H", data, at + offset), index)


def decode(codes: tuple[int, ...], index: int) -> str:
    """Text number `index` of a part. The key turns by three bits for each letter."""
    letters, key = [], 0x7C89 + 0x2983 * index & 0xFFFF
    for code in codes:
        if code ^ key == 0xFFFF:
            break
        letters.append(chr(code ^ key))
        key = (key << 3 | key >> 13) & 0xFFFF
    return "".join(letters)


def twister(seed: int) -> bytes:
    """A freshly seeded Mersenne Twister, as the game keeps it."""
    words = [seed]
    for index in range(1, 624):
        last = words[-1]
        words.append(0x6C078965 * (last ^ last >> 30) + index & 0xFFFFFFFF)
    return struct.pack("<625I", *words, 624)


def read_mon(raw: bytes) -> Mon:
    species, max_hp, hp = struct.unpack_from("<3H", raw, 0x0C)
    attack, defence, sp_attack, sp_defence, speed, *rest = (
        stage - 6 for stage in raw[STAGES : STAGES + 7]
    )
    slots = [raw[MOVE_LIST + MOVE_SIZE * slot :][:MOVE_SIZE] for slot in range(4)]
    known = [slot for slot in slots if slot[:2] != b"\0\0"]
    conditions = struct.unpack_from("<6I", raw, CONDITIONS)
    return Mon(
        species=species,
        level=raw[0x18],
        hp=hp,
        max_hp=max_hp,
        moves=tuple(int.from_bytes(slot[:2], "little") for slot in known),
        pp=tuple(slot[2] for slot in known),
        stages=(attack, defence, speed, sp_attack, sp_defence, *rest),
        status=sum(bit for index, bit in STATUS.items() if conditions[index] & 7),
        speed=struct.unpack_from("<H", raw, STATS + 8)[0],
    )


class Gen5Battle(DSBattle):
    def __init__(self, core: Path, rom: Path, work_dir: Path) -> None:
        self.layout = GAMES[header(rom)]
        self.machine = Gen5Machine(core, rom, OPTIONS, work_dir)
        self.machine.run(2)
        self.undecided: bytes | None = None
        self._texts = Gen5Texts(Path(rom), self.layout)

    def _program(self) -> int | None:
        """The running program, if it is a battle."""
        game = self._follow(self.layout.program, 0, 0x14)
        program = self._follow(game + 8, 0, 8) if game else None
        overlay = self.machine.uint(program + 4) if program else None
        return program if overlay == self.layout.battle_overlay else None

    def _find(self) -> int | None:
        """The battle's data, once both sides are loaded."""
        program = self._program()
        battle = program and self._follow(program, 0x14)
        ready = battle and all(
            self._follow(battle, part) for part in (SERVER, OUR_CLIENT, THEIR_CLIENT)
        )
        return battle if ready else None

    def _place(self) -> int:
        battle = self._find()
        if not battle:
            raise RuntimeError("there is no battle")
        return battle

    def settle(self) -> None:
        """Wait for a battle that is still loading."""
        for _ in range(LOADING_LIMIT):
            if not self._program() or self._find():
                return
            self.machine.run(1)

    def quick(self) -> None:
        """Fast text, no battle animations and blank screens. `machine.picture` still
        works; `machine.draw(True)` undoes the last of these."""
        self.settle()
        machine, battle = self.machine, self._place()
        if self.machine.uint(self.machine.uint(battle + SETUP) + RULE) != SINGLE:
            raise ValueError("only single battles are supported")
        machine.write(battle + TEXT_SPEED, b"\2")
        settings = machine.uint(battle + SETTINGS, 1)
        machine.write(battle + SETTINGS, bytes([settings & ~ANIMATIONS]))
        machine.draw(False)

    def _team(self, side: int) -> list[bytes]:
        machine = self.machine
        teams = machine.uint(machine.uint(self._place() + SERVER) + TEAMS)
        team = teams + FIRST_TEAM + side * TEAM_SIZE
        return [
            machine.read(machine.uint(team + 4 * slot), MON_SIZE)
            for slot in range(machine.uint(team + COUNT, 1))
        ]

    def party_size(self) -> int:
        self.settle()
        return len(self._team(0))

    def _server(self) -> tuple[int, int]:
        server = self.machine.uint(self._place() + SERVER)
        return self._pair(server)

    def _pair(self, address: int) -> tuple[int, int]:
        return struct.unpack("<II", self.machine.read(address, 8))

    def _ours(self) -> tuple[int, int]:
        """What our client is asking, and how far it has got."""
        client = self.machine.uint(self._place() + OUR_CLIENT)
        return self._pair(client + CLIENT_CHOICE)

    def _giving_up(self) -> bool:
        """Does the game ask whether to give up on a new move?"""
        client = self.machine.uint(self._place() + OUR_CLIENT)
        return (
            self._pair(client + CLIENT_SHOWS) == (self.layout.experience, QUESTION)
            and self.machine.uint(client + CLIENT_MESSAGE, 2) == GIVE_UP_MESSAGE
        )

    def _asked(self) -> bool:
        """Is it our turn to choose, with the opponent's choice already made?"""
        layout = self.layout
        client = self.machine.uint(self._place() + THEIR_CLIENT)
        return (
            self._server() == (layout.turns, WAITING)
            and self._pair(client + CLIENT_STEP) == (layout.opponent, CHOSEN)
            and self._ours() == (layout.choose_action, READY)
        )

    def _result(self) -> str | None:
        server = self.machine.uint(self._place() + SERVER)
        doing = self._pair(server)
        if doing == (self.layout.turns, SHOWING):
            return "ran" if self.machine.uint(server + AFTER_TURN) == ESCAPED else None
        if doing[0] not in self.layout.endings:
            return None
        code = self.machine.uint(server + RESULT, 2)
        return RESULTS.get(code, f"ended ({code})")

    def look(self) -> Turn:
        mine, theirs = ([read_mon(raw) for raw in self._team(i)] for i in range(2))
        left = sum(mon.hp for mon in theirs)
        return Turn(mine[0], theirs[0], self._result(), left)

    def reseed(self, seed: int) -> None:
        self._place()
        luck, layout = random.Random(seed), self.layout
        battle = struct.pack("<3Q", luck.getrandbits(64), MULTIPLIER, INCREMENT)
        self.machine.write(layout.battle_seed, battle)
        self.machine.write(layout.shared_generator, twister(luck.getrandbits(32)))

    def advance(self, remember: bool = False) -> Turn:
        """Go through messages until a decision is needed or it is over. New moves
        are refused when four are known.
        `remember` also keeps the position from before the opponent chose."""
        machine, saved, before = self.machine, None, None
        for frame in range(BATTLE_LIMIT):
            if self._result() or self._asked():
                self.undecided = saved
                return self.look()
            step = self._server()
            if remember and step == (self.layout.turns, NEW_TURN) != before:
                saved = machine.save()
            before = step
            buttons = ()
            if frame % (HOLD + LET_GO) < HOLD:
                if self._giving_up():
                    self._touch(GIVE_UP)
                elif step != (self.layout.turns, WAITING):
                    buttons = ("b",)  # cuts short the pause after a message
            machine.run(1, *buttons)
            machine.touch = None
        raise RuntimeError("the battle never reached a decision")

    def _until(self, ready: Callable[[], bool]) -> None:
        for _ in range(MENU_LIMIT):
            if ready():
                return
            self.machine.run(1)
        raise RuntimeError("a menu did not react")

    def _leave(self, place: tuple[int, int], menu: tuple[int, int]) -> None:
        """Touch a button until its menu is left."""
        for frame in range(MENU_LIMIT):
            if frame % (HOLD + LET_GO) < HOLD:
                self._touch(place)
            self.machine.run(1)
            self.machine.touch = None
            if self._ours() != menu:
                return
        raise RuntimeError("a menu did not react")

    def use(self, slot: int, remember: bool = False) -> Turn:
        """Use a move and go on to the next decision."""
        if not self._asked():
            raise RuntimeError("the game is not waiting for an action")
        layout, pp = self.layout, self.look().me.pp
        if any(pp):  # otherwise the game uses Struggle by itself
            if not (0 <= slot < len(pp) and pp[slot]):
                raise RuntimeError(f"move {slot} cannot be used")
        self._leave(FIGHT, (layout.choose_action, READY))
        if any(pp):
            menu = layout.choose_move, MOVES_SHOWN
            self._until(lambda: self._ours() == menu)
            self._leave(MOVES[slot], menu)
            self._until(lambda: self._ours()[0] != layout.choose_move)
        return self.advance(remember)
