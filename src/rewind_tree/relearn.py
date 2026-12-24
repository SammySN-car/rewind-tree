"""When does rewinding help a player that learns?

    python -m rewind_tree.relearn --on validation
    python -m rewind_tree.relearn --on test --out runs/when-rewinding-helps.csv
    python -m rewind_tree.relearn --read docs/results/when-rewinding-helps.csv
    python -m rewind_tree.relearn --why

The plan is in docs/results/when-rewinding-helps-plan.md. The learning itself is in
`learn`. This module changes how the experience is collected: on which floors, by whom,
and what it costs to get back after a fall.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import sys
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, fields, replace
from pathlib import Path

import numpy as np

from . import BadInput, learn, learn_study, new_file, run_command, worker_count
from .env import (
    CUR_FLOOR,
    EXIT_X,
    FLOOR_NAMES,
    HEIGHT,
    HOLE,
    ON_EXIT,
    WIDTH,
    LibbetEnv,
    Obs,
    Step,
)
from .learn import ARROW, FALL, LEFT, PLAIN, REFUSED, Experience, Net, View, Worth
from .rust_core import RustLibbetEnv
from .search import need_rust
from .study import LAYOUTS, read_rows

# --- The rules of the game, without the emulator ------------------------------

# Frames each press takes in the game. All were measured.
ROLL, ROLL_AFTER_REST, JUMP, NOTHING = 33, 41, 69, 4
REST = 17  # after this many refused presses in a row the next roll takes longer
DROP = 13  # what a fall adds before the attempt ends
THROUGH_THE_DOOR = 3


class ModelEnv:
    """One floor in plain Python, with the number of frames the game would take.

    It stands in for `LibbetEnv` and is about 100 times faster. The floor itself is
    made by the real game.
    """

    def __init__(self, env: LibbetEnv) -> None:
        memory = env.gb.memory
        self.memory = {at: memory[at] for at in (WIDTH, HEIGHT, EXIT_X, CUR_FLOOR)}
        self.gb = self  # so that `env.gb.memory` works
        self.width, self.height = memory[WIDTH], memory[HEIGHT]
        self.exit_x = memory[EXIT_X]
        self.start_obs = env.start_obs
        self.start = (self.start_obs, REST)
        self.load(self.start)

    def save(self) -> tuple[Obs, int]:
        return self.obs, self.idle

    def load(self, state: tuple[Obs, int]) -> None:
        self.obs, self.idle = state

    def step(self, action: int) -> Step:
        obs, tiles = self.obs, self.obs.tiles
        dx, dy = learn.OFFSETS[action]
        x, y = obs.x + dx, obs.y + dy
        here, land = 8 * obs.y + obs.x, 8 * y + x
        change = 2
        if 0 <= x < self.width and 0 <= y < self.height:
            change = tiles[land] - tiles[here] & 3
        if change > 1:
            at_door = obs.exit_open and (obs.x, obs.y) == (self.exit_x, 0)
            if at_door and action == learn.UP:
                gone = Obs(obs.x, ON_EXIT, obs.score, obs.max_score, True, tiles)
                return self._came(gone, THROUGH_THE_DOOR, "won")
            self.idle += 1
            return Step(obs, NOTHING, "blocked")
        frames = JUMP if action > 3 else ROLL_AFTER_REST if self.idle >= REST else ROLL
        score = obs.score
        if change:
            new, track = bytearray(tiles), 0x10 << action % 4
            if not new[here] & track:
                new[here] |= track
                score += 1
            new[land] |= 8  # stepped on
            tiles = bytes(new)
        is_open = obs.exit_open or 10 * score >= 9 * obs.max_score
        kind = "moved"
        if tiles[land] & HOLE:
            if score > obs.score and score == obs.max_score:
                kind, y = "won", ON_EXIT  # falling with the last arrow clears it
            else:
                kind, x, y = "fell", self.width // 2, self.height - 1
                frames += DROP
        return self._came(Obs(x, y, score, obs.max_score, is_open, tiles), frames, kind)

    def _came(self, obs: Obs, frames: int, kind: str) -> Step:
        self.obs, self.idle = obs, 0
        return Step(obs, frames, kind)


# --- Playing to collect experience --------------------------------------------


@dataclass
class Stream:
    """Everything one player went through on one floor, in order.

    The other three are totals after each press: frames played, times it was put back
    at the entrance, and frames that walking back to each fall would have taken. So
    one stream can be cut for any price of getting back.
    """

    data: Experience
    spent: np.ndarray
    returns: np.ndarray
    walked: np.ndarray

    def cut(self, frames: int, price: int = 0, walk: bool = False) -> Experience:
        """What fits in this many frames, if every return to the entrance costs
        `price` frames and, with `walk`, every way back to a fall is walked."""
        total = self.spent + price * self.returns + walk * self.walked
        return self.first(int(np.searchsorted(total, frames, "right")))

    def first(self, presses: int) -> Experience:
        kept = self.data.keep(np.arange(len(self.data)) < presses)
        kept.frames = int(self.spent[presses - 1]) if presses else 0
        kept.falls = int((kept.outcome == learn.FELL).sum())
        kept.wins = int((kept.outcome == learn.WON).sum())
        return kept


class Dice:
    """Presses anything."""

    def choose(self, view: View, rng: random.Random) -> int:
        return rng.randrange(8)

    def notice(self, view: View, action: int, kind: str, seen: View) -> None:
        pass


class Thinker:
    """Plays exactly like `learn.thinking_player`, but does not think again as long as
    no new arrow appears. That matters for poor players, who wander until the limit."""

    def __init__(self, net: Net, worth: Worth = Worth()) -> None:  # noqa: B008
        self.net, self.worth = net, worth
        self.known: dict[bool, tuple[np.ndarray, np.ndarray]] = {}
        self.tried = np.ones((2, 64, 8), bool)  # by door, tile and press
        self.situation: tuple[bytes, bool] | None = None  # that `values` are for
        self.tile, self.press = np.divmod(np.arange(512).reshape(64, 8), 8)

    def _foresee(self, view: View) -> None:
        if view.exit_open not in self.known:
            self.known[view.exit_open] = learn.foresee(self.net, view)

    def choose(self, view: View, rng: random.Random) -> int:
        if (view.tiles, view.exit_open) != self.situation:
            self._foresee(view)
            self.situation = view.tiles, view.exit_open
            self.values = self._look_ahead(view)
        here = self.values[8 * view.y + view.x]
        return rng.choices(range(8), learn.softmax(here, self.worth.warmth))[0]

    def _look_ahead(self, view: View) -> np.ndarray:
        """What every press is worth on every tile."""
        both, lands = self.known[view.exit_open]
        worth, tiles = self.worth, np.frombuffer(view.tiles, np.uint8)
        odds = both[tiles[self.tile] >> (4 + self.press % 4) & 1, self.tile, self.press]
        tried = self.tried[int(view.exit_open)]
        now = (
            odds[..., ARROW]
            + worth.leaving * odds[..., LEFT]
            - worth.mistake * (odds[..., FALL] + odds[..., REFUSED]) * tried
            - worth.hurry
        )
        # Turned on its side because numpy is much faster that way.
        now, lands = now.T.copy(), lands.T.copy()
        onward = (worth.discount * odds[..., PLAIN]).T.copy()
        values = now
        for _ in range(learn.LOOKAHEAD):
            values = now + onward * values.max(axis=0).take(lands)
        return values.T


class Practice(Thinker):
    """Plays with what it has learned so far, to find out more.

    There are three differences to the player that is tested. It remembers what each
    press did on this floor. It presses anything now and then. And it does not shrink
    from a press it has not tried here, whatever it expects: that is how it finds out
    where it is wrong. A player that never saw an open door would not even try to
    leave otherwise.
    """

    LUCK = 0.05  # share of presses chosen at random

    def __init__(self, net: Net) -> None:
        super().__init__(net)
        self.tried[:] = False
        self.falls: list[tuple[int, int]] = []

    def choose(self, view: View, rng: random.Random) -> int:
        self._foresee(view)
        if rng.random() < self.LUCK:
            return rng.randrange(8)
        return super().choose(view, rng)

    def _look_ahead(self, view: View) -> np.ndarray:
        for here, action in self.falls:  # true whether the door is open or not
            self.known[view.exit_open][0][:, here, action] = np.eye(5)[FALL]
            self.tried[int(view.exit_open), here, action] = True
        return super()._look_ahead(view)

    def notice(self, view: View, action: int, kind: str, seen: View) -> None:
        here, sure = 8 * view.y + view.x, np.eye(5)
        if self.tried[int(view.exit_open), here, action]:
            return
        self.tried[int(view.exit_open), here, action] = True
        self.situation = None  # think again
        if kind == "fell":
            self.falls.append((here, action))
        both, _ = self.known[view.exit_open]
        if kind == "blocked":
            both[:, here, action] = sure[REFUSED]
        elif kind == "moved":
            there = view.tiles[8 * seen.y + seen.x]
            leaves = (there - view.tiles[here]) & 3 == 1
            both[0, here, action] = sure[ARROW if leaves else PLAIN]
            both[1, here, action] = sure[PLAIN]


def roam(
    env: LibbetEnv | ModelEnv,
    rule: str,
    frames: int,
    seed: int,
    mind: Dice | Practice | None = None,
    price: int = 0,
) -> Stream:
    """Play one floor for this many frames, as `learn.gather` does.

    `undo` takes back the fatal move and `restart` starts the floor again. Both start
    it again after clearing it. Each return to the entrance costs `price` frames.
    """
    if rule not in ("undo", "restart"):
        raise ValueError(f"unknown rule {rule!r}")
    mind = mind or Dice()
    rng = random.Random(seed)
    env.load(env.start)
    start = view = learn.look(env, env.start_obs)
    before, actions, outcomes, after = [], [], [], []
    spent, returns, walked = [], [], []
    total = back = far = route = 0
    while total + price * back < frames:
        state = env.save()
        action = mind.choose(view, rng)
        step = env.step(action)
        total += step.frames
        seen = view if step.kind == "blocked" else learn.look(env, step.obs)
        mind.notice(view, action, step.kind, seen)
        before.append(view)
        actions.append(action)
        outcomes.append(learn.OUTCOMES[step.kind])
        after.append(seen)
        spent.append(total)
        returns.append(back)  # a press is paid for before the return it causes
        walked.append(far)
        if step.kind == "moved":
            route += step.frames
            view = seen
        elif step.kind == "fell" and rule == "undo":
            env.load(state)
            far += route
        elif step.kind != "blocked":
            env.load(env.start)
            back, route, view = back + 1, 0, start
    data = Experience(
        learn.pack(before),
        np.array(actions, np.uint8),
        np.array(outcomes, np.uint8),
        learn.pack(after),
        np.zeros(len(actions), bool),  # routes are only for imitation
        total,
        outcomes.count(learn.FELL),
        outcomes.count(learn.WON),
    )
    return Stream(data, *(np.array(kept) for kept in (spent, returns, walked)))


def everything(env: ModelEnv) -> Experience:
    """Every press on every tile that is not a trap door, without and with arrows and
    with the door shut and open. Each is there once, unlike in real play."""
    first = env.start_obs
    before, actions, outcomes, after = [], [], [], []
    for is_open in (False, True):
        score = first.max_score - 2 if is_open else 0
        for arrows in (0, 0xF0):
            tiles = bytes(t if t == learn.LOST else t | arrows for t in first.tiles)
            for here, tile in enumerate(tiles):
                if tile == learn.LOST or tile & HOLE:
                    continue
                obs = Obs(here % 8, here // 8, score, first.max_score, is_open, tiles)
                view = learn.look(env, obs)
                for action in range(8):
                    env.load((obs, 0))
                    step = env.step(action)
                    before.append(view)
                    actions.append(action)
                    outcomes.append(learn.OUTCOMES[step.kind])
                    after.append(learn.look(env, step.obs))
    return Experience(
        learn.pack(before),
        np.array(actions, np.uint8),
        np.array(outcomes, np.uint8),
        learn.pack(after),
        np.zeros(len(actions), bool),
        0,
        outcomes.count(learn.FELL),
        outcomes.count(learn.WON),
    )


# --- The study ----------------------------------------------------------------

Place = tuple[int, int]  # floor size, seed
SIZES = (2, 3, 4, 5)  # 4x4, 6x4, 6x6 and 8x6
SHUFFLE = 1  # not the split of learn_study, whose test seeds are known by now
FLOORS = 24  # layouts to learn from when learning on one size
ROUNDS = 3  # of practice, after a first round of random play
# Frames an expert needs from the first floor of the game up to each size: medians
# over 60 games, measured in the game. A game that sends the player back to the first
# floor after a fall would charge at least this.
FIRST_FLOOR = {2: 1_700, 3: 3_600, 4: 6_600, 5: 10_900}
LITTLE, MUCH = 10_000, 40_000  # frames per layout in the practice study
BUDGETS = (40_000, 160_000)  # in the size study
PRICE = 30_000  # an invented one, on the largest size only
# Networks of a kind. After little random play they differ most from each other.
REPEATS = {"sizes": 8, "practice": 8, "little": 20, "everything": 5, "hand": 5}


def split() -> dict[str, list[int]]:
    seeds = list(range(LAYOUTS))
    random.Random(SHUFFLE).shuffle(seeds)
    return {
        "training": sorted(seeds[:100]),
        "validation": sorted(seeds[100:136]),
        "test": sorted(seeds[136:]),
    }


def danger(env: ModelEnv) -> str:
    """How hard it is to see the trap doors that can be entered: "none", "dead ends"
    (none of them has a way out) or "deep" (from one, moves lead on but never back)."""
    view, tiles = learn.look(env, env.start_obs), env.start_obs.tiles
    out = {
        (x, y): {move[1:3] for move in learn.ways(view, x, y)}
        for x in range(view.width)
        for y in range(view.height)
    }
    doors = {(x, y) for x, y in out if tiles[8 * y + x] & HOLE}
    safe = learn._spread({a: b - doors for a, b in out.items()}, (view.x, view.y))
    entered = {b for a in safe for b in out[a]} & doors
    if not entered:
        return "none"
    return "deep" if any(out[door] for door in entered) else "dead ends"


@dataclass(frozen=True)
class Row:
    """One trained network, or one game per floor by a hand-written player."""

    study: str  # "sizes", "practice" or "hand"
    floors: str  # sizes it learned on
    player: str  # who collected the experience: "random" or "practice"
    back: str  # how it got back after a fall
    frames: int  # per layout
    repeat: int
    presses: int
    falls: int
    wins: int
    results: str  # one letter per floor: W cleared, F fell, T ran out of moves


@dataclass(frozen=True)
class Floor:
    size: str
    seed: int
    danger: str


Won = tuple[Place, tuple[int, ...]]
_floors: dict[Place, ModelEnv] = {}  # filled in every worker


def _open(place: Place) -> ModelEnv | None:
    env = RustLibbetEnv(*place)
    model = ModelEnv(env) if learn_study.usable(env) else None
    env.close()
    return model


def _start_worker(floors: dict[Place, ModelEnv]) -> None:
    _floors.update(floors)


def test_play(
    new_player: Callable[[], learn.Player], places: list[Place], seed: int
) -> tuple[str, list[Won]]:
    letters, won = [], []
    for place in places:
        env = _floors[place]
        tiles = env.width * env.height
        game = learn.play(env, new_player(), learn_study.MOVES_PER_TILE * tiles, seed)
        letters.append("W" if game.won else "F" if game.fell else "T")
        if game.won:
            won.append((place, game.actions))
    return "".join(letters), won


def _learn_and_play(data: Experience, repeat: int, places: list[Place]) -> tuple:
    net = learn.learn_rules(data, repeat)
    letters, won = test_play(lambda: Thinker(net).choose, places, repeat)
    return (len(data), data.falls, data.wins, letters), random.Random(0).sample(
        won, min(1, len(won))
    )


def _number(repeat: int, place: Place) -> int:
    """The random numbers for one layout: the same for every way of getting back."""
    return 1_000 * repeat + place[1]


def size_study(size: int, repeat: int, places: list[Place]) -> list[tuple]:
    """Random play on one size, cut for each way of getting back."""
    seeds = [seed for seed in split()["training"] if (size, seed) in _floors]
    chosen = random.Random(repeat).sample(seeds, min(FLOORS, len(seeds)))
    most = max(BUDGETS)
    streams = {
        rule: [
            roam(_floors[size, s], rule, most, _number(repeat, (size, s)))
            for s in chosen
        ]
        for rule in ("undo", "restart")
    }
    jobs = {}
    for frames in BUDGETS:
        again = [s.cut(frames, FIRST_FLOOR[size]) for s in streams["restart"]]
        jobs["undo", frames] = [s.cut(frames) for s in streams["undo"]]
        jobs["restart", frames] = [s.cut(frames) for s in streams["restart"]]
        jobs["first floor", frames] = again
    jobs["walk", most] = [s.cut(most, walk=True) for s in streams["undo"]]
    jobs["undo, as few presses", most] = [
        s.first(len(short)) for s, short in zip(streams["undo"], again, strict=True)
    ]
    if size == max(SIZES):
        jobs[f"price {PRICE}", most] = [s.cut(most, PRICE) for s in streams["restart"]]
    rows = []
    for (back, frames), parts in jobs.items():
        found, won = _learn_and_play(learn.join(parts), repeat, places)
        about = ("sizes", FLOOR_NAMES[size], "random", back, frames, repeat)
        rows.append((Row(*about, *found), won))
    return rows


def practise(
    places: list[Place], rule: str, frames: int, repeat: int, priced: bool
) -> Experience:
    """Random play on a quarter of the layouts, then three rounds of learning from
    everything so far and playing the next quarter with that."""
    order = random.Random(repeat).sample(places, len(places))
    data: list[Experience] = []
    for turn in range(ROUNDS + 1):
        net = None
        if turn:
            how = learn.Settings(steps=3_000)
            net = learn.learn_rules(learn.join(data), 100 * repeat + turn, how)
        for place in order[turn :: ROUNDS + 1]:
            price = FIRST_FLOOR[place[0]] if priced else 0
            mind = Practice(net) if net else Dice()
            number = _number(repeat, place)
            stream = roam(_floors[place], rule, frames, number, mind, price)
            data.append(stream.cut(frames, price))
    return learn.join(data)


def practice_study(
    player: str, back: str, frames: int, repeat: int, places: list[Place]
) -> list[tuple]:
    known = split()["training"]
    train = sorted(place for place in _floors if place[1] in known)
    rule, priced = ("undo" if back == "undo" else "restart"), back == "first floor"
    if player == "practice":
        data = practise(train, rule, frames, repeat, priced)
    else:
        parts = []
        for place in train:
            price = FIRST_FLOOR[place[0]] if priced else 0
            stream = roam(_floors[place], rule, frames, _number(repeat, place))
            parts.append(stream.cut(frames, price))
        data = learn.join(parts)
    found, won = _learn_and_play(data, repeat, places)
    about = ("practice", "all", player, back, frames, repeat)
    return [(Row(*about, *found), won)]


def yardstick(repeat: int, places: list[Place]) -> list[tuple]:
    """A network that was shown all there is to see on the training floors."""
    known = split()["training"]
    data = learn.join([everything(_floors[p]) for p in _floors if p[1] in known])
    found, _ = _learn_and_play(data, repeat, places)
    return [(Row("practice", "all", "everything", "-", 0, repeat, *found), [])]


def by_hand(player: str, repeat: int, places: list[Place]) -> list[tuple]:
    letters, won = test_play(lambda: learn_study.HAND_WRITTEN[player], places, repeat)
    row = Row("hand", "-", player, "-", 0, repeat, 0, 0, 0, letters)
    return [(row, won[:1])]


def _run(job: tuple) -> list[tuple]:
    study, *given = job
    return study(*given)


BACK = ("undo", "restart", "first floor")


def usable_floors(workers: int) -> dict[Place, ModelEnv]:
    # Without this every worker would start its own team of threads.
    os.environ |= {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    places = [(size, seed) for size in SIZES for seed in range(LAYOUTS)]
    with ProcessPoolExecutor(workers) as pool:
        envs = pool.map(_open, places, chunksize=32)
        return {place: env for place, env in zip(places, envs, strict=True) if env}


def run(on: str, workers: int, out: Path) -> None:
    begun = time.perf_counter()

    def say(text: str) -> None:
        spent = time.perf_counter() - begun
        print(f"{spent:5.0f} s  {text}", file=sys.stderr, flush=True)

    floors = usable_floors(workers)
    places = [place for place in floors if place[1] in split()[on]]
    tests = [Floor(FLOOR_NAMES[p[0]], p[1], danger(floors[p])) for p in places]
    write_csv(tests, floors_file(out))
    say(f"{len(floors)} usable floors, {len(places)} of them to play")
    jobs: list[tuple] = [
        (by_hand, player, repeat, places)
        for player in ("planner", "expert")
        for repeat in range(REPEATS["hand"])
    ]
    jobs += [(yardstick, repeat, places) for repeat in range(REPEATS["everything"])]
    # Repeat by repeat, so that a run that is stopped early is still complete.
    for repeat in range(max(REPEATS.values())):
        if repeat < REPEATS["sizes"]:
            jobs += [(size_study, size, repeat, places) for size in reversed(SIZES)]
        for frames in (MUCH, LITTLE):
            for player in ("practice", "random"):
                little = (player, frames) == ("random", LITTLE)
                if repeat < REPEATS["little" if little else "practice"]:
                    jobs += [
                        (practice_study, player, back, frames, repeat, places)
                        for back in BACK
                    ]
    rows, won = [], []
    with ProcessPoolExecutor(
        workers, initializer=_start_worker, initargs=(floors,)
    ) as pool:
        for count, done in enumerate(pool.map(_run, jobs), 1):
            rows += [row for row, _ in done]
            won += [
                game for row, games in done if row.study != "hand" for game in games
            ]
            write_csv(rows, out)
            say(f"{count} of {len(jobs)} jobs, {len(rows)} rows")
        games = random.Random(0).sample(won, min(40, len(won)))
        checks = pool.map(
            learn_study.same_in_pyboy,
            [place[0] for place, _ in games],
            [place[1] for place, _ in games],
            [actions for _, actions in games],
        )
        say(f"won in PyBoy too: {sum(checks)} of {len(games)} sampled games")


# --- What is scarce? An extra study, added after the results --------------------

AS_IT_WAS, LONGER = "as it was", "learned four times as long"
TOLD = "told that up leaves through an open door"
SHOWN = {"more ways out": (learn.WON, 0.01), "more falls": (learn.FELL, 0.05)}


class Told(Thinker):
    """The same player, but it need not have learned how to leave."""

    def _foresee(self, view: View) -> None:
        super()._foresee(view)
        if view.exit_open:
            odds, _ = self.known[True]
            odds[:, view.exit_x, learn.UP] = np.eye(5)[LEFT]


def show_more(data: Experience, outcome: int, share: float) -> Experience:
    """The same experience with one outcome repeated, up to about this share of it."""
    chosen = data.outcome == outcome
    times = np.ones(len(data), int)
    times[chosen] = max(1, round(share * len(data) / max(1, chosen.sum())))
    return data.keep(np.repeat(np.arange(len(data)), times))


def scarce(rule: str, change: str, repeat: int) -> tuple[str, str, str]:
    """Learns from little random play and plays the validation floors."""
    parts = split()
    train = [place for place in _floors if place[1] in parts["training"]]
    places = [place for place in _floors if place[1] in parts["validation"]]
    data = learn.join(
        [roam(_floors[p], rule, LITTLE, _number(repeat, p)).cut(LITTLE) for p in train]
    )
    if change in SHOWN:
        data = show_more(data, *SHOWN[change])
    steps = learn.Settings().steps * (4 if change == LONGER else 1)
    net = learn.learn_rules(data, repeat, learn.Settings(steps=steps))
    player = Told if change == TOLD else Thinker
    letters, _ = test_play(lambda: player(net).choose, places, repeat)
    return rule, change, letters


def why(workers: int) -> str:
    floors = usable_floors(workers)
    jobs = [
        (scarce, rule, change, repeat)
        for change in (AS_IT_WAS, TOLD, LONGER, *SHOWN)
        for rule in ("undo", "restart")
        for repeat in range(8)
    ]
    won: dict[tuple[str, str], str] = {}
    with ProcessPoolExecutor(
        workers, initializer=_start_worker, initargs=(floors,)
    ) as pool:
        for rule, change, letters in pool.map(_run, jobs):
            won[rule, change] = won.get((rule, change), "") + letters
    lines = ["| After a fall | Change | Cleared |", "|---|---|---|"]
    for (rule, change), letters in won.items():
        lines.append(f"| {rule} | {change} | {letters.count('W')}/{len(letters)} |")
    return "\n".join(lines)


# --- Results ------------------------------------------------------------------


def floors_file(path: Path) -> Path:
    return path.with_name(f"{path.stem}-floors.csv")


def write_csv(rows: Iterable, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [vars(row) for row in rows]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(kind: type, path: Path) -> list:
    kinds = {"int": int, "str": str}
    return read_rows(
        path,
        kind,
        lambda line: kind(
            **{f.name: kinds[f.type](line[f.name]) for f in fields(kind)}
        ),
    )


DRAWS = 20_000


@dataclass(frozen=True)
class Kind:
    """The networks that belong together: those that differ only in `repeat`."""

    study: str
    floors: str
    player: str
    back: str
    frames: int


@dataclass(frozen=True)
class Compared:
    name: str
    first: tuple[Kind, Kind]
    # If given, the question is how much larger the first difference is than this one.
    second: tuple[Kind, Kind] | None = None


def planned() -> list[Compared]:
    """The comparisons chosen before the test floors were played."""

    def pair(size: int, back: str) -> tuple[Kind, Kind]:
        name = FLOOR_NAMES[size]
        return tuple(
            Kind("sizes", name, "random", b, max(BUDGETS)) for b in ("undo", back)
        )

    found = [
        Compared(f"{FLOOR_NAMES[size]}: `undo` against `{back}`", pair(size, back))
        for back in ("restart", "first floor")
        for size in SIZES
    ]
    found += [
        Compared(
            f"8x6 more than 4x4: `undo` against `{back}`", pair(5, back), pair(2, back)
        )
        for back in ("restart", "first floor")
    ]

    def kind(player: str, back: str, frames: int) -> Kind:
        return Kind("practice", "all", player, back, frames)

    found += [
        Compared(
            f"{LITTLE:,} frames, random play: `undo` against `{back}`",
            (kind("random", "undo", LITTLE), kind("random", back, LITTLE)),
        )
        for back in ("restart", "first floor")
    ]
    for frames in (LITTLE, MUCH):
        undo = kind("practice", "undo", frames)
        found.append(
            Compared(
                f"{frames:,} frames: practice against random play, both `undo`",
                (undo, kind("random", "undo", frames)),
            )
        )
        found += [
            Compared(
                f"{frames:,} frames, practice: `undo` against `{back}`",
                (undo, kind("practice", back, frames)),
            )
            for back in ("restart", "first floor")
        ]
    return found


class Results:
    def __init__(self, rows: list[Row], tests: list[Floor]) -> None:
        self.tests = tests
        self.rows: dict[Kind, list[Row]] = {}
        for row in rows:
            kind = Kind(row.study, row.floors, row.player, row.back, row.frames)
            self.rows.setdefault(kind, []).append(row)
        for found in self.rows.values():
            found.sort(key=lambda row: row.repeat)
            if [row.repeat for row in found] != list(range(len(found))):
                raise ValueError(f"a repeat of {found[0]} is missing or double")
            if any(len(row.results) != len(tests) for row in found):
                raise ValueError(f"a game of {found[0]} is missing")

    def cleared(self, kind: Kind) -> np.ndarray:
        """One line per network and one column per floor."""
        return np.array([[c == "W" for c in r.results] for r in self.rows[kind]], float)

    def gap(self, pair: tuple[Kind, Kind]) -> np.ndarray:
        """Networks with the same number learned from the same layouts, with the same
        random numbers, so they are compared one by one."""
        one, other = map(self.cleared, pair)
        both = min(len(one), len(other))
        return one[:both] - other[:both]

    def interval(
        self, table: np.ndarray, level: float = 0.95, where: str | None = None
    ) -> tuple[float, float, float]:
        """The average with an interval that draws again both the networks and the
        seeds, with all their floors. `where` keeps one kind of `danger`."""
        keep = np.array([where in (None, test.danger) for test in self.tests])
        table = table[:, keep]
        seeds = np.array([test.seed for test in self.tests])[keep]
        _, group = np.unique(seeds, return_inverse=True)
        rng = np.random.default_rng(0)

        def draw(count: int) -> np.ndarray:
            return rng.multinomial(count, [1 / count] * count, DRAWS).astype(float)

        by_seed = np.stack(
            [np.bincount(group, line, minlength=group.max() + 1) for line in table]
        )
        drawn = draw(by_seed.shape[1])
        floors = drawn @ np.bincount(group)
        means = drawn @ by_seed.T / floors[:, None]
        nets = draw(len(table)) / len(table)
        ends = [50 * (1 - level), 50 * (1 + level)]
        low, high = np.percentile((means * nets).sum(axis=1), ends)
        return float(table.mean()), float(low), float(high)


def _points(values: tuple[float, float, float]) -> str:
    return "{:+.1f} ({:+.1f} to {:+.1f})".format(*(100 * v for v in values))


def _share(values: tuple[float, float, float]) -> str:
    return "{:.0f}% ({:.0f} to {:.0f})".format(*(100 * v for v in values))


def verdict(low: float, high: float) -> str:
    if low > 0 or high < 0:
        return "yes"
    return "practically none" if max(-low, high) <= 0.05 else "not settled"


def report(results: Results) -> str:
    parts = ["## Planned comparisons", ""]
    questions = planned()
    level = 1 - 0.05 / len(questions)
    parts += [
        f"| Comparison | Points (95% interval) | Corrected for {len(questions)} "
        "| Difference |",
        "|---|---|---|---|",
    ]
    for asked in questions:
        table = results.gap(asked.first)
        if asked.second:
            table = table - results.gap(asked.second)
        strict = results.interval(table, level)
        parts.append(
            f"| {asked.name} | {_points(results.interval(table))} "
            f"| {100 * strict[1]:+.1f} to {100 * strict[2]:+.1f} "
            f"| {verdict(*strict[1:])} |"
        )
    count = {d: sum(t.danger == d for t in results.tests) for d in DANGERS}
    parts += [
        "",
        "## Every kind of player",
        "",
        "| Learned on | Player | After a fall | Frames | Networks | Presses | Falls "
        f"| Clears | Cleared, {len(results.tests)} floors | Fell | "
        + " | ".join(f"{d} ({count[d]})" for d in DANGERS)
        + " |",
        "|" + "---|" * (10 + len(DANGERS)),
    ]
    for kind, rows in results.rows.items():
        table = results.cleared(kind)
        letters = "".join(row.results for row in rows)
        seen = [
            f"{np.mean([getattr(row, name) for row in rows]):,.0f}"
            for name in ("presses", "falls", "wins")
        ]
        cells = [
            kind.floors,
            kind.player,
            kind.back,
            f"{kind.frames:,}",
            str(len(rows)),
            *seen,
            _share(results.interval(table)),
            f"{letters.count('F') / len(letters):.0%}",
            *(f"{results.interval(table, where=d)[0]:.0%}" for d in DANGERS),
        ]
        parts.append("| " + " | ".join(cells) + " |")
    return "\n".join(parts)


DANGERS = ("none", "dead ends", "deep")
COLORS = {"undo": "#257de0", "restart": "#f47230", "first floor": "#00b894"}
LEGEND = {
    "undo": "take back the move",
    "restart": "start the floor again",
    "first floor": "back to the first floor of the game",
}


def chart(results: Results) -> str:
    """Share of new floors cleared, for each way of getting back after a fall."""
    most = max(BUDGETS)
    groups = [
        (FLOOR_NAMES[size], Kind("sizes", FLOOR_NAMES[size], "random", "", most))
        for size in SIZES
    ] + [
        (f"{player}, {frames // 1000}k", Kind("practice", "all", player, "", frames))
        for frames in (LITTLE, MUCH)
        for player in ("random", "practice")
    ]
    width, height, top, bottom, left, step = 760, 400, 122, 340, 56, 84
    ink, quiet, faint = "#191919", "#666666", "#e7e7e7"

    def text(x: float, y: float, words: str, size=12, color=quiet, more="") -> str:
        return (
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}"{more}>'
            f"{words}</text>"
        )

    middle, strong = ' text-anchor="middle"', ' font-weight="600"'
    end = ' text-anchor="end"'
    out, told = [], []
    for share in (0, 25, 50, 75, 100):
        y = bottom - (bottom - top) * share / 100
        out.append(f'<path d="M{left} {y:.1f}H{width - 12}" stroke="{faint}"/>')
        out.append(text(left - 8, y + 4, f"{share}%", more=end))
    for index, (name, group) in enumerate(groups):
        middle_x = left + step * (index + 0.5) + (24 if index > 3 else 8)
        out.append(text(middle_x, bottom + 20, name, 12.5, ink, middle))
        for place, back in enumerate(BACK):
            kind = replace(group, back=back)
            values = results.interval(results.cleared(kind))
            y, low, high = (bottom - (bottom - top) * v for v in values)
            x = middle_x + 21 * (place - 1)
            color = COLORS[back]
            out.append(
                f'<path d="M{x:.1f} {low:.1f}V{high:.1f}" stroke="{color}" '
                'stroke-width="2"/>'
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{color}" '
                'stroke="#ffffff" stroke-width="2"/>'
            )
            if back == "undo":
                label = f"{values[0]:.0%}"
                out.append(text(x - 8, y + 4, label, 11.5, ink, end))
            told.append(f"{name}, {LEGEND[back]}: {values[0]:.0%}")
    x = left
    for back, words in LEGEND.items():
        out.append(f'<circle cx="{x + 5}" cy="70" r="5" fill="{COLORS[back]}"/>')
        out.append(text(x + 16, 74.5, words, 12.5))
        x += 40 + 7 * len(words)
    split_x = left + 4 * step + 12
    out.append(f'<path d="M{split_x} 92V{bottom + 46}" stroke="{faint}"/>')
    note = "random play on 24 floors of one size"
    out.append(text(left + 2 * step, 104, note, 12.5, ink, middle + strong))
    note = "play on about 200 floors of all sizes"
    out.append(text(left + 6 * step + 24, 104, note, 12.5, ink, middle + strong))
    note = f"size learned on ({most // 1000}k frames a floor)"
    out.append(text(left + 2 * step, bottom + 40, note, more=middle))
    note = "who gathered the experience, frames a floor"
    out.append(text(left + 6 * step + 24, bottom + 40, note, more=middle))
    title = "Does taking back a mistake help a player that learns?"
    under = (
        f"Share of {len(results.tests)} new floors cleared after learning. "
        "Lines are 95% intervals, numbers are for taking back the move."
    )
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="system-ui, -apple-system, '
        'Segoe UI, Helvetica, Arial, sans-serif" role="img" aria-labelledby="t d">\n'
        f'<title id="t">{title}</title>\n<desc id="d">{"; ".join(told)}</desc>\n'
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>'
    )
    out[:0] = [text(20, 28, title, 17, ink, strong), text(20, 48, under, 13)]
    return "\n".join([head, *out, "</svg>"]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.relearn",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--on", choices=("validation", "test"), default="validation")
    parser.add_argument("--workers", type=worker_count, default=3)
    parser.add_argument("--out", type=new_file, default=Path("runs/relearn.csv"))
    parser.add_argument("--read", type=Path, help="only report on a saved CSV")
    parser.add_argument("--chart", type=new_file, help="also draw the results as SVG")
    parser.add_argument(
        "--why", action="store_true", help="only the extra study of what is scarce"
    )
    args = parser.parse_args(argv)
    return run_command(lambda: _command(args))


def _command(args: argparse.Namespace) -> None:
    if not args.read:
        need_rust("this study")
        if args.why:
            print(why(args.workers))
            return
        run(args.on, args.workers, args.out)
    path = args.read or args.out
    results = Results(read_csv(Row, path), read_csv(Floor, floors_file(path)))
    if not {k for asked in planned() for k in asked.first} <= set(results.rows):
        raise BadInput(
            f"{path} is no results file of this command, or its run was stopped "
            "early. It lacks players that the plan compares."
        )
    print(report(results))
    if args.chart:
        args.chart.write_text(chart(results), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
