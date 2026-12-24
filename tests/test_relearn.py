from __future__ import annotations

import random
import xml.etree.ElementTree as ElementTree
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from rewind_tree import learn, relearn
from rewind_tree.env import CUR_FLOOR, EXIT_X, HEIGHT, HOLE, WIDTH, Obs
from rewind_tree.learn import FELL, LOST, WON, Net, Settings, look, play
from rewind_tree.relearn import (
    Floor,
    Kind,
    ModelEnv,
    Practice,
    Results,
    Row,
    Thinker,
    roam,
)
from rewind_tree.rust_core import RustLibbetEnv, library_path

pytestmark = pytest.mark.skipif(
    not library_path().is_file(),
    reason="the Rust core is not built: run `cargo build --release` in core/",
)
FLOOR, SEED = 2, 182  # a 4x4 floor with a trap door that random play can clear


@pytest.fixture(scope="module")
def real():
    env = RustLibbetEnv(FLOOR, SEED)
    yield env
    env.close()


@pytest.fixture(scope="module")
def model(real) -> ModelEnv:
    return ModelEnv(real)


@pytest.fixture(scope="module")
def net(model) -> Net:
    """Learned on one floor, which is enough to play that floor."""
    data = roam(model, "undo", 30_000, SEED).cut(30_000)
    assert data.wins and data.falls
    return learn.learn_rules(data, 0, Settings(steps=1500))


# --- The rules without the emulator -------------------------------------------


def never_leaves(view, rng):
    """Collects every arrow before it takes the last one over a trap door."""
    return learn.expert_player(replace(view, exit_open=False), rng)


@pytest.mark.parametrize("floor", relearn.SIZES)
def test_the_model_is_the_game(floor):
    """Place, tiles, score, door, kind and frames, after every press."""
    kinds = Counter()
    for seed in (2, 34, 98, 182):
        env = RustLibbetEnv(floor, seed)
        copy = ModelEnv(env)
        for player in (
            learn.random_player,
            learn.planning_player,
            learn.expert_player,
            never_leaves,
        ):
            env.load(env.start)
            copy.load(copy.start)
            rng = random.Random(seed)
            for _ in range(200):
                action = player(look(copy, copy.obs), rng)
                if rng.random() < 0.05:
                    action = rng.randrange(8)
                one, other = env.step(action), copy.step(action)
                assert one == other
                kinds[one.kind] += 1
                if one.kind in ("fell", "won"):
                    env.load(env.start)
                    copy.load(copy.start)
        env.close()
    assert min(kinds[kind] for kind in ("moved", "blocked", "fell", "won")) > 0


def test_a_roll_takes_longer_after_a_rest(real, model):
    real.load(real.start)
    model.load(model.start)
    rng = random.Random(0)
    allowed = set()
    while model.idle or not allowed & {0, 1, 2, 3}:  # just moved, and can roll on
        press = learn.expert_player(look(model, model.obs), rng)
        assert real.step(press) == model.step(press)
        allowed = {move[0] for move in _ways(model)}
    wall = next(a for a in range(8) if a not in allowed)
    roll = next(a for a in range(4) if a in allowed)
    here, copy = real.save(), model.save()
    took = {}
    for refused in (0, 16, 17, 40):
        real.load(here)
        model.load(copy)
        for _ in range(refused):
            assert real.step(wall) == model.step(wall)
        step = real.step(roll)
        assert step == model.step(roll)
        took[refused] = step.frames
    assert took == {0: 33, 16: 33, 17: 41, 40: 41}


def _ways(env):
    return learn.ways(look(env, env.obs), env.obs.x, env.obs.y)


def test_falling_with_the_last_arrow_clears_the_floor():
    """4x4 floors where one arrow can only be left while falling."""
    seen = 0
    for seed in range(256):
        env = RustLibbetEnv(2, seed)
        copy, first = ModelEnv(env), env.start_obs
        if first.possible_tracks(falling=False) == first.max_score - 1:
            rng = random.Random(0)
            for _ in range(300):
                last = copy.obs.score == first.max_score - 1
                action = never_leaves(look(copy, copy.obs), rng)
                if last:
                    state, action = copy.save(), rng.choice(_ways(copy))[0]
                    for move in _ways(copy):
                        if copy.step(move[0]).kind == "won":
                            action = move[0]
                        copy.load(state)
                    if copy.step(action).kind == "fell":
                        copy.load(state)
                        continue
                    copy.load(state)
                one, other = env.step(action), copy.step(action)
                assert one == other
                if one.kind == "won":
                    seen += first.max_score == one.obs.score
                    break
        env.close()
        if seen == 3:
            return
    raise AssertionError("no such floor was cleared")


# --- Collecting experience ----------------------------------------------------


@pytest.mark.parametrize("rule", ["undo", "restart"])
def test_random_play_is_the_play_of_the_first_study(rule, real, model):
    old = learn.gather(real, rule, 20_000, 5)
    new = roam(model, rule, 20_000, 5)
    assert (old.falls, old.wins, old.frames) == (
        new.data.falls,
        new.data.wins,
        new.data.frames,
    )
    assert old.falls > 3 and old.wins
    for name in ("before", "action", "outcome", "after"):
        assert np.array_equal(getattr(old, name), getattr(new.data, name))


def test_a_price_is_paid_for_every_return(model):
    stream = roam(model, "restart", 30_000, 5)
    ended = np.isin(stream.data.outcome, (FELL, WON))
    back = np.concatenate([[0], np.cumsum(ended)[:-1]])
    assert np.array_equal(stream.returns, back) and back[-1] > 5
    last = None
    for price in (0, 500, 5_000):
        kept = stream.cut(20_000, price)
        paid = kept.frames + price * np.isin(kept.outcome[:-1], (FELL, WON)).sum()
        assert 20_000 - price - 150 < paid <= 20_000
        assert last is None or len(kept) < last
        assert kept.falls == (kept.outcome == FELL).sum()
        last = len(kept)
        # Paying while playing is the same as cutting afterwards.
        live = roam(model, "restart", 20_000, 5, price=price).cut(20_000, price)
        assert np.array_equal(live.before, kept.before)


def test_walking_back_costs_the_way_to_the_fall(model):
    """Checked by playing the way again."""
    stream = roam(model, "undo", 20_000, 5)
    falls = np.flatnonzero(stream.data.outcome == FELL)
    begun = np.flatnonzero(stream.data.outcome[: falls[1]] == WON)
    begun = begun[-1] + 1 if len(begun) else 0
    way = [i for i in range(begun, falls[1]) if stream.data.outcome[i] == 0]
    model.load(model.start)
    model.idle = 0  # the first roll of a walk back is counted as in the stream
    frames = [model.step(int(stream.data.action[i])).frames for i in way]
    paid = stream.walked[falls[1] + 1] - stream.walked[falls[1]]
    assert abs(paid - sum(frames)) <= 8 * sum(f == 33 for f in frames) < paid
    assert len(stream.cut(20_000, walk=True)) < len(stream.cut(20_000))


def test_first_keeps_that_many_presses(model):
    stream = roam(model, "undo", 10_000, 5)
    kept = stream.first(100)
    assert len(kept) == 100 and kept.frames == stream.spent[99]
    assert np.array_equal(kept.action, stream.data.action[:100])


def test_the_thinker_plays_like_the_published_player(net, model):
    untaught = Net(5)
    for one, limit in ((net, 160), (untaught, 80)):
        for seed in range(3):
            old = play(model, learn.thinking_player(one), limit, seed)
            assert play(model, Thinker(one).choose, limit, seed) == old


def test_practice_finds_a_door_it_does_not_know(model):
    """Learned without a single way out, the tested player never leaves. Practising,
    it finds the door and can learn from that."""
    data = roam(model, "undo", 30_000, SEED).cut(30_000)
    shut = data.keep((data.outcome != WON) & (data.before[:, 67] == 0))
    ignorant = learn.learn_rules(shut, 0, Settings(steps=1500))
    assert not any(play(model, Thinker(ignorant).choose, 160, k).won for k in range(3))
    found = roam(model, "undo", 30_000, 0, Practice(ignorant)).data
    assert found.wins > 0


def test_told_how_to_leave_it_leaves_and_is_otherwise_the_same(model):
    data = roam(model, "undo", 30_000, SEED).cut(30_000)
    shut = data.keep((data.outcome != WON) & (data.before[:, 67] == 0))
    ignorant = learn.learn_rules(shut, 0, Settings(steps=1500))
    told = [play(model, relearn.Told(ignorant).choose, 160, k) for k in range(3)]
    alone = [play(model, Thinker(ignorant).choose, 160, k) for k in range(3)]
    assert all(game.won for game in told) and not any(game.won for game in alone)
    for one, other in zip(told, alone, strict=True):
        opened = len(one.actions) // 2  # the door opens later than this
        assert one.actions[:opened] == other.actions[:opened]


def test_practice_does_not_repeat_a_mistake(monkeypatch, model):
    monkeypatch.setattr(Practice, "LUCK", 0.0)
    data = roam(model, "undo", 20_000, 0, Practice(Net(5))).data
    fell = data.outcome == FELL
    where = np.column_stack([data.before[fell, 64:66], data.action[fell]])
    assert len(where) and len(np.unique(where, axis=0)) == len(where)


def test_an_unknown_rule_is_refused(model):
    with pytest.raises(ValueError, match="unknown rule"):
        roam(model, "undo-2", 100, 0)


# --- Floors -------------------------------------------------------------------


def drawn(rows: list[str]) -> ModelEnv:
    """A floor from shades. A letter is a trap door: a is shade 0, b is shade 1..."""
    tiles = bytearray([LOST] * 64)
    for y, row in enumerate(rows):
        for x, tile in enumerate(row):
            trap = tile.isalpha()
            shade = "abcd".index(tile) if trap else int(tile)
            tiles[8 * y + x] = shade | HOLE * trap
    width, height = len(rows[0]), len(rows)
    obs = Obs(width // 2, height - 1, 0, 9, False, bytes(tiles))
    memory = {WIDTH: width, HEIGHT: height, EXIT_X: 0, CUR_FLOOR: 2}
    return ModelEnv(SimpleNamespace(gb=SimpleNamespace(memory=memory), start_obs=obs))


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (["000", "000", "000"], "none"),
        (["0c0", "000", "000"], "none"),  # two shades on: nobody can enter it
        (["0b0", "000", "000"], "dead ends"),  # nothing leads on from it
        (["bb0", "000", "000"], "deep"),  # from one to the other, but not back
    ],
)
def test_danger_is_how_hard_trap_doors_are_to_see(rows, expected):
    assert relearn.danger(drawn(rows)) == expected


def test_no_seed_is_in_two_parts_of_the_split():
    parts = relearn.split()
    assert sorted(s for part in parts.values() for s in part) == list(range(256))
    assert [len(part) for part in parts.values()] == [100, 36, 120]


def test_networks_only_learn_from_training_seeds(monkeypatch, model):
    """Both studies are run on tiny amounts, with every floor on offer."""
    floors = {(size, seed): model for size in (4, 5) for seed in range(256)}
    monkeypatch.setattr(relearn, "_floors", floors)
    monkeypatch.setattr(relearn, "BUDGETS", (300, 600))
    monkeypatch.setattr(learn, "learn_rules", lambda data, seed, how=None: Net(5))
    used = []

    def watch(env, rule, frames, number, *rest):
        used.append(number)
        return roam(env, rule, frames, number, *rest)

    monkeypatch.setattr(relearn, "roam", watch)
    monkeypatch.setattr(relearn, "test_play", lambda *given: ("W", []))
    rows = [row for row, _ in relearn.size_study(5, 0, [])]
    known = set(relearn.split()["training"])
    assert len(used) == 2 * relearn.FLOORS and set(used) <= known
    backs = Counter(row.back for row in rows)
    assert backs["undo"] == backs["restart"] == backs["first floor"] == 2
    presses = {row.back: row.presses for row in rows if row.frames == 600}
    assert presses["undo, as few presses"] == presses["first floor"]
    for player in ("random", "practice"):
        used.clear()
        relearn.practice_study(player, "undo", 300, 0, [])
        assert len(used) == 200 and set(used) == known


def test_showing_one_outcome_more_often_adds_nothing_new(model):
    data = roam(model, "undo", 20_000, 5).cut(20_000)
    more = relearn.show_more(data, WON, 0.2)
    count = Counter(data.outcome.tolist())
    again = Counter(more.outcome.tolist())
    assert count[WON] and again[WON] % count[WON] == 0
    assert 0.1 < again[WON] / len(more) < 0.25
    assert all(again[k] == count[k] for k in count if k != WON)
    assert np.array_equal(
        np.unique(more.before, axis=0), np.unique(data.before, axis=0)
    )


# --- Results ------------------------------------------------------------------


def kind(back: str) -> Kind:
    return Kind("practice", "all", "random", back, 100)


def results(first: np.ndarray, second: np.ndarray, seeds: list[int]) -> Results:
    rows = [
        Row(*vars(kind(back)).values(), k, 1, 1, 1, "".join("FW"[int(w)] for w in line))
        for back, table in (("undo", first), ("restart", second))
        for k, line in enumerate(table)
    ]
    tests = [Floor("4x4", seed, "deep" if seed % 2 else "none") for seed in seeds]
    return Results(rows, tests)


def test_intervals_know_that_floors_of_one_seed_belong_together():
    rng = np.random.default_rng(0)
    first, second = rng.random((6, 200)) < 0.7, rng.random((6, 200)) < 0.5
    alone = results(first, second, list(range(200)))
    gap = alone.gap((kind("undo"), kind("restart")))
    centre, low, high = alone.interval(gap)
    assert centre == pytest.approx(first.mean() - second.mean())
    # Two layouts of variation: over the seeds and over the networks.
    usual = 1.96 * np.hypot(
        gap.mean(axis=0).std() / 200**0.5, gap.mean(axis=1).std() / 6**0.5
    )
    assert usual * 0.8 < centre - low < usual * 1.5
    assert usual * 0.8 < high - centre < usual * 1.5
    strict = alone.interval(gap, 0.99)
    assert strict[1] < low and strict[2] > high
    # The same floors twice are not more evidence.
    twice = results(np.tile(first, 2), np.tile(second, 2), [*range(200)] * 2)
    again = twice.interval(twice.gap((kind("undo"), kind("restart"))))
    assert again == pytest.approx((centre, low, high))


def test_networks_that_differ_widen_the_interval():
    same = np.tile([1, 0], (4, 50)).astype(bool)
    torn = np.repeat([1, 1, 0, 0], 100).reshape(4, 100).astype(bool)
    widths = []
    for table in (same, torn):
        some = results(table, table, list(range(100)))
        _, low, high = some.interval(some.cleared(kind("undo")))
        widths.append(high - low)
    assert widths[1] > 0.7 > 0.3 > widths[0]


def test_one_kind_of_floor_can_be_looked_at_alone():
    wins = np.tile([1, 0, 1, 0], (3, 1)).astype(bool)  # only odd seeds are lost
    some = results(wins, wins, [0, 1, 2, 3])
    table = some.cleared(kind("undo"))
    assert some.interval(table, where="deep")[0] == 0
    assert some.interval(table, where="none")[0] == 1


def test_missing_games_and_networks_are_errors():
    wins = np.ones((3, 4), bool)
    with pytest.raises(ValueError, match="game"):
        results(wins, wins, [0, 1, 2])
    row = Row(*vars(kind("undo")).values(), 1, 1, 1, 1, "W")
    with pytest.raises(ValueError, match="repeat"):
        Results([row], [Floor("4x4", 0, "none")])


@pytest.mark.parametrize(
    ("ends", "expected"),
    [
        ((0.01, 0.2), "yes"),
        ((-0.2, -0.01), "yes"),
        ((-0.04, 0.03), "practically none"),
        ((-0.04, 0.06), "not settled"),
    ],
)
def test_verdicts(ends, expected):
    assert relearn.verdict(*ends) == expected


@pytest.fixture(scope="module")
def invented() -> Results:
    """Every kind the study plans, with made-up games."""
    rng = np.random.default_rng(1)
    kinds = {k for asked in relearn.planned() for k in asked.first}
    kinds |= {
        Kind("sizes", name, "random", back, frames)
        for name in ("4x4", "6x4", "6x6", "8x6")
        for back in relearn.BACK
        for frames in relearn.BUDGETS
    }
    kinds |= {
        Kind("practice", "all", player, back, frames)
        for player in ("random", "practice")
        for back in relearn.BACK
        for frames in (relearn.LITTLE, relearn.MUCH)
    }
    rows = [
        Row(*vars(kind).values(), k, 1, 1, 1, "".join(rng.choice([*"WFT"], 12)))
        for kind in sorted(kinds, key=str)
        for k in range(3)
    ]
    dangers = relearn.DANGERS * 4
    return Results(rows, [Floor("4x4", i // 2, d) for i, d in enumerate(dangers)])


def test_the_report_has_every_planned_comparison(invented):
    text = relearn.report(invented)
    for asked in relearn.planned():
        assert f"| {asked.name} |" in text
    assert text.count("\n| ") >= len(relearn.planned()) + len(invented.rows)


def test_the_chart_is_valid_and_shows_the_numbers(invented):
    picture = relearn.chart(invented)
    root = ElementTree.fromstring(picture)
    assert root.tag.endswith("svg")
    one = Kind("practice", "all", "practice", "undo", relearn.LITTLE)
    share = invented.interval(invented.cleared(one))[0]
    assert f">{share:.0%}<" in picture


def test_saved_rows_come_back(tmp_path):
    rows = [Row("sizes", "4x4", "random", "undo", 40, 0, 5, 1, 0, "WFT")]
    tests = [Floor("4x4", 7, "dead ends")]
    path = tmp_path / "some.csv"
    relearn.write_csv(rows, path)
    relearn.write_csv(tests, relearn.floors_file(path))
    assert relearn.read_csv(Row, path) == rows
    assert relearn.read_csv(Floor, relearn.floors_file(path)) == tests


def test_the_command_reads_saved_results(tmp_path, invented, capsys):
    path = tmp_path / "some.csv"
    relearn.write_csv([row for rows in invented.rows.values() for row in rows], path)
    assert relearn.main(["--read", str(path)]) == 2  # the file of floors is missing
    relearn.write_csv(invented.tests, relearn.floors_file(path))
    picture = tmp_path / "chart.svg"
    assert relearn.main(["--read", str(path), "--chart", str(picture)]) == 0
    assert "Planned comparisons" in capsys.readouterr().out
    assert picture.read_text(encoding="utf-8") == relearn.chart(invented)
