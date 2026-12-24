"""The game is not in this repository, so tests that need it skip without it."""

from __future__ import annotations

import random
from array import array
from dataclasses import replace

import numpy as np
import pytest

from rewind_tree import big2small
from rewind_tree import big2small_study as study
from rewind_tree.big2small import (
    ACTIONS,
    CAUGHT,
    ROM,
    Big2SmallEnv,
    Key,
    Rules,
    explore,
    moves_to_go,
)
from rewind_tree.big2small_rom import ACTION_NAMES, CELLS

needs_rom = pytest.mark.skipif(
    not ROM.exists(), reason="put Big2Small v1.0.0 in roms/big2small/big2small.gb"
)

# Between them these hold every kind of terrain that does something.
WALKED = (4, 12, 23, 31, 37, 38)
MOVES_EACH = 160


# --- The model against the real game ----------------------------------------------


@pytest.fixture(scope="module")
def walks() -> list[tuple[int, list[tuple[int, Key, str]]]]:
    """Random walks in the real game: each move, and what the game did. A walk ends
    when the mouse is caught or the puzzle is solved, and a new one then begins."""
    recorded = []
    for puzzle in WALKED:
        env, rng = Big2SmallEnv(puzzle), random.Random(puzzle)
        walk: list[tuple[int, Key, str]] = []
        for _ in range(MOVES_EACH):
            action = rng.randrange(len(ACTIONS))
            step = env.step(action)
            walk.append((action, step.key, step.kind))
            if step.kind in ("caught", "solved"):
                recorded.append((puzzle, walk))
                walk = []
                env.load(env.start)
        recorded.append((puzzle, walk))
        env.close()
    return recorded


def disagreements(
    walks, taken_for: dict[int, int] | None = None
) -> list[tuple[int, int, str]]:
    """Where the model first leaves each recorded walk.

    `taken_for` makes it take some terrain for another. Then only the animals' places
    and the kind of move are compared.
    """
    compared = 3 if taken_for else 4
    wrong = []
    for puzzle, walk in walks:
        rules = Rules(puzzle)
        if taken_for:
            block = bytearray(rules.block)
            for cell in CELLS:
                block[cell] = taken_for.get(block[cell], block[cell])
            rules = Rules.from_block(block)
        state = rules.start
        for index, (action, key, kind) in enumerate(walk):
            try:
                state, expected = rules.move(state, action)
            except RuntimeError:
                expected = "broken"
            if (rules.key(state)[:compared], expected) != (key[:compared], kind):
                wrong.append((puzzle, index, ACTION_NAMES[action]))
                break
    return wrong


@needs_rom
def test_the_model_agrees_with_the_game_on_every_move(walks):
    assert sum(len(walk) for _, walk in walks) == len(WALKED) * MOVES_EACH
    assert disagreements(walks) == []
    assert {kind for _, walk in walks for _, _, kind in walk} >= {
        "blocked",
        "moved",
        "caught",
    }


@needs_rom
@pytest.mark.parametrize(
    "taken_for",
    [
        pytest.param(dict.fromkeys(kinds, instead), id=name)
        for name, kinds, instead in (
            ("arrows are floor", range(18, 22), 0),
            ("teleporters are floor", range(22, 26), 0),
            ("bushes are floor", [14], 0),
            ("traps are floor", [15], 0),
            ("west ends of pipes are floor", [16], 0),
            ("east ends of pipes are floor", [17], 0),
            ("water is floor", range(26, 53), 0),
            ("mouse holes are water", range(53, 56), 26),
            ("rocks are mouse holes", [56], 53),
        )
    ],
)
def test_the_walks_would_notice_a_missing_rule(walks, taken_for):
    assert disagreements(walks, taken_for)


@needs_rom
def test_the_moves_the_game_offers_are_the_ones_the_model_allows():
    for puzzle in (1, 26, 35):  # puzzle 1 has no mouse
        env, rules, rng = Big2SmallEnv(puzzle), Rules(puzzle), random.Random(2)
        state = rules.start
        for _ in range(25):
            allowed = [
                action
                for action in range(len(ACTIONS))
                if rules.move(state, action)[1] != "blocked"
            ]
            assert env.legal_moves() == allowed
            action = rng.choice(allowed)
            state, kind = rules.move(state, action)
            env.step(action)
            if kind == "caught":
                env.load(env.start)
                state = rules.start
        env.close()


@needs_rom
def test_a_shortest_solution_solves_the_real_puzzle():
    graph, env = explore(34), Big2SmallEnv(34)
    route = graph.route(int(np.flatnonzero(graph.solved)[0]))
    assert len(route) == graph.shortest == graph.par == graph.to_go[0] == 26
    kinds = [env.step(action).kind for action in route]
    assert kinds == ["moved"] * 25 + ["solved"]
    assert env.solved
    with pytest.raises(RuntimeError, match="solved"):
        env.step(0)
    env.load(env.start)
    assert not env.solved
    assert env.step(route[0]).kind == "moved"
    env.close()


@needs_rom
def test_a_restored_state_plays_the_same_again():
    env, rng = Big2SmallEnv(26), random.Random(5)
    for _ in range(20):
        env.step(rng.randrange(len(ACTIONS)))
    saved, key = env.save(), env.key
    route = [rng.randrange(len(ACTIONS)) for _ in range(20)]
    first = [env.step(action) for action in route]
    assert env.key != key
    env.load(saved)
    assert env.key == key
    assert [env.step(action) for action in route] == first
    env.close()


# --- Dead ends --------------------------------------------------------------------

SILENT_PUZZLE = 38
# Found by explore(): until the last of these moves the puzzle can be solved.
INTO_A_SILENT_DEAD_END = [
    3,
    1,
    2,
    0,
    2,
    0,
    3,
    0,
    2,
    0,
    10,
    1,
    2,
    1,
    3,
    9,
    10,
    1,
    3,
    1,
    2,
    0,
    3,
    8,
    8,
    11,
    9,
    8,
    11,
]


@needs_rom
def test_a_dead_end_that_the_game_does_not_announce():
    """The last move of this route loses puzzle 38. The game carries on as usual, but
    every position that can still be reached is known, and none is solved."""
    env, rules = Big2SmallEnv(SILENT_PUZZLE), Rules(SILENT_PUZZLE)
    state = rules.start
    for action in INTO_A_SILENT_DEAD_END:
        state, _ = rules.move(state, action)
        step = env.step(action)
        assert step.kind == "moved"
        assert step.key == rules.key(state)
    assert env.playable() == [0, 1, 2]
    assert env.legal_moves()
    env.close()

    reached, waiting = {state}, [state]
    while waiting:
        here = waiting.pop()
        for action in range(len(ACTIONS)):
            there, kind = rules.move(here, action)
            assert kind != "solved"
            if there not in reached:
                reached.add(there)
                waiting.append(there)
    assert 1 < len(reached) < 1_000


@needs_rom
def test_a_caught_mouse_is_a_visible_dead_end():
    graph = explore(32)
    assert graph.caught.any()
    assert not graph.alive[graph.caught].any()
    assert not graph.silent.any()
    mice = graph.states >> 16 & 0xFF
    assert ((mice == CAUGHT) == graph.caught).all()


def test_moves_to_go_counts_back_from_the_goal():
    # 0 -> 1 -> 2 (goal); 0 -> 3 <-> 4, which never gets there
    moves = np.array([[1, 3], [-1, 2], [-1, -1], [4, -1], [3, -1]])
    goal = np.array([False, False, True, False, False])
    assert moves_to_go(moves, goal).tolist() == [2, 1, 0, -1, -1]


# --- The rewind rules, on small made-up mazes ----------------------------------------


def maze(moves: list[list[int]], goal: int, caught: tuple[int, ...] = ()) -> study.Maze:
    size = len(moves)
    table = np.full((size, len(ACTIONS)), -1)
    for position, options in enumerate(moves):
        table[position, : len(options)] = options
    to_go = moves_to_go(table, np.arange(size) == goal)
    first = np.cumsum([0] + [len(options) for options in moves])
    return study.Maze(
        array("q", first.tolist()),
        array("i", [to for options in moves for to in options]),
        bytes(3 * (position == goal) for position in range(size)),
        bytes(position in caught for position in range(size)),
        array("h", to_go.tolist()),
    )


# 0 - 1 - 2 - 3 - 4 (goal). From 1, 2 and 3 a move leads to the pit, 5 <-> 6.
PIT = [[1], [0, 2, 5], [1, 3, 5], [2, 4, 5], [], [6], [5]]


def runs(a_maze: study.Maze, rule: str, budget: int = 3_000) -> list[study.Run]:
    patience = 10 if rule in study.PATIENCE else 0
    return [study.play(a_maze, rule, patience, seed, budget) for seed in range(30)]


def test_one_move_back_cannot_leave_a_silent_dead_end():
    for rule in ("none", "undo"):
        results = runs(maze(PIT, goal=4), rule)
        failed = [run for run in results if not run.solved]
        assert failed and len(failed) < len(results)
        for run in failed:
            assert run.rewinds == 0
            assert run.moves == 3_000
            assert run.dead_moves == run.moves - run.first_lost + 1


@pytest.mark.parametrize("rule", study.PATIENCE)
def test_a_patient_rule_leaves_a_silent_dead_end(rule):
    results = runs(maze(PIT, goal=4), rule)
    assert all(run.solved for run in results)
    assert any(run.rewinds for run in results)
    assert any(run.dead_moves for run in results) == (rule != "oracle-archive")


def test_the_oracle_never_stays_in_a_dead_end():
    results = runs(maze(PIT, goal=4), "oracle")
    assert all(run.solved and not run.dead_moves for run in results)
    assert any(run.rewinds for run in results)


def test_one_move_back_is_enough_when_the_mistake_is_shown():
    shown = maze(PIT, goal=4, caught=(5, 6))
    assert not all(run.solved for run in runs(shown, "none"))
    results = runs(shown, "undo")
    assert all(run.solved and not run.dead_moves for run in results)
    assert sum(run.rewinds for run in results) == sum(run.caught for run in results) > 0


def test_only_restart_loses_the_whole_route():
    """A one-way corridor of 15 moves, longer than an attempt of 10."""
    corridor = maze([[n + 1] for n in range(15)] + [[]], goal=15)
    for rule in study.PATIENCE:
        solved = [run.solved for run in runs(corridor, rule)]
        assert solved == [rule != "restart"] * 30


def test_archive_favours_rarely_visited_positions():
    """With one move per attempt, only the newest of k saved positions leads on. Drawing
    evenly would take k tries on average, so 1 + 2 + ... + 15 = 120 moves in all."""
    corridor = maze([[n + 1] for n in range(15)] + [[]], goal=15)
    moves = [
        study.play(corridor, "archive", 1, seed, 5_000).moves for seed in range(300)
    ]
    assert np.mean(moves) < 100


def test_progress_favours_positions_with_animals_on_food():
    # Two one-way branches from 0; the one that leads to the goal, 4, has food in it.
    fork = maze([[1, 5], [2], [3], [4], [], [6], [7], [8], [8]], goal=4)
    fed = replace(fork, food=bytes([0, 1, 2, 2, 3, 0, 0, 0, 0]))
    moves = {
        rule: np.mean(
            [study.play(fed, rule, 1, seed, 500).moves for seed in range(200)]
        )
        for rule in ("archive", "archive-progress")
    }
    assert moves["archive-progress"] < 0.8 * moves["archive"]


@pytest.mark.parametrize("rule", study.RULE_HELP)
@pytest.mark.parametrize("player", ["least-tried", "random"])
def test_a_winning_route_is_made_of_real_moves(rule, player):
    patience = study.PATIENCE.get(rule, 0)
    if rule in ("restart", "backtrack"):
        patience = 10
    won = 0
    for seed in range(10):
        run = study.play(maze(PIT, goal=4), rule, patience, seed, 3_000, player)
        assert run == study.play(maze(PIT, goal=4), rule, patience, seed, 3_000, player)
        if run.solved:
            won += 1
            assert (run.route[0], run.route[-1], run.closest) == (0, 4, 0)
            for here, there in zip(run.route, run.route[1:], strict=False):
                assert there in PIT[here]
    assert won


def test_the_player_tries_every_move_before_repeating_one():
    # From 0, five moves each lead to a position that leads straight back.
    star = maze([[1, 2, 3, 4, 5], [0], [0], [0], [0], [0], []], goal=6)
    for seed in range(10):
        assert study.play(star, "none", 0, seed, 10).visited == 6
    random_visits = [
        study.play(star, "none", 0, seed, 10, "random").visited for seed in range(10)
    ]
    assert min(random_visits) < 6


def test_rules_refuse_a_patience_that_makes_no_sense():
    for rule, patience in (("undo", 5), ("none", 5), ("archive", 0)):
        with pytest.raises(ValueError, match="patience"):
            study.play(maze(PIT, goal=4), rule, patience, 0, 10)
    with pytest.raises(ValueError, match="unknown rule"):
        study.play(maze(PIT, goal=4), "guess", 0, 0, 10)


# --- The study ----------------------------------------------------------------------


@needs_rom
def test_a_route_is_only_confirmed_if_the_game_agrees():
    graph = explore(34)
    path = [0]
    for action in graph.route(int(np.flatnonzero(graph.solved)[0])):
        path.append(int(graph.moves[path[-1], action]))
    assert study.confirm(graph, path)
    assert not study.confirm(graph, path[:-1])
    # A route that belongs to another puzzle must not pass as one for this one.
    assert not study.confirm(replace(graph, puzzle=8), path)


def test_every_run_is_planned_once():
    assert len(study.jobs(29, 5)) == len(study.RULE_HELP) * 5
    for puzzle in (29, *study.SENSITIVITY):
        planned = study.jobs(puzzle, 5)
        assert len(set(planned)) == len(planned)


def test_intervals():
    assert study.wilson(0, 20) == pytest.approx((0.0, 0.161), abs=0.001)
    assert study.wilson(10, 20) == pytest.approx((0.299, 0.701), abs=0.001)
    mean, low, high = study.mean_interval([0.0, 1.0] * 20)
    assert mean == 0.5
    assert 0.3 < low < 0.5 < high < 0.7


def test_results_survive_being_written_and_read(tmp_path):
    row = study.Row(
        26, "random", "archive", 3, 7, True, 9, 90, 2, 1, 4, 5, 0, 6, 8, False
    )
    path = tmp_path / "runs.csv"
    study.write_csv([study.asdict(row)], path)
    assert study.read_csv(path) == [row]


@needs_rom
def test_the_study_only_writes_to_runs_unless_told(tmp_path, monkeypatch, capsys):
    """It used to replace the published results, even with a part of the puzzles."""
    published = study.PUBLISHED_CSV.parent
    assert published not in (*study.RUNS_CSV.parents, *study.CENSUS_CSV.parents)
    before = {path: path.read_bytes() for path in published.glob("big2small*.csv")}
    monkeypatch.setattr(study, "RUNS_CSV", tmp_path / "runs.csv")
    monkeypatch.setattr(study, "CENSUS_CSV", tmp_path / "census.csv")
    few = ["--puzzles", "0", "--seeds", "1", "--workers", "1"]
    for what in ("run", "census"):
        assert study.main([what, *few]) == 0
        assert str(tmp_path) in capsys.readouterr().out
        assert (tmp_path / f"{what}{'s' * (what == 'run')}.csv").exists()
    assert study.main(["summary"]) == 0
    assert {path: path.read_bytes() for path in before} == before


def test_a_missing_or_wrong_game_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(study, "ROM", tmp_path / "big2small.gb")
    for what in ("check", "census", "run"):
        assert study.main([what]) == 2
        assert big2small.ROM_URL in capsys.readouterr().err


@needs_rom
def test_a_different_rom_is_refused(tmp_path):
    data = bytearray(ROM.read_bytes())
    data[0x4000] ^= 1
    other = tmp_path / "other.gb"
    other.write_bytes(data)
    for load in (lambda: Big2SmallEnv(rom=other), lambda: Rules(0, rom=other)):
        with pytest.raises(ValueError, match="not Big2Small"):
            load()
