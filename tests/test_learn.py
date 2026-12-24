from __future__ import annotations

import random
from dataclasses import replace

import numpy as np
import pytest
from libbet_rules import Floor

from rewind_tree import learn, learn_study
from rewind_tree.env import HOLE
from rewind_tree.learn import (
    BLOCKED,
    FELL,
    WON,
    Net,
    Settings,
    View,
    features,
    gather,
    look,
    pack,
    play,
)
from rewind_tree.rust_core import RustLibbetEnv, library_path
from rewind_tree.search import search

pytestmark = pytest.mark.skipif(
    not library_path().is_file(),
    reason="the Rust core is not built: run `cargo build --release` in core/",
)
FLOOR, SEED = 2, 182  # a 4x4 floor with a trap door that random play can clear


@pytest.fixture(scope="module")
def env():
    env = RustLibbetEnv(FLOOR, SEED)
    yield env
    env.close()


@pytest.fixture(scope="module")
def data(env):
    return {rule: gather(env, rule, 30_000, SEED) for rule in ("undo", "restart")}


# --- What the player sees -----------------------------------------------------


def test_trap_doors_look_like_other_tiles_on_the_screen():
    """The reason they are hidden from the player: with the flag removed before the
    floor is drawn, the picture is the same."""
    env = RustLibbetEnv(FLOOR, SEED, render=True)
    env._tick(1)
    drawn = env.machine.picture()
    doors = [i for i, tile in enumerate(env.start_obs.tiles) if tile in range(4, 8)]
    assert doors
    size = 16
    left, top = (160 - 4 * size) // 2, 38
    cells = {
        index: drawn[
            top + index // 8 * size : top + (index // 8 + 1) * size,
            left + index % 8 * size : left + (index % 8 + 1) * size,
        ][2:14, 2:14].tobytes()
        for index, tile in enumerate(env.start_obs.tiles)
        if tile != learn.LOST and index != 8 * 3 + 2  # Libbet stands there
    }
    env.close()
    tiles = env.start_obs.tiles
    for door in doors:
        same = [i for i in cells if i != door and tiles[i] == tiles[door] & 3]
        other = [i for i in cells if tiles[i] & 3 != tiles[door] & 3]
        assert same and all(cells[i] == cells[door] for i in same)
        assert all(cells[i] != cells[door] for i in other)


def test_the_player_is_not_shown_trap_doors(env):
    obs = env.start_obs
    without = replace(
        obs, tiles=bytes(t if t == 0xFF else t & ~HOLE & 0xFF for t in obs.tiles)
    )
    assert obs != without
    assert look(env, obs) == look(env, without)


def given(view: View, action: int, mirrored: bool = False) -> np.ndarray:
    return features(
        pack([view]),
        np.array([view.x]),
        np.array([view.y]),
        np.array([action]),
        mirrored,
    )[0]


def cells(one: np.ndarray) -> np.ndarray:
    """What is at each seen place, as rows from far ahead to behind."""
    side = 2 * learn.REACH + 1
    return one[:-2].reshape(side, side, learn.KINDS).argmax(axis=2)


@pytest.fixture
def square() -> View:
    """8x8 random shades, Libbet at 4, 3, an arrow to the right under her."""
    tiles = np.random.default_rng(0).integers(0, 4, (8, 8)).astype(np.uint8)
    tiles[3, 4] |= 0x10
    return View(tiles.tobytes(), 4, 3, 8, 8, 0, False, 0, 9)


RIGHT, LEFT, UP, DOWN = range(4)


def without_door(one: np.ndarray) -> np.ndarray:
    seen = cells(one)
    return np.where(seen > learn.OUTSIDE, learn.OUTSIDE, seen)


def test_features_turn_with_the_floor(square):
    """Turning the floor and the move by 90 degrees changes nothing."""
    tiles = np.frombuffer(square.tiles, np.uint8).reshape(8, 8)
    turned = np.rot90(tiles, -1).copy()  # clockwise: (x, y) goes to (7 - y, x)
    turned[4, 4] = turned[4, 4] & 3 | 0x80  # the arrow now points down
    other = replace(square, tiles=turned.tobytes(), x=7 - 3, y=4)
    for before, after in ((RIGHT, DOWN), (DOWN, LEFT), (LEFT, UP), (UP, RIGHT)):
        for jump in (0, 4):
            one, two = given(square, before + jump), given(other, after + jump)
            assert np.array_equal(without_door(one), without_door(two))
            assert np.array_equal(one[-2:], two[-2:])
            assert one[-2:].tolist() == [jump / 4, before == RIGHT]


def test_a_mirrored_view_is_the_view_of_the_mirrored_floor(square):
    tiles = np.frombuffer(square.tiles, np.uint8).reshape(8, 8) & 3
    square = replace(square, tiles=tiles.tobytes())
    other = replace(square, tiles=tiles[:, ::-1].tobytes(), x=7 - 4)
    for before, after in ((RIGHT, LEFT), (UP, UP), (DOWN + 4, DOWN + 4)):
        one, two = given(square, before, mirrored=True), given(other, after)
        assert np.array_equal(without_door(one), without_door(two))
    assert not np.array_equal(cells(given(square, UP)), cells(given(other, UP)))


def test_only_differences_between_shades_are_seen(square):
    tiles = np.frombuffer(square.tiles, np.uint8)
    shifted = replace(square, tiles=(tiles & 0xF0 | (tiles + 1) & 3).tobytes())
    assert np.array_equal(given(square, UP), given(shifted, UP))


def test_the_place_a_move_leads_to_is_in_the_middle(square):
    tiles = np.frombuffer(square.tiles, np.uint8).reshape(8, 8).astype(int)
    middle = learn.REACH
    seen = cells(given(square, RIGHT + 4))
    assert seen[middle, middle] == (tiles[3, 6] - tiles[3, 4]) % 4
    assert seen[middle + 2, middle] == 0  # Libbet's own tile, two behind
    assert seen[middle, middle + 1] == (tiles[4, 6] - tiles[3, 4]) % 4  # right hand
    assert seen[middle - 2, middle] == learn.OUTSIDE


def test_the_door_is_seen_shut_or_open(square):
    view = replace(square, x=3, y=0, exit_x=3)
    middle = learn.REACH
    assert cells(given(view, UP))[middle, middle] == learn.SHUT
    view = replace(view, exit_open=True)
    assert cells(given(view, UP))[middle, middle] == learn.OPEN


# --- Experience ---------------------------------------------------------------


@pytest.mark.parametrize("rule", ["undo", "restart"])
def test_experience_is_the_same_play_as_the_search(rule, data):
    result = search(rule, FLOOR, SEED, 30_000, core="rust")
    kinds = [learn.OUTCOMES[node.kind] for node in result.nodes[1:]]
    pressed = [press for node in result.nodes for press in node.inputs]
    got = data[rule]
    assert len(kinds) > 50 and FELL in kinds
    assert got.outcome[got.outcome != BLOCKED][: len(kinds)].tolist() == kinds
    assert got.action[: len(pressed)].tolist() == pressed


def test_a_fall_goes_back_one_move_or_to_the_start(data, env):
    start = pack([look(env, env.start_obs)])[0]
    for rule, got in data.items():
        for index in np.flatnonzero(got.outcome[:-1] == FELL):
            back = got.before[index] if rule == "undo" else start
            assert np.array_equal(got.before[index + 1], back)


@pytest.mark.parametrize("rule", ["undo", "restart"])
def test_routes_lead_from_the_start_to_the_door(rule, data):
    env = RustLibbetEnv(FLOOR, SEED)
    got = data[rule]
    assert got.wins > 0
    assert FELL in got.outcome[: np.flatnonzero(got.outcome == WON)[-1]]
    last = -1
    for end in np.flatnonzero(got.outcome == WON):
        moves = [i for i in np.flatnonzero(got.routes) if last < i <= end]
        env.load(env.start)
        kinds = [env.step(int(got.action[i])).kind for i in moves]
        assert kinds == ["moved"] * (len(moves) - 1) + ["won"]
        last = end
    env.close()


# --- Learning -----------------------------------------------------------------


def test_gradients_match_small_changes(data):
    net = Net(3)
    net.weights = [weight.astype(float) for weight in net.weights]
    rows = learn.all_presses(data["undo"].before[:4])
    wanted = np.random.default_rng(0).normal(size=(32, 3))

    def loss() -> float:
        return float(((net.forward(rows)[-1] - wanted) ** 2).sum() / 2)

    layers = net.forward(rows)
    found = net.gradients(layers, layers[-1] - wanted)
    for weight, slope in zip(net.weights, found, strict=True):
        where = np.unravel_index(np.abs(slope).argmax(), weight.shape)
        weight[where] += 1e-5
        high = loss()
        weight[where] -= 2e-5
        low = loss()
        weight[where] += 1e-5
        assert slope[where] == pytest.approx((high - low) / 2e-5, rel=1e-4)


def test_results_are_what_happened(data):
    got = data["undo"]
    came = learn.results(got)
    scored = got.after[:, 68] - got.before[:, 68]
    assert (scored[came == learn.ARROW] == 1).all()
    assert (scored[came == learn.PLAIN] == 0).all()
    for result, outcome in ((learn.REFUSED, BLOCKED), (learn.FALL, FELL)):
        assert np.array_equal(came == result, got.outcome == outcome)
    assert np.array_equal(came == learn.LEFT, got.outcome == WON)
    assert set(came) == set(range(5))


@pytest.fixture(scope="module")
def rules(data) -> Net:
    """What one floor teaches is enough to play that floor."""
    return learn.learn_rules(data["undo"], 0, Settings(steps=1500))


def test_the_learned_rules_agree_with_the_real_ones(env, rules):
    right = total = 0
    for view, real in walk(env, 60):
        odds, lands = learn.foresee(rules, view)
        here = 8 * view.y + view.x
        for action in range(8):
            arrow = view.tiles[here] >> (4 + action % 4) & 1
            copy = replace(real, tiles=bytearray(real.tiles))
            before, kind = copy.score, copy.play(action)
            expected = {"blocked": learn.REFUSED, "fell": learn.FALL}.get(
                kind, learn.ARROW if copy.score > before else learn.PLAIN
            )
            if kind == "moved":
                assert lands[here, action] == 8 * copy.y + copy.x
            total += 1
            right += odds[arrow, here, action].argmax() == expected
    assert right / total > 0.97


def test_the_learned_player_clears_the_floor_it_learned(env, rules):
    games = [play(env, learn.thinking_player(rules), 160, seed) for seed in range(5)]
    assert all(game.won for game in games)
    untaught = learn.thinking_player(Net(5))
    assert not any(play(env, untaught, 160, seed).won for seed in range(5))


def test_with_perfect_foresight_it_plays_like_the_expert(monkeypatch):
    """Checks the lookahead alone: here the rules are given, not learned."""
    env = None

    def know(net, view: View) -> tuple[np.ndarray, np.ndarray]:
        odds = np.zeros((2, 64, 8, 5))
        odds[..., learn.REFUSED] = 1
        lands = np.zeros((64, 8), int)
        for x, y, action in np.ndindex(view.width, view.height, 8):
            for arrow in (0, 1):
                floor = Floor.read(env)
                floor.x, floor.y, floor.exit_open = x, y, view.exit_open
                here = 8 * y + x
                floor.tiles[here] = floor.tiles[here] & 15 | arrow * 0xF0
                before, kind = floor.score, floor.play(action)
                result = {
                    "blocked": learn.REFUSED,
                    "fell": learn.FALL,
                    "won": learn.LEFT,
                    "moved": learn.PLAIN + (floor.score > before),
                }[kind]
                odds[arrow, here, action] = np.eye(5)[result]
                if kind == "moved":
                    lands[here, action] = 8 * floor.y + floor.x
        return odds, lands

    monkeypatch.setattr(learn, "foresee", know)
    for floor, seed in ((2, 0), (3, 2), (4, 2), (4, 60)):
        env = RustLibbetEnv(floor, seed)
        expert = play(env, learn.expert_player, 360, 0)
        assert expert.won
        game = play(env, learn.thinking_player(Net(5)), 360, 0)
        assert game.won and game.moves < 1.5 * expert.moves
        env.close()


def test_it_takes_a_longer_way_to_avoid_a_risk(monkeypatch, square):
    """Rolling right leaves an arrow but may be a fall. One tile down, an arrow is
    certain."""
    odds = np.zeros((2, 64, 8, 5))
    odds[..., learn.REFUSED] = 1
    lands = np.zeros((64, 8), int)
    here, below = 8 * square.y + square.x, 8 * square.y + square.x + 8
    odds[:, here, RIGHT] = np.eye(5)[learn.ARROW] * 0.88
    odds[:, here, RIGHT, learn.FALL] = 0.12
    odds[:, here, DOWN] = np.eye(5)[learn.PLAIN]
    odds[:, below, DOWN] = np.eye(5)[learn.ARROW]
    lands[here, DOWN] = below
    monkeypatch.setattr(learn, "foresee", lambda net, view: (odds, lands))
    choose = learn.thinking_player(Net(5))
    assert {choose(square, random.Random(k)) for k in range(5)} == {DOWN}
    odds[:, here, RIGHT] = np.eye(5)[learn.ARROW]
    choose = learn.thinking_player(Net(5))
    assert {choose(square, random.Random(k)) for k in range(5)} == {RIGHT}


def test_without_mistakes_it_does_not_know_trap_doors(env, data):
    got = data["undo"]
    kept = got.keep(got.outcome != FELL)
    assert FELL in got.outcome and FELL not in kept.outcome
    net = learn.learn_rules(kept, 0, Settings(steps=1500))
    odds, _ = learn.foresee(net, look(env, env.start_obs))
    assert odds[..., learn.FALL].max() < 0.05


def test_imitation_only_uses_winning_routes(data):
    got, how = data["undo"], Settings(steps=300, batch=64)
    net = learn.learn_imitation(got, 0, how)
    spoiled = got.keep(np.arange(len(got)))
    spoiled.action = np.where(got.routes, got.action, 0)
    again = learn.learn_imitation(spoiled, 0, how)
    assert all(map(np.array_equal, net.weights, again.weights))
    rows = got.before[got.routes]
    odds = learn.softmax(net.forward(learn.all_presses(rows))[-1].reshape(-1, 8))
    right = odds[np.arange(len(odds)), got.action[got.routes]]
    assert right.mean() > 0.25  # random presses would give 1/8


def test_saved_files_come_back(tmp_path, data, rules):
    rows = learn.all_presses(data["undo"].before[:5])
    rules.save(tmp_path / "net.npz")
    again = Net.load(tmp_path / "net.npz")
    assert np.allclose(rules.forward(rows)[-1], again.forward(rows)[-1], atol=0.05)
    data["undo"].save(tmp_path / "data.npz")
    stored = learn.Experience.load(tmp_path / "data.npz")
    assert np.array_equal(stored.before, data["undo"].before)
    assert int(stored.falls) == data["undo"].falls


# --- Players ------------------------------------------------------------------


def walk(env, presses: int):
    """Random play, with the independent rules at every point of it."""
    rng = random.Random(5)
    env.load(env.start)
    for _ in range(presses):
        yield look(env, env.observe()), Floor.read(env)
        if env.step(rng.randrange(8)).kind in ("fell", "won"):
            env.load(env.start)


def test_the_hand_written_players_know_the_rules(env):
    seen = 0
    for view, rules in walk(env, 150):
        known = {}
        for action, x, y, scores in learn.ways(view, view.x, view.y):
            known[action] = (x, y)
            copy = replace(rules, tiles=bytearray(rules.tiles))
            before = copy.score
            copy.play(action)
            assert scores == (copy.score > before)
            seen += scores
        assert known == {a: to for a in range(8) if (to := rules.destination(a))}
    assert seen > 20


@pytest.mark.parametrize("floor", [2, 3, 4, 5])
def test_trap_doors_are_the_tiles_with_no_way_there_and_back(floor):
    for seed in range(floor, 40, 8):
        env = RustLibbetEnv(floor, seed)
        view = look(env, env.start_obs)
        out = {
            (x, y): [move[1:3] for move in learn.ways(view, x, y)]
            for x in range(view.width)
            for y in range(view.height)
        }
        into = {place: [p for p in out if place in out[p]] for place in out}
        here = (view.x, view.y)
        both_ways = learn._spread(out, here) & learn._spread(into, here)
        tiles = env.start_obs.tiles
        doors = {(x, y) for x, y in out if tiles[8 * y + x] & HOLE}
        assert doors == set(out) - both_ways
        env.close()


def test_the_expert_clears_floors_and_the_random_player_does_not():
    for floor, seed in ((2, 0), (3, 2), (4, 2)):
        env = RustLibbetEnv(floor, seed)
        assert play(env, learn.expert_player, 200, 0).won
        assert not play(env, learn.random_player, 200, 0).won
        env.close()


def test_a_game_stops_at_the_limit_and_counts_refused_presses(env):
    against_the_wall = play(env, lambda view, rng: 3, 7, 0)
    assert (against_the_wall.moves, against_the_wall.won) == (7, False)
    assert against_the_wall.score == 0


# --- The study -----------------------------------------------------------------


def test_no_seed_is_in_two_parts_of_the_split():
    parts = learn_study.split()
    everything = [seed for seeds in parts.values() for seed in seeds]
    assert sorted(everything) == list(range(256))
    assert {name: len(seeds) for name, seeds in parts.items()} == {
        "training": 100,
        "validation": 36,
        "test": 120,
    }


@pytest.mark.parametrize(
    ("floor", "seed", "expected"), [(2, 182, True), (2, 40, False), (4, 115, False)]
)
def test_floors_that_cannot_be_cleared_are_left_out(floor, seed, expected):
    """4x4 seed 40 has no trap door. On 6x6 seed 115 one lies before the exit."""
    env = RustLibbetEnv(floor, seed)
    assert learn_study.usable(env) == expected
    env.close()


def test_falls_are_left_out_of_the_no_mistakes_lessons_only(
    monkeypatch, tmp_path, data
):
    """The study says that the falls taught the network where trap doors are."""
    lessons = []

    def teach(lesson, *_):
        lessons.append(lesson)
        return Net(5)

    monkeypatch.setattr(learn, "learn_rules", teach)
    for rule, got in data.items():
        got.save(tmp_path / f"{rule}-{learn_study.FRAMES}.npz")
    for name in ("no-mistakes", "rewinds", "restarts"):
        learn_study._train((name, 0, tmp_path, learn_study.FULL))
    without, undo, restart = (lesson.outcome for lesson in lessons)
    assert FELL in undo and FELL in restart
    assert without.tolist() == undo[undo != FELL].tolist()


def test_a_small_study_runs_from_start_to_end(tmp_path):
    size = learn_study.Size(
        ("rewinds", "no-mistakes", "planner"),
        repeats=2,
        frames=2_000,
        steps=30,
        floors=(2,),
        training=2,
        playing=6,
        checked=1,
    )
    rows = learn_study.run("validation", 2, tmp_path, size)
    assert {row.player for row in rows} == set(size.players)
    assert {row.repeat for row in rows} == {0, 1}
    assert {row.seed for row in rows} <= set(learn_study.split()["validation"][:6])
    report = learn_study.report(rows)
    assert "`rewinds` against `planner`" in report and "expert" not in report


def test_the_quick_study_says_that_it_is_rough(monkeypatch, tmp_path, capsys):
    asked = []

    def run(on, workers, folder, size):
        asked.append((folder.name, size))
        wins = np.ones((2, 5))
        return rows("rewinds", wins) + rows("planner", wins)

    monkeypatch.setattr(learn_study, "run", run)
    out = ["--out", str(tmp_path / "games.csv")]
    assert learn_study.main(["--quick", *out]) == 0
    assert "ROUGH" in capsys.readouterr().out
    assert learn_study.main(out) == 0
    assert "ROUGH" not in capsys.readouterr().out
    # The two keep their networks apart.
    assert asked == [("learn-quick", learn_study.QUICK), ("learn", learn_study.FULL)]


def test_only_a_real_win_is_confirmed_in_pyboy(env):
    game = play(env, learn.expert_player, 200, 0)
    assert game.won
    assert learn_study.same_in_pyboy(FLOOR, SEED, game.actions)
    assert not learn_study.same_in_pyboy(FLOOR, SEED, game.actions[:-1])


def rows(player: str, wins) -> list[learn_study.Row]:
    return [
        learn_study.Row(player, k, "4x4", seed, bool(won), not won, 80, 160, 9, 9)
        for seed, line in enumerate(wins)
        for k, won in enumerate(line)
    ]


def test_differences_and_their_intervals():
    wins = np.random.default_rng(0).random((100, 5)) < 0.5
    both = rows("rewinds", wins) + rows("greedy", ~wins)
    centre, low, high = learn_study.difference(both, "rewinds", "greedy", "won")
    assert centre == pytest.approx(2 * wins.mean() - 1)
    assert low < centre < high
    # 100 layouts with 5 games each: the usual formula for independent layouts.
    usual = 2 * 1.96 * wins.mean(axis=1).std() / 10
    assert usual * 0.9 < centre - low < usual * 2
    # A win in half the moves uses half the limit, and a loss uses all of it.
    used = learn_study.difference(both, "rewinds", None, "used")[0]
    assert used == pytest.approx(1 - wins.mean() / 2)


def test_a_missing_game_is_an_error():
    both = rows("rewinds", np.ones((4, 5))) + rows("greedy", np.ones((4, 5)))
    with pytest.raises(KeyError):
        learn_study.difference(both[:-1], "rewinds", "greedy", "won")


def test_saved_games_come_back(tmp_path):
    some = rows("rewinds", [[1, 0, 1, 0, 0]])
    learn_study.write_csv(some, tmp_path / "games.csv")
    assert learn_study.read_csv(tmp_path / "games.csv") == some
