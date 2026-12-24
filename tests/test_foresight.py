from __future__ import annotations

import random
import xml.etree.ElementTree as ElementTree
from dataclasses import replace

import numpy as np
import pytest

from rewind_tree import foresight, learn, relearn
from rewind_tree.env import HOLE
from rewind_tree.foresight import (
    FRAMES,
    LEARNED,
    PLANNED,
    REPEATS,
    Board,
    Planner,
    StepNet,
    Training,
    board,
    draw,
    learn_steps,
    lessons,
)
from rewind_tree.learn import ARROW, FALL, KINDS, LOST, PLAIN, REFUSED, View, look
from rewind_tree.relearn import Floor, ModelEnv, Results, Row
from rewind_tree.rust_core import RustLibbetEnv, library_path

needs_core = pytest.mark.skipif(
    not library_path().is_file(),
    reason="the Rust core is not built: run `cargo build --release` in core/",
)


def floor(shades: str, **given) -> View:
    """A floor from its shades, one line per row. The door is over the first tile."""
    lines = shades.split()
    tiles = bytearray([LOST] * 64)
    for y, line in enumerate(lines):
        for x, shade in enumerate(line):
            tiles[8 * y + x] = int(shade)
    view = View(bytes(tiles), 0, 0, len(lines[0]), len(lines), 0, False, 0, 10)
    return replace(view, **given)


def board_of(view: View) -> Board:
    tiles = np.frombuffer(view.tiles, np.uint8)
    return board(tiles, view.exit_x, view.exit_open)


@pytest.fixture(scope="module")
def model() -> ModelEnv:
    env = RustLibbetEnv(2, 182)  # a 4x4 floor with a trap door
    yield ModelEnv(env)
    env.close()


# --- What the network is given ------------------------------------------------


@pytest.mark.parametrize("is_open", [False, True])
def test_the_board_shows_what_the_present_network_sees_ahead(is_open):
    view = floor("0123 3021 1130", exit_x=2, exit_open=is_open)
    seen = board_of(view)
    middle = (2 * learn.REACH + 1) ** 2 // 2
    for tile, place in enumerate(seen.places):
        y, x = divmod(int(place), 8)
        rows = np.repeat(learn.pack([view]), 8, axis=0)
        given = learn.features(rows, np.full(8, x), np.full(8, y), np.arange(8))
        ahead = given[:, middle * KINDS : (middle + 1) * KINDS].argmax(axis=1)
        assert (seen.kinds[tile] == ahead + KINDS * (np.arange(8) > 3)).all()


@needs_core
def test_presses_lead_where_the_game_goes(model):
    seen, moved = board_of(look(model, model.start_obs)), 0
    for tile, place in enumerate(seen.places):
        for press in range(8):
            obs = replace(model.start_obs, x=int(place) % 8, y=int(place) // 8)
            model.load((obs, 0))
            step = model.step(press)
            if step.kind == "moved":
                there = 8 * step.obs.y + step.obs.x
                assert seen.places[seen.lands[tile, press]] == there
                moved += 1
    assert moved > 10


def test_the_far_network_sees_the_same_nearby_and_also_the_rest():
    view = floor("01230123 30213021 11301130 01230123 22222222 01230121")
    rows = np.repeat(learn.pack([view]), 8, axis=0)
    at = np.zeros(8, int), np.zeros(8, int), np.arange(8)
    for mirrored in (False, True):
        near = learn.features(rows, *at, mirrored)
        far = foresight.far_features(rows, *at, mirrored)
        side = 2 * foresight.FAR + 1
        cut = slice(foresight.FAR - learn.REACH, foresight.FAR + learn.REACH + 1)
        wide = far[:, :-2].reshape(8, side, side, KINDS)
        assert np.array_equal(wide[:, cut, cut].reshape(8, -1), near[:, :-2])
        assert np.array_equal(far[:, -2:], near[:, -2:])
    # Libbet is in one corner. The far network notices a change in the other.
    rows[:, 8 * 5 + 7] ^= 2
    assert np.array_equal(learn.features(rows, *at, True), near)
    assert not np.array_equal(foresight.far_features(rows, *at, True), far)


@needs_core
def test_lessons_hold_every_different_press_once(model):
    data = relearn.roam(model, "undo", 8_000, 1).cut(8_000)
    known = lessons(data)
    told = {
        (int(one.board.places[tile]), *rest)
        for one in known
        for tile, *rest in one.presses.tolist()
    }
    assert told == {tuple(row) for row in foresight.presses(data).tolist()}
    assert sum(len(one.presses) for one in known) < len(data) / 2
    assert {FALL, PLAIN, ARROW, REFUSED} <= {row[3] for row in told}


@needs_core
def test_showing_evenly_gives_every_floor_the_same_share(model):
    much = relearn.roam(model, "undo", 20_000, 1).cut(20_000)
    other = replace(much, before=much.before.copy()).keep(np.arange(len(much)) < 60)
    other.before[:, 0] ^= 1  # another floor, of which little was seen
    even = foresight.shown_evenly(learn.join([much, other]), 0, 20_000)
    share = (even.before[:, 0] & 3 == other.before[0, 0] & 3).mean()
    kinds = len(foresight.floors_seen(learn.join([much, other]))[0])
    assert share == pytest.approx(1 / kinds, abs=0.02)


# --- The network --------------------------------------------------------------


@needs_core
def test_gradients_are_the_slope_of_the_loss(model):
    known = lessons(relearn.everything(model))
    net = StepNet(3, steps=4)
    net.w = {name: w.astype(np.float64) for name, w in net.w.items()}
    batch = draw(known, np.random.default_rng(0), 3)
    _, slopes = net.gradients(batch)
    assert set(slopes) == set(net.w)
    for name, slope in slopes.items():
        at = np.unravel_index(np.abs(slope).argmax(), slope.shape)
        ends = []
        for change in (1e-5, -2e-5):
            net.w[name][at] += change
            ends.append(net.gradients(batch)[0])
        assert slope[at] == pytest.approx((ends[0] - ends[1]) / 2e-5, rel=1e-3)


@pytest.mark.parametrize("steps", [1, 3])
def test_each_step_of_thinking_reaches_one_press_further(steps):
    """On a single row, a press leads at most two tiles further."""
    net = StepNet(0, steps)
    one, other = floor("00000000"), floor("00000002")
    notes = [
        net.think(seen.lands, seen.kinds)[-1][2] for seen in map(board_of, (one, other))
    ]
    changed = np.abs(notes[0] - notes[1]).max(axis=1) > 0
    assert changed.any()
    assert not changed[: 7 - 2 * steps].any()


@pytest.fixture(scope="module")
def rows_of_tiles() -> list[foresight.Lesson]:
    """Made-up floors of one row, where a tile is a trap door if every way on from it
    ends where no move is left, however many moves that takes."""
    rng = np.random.default_rng(0)
    known = []
    for _ in range(200):
        shades = np.cumsum(rng.choice([0, 1, 1, 1, 2, 3], 8)) % 4
        seen = board_of(floor("".join(map(str, shades))))
        goes = seen.kinds % KINDS < 2
        alive = np.append(np.ones(8, bool), False)
        for _ in range(8):
            alive[:8] = (goes & alive[seen.lands]).any(axis=1)
        came = np.where(alive[seen.lands], PLAIN, FALL)[goes]
        tile, press = np.nonzero(goes)
        rows = np.stack([tile, press, np.zeros_like(tile), came], axis=1)
        if len(rows):
            known.append(foresight.Lesson(seen, rows))
    return known


def test_it_learns_trap_doors_that_take_several_steps(rows_of_tiles, monkeypatch):
    """With enough steps it knows them on new floors. With one step it cannot."""
    monkeypatch.setattr(foresight, "lessons", lambda data: data)
    wrong = {}
    for steps in (1, 10):
        net = learn_steps(rows_of_tiles[50:], 0, steps, Training(1_000, 8))
        errors = []
        for lesson in rows_of_tiles[:50]:
            seen, (tile, press, _, came) = lesson.board, lesson.presses.T
            notes = net.think(seen.lands, seen.kinds)[-1][2]
            out, _, _ = net.answer(
                notes, seen.lands[tile, press], seen.kinds[tile, press]
            )
            errors += (out.argmax(axis=1) != came).tolist()
        wrong[steps] = np.mean(errors)
    assert wrong[10] < 0.03 < 0.08 < wrong[1]


# --- Rules instead of a network -----------------------------------------------

STAY, NEXT = 0, 1  # a roll to the same shade and to the next one


def rule(worth: dict[int, int], enough: int) -> foresight.Rule:
    """All kinds of moves that are not in `worth` are blocked."""
    usual = np.full((2, 2 * KINDS), REFUSED)
    usual[:, [STAY, NEXT]] = PLAIN
    line = [worth.get(move, foresight.BLOCKED) for move in range(foresight.MOVES)]
    return foresight.Rule(tuple(line), enough, usual, 0)


def test_points_are_counted_along_the_best_way():
    seen = board_of(floor("00120"))
    count = [
        foresight.points(seen, np.array([rule(worth, 1).worth]))[0].tolist()
        for worth in ({STAY: 1, NEXT: 1}, {STAY: 0, NEXT: 1}, {NEXT: 1})
    ]
    # Back and forth on the two equal tiles for ever, or on to the 2 and stuck.
    assert count[0] == [foresight.STEPS, foresight.STEPS, 1, 0, 0]
    assert count[1] == [2, 2, 1, 0, 0]
    assert count[2] == [0, 2, 1, 0, 0]


def test_a_rule_foresees_a_fall_where_there_are_too_few_points():
    odds, lands = rule({STAY: 0, NEXT: 1}, 2).foresee(floor("00120"))
    right = 0
    assert [lands[place, right] for place in range(3)] == [1, 2, 3]
    foreseen = odds[0, :4, right].argmax(axis=1).tolist()
    assert foreseen == [PLAIN, FALL, FALL, REFUSED]


def test_fitting_finds_a_rule_that_explains_every_fall(monkeypatch):
    """Made-up floors on which a tile is a trap door if one cannot roll on to a new
    shade twice. Rule A cannot say that and rule B can."""
    monkeypatch.setattr(foresight, "lessons", lambda data: data)
    true, known = rule({STAY: 0, NEXT: 1}, 2), []
    rng = np.random.default_rng(0)
    for _ in range(60):
        shades = "".join(map(str, np.cumsum(rng.choice([0, 0, 1, 1, 3], 8)) % 4))
        seen = board_of(floor(shades))
        tile, press = np.nonzero(np.isin(seen.kinds, (STAY, NEXT)))
        came = true.foresee(floor(shades))[0][0, seen.places[tile], press].argmax(
            axis=1
        )
        rows = np.stack([tile, press, np.zeros_like(tile), came], axis=1)
        known.append(foresight.Lesson(seen, rows))
    assert foresight.fit_rule("rule B", known, 0).wrong == 0
    assert foresight.fit_rule("rule A", known, 0).wrong > 0


def test_falls_do_not_count_as_what_a_press_usually_does():
    """Rolling right on 0000: two falls and one move. The rule itself adds the falls."""
    rows = np.array([(0, 0, 0, FALL), (1, 0, 0, FALL), (2, 0, 0, PLAIN)])
    usual = foresight.usual_results([foresight.Lesson(board_of(floor("0000")), rows)])
    assert usual[0, STAY] == PLAIN
    assert usual[0, NEXT] == REFUSED  # never seen


@needs_core
def test_a_rule_learns_from_play_what_presses_do(model):
    data = relearn.roam(model, "undo", 40_000, 1).cut(40_000)
    fitted = foresight.fit_rule("rule A", data, 0)
    assert fitted.wrong == 0
    assert fitted.usual[0, [0, 1, 2, 3]].tolist() == [PLAIN, ARROW, REFUSED, REFUSED]
    assert fitted.usual[1, 1] == PLAIN  # no second arrow on the same spot
    assert fitted.usual[0, foresight.OPEN] == learn.LEFT
    blind = foresight.fit_rule("rule A", data.keep(data.outcome != learn.WON), 0)
    assert blind.usual[0, foresight.OPEN] != learn.LEFT
    games = [learn.play(model, Planner(fitted).choose, 160, seed) for seed in range(5)]
    assert all(game.won for game in games)


# --- The player ---------------------------------------------------------------


@pytest.fixture(scope="module")
def net(model) -> StepNet:
    return learn_steps(relearn.everything(model), 0, how=Training(1_200, 4))


@needs_core
def test_the_player_clears_a_floor_it_has_seen(model, net):
    games = [learn.play(model, Planner(net).choose, 160, seed) for seed in range(5)]
    assert all(game.won for game in games)


@needs_core
def test_without_the_falls_it_does_not_know_trap_doors(model, net):
    data = relearn.everything(model)
    blind = learn_steps(
        data.keep(data.outcome != learn.FELL), 0, how=Training(1_200, 4)
    )
    view = look(model, model.start_obs)
    rows = foresight.presses(data)[data.outcome == learn.FELL]
    for some, knows in ((net, True), (blind, False)):
        odds, _ = some.foresee(view)
        falls = np.mean([odds[a, p, k, FALL] for p, k, a, _ in rows])
        assert (falls > 0.7) if knows else (falls < 0.1)


@needs_core
def test_the_player_is_not_told_about_trap_doors(model, net):
    obs = model.start_obs
    hidden = bytes(t if t == LOST else t & ~HOLE for t in obs.tiles)
    assert hidden != obs.tiles
    odds = [
        net.foresee(look(model, some))[0] for some in (obs, replace(obs, tiles=hidden))
    ]
    assert np.array_equal(*odds)


def test_a_floor_is_foreseen_again_when_the_door_opens():
    asked = []

    class Watched(StepNet):
        def foresee(self, view: View):
            asked.append(view.exit_open)
            return super().foresee(view)

    player, rng = Planner(Watched(0)), random.Random(0)
    shut = floor("0123 1230")
    for view in (shut, replace(shut, x=1), replace(shut, exit_open=True)):
        player.choose(view, rng)
    assert asked == [False, True]


# --- The study ----------------------------------------------------------------


def test_nothing_is_played_that_was_learned_from():
    first, again = foresight.split(), foresight.split(foresight.AGAIN)
    assert sorted(sum(first.values(), [])) == list(range(256))
    assert not set(again["training"]) & set(again["test"])
    assert set(again["training"]) <= set(first["test"])


@needs_core
def test_each_kind_is_taught_as_the_plan_says(model, monkeypatch):
    data, taught = relearn.everything(model), {}
    assert (data.outcome == learn.FELL).any()

    def note(name: str):
        def teacher(data, seed, steps=None):
            taught[kind] = name, len(data), (data.outcome == learn.FELL).any(), steps

        return teacher

    monkeypatch.setattr(foresight, "learn_steps", note("steps"))
    monkeypatch.setattr(foresight, "learn_far", note("far"))
    monkeypatch.setattr(learn, "learn_rules", note("near"))
    for kind in LEARNED:
        net = foresight.teach(kind, data, 0)
        assert isinstance(net, foresight.Rule) == (kind in foresight.CHOICES)
    assert taught["steps"] == ("steps", len(data), True, foresight.STEPS)
    assert taught["steps, no falls"][0::2] == ("steps", False)
    assert taught["1 step"] == ("steps", len(data), True, 1)
    assert taught["nearby"] == ("near", len(data), True, None)
    assert taught["nearby, evenly"] == ("near", 200_000, True, None)
    assert taught["whole floor"] == ("far", 200_000, True, None)
    assert "rule B" not in taught  # it is fitted, there is no network


def test_every_kind_learns_from_the_same_play(monkeypatch):
    used = []
    monkeypatch.setattr(foresight, "teach", lambda kind, data, seed: used.append(data))
    monkeypatch.setattr(relearn, "test_play", lambda *given: ("W", []))

    class Data(tuple):
        falls = wins = 0

    monkeypatch.setattr(foresight, "experience", lambda *given: Data(given))
    done = foresight.learn_and_play(tuple(LEARNED), 100, 3, foresight.SHUFFLE, [])
    assert [row.player for row, _ in done] == list(LEARNED)
    assert set(used) == {(100, 3, foresight.SHUFFLE)}


@pytest.mark.parametrize(
    ("shades", "home", "expected"),
    [
        ("0012", {0, 1}, {0: 4, 1: 4, 2: 1}),  # from the third only on to a dead end
        ("00013", {0, 1, 2}, {0: 4, 1: 4, 2: 4, 3: 0}),
        ("00011", {0, 1, 2}, {0: 4, 1: 4, 2: 4, 3: 2}),  # back and forth
        ("23301 01132", {0}, {1: 3, 2: 3}),  # on to the right, then round and round
    ],
)
def test_what_is_behind_a_tile(shades, home, expected):
    walked, found = foresight.behind(board_of(floor(shades)), 0)
    assert set(np.flatnonzero(walked)) == home
    names = {tile: foresight.BEHIND[name] for tile, name in expected.items()}
    assert {tile: found.get(tile) for tile in names} == names


def made_up() -> Results:
    rng = np.random.default_rng(1)
    kinds = {
        foresight.kind_of(name, frames)
        for job in foresight.plan_jobs([], 1)
        if job[0] is foresight.learn_and_play
        for name in job[1]
        for frames in [job[2]]
    } | {foresight.kind_of(name) for name in ("planner", "expert")}
    rows = [
        Row(*vars(kind).values(), k, 1, 1, 1, "".join(rng.choice([*"WFT"], 12)))
        for kind in sorted(kinds, key=str)
        for k in range(3)
    ]
    dangers = relearn.DANGERS * 4
    return Results(rows, [Floor("4x4", i // 2, d) for i, d in enumerate(dangers)])


def test_kinds_with_unequal_numbers_of_networks_are_not_compared():
    whole = made_up()
    expert = foresight.kind_of("expert")
    rows = [row for kind, some in whole.rows.items() for row in some]
    fewer = [row for row in rows if row.player != "expert" or row.repeat == 0]
    line = "| `steps` against `expert` |"
    assert line in foresight.report(whole)
    text = foresight.report(Results(fewer, whole.tests))
    assert line not in text and f"| `{expert.player}` |" in text


def test_the_plan_covers_every_kind_and_every_amount():
    jobs = foresight.plan_jobs([], REPEATS)
    learned = [job for job in jobs if job[0] is foresight.learn_and_play]
    done = [(kind, job[2], job[3]) for job in learned for kind in job[1]]
    assert len(done) == len(set(done))
    assert {(kind, foresight.MOST, k) for kind in LEARNED for k in range(8)} <= {*done}
    assert {(kind, f, 0) for kind in foresight.ALWAYS for f in FRAMES} <= {*done}


def test_only_some_kinds_can_be_run():
    jobs = foresight.plan_jobs([], 2, ("rule A", "rule B"))
    done = sorted((kind, job[2], job[3]) for job in jobs for kind in job[1])
    assert done == sorted(
        (kind, frames, repeat)
        for kind in ("rule A", "rule B")
        for frames in FRAMES
        for repeat in range(2)
    )


@pytest.mark.parametrize(
    ("won", "of", "expected"),
    [(1801, 1808, "99.6%"), (9999, 10000, "99.9%"), (1808, 1808, "100.0%")],
)
def test_only_a_perfect_result_is_shown_as_100_percent(won, of, expected):
    share = foresight._share((won / of,) * 3)
    assert share.startswith(expected + " (")
    assert ("100" in share) == (won == of)


def test_the_report_and_the_chart_show_the_numbers():
    results = made_up()
    text = foresight.report(results)
    for asked in PLANNED + foresight.ADDED:
        assert f"| `{asked.first}` against `{asked.second}` | {asked.frames:,}" in text
    steps = results.cleared(foresight.kind_of("steps"))
    share = results.interval(steps)
    assert foresight._share(share) in text
    deep = results.interval(steps, where="deep")[0]
    picture = foresight.chart(results)
    assert ElementTree.fromstring(picture).tag.endswith("svg")
    assert f"deep trap doors, 16 steps of thinking: {deep:.0%}" in picture
