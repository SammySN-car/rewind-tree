"""Compare rewind rules on the same floors with the same number of frames."""

from __future__ import annotations

import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median

from .env import FLOOR_NAMES, LibbetEnv
from .search import RULES, replay, search


@dataclass(frozen=True)
class Row:
    floor: str
    seed: int
    rule: str
    holes: int
    won: bool
    replayed: bool
    frames: int
    moves: int
    falls: int
    rewinds: int
    best_score: int
    max_score: int
    seconds: float


def fair_seeds(floor: int, count: int) -> list[int]:
    """The first `count` seeds where falling is possible but never necessary.

    Without a hole nothing can go wrong, so "none", "restart" and "undo" would all
    play identically. On some other layouts too many tracks lead only into holes,
    and no rule that forbids falling could ever clear the floor.
    """
    found: list[int] = []
    for seed in range(256):
        env = LibbetEnv(floor, seed)
        if env.start_obs.holes and env.start_obs.clearable_without_falls:
            found.append(seed)
        env.close()
        if len(found) == count:
            return found
    raise RuntimeError(f"floor {floor} has fewer than {count} fair seeds")


def run_one(job: tuple[str, int, int, int]) -> Row:
    rule, floor, seed, budget = job
    result = search(rule, floor, seed, budget)
    return Row(
        FLOOR_NAMES[floor],
        seed,
        rule,
        result.holes,
        result.won,
        result.won and replay(result),
        result.frames,
        result.moves,
        result.falls,
        result.rewinds,
        result.best_score,
        result.max_score,
        round(result.seconds, 2),
    )


def run_study(floors: list[int], seeds: int, budget: int, workers: int) -> list[Row]:
    jobs = [
        (rule, floor, seed, budget)
        for floor in floors
        for seed in fair_seeds(floor, seeds)
        for rule in RULES
    ]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(run_one, jobs))


def write_csv(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(asdict(rows[0])))
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


def summary(rows: list[Row], budget: int) -> str:
    """Markdown table. Failed runs count as the full budget in the median, so a
    median equal to the budget means at least half the runs failed."""
    lines = [
        "| Floor | Rule | Cleared | Median frames | Median falls | Median best score |",
        "|---|---|---|---|---|---|",
    ]
    for floor in dict.fromkeys(row.floor for row in rows):
        for rule in RULES:
            group = [row for row in rows if (row.floor, row.rule) == (floor, rule)]
            frames = median(row.frames if row.won else budget for row in group)
            share = median(row.best_score / row.max_score for row in group)
            shown = f"{frames:,.0f}" if frames < budget else f"over {budget:,}"
            lines.append(
                f"| {floor} | {rule} | {sum(r.won for r in group)}/{len(group)} "
                f"| {shown} | {median(r.falls for r in group):g} | {share:.0%} |"
            )
    return "\n".join(lines)
