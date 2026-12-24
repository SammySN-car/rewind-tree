"""Compare rewind rules on Big2Small, where a mistake may never be announced.

Runs are played in the checked model (`big2small.Rules`), because one run can take
millions of moves. Every run that solves its puzzle gives a route, and each route is
then played in the real game. The design was fixed first: see
docs/results/big2small-plan.md.

    python -m rewind_tree.big2small_study check
    python -m rewind_tree.big2small_study census
    python -m rewind_tree.big2small_study run
    python -m rewind_tree.big2small_study summary
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from array import array
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, fields
from functools import lru_cache
from pathlib import Path
from statistics import median

import numpy as np

from . import ROOT, BadInput, new_file, run_command, whole, worker_count
from .big2small import (
    ACTIONS,
    PUZZLES,
    ROM,
    ROM_URL,
    Big2SmallEnv,
    Graph,
    Rules,
    TooManyPositions,
    explore,
    read_rom,
)
from .study import read_rows

CACHE = ROOT / "runs" / "big2small"  # ignored by git
RUNS_CSV = CACHE / "runs.csv"
CENSUS_CSV = CACHE / "census.csv"
PUBLISHED_CSV = ROOT / "docs" / "results" / "big2small.csv"  # only ever read

SILENT = (23, 38, 35, 26, 27, 31, 39)  # some dead ends are not announced
VISIBLE = (32, 29)  # only the mousetrap's, which are
SAFE = (34, 8)  # none
BUDGET = 20  # moves allowed per reachable position
# Runs per setting: fewer on the larger puzzles, where one run takes a minute.
SEEDS = ((250_000, 40), (1_000_000, 20), (3_000_000, 10))  # positions up to, seeds
# Moves per attempt before giving up on it, chosen in the pilot.
PATIENCE = {
    "restart": 1_000,
    "backtrack": 1_000,
    "archive": 3,
    "archive-progress": 3,
    "oracle-archive": 3,
}
OTHER_PATIENCE = (3, 10, 100, 1_000)
SENSITIVITY = (38,)  # where every other patience, and the random player, are tried

# Each puts the game somewhere else when an attempt ends.
RULE_HELP = {
    "none": "never rewinds",
    "undo": "takes back one move when the mouse is caught",
    "restart": "goes back to the start",
    "backtrack": "goes back to a random earlier moment of the current route",
    "archive": "goes to a rarely visited saved position",
    "archive-progress": "the same, favouring positions with more animals on food",
    "oracle": "is told about dead ends: takes back one move on entering one",
    "oracle-archive": "archive, but is told about dead ends and never saves one",
}


# The members of every set of moves, where bit n stands for a position's nth move.
MEMBERS = tuple(
    tuple(move for move in range(len(ACTIONS)) if options >> move & 1)
    for options in range(1 << len(ACTIONS))
)


# --- One run ------------------------------------------------------------------------


@dataclass(frozen=True)
class Maze:
    """A puzzle's positions in a form that is quick to walk through."""

    first: array  # moves of position p are to[first[p]:first[p + 1]]
    to: array
    food: bytes
    caught: bytes
    to_go: array

    @classmethod
    def of(cls, graph: Graph) -> Maze:
        legal = graph.moves >= 0
        first = np.concatenate([[0], np.cumsum(legal.sum(axis=1))])
        return cls(
            array("q", first.tolist()),
            array("i", graph.moves[legal].tobytes()),
            graph.food.tobytes(),
            graph.caught.tobytes(),
            array("h", graph.to_go.tobytes()),
        )

    def __len__(self) -> int:
        return len(self.food)


@dataclass(frozen=True)
class Run:
    solved: bool
    moves: int
    rewinds: int
    caught: int  # times the mouse was caught
    dead_moves: int  # moves played from positions that were already lost
    first_lost: int  # the first such move, or 0
    closest: int  # fewest moves to the solution from anywhere it stood
    visited: int  # different positions seen
    route: list[int]  # positions from the start to the solution, if solved


def play(
    maze: Maze,
    rule: str,
    patience: int,
    seed: int,
    budget: int,
    player: str = "least-tried",
) -> Run:
    """Play legal moves until solved or `budget` moves are spent.

    Every rule has the same player. It picks at random among the moves it has tried
    least often from this position. The "random" player ignores what it has tried.

    An attempt ends when the game shows a mistake, which is only when the mouse is
    caught, or after `patience` moves. "none" never ends one, and "undo" and "oracle"
    have no patience, because one move back is no answer to a long attempt.
    """
    if rule not in RULE_HELP:
        raise ValueError(f"unknown rule {rule!r}")
    if (rule in PATIENCE) != (patience > 0):
        raise ValueError(f"wrong patience for {rule!r}")
    first, to, food = maze.first, maze.to, maze.food
    caught, to_go = maze.caught, maze.to_go
    remembers = player == "least-tried"
    chance = random.Random(seed).random
    archiving = "archive" in rule
    progress = rule == "archive-progress"
    told = rule.startswith("oracle")
    watching = rule != "none"
    came_from = array("i", [-1]) * len(maze)  # where each was first reached from
    came_from[0] = 0
    untried = array("H", [0]) * len(maze)  # moves left to try here, as bits
    seen = array("i", [0]) * len(maze) if archiving else array("i")
    saved, best = [0], food[0]
    route = [0]
    here = age = rewinds = catches = dead_moves = first_lost = 0
    closest = to_go[0]
    solved = False
    moves = 0

    while moves < budget:
        moves += 1
        age += 1
        if to_go[here] < 0:
            dead_moves += 1
            first_lost = first_lost or moves
        begin = first[here]
        options = untried[here] or (1 << (first[here + 1] - begin)) - 1
        choices = MEMBERS[options]
        pick = choices[int(chance() * len(choices))]
        if remembers:
            untried[here] = options & ~(1 << pick)  # at 0, all are open again
        there = to[begin + pick]
        if came_from[there] < 0:
            came_from[there] = here
        if food[there] == 3:
            solved = True
            here = there
            break
        catches += caught[there] and not caught[here]
        failed = watching and (caught[there] or (told and to_go[there] < 0))

        if not failed:
            here = there
            if 0 <= to_go[there] < closest:
                closest = to_go[there]
            if archiving:
                if not seen[there] and there:
                    saved.append(there)
                    best = max(best, food[there])
                seen[there] += 1
            elif rule == "backtrack":
                route.append(there)
            if age != patience:
                continue

        rewinds += 1
        age = 0
        if rule == "restart":
            here = 0
        elif rule == "backtrack":
            # A failed move was never added, so the last entry is one move back.
            earlier = len(route) if failed else len(route) - 1
            del route[max(1, int(chance() * earlier) + 1) :]
            here = route[-1]
        elif archiving:
            # Draw with chance proportional to weight, by drawing evenly and
            # accepting with probability equal to the weight (at most 1).
            while True:
                here = saved[int(chance() * len(saved))]
                weight = (seen[here] + 1) ** -0.5
                if progress:
                    weight *= 2.0 ** (food[here] - best)
                if chance() < weight:
                    break
            seen[here] += 1
        # "undo" and "oracle": the failed move was not made, so nothing changes.

    path = []
    if solved:
        while here:
            path.append(here)
            here = came_from[here]
        path.append(0)
    visited = len(maze) - came_from.count(-1)
    return Run(
        solved,
        moves,
        rewinds,
        catches,
        dead_moves,
        first_lost,
        0 if solved else closest,
        visited,
        path[::-1],
    )


def systematic(graph: Graph) -> int:
    """Moves tried if every move of every position is tried once, nearest first."""
    target = int(np.flatnonzero(graph.solved)[0])
    before = np.flatnonzero((graph.moves == target).any(axis=1))[0]
    return int((graph.moves[: before + 1] >= 0).sum())


# --- Puzzles --------------------------------------------------------------------------


def load(puzzle: int) -> Graph:
    """The puzzle's positions, worked out once and then kept in runs/."""
    path = CACHE / f"puzzle-{puzzle:02}.npz"
    names = [field.name for field in fields(Graph)]
    if not path.exists():
        graph = explore(puzzle)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as file:
            np.savez(file, **{name: getattr(graph, name) for name in names})
    with np.load(path) as kept:
        values = {name: kept[name] for name in names}
    values["puzzle"], values["par"] = int(values["puzzle"]), int(values["par"])
    return Graph(**values)


def count_positions(puzzle: int) -> int:
    return len(load(puzzle).states)


@lru_cache(maxsize=1)
def maze_for(puzzle: int) -> tuple[Graph, Maze]:
    graph = load(puzzle)
    return graph, Maze.of(graph)


def census_row(puzzle: int) -> dict[str, object]:
    try:
        graph = explore(puzzle)
    except TooManyPositions:
        return {"puzzle": puzzle, "par": Rules(puzzle).par}
    size = len(graph.states)
    return {
        "puzzle": puzzle,
        "par": graph.par,
        "shortest": graph.shortest,
        "positions": size,
        "solved_positions": int(graph.solved.sum()),
        "dead_visible": int((~graph.alive & graph.caught).sum()),
        "dead_silent": int(graph.silent.sum()),
        "dead_share": round(float((~graph.alive).mean()), 6),
        "silent_share": round(float(graph.silent.mean()), 6),
        "systematic_moves": systematic(graph),
    }


# --- The study ------------------------------------------------------------------------


Job = tuple[int, str, str, int, int]  # puzzle, player, rule, patience, seed


@dataclass(frozen=True)
class Row:
    puzzle: int
    player: str
    rule: str
    patience: int
    seed: int
    solved: bool
    moves: int
    budget: int
    rewinds: int
    caught: int
    dead_moves: int
    first_lost: int
    closest: int
    visited: int
    route_moves: int
    confirmed: bool  # the route was played in the real game and solved it


@lru_cache(maxsize=1)
def game_for(puzzle: int) -> Big2SmallEnv:
    return Big2SmallEnv(puzzle)


def confirm(graph: Graph, route: list[int]) -> bool:
    """Play a route in the real game from the start, without rewinding, checking the
    whole position after every move."""
    env = game_for(graph.puzzle)
    rules = Rules(graph.puzzle)
    env.load(env.start)
    state, kind = rules.start, ""
    for here, there in zip(route, route[1:], strict=False):
        action = int(np.flatnonzero(graph.moves[here] == there)[0])
        state, _ = rules.move(state, action)
        step = env.step(action)
        kind = step.kind
        if step.key != rules.key(state):
            return False
    return kind == "solved"


def run_one(job: Job) -> Row:
    puzzle, player, rule, patience, seed = job
    graph, maze = maze_for(puzzle)
    budget = BUDGET * len(maze)
    run = play(maze, rule, patience, seed, budget, player)
    return Row(
        puzzle,
        player,
        rule,
        patience,
        seed,
        run.solved,
        run.moves,
        budget,
        run.rewinds,
        run.caught,
        run.dead_moves,
        run.first_lost,
        run.closest,
        run.visited,
        max(0, len(run.route) - 1),
        run.solved and confirm(graph, run.route),
    )


def jobs(puzzle: int, seeds: int) -> list[Job]:
    """The main comparison, then for two puzzles the other settings."""
    settings = [
        ("least-tried", rule, patience)
        for rule in RULE_HELP
        for patience in (PATIENCE.get(rule, 0),)
    ]
    if puzzle in SENSITIVITY:
        settings += [("random", rule, PATIENCE.get(rule, 0)) for rule in RULE_HELP]
        settings += [
            ("least-tried", rule, patience)
            for rule, usual in PATIENCE.items()
            for patience in OTHER_PATIENCE
            if patience != usual
        ]
    return [(puzzle, *setting, seed) for setting in settings for seed in range(seeds)]


def check(puzzle: int, moves: int = 400) -> tuple[int, int]:
    """Play random moves, blocked ones too, in the game and the model side by side.

    Returns how many were compared and how many differed in kind or position.
    """
    env, rules, rng = Big2SmallEnv(puzzle), Rules(puzzle), random.Random(puzzle)
    state = rules.start
    wrong = int(env.key != rules.key(state))
    for _ in range(moves):
        action = rng.randrange(len(ACTIONS))
        state, kind = rules.move(state, action)
        step = env.step(action)
        differs = (step.key, step.kind) != (rules.key(state), kind)
        wrong += differs
        if differs or kind in ("caught", "solved"):
            env.load(env.start)
            state = rules.start
    env.close()
    return moves, wrong


def write_csv(rows: list[dict[str, object]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    names = list(max(rows, key=len))
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, names)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[Row]:
    return read_rows(
        path,
        Row,
        lambda line: Row(
            **{
                name: value if name in ("rule", "player") else json.loads(value.lower())
                for name, value in line.items()
            }
        ),
    )


# --- Summary --------------------------------------------------------------------------


def wilson(successes: int, count: int) -> tuple[float, float]:
    """95% interval for a share."""
    z = 1.96
    share = successes / count
    middle = share + z * z / (2 * count)
    spread = z * (share * (1 - share) / count + z * z / (4 * count * count)) ** 0.5
    scale = 1 + z * z / count
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)


def mean_interval(values: list[float]) -> tuple[float, float, float]:
    """The mean and its 95% bootstrap interval."""
    data = np.array(values)
    draws = np.random.default_rng(0).integers(0, len(data), (4_000, len(data)))
    low, high = np.percentile(data[draws].mean(axis=1), [2.5, 97.5])
    return float(data.mean()), float(low), float(high)


def summary(rows: list[Row]) -> str:
    """Tables for each puzzle. An unsolved run counts as its whole budget."""
    lines = []
    for puzzle, player in dict.fromkeys((row.puzzle, row.player) for row in rows):
        group = [row for row in rows if (row.puzzle, row.player) == (puzzle, player)]
        lines += [
            f"\n### Puzzle {puzzle}, {player} player, {group[0].budget:,} moves\n",
            "| Rule | Patience | Solved | 95% interval | Mean share of budget used "
            "| 95% interval | Moves made when already lost | Lost at some point "
            "| Median closest |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for rule, patience in dict.fromkeys((r.rule, r.patience) for r in group):
            runs = [r for r in group if (r.rule, r.patience) == (rule, patience)]
            wins = sum(r.solved for r in runs)
            low, high = wilson(wins, len(runs))
            used, less, more = mean_interval(
                [r.moves / r.budget if r.solved else 1.0 for r in runs]
            )
            lost = sum(r.dead_moves for r in runs) / sum(r.moves for r in runs)
            lines.append(
                f"| `{rule}` | {f'{patience:,}' if patience else '-'} "
                f"| {wins}/{len(runs)} | {low:.0%} to {high:.0%} "
                f"| {used:.0%} | {less:.0%} to {more:.0%} | {lost:.0%} "
                f"| {sum(r.first_lost > 0 for r in runs)}/{len(runs)} "
                f"| {median(r.closest for r in runs):g} |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.big2small_study",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("what", choices=("check", "census", "run", "summary"))
    parser.add_argument("--puzzles", type=whole(0, PUZZLES - 1), nargs="+")
    parser.add_argument("--seeds", type=whole(1), help="runs of every setting")
    parser.add_argument("--workers", type=worker_count, default=3)
    parser.add_argument(
        "--out",
        type=new_file,
        help="where run and census write (default: runs/big2small/), or the file that "
        "summary reads (default: the published runs)",
    )
    options = parser.parse_args(argv)
    return run_command(lambda: _run(options))


def _run(options: argparse.Namespace) -> None:
    if options.what == "summary":
        print(summary(read_csv(options.out or PUBLISHED_CSV)))
        return
    if not ROM.is_file():
        raise BadInput(f"Big2Small is not at {ROM}. Download it from {ROM_URL}")
    try:
        read_rom()
    except ValueError as error:
        raise BadInput(str(error)) from None
    if options.what == "check":
        with ProcessPoolExecutor(options.workers) as pool:
            results = list(pool.map(check, options.puzzles or range(PUZZLES)))
        compared, wrong = (sum(column) for column in zip(*results, strict=True))
        print(f"{compared:,} moves over {len(results)} puzzles, {wrong} differ")
        return
    if options.what == "census":
        out, puzzles = options.out or CENSUS_CSV, options.puzzles or range(PUZZLES)
        with ProcessPoolExecutor(options.workers) as pool:
            write_csv(list(pool.map(census_row, puzzles)), out)
        print(f"Every puzzle: {out}")
        return
    out = options.out or RUNS_CSV
    puzzles = options.puzzles or (*SAFE, *VISIBLE, *SILENT)
    rows: list[Row] = []
    with ProcessPoolExecutor(options.workers) as pool:
        for puzzle in puzzles:
            # Work the puzzle out once, before every worker needs it.
            size = pool.submit(count_positions, puzzle).result()
            usual = next(seeds for most, seeds in SEEDS if size <= most)
            seeds = options.seeds or usual
            rows += pool.map(run_one, jobs(puzzle, seeds))
            write_csv([asdict(row) for row in rows], out)
            print(f"puzzle {puzzle} done", flush=True)
    print(f"Every run: {out}")


if __name__ == "__main__":
    raise SystemExit(main())
