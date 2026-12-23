"""Single FireRed battles, in the real game.

These need three things that are not in the repository: the mGBA core, the player's own
FireRed ROM, and the recorded session `runs/play/firered`. Without them they skip.
"""

import json
import random
import struct

import pytest

from rewind_tree import battle as battles
from rewind_tree import coach
from rewind_tree.play import ROOT, read_state

SESSION = ROOT / "runs" / "play" / "firered"
RIVAL, CAMPER = 11, 88  # steps just before a one-Pokemon and a two-Pokemon trainer
TACKLE, GROWL, LEECH_SEED, VINE_WHIP = range(4)
GEODUDE, SANDSHREW = 74, 27


def recorded_rom():
    """The session's ROM, or why the tests cannot run."""
    if not coach.CORE.exists():
        return None, "the mGBA core is not downloaded"
    try:
        lines = (SESSION / "log.jsonl").read_text(encoding="utf-8").splitlines()
        steps = {step["step"]: step for step in map(json.loads, lines)}
        rom = battles.Path(steps[0]["rom"])
        if not rom.exists():
            return None, "the session's FireRed ROM is not here"
        for number, place in ((RIVAL, "4.3"), (CAMPER, "6.2")):
            if (steps[number]["map"], steps[number]["battle"]) != (place, True):
                return None, "this is a different FireRed session"
            read_state(SESSION, number)
    except (OSError, KeyError, IndexError):
        return None, "there is no recorded FireRed session"
    return rom, ""


ROM, MISSING = recorded_rom()
pytestmark = pytest.mark.skipif(ROM is None, reason=MISSING)


@pytest.fixture(scope="module")
def battle(tmp_path_factory):
    return battles.Battle(coach.CORE, ROM, tmp_path_factory.mktemp("core"))


@pytest.fixture(scope="module")
def openings(battle):
    """Each battle's position just before its first decision."""
    found = {}
    for step in (RIVAL, CAMPER):
        battle.machine.load(read_state(SESSION, step))
        battle.quick()
        turn = battle.advance(remember=True)
        assert turn.result is None
        found[step] = battle.undecided, turn
    return found


def seeded(battle, state, name):
    battle.machine.load(state)
    battle.reseed(random.Random(name).getrandbits(32))
    return battle.advance()


def test_the_position_is_read_from_memory(battle, openings):
    _, rival = openings[RIVAL]
    assert (rival.me.species, rival.me.level, rival.me.hp) == (1, 5, 20)
    assert battle.species_name(rival.foe.species) == "Charmander"
    assert (rival.me.moves, rival.me.pp) == ((33, 45), (35, 40))
    assert (rival.foe.species, rival.foe.hp, rival.foe.moves) == (4, 18, (10, 45))
    assert rival.me.stages == rival.foe.stages == (0,) * 7
    _, camper = openings[CAMPER]
    assert [battle.move_name(move) for move in camper.me.moves] == [
        "Tackle",
        "Growl",
        "Leech Seed",
        "Vine Whip",
    ]
    assert (camper.me.level, camper.me.hp, camper.foe.species) == (10, 31, GEODUDE)


def test_the_same_seed_repeats_and_other_seeds_differ(battle, openings):
    state, _ = openings[CAMPER]

    def one_turn(name):
        seeded(battle, state, name)
        return battle.use(TACKLE)

    seen = [one_turn(name) for name in "abcdef"]
    assert one_turn("a") == seen[0]
    assert len(set(seen)) > 1


@pytest.mark.parametrize("step, plan", [(RIVAL, (1, 0, 0)), (CAMPER, (2, 1, 3))])
def test_undecided_leads_back_to_the_same_decision(battle, openings, step, plan):
    """Leech Seed, a stat change, a faint, a level up and a new opponent included."""
    state, first = openings[step]
    turn, before = seeded(battle, state, "undecided"), state
    assert turn == first
    for slot in plan:
        asked = battle.machine.save()
        for name in range(3):
            assert seeded(battle, before, name) == turn
        battle.machine.load(asked)
        turn, before = battle.use(slot, remember=True), battle.undecided
        assert turn.result is None
    if step == CAMPER:
        assert (turn.foe.species, turn.me.level) == (SANDSHREW, 11)


def test_the_opponent_chooses_after_undecided_and_before_the_question(battle, openings):
    """A new seed changes the opponent's move from `undecided`, but not once the
    player is asked: by then the answer is in the saved position."""
    state, _ = openings[CAMPER]

    def foe_move():
        before = battle.look().foe.pp
        after = battle.use(GROWL).foe.pp
        return [a - b for a, b in zip(before, after, strict=True)].index(1)

    fresh = set()
    for name in range(6):
        seeded(battle, state, name)
        if name == 0:
            asked = battle.machine.save()
        fresh.add(foe_move())
    fixed = set()
    for seed in range(4):
        battle.machine.load(asked)
        battle.reseed(random.Random(seed).getrandbits(32))
        fixed.add(foe_move())
    assert len(fresh) == 2
    assert len(fixed) == 1


def finish(battle, monkeypatch, state, plan, seed):
    monkeypatch.setattr(coach, "_battle", battle)
    return coach._fight((state, plan, seed))


def test_a_win_reports_the_hp_from_before_the_level_up(battle, openings, monkeypatch):
    seen = []
    use = battle.use

    def watched(slot, remember=False):
        run = battle.machine.run

        def run_and_look(frames=1, *buttons):
            for _ in range(frames):
                run(1, *buttons)
                me = battles.read_mon(battle.machine, battle.layout, 0)
                seen.append((me.max_hp, me.hp))

        monkeypatch.setattr(battle.machine, "run", run_and_look)
        try:
            return use(slot, remember)
        finally:
            monkeypatch.setattr(battle.machine, "run", run)

    monkeypatch.setattr(battle, "use", watched)
    fight = finish(battle, monkeypatch, openings[RIVAL][0], (TACKLE,), 5000)
    assert (fight.result, fight.foe_hp) == ("won", 0)
    assert seen[-1][0] == 22  # level 6
    before = [hp for max_hp, hp in seen if max_hp == 20]
    assert fight.hp == before[-1] == seen[-1][1] - 2


def test_a_loss_is_recognised(battle, openings, monkeypatch):
    fight = finish(battle, monkeypatch, openings[RIVAL][0], (GROWL,), 1)
    assert (fight.result, fight.hp) == ("lost", 0)
    assert fight.foe_hp == 18


def test_beating_the_first_of_two_pokemon_is_not_a_win(battle, openings, monkeypatch):
    fight = finish(battle, monkeypatch, openings[CAMPER][0], (VINE_WHIP,), 1)
    assert (fight.result, fight.foe_hp) == ("won", 0)
    assert battle.look().foe.species == SANDSHREW
    assert fight.turns >= 2


def test_a_move_without_pp_is_not_pressed(battle, openings, monkeypatch):
    state, _ = openings[RIVAL]
    battle.machine.load(state)
    pp = battle.layout.mons + 0x24
    battle.machine.write(pp, b"\1")
    fight = finish(battle, monkeypatch, battle.machine.save(), (TACKLE,), 1)
    assert (fight.result, fight.turns) == ("no PP", 1)


def test_a_position_at_a_question_has_nothing_from_before_it(battle, openings):
    seeded(battle, openings[RIVAL][0], 0)
    battle.advance(remember=True)
    assert battle.undecided is None


def near_level_up(battle, experience):
    """Write the first party member's experience, which the game keeps scrambled."""
    party = battle.layout.foe_party + 6 * 100
    raw = bytearray(battle.machine.read(party, 100))
    personality, trainer = struct.unpack_from("<II", raw)
    key = personality ^ trainer
    words = [word ^ key for word in struct.unpack_from("<12I", raw, 32)]
    # The growth block's place, for each of the 24 orders the game can use.
    place = [0, 0, 0, 0, 0, 0, 1, 1, 2, 3, 2, 3, 1, 1, 2, 3, 2, 3, 1, 1, 2, 3, 2, 3]
    words[3 * place[personality % 24] + 1] = experience
    total = sum(struct.unpack("<24H", struct.pack("<12I", *words))) & 0xFFFF
    struct.pack_into("<H", raw, 28, total)
    struct.pack_into("<12I", raw, 32, *(word ^ key for word in words))
    battle.machine.write(party, bytes(raw))


def test_a_fifth_move_is_refused_and_the_battle_goes_on(battle):
    battle.machine.load(read_state(SESSION, 99))
    battle.quick()
    near_level_up(battle, 2030)  # level 15, where a new move is offered, is at 2035
    battle.advance(remember=True)
    battle.machine.load(battle.undecided)
    battle.reseed(3)  # a fight in which the first opponent faints
    turn = battle.advance()
    known = turn.me.moves
    assert (turn.me.level, len(known)) == (14, 4)
    for _ in range(12):
        turn = battle.use(VINE_WHIP if turn.me.pp[VINE_WHIP] else TACKLE)
        if turn.result or turn.me.level > 14:
            break
    assert (turn.me.level, turn.me.moves) == (15, known)


@pytest.fixture
def quiet_coach(battle):
    made = coach.Coach.__new__(coach.Coach)
    made.battle = battle
    return made


def test_battles_that_cannot_be_judged_are_refused(battle, quiet_coach):
    with pytest.raises(ValueError, match="no battle has begun"):
        quiet_coach.start(read_state(SESSION, 90))
    battle.machine.load(read_state(SESSION, RIVAL))
    battle.machine.write(battle.layout.party_count, b"\2")
    with pytest.raises(ValueError, match="one Pokemon on our side"):
        quiet_coach.start(battle.machine.save())
    state, turn = quiet_coach.start(read_state(SESSION, RIVAL))
    battle.machine.load(state)
    battle.advance()
    with pytest.raises(ValueError, match="before the battle's first question"):
        quiet_coach.start(battle.machine.save())


def test_hp_left_counts_the_whole_opposing_team(battle, openings):
    _, rival = openings[RIVAL]
    assert rival.foe_left == rival.foe.hp
    state, camper = openings[CAMPER]
    assert camper.foe_left > camper.foe.hp
    waiting = camper.foe_left - camper.foe.hp
    turn = seeded(battle, state, "team")
    turn = battle.use(TACKLE)
    assert turn.foe_left == turn.foe.hp + waiting


@pytest.mark.parametrize("moves", [2, 3, 4])
def test_every_move_can_be_chosen_after_every_other(battle, openings, moves):
    """The menu's empty places depend on how many moves are known."""
    state, _ = openings[CAMPER]
    battle.machine.load(state)
    battle.advance()
    mon = battle.layout.mons
    for slot in range(moves, 4):
        battle.machine.write(mon + 0x0C + 2 * slot, b"\0\0")
        battle.machine.write(mon + 0x24 + slot, b"\0")
    asked = battle.machine.save()
    for before in range(moves):
        for slot in range(moves):
            battle.machine.load(asked)
            battle.machine.write(battle.layout.move_cursor, bytes([before]))
            pp = battle.look().me.pp
            after = battle.use(slot).me.pp
            used = [i for i, (a, b) in enumerate(zip(pp, after, strict=True)) if a > b]
            assert used == [slot]


def test_filming_does_not_change_the_game(battle, openings):
    state, _ = openings[CAMPER]

    def turn(film):
        seeded(battle, state, "film")
        if film:
            battle.machine.film()
        after = battle.use(TACKLE)
        return after, battle.machine.save(), battle.machine.cut()

    plain, filmed = turn(False), turn(True)
    assert plain[:2] == filmed[:2]
    assert plain[2] == [] and len(filmed[2]) > 5
    assert filmed[2][0].shape == (160, 240, 3)
