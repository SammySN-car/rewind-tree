from __future__ import annotations

from dataclasses import replace

import pytest

from rewind_tree import BadInput, cli, study
from rewind_tree.rust_core import library_path
from rewind_tree.search import RULES
from rewind_tree.study import (
    PAIRS,
    Comparison,
    Row,
    TooFewLayouts,
    compare,
    confirm,
    correct,
    fair_seeds,
    read_csv,
    run_one,
    summary,
    write_csv,
)

# The tests are quicker in Rust, but must also pass without it.
CORE = "rust" if library_path().is_file() else "pyboy"


def row(rule: str, seed: int, won: bool, frames: int, floor: str = "4x4") -> Row:
    return Row(
        floor, seed, rule, 1000, 1, won, won, frames, 0, 0, 0, 10, 20, "rust", 0.5
    )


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
        for line in summary(rows).splitlines()[2:]
        for cells in [[cell.strip() for cell in line.strip("|").split("|")]]
    }
    assert set(lines) == set(RULES)
    assert lines["restart"][2:5] == ["2/3", "300", "47%"]
    assert lines["undo"][2:5] == ["1/3", "over 1,000", "70%"]


def test_only_floors_that_can_be_lost_and_won_are_studied():
    chosen = set(fair_seeds(2, 8, core=CORE))
    assert max(chosen) > 18
    assert {0, 1, 7} <= chosen
    assert not {2, 16, 18} & chosen  # too many tracks lead only into holes
    assert not {3, 4, 5, 6} & chosen  # no holes, so nothing can go wrong


def test_the_published_choice_of_layouts_is_kept():
    """6x6 seed 115 is in the published study, although a trap door blocks its exit."""
    assert fair_seeds(4, 1, first=115, core=CORE) == [115]


def test_layouts_can_be_skipped_and_are_never_used_twice():
    assert fair_seeds(2, 1, first=1, core=CORE) == [1]
    # Seed 256 would be the layout of seed 0 again, so the search stops before it.
    with pytest.raises(TooFewLayouts, match="4x4 has only"):
        fair_seeds(2, 7, first=250, core=CORE)


def rows_for(costs: dict[str, list[int]], floor: str = "4x4") -> list[Row]:
    """A run of every rule on every layout. A cost of 1000 is a failure."""
    count = len(next(iter(costs.values())))
    return [
        row(rule, seed, frames < 1000, frames, floor)
        for rule in RULES
        for seed, frames in enumerate(costs.get(rule, [500] * count))
    ]


def pick(found: list[Comparison], first: str, second: str, floor: str) -> Comparison:
    (one,) = [
        c for c in found if (c.first, c.second, c.floor) == (first, second, floor)
    ]
    return one


def test_a_steady_gain_shows_although_layouts_differ_far_more():
    """This is what pairing is for: layouts range from 50 to 840 frames, and `undo`
    saves about 50 on each. Comparing the two averages would find nothing."""
    base = [50 + 10 * index for index in range(80)]
    costs = {
        "undo": base,
        "restart": [cost + 40 + 5 * (index % 5) for index, cost in enumerate(base)],
    }
    one = pick(compare(rows_for(costs)), "undo", "restart", "4x4")
    assert one.pairs == 80
    assert one.used == pytest.approx(-0.05)
    # The gaps have a standard deviation of 0.00707, so 1.96 standard errors by hand:
    reach = 1.96 * 0.00707 / 80**0.5
    assert one.used_low == pytest.approx(-0.05 - reach, abs=1e-4)
    assert one.used_high == pytest.approx(-0.05 + reach, abs=1e-4)
    assert one.clear


def test_equal_rules_are_not_called_different():
    costs = {
        "undo": [300, 500] * 30,
        "restart": [500, 300] * 30,
    }
    one = pick(compare(rows_for(costs)), "undo", "restart", "4x4")
    assert one.used == pytest.approx(0)
    assert one.used_low < 0 < one.used_high
    assert one.p > 0.5
    assert not one.clear


def test_cleared_floors_are_compared_layout_by_layout():
    costs = {
        "undo": [500] * 30 + [1000] * 10,
        "archive": [500] * 12 + [1000] * 25 + [500] * 3,
    }
    one = pick(compare(rows_for(costs)), "undo", "archive", "4x4")
    assert (one.only_first, one.only_second) == (18, 3)
    assert one.cleared == pytest.approx(15 / 40)
    # Bonett and Price by hand: 19/42 and 4/42, difference 0.3571, reach 0.1956.
    assert one.cleared_low == pytest.approx(0.3571 - 0.1956, abs=2e-3)
    assert one.cleared_high == pytest.approx(0.3571 + 0.1956, abs=2e-3)


def test_sizes_are_compared_together_and_apart():
    rows = rows_for({"undo": [100] * 12}) + rows_for({"undo": [400] * 4}, "6x4")
    found = compare(rows)
    assert len(found) == 3 * len(PAIRS)
    used = {f: pick(found, "undo", "restart", f).used for f in ("all", "4x4", "6x4")}
    assert used == pytest.approx({"all": -0.325, "4x4": -0.4, "6x4": -0.1})


def test_a_missing_run_is_an_error():
    with pytest.raises(BadInput, match="no run of none on 4x4, seed 0"):
        compare(rows_for({"undo": [100] * 5})[1:])


def test_two_runs_of_one_layout_are_never_mixed_up():
    """The later one used to take the place of the earlier one without a word."""
    rows = rows_for({"undo": [100] * 5})
    assert compare(rows)
    with pytest.raises(BadInput, match="limit of 1,000 frames and with 2,000"):
        compare(rows + [replace(one, budget=2000) for one in rows])
    with pytest.raises(BadInput, match="undo on 4x4, seed 3 is there twice"):
        compare([*rows, next(r for r in rows if (r.rule, r.seed) == ("undo", 3))])
    # Another floor size may have another limit, as in the published study.
    larger = [replace(one, floor="6x4", budget=2000) for one in rows]
    assert compare(rows + larger)


def test_the_correction_is_holms():
    one = Comparison("4x4", "a", "b", 9, 0, 0, 0, 1.0, 0, 0, 0, 0, 0)

    def clear(*values: float) -> list[bool]:
        return [c.clear for c in correct([replace(one, p=p) for p in values])]

    # The limits are 0.05/4, 0.05/3, 0.05/2 and 0.05, smallest p first.
    assert clear(0.04, 0.01, 0.016, 0.02) == [True] * 4
    # 0.02 misses 0.05/3, and that also stops 0.021, which is below 0.05/2.
    assert clear(0.02, 0.01, 0.021, 0.9) == [False, True, False, False]


def test_a_saved_study_reads_back_the_same(tmp_path):
    rows = [row("undo", 0, True, 100), row("none", 3, False, 1002)]
    write_csv(rows, tmp_path / "new" / "study.csv")
    assert read_csv(tmp_path / "new" / "study.csv") == rows


def test_a_winning_run_is_confirmed_in_pyboy_only_if_it_is_the_same():
    found = run_one(("undo", 0, 1, 6500, CORE))
    assert found.won and found.replayed
    assert confirm(found)
    assert not confirm(replace(found, frames=found.frames + 1))


def test_the_command_line_says_which_emulator_and_checks_routes(monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_study", lambda *_: rows)
    monkeypatch.setattr(cli, "write_csv", lambda *_: None)
    rows = [row("undo", 0, True, 100)]
    assert cli.main(["study", "--core", "pyboy"]) == 0
    assert "Emulator: PyBoy" in capsys.readouterr().out
    rows = [replace(rows[0], replayed=False)]
    assert cli.main(["study", "--core", "pyboy"]) == 1
    assert "did NOT replay" in capsys.readouterr().out


def test_an_unbuilt_core_is_explained(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path / "nothing"))
    monkeypatch.setattr("rewind_tree.rust_core._library", None)
    assert cli.main(["measure", "--core", "rust"]) == 2
    assert "--core pyboy" in capsys.readouterr().err
    # `compare` has no --core, so that advice would be no help there.
    path = tmp_path / "study.csv"
    write_csv(rows_for({"undo": [100] * 5}), path)
    assert cli.main(["compare", str(path), "--confirm", "3"]) == 2
    error = capsys.readouterr().err
    assert "cargo build" in error and "--core" not in error


def test_the_plan_names_only_known_rules():
    assert {rule for pair in study.PAIRS for rule in pair} == set(RULES)
