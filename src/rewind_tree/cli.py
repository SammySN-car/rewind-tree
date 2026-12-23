"""Command line: watch one run as a tree, or compare the rewind rules."""

from __future__ import annotations

import argparse
import time
import webbrowser
from pathlib import Path
from statistics import median

from .env import FLOOR_NAMES, LibbetEnv
from .search import RULE_HELP, RULES, replay, search


def _tree(args: argparse.Namespace) -> int:
    from .export import to_dict
    from .viewer import write_html

    floor = FLOOR_NAMES.index(args.floor)
    result = search(args.rule, floor, args.seed, args.frames, pictures=True)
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
    from .study import run_study, summary, write_csv

    floors = [FLOOR_NAMES.index(name) for name in args.floors]
    rows = run_study(floors, args.seeds, args.frames, args.workers)
    write_csv(rows, args.out)
    print(summary(rows, args.frames))
    print(f"\nEvery run: {args.out}")
    broken = [row for row in rows if row.won and not row.replayed]
    if broken:
        print(f"{len(broken)} winning routes did NOT replay; do not trust this table")
    return 1 if broken else 0


def _measure(args: argparse.Namespace) -> int:
    env = LibbetEnv(FLOOR_NAMES.index("4x4"))
    begun = time.perf_counter()
    env.gb.tick(10_000, False, False)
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
    print(f"Save: {median(saves) * 1000:.1f} ms, load: {median(loads) * 1000:.1f} ms")
    print(f"State size: {len(state):,} bytes")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rewind-tree", description=__doc__)
    commands = parser.add_subparsers(required=True)

    rules = "; ".join(f"{name}: {text}" for name, text in RULE_HELP.items())
    tree = commands.add_parser("tree", help="run one search and save its tree")
    tree.add_argument("--rule", choices=RULES, default="undo", help=rules)
    tree.add_argument("--floor", choices=FLOOR_NAMES, default="4x4")
    tree.add_argument("--seed", type=int, default=0)
    tree.add_argument("--frames", type=int, default=60_000, help="emulated frames")
    tree.add_argument("--out", type=Path)
    tree.add_argument("--open", action="store_true", help="open it in the browser")
    tree.set_defaults(run=_tree)

    study = commands.add_parser("study", help="compare every rewind rule")
    study.add_argument("--floors", nargs="+", choices=FLOOR_NAMES, default=["4x4"])
    study.add_argument("--seeds", type=int, default=10)
    study.add_argument("--frames", type=int, default=60_000)
    study.add_argument("--workers", type=int, default=4)
    study.add_argument("--out", type=Path, default=Path("runs/study.csv"))
    study.set_defaults(run=_study)

    measure = commands.add_parser("measure", help="time the emulator on this PC")
    measure.set_defaults(run=_measure)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
