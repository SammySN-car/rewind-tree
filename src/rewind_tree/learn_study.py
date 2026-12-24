"""Does a player that learned from rewinding play new floors well without it?

    python -m rewind_tree.learn_study --quick
    python -m rewind_tree.learn_study --on test --out runs/learned-player.csv

It needs the Rust core. The whole study takes about half an hour with 3 processes and
the quick one about two minutes, with a rough result. The plan is in
docs/results/learned-player-plan.md.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from statistics import median

import numpy as np

from . import learn, new_file, run_command, worker_count
from .env import EXIT_X, FLOOR_NAMES, HOLE, LibbetEnv
from .learn import LOST, Net, Player
from .rust_core import RustLibbetEnv
from .search import need_rust
from .study import LAYOUTS, read_rows

TRAINED_ON = (2, 3, 4)  # 4x4, 6x4 and 6x6
NEVER_SEEN = 5  # 8x6
MOVES_PER_TILE = 10  # the move limit
FRAMES = 40_000  # of random play per training layout
LITTLE = 10_000
RESAMPLES = 10_000

HAND_WRITTEN: dict[str, Player] = {
    "random": learn.random_player,
    "legal": learn.legal_player,
    "greedy": learn.greedy_player,
    "careful": learn.careful_player,
    "planner": learn.planning_player,
    "expert": learn.expert_player,
}
# How each kind of network learns: rule of the search, frames, what it may use.
LEARNED = {
    "rewinds": ("undo", FRAMES, "all"),
    "restarts": ("restart", FRAMES, "all"),
    "no-mistakes": ("undo", FRAMES, "no falls"),
    "imitation": ("undo", FRAMES, "routes"),
    "rewinds-little": ("undo", LITTLE, "all"),
    "restarts-little": ("restart", LITTLE, "all"),
}
PLAYERS = (*LEARNED, *HAND_WRITTEN)
# Networks per kind, and games per layout for the other players. With little to learn
# from, networks differ much more from each other.
REPEATS = {name: 10 if name.endswith("-little") else 5 for name in PLAYERS}
PAIRS = (
    ("rewinds", "no-mistakes"),
    ("rewinds", "restarts"),
    ("rewinds", "imitation"),
    ("rewinds", "greedy"),
    ("rewinds", "careful"),
    ("rewinds", "planner"),
    ("rewinds", "expert"),
    ("rewinds-little", "restarts-little"),
)


@dataclass(frozen=True)
class Size:
    """How much of the study to do."""

    players: tuple[str, ...] = PLAYERS
    repeats: int | None = None  # None: as many as in REPEATS
    frames: int | None = None  # None: as many as in LEARNED
    steps: int = learn.Settings().steps  # of training
    floors: tuple[int, ...] = (*TRAINED_ON, NEVER_SEEN)  # to play on
    training: int | None = None  # seeds, of which not all are usable; None: all
    playing: int | None = None  # the same
    checked: int = 40  # won games to play again in PyBoy

    def lesson(self, name: str) -> tuple[str, int, str]:
        rule, frames, use = LEARNED[name]
        return rule, self.frames or frames, use

    def times(self, name: str) -> int:
        return self.repeats or REPEATS[name]


FULL = Size()
QUICK = Size(
    ("rewinds", "no-mistakes", "planner", "expert"),
    repeats=2,
    frames=15_000,
    floors=TRAINED_ON,
    playing=14,
    checked=4,
)
ROUGH = (
    "ROUGH RESULT: --quick trains 2 networks of a kind on little play and tries them "
    "on few floors.\nThe published result is in docs/results/learned-player.md."
)


@dataclass(frozen=True)
class Row:
    player: str
    repeat: int
    floor: str
    seed: int
    won: bool
    fell: bool
    moves: int
    limit: int
    score: int
    max_score: int

    @property
    def used(self) -> float:
        """Share of the move limit used. An attempt that failed counts as all of it."""
        return self.moves / self.limit if self.won else 1.0


def split() -> dict[str, list[int]]:
    """Seeds, not floors: the same seed gives related floors in different sizes."""
    seeds = list(range(LAYOUTS))
    random.Random(0).shuffle(seeds)
    return {
        "training": sorted(seeds[:100]),
        "validation": sorted(seeds[100:136]),
        "test": sorted(seeds[136:]),
    }


def usable(env: LibbetEnv) -> bool:
    """As study.fair_seeds: falling is possible but never necessary. Also, the tile
    in front of the door must not be a trap door, or nobody could leave."""
    start = env.start_obs
    way_out = start.tiles[env.gb.memory[EXIT_X]]
    return bool(start.holes and start.clearable_without_falls and not way_out & HOLE)


def _open(where: tuple[int, int]) -> RustLibbetEnv | None:
    env = RustLibbetEnv(*where)
    if usable(env):
        return env
    env.close()
    return None


def _gather(job: tuple[str, int, tuple[int, int]]) -> learn.Experience | None:
    rule, frames, where = job
    env = _open(where)
    if env is None:
        return None
    found = learn.gather(env, rule, frames, seed=where[1])
    env.close()
    return found


def _train(job: tuple[str, int, Path, Size]) -> None:
    name, repeat, folder, size = job
    rule, frames, use = size.lesson(name)
    data = learn.Experience.load(folder / f"{rule}-{frames}.npz")
    if use == "no falls":
        data = data.keep(data.outcome != learn.FELL)
    teach = learn.learn_imitation if use == "routes" else learn.learn_rules
    how = learn.Settings(steps=size.steps)
    teach(data, repeat, how).save(folder / f"{name}-{repeat}.npz")


def player(name: str, repeat: int, folder: Path) -> Player:
    if name in HAND_WRITTEN:
        return HAND_WRITTEN[name]
    net = Net.load(folder / f"{name}-{repeat}.npz")
    if name == "imitation":
        return learn.imitating_player(net)
    return learn.thinking_player(net)


def _play(
    job: tuple[tuple[int, int], Path, Size],
) -> list[tuple[Row, tuple[int, ...]]]:
    """Every player on one layout."""
    (floor, seed), folder, size = job
    env = _open((floor, seed))
    if env is None:
        return []
    tiles = sum(tile != LOST for tile in env.start_obs.tiles)
    limit = MOVES_PER_TILE * tiles
    done = []
    for name in size.players:
        if name.endswith("-little") and floor == NEVER_SEEN:
            continue  # only to save time
        for repeat in range(size.times(name)):
            game = learn.play(env, player(name, repeat, folder), limit, repeat)
            row = Row(
                name,
                repeat,
                FLOOR_NAMES[floor],
                seed,
                game.won,
                game.fell,
                game.moves,
                limit,
                game.score,
                env.start_obs.max_score,
            )
            done.append((row, game.actions))
    env.close()
    return done


def same_in_pyboy(floor: int, seed: int, actions: tuple[int, ...]) -> bool:
    """Play these presses from power-on in both emulators. Every step must agree on
    everything the wrapper reads and on the number of frames, and the last must win."""
    envs = RustLibbetEnv(floor, seed), LibbetEnv(floor, seed)
    kind, same = "", True
    for action in actions:
        one, other = (env.step(action) for env in envs)
        same = same and one == other
        kind = one.kind
    for env in envs:
        env.close()
    return same and kind == "won"


def run(on: str, workers: int, folder: Path, size: Size = FULL) -> list[Row]:
    folder.mkdir(parents=True, exist_ok=True)
    # Without this every worker would start its own team of threads.
    os.environ |= {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    begun = time.perf_counter()

    def say(text: str) -> None:
        spent = time.perf_counter() - begun
        print(f"{spent:5.0f} s  {text}", file=sys.stderr, flush=True)

    with ProcessPoolExecutor(workers) as pool:
        learners = [name for name in size.players if name in LEARNED]
        seeds = split()["training"][: size.training]
        places = [(f, s) for f in TRAINED_ON for s in seeds]
        for rule, frames in dict.fromkeys(size.lesson(k)[:2] for k in learners):
            jobs = [(rule, frames, where) for where in places]
            parts = [part for part in pool.map(_gather, jobs, chunksize=8) if part]
            data = learn.join(parts)
            data.save(folder / f"{rule}-{frames}.npz")
            say(
                f"{rule}: {len(parts)} layouts, {data.frames:,} frames, "
                f"{len(data):,} presses, {data.falls} falls, {data.wins} clears"
            )
        jobs = [
            (name, k, folder, size)
            for name in learners
            for k in range(size.times(name))
        ]
        list(pool.map(_train, jobs))
        say(f"trained {len(jobs)} networks")
        seeds = split()[on][: size.playing]
        jobs = [((f, s), folder, size) for f in size.floors for s in seeds]
        games = [game for part in pool.map(_play, jobs) for game in part]
        say(f"played {len(games)} games")
        won = [game for game in games if game[0].player == "rewinds" and game[0].won]
        chosen = random.Random(0).sample(won, min(size.checked, len(won)))
        checks = pool.map(
            same_in_pyboy,
            [FLOOR_NAMES.index(row.floor) for row, _ in chosen],
            [row.seed for row, _ in chosen],
            [actions for _, actions in chosen],
        )
        say(f"won in PyBoy too: {sum(checks)} of {len(chosen)} sampled games")
    return [row for row, _ in games]


# --- Results ------------------------------------------------------------------


def write_csv(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(asdict(rows[0])), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row) | {"won": int(row.won), "fell": int(row.fell)})


def read_csv(path: Path) -> list[Row]:
    kinds = {"int": int, "str": str, "bool": {"1": True, "0": False}.__getitem__}
    return read_rows(
        path,
        Row,
        lambda line: Row(**{f.name: kinds[f.type](line[f.name]) for f in fields(Row)}),
    )


def _table(rows: list[Row], name: str, measure: str) -> np.ndarray:
    """One line per layout and one column per repeat."""
    values = {
        (r.floor, r.seed, r.repeat): float(getattr(r, measure))
        for r in rows
        if r.player == name
    }
    repeats = sorted({repeat for _, _, repeat in values})
    # A missing game is an error: leaving its layout out could favour one player.
    return np.array(
        [[values[(*where, k)] for k in repeats] for where in _layouts(rows)]
    )


def _layouts(rows: list[Row]) -> list[tuple[str, int]]:
    return list(dict.fromkeys((row.floor, row.seed) for row in rows))


def difference(
    rows: list[Row], first: str, second: str | None, measure: str
) -> tuple[float, float, float]:
    """`first` minus `second` (or just `first`) with a 95% interval.

    The interval draws again, with replacement, both the seeds (with all their
    floors, which are related) and the trained networks.
    """
    rng = np.random.default_rng(0)
    seeds = np.array([seed for _, seed in _layouts(rows)])
    known, group = np.unique(seeds, return_inverse=True)
    times = rng.multinomial(len(known), [1 / len(known)] * len(known), RESAMPLES)
    weight = times[:, group].astype(float)
    weight /= weight.sum(axis=1, keepdims=True)
    centre, drawn = 0.0, np.zeros(RESAMPLES)
    for name, sign in ((first, 1), (second, -1)):
        if name is None:
            continue
        table = _table(rows, name, measure)
        count = table.shape[1]
        nets = rng.multinomial(count, [1 / count] * count, RESAMPLES) / count
        centre += sign * table.mean()
        drawn += sign * ((weight @ table) * nets).sum(axis=1)
    low, high = np.percentile(drawn, [2.5, 97.5])
    return float(centre), float(low), float(high)


def summary(rows: list[Row]) -> str:
    lines = [
        "| Player | Cleared (95% interval) | Games | Fell | Ran out of moves "
        "| Median moves when cleared | Limit used |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in PLAYERS:
        games = [row for row in rows if row.player == name]
        if not games:
            continue
        share, low, high = difference(rows, name, None, "won")
        won = sum(row.won for row in games)
        fell = sum(row.fell for row in games)
        moves = f"{median(r.moves for r in games if r.won):g}" if won else "-"
        lines.append(
            f"| `{name}` | {share:.1%} ({low:.0%} to {high:.0%}) "
            f"| {won}/{len(games)} | {fell / len(games):.1%} "
            f"| {1 - (won + fell) / len(games):.1%} "
            f"| {moves} | {np.mean([row.used for row in games]):.0%} |"
        )
    return "\n".join(lines)


def comparisons(rows: list[Row]) -> str:
    lines = [
        "| Players | Cleared, points (95% interval) "
        "| Limit used, points (95% interval) |",
        "|---|---|---|",
    ]
    played = {row.player for row in rows}
    for first, second in PAIRS:
        if not {first, second} <= played:
            continue
        cells = []
        for measure in ("won", "used"):
            gap = difference(rows, first, second, measure)
            cells.append("{:+.1f} ({:+.1f} to {:+.1f})".format(*(100 * g for g in gap)))
        lines.append(f"| `{first}` against `{second}` | {cells[0]} | {cells[1]} |")
    return "\n".join(lines)


def report(rows: list[Row]) -> str:
    trained = [FLOOR_NAMES[floor] for floor in TRAINED_ON]
    parts = []
    for title, floors in (
        ("Sizes it trained on", trained),
        *((floor, [floor]) for floor in trained),
        ("8x6, a size it never trained on", ["8x6"]),
    ):
        chosen = [row for row in rows if row.floor in floors]
        if not chosen:
            continue
        count = len(_layouts(chosen))
        parts.append(f"## {title}: {count} layouts\n\n{summary(chosen)}")
        if title not in trained:
            parts.append(comparisons(chosen))
    return "\n\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.learn_study",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--on", choices=("validation", "test"), default="validation")
    parser.add_argument(
        "--quick", action="store_true", help="a rough result in about two minutes"
    )
    parser.add_argument("--workers", type=worker_count, default=3)
    parser.add_argument(
        "--folder", type=Path, help="default: runs/learn, or runs/learn-quick"
    )
    parser.add_argument("--out", type=new_file, help="save every game as CSV")
    parser.add_argument("--read", type=Path, help="only report on a saved CSV")
    args = parser.parse_args(argv)
    return run_command(lambda: _run(args))


def _run(args: argparse.Namespace) -> None:
    if args.read:
        print(report(read_csv(args.read)))
        return
    need_rust("this study")
    folder = args.folder or Path("runs/learn-quick" if args.quick else "runs/learn")
    rows = run(args.on, args.workers, folder, QUICK if args.quick else FULL)
    out = args.out or folder / f"{args.on}.csv"
    write_csv(rows, out)
    if args.quick:
        print(f"{ROUGH}\n")
    print(report(rows))
    print(f"\nEvery game: {out}")


if __name__ == "__main__":
    raise SystemExit(main())
