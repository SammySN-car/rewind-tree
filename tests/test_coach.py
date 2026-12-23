"""The battle coach's arithmetic and search, without a ROM or an emulator core."""

import itertools
import random
from dataclasses import replace

import numpy as np
import pytest

from rewind_tree import coach
from rewind_tree.battle import Mon, Turn
from rewind_tree.coach import Coach, Fight, Odds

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
    story = made.review("before turn 1", (1, 0), then=(0,), fights=30)
    # Each turn starts from the position saved before the opponent chose, and a move
    # without PP is not offered.
    assert calls == [
        ("before turn 1", [(0, 0), (1, 0)], 30),
        ("before turn 2", [(0, 0), (1, 0)], 30),
        ("before turn 3", [(1, 0)], 30),
    ]
    assert made.battle.used == [1, 0, 0]
    assert [entry["chose"] for entry in story] == [1, 0, 0]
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
