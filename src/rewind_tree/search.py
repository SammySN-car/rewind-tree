"""Rewind rules, all playing uniformly random moves so only rewinding differs."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

from .env import ACTIONS, LibbetEnv, Obs

RULES = ("none", "restart", "undo", "archive", "archive-progress")
RULE_HELP = {
    "none": "normal play: falling returns you to the entrance, score kept",
    "restart": "no falls allowed: a fall restarts the floor",
    "undo": "no falls allowed: a fall rewinds one move",
    "archive": "no falls allowed: rewind to a rarely tried saved state "
    "(same tile and score count as the same situation)",
    "archive-progress": "no falls allowed: rewind to a rarely tried saved state, "
    "strongly favouring those with the best scores",
}
EXPLORE_MOVES = 100  # moves tried after each archive rewind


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
    final_hash: str
    nodes: list[Node] = field(repr=False)
    pictures: list[bytes] = field(repr=False)

    def path(self, node: int) -> list[int]:
        steps = []
        while node:
            steps.append(node)
            node = self.nodes[node].parent
        return steps[::-1]

    def inputs(self, node: int) -> list[int]:
        return [press for step in self.path(node) for press in self.nodes[step].inputs]


@dataclass
class Entry:
    node: int
    state: bytes
    route_frames: int
    score: int
    seen: int = 0


def search(
    rule: str,
    floor: int = 2,
    seed: int = 0,
    budget: int = 60_000,
    pictures: bool = False,
) -> Result:
    """Play until the floor is cleared or `budget` emulated frames are spent."""
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; choose from {', '.join(RULES)}")
    env = LibbetEnv(floor, seed, flawless=rule != "none", render=pictures)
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
    undo_state = env.start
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
            previous, here = here, len(nodes) - 1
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
                elif rule == "undo":
                    rewind_to(previous, undo_state)
            elif rule == "undo":
                undo_state = env.save()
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
        final_hash,
        nodes,
        shots,
    )
    env.close()
    return result


def replay(result: Result) -> bool:
    """Replay a winning route from power-on, never rewinding, and compare memory."""
    if not result.won:
        raise ValueError("only a winning run can be replayed")
    env = LibbetEnv(result.floor, result.seed, flawless=result.rule != "none")
    step = None
    for action in result.inputs(len(result.nodes) - 1):
        step = env.step(action)
    matches = step is not None and step.kind == "won"
    matches = matches and env.ram_hash() == result.final_hash
    env.close()
    return matches
