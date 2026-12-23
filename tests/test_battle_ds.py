"""Single battles in the DS games, played in the real games.

These need three things that are not in the repository: the melonDS DS core, the
player's own ROMs, and the recorded sessions `runs/play/platinum` and
`runs/play/soulsilver`. Without them they skip.
"""

import itertools
import json
import random
import struct
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from rewind_tree import battle_ds
from rewind_tree.play import ROOT, read_state

CORE = ROOT / "cores" / "melondsds" / "melondsds_libretro.dll"
SESSION = ROOT / "runs" / "play" / "platinum"
BEFORE, BARRY = 39, 40  # the step before the first battle, and its introduction
YOUNGSTER = 97  # a trainer's battle that is loading
SOUL_SESSION = ROOT / "runs" / "play" / "soulsilver"
RIVAL = 97  # the rival is talking; his battle has not begun
SCRATCH, LEER = range(2)
CHIMCHAR, PIPLUP = 390, 393
EMBER = 52


def recorded_rom(session, step, note):
    """A session's ROM, or why the tests cannot run."""
    if not CORE.exists():
        return None, "the melonDS DS core is not downloaded"
    try:
        lines = (session / "log.jsonl").read_text(encoding="utf-8").splitlines()
        steps = {entry["step"]: entry for entry in map(json.loads, lines)}
        rom = Path(steps[0]["rom"])
        if not rom.exists():
            return None, f"the ROM of the {session.name} session is not here"
        if steps[step]["note"] != note:
            return None, f"this is a different {session.name} session"
        if not any((session / f"{step}.{end}").exists() for end in ("state", "delta")):
            return None, f"the {session.name} session has lost step {step}"
    except (OSError, KeyError, IndexError):
        return None, f"there is no recorded {session.name} session"
    return rom, ""


ROM, MISSING = recorded_rom(SESSION, BARRY, "accept Barry's battle")
platinum = pytest.mark.skipif(ROM is None, reason=MISSING)
SOUL_ROM, SOUL_MISSING = recorded_rom(SOUL_SESSION, RIVAL, "round the fence, east")


@pytest.fixture(scope="module")
def battle(tmp_path_factory):
    return battle_ds.DSBattle(CORE, ROM, tmp_path_factory.mktemp("core"))


@pytest.fixture(scope="module")
def opening(battle):
    """The position just before the first decision, and what it leads to."""
    battle.machine.load(read_state(SESSION, BARRY))
    battle.quick()
    turn = battle.advance(remember=True)
    assert turn.result is None
    return battle.undecided, turn


def seeded(battle, state, name):
    battle.machine.load(state)
    battle.reseed(random.Random(name).getrandbits(32))
    return battle.advance()


def test_other_games_are_refused(tmp_path):
    rom = tmp_path / "game.nds"
    rom.write_bytes(bytes(0x0C) + b"IREO" + bytes(0x200))
    with pytest.raises(ValueError, match="only supported in"):
        battle_ds.DSBattle(CORE, rom, tmp_path)


def test_hp_is_unscrambled_only_when_needed():
    raw = bytearray(battle_ds.PARTY_MON)
    struct.pack_into("<IH", raw, 0, 12345, 1)
    struct.pack_into("<H", raw, battle_ds.PARTY_STATS + 6, 20)
    assert battle_ds.party_hp(bytes(raw)) == 20
    raw[4] = 0
    raw[0x88:] = scramble(raw[0x88:], 12345)
    assert raw[0x8E:0x90] != b"\x14\0"
    assert battle_ds.party_hp(bytes(raw)) == 20


@platinum
def test_the_position_is_read_from_memory(battle, opening):
    _, turn = opening
    me, foe = turn.me, turn.foe
    assert (me.species, me.level, me.hp, me.max_hp) == (CHIMCHAR, 5, 19, 19)
    assert (me.moves, me.pp, me.speed) == ((10, 43), (35, 30), 11)
    assert (foe.species, foe.level, foe.hp, foe.max_hp) == (PIPLUP, 5, 20, 20)
    assert me.stages == foe.stages == (0,) * 7
    assert turn.foe_left == 20
    assert battle.party_size() == 1
    assert [battle.move_name(move) for move in me.moves] == ["Scratch", "Leer"]
    assert battle.species_name(foe.species) == "Piplup"


@platinum
def test_there_is_a_battle_only_during_one(battle, opening):
    battle.machine.load(opening[0])
    assert battle.in_battle()
    battle.machine.load(read_state(SESSION, BEFORE))
    assert not battle.in_battle()
    with pytest.raises(RuntimeError, match="no battle"):
        battle.look()


@platinum
def test_pictures_work_while_drawing_is_off(battle, opening):
    seeded(battle, opening[0], "picture")
    picture = battle.machine.picture()
    assert picture.shape == (384, 256, 3)
    assert len(set(map(tuple, picture[::8, ::8].reshape(-1, 3)))) > 20


@platinum
def test_the_same_seed_repeats_and_other_seeds_differ(battle, opening):
    def one_turn(name):
        seeded(battle, opening[0], name)
        return battle.use(SCRATCH)

    seen = [one_turn(name) for name in "ab"]
    assert one_turn("a") == seen[0]
    assert len(set(seen)) > 1


@platinum
def test_undecided_leads_back_to_the_same_decision(battle, opening):
    before, first = opening
    turn = seeded(battle, before, "undecided")
    assert turn == first
    for slot in (LEER, SCRATCH):
        turn, before = battle.use(slot, remember=True), battle.undecided
        asked = battle.machine.save()
        assert seeded(battle, before, "again") == turn
        battle.machine.load(asked)


@platinum
@pytest.mark.parametrize("turns", [0, 1])
def test_the_opponent_chooses_after_undecided_and_before_the_question(
    battle, opening, turns
):
    """A new seed changes the opponent's move from `undecided`, but not once the
    player is asked: by then the answer is in the saved position. The game does this
    differently in the first turn, so look at the second one too."""
    state, turn = opening
    for _ in range(turns):
        seeded(battle, state, "choice")
        turn, state = battle.use(LEER, remember=True), battle.undecided

    seeds = [random.Random(name).getrandbits(32) for name in (0, 7)]

    def foe_moves(position, asked):
        found = set()
        for seed in seeds:
            battle.machine.load(position)
            battle.reseed(seed)
            if not asked:
                battle.advance()
            after = battle.use(LEER).foe.pp
            used = [a - b for a, b in zip(turn.foe.pp, after, strict=True)]
            found.add(used.index(1))
        return found

    battle.machine.load(state)
    battle.advance()
    question = battle.machine.save()
    assert len(foe_moves(state, asked=False)) == 2
    assert len(foe_moves(question, asked=True)) == 1


@platinum
def test_a_position_at_a_question_has_nothing_from_before_it(battle, opening):
    seeded(battle, opening[0], 0)
    battle.advance(remember=True)
    assert battle.undecided is None


@platinum
def test_a_move_without_pp_is_not_used_and_a_loss_is_recognised(battle, opening):
    battle.machine.load(opening[0])
    mine = battle._place()[1] + battle_ds.MONS
    battle.machine.write(mine + 0x2C, b"\1")
    battle.advance()
    turn = battle.use(SCRATCH)
    assert (turn.result, turn.me.pp) == (None, (0, 30))
    with pytest.raises(RuntimeError, match="cannot be used"):
        battle.use(SCRATCH)
    battle.machine.write(mine + 0x4C, b"\1")
    for _ in range(8):
        turn = battle.use(LEER)
        if turn.result:
            break
    assert (turn.result, turn.me.hp) == ("lost", 0)
    assert 0 < turn.foe_left == turn.foe.hp < 20


@platinum
def test_beating_the_first_of_two_pokemon_is_not_a_win(battle):
    """No recorded opponent has two, so this one gets its own twin."""
    battle.machine.load(read_state(SESSION, YOUNGSTER))
    battle.quick()
    team = battle._party(1)
    twin = battle.machine.read(team + 8, battle_ds.PARTY_MON)
    battle.machine.write(team + 8 + battle_ds.PARTY_MON, twin)
    battle.machine.write(team + 4, b"\2")
    turn = battle.advance()
    assert turn.foe_left == 2 * turn.foe.hp == 38
    turn = battle.use(2)  # Ember
    assert (turn.result, turn.foe.hp, turn.foe_left) == (None, 19, 19)
    assert (turn.me.level, turn.me.moves) == (9, (10, 43, EMBER, 269))


def scramble(raw, seed):
    """The games' own scrambling; doing it twice undoes it."""
    words = list(struct.unpack(f"<{len(raw) // 2}H", raw))
    for index in range(len(words)):
        seed = (seed * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        words[index] ^= seed >> 16
    return bytearray(struct.pack(f"<{len(words)}H", *words))


def teach(battle, level, experience, moves):
    """Rewrite our party member and its copy in the battle."""
    machine, (_, context) = battle.machine, battle._place()
    address = battle._party(0) + 8
    raw = bytearray(machine.read(address, battle_ds.PARTY_MON))
    personality, _, total = struct.unpack_from("<IHH", raw)
    order = list(itertools.permutations(range(4)))[(personality >> 13 & 31) % 24]
    blocks, stats = scramble(raw[8:0x88], total), scramble(raw[0x88:], personality)
    pp = bytes(20 for _ in moves)
    struct.pack_into("<I", blocks, 32 * order.index(0) + 8, experience)
    struct.pack_into("<4H4s", blocks, 32 * order.index(1), *moves, pp)
    stats[4] = level
    total = sum(struct.unpack("<64H", blocks)) & 0xFFFF
    struct.pack_into("<H", raw, 6, total)
    raw[8:0x88], raw[0x88:] = scramble(blocks, total), scramble(stats, personality)
    machine.write(address, bytes(raw))
    mine = context + battle_ds.MONS
    machine.write(mine + 0x0C, struct.pack("<4H", *moves))
    machine.write(mine + 0x2C, pp)
    machine.write(mine + 0x34, bytes([level]))
    machine.write(mine + 0x64, struct.pack("<I", experience))


@platinum
def test_a_fifth_move_is_refused_after_the_final_blow(battle, opening):
    """Chimchar is offered Ember at level 7. The HP at the end includes what the
    level up added, and the level up also raised the maximum by as much."""
    known = (10, 43, 33, 45)
    battle.machine.load(opening[0])
    teach(battle, 6, 230, known)
    _, context = battle._place()
    battle.machine.write(context + battle_ds.MONS + battle_ds.MON_SIZE + 0x4C, b"\1")
    before = battle.advance()
    assert (before.me.level, before.me.moves, before.foe.hp) == (6, known, 1)
    seen, run = [], battle.machine.run

    def watched(frames=1, *buttons):
        run(frames, *buttons)
        me = battle_ds.read_mon(battle.machine, context + battle_ds.MONS)
        task = battle.machine.uint(context + battle_ds.EXPERIENCE_TASK)
        if task in battle_ds.RAM:
            stage = battle.machine.uint(task + battle_ds.TASK_STAGE)
            seen.append((stage, me.max_hp, me.hp))

    battle.machine.run = watched
    try:
        after = battle.use(SCRATCH)
    finally:
        battle.machine.run = run
    assert (after.result, after.foe_left) == ("won", 0)
    assert (after.me.level, after.me.moves) == (7, known)
    assert battle_ds.STOP_LEARNING in {stage for stage, *_ in seen}
    assert after.me.max_hp > before.me.max_hp
    last = [hp for _, max_hp, hp in seen if max_hp == before.me.max_hp][-1]
    assert after.me.hp - (after.me.max_hp - before.me.max_hp) == last


def play_rival(rom, folder):
    """SoulSilver's first rival battle. One process can only run one DS game, so this
    has its own."""
    battle = battle_ds.DSBattle(CORE, rom, folder)
    battle.machine.load(read_state(SOUL_SESSION, RIVAL))
    assert not battle.in_battle()
    for frame in range(600):
        if battle.in_battle():
            break
        battle.machine.run(1, *(("b",) if frame % 30 < 4 else ()))
    battle.quick()
    first, state = battle.advance(remember=True), battle.undecided
    names = [battle.move_name(move) for move in first.me.moves]
    stories = [(seeded(battle, state, name), battle.use(0)) for name in "ab"]
    _, context = battle._place()
    foe = context + battle_ds.MONS + battle_ds.MON_SIZE
    battle.machine.write(foe + 0x4C, b"\1")
    return battle.party_size(), names, first, stories, battle.use(0)


@pytest.mark.skipif(SOUL_ROM is None, reason=SOUL_MISSING)
def test_soulsilver_works_the_same_way(tmp_path):
    with ProcessPoolExecutor(1) as pool:
        party, names, first, stories, last = pool.submit(
            play_rival, SOUL_ROM, tmp_path
        ).result()
    assert (party, names) == (1, ["Tackle", "Leer", "SmokeScreen"])
    me, foe = first.me, first.foe
    assert (me.species, me.level, me.hp, me.pp) == (155, 7, 23, (35, 30, 20))
    assert (foe.species, foe.level, foe.hp, foe.moves) == (158, 5, 20, (10, 43))
    assert stories[0] != stories[1]
    assert all(story[0] == first for story in stories)
    assert (last.result, last.foe_left) == ("won", 0)
