"""A player that learns from the rewinding search, then plays without rewinding.

The search plays random moves on some floors. A small network learns from them what
each press leads to. On a floor it has never seen, the player looks ahead in what the
network expects, not in the game.

The player sees what a person sees on the screen: the shade of every tile, the
arrows left on it, the door, the score and Libbet's place. It does not see trap
doors, because the game draws them exactly like other tiles.
"""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .env import ACTIONS, EXIT_X, HEIGHT, ON_EXIT, WIDTH, LibbetEnv, Obs

REACH = 3  # the network sees this many tiles around the place a move leads to
PAD = REACH + 2
SIDE = 8 + 2 * PAD
OUTSIDE, SHUT, OPEN = 4, 5, 6  # what a place can be, besides the shades 0 to 3
KINDS = 7
LOST = 0xFF  # a tile byte outside the floor
DIRECTIONS = np.array([(1, 0), (-1, 0), (0, -1), (0, 1)])  # x, y; as in env.MOVES
FEATURES = (2 * REACH + 1) ** 2 * KINDS + 2
HIDDEN = (64, 32)


@dataclass(frozen=True)
class View:
    """What is on the screen."""

    tiles: bytes  # 8x8; bits 0-1: shade, bits 4-7: arrows; LOST outside the floor
    x: int
    y: int
    width: int
    height: int
    exit_x: int
    exit_open: bool
    score: int
    max_score: int


def look(env: LibbetEnv, obs: Obs) -> View:
    """The trap door and "stepped on" flags are removed: the game does not draw
    the first and the player is not told the second."""
    memory = env.gb.memory
    return View(
        bytes(tile if tile == LOST else tile & 0xF3 for tile in obs.tiles),
        obs.x,
        0 if obs.y == ON_EXIT else obs.y,  # last seen in the door
        memory[WIDTH],
        memory[HEIGHT],
        memory[EXIT_X],
        obs.exit_open,
        obs.score,
        obs.max_score,
    )


# --- What the network is given ------------------------------------------------


def _windows() -> np.ndarray:
    """How far to step in the padded floor to reach each seen place, by mirroring
    and direction. The first places are the farthest ahead, whatever "ahead" is."""
    span = range(-REACH, REACH + 1)
    found = []
    for turn in (1, -1):
        for x, y in DIRECTIONS.tolist():
            side = (-y * turn, x * turn)
            found.append(
                [
                    (a * y + b * side[1]) * SIDE + a * x + b * side[0]
                    for a in reversed(span)
                    for b in span
                ]
            )
    return np.array(found).reshape(2, 4, -1)


WINDOWS = _windows()


def pack(views: list[View]) -> np.ndarray:
    """Views as rows of numbers, which is how experience is kept."""
    return np.array(
        [
            (*v.tiles, v.x, v.y, v.exit_x, v.exit_open, v.score, v.max_score)
            for v in views
        ],
        np.uint8,
    )


def features(
    rows: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    action: np.ndarray,
    mirrored: bool = False,
) -> np.ndarray:
    """One press per row: Libbet stands at `x`, `y` and presses `action`.

    The network sees the tiles around the place where the move would land, turned so
    that the move goes ahead. Shades are counted from the shade Libbet stands on: the
    four shades form a circle in this game, so nothing else about them matters.
    """
    count = len(rows)
    each = np.arange(count)
    tiles = rows[:, :64].reshape(count, 8, 8)
    own = tiles[each, y, x]
    kind = np.full((count, SIDE, SIDE), OUTSIDE, np.uint8)
    inner = slice(PAD, PAD + 8)
    kind[:, inner, inner] = np.where(
        tiles != LOST, tiles - own[:, None, None] & 3, OUTSIDE
    )
    kind[each, PAD - 1, PAD + rows[:, 66]] = np.where(rows[:, 67], OPEN, SHUT)

    way, jump = action % 4, action // 4
    ahead = DIRECTIONS[way] * (1 + jump)[:, None]
    lands = (y + ahead[:, 1] + PAD) * SIDE + x + ahead[:, 0] + PAD
    seen = lands[:, None] + WINDOWS[int(mirrored), way]
    out = np.empty((count, FEATURES), np.float32)
    kinds = kind.reshape(count, -1)[each[:, None], seen]
    out[:, :-2] = (kinds[:, :, None] == np.arange(KINDS)).reshape(count, -1)
    out[:, -2] = jump
    out[:, -1] = own >> (4 + way) & 1  # an arrow already points this way
    return out


class Net:
    """Two hidden layers, applied to one press at a time."""

    def __init__(self, outputs: int, seed: int = 0) -> None:
        rng = np.random.default_rng(seed)
        sizes = (FEATURES, *HIDDEN, outputs)
        self.weights = []
        for a, b in zip(sizes, sizes[1:], strict=False):
            self.weights.append(rng.normal(0, a**-0.5, (a, b)).astype(np.float32))
            self.weights.append(np.zeros(b, np.float32))

    def forward(self, given: np.ndarray) -> list[np.ndarray]:
        layers = [given]
        last = len(self.weights) - 2
        for index in range(0, len(self.weights), 2):
            out = layers[-1] @ self.weights[index] + self.weights[index + 1]
            layers.append(out if index == last else np.maximum(out, 0))
        return layers

    def gradients(self, layers: list[np.ndarray], back: np.ndarray) -> list:
        """`back` is the slope of the loss for each output."""
        found = []
        for index in range(len(self.weights) - 2, -1, -2):
            below = layers[index // 2]
            found[:0] = [below.T @ back, back.sum(axis=0)]
            if index:
                back = (back @ self.weights[index].T) * (below > 0)
        return found

    def save(self, path: Path) -> None:
        np.savez_compressed(path, *[w.astype(np.float16) for w in self.weights])

    @classmethod
    def load(cls, path: Path) -> Net:
        with np.load(path) as stored:
            weights = [stored[name].astype(np.float32) for name in stored.files]
        net = cls(weights[-1].size)
        net.weights = weights
        return net


class Adam:
    def __init__(self, net: Net, rate: float, decay: float = 0.0) -> None:
        self.net, self.rate, self.decay, self.step = net, rate, decay, 0
        self.mean = [np.zeros_like(w) for w in net.weights]
        self.square = [np.zeros_like(w) for w in net.weights]

    def apply(self, gradients: list[np.ndarray], scale: float = 1.0) -> None:
        self.step += 1
        fix = (1 - 0.999**self.step) ** 0.5 / (1 - 0.9**self.step)
        for w, g, m, s in zip(
            self.net.weights, gradients, self.mean, self.square, strict=True
        ):
            m += 0.1 * (g - m)
            s += 0.001 * (g * g - s)
            w -= self.rate * scale * (fix * m / (np.sqrt(s) + 1e-7) + self.decay * w)


# --- Experience ---------------------------------------------------------------

MOVED, BLOCKED, FELL, WON = range(4)
OUTCOMES = {"moved": MOVED, "blocked": BLOCKED, "fell": FELL, "won": WON}


@dataclass
class Experience:
    """Every press of a search: `before[i]`, press `action[i]`, `after[i]`."""

    before: np.ndarray
    action: np.ndarray
    outcome: np.ndarray
    after: np.ndarray
    routes: np.ndarray  # was this press part of a route that cleared the floor?
    frames: int
    falls: int
    wins: int

    def __len__(self) -> int:
        return len(self.action)

    def save(self, path: Path) -> None:
        np.savez_compressed(path, **vars(self))

    @classmethod
    def load(cls, path: Path) -> Experience:
        with np.load(path) as stored:
            return cls(**{name: stored[name] for name in stored.files})

    def keep(self, chosen: np.ndarray) -> Experience:
        return Experience(
            self.before[chosen],
            self.action[chosen],
            self.outcome[chosen],
            self.after[chosen],
            self.routes[chosen],
            self.frames,
            self.falls,
            self.wins,
        )


def join(parts: list[Experience]) -> Experience:
    arrays = ("before", "action", "outcome", "after", "routes")
    counts = ("frames", "falls", "wins")
    return Experience(
        *(np.concatenate([getattr(part, name) for part in parts]) for name in arrays),
        *(sum(getattr(part, name) for part in parts) for name in counts),
    )


def gather(env: LibbetEnv, rule: str, frames: int, seed: int) -> Experience:
    """Random play for this many frames, as in search.search, but keeping what the
    screen showed. After clearing the floor it starts again on the same floor.

    `undo` takes back the fatal move; `restart` starts the floor again.
    """
    if rule not in ("undo", "restart"):
        raise ValueError(f"unknown rule {rule!r}")
    rng = random.Random(seed)
    env.load(env.start)
    start = view = look(env, env.start_obs)
    before, actions, outcomes, after, routes = [], [], [], [], set()
    path: list[int] = []  # presses that led here and were not taken back
    spent = falls = wins = 0
    while spent < frames:
        state = env.save()
        action = rng.randrange(len(ACTIONS))
        step = env.step(action)
        spent += step.frames
        seen = view if step.kind == "blocked" else look(env, step.obs)
        before.append(view)
        actions.append(action)
        outcomes.append(OUTCOMES[step.kind])
        after.append(seen)
        if step.kind in ("moved", "won"):
            path.append(len(actions) - 1)
            view = seen
        if step.kind == "won":
            wins += 1
            routes.update(path)
        elif step.kind == "fell":
            falls += 1
            if rule == "undo":
                env.load(state)
        if step.kind == "won" or (step.kind == "fell" and rule == "restart"):
            env.load(env.start)
            path, view = [], start
    return Experience(
        pack(before),
        np.array(actions, np.uint8),
        np.array(outcomes, np.uint8),
        pack(after),
        np.array([i in routes for i in range(len(actions))]),
        spent,
        falls,
        wins,
    )


# --- Learning -----------------------------------------------------------------

# What a press can lead to, as the learned model sees it.
REFUSED, PLAIN, ARROW, FALL, LEFT = range(5)


def results(data: Experience) -> np.ndarray:
    scored = data.after[:, 68] > data.before[:, 68]
    return np.select(
        [data.outcome == BLOCKED, data.outcome == FELL, data.outcome == WON, scored],
        [REFUSED, FALL, LEFT, ARROW],
        PLAIN,
    )


@dataclass(frozen=True)
class Settings:
    steps: int = 6_000
    batch: int = 256
    rate: float = 1e-3
    decay: float = 0.1


def _train(net: Net, how: Settings, slope: Callable) -> Net:
    adam = Adam(net, how.rate, how.decay)
    for step in range(how.steps):
        given, back = slope(mirrored=bool(step % 2))
        scale = 1 - 0.9 * step / how.steps
        adam.apply(net.gradients(given, back / how.batch), scale)
    return net


def learn_rules(data: Experience, seed: int, how: Settings = Settings()) -> Net:  # noqa: B008
    """Learn to foresee what each press does, from every press of the search."""
    rng = np.random.default_rng(seed)
    net = Net(5, seed)
    came = results(data)

    def slope(mirrored: bool) -> tuple[list[np.ndarray], np.ndarray]:
        pick = rng.integers(0, len(data), how.batch)
        rows = data.before[pick]
        x, y = rows[:, 64].astype(int), rows[:, 65].astype(int)
        press = data.action[pick].astype(int)
        layers = net.forward(features(rows, x, y, press, mirrored))
        back = softmax(layers[-1])
        back[np.arange(how.batch), came[pick]] -= 1
        return layers, back

    return _train(net, how, slope)


def learn_imitation(data: Experience, seed: int, how: Settings = Settings()) -> Net:  # noqa: B008
    """Copy the moves of the routes that cleared a floor, and nothing else."""
    data = data.keep(data.routes)
    rng = np.random.default_rng(seed)
    net = Net(1, seed)

    def slope(mirrored: bool) -> tuple[list[np.ndarray], np.ndarray]:
        pick = rng.integers(0, len(data), how.batch)
        layers = net.forward(all_presses(data.before[pick], mirrored))
        back = softmax(layers[-1].reshape(-1, 8))
        back[np.arange(how.batch), data.action[pick]] -= 1
        return layers, back.reshape(-1, 1)

    return _train(net, how, slope)


def all_presses(rows: np.ndarray, mirrored: bool = False) -> np.ndarray:
    x, y = (np.repeat(rows[:, i].astype(int), 8) for i in (64, 65))
    press = np.tile(np.arange(8), len(rows))
    return features(np.repeat(rows, 8, axis=0), x, y, press, mirrored)


def softmax(values: np.ndarray, warmth: float = 1.0) -> np.ndarray:
    scaled = (values - values.max(axis=-1, keepdims=True)) / warmth
    odds = np.exp(scaled)
    return odds / odds.sum(axis=-1, keepdims=True)


# --- Players ------------------------------------------------------------------

LOOKAHEAD = 25  # moves
Player = Callable[[View, random.Random], int]


def imitating_player(net: Net, warmth: float = 1.0) -> Player:
    def choose(view: View, rng: random.Random) -> int:
        values = net.forward(all_presses(pack([view])))[-1].reshape(8)
        return rng.choices(range(8), softmax(values.astype(float), warmth))[0]

    return choose


def foresee(net: Net, view: View) -> tuple[np.ndarray, np.ndarray]:
    """What the network expects of every press on every tile, without and with an
    arrow already there: odds by arrow, tile, press and result. Also the tile where
    each move would land (0 if that is outside the floor)."""
    y, x = np.divmod(np.repeat(np.arange(64), 8), 8)
    press = np.tile(np.arange(8), 64)
    there = (x < view.width) & (y < view.height)
    odds = np.zeros((2, 512, 5))
    odds[..., REFUSED] = 1
    rows = np.repeat(pack([view]), there.sum(), axis=0)
    given = features(rows, x[there], y[there], press[there])
    for arrow in (0, 1):
        given[:, -1] = arrow
        odds[arrow, there] = softmax(net.forward(given)[-1].astype(float))
    ahead = DIRECTIONS[press % 4] * (1 + press // 4)[:, None]
    to_x, to_y = x + ahead[:, 0], y + ahead[:, 1]
    lands = np.where(
        (to_x >= 0) & (to_x < view.width) & (to_y >= 0) & (to_y < view.height),
        8 * to_y + to_x,
        0,
    )
    return odds.reshape(2, 64, 8, 5), lands.reshape(64, 8)


@dataclass(frozen=True)
class Worth:
    """What the player wants. An arrow is worth 1."""

    discount: float = 0.9
    leaving: float = 10.0
    mistake: float = 2.0  # the cost of a fall, and of a press that does nothing
    hurry: float = 0.1  # the cost of any press, so that waiting for ever is worse
    warmth: float = 0.02


def thinking_player(net: Net, worth: Worth = Worth()) -> Player:  # noqa: B008
    """Looks for the best way to the next new arrow, or out of the door, in what the
    network foresees. It works this out from the screen; nothing is tried or taken
    back in the game."""
    known: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}
    tile, press = np.divmod(np.arange(512).reshape(64, 8), 8)

    def choose(view: View, rng: random.Random) -> int:
        # Only the arrows and the door change during a floor.
        floor = bytes(t if t == LOST else t & 3 for t in view.tiles)
        key = (floor, view.exit_x, view.exit_open)
        if key not in known:
            known.clear()
            known[key] = foresee(net, view)
        both, lands = known[key]
        tiles = np.frombuffer(view.tiles, np.uint8)
        odds = both[tiles[tile] >> (4 + press % 4) & 1, tile, press]
        now = (
            odds[..., ARROW]
            + worth.leaving * odds[..., LEFT]
            - worth.mistake * (odds[..., FALL] + odds[..., REFUSED])
            - worth.hurry
        )
        value = now.max(axis=1)
        onward = worth.discount * odds[..., PLAIN]
        for _ in range(LOOKAHEAD):
            values = now + onward * value[lands]
            value = values.max(axis=1)
        # Some chance is needed: without it, a player that is wrong about a press
        # that does nothing would repeat it for ever.
        here = values[8 * view.y + view.x]
        return rng.choices(range(8), softmax(here, worth.warmth))[0]

    return choose


OFFSETS = [(x * far, y * far) for far in (1, 2) for x, y in DIRECTIONS.tolist()]


def ways(view: View, x: int, y: int) -> list[tuple[int, int, int, bool]]:
    """The game's movement rule: (action, x, y, whether it would leave an arrow).

    Moves go to the same or the next shade. Only the next shade leaves an arrow,
    and only one per tile and direction.
    """
    found = []
    tile = view.tiles[8 * y + x]
    for action, (dx, dy) in enumerate(OFFSETS):
        if not (0 <= x + dx < view.width and 0 <= y + dy < view.height):
            continue
        change = (view.tiles[8 * (y + dy) + x + dx] - tile) % 4
        if change < 2:
            scores = change == 1 and not tile & 0x10 << action % 4
            found.append((action, x + dx, y + dy, scores))
    return found


def can_leave(view: View) -> bool:
    return view.exit_open and (view.x, view.y) == (view.exit_x, 0)


UP = 2


def random_player(view: View, rng: random.Random) -> int:
    return rng.randrange(8)


def legal_player(view: View, rng: random.Random) -> int:
    """Random, but never presses a move the game would refuse."""
    if can_leave(view):
        return UP
    return rng.choice(ways(view, view.x, view.y))[0]


def greedy_player(view: View, rng: random.Random, careful: bool = False) -> int:
    """Leaves a new arrow if one move can do it, or else moves at random.

    `careful` also refuses tiles that have no way out: those are trap doors.
    """
    if can_leave(view):
        return UP
    moves = ways(view, view.x, view.y)
    if careful:
        moves = [move for move in moves if ways(view, move[1], move[2])] or moves
    return rng.choice([move for move in moves if move[3]] or moves)[0]


def careful_player(view: View, rng: random.Random) -> int:
    return greedy_player(view, rng, careful=True)


def _spread(links: dict, start: tuple[int, int]) -> set:
    seen, queue = {start}, [start]
    while queue:
        for place in links[queue.pop()]:
            if place not in seen:
                seen.add(place)
                queue.append(place)
    return seen


def planning_player(view: View, rng: random.Random, careful: bool = False) -> int:
    """Knows every rule for moving and looks ahead: the shortest way to a new arrow,
    or to the door once it is open. It knows nothing about trap doors.

    `careful` avoids every tile from which there is no way back to where Libbet
    stands. Of the tiles she can enter, those are exactly the trap doors.
    """
    here = (view.x, view.y)
    places = [(x, y) for x in range(view.width) for y in range(view.height)]
    moves = {place: ways(view, *place) for place in places}
    safe = set(places)
    if careful:
        into = {place: [] for place in places}
        for place, found in moves.items():
            for _, x, y, _ in found:
                into[x, y].append(place)
        safe = _spread(into, here)
    if can_leave(view):
        return UP
    first, queue = {here: -1}, deque([here])
    while queue:
        place = queue.popleft()
        if view.exit_open and place == (view.exit_x, 0):
            return first[place]
        options = [move for move in moves[place] if move[1:3] in safe]
        rng.shuffle(options)
        for action, x, y, scores in options:
            begun = action if place == here else first[place]
            if scores and not view.exit_open:
                return begun
            if (x, y) not in first:
                first[x, y] = begun
                queue.append((x, y))
    return rng.randrange(8)


def expert_player(view: View, rng: random.Random) -> int:
    return planning_player(view, rng, careful=True)


@dataclass(frozen=True)
class Game:
    won: bool
    fell: bool
    moves: int  # presses, refused ones included
    score: int
    actions: tuple[int, ...]


def play(env: LibbetEnv, player: Player, limit: int, seed: int) -> Game:
    """One attempt from the start, without rewinding. A fall ends it."""
    rng = random.Random(seed)
    env.load(env.start)
    view = look(env, env.start_obs)
    actions = []
    kind = ""
    while len(actions) < limit and kind not in ("won", "fell"):
        actions.append(player(view, rng))
        step = env.step(actions[-1])
        kind = step.kind
        if kind != "blocked":
            view = look(env, step.obs)
    return Game(kind == "won", kind == "fell", len(actions), view.score, tuple(actions))
