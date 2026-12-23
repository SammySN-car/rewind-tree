"""The battle solver, against a made-up battle whose true odds are known."""

import random
from dataclasses import replace

import pytest

from rewind_tree import solver
from rewind_tree.battle import Mon, Turn
from rewind_tree.solver import Model, Note, Solution, damage_chances, state_of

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
