"""Rewind rules, all playing uniformly random moves so only rewinding differs."""

from __future__ import annotations

import os
import random
import time
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import BadInput
from .env import ACTIONS, LibbetEnv, Obs
from .rust_core import NotBuilt, RustLibbetEnv, _load_library, library_path

CORES = ("auto", "pyboy", "rust")
UNDO = {"undo": 1, "undo-2": 2, "undo-4": 4, "undo-8": 8}  # moves taken back
RULES = ("none", "restart", *UNDO, "archive", "archive-progress")
RULE_HELP = {
    "none": "normal play: falling returns you to the entrance, score kept",
    "restart": "no falls allowed: a fall restarts the floor",
    "undo": "no falls allowed: a fall rewinds one move",
    "undo-2": "no falls allowed: a fall rewinds two moves",
    "undo-4": "no falls allowed: a fall rewinds four moves",
    "undo-8": "no falls allowed: a fall rewinds eight moves",
    "archive": "no falls allowed: rewind to a rarely tried saved state "
    "(same tile and score count as the same situation)",
    "archive-progress": "no falls allowed: rewind to a rarely tried saved state, "
    "strongly favouring those with the best scores",
}
EXPLORE_MOVES = 100  # moves tried after each archive rewind
KEPT = 8  # rewinds in a row for which the undo rules keep states ready


@dataclass
class Node:
    parent: int
    inputs: tuple[int, ...]  # every press since the parent, blocked ones included
    x: int
    y: int
    score: int
    kind: str
    depth: int
    route_frames: int  # frames from the start of the floor along this branch
    spent: int  # total emulated frames when this node was reached


@dataclass
class Result:
    rule: str
    floor: int
    seed: int
    won: bool
    frames: int
    moves: int
    falls: int
    rewinds: int
    best_score: int
    max_score: int
    holes: int
    seconds: float
    core: str  # the emulator that ran it, "pyboy" or "rust"
    final_hash: str
    nodes: list[Node] = field(repr=False)
    pictures: list[bytes] = field(repr=False)

    def path(self, node: int) -> list[int]:
        return path_to(self.nodes, node)

    def inputs(self, node: int) -> list[int]:
        return [press for step in self.path(node) for press in self.nodes[step].inputs]


def path_to(nodes: list[Node], node: int) -> list[int]:
    """The nodes from the start of the floor, which is left out, to `node`."""
    steps = []
    while node:
        steps.append(node)
        node = nodes[node].parent
    return steps[::-1]


@dataclass
class Entry:
    node: int
    state: bytes
    route_frames: int
    score: int
    seen: int = 0


def pick_core(core: str = "auto") -> str:
    """The emulator to use: "auto" means Rust if it has been built, else PyBoy.

    A library that REWIND_GB_LIB names has to work: PyBoy does not quietly replace it.
    """
    if core not in CORES:
        raise ValueError(f"unknown core {core!r}; choose from {', '.join(CORES)}")
    if core == "auto":
        if not os.environ.get("REWIND_GB_LIB") and not library_path().is_file():
            return "pyboy"
        _load_library()
        return "rust"
    return core


def need_rust(what: str) -> None:
    try:
        _load_library()
    except NotBuilt as error:
        raise BadInput(f"{what} needs this project's Rust core. {error}") from None


def open_env(core: str, floor: int, seed: int, **options: bool) -> LibbetEnv:
    if seed < 0:
        raise BadInput(f"a seed cannot be below 0, as {seed} is")
    kind = RustLibbetEnv if pick_core(core) == "rust" else LibbetEnv
    return kind(floor, seed, **options)


def play_again(
    env: LibbetEnv, nodes: list[Node], node: int, keep: int
) -> Iterator[tuple[int, bytes]]:
    """The last `keep` states on the way to `node`, made by playing there again.

    The game is exact, so they are the same bytes as when it was first played.
    """
    path = path_to(nodes, node)
    env.load(env.start)
    yield 0, env.start
    for index, step in enumerate(path):
        for action in nodes[step].inputs:
            env.step(action)
        if index >= len(path) - keep:
            yield step, env.save()


def search(
    rule: str,
    floor: int = 2,
    seed: int = 0,
    budget: int = 60_000,
    pictures: bool = False,
    core: str = "pyboy",
) -> Result:
    """Play until the floor is cleared or `budget` emulated frames are spent."""
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; choose from {', '.join(RULES)}")
    core = pick_core(core)
    env = open_env(core, floor, seed, flawless=rule != "none", render=pictures)
    rng = random.Random(seed)
    begun = time.perf_counter()
    first = env.start_obs
    nodes = [Node(-1, (), first.x, first.y, 0, "start", 0, 0, 0)]
    shots = [env.picture()] if pictures else []
    archiving = rule.startswith("archive")

    def cell(obs: Obs) -> tuple:
        return obs.x, obs.y, obs.score

    archive = {cell(first): Entry(0, env.start, 0, 0)} if archiving else {}
    here, pending, pending_frames = 0, [], 0
    # For the undo rules: the newest states on the way from the start to here.
    trail = deque([(0, env.start)], maxlen=KEPT * UNDO.get(rule, 1))
    spent = moves = falls = rewinds = best = 0
    explored = 0
    won = False
    final_hash = ""

    def rewind_to(node: int, state: bytes) -> None:
        nonlocal here, pending, pending_frames, rewinds, explored
        env.load(state)
        here, pending, pending_frames, explored = node, [], 0, 0
        rewinds += 1

    while spent < budget:
        action = rng.randrange(len(ACTIONS))
        step = env.step(action)
        spent += step.frames
        moves += 1
        explored += 1
        pending.append(action)
        pending_frames += step.frames

        if step.kind != "blocked":
            obs, parent = step.obs, nodes[here]
            nodes.append(
                Node(
                    here,
                    tuple(pending),
                    obs.x,
                    obs.y,
                    obs.score,
                    step.kind,
                    parent.depth + 1,
                    parent.route_frames + pending_frames,
                    spent,
                )
            )
            if pictures:
                shots.append(env.picture())
            here = len(nodes) - 1
            pending, pending_frames = [], 0
            if step.kind != "fell" or rule == "none":
                best = max(best, obs.score)

            if step.kind == "won":
                won = True
                final_hash = env.ram_hash()
                break
            if step.kind == "fell":
                falls += 1
                if rule == "restart":
                    rewind_to(0, env.start)
                elif rule in UNDO:
                    target = here  # the fall itself is the first move back
                    for _ in range(UNDO[rule]):
                        target = max(0, nodes[target].parent)
                    while trail and trail[-1][0] != target:
                        trail.pop()
                    if not trail:  # rare: many falls and hardly a move between them
                        trail.extend(play_again(env, nodes, target, trail.maxlen))
                    rewind_to(*trail[-1])
            elif rule in UNDO:
                trail.append((here, env.save()))
            elif archiving:
                key, route = cell(obs), nodes[here].route_frames
                known = archive.get(key)
                if known is None:
                    archive[key] = Entry(here, env.save(), route, obs.score)
                    known = archive[key]
                elif route < known.route_frames:
                    known.node, known.state = here, env.save()
                    known.route_frames = route
                known.seen += 1

        if archiving and (step.kind == "fell" or explored >= EXPLORE_MOVES):
            entries = list(archive.values())
            weights = [(entry.seen + 1) ** -0.5 for entry in entries]
            if rule == "archive-progress":
                top = max(entry.score for entry in entries)
                weights = [
                    weight * 2.0 ** (entry.score - top)
                    for weight, entry in zip(weights, entries, strict=True)
                ]
            chosen = rng.choices(entries, weights)[0]
            chosen.seen += 1
            rewind_to(chosen.node, chosen.state)

    result = Result(
        rule,
        floor,
        seed,
        won,
        spent,
        moves,
        falls,
        rewinds,
        best,
        first.max_score,
        first.holes,
        time.perf_counter() - begun,
        core,
        final_hash,
        nodes,
        shots,
    )
    env.close()
    return result


def replay(result: Result, core: str | None = None) -> bool:
    """Play a winning route from power-on without rewinding and check every step.

    Each step must reach the recorded tile and score in the recorded number of
    frames. In the emulator that found the route, all memory must also match at the
    end. In the other one it cannot: the two start with different leftover values.
    """
    if not result.won:
        raise ValueError("only a winning run can be replayed")
    core = pick_core(core or result.core)
    env = open_env(core, result.floor, result.seed, flawless=result.rule != "none")
    frames, matches = 0, True
    for index in result.path(len(result.nodes) - 1):
        node = result.nodes[index]
        for action in node.inputs:
            step = env.step(action)
            frames += step.frames
        seen = (step.kind, step.obs.x, step.obs.y, step.obs.score, frames)
        if seen != (node.kind, node.x, node.y, node.score, node.route_frames):
            matches = False
            break
    if core == result.core:
        matches = matches and env.ram_hash() == result.final_hash
    env.close()
    return matches
