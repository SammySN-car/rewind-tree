"""The battle coach's arithmetic and search, without a ROM or an emulator core."""

import argparse
import itertools
import random
from dataclasses import replace

import numpy as np
import pytest

from rewind_tree import BadInput, coach
from rewind_tree.battle import STAY, SWITCH, Mon, Turn
from rewind_tree.coach import Coach, Fight, Odds, TeamPlan

KNOWN = ["Tackle", "Growl", "Leech Seed", "Vine Whip"]


def full(plan, turns=8):
    """The moves a plan really plays, turn by turn."""
    return tuple(plan[min(turn, len(plan) - 1)] for turn in range(turns))


def fake_coach(play=None):
    made = Coach.__new__(Coach)
    made.seeds = itertools.count()
    if play:
        made.play = play
    return made


# The worked examples in Newcombe (1998), Statistics in Medicine 17:857-872, table I,
# method 3, then two that follow from the formula at 0 and n: z*z / (n + z*z).
@pytest.mark.parametrize(
    "wins, total, low, high",
    [
        (81, 263, 0.2553, 0.3662),
        (15, 148, 0.0624, 0.1605),
        (0, 20, 0.0, 0.1611),
        (1, 29, 0.0061, 0.1718),
        (0, 10, 0.0, 0.2775),
        (10, 10, 0.7225, 1.0),
    ],
)
def test_wilson_matches_published_intervals(wins, total, low, high):
    assert coach.wilson(wins, total) == pytest.approx((low, high), abs=6e-5)


def test_wilson_is_symmetric_and_admits_knowing_nothing():
    assert coach.wilson(0, 0) == (0.0, 1.0)
    for wins in range(21):
        low, high = coach.wilson(wins, 20)
        other_low, other_high = coach.wilson(20 - wins, 20)
        assert 0 <= low <= wins / 20 <= high + 1e-12 <= 1 + 1e-12
        assert (low, high) == pytest.approx((1 - other_high, 1 - other_low))


def test_odds_report_rate_and_interval():
    assert Odds((0,), 0, 0, 0.0).rate == 0.0
    odds = Odds((0,), 263, 81, 5.0)
    assert odds.rate == pytest.approx(81 / 263)
    assert odds.interval == coach.wilson(81, 263)


@pytest.mark.parametrize("moves, opening", [(1, 3), (2, 0), (2, 3), (3, 2), (4, 2)])
def test_every_opening_appears_once_in_its_shortest_form(moves, opening):
    plans = coach.distinct_plans(moves, opening)
    played = [full(plan) for plan in plans]
    wanted = {
        full(plan) for plan in itertools.product(range(moves), repeat=opening + 1)
    }
    assert len(played) == len(set(played))
    assert set(played) == wanted
    assert all(len(plan) == 1 or plan[-1] != plan[-2] for plan in plans)


def test_plans_are_described_in_words():
    assert coach.describe((0,), KNOWN) == "Tackle every turn"
    assert coach.describe((1, 1, 0), KNOWN) == "Growl x2, then Tackle"
    assert (
        coach.describe((2, 1, 1, 2, 3), KNOWN)
        == "Leech Seed, Growl x2, Leech Seed, then Vine Whip"
    )


def test_plans_are_read_from_words():
    assert coach.read_plan("Tackle growl LEECHSEED vinewhip", KNOWN) == (0, 1, 2, 3)
    assert coach.read_plan("mudslap Mud-Slap", ["Tackle", "Mud-Slap"]) == (1, 1)
    for text in ("Ember", "Leech Seed"):
        with pytest.raises(ValueError, match="choose from tackle, growl, leechseed"):
            coach.read_plan(text, KNOWN)


def test_table_shows_counts_and_range():
    text = coach.table([Odds((1, 0), 200, 180, 6.25, 3)], KNOWN)
    row = text.splitlines()[-1]
    assert row == "| Growl, then Tackle | 180/200 | 90% (85% to 93%) | 6.2 | 3 |"


def test_search_halves_the_field_then_judges_on_new_fights():
    calls = []

    def play(state, plans, fights):
        """The truth is that more growling is better; every call adds its own luck."""
        calls.append((state, list(plans), fights))
        noise = random.Random(len(calls))
        return [
            Odds(plan, fights, plan.count(1) * 2 + noise.randrange(2), noise.random())
            for plan in plans
        ]

    rounds, finals = fake_coach(play).search(b"start", 2, 3, first=16, final=200)
    assert [len(plans) for _, plans, _ in calls] == [16, 8, 4, 3]
    assert [fights for _, _, fights in calls] == [16, 32, 64, 200]
    assert {state for state, _, _ in calls} == {b"start"}
    for (_, plans, _), odds, (_, later, _) in zip(
        calls, rounds, calls[1:], strict=False
    ):
        ranked = sorted(odds, key=lambda o: (o.rate, o.average_hp), reverse=True)
        assert odds == ranked
        assert {entry.plan for entry in odds} == set(plans)
        assert later == [entry.plan for entry in odds[: len(later)]]
    # The verdict holds the last call's fights and nothing from the choosing rounds.
    assert all(entry.fights == 200 for entry in finals)
    assert {entry.plan for entry in finals} == set(calls[-1][1])
    assert (0,) not in {entry.plan for entry in finals}


def test_a_small_field_goes_straight_to_the_final():
    calls = []

    def play(state, plans, fights):
        calls.append(fights)
        return [Odds(plan, fights, 0, 0.0) for plan in plans]

    rounds, finals = fake_coach(play).search(b"", 1, 3, first=16, final=50)
    assert (rounds, calls) == ([], [50])
    assert [entry.plan for entry in finals] == [(0,)]


class FakePool:
    """Stands in for the worker processes and remembers what they were asked."""

    def __init__(self, fight):
        self.fight, self.jobs = fight, []

    def map(self, function, jobs, chunksize=1):
        assert function is coach._fight
        self.jobs += jobs
        return map(self.fight, jobs)


def test_play_never_reuses_a_seed_and_counts_only_wins():
    def fight(job):
        _, plan, seed = job
        if plan == (0,):
            return Fight(plan, "won", 5, 4 + seed % 2 * 2, 0)
        return Fight(
            plan, ("won", "lost", "draw", "no PP", "too long")[seed % 5], 9, 7, 3
        )

    made = fake_coach()
    made.pool = FakePool(fight)
    first = made.play(b"s", [(0,), (1, 0)], 20)
    again = made.play(b"s", [(0,), (1, 0)], 20)
    assert (
        first
        == again
        == [
            Odds((0,), 20, 20, 5.0),
            Odds((1, 0), 20, 4, 7.0, unfinished=8, average_foe_hp=3.0),
        ]
    )
    seeds = [seed for _, _, seed in made.pool.jobs]
    assert len(set(seeds)) == len(seeds) == 80
    assert made.play(b"s", [(1,)], 1)[0].fights == 1


def turn_at(me, foe, result=None):
    return Turn(me, foe, result, foe.hp)


def mon(hp, pp=(35, 40), max_hp=20):
    return Mon(1, 5, hp, max_hp, (33, 45), pp, (0,) * 7, 0)


class Script:
    """A battle whose turns are written down in advance."""

    def __init__(self, turns):
        self.turns, self.used, self.undecided = iter(turns), [], None
        self.machine = self
        self.saved = itertools.count(1)

    def load(self, state):
        pass

    def film(self):
        pass

    def cut(self):
        return []

    def reseed(self, seed):
        self.seed = seed

    def advance(self):
        return next(self.turns)

    def use(self, slot, remember=False):
        self.used.append(slot)
        self.undecided = f"before turn {next(self.saved) + 1}" if remember else None
        return next(self.turns)


def fight(monkeypatch, turns, plan):
    script = Script(turns)
    monkeypatch.setattr(coach, "_battle", script)
    return coach._fight((b"", plan, 1)), script.used


def test_a_fight_follows_the_plan_and_removes_the_level_up(monkeypatch):
    turns = [
        turn_at(mon(20), mon(18)),
        turn_at(mon(16), mon(18)),
        turn_at(mon(9), mon(5)),
        # Won, and level 6 added two to both numbers: 9 HP before the experience.
        turn_at(mon(11, max_hp=22), mon(0), "won"),
    ]
    result, used = fight(monkeypatch, turns, (1, 0))
    assert used == [1, 0, 0]
    assert result == Fight((1, 0), "won", 3, 9, 0)


def test_a_fight_can_be_lost_run_dry_or_never_end(monkeypatch):
    start = turn_at(mon(20), mon(18))
    lost = turn_at(mon(0), mon(4), "lost")
    assert fight(monkeypatch, [start, lost], (0,))[0] == Fight((0,), "lost", 1, 0, 4)
    empty = turn_at(mon(12, pp=(0, 40)), mon(8))
    assert fight(monkeypatch, [start, empty], (0,))[0].result == "no PP"
    turns = itertools.repeat(start)
    result, used = fight(monkeypatch, turns, (1,))
    assert (result.result, len(used)) == ("too long", coach.TURN_LIMIT)


def test_neighbouring_fights_get_unrelated_seeds(monkeypatch):
    """Written straight into the game, 1, 2, 3... give the opponent the same move in
    93% of the fights that are three seeds apart, where chance gives 50%."""
    written = []
    for number in range(50):
        script = Script([turn_at(mon(20), mon(18)), turn_at(mon(0), mon(18), "lost")])
        monkeypatch.setattr(coach, "_battle", script)
        coach._fight((b"", (0,), number))
        written.append(script.seed)
    assert all(0 <= seed < 2**32 for seed in written)
    ordered = sorted(written)
    assert ordered != written
    assert min(b - a for a, b in zip(ordered, ordered[1:], strict=False)) > 1000


def test_review_rates_every_usable_move_from_before_the_choice():
    calls = []

    def play(state, plans, fights):
        calls.append((state, plans, fights))
        return [Odds(plan, fights, plan[0], 1.0) for plan in plans]

    made = fake_coach(play)
    made.battle = Script(
        [
            turn_at(mon(20), mon(18)),
            turn_at(mon(16), mon(14)),
            turn_at(mon(12, pp=(0, 39)), mon(9)),
            turn_at(mon(0), mon(9), "lost"),
        ]
    )
    story = made.review("before turn 1", (1, 0, 1), then=(0,), fights=30)
    # Each turn starts from the position saved before the opponent chose, and a move
    # without PP is not offered.
    assert calls == [
        ("before turn 1", [(0, 0), (1, 0)], 30),
        ("before turn 2", [(0, 0), (1, 0)], 30),
        ("before turn 3", [(1, 0)], 30),
    ]
    assert made.battle.used == [1, 0, 1]
    assert [entry["chose"] for entry in story] == [1, 0, 1]
    assert [entry["foe_hp"] for entry in story] == [18, 14, 9]
    assert [entry["result"] for entry in story] == [None, None, "lost"]


def test_a_stuck_fight_does_not_lose_the_others(monkeypatch):
    class Stuck(Script):
        def use(self, slot, remember=False):
            raise RuntimeError("the battle never reached a decision")

    monkeypatch.setattr(coach, "_battle", Stuck([turn_at(mon(20), mon(18))]))
    assert coach._fight((b"", (0,), 1)) == Fight((0,), "stuck", 0, 20, 18)


def test_difference_matches_published_intervals():
    """Newcombe (1998), Statistics in Medicine 17:873-890, table II, method 10."""
    a, b = Odds((0,), 70, 56, 0.0), Odds((1,), 80, 48, 0.0)
    assert coach.difference(a, b) == pytest.approx((0.0524, 0.3339), abs=6e-5)
    low, high = coach.difference(b, a)
    assert (low, high) == pytest.approx((-0.3339, -0.0524), abs=6e-5)
    wide = coach.difference(a, b, 3)
    assert wide[0] < 0.0524 and wide[1] > 0.3339


def test_the_verdict_admits_a_close_result():
    finals = [
        Odds((1, 1, 0), 400, 340, 6.5),
        Odds((0,), 400, 325, 4.9),
        Odds((1, 1, 1, 0), 400, 285, 4.7),
    ]
    text = coach.verdict(finals, KNOWN)
    assert text.startswith('Too close to call: "Growl x2, then Tackle" came first')
    assert '"Tackle every turn"' in text and "x3" not in text
    clear = coach.verdict([finals[0], finals[2]], KNOWN)
    assert clear == '"Growl x2, then Tackle" won clearly more often than the others.'
    assert "single fight" in coach.verdict([Odds((0,), 9, 0, 0.0)] * 2, KNOWN)


def test_a_choice_is_only_called_worse_when_the_fights_show_it():
    good, near, bad = (Odds((s, 0), 100, w, 5.0) for s, w in ((0, 85), (1, 80), (2, 9)))
    options = {0: good, 1: near, 2: bad}
    assert coach.judge(0, options, KNOWN) == "The best choice, or level with it."
    assert coach.judge(1, options, KNOWN) == "Too close to call."
    assert coach.judge(2, options, KNOWN) == "Tackle was better, by about 76 points."
    assert coach.judge(0, {0: good}, KNOWN) == "No other choice."
    lost = {slot: Odds((slot, 0), 100, 0, 0.0) for slot in (0, 1)}
    assert coach.judge(1, lost, KNOWN) == "No move won any fight from here."


def test_plans_that_never_win_are_ranked_by_how_close_they_came():
    def play(state, plans, fights):
        return [
            Odds(plan, fights, 0, 0.0, 0, 30.0 - 10 * plan.count(1)) for plan in plans
        ]

    rounds, finals = fake_coach(play).search(b"", 2, 3, first=1, final=1)
    assert finals[0].plan.count(1) == max(o.plan.count(1) for o in rounds[0])


def test_the_number_of_fights_is_known_in_advance():
    asked = []

    def play(state, plans, fights):
        asked.append(len(plans) * fights)
        return [Odds(plan, fights, 0, 0.0) for plan in plans]

    fake_coach(play).search(b"", 2, 3, first=16, final=400)
    assert coach.fights_needed(16, 16, 400) == sum(asked) == 1968


def test_review_needs_moves(capsys):
    with pytest.raises(SystemExit):
        coach.main(["review", "nosuch", "1"])
    assert "review needs the moves" in capsys.readouterr().err


def test_an_unknown_session_is_reported_plainly(capsys):
    with pytest.raises(SystemExit):
        coach.main(["plans", "no-such-session", "1"])
    assert "no-such-session" in capsys.readouterr().err


def test_events_do_not_mistake_a_level_up_for_healing():
    before = turn_at(mon(9), mon(4))
    after = turn_at(replace(mon(8, max_hp=22), level=6), mon(0), "won")
    assert coach.events(before, after) == [
        "We lost 3 HP.",
        "The foe lost 4 HP.",
        "We grew to level 6.",
    ]
    assert coach.events(before, before) == ["We lost no HP.", "The foe lost no HP."]


def test_a_long_film_is_thinned_and_keeps_both_ends():
    film = [np.full((4, 6, 3), shade, np.uint8) for shade in range(100)]
    short = coach.pictures(film, most=5)
    assert len(short) == 5 and len(coach.pictures(film[:3])) == 3
    ends = coach.pictures([film[0], film[-1]])
    assert [short[0], short[-1]] == ends
    assert coach.pictures([]) == []


class Growler:
    def choose(self, turn, number):
        return 1

    def __str__(self):
        return "Growler"


def test_a_first_move_is_followed_by_good_play():
    plan, turn = coach.First(0, Growler()), turn_at(mon(9), mon(9))
    assert [coach.pick(plan, turn, number) for number in range(3)] == [0, 1, 1]


def test_a_review_can_assume_good_play_and_say_what_it_would_do():
    def play(state, plans, fights):
        assert plans == [coach.First(slot, growler) for slot in (0, 1)]
        return [Odds(plan, fights, 5 + plan.slot, 1.0) for plan in plans]

    growler = Growler()
    made = fake_coach(play)
    made.battle = Script(
        [turn_at(mon(20), mon(18)), turn_at(mon(0), mon(9), "lost")],
    )
    made.battle.layout = type("Layout", (), {"name": "Test"})
    made.battle.species_name = str
    story = made.review(b"", (0,), then=growler, fights=30)
    options = story[0]["odds"]
    assert [odds.wins for odds in options.values()] == [5, 6]
    lead = {0: Odds((0,), 100, 10, 1.0), 1: Odds((1,), 100, 90, 1.0)}
    assert coach.judge(0, lead, KNOWN) == "Growl was better, by about 80 points."
    story[0]["judgement"] = ""
    page = coach.fight_data(made.battle, story, KNOWN, growler)
    assert (page["policy"], page["solved"]) == ("Growler", True)
    assert page["turns"][0]["follows"] == 1
    fixed = coach.fight_data(made.battle, story, KNOWN, (1, 0))
    assert "follows" not in fixed["turns"][0] and not fixed["solved"]


# --- Several Pokemon -----------------------------------------------------------------

NAMES = (("Mossling", ("Bump", "Glare", "Nap")), ("Gullet", ("Peck", "Splash")))
MOSSLING, GULLET = 0, 1


def member(species, hp, pp, max_hp=20):
    return Mon(species, 5, hp, max_hp, tuple(range(1, len(pp) + 1)), pp, (0,) * 7, 0)


def team_turn(
    hp=(12, 9), foe=15, place=0, ask="move", result=None, pp=(9, 9, 9), **new
):
    team = member(MOSSLING, hp[0], pp), member(GULLET, hp[1], (9, 9))
    foes = member(7, 0, (9,)), member(8, foe, (9,), max_hp=30)
    turn = Turn(team[place], foes[1], result, foe, ask, place, 1, team, foes)
    return replace(turn, **new)


class Dex:
    """Names for made-up species and moves."""

    layout = type("Layout", (), {"name": "Test"})

    def species_name(self, species):
        return {MOSSLING: "Mossling", GULLET: "Gullet", 7: "Pup", 8: "Hound"}[species]

    def move_name(self, move):
        return ("Bump", "Glare", "Nap")[move - 1]


def test_the_possible_answers_depend_on_the_question():
    assert team_turn().choices() == (0, 1, 2, SWITCH + 1)
    assert team_turn(pp=(9, 0, 9)).choices() == (0, 2, SWITCH + 1)
    assert team_turn(trapped=True).choices() == (0, 1, 2)
    assert team_turn(hp=(12, 0)).choices() == (0, 1, 2)
    assert team_turn(hp=(0, 9), ask="send").choices() == (SWITCH + 1,)
    assert team_turn(place=1, ask="offer").choices() == (STAY, SWITCH)
    assert turn_at(mon(9), mon(9)).choices() == (0, 1)


def test_a_team_plan_follows_its_steps_then_each_usual_move():
    plan = TeamPlan(((0, 1), (1, None), (1, 0)), (2, 1), NAMES)
    first, second = team_turn(), team_turn(place=1)
    assert [plan.choose(first, number) for number in (0, 1)] == [1, SWITCH + 1]
    assert [plan.choose(second, number) for number in (2, 3)] == [0, 1]
    assert plan.choose(first, 9) == 2
    # A step that does not fit is skipped: the other one is out, or it has fainted.
    assert plan.choose(first, 2) == 2
    assert plan.choose(second, 1) == 1
    assert plan.choose(team_turn(hp=(12, 0)), 1) == 2


def test_a_team_plan_answers_questions_it_has_no_step_for():
    plan = TeamPlan(((1, None),), (0, 0), NAMES)
    offer = team_turn(ask="offer")
    assert (plan.choose(offer, 0), plan.choose(offer, 1)) == (SWITCH + 1, STAY)
    sent = team_turn(hp=(0, 9), ask="send")
    assert plan.choose(sent, 5) == SWITCH + 1
    assert plan.choose(team_turn(pp=(0, 9, 9)), 5) == 1  # out of PP: the next one
    empty = team_turn(hp=(9, 0), pp=(0, 0, 0))
    assert (empty.choices(), plan.choose(empty, 5)) == ((), 0)


def test_team_plans_are_described():
    plan = TeamPlan(((0, 1), (0, 1), (1, None), (1, 1)), (0, 0), NAMES)
    usual = "Bump with Mossling and Peck with Gullet"
    assert str(plan) == f"Glare x2, switch to Gullet, Splash, then {usual}"
    assert coach.describe(TeamPlan((), (0, 0), NAMES), KNOWN) == usual


def test_every_team_opening_appears_once():
    turn = team_turn(pp=(9, 0, 9))
    assert coach.openings(turn, 1) == [(), ((1, None),), ((0, 0),), ((0, 2),)]
    longer = coach.openings(turn, 3)
    assert len(longer) == len(set(longer))
    assert ((0, 0), (1, None), (1, 1)) in longer
    assert ((1, None), (0, None)) not in longer  # there and straight back
    assert ((1, None), (1, 0), (0, None)) in longer
    assert coach.openings(team_turn(hp=(12, 0)), 1) == [
        (),
        ((0, 0),),
        ((0, 1),),
        ((0, 2),),
    ]
    plans = coach.team_plans(turn, NAMES, [(0, 2), (1,)], 1)
    # An opening that only spells out the usual move is left out.
    assert {(plan.steps, plan.usual) for plan in plans} == {
        ((), (0, 1)),
        ((), (2, 1)),
        (((1, None),), (0, 1)),
        (((1, None),), (2, 1)),
        (((0, 0),), (2, 1)),
        (((0, 2),), (0, 1)),
    }


def test_the_usual_moves_are_tried_for_each_pokemon_in_turn():
    calls = []

    def play(state, plans, fights):
        """Nap is best for the first one, Splash for the second."""
        calls.append([(plan.steps, plan.usual) for plan in plans])
        lead = 1 if plans[0].steps else 0
        wins = {0: (1, 2, 3), 1: (0, 5)}[lead]
        return [Odds(plan, fights, wins[plan.usual[lead]], 0.0) for plan in plans]

    made = fake_coach(play)
    usual = made.usual_moves(b"", team_turn(), NAMES, 9)
    assert usual == [(2, 1), (1, 0)]
    assert calls == [
        [((), (slot, 0)) for slot in range(3)],
        [(((1, None),), (2, slot)) for slot in range(2)],
    ]


def test_a_team_fight_counts_everybody(monkeypatch):
    plan = TeamPlan((), (0, 0), NAMES)
    start = team_turn()
    won = team_turn(hp=(0, 7), place=1, foe=0, result="won")
    grown = member(GULLET, 9, (9, 9), max_hp=22)  # a level up added two
    won = replace(won, me=grown, team=(won.team[0], grown))
    turns = [start, team_turn(hp=(0, 9), ask="send"), team_turn((0, 9), place=1), won]
    result, used = fight(monkeypatch, turns, plan)
    assert used == [0, SWITCH + 1, 0]
    assert result == Fight(plan, "won", 2, 7, 0)  # sending one out takes no turn
    empty = team_turn(hp=(9, 0), pp=(0, 0, 0))
    assert fight(monkeypatch, [empty], plan)[0].result == "no PP"
    lost = team_turn(hp=(3, 0), foe=4, result="draw")
    assert fight(monkeypatch, [start, lost], plan)[0].hp == 3


def script(text, after=None):
    return coach.Script(text, Dex(), NAMES, after)


def test_a_team_review_is_typed_as_moves_and_names():
    typed = script("glare Gullet Splash Mossling Bump")
    asked = [
        (team_turn(), 1),
        (team_turn(), SWITCH + 1),
        (team_turn(place=1), 1),
        (team_turn(place=1), SWITCH),
        (team_turn(), 0),
        (team_turn(), 0),  # the last move is repeated
    ]
    # Gullet's moves have the first two names here.
    typed.words[2] = "Glare"
    assert [typed.choose(turn, 0) for turn, _ in asked] == [want for _, want in asked]


def test_a_team_review_handles_questions_that_were_left_out():
    after = TeamPlan((), (2, 1), NAMES)
    typed = script("Bump Stay Bump", after)
    assert typed.choose(team_turn(), 0) == 0
    assert typed.choose(team_turn(ask="offer"), 1) == STAY
    # Not mentioned: decline, or send out the first one that can fight.
    assert typed.choose(team_turn(ask="offer"), 2) == STAY
    assert typed.choose(team_turn(hp=(0, 9), ask="send"), 3) == SWITCH + 1
    assert typed.choose(team_turn(), 4) == 0
    # The last move is out of PP, so the assumed plan takes over.
    assert typed.choose(team_turn(pp=(0, 9, 9)), 5) == 2
    with pytest.raises(ValueError, match="'Nap' to question 1; choose from bump, gl"):
        script("Nap").choose(team_turn(place=1), 0)


def test_a_plan_for_after_each_choice_can_be_typed():
    plan = coach.read_usual("gullet:splash Mossling:Nap", team_turn(), NAMES)
    assert (plan.steps, plan.usual) == ((), (2, 1))
    for wrong in ("Mossling:Splash", "Hound:Bump", "Bump"):
        with pytest.raises(ValueError, match="Pokemon:Move"):
            coach.read_usual(wrong, team_turn(), NAMES)


def test_two_of_a_kind_get_different_names():
    twins = replace(team_turn(), team=(team_turn().team[0],) * 2)
    assert [name for name, _ in coach.team_names(Dex(), twins)] == [
        "Mossling",
        "Mossling 2",
    ]


def test_a_team_review_rates_switches_and_the_forced_choice():
    calls = []

    def play(state, plans, fights):
        calls.append((state, [plan.slot for plan in plans]))
        return [Odds(plan, fights, 50 + plan.slot, 1.0) for plan in plans]

    then = TeamPlan((), (0, 0), NAMES)
    made = fake_coach(play)
    made.battle = Script(
        [
            team_turn(),
            team_turn(hp=(0, 9), ask="send"),
            team_turn(hp=(0, 9), place=1),
            team_turn(hp=(0, 0), place=1, result="lost"),
        ]
    )
    story = made.review("before turn 1", script("Bump Gullet Bump", then), then, 100)
    assert calls == [
        ("before turn 1", [0, 1, 2, SWITCH + 1]),
        ("before turn 2", [SWITCH + 1]),
        ("before turn 3", [0, 1]),
    ]
    assert made.battle.used == [0, SWITCH + 1, 0]
    for entry in story:
        entry["known"] = coach.answers(Dex(), entry["before"], NAMES)
        entry["judgement"] = coach.judge(entry["chose"], entry["odds"], entry["known"])
    lead = {0: Odds((0,), 100, 10, 1.0), SWITCH + 1: Odds((1,), 100, 90, 1.0)}
    better = coach.judge(0, lead, story[0]["known"])
    assert better == "Switch to Gullet was better, by about 80 points."
    page = coach.fight_data(Dex(), story, [], then)
    assert [option["move"] for option in page["turns"][0]["options"]] == [
        "Bump",
        "Glare",
        "Nap",
        "Switch to Gullet",
    ]
    assert page["turns"][0]["options"][3]["pp"] is None
    assert page["turns"][1]["options"][0]["move"] == "Send out Gullet"
    assert [turn["follows"] for turn in page["turns"]] == [0, 0, 0]
    assert page["turns"][0]["me"]["team_hp"] == 21
    assert not page["solved"]
    steps = TeamPlan(((0, 1),), (0, 0), NAMES)
    assert "follows" not in coach.fight_data(Dex(), story, [], steps)["turns"][0]


def test_events_in_a_team_battle_name_who_was_hurt():
    before, name = team_turn(), Dex().species_name
    after = team_turn(hp=(12, 4), place=1)
    assert coach.team_events(before, after, name) == [
        "Gullet lost 5 HP.",
        "Gullet came in.",
        "The foe lost no HP.",
    ]
    after = team_turn(hp=(0, 9), foe=10, ask="send")
    assert coach.team_events(before, after, name) == [
        "Mossling lost 12 HP and fainted.",
        "The foe lost 5 HP.",
    ]
    earlier = replace(before, foe_place=0)
    offer = coach.team_events(earlier, replace(before, ask="offer"), name)
    assert offer[-1] == "The foe is about to send out Hound."


def test_a_first_answer_hands_its_plan_the_questions_from_the_start():
    plan = TeamPlan(((0, 1),), (2, 0), NAMES)
    first = coach.First(0, plan)
    assert [first.choose(team_turn(), number) for number in range(3)] == [0, 1, 2]


class Refused:
    machine = type("Machine", (), {"load": lambda self, state: None})()

    def __init__(self, party, double):
        self.party, self.is_double = party, double

    def in_battle(self):
        return True

    def quick(self):
        pass

    def settle(self):
        pass

    def party_size(self):
        return self.party

    def double(self):
        return self.is_double


def test_ds_teams_and_double_battles_are_refused():
    def fake(kind, *facts):
        made = object.__new__(type("Fake", (Refused, kind), {}))
        Refused.__init__(made, *facts)
        return made

    made = fake_coach()
    made.battle = fake(coach.DSBattle, 2, False)
    with pytest.raises(ValueError, match="exactly one Pokemon"):
        made.start(b"")
    made.battle = fake(coach.Battle, 2, True)
    with pytest.raises(ValueError, match="double battles"):
        made.start(b"")


def test_only_moves_and_switches_count_towards_the_turn_limit(monkeypatch):
    """Sends and offers do not take a turn, so a long team fight may ask more often."""
    monkeypatch.setattr(coach, "TURN_LIMIT", 3)
    questions = [
        team_turn(),
        team_turn(hp=(0, 9), ask="send"),
        team_turn(place=1),
        team_turn(place=1, ask="offer"),
        team_turn(place=1),
        team_turn(hp=(0, 9), ask="offer"),
    ]
    plan = TeamPlan((), (0, 0), NAMES)
    won = [*questions, team_turn(foe=0, result="won")]
    result, used = fight(monkeypatch, won, plan)
    assert (result.result, result.turns, len(used)) == ("won", 3, 6)
    result, used = fight(monkeypatch, [*questions, team_turn()], plan)
    assert (result.result, result.turns, len(used)) == ("too long", 3, 6)
    made = fake_coach(lambda state, plans, n: [Odds(p, n, 0, 0.0) for p in plans])
    made.battle = Script([*questions, team_turn()])
    assert len(made.review(b"", plan, plan, fights=1)) == 6


@pytest.mark.parametrize("pp", [(0, 40), (0, 0)])
def test_a_review_stops_where_the_chosen_move_has_no_pp(capsys, pp):
    """The simulated fights end there too. This used to crash the page."""
    made = fake_coach(lambda state, plans, n: [Odds(p, n, 1, 1.0) for p in plans])
    empty = turn_at(mon(12, pp=pp), mon(8))
    made.battle = Script([turn_at(mon(20), mon(18)), empty])
    made.battle.layout = type("Layout", (), {"name": "Test"})
    made.battle.species_name = str
    made.battle.move_name = lambda move: "Tackle"
    story = made.review(b"", (0,), (1,), fights=5)
    assert (len(story), made.battle.used) == (1, [0])
    assert "Tackle has no PP left at question 2" in capsys.readouterr().out
    story[0]["judgement"] = coach.judge(0, story[0]["odds"], KNOWN)
    assert coach.fight_data(made.battle, story, KNOWN, (1,))["result"] == "unfinished"
    made.battle.turns = iter([empty])
    with pytest.raises(ValueError, match="no PP left at question 1"):
        made.review(b"", (0,), (1,), fights=5)


def test_all_fights_of_a_team_search_are_announced(capsys):
    played = []

    def play(state, plans, fights):
        played.append(len(plans) * fights)
        return [Odds(plan, fights, 0, 0.0) for plan in plans]

    args = argparse.Namespace(opening=None, first=2, fights=3)
    made = fake_coach(play)
    made.battle = None
    coach._plans(made, b"", list(KNOWN), args, team_turn(), NAMES)
    assert f" plans, {sum(played)} fights in all." in capsys.readouterr().out


@pytest.mark.parametrize(
    "words, says",
    [
        ("plans any 1 --workers 0", "--workers: must be"),
        ("plans any 1 --fights 0", "--fights: must be at least 1"),
        ("plans any 1 --out .", "--out: . is a folder"),
        ("plans any -1", "step: must be at least 0"),
        ("review any 1 Tackle --page .", "--page: . is a folder"),
    ],
)
def test_bad_arguments_are_explained(capsys, words, says):
    with pytest.raises(SystemExit):
        coach.main(words.split())
    assert says in capsys.readouterr().err


def test_a_missing_game_or_emulator_is_explained(tmp_path, monkeypatch):
    with pytest.raises(BadInput, match="there is no game at"):
        coach.open_battle(tmp_path / "game.gba", tmp_path)
    monkeypatch.setattr("rewind_tree.play.ROOT", tmp_path)
    for name in ("game.gba", "game.nds"):
        (tmp_path / name).touch()
        with pytest.raises(BadInput, match="Download .*_libretro.dll from"):
            coach.open_battle(tmp_path / name, tmp_path)


def test_a_verdict_allows_for_the_number_of_comparisons():
    """A gap that is clear between two plans may be luck among several."""
    first, second = Odds((0,), 200, 120, 5.0), Odds((1,), 200, 98, 5.0)
    others = [Odds((slot,), 200, 20, 5.0) for slot in (2, 3)]
    assert "won clearly" in coach.verdict([first, second], KNOWN)
    assert "Too close" in coach.verdict([first, second, *others], KNOWN)
    both = {0: first, 1: second}
    assert coach.judge(1, both, KNOWN) == "Tackle was better, by about 11 points."
    many = both | dict(zip((2, 3), others, strict=True))
    assert coach.judge(1, many, KNOWN) == "Too close to call."


@pytest.mark.parametrize("moves", [1, 2, 3])
def test_a_teams_openings_are_one_answer_long(capsys, moves):
    """Whoever leads. With two moves it used to be three answers and 160 plans, and
    with one move no opening switch was tried."""
    made = fake_coach(
        lambda state, plans, fights: [Odds(plan, fights, 1, 1.0) for plan in plans]
    )
    made.battle = None
    turn = team_turn()
    first = replace(turn.team[0], moves=(1, 2, 3, 4)[:moves], pp=(9,) * moves)
    turn = replace(turn, me=first, team=(first, *turn.team[1:]))
    args = argparse.Namespace(opening=None, first=2, fights=3)
    coach._plans(made, b"", KNOWN[:moves], args, turn, NAMES)
    said = capsys.readouterr().out
    count = int(said.split(" plans,")[0].split()[-1])
    assert count <= 24
    assert "witch to" in said
