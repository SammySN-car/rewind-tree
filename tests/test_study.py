from __future__ import annotations

from rewind_tree.search import RULES
from rewind_tree.study import Row, fair_seeds, summary


def row(rule: str, seed: int, won: bool, frames: int) -> Row:
    return Row("4x4", seed, rule, 1, won, won, frames, 0, 0, 0, 10, 20, 0.0)


def test_failed_runs_count_as_the_whole_budget_in_the_median():
    rows = []
    for rule in RULES:
        rows += [
            row(rule, 0, True, 100),
            row(rule, 1, True, 300),
            row(rule, 2, False, 1007),  # a failed run overshoots the budget
        ]
        if rule == "undo":
            rows[-2] = row(rule, 1, False, 1003)
    lines = {
        cells[1]: cells
        for line in summary(rows, budget=1000).splitlines()[2:]
        for cells in [[cell.strip() for cell in line.strip("|").split("|")]]
    }
    assert set(lines) == set(RULES)
    assert lines["restart"][2:4] == ["2/3", "300"]
    assert lines["undo"][2:4] == ["1/3", "over 1,000"]


def test_only_floors_that_can_be_lost_and_won_are_studied():
    chosen = set(fair_seeds(2, 8))
    assert max(chosen) > 18
    assert {0, 1, 7} <= chosen
    assert not {2, 16, 18} & chosen  # too many tracks lead only into holes
    assert not {3, 4, 5, 6} & chosen  # no holes, so nothing can go wrong
