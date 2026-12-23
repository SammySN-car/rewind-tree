"""Single battles in Pokemon Black, played in the real game.

These need three things that are not in the repository: the melonDS DS core, the
player's own ROM, and the recorded session `runs/play/black`. Without them they skip.

One process can only run one DS game, so the game lives in a process of its own. The
functions called `do_...` run there and send back what they saw.
"""

import itertools
import random
import struct
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pytest
from test_battle_ds import CORE, recorded_rom, scramble

from rewind_tree import battle_gen5
from rewind_tree.battle_ds import DSBattle
from rewind_tree.play import ROOT, read_state

SESSION = ROOT / "runs" / "play" / "black"
TALKING, CHEREN = 15, 16  # before Cheren's battle, and its introduction
GRASS = 44  # standing in tall grass
ROM, MISSING = recorded_rom(SESSION, CHEREN, "to Cheren battle")
needs_black = pytest.mark.skipif(ROM is None, reason=MISSING)
TACKLE, TAIL_WHIP = range(2)
TEPIG, OSHAWOTT = 498, 501
PARTY_MON, MAX_HP = 220, 22
EMBER, TELEPORT = 52, 100

battle = loading = opening = first = None  # in the game's own process


def test_a_mersenne_twister_is_seeded_the_usual_way():
    words = struct.unpack("<625I", battle_gen5.twister(12345))
    assert words[:624] == tuple(np.random.RandomState(12345).get_state()[1])
    assert words[624] == 624


def test_texts_are_unscrambled():
    key, codes = (0x7C89 + 3 * 0x2983) & 0xFFFF, []
    for code in [ord(letter) for letter in "Tail Whip"] + [0xFFFF, 0x1234]:
        codes.append(code ^ key)
        key = (key * 8 | key >> 13) & 0xFFFF
    assert battle_gen5.decode(tuple(codes), 3) == "Tail Whip"


def test_a_pokemon_is_read():
    raw = bytearray(battle_gen5.MON_SIZE)
    struct.pack_into("<3H", raw, 0x0C, TEPIG, 30, 21)
    raw[0x18] = 9
    struct.pack_into("<6I", raw, 0x1C, 0, 0, 0, 0, 4, 0)
    struct.pack_into("<5H", raw, 0xEE, 11, 12, 13, 14, 15)
    raw[0xFC:0x103] = bytes([7, 5, 6, 6, 8, 4, 6])
    struct.pack_into("<HB11xHB", raw, 0x104, 33, 35, 39, 0)
    mon = battle_gen5.read_mon(bytes(raw))
    assert (mon.species, mon.level, mon.hp, mon.max_hp) == (TEPIG, 9, 21, 30)
    assert (mon.moves, mon.pp) == ((33, 39), (35, 0))
    # The game puts speed last; the coach expects it third.
    assert (mon.stages, mon.speed) == ((1, -1, 2, 0, 0, -2, 0), 15)
    assert mon.status == 0x10  # a burn


def open_black(rom, folder):
    global battle, loading, opening, first
    battle = DSBattle(CORE, rom, folder)
    battle.machine.load(read_state(SESSION, TALKING))
    for frame in range(6000):
        if battle.in_battle():
            break
        battle.machine.run(1, *(("b",) if frame % 60 < 4 else ()))
    loading = battle.machine.save()
    battle.machine.load(read_state(SESSION, CHEREN))
    battle.quick()
    first, opening = battle.advance(remember=True), battle.undecided


@pytest.fixture(scope="module")
def black(tmp_path_factory):
    folder = tmp_path_factory.mktemp("core")
    with ProcessPoolExecutor(1, initializer=open_black, initargs=(ROM, folder)) as pool:
        yield lambda job, *args: pool.submit(job, *args).result()


def seeded(state, name):
    battle.machine.load(state)
    battle.reseed(random.Random(name).getrandbits(32))
    return battle.advance()


def do_look():
    names = [battle.move_name(move) for move in first.me.moves]
    turn = seeded(opening, "look")
    picture = battle.machine.picture()
    unmoved = battle.look() == turn
    species = battle.species_name(first.foe.species)
    return type(battle), first, names, species, battle.party_size(), picture, unmoved


@needs_black
def test_the_position_is_read_from_memory(black):
    kind, turn, names, species, party, picture, unmoved = black(do_look)
    assert kind is battle_gen5.Gen5Battle
    me, foe = turn.me, turn.foe
    assert (me.species, me.level, me.hp, me.max_hp) == (TEPIG, 5, MAX_HP, MAX_HP)
    assert (me.moves, me.pp, me.speed) == ((33, 39), (35, 30), 10)
    assert (foe.species, foe.level, foe.hp, foe.max_hp) == (OSHAWOTT, 5, 20, 20)
    assert me.stages == foe.stages == (0,) * 7
    assert (turn.result, turn.foe_left, party) == (None, 20, 1)
    assert (names, species) == (["Tackle", "Tail Whip"], "Oshawott")
    # Drawing is off, and still the 3D scene is on the upper screen.
    assert picture.shape == (384, 256, 3)
    assert len(set(map(tuple, picture[:192:8, ::8].reshape(-1, 3)))) > 20
    assert unmoved


def do_outside():
    battle.machine.load(read_state(SESSION, TALKING))
    outside = battle.in_battle()
    with pytest.raises(RuntimeError, match="no battle"):
        battle.look()
    battle.machine.load(loading)
    inside, found = battle.in_battle(), battle._find()
    return outside, inside, found, battle.party_size()


@needs_black
def test_there_is_a_battle_only_during_one(black):
    assert black(do_outside) == (False, True, None, 1)


def do_fights(names):
    stories = []
    for name in names:
        story = [seeded(opening, name)]
        while not story[-1].result:
            story.append(battle.use(len(story) % 2))
        stories.append(story)
    return stories


@needs_black
def test_the_same_seed_repeats_a_whole_fight_and_others_differ(black):
    a, b, again = black(do_fights, "aba")
    assert a == again != b
    assert a[0] == b[0] == black(do_look)[1]
    assert a[-1].result and len(a) > 3


def do_foe_moves():
    """The opponent's moves in the second turn, with new seeds from before it chose
    and from the question. Cheren always opens with Tackle."""
    seeded(opening, "choice")
    turn, before = battle.use(TAIL_WHIP, remember=True), battle.undecided
    question = battle.machine.save()
    found = []
    for state in (before, question):
        moves, damage = [], []
        for name in range(8):
            battle.machine.load(state)
            battle.reseed(random.Random(name).getrandbits(32))
            if state is before:
                assert battle.advance() == turn
            after = battle.use(TACKLE)
            used = [a - b for a, b in zip(turn.foe.pp, after.foe.pp, strict=True)]
            moves.append(used.index(1))
            damage.append(turn.foe.hp - after.foe.hp)
        found.append((set(moves), set(damage)))
    return found


@needs_black
def test_the_opponent_chooses_after_undecided_and_before_the_question(black):
    (moves, _), (fixed, damage) = black(do_foe_moves)
    assert moves == {TACKLE, TAIL_WHIP}
    assert len(fixed) == 1
    assert len(damage) > 1  # the luck of the moves themselves is still open


def do_seed():
    battle.machine.load(opening)
    battle.reseed(7)
    layout, luck = battle.layout, random.Random(7)
    seed = battle.machine.uint(layout.battle_seed, 8)
    twister = battle.machine.read(layout.shared_generator, 2500)
    return seed == luck.getrandbits(64), twister == battle_gen5.twister(
        luck.getrandbits(32)
    )


@needs_black
def test_a_seed_sets_both_generators(black):
    assert black(do_seed) == (True, True)


def edited(raw, moves=None, pp=20, hp=None, level=None, experience=None):
    """A party member with some values changed, scrambled as the game keeps it."""
    raw = bytearray(raw)
    personality, _, total = struct.unpack_from("<IHH", raw)
    order = list(itertools.permutations(range(4)))[(personality >> 13 & 31) % 24]
    blocks, stats = scramble(raw[8:0x88], total), scramble(raw[0x88:], personality)
    if experience:
        struct.pack_into("<I", blocks, 32 * order.index(0) + 8, experience)
    if moves:
        slots = [*moves, 0, 0, 0][:4]
        struct.pack_into("<4H4B", blocks, 32 * order.index(1), *slots, *[pp] * 4)
    if level:
        stats[4] = level
    if hp:
        struct.pack_into("<H", stats, 6, hp)
    total = sum(struct.unpack("<64H", blocks)) & 0xFFFF
    struct.pack_into("<H", raw, 6, total)
    raw[8:0x88], raw[0x88:] = scramble(blocks, total), scramble(stats, personality)
    return bytes(raw)


def begin(mine=None, theirs=None, twin=False, state=None):
    """A battle with changed teams, which are read while it loads."""
    machine = battle.machine
    machine.load(state or loading)
    setup = machine.uint(battle._program() + 0x10)
    for team, changes in ((0x24, mine), (0x28, theirs)):
        at = machine.uint(setup + team)
        raw = edited(machine.read(at + 8, PARTY_MON), **(changes or {}))
        machine.write(at + 8, raw)
        if twin and theirs is changes:
            machine.write(at + 8 + PARTY_MON, raw)
            machine.write(at + 4, b"\2")
    battle.quick()
    return battle.advance()


def do_struggle():
    begin({"moves": (33, 39), "pp": 1}, {"moves": (39,)})
    used = [battle.use(TACKLE)]
    with pytest.raises(RuntimeError, match="cannot be used"):
        battle.use(TACKLE)
    used.append(battle.use(TAIL_WHIP))
    used.append(battle.use(TACKLE))  # nothing is left, so the game uses Struggle
    return used


@needs_black
def test_a_move_without_pp_is_not_used(black):
    one, two, three = black(do_struggle)
    assert (one.me.pp, two.me.pp) == ((0, 1), (0, 0))
    assert three.me.pp == (0, 0)
    assert three.foe.hp < two.foe.hp and three.me.hp < two.me.hp


def do_end(mine, theirs, slot, twin=False):
    story = [begin(mine, theirs, twin)]
    while not story[-1].result and len(story) < 12:
        story.append(battle.use(slot))
    return story


@needs_black
def test_every_ending_is_recognised(black):
    weak = {"hp": 1}
    lost = black(do_end, weak, {"moves": (33,)}, TAIL_WHIP)[-1]
    assert (lost.result, lost.me.hp, lost.foe_left) == ("lost", 0, 20)
    won = black(do_end, None, weak, TACKLE)[-1]
    assert (won.result, won.foe.hp, won.foe_left) == ("won", 0, 0)
    draw = black(do_end, {"moves": (120,)}, weak, 0)[-1]  # Self-Destruct
    assert (draw.result, draw.me.hp, draw.foe.hp) == ("draw", 0, 0)


@needs_black
def test_beating_the_first_of_two_pokemon_is_not_a_win(black):
    story = black(do_end, None, {"hp": 1}, TACKLE, True)
    left = [turn.foe_left for turn in story]
    assert (left[0], left[-1], sorted(left, reverse=True)) == (2, 0, left)
    results = {turn.foe_left: turn.result for turn in story}
    assert results == {2: None, 1: None, 0: "won"}


@needs_black
@pytest.mark.parametrize(
    "known, after",
    [((33, 39, 10, 45), (33, 39, 10, 45)), ((33, 39, 10), (33, 39, 10, EMBER))],
)
def test_a_fifth_move_is_refused_after_the_final_blow(black, known, after):
    """Tepig is offered Ember at level 7."""
    mine = {"moves": known, "level": 6, "experience": 230}
    before, last = black(do_end, mine, {"hp": 1}, TACKLE)
    assert (before.me.level, before.me.moves) == (6, known)
    assert (last.result, last.me.level, last.me.moves) == ("won", 7, after)
    assert last.me.max_hp > before.me.max_hp


def do_wild():
    battle.machine.load(read_state(SESSION, GRASS))
    for way in itertools.islice(itertools.cycle(["down", "up"]), 40):
        for frame in range(45):
            if battle.in_battle():
                break
            battle.machine.run(1, *(("b", way) if frame < 40 else ()))
    state = battle.machine.save()
    begin(state=state)
    normal = battle.use(TAIL_WHIP)
    begin(None, {"moves": (TELEPORT,)}, state=state)
    return normal, battle.use(TAIL_WHIP)


@needs_black
def test_a_wild_pokemon_can_be_fought_and_can_get_away(black):
    normal, last = black(do_wild)
    assert (normal.result, normal.foe.species, normal.foe.level) == (None, 506, 2)
    assert (last.result, last.foe.hp > 0) == ("ran", True)


def do_double():
    battle.machine.load(opening)
    setup = battle.machine.uint(battle._place())
    battle.machine.write(setup + battle_gen5.RULE, b"\1")
    battle.quick()


@needs_black
def test_battles_of_two_against_two_are_refused(black):
    with pytest.raises(ValueError, match="only single battles"):
        black(do_double)
