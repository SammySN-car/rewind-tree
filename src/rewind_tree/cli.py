"""Command line: watch one run as a tree, or compare the rewind rules."""

from __future__ import annotations

import argparse
import time
import webbrowser
from pathlib import Path
from statistics import median

from . import BadInput, new_file, run_command, seed_number, whole, worker_count
from .env import FLOOR_NAMES
from .rust_core import NotBuilt
from .search import (
    CORES,
    RULE_HELP,
    RULES,
    need_rust,
    open_env,
    pick_core,
    replay,
    search,
)
from .study import (
    LAYOUTS,
    compare,
    comparison_table,
    confirm_sample,
    read_csv,
    run_study,
    summary,
    write_csv,
)

CORE_NAMES = {"pyboy": "PyBoy", "rust": "this project's Rust core"}


def _announce(core: str) -> str:
    """Decide which emulator to use and say so."""
    core = pick_core(core)
    print(f"Emulator: {CORE_NAMES[core]}", flush=True)
    return core


def _tree(args: argparse.Namespace) -> int:
    from .export import to_dict
    from .viewer import write_html

    floor = FLOOR_NAMES.index(args.floor)
    core = _announce(args.core)
    if args.seed >= LAYOUTS:
        print(
            f"Layout: seed {args.seed} has the layout of seed {args.seed % LAYOUTS}, "
            f"as there are only {LAYOUTS}, but other random moves"
        )
    result = search(args.rule, floor, args.seed, args.frames, True, core)
    path = args.out or Path("runs") / f"{args.rule}-{args.floor}-{args.seed}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_html(to_dict(result), path)
    outcome = "cleared the floor" if result.won else "did not clear the floor"
    print(
        f"{args.rule}: {outcome} in {result.frames:,} frames "
        f"({result.moves:,} moves, {result.falls} falls, {result.rewinds} rewinds, "
        f"best score {result.best_score}/{result.max_score})"
    )
    if result.won:
        same = replay(result)
        print("Route replayed from power-on:", "identical" if same else "MISMATCH")
        if not same:
            return 1
    print(f"Tree: {path.resolve()}")
    if args.open:
        webbrowser.open(path.resolve().as_uri())
    return 0


def _study(args: argparse.Namespace) -> int:
    floors = [FLOOR_NAMES.index(name) for name in args.floors]
    core = _announce(args.core)
    rows = run_study(
        floors, args.seeds, args.frames, args.workers, args.first_seed, core
    )
    write_csv(rows, args.out)
    print(summary(rows))
    print(f"\nEvery run: {args.out}")
    broken = [row for row in rows if row.won and not row.replayed]
    if broken:
        print(f"{len(broken)} winning routes did NOT replay; do not trust this table")
    return 1 if broken else 0


def _compare(args: argparse.Namespace) -> int:
    rows = [row for path in args.files for row in read_csv(path)]
    if args.confirm and any(row.core == "rust" for row in rows):
        need_rust("--confirm repeats runs in the emulator that made them, and so")
    found = compare(rows)
    print(summary(rows))
    print()
    print(comparison_table(found))
    if not args.confirm:
        return 0
    checked = confirm_sample(rows, args.confirm, args.workers)
    wrong = [row for row, same in checked if not same]
    print(f"\nWinning routes confirmed in PyBoy: {len(checked) - len(wrong)}", end="")
    print(f" of {len(checked)}")
    for row in wrong:
        print(f"NOT confirmed: {row.rule} on {row.floor}, seed {row.seed}")
    return 1 if wrong else 0


def _measure(args: argparse.Namespace) -> int:
    env = open_env(_announce(args.core), FLOOR_NAMES.index("4x4"), 0)
    begun = time.perf_counter()
    env._tick(10_000)
    print(f"Speed: {10_000 / (time.perf_counter() - begun):,.0f} frames/s")
    saves, loads = [], []
    for _ in range(200):
        begun = time.perf_counter()
        state = env.save()
        middle = time.perf_counter()
        env.load(state)
        saves.append(middle - begun)
        loads.append(time.perf_counter() - middle)
    env.close()
    print(f"Save: {median(saves) * 1000:.3f} ms, load: {median(loads) * 1000:.3f} ms")
    print(f"State size: {len(state):,} bytes")
    return 0


def _run(args: argparse.Namespace) -> int:
    try:
        return args.run(args)
    except NotBuilt as error:
        raise BadInput(f"{error}\nOr use --core pyboy.") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rewind-tree", description=__doc__)
    commands = parser.add_subparsers(required=True)
    core = argparse.ArgumentParser(add_help=False)
    core.add_argument(
        "--core",
        choices=CORES,
        default="auto",
        help="emulator to use; auto takes the faster Rust one if it has been built. "
        "Both give the same results",
    )

    rules = "; ".join(f"{name}: {text}" for name, text in RULE_HELP.items())
    tree = commands.add_parser(
        "tree", parents=[core], help="run one search and save its tree"
    )
    tree.add_argument("--rule", choices=RULES, default="undo", help=rules)
    tree.add_argument("--floor", choices=FLOOR_NAMES, default="4x4")
    tree.add_argument(
        "--seed",
        type=seed_number,
        default=0,
        help=f"picks the layout and the random moves. There are {LAYOUTS} layouts, 0 "
        f"to {LAYOUTS - 1}: larger numbers have the same ones again, with other moves",
    )
    tree.add_argument("--frames", type=whole(1), default=60_000, help="emulated frames")
    tree.add_argument("--out", type=new_file)
    tree.add_argument("--open", action="store_true", help="open it in the browser")
    tree.set_defaults(run=_tree)

    study = commands.add_parser(
        "study", parents=[core], help="compare every rewind rule"
    )
    study.add_argument("--floors", nargs="+", choices=FLOOR_NAMES, default=["4x4"])
    study.add_argument(
        "--seeds", type=whole(1), default=10, help="layouts per floor size"
    )
    study.add_argument(
        "--first-seed",
        type=whole(0, LAYOUTS - 1),
        default=0,
        help="skip earlier layouts",
    )
    study.add_argument("--frames", type=whole(1), default=60_000)
    study.add_argument("--workers", type=worker_count, default=4)
    study.add_argument("--out", type=new_file, default=Path("runs/study.csv"))
    study.set_defaults(run=_study)

    pairs = commands.add_parser(
        "compare", help="paired comparisons between the rules, from study files"
    )
    pairs.add_argument("files", nargs="+", type=Path)
    pairs.add_argument(
        "--confirm",
        type=whole(0),
        default=0,
        metavar="N",
        help="also repeat N random winning runs and play their routes in PyBoy",
    )
    pairs.add_argument("--workers", type=worker_count, default=4)
    pairs.set_defaults(run=_compare)

    measure = commands.add_parser(
        "measure", parents=[core], help="time the emulator on this PC"
    )
    measure.set_defaults(run=_measure)

    args = parser.parse_args(argv)
    return run_command(lambda: _run(args))


if __name__ == "__main__":
    raise SystemExit(main())
