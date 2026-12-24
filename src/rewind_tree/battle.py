"""Single battles in FireRed and Emerald (US), played one decision at a time.

Everything is read from the game's own memory, using addresses from the pret
decompilations of both games. Two things are written: the options menu's text speed and
battle animations, so fights run faster, and the random number seed, to replay a
position with different luck.
"""

from __future__ import annotations

import itertools
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .libretro import Machine

MON_SIZE = 0x58
PARTY_SIZE, PARTY_MON = 6, 100
# Growth, attacks, effort and the rest: how the games shuffle a party member's blocks.
BLOCK_ORDERS = tuple(itertools.permutations("GAEM"))


@dataclass(frozen=True)
class Layout:
    """Where one game keeps its battle. The routines are the ones that wait for the
    player to choose an action, a move or the next Pokemon, and the party menu's own:
    pointing at a Pokemon, and confirming it."""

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
    choose_mon: frozenset[int]
    battle_type: int
    places: int
    party: int
    party_order: int
    party_menu: int
    questions: int
    rooted: int
    battle_pointer: int
    tasks: int
    point: int
    confirm: int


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
        choose_mon=frozenset({0x08030629, 0x080E79B9}),
        battle_type=0x02022B4C,
        places=0x02023BCE,
        party=0x02024284,
        party_order=0x0203B0DC,
        party_menu=0x0203B0A0,
        questions=0x02023E82,
        rooted=0x02023DFC,
        battle_pointer=0x02023FE8,
        tasks=0x03005090,
        point=0x0811FB29,
        confirm=0x08122C5D,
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
        choose_mon=frozenset({0x080597CD}),
        battle_type=0x02022FEC,
        places=0x0202406E,
        party=0x020244EC,
        party_order=0x0203CF00,
        party_menu=0x0203CEC8,
        questions=0x02024332,
        rooted=0x020242AC,
        battle_pointer=0x0202449C,
        tasks=0x03005E00,
        point=0x081B1371,
        confirm=0x081B3731,
    ),
}

# The battle script command that asks whether to stop learning a move. B refuses to
# forget a move for a new one, but B at this question asks it all again.
STOP_LEARNING = 0x5B
# A plain yes or no. Against a trainer: "will you switch?", before the next opponent
# comes out. In the wild: "use next Pokemon?", where no would run away.
YES_NO = 0x67
DOUBLE, TRAINER = 1, 8  # kinds of battle
COMING = 0x5C  # inside the battle's own data: who each side sends out next
# What can keep a Pokemon in: wrapped or held (conditions), rooted, and abilities.
HELD, ROOTED = 7 << 13 | 1 << 26, 1 << 10
SEEDED = 1 << 2  # by Leech Seed; kept in the same place as ROOTED
SHADOW_TAG, ARENA_TRAP, MAGNET_PULL, LEVITATE = 23, 71, 42, 26
FLYING, STEEL = 2, 8
OUTCOMES = {1: "won", 2: "lost", 3: "draw", 4: "ran"}
# Skipping the processor's idle loops is about 1.7 times faster. It gave the same
# battles, turn by turn, as running without it.
OPTIONS = {"mgba_idle_optimization": "Detect and Remove"}
# The opponent picks its move just before the player is asked, so a position saved at
# the question already contains the answer. `Battle.undecided` is saved 8 to 16
# frames earlier: a new seed there makes the opponent choose again.
SAVE_EVERY = 8
BATTLE_LIMIT = 10_000  # frames without a decision before giving up; most take 500
MENU_LIMIT = 600  # frames for the party menu to open or close

# What can be answered: 0 to 3 is a move, SWITCH + n sends out our nth Pokemon (from 0,
# in the order they had when the battle began), and STAY declines an offer to switch.
STAY, SWITCH = 9, 10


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
    seeded: bool = False  # by Leech Seed; only known while it is out

    @property
    def ails(self) -> bool:
        """Is something wrong that lasts? The game announces when it begins."""
        return bool(self.status or self.seeded)


@dataclass(frozen=True)
class Turn:
    """The position at a decision, or at the end of the battle.

    `ask` is the question: "move", "send" when another Pokemon has to come in, or
    "offer" when we may switch before the opponent's next Pokemon, which is `foe`."""

    me: Mon
    foe: Mon
    result: str | None = None
    foe_left: int = 0  # HP left in the opponent's whole team
    ask: str = "move"
    place: int = 0  # of `me` in our team, and of `foe` in theirs
    foe_place: int = 0
    team: tuple[Mon, ...] = ()  # eggs count as fainted
    foes: tuple[Mon, ...] = ()
    trapped: bool = False

    def choices(self) -> tuple[int, ...]:
        """Every answer that the game would accept."""
        mates = tuple(
            SWITCH + place
            for place, mon in enumerate(self.team)
            if mon.hp and place != self.place
        )
        if self.ask == "send":
            return mates
        if self.ask == "offer":
            return STAY, *mates
        moves = tuple(slot for slot, pp in enumerate(self.me.pp) if pp)
        return moves if self.trapped else moves + mates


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
        seeded=bool(machine.uint(layout.rooted + 4 * index) & SEEDED),
    )


def read_party(machine: Machine, address: int) -> tuple[Mon, ...]:
    """A whole team. The game keeps each member's species, moves and PP scrambled, in
    four blocks whose order also varies."""
    team = []
    for index in range(PARTY_SIZE):
        raw = machine.read(address + PARTY_MON * index, PARTY_MON)
        personality, trainer = struct.unpack_from("<II", raw)
        words = struct.unpack_from("<12I", raw, 32)
        plain = struct.pack("<12I", *(word ^ personality ^ trainer for word in words))
        order = BLOCK_ORDERS[personality % 24]
        growth, attacks, _, misc = (plain[12 * order.index(x) :][:12] for x in "GAEM")
        species = struct.unpack_from("<H", growth)[0]
        if not species:
            break
        moves = struct.unpack_from("<4H", attacks)
        known = sum(move != 0 for move in moves)
        egg = struct.unpack_from("<I", misc, 4)[0] >> 30 & 1
        hp, max_hp, _, _, speed = struct.unpack_from("<5H", raw, 86)
        team.append(
            Mon(
                species=species,
                level=raw[84],
                hp=0 if egg else hp,
                max_hp=max_hp,
                moves=moves[:known],
                pp=tuple(attacks[8 : 8 + known]),
                stages=(0,) * 7,
                status=struct.unpack_from("<I", raw, 80)[0],
                speed=speed,
            )
        )
    return tuple(team)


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

    def _command(self) -> int | None:
        """The battle script's current command."""
        script = self.machine.uint(self.layout.script_pointer)
        in_rom = 0x08000000 <= script < 0x09000000
        return self.machine.uint(script, 1) if in_rom else None

    def _question(self) -> str | None:
        """What the game is waiting for us to decide, if anything."""
        machine, layout = self.machine, self.layout
        if self._waiting_in(layout.choose_action):
            return "move"
        # The party menu is about to open. Once it has, the team is in another order.
        if self._waiting_in(layout.choose_mon):
            return "send"
        trainer = machine.uint(layout.battle_type) & TRAINER
        if trainer and self._command() == YES_NO and machine.uint(layout.questions, 1):
            return "offer"
        return None

    def look(self) -> Turn:
        machine, layout = self.machine, self.layout
        me, foe = (read_mon(machine, layout, i) for i in range(2))
        # The game clears unused places, and does not count a trainer's team.
        left = sum(machine.uint(layout.foe_party + 100 * i + 86, 2) for i in range(6))
        place, foe_place = (machine.uint(layout.places + 2 * i, 2) for i in range(2))
        team, foes = (
            list(read_party(machine, at)) for at in (layout.party, layout.foe_party)
        )
        ask = self._question() or "move"
        if ask == "offer":
            coming = machine.uint(layout.battle_pointer) + COMING
            foe_place = machine.uint(coming + 1, 1)
            foe = foes[foe_place]
        team[place], foes[foe_place] = me, foe
        return Turn(
            me,
            foe,
            self._result(),
            left,
            ask,
            place,
            foe_place,
            tuple(team),
            tuple(foes),
            self._trapped(),
        )

    def _trapped(self) -> bool:
        """Is our Pokemon kept from switching?"""
        machine, layout = self.machine, self.layout
        mine, theirs = (
            machine.read(layout.mons + i * MON_SIZE, MON_SIZE) for i in range(2)
        )
        ability, *types = mine[0x20:0x23]
        held = struct.unpack_from("<I", mine, 0x50)[0] & HELD
        return bool(
            held
            or machine.uint(layout.rooted) & ROOTED
            or theirs[0x20] == SHADOW_TAG
            or theirs[0x20] == ARENA_TRAP
            and FLYING not in types
            and ability != LEVITATE
            or theirs[0x20] == MAGNET_PULL
            and STEEL in types
        )

    def double(self) -> bool:
        return bool(self.machine.uint(self.layout.battle_type) & DOUBLE)

    def in_battle(self) -> bool:
        return bool(self.machine.uint(self.layout.main + 0x439, 1) & 2)

    def party_size(self) -> int:
        return self.machine.uint(self.layout.party_count, 1)

    def _answer(self) -> str:
        """The button that moves the messages on without changing anything."""
        return "a" if self._command() in (STOP_LEARNING, YES_NO) else "b"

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
            if self._result() or self._question():
                self.undecided = older
                return self.look()
            if remember and frame % SAVE_EVERY == 0:
                older, newer = newer, self.machine.save()
            self.machine.run(1, *((self._answer(),) if frame % 8 < 4 else ()))
        raise RuntimeError("the battle never reached a decision")

    def _tap(self, button: str) -> None:
        self.machine.run(4, button)
        self.machine.run(6)

    def _until(self, ready: Callable[[], bool], button: str = "") -> None:
        """Wait until something is true, tapping a button if one is given."""
        for frame in range(MENU_LIMIT):
            if ready():
                return
            self.machine.run(1, *((button,) if button and frame % 10 < 4 else ()))
        raise RuntimeError("a menu did not react")

    def _task(self, routine: int) -> bool:
        """Is one of the game's tasks in this routine?"""
        raw = self.machine.read(self.layout.tasks, 16 * 40)
        return any(
            raw[at + 4] and struct.unpack_from("<I", raw, at)[0] == routine
            for at in range(0, len(raw), 40)
        )

    def _pick_action(self, wanted: int) -> None:
        """Move the cursor of the first menu: fight, bag, Pokemon, run."""
        for _ in range(4):
            wrong = self.machine.uint(self.layout.action_cursor, 1) ^ wanted
            if not wrong:
                break
            if wrong & 2:
                self._tap("down" if wanted & 2 else "up")
            else:
                self._tap("right" if wanted & 1 else "left")

    def _send(self, place: int, remember: bool) -> Turn:
        """Choose a Pokemon in the party menu, which is opening."""
        machine, layout = self.machine, self.layout
        self._until(lambda: self._task(layout.point))
        order = machine.read(layout.party_order, PARTY_SIZE // 2)
        places = [part for byte in order for part in (byte >> 4, byte & 15)]
        row = places.index(place)
        self._until(lambda: machine.uint(layout.party_menu + 9, 1) == row, "down")
        self._until(lambda: self._task(layout.confirm), "a")
        self._until(
            lambda: not (self._task(layout.confirm) or self._task(layout.point)), "a"
        )
        return self.advance(remember)

    def use(self, slot: int, remember: bool = False) -> Turn:
        """Give an answer, such as a move, and go on to the next decision."""
        machine = self.machine
        ask = self._question()
        if not ask:
            raise RuntimeError("the game is not waiting for an action")
        if slot >= STAY or ask != "move":
            if slot not in self.look().choices():
                raise RuntimeError(f"{slot} is not a possible answer now")
            if slot == STAY:
                self._until(lambda: self._question() != "offer", "b")
                return self.advance(remember)
            if ask == "offer":
                self._until(lambda: self._question() == "send", "a")
            elif ask == "move":
                machine.run(4)
                self._pick_action(2)
                self._until(lambda: self._question() == "send", "a")
            return self._send(slot - SWITCH, remember)
        machine.run(4)
        self._pick_action(0)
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
