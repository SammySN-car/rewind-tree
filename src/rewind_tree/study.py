"""Compare rewind rules on the same floors with the same number of frames."""

from __future__ import annotations

import csv
import random
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, fields, replace
from math import sqrt
from pathlib import Path
from statistics import mean, median
from typing import TypeVar

import numpy as np

from . import BadInput
from .env import FLOOR_NAMES
from .search import RULES, open_env, pick_core, replay, search

# Layouts per floor size that this project's way of starting the game can give: the wait
# changes one byte of the game's random seed. The game itself takes 65,536 seeds.
LAYOUTS = 256
RESAMPLES = 20_000
Kind = TypeVar("Kind")
# The comparisons made in docs/results/rewind-study.md, chosen before it was run.
PAIRS = (
    ("undo", "restart"),
    ("undo", "archive"),
    ("undo", "archive-progress"),
    ("undo", "none"),
    ("archive-progress", "restart"),
    ("archive-progress", "archive"),
    ("undo", "undo-2"),
    ("undo", "undo-4"),
    ("undo", "undo-8"),
)


class TooFewLayouts(BadInput):
    """The game does not have as many suitable layouts as were asked for."""


@dataclass(frozen=True)
class Row:
    floor: str
    seed: int
    rule: str
    budget: int
    holes: int
    won: bool
    replayed: bool
    frames: int
    moves: int
    falls: int
    rewinds: int
    best_score: int
    max_score: int
    core: str
    seconds: float

    @property
    def used(self) -> float:
        """Share of the frame budget spent. A failed run always spent all of it."""
        return min(self.frames / self.budget, 1.0)


@dataclass(frozen=True)
class Comparison:
    """`first` minus `second` on the same layouts, with 95% intervals."""

    floor: str
    first: str
    second: str
    pairs: int
    used: float  # below zero: `first` needed fewer frames
    used_low: float
    used_high: float
    p: float
    only_first: int  # layouts that only `first` cleared
    only_second: int
    cleared: float
    cleared_low: float
    cleared_high: float
    clear: bool = False  # still a difference after correcting for all comparisons


def fair_seeds(
    floor: int, count: int, first: int = 0, core: str = "pyboy"
) -> list[int]:
    """The next `count` seeds where falling is possible but never necessary.

    Without a hole nothing can go wrong, so "none", "restart" and "undo" would all
    play identically. On some other layouts too many tracks lead only into holes,
    and no rule that forbids falling could ever clear the floor.

    Known fault: this counts tracks and does not look at the way out. 6x6 seed 115
    passes although a trap door lies in front of its exit, so nobody can clear it
    without falling. It is the only one among the 4x4, 6x4, 6x6 and 8x6 layouts. It
    stays, so that the published commands keep choosing the published layouts;
    learn_study.usable leaves it out.
    """
    found: list[int] = []
    for seed in range(first, LAYOUTS):
        if len(found) == count:
            break
        env = open_env(core, floor, seed)
        if env.start_obs.holes and env.start_obs.clearable_without_falls:
            found.append(seed)
        env.close()
    if len(found) < count:
        raise TooFewLayouts(
            f"floor {FLOOR_NAMES[floor]} has only {len(found)} usable layouts "
            f"from seed {first}, not {count}"
        )
    return found


def run_one(job: tuple[str, int, int, int, str]) -> Row:
    rule, floor, seed, budget, core = job
    result = search(rule, floor, seed, budget, core=core)
    return Row(
        FLOOR_NAMES[floor],
        seed,
        rule,
        budget,
        result.holes,
        result.won,
        result.won and replay(result),
        result.frames,
        result.moves,
        result.falls,
        result.rewinds,
        result.best_score,
        result.max_score,
        result.core,
        round(result.seconds, 2),
    )


def run_study(
    floors: list[int],
    seeds: int,
    budget: int,
    workers: int,
    first: int = 0,
    core: str = "pyboy",
) -> list[Row]:
    core = pick_core(core)
    jobs = [
        (rule, floor, seed, budget, core)
        for floor in floors
        for seed in fair_seeds(floor, seeds, first, core)
        for rule in RULES
    ]
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for row in pool.map(run_one, jobs):
            rows.append(row)
            if len(rows) % 50 == 0:
                print(f"{len(rows)}/{len(jobs)} runs", file=sys.stderr, flush=True)
    return rows


def confirm(row: Row) -> bool:
    """Repeat a winning run, then play its route in PyBoy without rewinding."""
    result = search(
        row.rule, FLOOR_NAMES.index(row.floor), row.seed, row.budget, core=row.core
    )
    same = (result.won, result.frames, result.moves) == (row.won, row.frames, row.moves)
    return same and replay(result, "pyboy")


def confirm_sample(rows: list[Row], count: int, workers: int) -> list[tuple[Row, bool]]:
    """`confirm` for a random sample of the winning runs, always the same one."""
    won = [row for row in rows if row.won]
    chosen = random.Random(0).sample(won, min(count, len(won)))
    with ProcessPoolExecutor(workers) as pool:
        return list(zip(chosen, pool.map(confirm, chosen), strict=True))


def write_csv(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(asdict(rows[0])), lineterminator="\n")
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


def read_rows(
    path: Path, kind: type[Kind], make: Callable[[dict[str, str]], Kind]
) -> list[Kind]:
    """A results file. `make` turns one line into one row, a dataclass `kind`."""
    try:
        with path.open(newline="", encoding="utf-8") as file:
            lines = csv.DictReader(file)
            missing = {one.name for one in fields(kind)} - set(lines.fieldnames or ())
            if missing:
                raise BadInput(
                    f"{path} is no results file of this command, or an older version "
                    f"wrote it. It has no column {', '.join(sorted(missing))}."
                )
            rows = []
            for line in lines:
                try:
                    if None in line.values():  # fewer values than columns
                        raise ValueError
                    rows.append(make(line))
                except (KeyError, TypeError, ValueError):
                    where = f"{path}, line {lines.line_num}"
                    raise BadInput(f"{where}: cannot read these values") from None
    except OSError as error:
        raise BadInput(f"cannot read {path}: {error.strerror}") from None
    except (UnicodeDecodeError, csv.Error):
        raise BadInput(f"{path} is not a CSV file") from None
    if not rows:
        raise BadInput(f"{path} has no runs in it")
    return rows


def read_csv(path: Path) -> list[Row]:
    kinds = {
        "int": int,
        "float": float,
        "str": str,
        "bool": {"True": True, "False": False}.__getitem__,
    }
    return read_rows(
        path,
        Row,
        lambda line: Row(
            **{one.name: kinds[one.type](line[one.name]) for one in fields(Row)}
        ),
    )


def _groups(rows: list[Row]) -> Iterator[tuple[str, list[Row]]]:
    """Each floor size, and first all of them together if there are several."""
    floors = list(dict.fromkeys(row.floor for row in rows))
    if len(floors) > 1:
        yield "all", rows
    for floor in floors:
        yield floor, [row for row in rows if row.floor == floor]


def summary(rows: list[Row]) -> str:
    """Markdown table. Failed runs count as the full budget, so a median of "over"
    the budget means at least half the runs failed."""
    lines = [
        "| Floor | Rule | Cleared | Median frames | Mean budget used "
        "| Median falls | Median best score |",
        "|---|---|---|---|---|---|---|",
    ]
    for floor in dict.fromkeys(row.floor for row in rows):
        for rule in RULES:
            group = [row for row in rows if (row.floor, row.rule) == (floor, rule)]
            if not group:
                continue
            budget = group[0].budget
            frames = median(row.used * budget for row in group)
            share = median(row.best_score / row.max_score for row in group)
            shown = f"{frames:,.0f}" if frames < budget else f"over {budget:,}"
            lines.append(
                f"| {floor} | {rule} | {sum(r.won for r in group)}/{len(group)} "
                f"| {shown} | {mean(r.used for r in group):.0%} "
                f"| {median(r.falls for r in group):g} | {share:.0%} |"
            )
    return "\n".join(lines)


def _compare(floor: str, rows: list[Row], first: str, second: str) -> Comparison:
    runs = {(row.rule, row.floor, row.seed): row for row in rows}
    layouts = list(dict.fromkeys((row.floor, row.seed) for row in rows))
    try:
        pairs = [(runs[(first, *where)], runs[(second, *where)]) for where in layouts]
    except KeyError as missing:
        # Leaving its layout out could favour one rule.
        rule, size, seed = missing.args[0]
        raise BadInput(
            f"there is no run of {rule} on {size}, seed {seed}. "
            "Every rule must have played every layout."
        ) from None
    gaps = np.array([a.used - b.used for a, b in pairs])
    sizes = np.array([where[0] for where in layouts])
    rng = np.random.default_rng(0)

    # The 95% interval: draw layouts again with replacement, keeping the number of
    # each size, and see how much the average moves.
    totals = np.zeros(RESAMPLES)
    for size in np.unique(sizes):
        own = gaps[sizes == size]
        totals += own[rng.integers(0, len(own), (RESAMPLES, len(own)))].sum(axis=1)
    low, high = np.percentile(totals / len(gaps), [2.5, 97.5])

    # The p-value: if the two rules were alike, each pair could as well have come
    # out the other way round. How often does that give a gap at least this large?
    signs = rng.choice(np.array([-1.0, 1.0]), (RESAMPLES, len(gaps)))
    as_large = np.abs(signs @ gaps) >= abs(gaps.sum()) - 1e-9
    p = (1 + int(as_large.sum())) / (1 + RESAMPLES)

    # The share cleared is all-or-nothing per layout. Bonett and Price's interval
    # for paired shares also holds up when the two rules hardly ever disagree.
    only_first = sum(a.won and not b.won for a, b in pairs)
    only_second = sum(b.won and not a.won for a, b in pairs)
    share_a, share_b = ((n + 1) / (len(pairs) + 2) for n in (only_first, only_second))
    centre = share_a - share_b
    reach = 1.96 * sqrt((share_a + share_b - centre**2) / (len(pairs) + 2))
    return Comparison(
        floor,
        first,
        second,
        len(pairs),
        float(gaps.mean()),
        float(low),
        float(high),
        p,
        only_first,
        only_second,
        (only_first - only_second) / len(pairs),
        max(-1.0, centre - reach),
        min(1.0, centre + reach),
    )


def correct(found: list[Comparison]) -> list[Comparison]:
    """Holm's correction: with it, the chance of even one false "clear" among all
    these comparisons is at most 5%."""
    done = list(found)
    for rank, index in enumerate(sorted(range(len(found)), key=lambda i: found[i].p)):
        if found[index].p > 0.05 / (len(found) - rank):
            break
        done[index] = replace(found[index], clear=True)
    return done


def check_runs(rows: list[Row]) -> None:
    """Each rule may play a layout once, and a floor size needs one frame limit.

    Otherwise one run would silently take the place of another.
    """
    budgets: dict[str, int] = {}
    seen = set()
    for row in rows:
        budget = budgets.setdefault(row.floor, row.budget)
        if budget != row.budget:
            raise BadInput(
                f"{row.floor} was played with a limit of {budget:,} frames and with "
                f"{row.budget:,}. Compare one limit at a time."
            )
        run = row.rule, row.floor, row.seed
        if run in seen:
            raise BadInput(
                f"{row.rule} on {row.floor}, seed {row.seed} is there twice. "
                "Give every run once."
            )
        seen.add(run)


def compare(rows: list[Row]) -> list[Comparison]:
    """Every planned pair, for all sizes together and then for each size. Those two
    sets answer different questions and are corrected separately."""
    check_runs(rows)
    groups = list(_groups(rows))
    found = {
        floor: [_compare(floor, group, *pair) for pair in PAIRS]
        for floor, group in groups
    }
    together = found.pop("all", [])
    apart = [one for group in found.values() for one in group]
    return correct(together) + correct(apart)


def comparison_table(found: list[Comparison]) -> str:
    lines = [
        "| Floor | Rules | Layouts | Budget used (95% interval) | p | Clear "
        "| Only first / only second cleared | Cleared (95% interval) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for one in found:
        p = "<0.0001" if one.p < 0.0001 else f"{one.p:.4f}"
        lines.append(
            f"| {one.floor} | {one.first} vs {one.second} | {one.pairs} "
            f"| {100 * one.used:+.1f} "
            f"({100 * one.used_low:+.1f} to {100 * one.used_high:+.1f}) "
            f"| {p} | {'yes' if one.clear else 'no'} "
            f"| {one.only_first} / {one.only_second} "
            f"| {100 * one.cleared:+.1f} "
            f"({100 * one.cleared_low:+.1f} to {100 * one.cleared_high:+.1f}) |"
        )
    return "\n".join(lines)
