"""The battle solver, against a made-up battle whose true odds are known."""

import json
import pickle
import random
from dataclasses import replace

import numpy as np
import pytest

from rewind_tree import coach, solver
from rewind_tree.battle import STAY, SWITCH, Mon, Turn
from rewind_tree.coach import TeamPlan
from rewind_tree.solver import (
    Model,
    Note,
    Solution,
    TeamModel,
    TeamSolution,
    damage_chances,
    state_of,
)

ZERO = (0,) * 7
HIT, GROWL = 0, 1


def mon(hp, max_hp, stages=ZERO, speed=10, pp=(35, 40), status=0):
    return Mon(1, 5, hp, max_hp, (33, 45), pp, stages, status, speed)


def start(me=16, foe=18, faster=True):
    ours, theirs = mon(me, 20, speed=10 if faster else 8), mon(foe, 18, speed=9)
    return Turn(ours, theirs, None, foe)


def lowered(stages):
    return (max(-6, stages[0] - 1), *stages[1:])


def hit(dice, attack):
    """5% miss, 1 in 16 critical, else 4 or 5, less one per two attack stages lost."""
    if dice.random() < 0.05:
        return 0
    base = dice.choice((4, 4, 5)) + attack // 2
    return max(1, base) * (2 if dice.random() < 1 / 16 else 1)


def play_turn(dice, turn, slot):
    """The made-up game. Like the real one it clears the stages when it ends."""
    me, foe = [turn.me.hp, turn.me.stages], [turn.foe.hp, turn.foe.stages]
    reply = GROWL if dice.random() < 0.2 else HIT
    spent = None
    ours_first = turn.me.speed > turn.foe.speed
    for mine in (ours_first, not ours_first):
        user, target, move = (me, foe, slot) if mine else (foe, me, reply)
        if not mine:
            spent = reply
        if move == HIT:
            target[0] = max(0, target[0] - hit(dice, user[1][0]))
        else:
            target[1] = lowered(target[1])
        if not target[0]:
            break
    result = "won" if not foe[0] else "lost" if not me[0] else None
    if result:
        me[1] = foe[1] = ZERO
    pp = lambda left, used: tuple(n - (i == used) for i, n in enumerate(left))  # noqa: E731
    return Turn(
        mon(me[0], 20, me[1], turn.me.speed, pp(turn.me.pp, slot)),
        mon(foe[0], 18, foe[1], turn.foe.speed, pp(turn.foe.pp, spent)),
        result,
        foe[0],
    )


def fight(dice, turn, choose):
    notes = []
    while not turn.result and len(notes) < 40:
        slot = choose(turn, len(notes))
        after = play_turn(dice, turn, slot)
        notes.append(Note(turn, slot, after))
        turn = after
    return notes


def won(dice, turn, choose, fights=6000):
    return (
        sum(fight(dice, turn, choose)[-1].after.result == "won" for _ in range(fights))
        / fights
    )


def practise(dice, turn, fights=1500):
    notes = []
    for _ in range(fights):
        growls = dice.random()
        notes += fight(dice, turn, lambda *_: int(dice.random() < growls))  # noqa: B023
    return notes


@pytest.mark.parametrize("faster", [True, False])
def test_predictions_and_play_match_the_true_odds(faster):
    dice, begin = random.Random(7), start(faster=faster)
    model = Model(begin, practise(dice, begin))
    for plan in ((HIT,), (GROWL, HIT), (GROWL, GROWL, HIT)):
        truth = won(dice, begin, lambda _, n, p=plan: p[min(n, len(p) - 1)])
        assert model.predict(plan) == pytest.approx(truth, abs=0.035)
    solution = model.solve()
    promised = max(solution.odds(begin))
    assert promised >= max(model.predict((HIT,)), model.predict((GROWL, HIT)))
    assert won(dice, begin, solution.choose) == pytest.approx(promised, abs=0.035)


def test_knockouts_count_as_at_least_the_hp_that_was_left():
    dice = random.Random(3)
    truth = {0: 0.05, 4: 0.6, 5: 0.3, 9: 0.05}
    samples = []
    for _ in range(20000):
        damage = dice.choices(list(truth), truth.values())[0]
        hp = dice.randint(1, 18)
        samples.append((min(damage, hp), hp))
    found = damage_chances(samples)
    assert sum(found.values()) == pytest.approx(1)
    assert found == pytest.approx(truth, abs=0.02)
    # Leaving the knockouts out would make strong hits look rarer than they are.
    plain = [hit for hit, hp in samples if hit < hp]
    assert plain.count(9) / len(plain) < 0.04


def test_only_knockouts_seen():
    assert damage_chances([(3, 3), (5, 5)]) == {5: 1.0}


def test_results_of_a_move_add_up():
    dice, begin = random.Random(1), start()
    model = Model(begin, practise(dice, begin, 200))
    for state in list(model.solve().table)[::50]:
        for slot in (HIT, GROWL):
            assert sum(model.results(state, slot).values()) == pytest.approx(1)


def test_battles_outside_the_assumptions_are_refused():
    one = start()
    with pytest.raises(ValueError, match="another Pokemon"):
        solver.check(Turn(one.me, one.foe, None, 40))
    with pytest.raises(ValueError, match="status"):
        solver.check(Turn(mon(9, 20, status=8), one.foe, None, 18))
    model = Model(one, practise(random.Random(1), one, 5))
    slowed = (0, 0, -6, 0, 0, 0, 0)
    model.start = Turn(mon(9, 20, speed=9), one.foe, None, 18)
    with pytest.raises(ValueError, match="same speed"):
        model.first(ZERO, ZERO)
    assert not model.first(slowed, ZERO)


def test_a_solution_never_picks_an_empty_move_and_copes_with_new_positions():
    table = {(16, 18, ZERO, ZERO): (0.2, 0.8), (9, 9, ZERO, ZERO): (0.7, 0.1)}
    solution = Solution(table)
    assert solution.choose(start(), 0) == GROWL
    empty = Turn(mon(16, 20, pp=(3, 0)), mon(18, 18), None, 18)
    assert solution.choose(empty, 0) == HIT
    assert state_of(start(10, 10)) not in table
    assert solution.choose(start(10, 10), 0) == HIT


def test_a_rule_that_only_holds_at_full_health_is_learned():
    """FireRed's first battle has such rules, and averaging over them misled it."""
    dice, notes = random.Random(5), []
    for _ in range(300):
        turn = start()
        while not turn.result:
            fresh = turn.foe.hp == turn.foe.max_hp
            damage = 4 if fresh else dice.choice((4, 8))
            foe = max(0, turn.foe.hp - damage)
            me = max(0, turn.me.hp - 3) if foe else turn.me.hp
            after = Turn(
                mon(me, 20),
                mon(foe, 18, speed=9, pp=(34 if foe else 35, 40)),
                "won" if not foe else "lost" if not me else None,
                foe,
            )
            turn = Turn(turn.me, replace(turn.foe, pp=(35, 40)), None, turn.foe.hp)
            notes.append(Note(turn, HIT, after))
            turn = after
    results = Model(start(), notes).results(state_of(start()), HIT)
    assert {state[1] for state in results} == {14}


def test_a_solution_can_be_saved(tmp_path):
    table = {
        (16, 18, ZERO, (-1, *ZERO[1:])): (0.2, 0.8),
        (9, 9, ZERO, ZERO): (0.7, 0.1),
    }
    Solution(table).write(tmp_path / "new" / "solution.json")
    assert Solution.read(tmp_path / "new" / "solution.json") == Solution(table)
    battle = solver.battle_of("Test", start(9, 9))
    named = tmp_path / "named.json"
    Solution(table, battle).write(named)
    assert solver.read_solution(named, "Test", start(9, 9)) == Solution(table)


# --- Several Pokemon -----------------------------------------------------------------


def fighter(species, hp, max_hp, speed, moves=2, level=5):
    return Mon(
        species, level, hp, max_hp, (33, 45)[:moves], (35, 40)[:moves], ZERO, 0, speed
    )


def team_start(ours=((14, 20, 10), (9, 16, 7)), theirs=((12, 8), (16, 9))):
    team = tuple(fighter(i + 1, *stats) for i, stats in enumerate(ours))
    foes = tuple(fighter(i + 11, hp, hp, speed) for i, (hp, speed) in enumerate(theirs))
    left = sum(foe.hp for foe in foes)
    return Turn(team[0], foes[0], None, left, "move", 0, 0, team, foes)


# Damage of a hit: our Pokemon against theirs. The second of ours is made for the
# second of theirs, so that switching is worth learning.
OURS = {(0, 0): (4, 5), (0, 1): (1, 2), (1, 0): (2, 3), (1, 1): (5, 6)}
THEIRS = {(0, 0): (4, 7), (0, 1): (9, 12), (1, 0): (6, 9), (1, 1): (3, 4)}


class TeamGame:
    """A made-up battle with the games' rules for several Pokemon: a switch gives the
    opponent a free move that it chose before, a faint sends out the next one, and we
    may switch for free before the opponent's next one comes in. Beating the first
    opponent makes whoever did it grow a level."""

    def __init__(self, dice, turn, offers=True, rage=0):
        self.dice, self.offers, self.rage = dice, offers, rage
        self.team, self.foes = list(turn.team), list(turn.foes)
        self.place, self.foe, self.ask = turn.place, turn.foe_place, turn.ask

    def turn(self, result=None):
        return Turn(
            self.team[self.place],
            self.foes[self.foe],
            result,
            sum(foe.hp for foe in self.foes),
            self.ask,
            self.place,
            self.foe,
            tuple(self.team),
            tuple(self.foes),
        )

    def hits(self, side, move):
        ours = side == "ours"
        users, targets = (self.team, self.foes) if ours else (self.foes, self.team)
        user, target = (self.place, self.foe) if ours else (self.foe, self.place)
        a, b = users[user], targets[target]
        users[user] = replace(a, pp=tuple(n - (i == move) for i, n in enumerate(a.pp)))
        if move == GROWL:
            targets[target] = replace(b, stages=lowered(b.stages))
            return
        low, high = (OURS if ours else THEIRS)[self.place, self.foe]
        damage = 0 if self.dice.random() < 0.1 else self.dice.choice((low, low, high))
        if damage:
            damage = max(1, damage + a.stages[0] // 2)
            damage += self.rage * (ours and a.hp * 3 <= a.max_hp)
        targets[target] = replace(b, hp=max(0, b.hp - damage))

    def come(self, place):
        self.team[self.place] = replace(self.team[self.place], stages=ZERO)
        self.place = place

    def use(self, choice):
        if self.ask != "move":
            if choice != STAY:
                self.come(choice - SWITCH)
            self.ask = "move"
            return self.turn()
        reply = GROWL if self.dice.random() < 0.25 else HIT
        ours, theirs = self.team[self.place], self.foes[self.foe]
        order = [("ours", choice), ("theirs", reply)]
        if choice >= SWITCH:
            self.come(choice - SWITCH)
            order = order[1:]
        elif ours.speed < theirs.speed + (self.dice.random() < 0.5):
            order.reverse()
        for side, move in order:
            self.hits(side, move)
            if not self.foes[self.foe].hp:
                return self.beaten()
            if not self.team[self.place].hp:
                self.ask = "send"
                return self.turn(None if any(m.hp for m in self.team) else "lost")
        return self.turn()

    def beaten(self):
        if self.foe == len(self.foes) - 1:
            return self.turn("won")
        mon = self.team[self.place]
        self.team[self.place] = replace(
            mon, level=6, hp=mon.hp + 2, max_hp=mon.max_hp + 2, speed=mon.speed + 1
        )
        self.foe += 1
        if self.offers and all(mon.hp for mon in self.team):
            self.ask = "offer"
        return self.turn()


def team_fight(dice, turn, choose, offers=True, rage=0):
    game, notes = TeamGame(dice, turn, offers, rage), []
    while not turn.result and len(notes) < 40:
        choice = choose(turn, len(notes))
        after = game.use(choice)
        notes.append(Note(turn, choice, after))
        turn = after
    return notes


def team_wins(dice, turn, choose, fights=2000, offers=True):
    fights_won = (
        team_fight(dice, turn, choose, offers)[-1].after.result == "won"
        for _ in range(fights)
    )
    return sum(fights_won) / fights


def team_practise(dice, turn, fights=3000, offers=True):
    def choose(turn, number):
        options = turn.choices()
        return dice.choices(options, [1 if c < STAY else 0.4 for c in options])[0]

    return [n for _ in range(fights) for n in team_fight(dice, turn, choose, offers)]


NAMES = ("First", ("Hit", "Growl")), ("Second", ("Hit", "Growl"))


@pytest.fixture(scope="module", params=[True, False], ids=["offers", "no offers"])
def team_model(request):
    dice, begin = random.Random(11), team_start()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(solver, "SPOTS", 40)  # fewer stat changes, to be quick
        model = TeamModel(begin, team_practise(dice, begin, offers=request.param))
        solution = model.solve()
    assert 0 < model.cap < 6
    return dice, begin, model, solution, request.param


def test_team_predictions_match_the_true_odds(team_model):
    dice, begin, model, solution, offers = team_model
    promised = max(solution.chances(begin).values())
    truth = team_wins(dice, begin, solution.choose, offers=offers)
    assert promised == pytest.approx(truth, abs=0.05)
    assert model.predict(solution, 1000) == pytest.approx(truth, abs=0.06)
    for steps in ((), ((0, GROWL),), ((1, None),)):
        plan = TeamPlan(steps, (HIT, HIT), NAMES)
        fixed = team_wins(dice, begin, plan.choose, offers=offers)
        assert model.predict(plan, 1500) == pytest.approx(fixed, abs=0.05)
        assert truth > fixed + 0.2


def test_the_team_solution_switches_when_that_wins(team_model):
    """The second of ours is needed against their second, and weak against the first."""
    dice, begin, _, solution, offers = team_model
    wrong = replace(begin, me=begin.team[1], place=1)
    assert solution.choose(wrong, 0) == SWITCH
    chances = solution.chances(wrong)
    assert set(chances) == {HIT, GROWL, SWITCH}
    table = solution.odds[solver.scene_of(wrong), 1, ZERO, ZERO]
    assert np.isnan(table[4][0]).all()  # not possible once the other has fainted
    assert not np.isnan(table[4][1:, 1:, 1:]).any()
    truth = team_wins(dice, wrong, solution.choose, offers=offers)
    assert chances[SWITCH] == pytest.approx(truth, abs=0.05)
    stay = TeamPlan((), (HIT, HIT), NAMES)
    assert truth > team_wins(dice, wrong, stay.choose, offers=offers) + 0.2


def test_the_team_solution_answers_the_other_questions(team_model):
    _, begin, _, solution, offers = team_model
    foes = replace(begin.foes[0], hp=0), begin.foes[1]
    grown = replace(begin.team[0], level=6, hp=12, max_hp=22, speed=11)
    team = grown, begin.team[1]
    turn = replace(begin, me=grown, foe=foes[1], foe_place=1, foes=foes, team=team)
    fainted = replace(grown, hp=0)
    sent = replace(turn, me=fainted, team=(fainted, begin.team[1]), ask="send")
    assert set(solution.chances(sent)) == {SWITCH + 1}
    if offers:
        asked = replace(turn, ask="offer")
        assert set(solution.chances(asked)) == {STAY, SWITCH + 1}
        # Coming in for free is worth more than giving the opponent a move.
        assert solution.chances(asked)[SWITCH + 1] > solution.chances(turn)[SWITCH + 1]


def test_between_two_opponents_levels_and_free_switches_count(team_model):
    """Such an offer is worth little against the last opponent, where fainting lets the
    other one in for free as well. So this looks at that step alone."""
    _, begin, model, _, offers = team_model
    scene, spots = solver.scene_of(begin), {}
    (after,) = model._follows(scene, 0, True)
    assert after[1][0] == (6, 22, 11)
    for spot in ((scene, 0, ZERO, ZERO), (after, 0, ZERO, ZERO)):
        spots[spot] = np.zeros(model._shape(spot[0]))
    ours = np.arange(23) / 100  # staying is worth 1% per HP, and switching always 15%
    spots[after, 0, ZERO, ZERO][:] = ours[:, None, None]
    spots[after, 1, ZERO, ZERO] = np.full(model._shape(after), 0.15)
    model._beaten((scene, 0, ZERO, ZERO), spots)
    worth = spots[scene, 0, ZERO, ZERO][..., 0]
    assert worth[18, 9] == pytest.approx(0.20)  # the level up added 2 HP
    assert worth[5, 9] == pytest.approx(0.15 if offers else 0.07)
    assert worth[5, 0] == pytest.approx(0.07)  # nobody is there to come in


def test_one_of_ours_against_two_is_solved_too(monkeypatch):
    dice = random.Random(2)
    begin = team_start(ours=((19, 20, 10),), theirs=((12, 8), (2, 9)))
    monkeypatch.setattr(solver, "SPOTS", 40)
    model = TeamModel(begin, team_practise(dice, begin))
    solution = model.solve()
    promised = max(solution.chances(begin).values())
    truth = team_wins(dice, begin, solution.choose)
    assert 0.1 < truth < 0.9, truth
    assert promised == pytest.approx(truth, abs=0.05)


def test_equal_speed_after_a_level_up_is_a_coin_toss(monkeypatch):
    dice, begin = random.Random(3), team_start(theirs=((12, 8), (16, 11)))
    monkeypatch.setattr(solver, "SPOTS", 40)
    model = TeamModel(begin, team_practise(dice, begin))
    assert model.pairs[0, 1].lead(ZERO, ZERO, 11) == 0.5
    solution = model.solve()
    # Both can win with one hit, so whoever moves first does.
    foes = replace(begin.foes[0], hp=0), replace(begin.foes[1], hp=1)
    me = replace(begin.team[0], level=6, hp=1, max_hp=22, speed=11)
    team = me, replace(begin.team[1], hp=0)
    last = replace(begin, me=me, foe=foes[1], foe_place=1, team=team, foes=foes)
    last = replace(last, foe_left=1)
    truth = team_wins(dice, last, solution.choose)
    assert solution.chances(last)[HIT] == pytest.approx(truth, abs=0.05)
    duel = replace(last, team=(me,), foes=(foes[1],), foe_place=0)
    with pytest.raises(ValueError, match="same speed"):
        Model(duel, [Note(duel, HIT, duel)])


def test_a_team_solution_can_be_saved_and_handed_to_workers(team_model, tmp_path):
    _, begin, _, solution, _ = team_model
    path = tmp_path / "new" / "solution.npy"
    solution = replace(solution, battle=solver.battle_of("Test", begin))
    solution.write(path)
    again = TeamSolution.read(path)
    assert again.chances(begin) == solution.chances(begin)
    for spot, table in solution.odds.items():
        assert table.dtype == np.float16
        np.testing.assert_array_equal(again.odds[spot], table)
        assert isinstance(again.odds[spot], np.memmap)  # one copy for all workers
    stored = solver.read_solution(path, "Test", begin)
    assert stored.choose(begin, 0) == solution.choose(begin, 0)
    assert len(pickle.dumps(stored)) < 2000


def test_team_battles_outside_the_assumptions_are_refused():
    begin = team_start(ours=((14, 20, 10), (9, 16, 7), (5, 9, 5)))
    with pytest.raises(ValueError, match="more than two"):
        solver.check_team(begin)
    solver.check_team(team_start(ours=((14, 20, 10), (9, 16, 7), (0, 9, 5))))
    with pytest.raises(ValueError, match="too many to solve"):
        solver.check_team(team_start(ours=((120, 120, 10), (90, 90, 7))))
    hurt = replace(team_start().foes[1], status=8)
    with pytest.raises(ValueError, match="status"):
        solver.check_team(replace(begin, team=begin.team[:2], foes=(hurt,)))


# --- What a solution must not hide ---------------------------------------------------


def test_a_solution_is_refused_in_any_other_battle(team_model, tmp_path):
    _, begin, _, solution, _ = team_model
    path = tmp_path / "team.npy"
    replace(solution, battle=solver.battle_of("Test", begin)).write(path)
    solver.read_solution(path, "Test", begin)
    stronger = replace(begin.team[0], hp=15)
    others = {
        "game": ("Else", begin),
        "HP": ("Test", replace(begin, team=(stronger, begin.team[1]))),
        "foes": ("Test", replace(begin, foes=begin.foes[::-1])),
        "one of ours": ("Test", start(9, 9)),
    }
    for game, turn in others.values():
        with pytest.raises(ValueError, match="made for another battle: Test, no. 1"):
            solver.read_solution(path, game, turn)
    single = tmp_path / "single.json"
    Solution({}, solver.battle_of("Test", start(9, 9))).write(single)
    with pytest.raises(ValueError, match="made for another battle"):
        solver.read_solution(single, "Test", begin)


def test_solutions_from_older_versions_are_not_trusted_blindly(tmp_path, capsys):
    path, table = tmp_path / "old.json", {state_of(start(9, 9)): (0.25, 0.5)}
    rows = [[list(state), list(odds)] for state, odds in table.items()]
    path.write_text(json.dumps(rows))
    assert solver.read_solution(path, "Test", start(9, 9)) == Solution(table)
    assert "does not say which battle" in capsys.readouterr().out
    for turn in (start(8, 9), team_start()):
        with pytest.raises(ValueError, match="another battle"):
            solver.read_solution(path, "Test", turn)
    np.savez(tmp_path / "old.npz", about="[]")
    with pytest.raises(ValueError, match="older version"):
        solver.read_solution(tmp_path / "old.npz", "Test", team_start())
    path.write_text("Growl Tackle")
    with pytest.raises(ValueError, match="is not a solution"):
        solver.read_solution(path, "Test", start(9, 9))


def test_memory_is_limited_by_all_positions(team_model, monkeypatch):
    _, _, model, solution, _ = team_model
    monkeypatch.setattr(solver, "SPOTS", 40)
    cap, size = model.cap, sum(table[0].size for table in solution.odds.values())
    monkeypatch.setattr(solver, "POSITIONS", size - 1)
    smaller = model.solve()
    assert sum(table[0].size for table in smaller.odds.values()) < size
    assert model.cap < cap
    monkeypatch.setattr(solver, "POSITIONS", 1000)
    with pytest.raises(ValueError, match="positions are too many"):
        model.solve()
    model.cap = cap


def absorbed(me, foe, move=71, slot=HIT, **changes):
    """A note in which the opponent used one move, from HP before to HP after."""
    foe_mon = replace(mon(foe[0], 18), moves=(move, 45))
    before = Turn(mon(me[0], 20), foe_mon)
    spent = replace(foe_mon, hp=foe[1], pp=(34, 40))
    after = Turn(replace(mon(me[1], 20), **changes), spent)
    return Note(before, slot, after)


@pytest.mark.parametrize(
    "note, healed, ill",
    [
        (absorbed((20, 16), (18, 11)), 1, 0),  # hidden: our hit was larger
        (absorbed((20, 16), (9, 11)), 1, 0),
        (absorbed((20, 20), (18, 11)), 0, 0),  # it missed
        (absorbed((20, 16), (18, 18)), 0, 0),  # nothing to heal
        (absorbed((20, 16), (18, 11), move=33), 0, 0),
        (absorbed((9, 7), (4, 0), move=33, max_hp=22, level=6), 0, 0),
        (absorbed((9, 11), (18, 11), move=33), 1, 0),
        (absorbed((20, 16), (18, 11), move=33, status=8), 0, 1),
    ],
)
def test_healing_and_status_are_counted(note, healed, ill):
    said = solver.not_understood([note, absorbed((20, 16), (18, 11), move=33)])
    assert ("of 2 turns, 1 had healing" in said) == bool(healed)
    assert ("1 had a status condition" in said) == bool(ill)
    assert bool(said) == bool(healed or ill)


def test_our_own_draining_moves_and_switches_are_counted():
    team = replace(mon(9, 20), moves=(71, 45)), mon(16, 20)
    foe = replace(mon(18, 18), moves=(71, 45))
    before = Turn(team[0], foe, team=team, foes=(foe,))
    hurt = replace(foe, hp=14)
    after = replace(before, foe=hurt, foes=(hurt,))
    assert "1 had healing" in solver.not_understood([Note(before, HIT, after)])
    # Ours came in, and Absorb hit it.
    foe = replace(foe, hp=10)
    before = replace(before, foe=foe, foes=(foe,))
    full = replace(foe, hp=12, pp=(34, 40))
    came = team[0], replace(team[1], hp=12)
    after = replace(before, me=came[1], place=1, team=came, foe=full, foes=(full,))
    assert "1 had healing" in solver.not_understood([Note(before, SWITCH + 1, after)])


@pytest.mark.parametrize("several", [False, True])
def test_status_that_begins_in_practice_gives_a_warning(
    several, monkeypatch, capsys, tmp_path
):
    """Only the start used to be checked, so a poisoned duel looked fine."""
    dice, begin = random.Random(4), team_start() if several else start(6, 6)
    monkeypatch.setattr(solver, "SPOTS", 10)
    notes = team_practise(dice, begin, 200) if several else practise(dice, begin, 100)
    made = coach.Coach.__new__(coach.Coach)
    made.folder = tmp_path
    layout = type("Layout", (), {"name": "Test"})
    made.battle = type("Battle", (), {"layout": layout})
    monkeypatch.setattr(solver, "practise", lambda *_: notes)
    _, solution = solver.learn(made, b"", begin, 100, rounds=1)
    assert "Warning" not in capsys.readouterr().out
    if several:
        solution = TeamSolution.read(solution.path)
    assert solution.battle == solver.battle_of("Test", begin)
    sick = replace(notes[0].after.me, status=8)
    after = replace(notes[0].after, me=sick)
    if several:
        after = replace(after, team=(sick, *after.team[1:]))
    notes[0] = replace(notes[0], after=after)
    made.folder = tmp_path / "again"
    solver.learn(made, b"", begin, 100, rounds=1)
    said = capsys.readouterr().out
    assert "1 had a status condition" in said
    assert said.count("Warning") == 1
    # Practice went on, so the first count is out of date at the end.
    made.folder = tmp_path / "longer"
    solver.learn(made, b"", begin, 100, rounds=2)
    first, *_, last = capsys.readouterr().out.splitlines()
    assert "1 had a status condition" in first
    assert "2 had a status condition" in last


def test_moves_that_are_stronger_at_low_hp_are_told_apart():
    """Overgrow, Torrent and Blaze: here a hit does 6 more below a third of the HP."""
    dice, begin = random.Random(5), team_start()

    def choose(turn, number):
        return dice.choice(turn.choices())

    notes = [n for _ in range(1500) for n in team_fight(dice, begin, choose, rage=6)]
    model = TeamModel(begin, notes)
    for hp, usual in ((6, 0.9 * (4 + 4 + 5) / 3 + 0.9 * 6), (7, 0.9 * 13 / 3)):
        where = solver.setting(ZERO, ZERO, hp, 20, False)
        spread = model.pairs[0, 0].mine.spread(HIT, where)
        assert sum(p * hit for p, hit, _, _ in spread) == pytest.approx(usual, abs=0.5)
    # And the whole calculation uses it.
    model.cap = 1
    scene = solver.scene_of(begin)
    spot = scene, 0, ZERO, ZERO
    foe_hp = np.arange(13) * np.ones((21, 17, 1))
    left = model._half(spot, HIT, True, lambda *_: foe_hp)[:, 9, 12]
    assert left[7] - left[6] == pytest.approx(0.9 * 6, abs=0.8)


def test_a_duel_knows_moves_that_are_stronger_at_low_hp():
    ours, foe = mon(20, 20), mon(18, 18, speed=9)
    notes = []
    for hp, hit in [(20, 4), (6, 9)] * 40:
        before = Turn(replace(ours, hp=hp), foe)
        notes.append(Note(before, HIT, replace(before, foe=replace(foe, hp=18 - hit))))
    model = Model(Turn(ours, foe), notes)
    after = {
        hp: next(iter(model._half((hp, 18, ZERO, ZERO), HIT, True)))[0][1]
        for hp in (20, 7, 6, 1)
    }
    assert after == {20: 14, 7: 14, 6: 9, 1: 9}


def test_only_moves_and_switches_count_towards_the_turn_limit(team_model, monkeypatch):
    _, begin, model, _, _ = team_model
    monkeypatch.setattr(coach, "TURN_LIMIT", 6)
    asked = []

    class Growler:
        def choose(self, turn, number):
            asked.append(turn.ask)
            return GROWL if turn.ask == "move" else turn.choices()[0]

    dice, seen = random.Random(6), set()
    for _ in range(300):
        asked.clear()
        if model.play(Growler(), dice) == "too long":
            assert asked.count("move") == 6
            seen.add(len(asked) > 6)
    assert seen == {True, False}
    # Practice fights follow the same rule.
    game = lambda seed: TeamGame(random.Random(seed), begin)  # noqa: E731
    monkeypatch.setattr(coach, "begin", lambda _, seed: (game(seed), begin))
    longest = 0
    for seed in range(300):
        notes, _ = solver._practise((b"", seed, None))
        moves = sum(note.before.ask == "move" for note in notes)
        assert moves == 6 or notes[-1].after.result
        longest = max(longest, len(notes))
    assert longest > 6


@pytest.mark.parametrize(
    "words, says",
    [
        ("any 1 --workers 0", "--workers: must be"),
        ("any 1 --practice 2", "--practice: must be at least 3"),
        ("any 1 --out .", "--out: . is a folder"),
        ("any 1 --solution .", "--solution: . is a folder"),
    ],
)
def test_bad_arguments_are_explained(capsys, words, says):
    with pytest.raises(SystemExit):
        solver.main(words.split())
    assert says in capsys.readouterr().err


def test_files_that_exist_are_never_replaced(capsys, tmp_path, monkeypatch):
    """Making a solution takes many minutes, so losing one by a typing slip is worse
    than having to choose another name. The refusal must come before any practice."""
    monkeypatch.setattr(solver, "Coach", None)  # any practice would fail otherwise
    kept = tmp_path / "kept.npy"
    kept.write_text("precious")
    for option in ("--solution", "--out"):
        with pytest.raises(SystemExit):
            solver.main(["any", "1", option, str(kept)])
        assert "already exists; choose a new name" in capsys.readouterr().err
    assert kept.read_text() == "precious"
    new = str(tmp_path / "new.npy")
    with pytest.raises(SystemExit):
        solver.main(["any", "1", "--solution", new, "--out", new])
    assert "need different names" in capsys.readouterr().err


class NoGame:
    """Stands in for `Coach`: practice and tests are fights of the made-up game."""

    begin = replace(start(), me=replace(start().me, pp=(35, 0)))
    stuck = False

    def __init__(self, *_):
        self.battle = self
        self.layout = type("Layout", (), {"name": "made up"})
        self.move_name = str

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def start(self, _):
        return b"", self.begin

    def play(self, _, plans, fights):
        if self.stuck:
            raise RuntimeError("the game is stuck")
        self.tested.append(plans)
        return [coach.Odds(plan, fights, 0, 0.0) for plan in plans]


@pytest.fixture
def no_game(monkeypatch, tmp_path):
    dice = random.Random(21)
    folder = tmp_path / "runs" / "play" / "any"
    folder.mkdir(parents=True)
    (folder / "log.jsonl").write_text('{"rom": "none.gba"}')

    def practise(*_):
        return [n for _ in range(200) for n in fight(dice, start(), lambda *_: HIT)]

    monkeypatch.setattr(solver, "ROOT", tmp_path)
    monkeypatch.setattr(solver, "read_state", lambda *_: b"")
    monkeypatch.setattr(solver, "Coach", NoGame)
    monkeypatch.setattr(solver, "practise", practise)
    monkeypatch.setattr(NoGame, "tested", [], raising=False)
    return NoGame


def test_plans_with_an_empty_move_are_not_tested(no_game):
    assert solver.main(["any", "1", "--fights", "1"]) == 0
    (_, *plans), *_ = no_game.tested
    assert plans == [(HIT,)]


def test_a_game_that_gets_stuck_ends_in_a_message(no_game, monkeypatch, capsys):
    monkeypatch.setattr(no_game, "stuck", True)
    with pytest.raises(SystemExit):
        solver.main(["any", "1", "--fights", "1"])
    assert "the game is stuck" in capsys.readouterr().err


def test_the_last_warning_counts_all_rounds(no_game, monkeypatch, capsys):
    """It is printed before the first solve, and again at the end if it has changed."""
    plain = [
        n for s in range(40) for n in fight(random.Random(s), start(), lambda *_: 0)
    ]
    odd = changed((18, 14), 0, HIT, HIT, (20, 17))
    before, after = (
        replace(turn, foe=replace(turn.foe, moves=(36, 45)))
        for turn in (odd.before, odd.after)
    )
    rounds = [[Note(before, HIT, after)] * n + plain for n in (1, 5, 5)]
    monkeypatch.setattr(solver, "practise", lambda *_: rounds.pop(0))
    solver.learn(no_game(), b"", no_game.begin, 9)
    said = capsys.readouterr().out.splitlines()
    assert [
        line.split(" had")[0].split(", ")[-1] for line in said if "Warn" in line
    ] == [
        "1",
        "11",
    ]
    assert said[0].startswith("Warning")
    assert said[-1].startswith("Warning")


# --- What moves do that is not plain damage ------------------------------------------


def test_healing_stops_at_full_hp():
    """Healing is damage below zero. Without a limit the foe's HP grew for ever, and
    solving never ended."""
    dice, begin, notes = random.Random(8), start(20, 18), []
    for _ in range(300):
        foe_hp, me_hp = dice.randint(3, 17), dice.randint(8, 19)
        before = Turn(mon(me_hp, 20), mon(foe_hp, 18, speed=9))
        heals = dice.random() < 0.5
        foe = mon(min(18, foe_hp + heals * 3), 18, speed=9, pp=(35, 39))
        foe = foe if heals else mon(foe_hp - 2, 18, speed=9, pp=(34, 40))
        me = mon(me_hp - (0 if heals else 3), 20, pp=(34, 40))
        notes.append(Note(before, HIT, Turn(me, foe)))
    begin = replace(begin, me=replace(begin.me, pp=(35, 0)))
    model = Model(begin, notes)
    after = {state[1] for state in model.results((20, 18, ZERO, ZERO), HIT)}
    assert max(after) == 18
    assert max(state[1] for state in model.solve().table) == 18


def changed(foe, foe_defence, slot, spent, me=(20, 20), pp=(34, 40)):
    """One turn: the foe's HP before and after, what its defence did, our move, and
    which of its moves it used."""
    before = Turn(mon(me[0], 20), mon(foe[0], 18, speed=9))
    stages = (0, foe_defence, *ZERO[2:])
    left = tuple(n - (i == spent) for i, n in enumerate((35, 40)))
    after = Turn(mon(me[1], 20, pp=pp), mon(foe[1], 18, stages, 9, left))
    return Note(before, slot, after)


def test_stat_changes_that_cancel_out_are_not_taken_for_nothing():
    """Our Leer and their Harden in one turn leave the defence where it was."""
    leer, harden = 1, 1
    notes = [changed((18, 18), 0, leer, harden, pp=(35, 39))] * 60
    notes += [changed((18, 18), -1, leer, HIT, (20, 17), (35, 39))] * 20
    notes += [changed((18, 14), 1, HIT, harden)] * 20
    model = Model(start(20, 18), notes)
    where = solver.setting(ZERO, ZERO, 20, 20, True)
    lower = (0, -1, *ZERO[2:])
    assert [row[2:] for row in model.mine.spread(leer, where)] == [(ZERO, lower)]
    higher = (0, 1, *ZERO[2:])
    assert [row[2:] for row in model.theirs.spread(harden, where)] == [(higher, ZERO)]
    # The other way round: our Harden and their Leer.

    def mirrored(note):
        turns = (note.before, note.after)
        a, b = (replace(t, me=t.foe, foe=t.me, foe_left=t.me.hp) for t in turns)
        slot = next(i for i in (0, 1) if a.me.pp[i] > b.me.pp[i])
        return Note(a, slot, b)

    turned = [mirrored(note) for note in notes]
    model = Model(turned[0].before, turned)
    assert [row[2:] for row in model.mine.spread(harden, where)] == [(higher, ZERO)]
    assert [row[2:] for row in model.theirs.spread(leer, where)] == [(ZERO, lower)]


def test_our_healing_stops_at_full_hp_too():
    """Absorb gives back HP, which looks as if the other side's Growl did it."""
    turn = changed((18, 14), 0, HIT, GROWL, (10, 13))
    model = Model(start(18, 18), [turn] * 30)
    assert {state[0] for state in model.results((18, 18, ZERO, ZERO), HIT)} == {20}


def test_a_stat_move_counts_even_if_the_foe_always_touches_the_same_stat():
    """The foe has one move: it hits and may harden. Our Leer is never seen alone."""
    leer = 1
    notes = [changed((18, 18), -1, leer, HIT, (20, 17), (35, 39))] * 70
    notes += [changed((18, 18), 0, leer, HIT, (20, 17), (35, 39))] * 30
    notes += [changed((18, 14), 1, HIT, HIT, (20, 17))] * 30
    notes += [changed((18, 14), 0, HIT, HIT, (20, 17))] * 70
    model = Model(start(20, 18), notes)
    where = solver.setting(ZERO, ZERO, 20, 20, True)
    lower = (0, -1, *ZERO[2:])
    assert [row[2:] for row in model.mine.spread(leer, where)] == [(ZERO, lower)]
    # A miss of ours leaves the foe's own change, and a bigger change a rest. Both show.
    notes = [changed((18, 18), -1, leer, HIT, (20, 17), (35, 39))] * 80
    notes += [changed((18, 18), 1, leer, HIT, (20, 17), (35, 39))] * 20
    model = Model(start(20, 18), notes)
    chances = {row[3]: row[0] for row in model.mine.spread(leer, where)}
    assert chances == {lower: pytest.approx(0.8), ZERO: pytest.approx(0.2)}


def test_a_hidden_change_still_explains_the_damage_after_it():
    """Our Growl, then a hit of theirs that also raises its attack: the stage ends where
    it was, but the hit was a weak one. The clear turns must be read first."""
    up = (1, *ZERO[1:])

    def turn(slot, foe_hp, stages, spent, hp):
        left = tuple(n - (i == spent) for i, n in enumerate((35, 40)))
        foe = mon(foe_hp, 18, stages, 9, left)
        pp = tuple(n - (i == slot) for i, n in enumerate((35, 40)))
        before = Turn(mon(20, 20), mon(18, 18, speed=9))
        return Note(before, slot, Turn(mon(hp, 20, pp=pp), foe))

    hidden = [turn(GROWL, 18, ZERO, HIT, 18)] * 20
    clear = [turn(GROWL, 18, lowered(ZERO), GROWL, 20)] * 20
    clear += [turn(HIT, 14, up, HIT, 16)] * 20
    model = Model(start(20, 18), hidden + clear)
    hits = {}
    for (slot, where), seen in model.theirs.damage.items():
        if slot == HIT:
            hits[where[0]] = {hit for hit, _ in seen}
    assert hits == {-1: {2}, 0: {4}}


def test_healing_moves_of_ours_are_refused():
    healer = replace(mon(9, 20), moves=(33, 105))
    turn = Turn(healer, mon(9, 18, speed=9), None, 9)
    with pytest.raises(ValueError, match="healing on our side"):
        solver.check(turn)
    solver.check(replace(turn, me=replace(healer, pp=(35, 0))))
    team = team_start()
    bench = replace(team.team[1], moves=(33, 105))
    with pytest.raises(ValueError, match="healing on our side"):
        solver.check_team(replace(team, team=(team.team[0], bench)))
    # One that is not on the list shows in practice.
    notes = [changed((18, 18), 0, 1, HIT, (10, 14), (35, 39))]
    with pytest.raises(ValueError, match="healing on our side"):
        Model(start(), notes)
    seeded = replace(notes[0].after.foe, seeded=True)
    Model(start(), [replace(notes[0], after=replace(notes[0].after, foe=seeded))])


def test_no_pp_at_all_is_refused():
    empty = mon(9, 20, pp=(0, 0))
    with pytest.raises(ValueError, match="no PP"):
        solver.check(Turn(empty, mon(9, 18, speed=9), None, 9))


def test_moves_out_of_turn_give_a_warning():
    """A slower foe with Quick Attack beat us to it. Our PP show that we never moved."""
    beaten = changed((18, 18), 0, HIT, HIT, (3, 0), (35, 40))
    assert "1 had a move out of turn" in solver.not_understood([beaten])
    # A foe that is faster and faints without moving was overtaken as well.
    note = changed((3, 0), 0, HIT, None)
    assert solver.not_understood([note]) == ""
    quick = replace(note.before.foe, speed=12)
    note = Note(replace(note.before, foe=quick), HIT, note.after)
    assert "1 had a move out of turn" in solver.not_understood([note])


def test_moves_that_do_more_than_they_show_are_counted_by_number():
    """Nothing in such a turn need give them away."""
    said = {
        36: "recoil",  # Take Down
        98: "a move out of turn",  # Quick Attack
        105: "healing",  # Recover
        370: "lowers its own user",  # Close Combat
    }
    plain = changed((18, 14), 0, HIT, HIT, (20, 17))
    assert solver.not_understood([plain]) == ""
    a, b = plain.before, plain.after
    for number, words in said.items():
        moves = number, 45
        ours = [replace(turn, me=replace(turn.me, moves=moves)) for turn in (a, b)]
        theirs = [replace(turn, foe=replace(turn.foe, moves=moves)) for turn in (a, b)]
        for before, after in (ours, theirs):
            text = solver.not_understood([Note(before, HIT, after), plain])
            assert (
                f"of 2 turns, 1 had {words}" in text
                or f"1 had a move that {words}" in text
            )
            # Its other move does not count.
            assert solver.not_understood([Note(before, GROWL, before)]) == ""


def test_hp_lost_without_an_attack_gives_a_warning():
    """Recoil, Struggle, and moves like Rollout that spend PP only once."""
    struggle = changed((18, 14), 0, HIT, None, (20, 8))
    assert "1 had recoil, Struggle or another" in solver.not_understood([struggle])
    hurt = replace(struggle.before.me, status=8)
    poison = replace(struggle, before=replace(struggle.before, me=hurt))
    assert "recoil" not in solver.not_understood([poison])
    team = mon(9, 20), mon(16, 20)
    foe = mon(18, 18, speed=9)
    before = Turn(team[0], foe, team=team, foes=(foe,))
    tired = replace(foe, hp=15, pp=(34, 40))  # it used Take Down on whoever came in
    came = team[0], replace(team[1], hp=9)
    after = replace(before, me=came[1], place=1, team=came, foe=tired, foes=(tired,))
    said = solver.not_understood([Note(before, SWITCH + 1, after)])
    assert "1 had recoil, Struggle or another" in said


def test_a_foe_that_changes_its_moves_is_refused_in_words():
    before = Turn(mon(20, 20), replace(mon(18, 18, speed=9), moves=(144,), pp=(10,)))
    note = Note(before, HIT, Turn(mon(20, 20, pp=(34, 40)), mon(18, 18, speed=9)))
    with pytest.raises(ValueError, match="moves changed"):
        Model(before, [note])


def test_an_empty_move_at_the_start_does_not_spoil_the_practice():
    dice, begin = random.Random(9), start()
    begin = replace(begin, me=replace(begin.me, pp=(35, 0)))
    notes = [n for _ in range(200) for n in fight(dice, start(), lambda *_: HIT)]
    solution = Model(begin, notes).solve()
    assert solution.odds(begin)[GROWL] == 0.0
    assert solution.choose(begin, 0) == HIT


def test_a_seeded_pokemon_ails_too():
    healthy = mon(9, 20)
    assert not healthy.ails
    assert replace(healthy, seeded=True).ails
    assert replace(healthy, status=8).ails


# --- Teams: foes, practice and the plans to beat -------------------------------------


def test_a_foes_stages_stay_when_ours_changes(team_model):
    """Growl weakens their attack for whoever comes in next, by choice or after a
    faint."""
    _, begin, model, solution, _ = team_model
    scene, weak = solver.scene_of(begin), lowered(ZERO)
    cached = {spot: np.nan_to_num(t).max(axis=0) for spot, t in solution.odds.items()}
    value = {}
    for spot, best in cached.items():
        value[spot] = np.full(best.shape, 0.5 if spot[3] == ZERO else 0.9)
    table = model._turn((scene, 0, ZERO, weak), value, {})
    assert np.nanmin(table[4][:, 9:, 9:]) > 0.8
    model._fainted((scene, 0, ZERO, weak), value)
    assert value[scene, 0, ZERO, weak][0, 9, 9] == 0.9


def test_a_move_never_used_on_the_other_one_does_not_spoil_the_practice(monkeypatch):
    dice, begin = random.Random(15), team_start()
    monkeypatch.setattr(solver, "SPOTS", 20)

    def growled_at_the_second(note):
        a, b = note.before, note.after
        who = a.place if note.slot < SWITCH else note.slot - SWITCH
        spent = b.foes[0].pp[GROWL] < a.foes[0].pp[GROWL]
        return a.ask == "move" and who == 1 and a.foe_place == 0 and spent

    notes = team_practise(dice, begin, 600)
    model = TeamModel(begin, [n for n in notes if not growled_at_the_second(n)])
    state = 14, 12, ZERO, ZERO
    assert set(model._answers(0, 0, 0, state)) == {HIT, GROWL}
    assert model._answers(0, 0, 1, state) == {HIT: 1.0}
    model.solve()
    asked, answers = [], model._answers

    def answer(place, foe, target, state):
        asked.append((place, target))
        return answers(place, foe, target, state)

    monkeypatch.setattr(model, "_answers", answer)

    class Switcher:
        def choose(self, turn, number):
            return turn.choices()[-1]

    model.play(Switcher(), random.Random(1))
    assert asked[0] == (0, 1)  # who it will hit is the one that comes in


def test_equal_speed_is_named_as_the_reason():
    tied = team_start(ours=((14, 20, 8), (9, 16, 7)))
    with pytest.raises(ValueError, match="same speed"):
        solver.check_team(tied)
    with pytest.raises(ValueError, match="same speed"):
        solver.check(Turn(mon(9, 20), mon(9, 18), None, 9))
    # Another pair is only found out in practice.
    begin = team_start(ours=((14, 20, 10), (9, 16, 8)))
    solver.check_team(begin)
    model = TeamModel(begin, team_practise(random.Random(16), begin, 200))
    with pytest.raises(ValueError, match="same speed"):
        model.solve()


def test_a_refused_answer_does_not_lose_the_practice(monkeypatch, capsys):
    class Stubborn(TeamGame):
        def use(self, choice):
            if len(self.seen) == 3:
                raise RuntimeError("move 1 was not accepted")
            self.seen.append(choice)
            return super().use(choice)

    def begin_(_, seed):
        game = Stubborn(random.Random(seed), team_start(ours=((20, 20, 10),)))
        game.seen = []
        return game, game.turn()

    monkeypatch.setattr(coach, "begin", begin_)
    notes, stuck = solver._practise((b"", 1, None))
    assert (len(notes), stuck) == (3, 1)
    made = coach.Coach.__new__(coach.Coach)
    made.seeds, made.share = iter(range(9)), lambda state: state
    made.pool = type("Pool", (), {"map": lambda _, f, jobs, chunksize: map(f, jobs)})()
    assert len(solver.practise(made, b"", 2)) == 6
    assert "2 practice fights got stuck" in capsys.readouterr().err


def test_two_practice_moves_in_three_follow_the_guide(monkeypatch):
    game = lambda seed: TeamGame(random.Random(seed), team_start())  # noqa: E731
    monkeypatch.setattr(coach, "begin", lambda _, seed: (game(seed), team_start()))

    class Growler:
        def choose(self, turn, number):
            return GROWL if turn.ask == "move" else turn.choices()[0]

    def share(guide):
        notes = [n for s in range(150) for n in solver._practise((b"", s, guide))[0]]
        slots = [n.slot for n in notes if n.before.ask == "move"]
        return slots.count(GROWL) / len(slots)

    alone, guided = share(None), share(Growler())
    assert guided > 2 / 3
    assert guided == pytest.approx(2 / 3 + alone / 3, abs=0.12)


def test_the_solver_is_compared_with_the_best_simple_plans(team_model):
    _, begin, model, _, _ = team_model
    chosen = solver._rivals(model, begin, NAMES)
    usual = [(HIT, GROWL)] * 2
    every = {
        p: model.predict(p, 400, 2) for p in coach.team_plans(begin, NAMES, usual, 1)
    }
    best, repeat = list(chosen)[0], list(chosen)[-1]
    assert not repeat.steps
    assert every[best] > max(every.values()) - 0.08
    plain = [chance for plan, chance in every.items() if not plan.steps]
    assert every[repeat] > max(plain) - 0.08
    assert min(plain) < max(plain) - 0.2
