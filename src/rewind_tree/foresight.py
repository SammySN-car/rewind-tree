"""Does a player that thinks in steps learn the trap doors that others miss?

    python -m rewind_tree.foresight --on validation
    python -m rewind_tree.foresight --on test --out docs/results/foresight.csv
    python -m rewind_tree.foresight --read docs/results/foresight.csv
    python -m rewind_tree.foresight --why

The plan is in docs/results/foresight-plan.md. The player of `learn` foresees each
press from the tiles nearby. Here every tile has a few numbers of its own, its notes.
In each step of thinking all tiles write their notes anew, from the notes of the tiles
that a press leads to. What to write is learned, from falls and other results of play.
"""

from __future__ import annotations

import argparse
import itertools
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import (
    BadInput,
    learn,
    learn_study,
    new_file,
    relearn,
    run_command,
    whole,
    worker_count,
)
from .env import FLOOR_NAMES
from .learn import (
    ARROW,
    DIRECTIONS,
    FALL,
    KINDS,
    LOST,
    OPEN,
    OUTSIDE,
    PLAIN,
    REFUSED,
    SHUT,
    Experience,
    Net,
    View,
    softmax,
)
from .relearn import Floor, Kind, Place, Results, Row, Thinker
from .search import need_rust
from .study import LAYOUTS

# Steps of thinking. The longest way back on a training floor is 12 moves. That was
# measured with the true rule of the trap doors, so this number uses knowledge of it.
STEPS = 16
NOTES, HEARD, HIDDEN = 8, 16, 32

# --- What the network is given ------------------------------------------------


@dataclass(frozen=True)
class Board:
    """The tiles of one floor, numbered, and where each of the 8 presses leads."""

    places: np.ndarray  # of each tile, as 8 * y + x
    number: np.ndarray  # of the tile at each place
    lands: np.ndarray  # by tile and press; the number of tiles means "no tile there"
    kinds: np.ndarray  # what is there, as in learn.features; KINDS more for a jump


def board(tiles: np.ndarray, exit_x: int, exit_open: bool) -> Board:
    places = np.flatnonzero(tiles != LOST)
    number = np.zeros(64, int)
    number[places] = np.arange(len(places))
    y, x = np.divmod(places[:, None], 8)
    ahead = DIRECTIONS[np.arange(8) % 4] * (1 + np.arange(8) // 4)[:, None]
    to_x, to_y = x + ahead[:, 0], y + ahead[:, 1]
    there = (to_x >= 0) & (to_x < 8) & (to_y >= 0) & (to_y < 8)
    to = np.where(there, 8 * to_y + to_x, 0)
    there &= tiles[to] != LOST
    kinds = np.where(there, tiles[to] - tiles[places][:, None] & 3, OUTSIDE)
    kinds[(to_y == -1) & (to_x == exit_x)] = OPEN if exit_open else SHUT
    lands = np.where(there, number[to], len(places))
    return Board(places, number, lands, kinds + KINDS * (np.arange(8) > 3))


@dataclass(frozen=True)
class Lesson:
    """All that play showed about one floor, with the door shut or open."""

    board: Board
    presses: np.ndarray  # tile, press, arrow already there, result: each only once


def floors_seen(data: Experience) -> tuple[np.ndarray, np.ndarray]:
    """The different floors, door shut or open, and which one each press was on."""
    tiles = data.before[:, :64]
    shades = np.where(tiles == LOST, LOST, tiles & 3)
    look = np.concatenate([shades, data.before[:, 66:68]], axis=1)
    known, which = np.unique(look, axis=0, return_inverse=True)
    return known, which.ravel()


def presses(data: Experience) -> np.ndarray:
    """Place, press, whether an arrow was already there, and the result."""
    place = 8 * data.before[:, 65].astype(int) + data.before[:, 64]
    own = data.before[np.arange(len(data)), place]
    arrow = own >> (4 + data.action % 4) & 1
    return np.stack([place, data.action, arrow, learn.results(data)], axis=1)


def lessons(data: Experience) -> list[Lesson]:
    known, which = floors_seen(data)
    pressed, found = presses(data), []
    for index, look in enumerate(known):
        rows = np.unique(pressed[which == index], axis=0)
        floor = board(look[:64], look[64], bool(look[65]))
        rows[:, 0] = floor.number[rows[:, 0]]
        found.append(Lesson(floor, rows))
    return found


def shown_evenly(data: Experience, seed: int, count: int = 200_000) -> Experience:
    """The same play, drawn as `StepNet` sees it: every floor (with the door shut or
    open) as often as any other, and on it every different press as often."""
    _, which = floors_seen(data)
    rows = np.concatenate([which[:, None], presses(data)], axis=1)
    _, first = np.unique(rows, axis=0, return_index=True)
    floor = which[first]
    odds = 1 / np.bincount(floor)[floor]
    rng = np.random.default_rng(seed)
    return data.keep(first[rng.choice(len(first), count, p=odds / odds.sum())])


# --- The network that thinks in steps -----------------------------------------


@dataclass(frozen=True)
class Batch:
    """Some floors side by side, as if they were one."""

    lands: np.ndarray
    kinds: np.ndarray
    tile: np.ndarray  # from here on: one per press
    press: np.ndarray
    arrow: np.ndarray
    came: np.ndarray
    weight: np.ndarray


def with_none(notes: np.ndarray) -> np.ndarray:
    """One more line of zeros, for presses that lead to no tile."""
    return np.vstack([notes, np.zeros((1, notes.shape[1]), notes.dtype)])


def sigmoid(values: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-values))


def add_up(where: np.ndarray, values: np.ndarray, count: int) -> np.ndarray:
    """Add each value to line `where` of its own column."""
    width = values.shape[1]
    at = (where * width + np.arange(width)).ravel()
    total = np.bincount(at, values.ravel(), count * width)
    return total.reshape(count, width).astype(values.dtype)


class StepNet:
    """One small rule for all tiles, applied over and over.

    Each of the 8 presses on a tile lets some of the notes of the tile it leads to
    through, depending on what kind of press it is. The tile keeps the largest of the 8
    and writes its new notes from that. In the end the result of a press is foreseen
    from its kind and the notes of the tile it leads to. How much passes, what is
    written and what it means are all learned.
    """

    def __init__(self, seed: int, steps: int = STEPS) -> None:
        rng = np.random.default_rng(seed)

        def some(size: float, *shape: int) -> np.ndarray:
            return rng.normal(0, size, shape).astype(np.float32)

        self.steps = steps
        self.w = {
            "press": some(0.5, 2 * KINDS, HEARD),
            "notes": some(0.7, NOTES, HEARD),
            "write": some(HEARD**-0.5, HEARD, NOTES),
            "base": some(1.0, NOTES),
            "last press": some(0.5, 4 * KINDS, HIDDEN),
            "last notes": some(0.5, NOTES, HIDDEN),
            "answer": some(HIDDEN**-0.5, HIDDEN, 5),
            "answer base": some(0.0, 5),
        }

    def think(self, lands: np.ndarray, kinds: np.ndarray) -> list:
        """The notes after each step, with what is needed to learn from them."""
        w = self.w
        passes = sigmoid(w["press"])[kinds]
        tape = [(None, None, np.tile(sigmoid(w["base"]), (len(lands), 1)))]
        for _ in range(self.steps):
            heard = passes * with_none(tape[-1][2] @ w["notes"])[lands]
            best = heard.argmax(axis=1)
            top = np.take_along_axis(heard, best[:, None], axis=1)[:, 0]
            tape.append((best, top, sigmoid(top @ w["write"] + w["base"])))
        return tape

    def answer(
        self, notes: np.ndarray, land: np.ndarray, press: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """`press` is its kind, plus 2 * KINDS if an arrow is already there."""
        w = self.w
        there = with_none(notes)[land]
        hidden = np.maximum(w["last press"][press] + there @ w["last notes"], 0)
        return hidden @ w["answer"] + w["answer base"], hidden, there

    def gradients(self, batch: Batch) -> tuple[float, dict[str, np.ndarray]]:
        w, count = self.w, len(batch.lands)
        tape = self.think(batch.lands, batch.kinds)
        land = batch.lands[batch.tile, batch.press]
        press = batch.kinds[batch.tile, batch.press] + 2 * KINDS * batch.arrow
        out, hidden, there = self.answer(tape[-1][2], land, press)
        back = softmax(out)
        each = np.arange(len(out))
        loss = -float((batch.weight * np.log(back[each, batch.came] + 1e-9)).sum())
        back[each, batch.came] -= 1
        back *= batch.weight[:, None]

        g = {"answer": hidden.T @ back, "answer base": back.sum(axis=0)}
        back = (back @ w["answer"].T) * (hidden > 0)
        g["last press"] = add_up(press[:, None], back, 4 * KINDS)
        g["last notes"] = there.T @ back
        slope = add_up(land[:, None], back @ w["last notes"].T, count + 1)[:-1]
        for name in ("press", "notes", "write", "base"):
            g[name] = np.zeros_like(w[name])
        for step in range(self.steps, -1, -1):
            best, top, notes = tape[step]
            slope = slope * notes * (1 - notes)
            g["base"] += slope.sum(axis=0)
            if step:
                g["write"] += top.T @ slope
                back = slope @ w["write"].T
                before = tape[step - 1][2]
                kind = np.take_along_axis(batch.kinds, best, axis=1)
                source = np.take_along_axis(batch.lands, best, axis=1)
                passes = sigmoid(w["press"])[kind, np.arange(HEARD)]
                # d(passes * notes) / d(what makes `passes`) is top * (1 - passes)
                g["press"] += add_up(kind, back * top * (1 - passes), 2 * KINDS)
                back = add_up(source, back * passes, count + 1)[:-1]
                g["notes"] += before.T @ back
                slope = back @ w["notes"].T
        return loss, g

    def foresee(self, view: View) -> tuple[np.ndarray, np.ndarray]:
        """The same as `learn.foresee`: odds by arrow, place, press and result, and
        the place where each press leads (0 if that is outside the floor)."""
        tiles = np.frombuffer(view.tiles, np.uint8)
        floor = board(tiles, view.exit_x, view.exit_open)
        notes = self.think(floor.lands, floor.kinds)[-1][2]
        odds = np.zeros((2, 64, 8, 5))
        odds[..., REFUSED] = 1
        for arrow in (0, 1):
            press = floor.kinds.ravel() + 2 * KINDS * arrow
            out, _, _ = self.answer(notes, floor.lands.ravel(), press)
            odds[arrow, floor.places] = softmax(out.astype(float)).reshape(-1, 8, 5)
        lands = np.zeros((64, 8), int)
        lands[floor.places] = np.append(floor.places, 0)[floor.lands]
        return odds, lands


def draw(all_lessons: list[Lesson], rng: np.random.Generator, count: int) -> Batch:
    """Some floors at random, with all that is known about them."""
    chosen = [all_lessons[i] for i in rng.integers(0, len(all_lessons), count)]
    sizes = [len(lesson.board.places) for lesson in chosen]
    total, begin, parts = sum(sizes), 0, []
    for lesson, size in zip(chosen, sizes, strict=True):
        floor, rows = lesson.board, lesson.presses
        parts.append(
            (
                np.where(floor.lands == size, total, floor.lands + begin),
                floor.kinds,
                rows[:, 0] + begin,
                *rows[:, 1:].T,
                np.full(len(rows), 1 / len(rows) / count, np.float32),
            )
        )
        begin += size
    return Batch(*(np.concatenate(column) for column in zip(*parts, strict=True)))


@dataclass(frozen=True)
class Training:
    rounds: int = 2_000
    floors: int = 16  # in each round
    rate: float = 5e-3
    decay: float = 0.1


def learn_steps(
    data: Experience,
    seed: int,
    steps: int = STEPS,
    how: Training = Training(),  # noqa: B008
) -> StepNet:
    """Learn to foresee what each press does, by thinking this many steps."""
    rng = np.random.default_rng(seed)
    net, known = StepNet(seed, steps), lessons(data)
    mean = {name: np.zeros_like(w) for name, w in net.w.items()}
    square = {name: np.zeros_like(w) for name, w in net.w.items()}
    for turn in range(1, how.rounds + 1):
        _, slopes = net.gradients(draw(known, rng, how.floors))
        # Long chains of steps sometimes give a huge slope, so its length is limited.
        length = sum(float((g * g).sum()) for g in slopes.values()) ** 0.5
        rate = how.rate * min(1, 1.1 - turn / how.rounds)
        fix = (1 - 0.999**turn) ** 0.5 / (1 - 0.9**turn)
        for name, g in slopes.items():
            g = g / max(1, length)
            mean[name] += 0.1 * (g - mean[name])
            square[name] += 0.001 * (g * g - square[name])
            size = np.sqrt(square[name]) + 1e-7
            net.w[name] -= (
                fix * rate * mean[name] / size + how.decay * rate * net.w[name]
            )
    return net


# --- A network that sees everything at once, for comparison -------------------

FAR = 7  # from any tile this reaches across the largest floor
FAR_PAD = FAR + 2
FAR_SIDE = 8 + 2 * FAR_PAD
FAR_FEATURES = (2 * FAR + 1) ** 2 * KINDS + 2


def _far_windows() -> np.ndarray:
    """As `learn.WINDOWS`, but reaching over the whole floor."""
    found = []
    for turn in (1, -1):
        for x, y in DIRECTIONS.tolist():
            side = (-y * turn, x * turn)
            found.append(
                [
                    (a * y + b * side[1]) * FAR_SIDE + a * x + b * side[0]
                    for a in range(FAR, -FAR - 1, -1)
                    for b in range(-FAR, FAR + 1)
                ]
            )
    return np.array(found).reshape(2, 4, -1)


FAR_WINDOWS = _far_windows()


def far_features(
    rows: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    action: np.ndarray,
    mirrored: bool = False,
) -> np.ndarray:
    """As `learn.features`, but with every tile of the floor."""
    count = len(rows)
    each = np.arange(count)
    tiles = rows[:, :64].reshape(count, 8, 8)
    own = tiles[each, y, x]
    kind = np.full((count, FAR_SIDE, FAR_SIDE), OUTSIDE, np.uint8)
    inner = slice(FAR_PAD, FAR_PAD + 8)
    kind[:, inner, inner] = np.where(
        tiles != LOST, tiles - own[:, None, None] & 3, OUTSIDE
    )
    kind[each, FAR_PAD - 1, FAR_PAD + rows[:, 66]] = np.where(rows[:, 67], OPEN, SHUT)
    way, jump = action % 4, action // 4
    ahead = DIRECTIONS[way] * (1 + jump)[:, None]
    lands = (y + ahead[:, 1] + FAR_PAD) * FAR_SIDE + x + ahead[:, 0] + FAR_PAD
    seen = lands[:, None] + FAR_WINDOWS[int(mirrored), way]
    out = np.empty((count, FAR_FEATURES), np.float32)
    kinds = kind.reshape(count, -1)[each[:, None], seen]
    out[:, :-2] = (kinds[:, :, None] == np.arange(KINDS)).reshape(count, -1)
    out[:, -2] = jump
    out[:, -1] = own >> (4 + way) & 1
    return out


class FarNet(Net):
    """The network of `learn`, but it sees the whole floor."""

    def __init__(self, seed: int) -> None:
        super().__init__(5, seed)
        rng = np.random.default_rng(seed)
        shape = (FAR_FEATURES, learn.HIDDEN[0])
        self.weights[0] = rng.normal(0, shape[0] ** -0.5, shape).astype(np.float32)

    def foresee(self, view: View) -> tuple[np.ndarray, np.ndarray]:
        odds = np.zeros((2, 64, 8, 5))
        odds[..., REFUSED] = 1
        tiles = np.frombuffer(view.tiles, np.uint8)
        floor = board(tiles, view.exit_x, view.exit_open)
        y, x = np.divmod(np.repeat(floor.places, 8), 8)
        press = np.tile(np.arange(8), len(floor.places))
        rows = np.repeat(learn.pack([view]), len(press), axis=0)
        given = far_features(rows, x, y, press)
        for arrow in (0, 1):
            given[:, -1] = arrow
            out = self.forward(given)[-1].astype(float)
            odds[arrow, floor.places] = softmax(out).reshape(-1, 8, 5)
        lands = np.zeros((64, 8), int)
        lands[floor.places] = np.append(floor.places, 0)[floor.lands]
        return odds, lands


def learn_far(
    data: Experience,
    seed: int,
    how: learn.Settings = learn.Settings(),  # noqa: B008
) -> FarNet:
    """As `learn.learn_rules`."""
    rng = np.random.default_rng(seed)
    net, came = FarNet(seed), learn.results(data)

    def slope(mirrored: bool) -> tuple[list[np.ndarray], np.ndarray]:
        pick = rng.integers(0, len(data), how.batch)
        rows = data.before[pick]
        x, y = rows[:, 64].astype(int), rows[:, 65].astype(int)
        press = data.action[pick].astype(int)
        layers = net.forward(far_features(rows, x, y, press, mirrored))
        back = softmax(layers[-1])
        back[np.arange(how.batch), came[pick]] -= 1
        return layers, back

    return learn._train(net, how, slope)


# --- Rules instead of a network, for comparison --------------------------------
# Added after the results were known, on the advice of an independent check.

MOVES = 8  # kinds of press that lead to a tile: roll or jump, by change of shade
BLOCKED = -1
FAR_DOWN = -1_000  # so little that no 16 moves make up for it
# What a rule may say about each kind of press, and which numbers of points may be
# enough. A: a tile is safe if one can walk on from it 16 times. B: a tile is safe if
# one can walk on over enough moves that count, and which moves count is fitted too.
CHOICES = {
    "rule A": ((BLOCKED, 1), (STEPS,)),
    "rule B": ((BLOCKED, 0, 1), tuple(range(1, STEPS + 1))),
}


def points(floor: Board, worth: np.ndarray) -> np.ndarray:
    """The most points that 16 moves from each tile can bring, for many rules at once.

    `worth` has a line per rule and a column per kind of move: 0 or 1 point or BLOCKED.
    """
    moves = floor.kinds % KINDS + 4 * (floor.kinds >= KINDS)
    leads = floor.kinds % KINDS < 4  # to a tile
    value = np.where(worth == BLOCKED, FAR_DOWN, worth).astype(np.int16)
    gain = np.where(leads, value[:, np.where(leads, moves, 0)], FAR_DOWN)
    best = np.zeros((len(worth), len(floor.places) + 1), np.int16)
    for _ in range(STEPS):
        best[:, :-1] = np.maximum((gain + best[:, floor.lands]).max(axis=2), 0)
    return best[:, :-1]


@dataclass(frozen=True)
class Rule:
    """A tile is a trap door if it brings fewer than `enough` points."""

    worth: tuple[int, ...]  # of each kind of move
    enough: int
    usual: np.ndarray  # result of a press by arrow and kind, falls left out
    wrong: int  # tiles of the training floors that it gets wrong

    def foresee(self, view: View) -> tuple[np.ndarray, np.ndarray]:
        tiles = np.frombuffer(view.tiles, np.uint8)
        floor = board(tiles, view.exit_x, view.exit_open)
        safe = points(floor, np.array([self.worth]))[0] >= self.enough
        trap = np.append(~safe, False)[floor.lands]
        odds = np.zeros((2, 64, 8, 5))
        odds[..., REFUSED] = 1
        for arrow in (0, 1):
            came = self.usual[arrow, floor.kinds]
            falls = trap & ((came == PLAIN) | (came == ARROW))
            odds[arrow, floor.places] = np.eye(5)[np.where(falls, FALL, came)]
        lands = np.zeros((64, 8), int)
        lands[floor.places] = np.append(floor.places, 0)[floor.lands]
        return odds, lands


def usual_results(known: list[Lesson]) -> np.ndarray:
    """The most common result of each kind of press, without and with an arrow there.
    Falls do not count, and what was never seen is taken to be refused."""
    seen = np.zeros((2, 2 * KINDS, 5), int)
    for lesson in known:
        tile, press, arrow, came = lesson.presses.T
        np.add.at(seen, (arrow, lesson.board.kinds[tile, press], came), 1)
    seen[..., FALL] = 0
    return np.where(seen.any(axis=2), seen.argmax(axis=2), REFUSED)


def fit_rule(kind: str, data: Experience, seed: int) -> Rule:
    """Try every rule of this kind and keep the one that is wrong about the fewest tiles
    that were entered. `seed` settles ties."""
    worths, enoughs = CHOICES[kind]
    worth = np.array(list(itertools.product(worths, repeat=MOVES)))
    np.random.default_rng(seed).shuffle(worth)
    known = lessons(data)
    entered: dict[bytes, tuple[Board, set[int], set[int]]] = {}
    for lesson in known:  # the same floor with the door shut and open counts once
        floor, (tile, press, _, came) = lesson.board, lesson.presses.T
        _, fell, moved = entered.setdefault(
            floor.lands.tobytes() + np.minimum(floor.kinds % KINDS, 4).tobytes(),
            (floor, set(), set()),
        )
        land = floor.lands[tile, press]
        fell.update(land[came == FALL].tolist())
        moved.update(land[(came == PLAIN) | (came == ARROW)].tolist())
    wrong = np.zeros((len(worth), len(enoughs)), int)
    for floor, fell, moved in entered.values():
        for begin in range(0, len(worth), 1_000):
            some = slice(begin, begin + 1_000)
            best = points(floor, worth[some])[:, :, None]
            safe = best >= np.array(enoughs)
            wrong[some] += safe[:, sorted(fell)].sum(axis=1)
            wrong[some] += (~safe[:, sorted(moved - fell)]).sum(axis=1)
    which, limit = np.unravel_index(wrong.argmin(), wrong.shape)
    return Rule(
        tuple(worth[which].tolist()),
        enoughs[limit],
        usual_results(known),
        int(wrong.min()),
    )


# --- The player ---------------------------------------------------------------


class Planner(Thinker):
    """The player of `learn`, unchanged, on top of a network of this module. It asks
    the network when the floor begins and when the door opens."""

    def _foresee(self, view: View) -> None:
        if view.exit_open not in self.known:
            self.known[view.exit_open] = self.net.foresee(view)


# --- The study ----------------------------------------------------------------

SHUFFLE, AGAIN = 2, 3  # not the splits of learn_study and relearn
FRAMES = (2_500, 5_000, 10_000, 20_000, 40_000)  # of random play on each floor
MOST = max(FRAMES)
REPEATS = 8  # networks of a kind
SECOND = 4  # the same for the repeat with other floors
CHECKED = 20  # won games to play again in PyBoy, and as many on deep floors
ALWAYS = (  # learn from every amount of play
    "steps",
    "nearby",
    "nearby, evenly",
    "rule A",
    "rule B",
)
LEARNED = {
    "steps": f"thinks in {STEPS} steps",
    "nearby": "the present network: sees 7x7 tiles",
    "nearby, evenly": "the same, shown the play as `steps` is",
    "whole floor": "the same, and sees every tile",
    "steps, no falls": "`steps`, with the falls left out",
    "no steps": "`steps`, but does not think",
    "1 step": "`steps`, but thinks one step",
    "2 steps": "`steps`, but thinks two steps",
    "4 steps": "`steps`, but thinks four steps",
    "rule A": "no network: is it possible to walk on?",
    "rule B": "no network: is it possible to walk on over moves that count?",
}
AGAIN_KINDS = ("steps", "nearby", "rule A", "rule B")
SHOWN_ALL = ("steps", "nearby")  # also learn from every press on every safe tile
FEWER = {"no steps": 0, "1 step": 1, "2 steps": 2, "4 steps": 4}


def split(shuffle: int = SHUFFLE) -> dict[str, list[int]]:
    """For the repeat, the training floors come from the first test floors, and
    everything else is played."""
    seeds = list(range(LAYOUTS))
    random.Random(SHUFFLE).shuffle(seeds)
    if shuffle == AGAIN:
        return {"training": sorted(seeds[136:236]), "test": sorted(seeds[:136])}
    return {
        "training": sorted(seeds[:100]),
        "validation": sorted(seeds[100:136]),
        "test": sorted(seeds[136:]),
    }


def teach(kind: str, data: Experience, seed: int) -> StepNet | Net | Rule:
    if kind in CHOICES:
        return fit_rule(kind, data, seed)
    if kind == "nearby":
        return learn.learn_rules(data, seed)
    if kind == "nearby, evenly":
        return learn.learn_rules(shown_evenly(data, seed), seed)
    if kind == "whole floor":
        return learn_far(shown_evenly(data, seed), seed)
    if kind == "steps, no falls":
        data = data.keep(data.outcome != learn.FELL)
    return learn_steps(data, seed, FEWER.get(kind, STEPS))


def player(net: StepNet | Net | Rule) -> learn.Player:
    return (Planner if hasattr(net, "foresee") else Thinker)(net).choose


def experience(frames: int, repeat: int, shuffle: int) -> Experience:
    """Random play on every training floor. A fall takes back one move. No frames
    stands for `relearn.everything`: all there is to see on these floors."""
    seeds = split(shuffle)["training"]
    envs = [(p, env) for p, env in sorted(relearn._floors.items()) if p[1] in seeds]
    if not frames:
        return learn.join([relearn.everything(env) for _, env in envs])
    streams = [
        relearn.roam(env, "undo", frames, relearn._number(repeat, place))
        for place, env in envs
    ]
    return learn.join([stream.cut(frames) for stream in streams])


Done = tuple[Row, list[relearn.Won]]


def learn_and_play(
    kinds: tuple[str, ...], frames: int, repeat: int, shuffle: int, places: list[Place]
) -> list[Done]:
    """Every kind learns from the same play and plays the same floors."""
    data, done = experience(frames, repeat, shuffle), []
    for kind in kinds:
        net = teach(kind, data, repeat)
        letters, won = relearn.test_play(lambda net=net: player(net), places, repeat)
        study = "again" if shuffle == AGAIN else "foresight"
        back = "undo" if frames else "-"
        counts = len(data), data.falls, data.wins
        row = Row(study, "all", kind, back, frames, repeat, *counts, letters)
        done.append((row, won if kind == "steps" else []))
    return done


def _run(job: tuple) -> list[Done]:
    work, *given = job
    return work(*given)


def plan_jobs(
    places: list[Place], repeats: int, only: tuple[str, ...] = ()
) -> list[tuple]:
    """`only` leaves out all other kinds, the hand-written players and `SHOWN_ALL`."""
    jobs: list[tuple] = [
        (relearn.by_hand, name, repeat, places)
        for name in ("planner", "expert")
        for repeat in range(0 if only else repeats)
    ]
    # Repeat by repeat, so that a run that is stopped early is still complete.
    for repeat in range(repeats):
        for frames in reversed(FRAMES):
            kinds, parts = (tuple(LEARNED), 3) if frames == MOST else (ALWAYS, 1)
            kinds = tuple(kind for kind in kinds if not only or kind in only)
            jobs += [
                (learn_and_play, some, frames, repeat, SHUFFLE, places)
                for some in (kinds[i::parts] for i in range(parts))
                if some
            ]
        if not only:
            jobs.append((learn_and_play, SHOWN_ALL, 0, repeat, SHUFFLE, places))
    return jobs


def run(
    on: str,
    workers: int,
    out: Path,
    repeats: int = REPEATS,
    only: tuple[str, ...] = (),
) -> None:
    begun = time.perf_counter()

    def say(text: str) -> None:
        spent = time.perf_counter() - begun
        print(f"{spent:5.0f} s  {text}", file=sys.stderr, flush=True)

    floors = relearn.usable_floors(workers)
    shuffle = AGAIN if on == "again" else SHUFFLE
    seeds = split(shuffle)["test" if on == "again" else on]
    places = [place for place in floors if place[1] in seeds]
    danger = {place: relearn.danger(floors[place]) for place in places}
    tests = [Floor(FLOOR_NAMES[p[0]], p[1], danger[p]) for p in places]
    relearn.write_csv(tests, relearn.floors_file(out))
    say(f"{len(floors)} usable floors, {len(places)} of them to play")
    if on == "again":
        jobs = [
            (learn_and_play, only or AGAIN_KINDS, MOST, repeat, AGAIN, places)
            for repeat in range(SECOND)
        ]
    else:
        jobs = plan_jobs(places, repeats, only)
    rows, won = [], []
    with ProcessPoolExecutor(
        workers, initializer=relearn._start_worker, initargs=(floors,)
    ) as pool:
        for count, done in enumerate(pool.map(_run, jobs), 1):
            rows += [row for row, _ in done]
            won += [
                game for row, games in done if row.study != "hand" for game in games
            ]
            relearn.write_csv(rows, out)
            say(f"{count} of {len(jobs)} jobs, {len(rows)} rows")
        rng = random.Random(0)
        deep = [game for game in won if danger[game[0]] == "deep"]
        games = [
            game
            for some in (won, deep)
            for game in rng.sample(some, min(CHECKED, len(some)))
        ]
        checks = pool.map(
            learn_study.same_in_pyboy,
            [place[0] for place, _ in games],
            [place[1] for place, _ in games],
            [actions for _, actions in games],
        )
        say(f"won in PyBoy too: {sum(checks)} of {len(games)} sampled games")


# --- What did it learn? An extra study, added after the results ----------------

BEHIND = (
    "nothing: a dead end",
    "only ways that end in dead ends",
    "a loop between equal shades",
    "an endless way over new shades, but not back",
    "a way back",
)


def behind(floor: Board, start: int) -> tuple[np.ndarray, dict[int, str]]:
    """The tiles that Libbet can walk to from `start` and come back from, and what is
    behind each tile that one move from there leads to."""
    count = len(floor.places)
    kinds = floor.kinds % KINDS
    goes = kinds < 2  # a move to the same or the next shade
    tile, press = np.nonzero(goes)
    lands = floor.lands[tile, press]
    reach = np.eye(count, dtype=bool)
    reach[tile, lands] = True
    for via in range(count):
        reach |= reach[:, via : via + 1] & reach[via]
    home = reach[start] & reach[:, start]
    around = reach[lands, tile]  # is this move part of a loop?
    found = {}
    for place in set(lands[home[tile]].tolist()):
        loop = around & reach[place, tile]
        if home[place]:
            found[place] = BEHIND[4]
        elif (loop & (kinds[tile, press] == 1)).any():
            found[place] = BEHIND[3]
        elif loop.any():
            found[place] = BEHIND[2]
        else:
            found[place] = BEHIND[int(goes[place].any())]
    return home, found


def expected_falls(repeat: int, floors: int = 10_000) -> dict[str, list[bool]]:
    """Whether a network expects a fall, by what is behind the tile, on made-up 6x6
    floors with random shades where Libbet can walk about on half the tiles or more."""
    net = teach("steps", experience(MOST, repeat, SHUFFLE), repeat)
    rng = np.random.default_rng(5)
    said: dict[str, list[bool]] = {name: [] for name in BEHIND}
    for _ in range(floors):
        tiles = np.full((8, 8), LOST, np.uint8)
        tiles[:6, :6] = rng.integers(0, 4, (6, 6))
        view = View(tiles.tobytes(), 3, 5, 6, 6, 3, False, 0, 10)
        floor = board(tiles.ravel(), view.exit_x, view.exit_open)
        home, found = behind(floor, int(floor.number[8 * 5 + 3]))
        if home.sum() < 18:
            continue
        falls = net.foresee(view)[0][0, floor.places].argmax(axis=2) == FALL
        moves = (floor.kinds % KINDS < 2) & home[:, None]
        for place, name in found.items():
            said[name] += falls[moves & (floor.lands == place)].tolist()
    return said


def why(workers: int, networks: int = 4) -> str:
    floors = relearn.usable_floors(workers)
    lines = [
        "| Behind the tile | Moves | A fall is expected, by network |",
        "|---|---|---|",
    ]
    with ProcessPoolExecutor(
        workers, initializer=relearn._start_worker, initargs=(floors,)
    ) as pool:
        said = list(pool.map(expected_falls, range(networks)))
    for name in BEHIND:
        shares = ", ".join(f"{np.mean(one[name]):.1%}" for one in said)
        lines.append(f"| {name} | {len(said[0][name]):,} | {shares} |")
    return "\n".join(lines)


# --- Results ------------------------------------------------------------------


def kind_of(name: str, frames: int = MOST) -> Kind:
    if name in ("planner", "expert"):
        return Kind("hand", "-", name, "-", 0)
    return Kind("foresight", "all", name, "undo" if frames else "-", frames)


@dataclass(frozen=True)
class Compared:
    first: str
    second: str
    frames: int = MOST
    where: str | None = None  # only floors with this `relearn.danger`


# Chosen before the test floors were played.
PLANNED = (
    Compared("steps", "nearby"),
    Compared("steps", "nearby", where="deep"),
    Compared("steps", "steps, no falls"),
    Compared("steps", "expert"),
    Compared("steps", "nearby, evenly"),
    Compared("steps", "whole floor"),
    Compared("steps", "1 step"),
    Compared("steps", "nearby, evenly", 10_000),
)
# Added after the results were known.
ADDED = (
    Compared("steps", "rule B"),
    Compared("steps", "rule B", where="deep"),
    Compared("steps", "rule A"),
    Compared("steps", "rule A", where="deep"),
    Compared("steps", "rule B", 10_000),
)


def _pair(asked: Compared) -> tuple[Kind, Kind]:
    return kind_of(asked.first, asked.frames), kind_of(asked.second, asked.frames)


def _share(values: tuple[float, float, float]) -> str:
    """With one decimal, and 100% only for a perfect result."""
    shown = [v if v > 1 - 1e-9 else min(v, 0.999) for v in values]
    return "{:.1f}% ({:.1f} to {:.1f})".format(*(100 * v for v in shown))


def report(results: Results) -> str:
    level = 1 - 0.05 / len(PLANNED)
    lines = []
    for title, questions in (("Planned", PLANNED), ("Added later", ADDED)):
        asked_here = []
        for asked in questions:
            # Networks are compared one by one, so there must be as many of each.
            one, other = (len(results.rows.get(k, [])) for k in _pair(asked))
            if one == other > 0:
                asked_here.append(asked)
        if not asked_here:
            continue
        lines += [
            f"| {title} | Frames | Floors | Points (95% interval) "
            f"| Corrected for {len(PLANNED)} | Difference |",
            "|---|---|---|---|---|---|",
        ]
        for asked in asked_here:
            table = results.gap(_pair(asked))
            strict = results.interval(table, level, asked.where)
            points = relearn._points(results.interval(table, where=asked.where))
            lines.append(
                f"| `{asked.first}` against `{asked.second}` | {asked.frames:,} "
                f"| {asked.where or 'all'} | {points} "
                f"| {100 * strict[1]:+.1f} to {100 * strict[2]:+.1f} "
                f"| {relearn.verdict(*strict[1:])} |"
            )
        lines.append("")
    total = {d: sum(t.danger == d for t in results.tests) for d in relearn.DANGERS}
    lines += [
        f"| Player | Frames | Falls seen | Cleared, {len(results.tests)} floors "
        "| Worst and best network | Fell | Ran out of moves | "
        + " | ".join(f"{name}: {count}" for name, count in total.items())
        + " |",
        "|" + "---|" * (7 + len(total)),
    ]
    danger = [test.danger for test in results.tests]
    for kind, rows in results.rows.items():
        table = results.cleared(kind)
        letters = "".join(row.results for row in rows)
        each = table.sum(axis=1).astype(int)
        cells = [
            f"`{kind.player}`",
            f"{kind.frames:,}" if kind.frames else "-",
            f"{np.mean([row.falls for row in rows]):,.0f}",
            _share(results.interval(table)),
            f"{each.min()} to {each.max()}",
            f"{letters.count('F') / len(letters):.1%}",
            f"{letters.count('T') / len(letters):.1%}",
        ]
        for name in total:
            here = table[:, [d == name for d in danger]]
            cells.append(f"{here.sum():.0f}/{here.size}")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


TITLE = "Following the moves finds the hidden trap doors, even without a network"
CURVES = {
    "rule B": ("#8a5cd6", "simple rule B, no network (added later)"),
    "steps": ("#257de0", "the network that thinks in steps"),
    "nearby, evenly": ("#00b894", "the present network, shown play evenly"),
    "nearby": ("#f47230", "the present network"),
}
BARS = (
    "expert",
    "rule B",
    "steps",
    "4 steps",
    "2 steps",
    "rule A",
    "nearby",
    "whole floor",
    "1 step",
    "steps, no falls",
)
NAMES = {
    "expert": "hand-written expert",
    "steps": f"{STEPS} steps of thinking",
    "4 steps": "4 steps",
    "2 steps": "2 steps",
    "1 step": "1 step",
    "rule A": "simple rule A, no network",
    "rule B": "simple rule B, no network",
    "whole floor": "present, sees every tile",
    "nearby": "present network",
    "steps, no falls": f"{STEPS} steps, never saw a fall",
}


def chart(results: Results) -> str:
    """Floors cleared by the amount of play, and on the floors with deep trap doors."""
    width, height, top, bottom, left, right = 860, 456, 112, 332, 56, 430
    ink, quiet, faint = "#191919", "#666666", "#e7e7e7"

    def text(x: float, y: float, words: str, size=12, color=quiet, more="") -> str:
        return (
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}"{more}>'
            f"{words}</text>"
        )

    middle, end = ' text-anchor="middle"', ' text-anchor="end"'
    strong = ' font-weight="600"'
    deep = sum(test.danger == "deep" for test in results.tests)
    out = [
        text(20, 28, TITLE, 17, ink, strong),
        text(20, 48, "Share of new floors cleared. Lines are 95% intervals.", 13),
        text(
            left, 80, f"All {len(results.tests)} floors, by play to learn from", 13, ink
        ),
        text(right + 30, 80, f"The {deep} floors with deep trap doors", 13, ink),
    ]
    for share in (0, 25, 50, 75, 100):
        y = bottom - (bottom - top) * share / 100
        out.append(f'<path d="M{left} {y:.1f}H{right - 30}" stroke="{faint}"/>')
        out.append(text(left - 8, y + 4, f"{share}%", more=end))
    gap = (right - 60 - left) / (len(FRAMES) - 1)
    for index, frames in enumerate(FRAMES):
        x = left + 14 + gap * index
        out.append(text(x, bottom + 20, f"{frames / 1000:g}k", more=middle))
    x = left + 14 + 2 * gap
    out.append(text(x, bottom + 38, "frames of random play on each floor", more=middle))
    told = []
    for place, (name, (color, words)) in enumerate(CURVES.items()):
        points = []
        for index, frames in enumerate(FRAMES):
            values = results.interval(results.cleared(kind_of(name, frames)))
            x = left + 14 + gap * index + 5 * (place - 1.5)
            y, low, high = (bottom - (bottom - top) * v for v in values)
            points.append(f"{x:.1f} {y:.1f}")
            out.append(
                f'<path d="M{x:.1f} {low:.1f}V{high:.1f}" stroke="{color}" '
                f'stroke-width="2"/><circle cx="{x:.1f}" cy="{y:.1f}" r="4" '
                f'fill="{color}"/>'
            )
            told.append(f"{words}, {frames:,} frames: {values[0]:.0%}")
        out.append(
            f'<path d="M{"L".join(points)}" stroke="{color}" fill="none" '
            'stroke-width="2"/>'
        )
        y = height - 8 - 16 * (len(CURVES) - 1 - place) + 2
        out.append(f'<circle cx="{left + 5}" cy="{y - 4}" r="4" fill="{color}"/>')
        out.append(text(left + 16, y, words, 12, ink))
    start, room = right + 200, width - right - 260
    for index, name in enumerate(BARS):
        table = results.cleared(kind_of(name))
        share, low, high = results.interval(table, where="deep")
        y = top + 23 * index
        color = CURVES.get(name, ("#b5b5b5",))[0]
        out.append(text(start - 10, y + 12, NAMES[name], 12, ink, end))
        out.append(
            f'<rect x="{start}" y="{y}" width="{max(1, room * share):.1f}" height="16" '
            f'fill="{color}"/><path d="M{start + room * low:.1f} {y + 8}'
            f'H{start + room * high:.1f}" stroke="{ink}"/>'
        )
        out.append(text(start + room + 12, y + 12, f"{share:.0%}", 12, ink))
        told.append(f"deep trap doors, {NAMES[name]}: {share:.0%}")
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="system-ui, -apple-system, '
        'Segoe UI, Helvetica, Arial, sans-serif" role="img" aria-labelledby="t d">\n'
        f'<title id="t">{TITLE}</title>\n'
        f'<desc id="d">{"; ".join(told)}</desc>\n'
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>'
    )
    return "\n".join([head, *out, "</svg>"]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.foresight",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--on",
        choices=("validation", "test", "again"),
        default="validation",
        help="`again` is the repeat with other floors to learn from",
    )
    parser.add_argument("--workers", type=worker_count, default=2)
    parser.add_argument(
        "--networks", type=whole(1), default=REPEATS, help="of each kind"
    )
    parser.add_argument(
        "--only", choices=LEARNED, nargs="+", default=(), help="only these kinds"
    )
    parser.add_argument("--out", type=new_file, default=Path("runs/foresight.csv"))
    parser.add_argument("--read", type=Path, help="only report on a saved CSV")
    parser.add_argument("--chart", type=new_file, help="also draw the results as SVG")
    parser.add_argument(
        "--why", action="store_true", help="only the extra study of what was learned"
    )
    args = parser.parse_args(argv)
    return run_command(lambda: _command(args))


def _command(args: argparse.Namespace) -> None:
    if not args.read:
        need_rust("this study")
        if args.why:
            print(why(args.workers))
            return
        run(args.on, args.workers, args.out, args.networks, tuple(args.only))
    path = args.read or args.out
    rows = relearn.read_csv(Row, path)
    if all(row.study != "foresight" for row in rows):
        raise BadInput(
            f"{path} is no results file of this command. It has no players of this "
            "study."
        )
    results = Results(rows, relearn.read_csv(Floor, relearn.floors_file(path)))
    print(report(results))
    if args.chart:
        args.chart.write_text(chart(results), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
