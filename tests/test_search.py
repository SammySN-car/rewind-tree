from __future__ import annotations

import hashlib
import random
from collections import deque
from dataclasses import replace

import pytest

from rewind_tree import BadInput
from rewind_tree import search as searching
from rewind_tree.env import ACTION_NAMES, LibbetEnv, Obs, Step
from rewind_tree.rust_core import NotBuilt, library_path
from rewind_tree.search import RULES, UNDO, Result, pick_core, replay, search

BUDGET = 2000
REWINDING = [rule for rule in RULES if rule != "none"]
built = pytest.mark.skipif(
    not library_path().is_file(),
    reason="the Rust core is not built: run `cargo build --release` in core/",
)


@pytest.fixture(scope="module")
def run():
    """One search per rule, on the same 4x4 floor, which has a hole."""
    done: dict[str, Result] = {}

    def get(rule: str) -> Result:
        if rule not in done:
            done[rule] = search(rule, floor=2, seed=0, budget=BUDGET)
        # Without falls and rewinds the tests below would prove nothing.
        assert done[rule].falls > 0
        assert done[rule].rewinds > 0 or rule == "none"
        return done[rule]

    return get


def outcome(result: Result) -> Result:
    return replace(result, seconds=0.0)


@pytest.mark.parametrize("rule", RULES)
def test_parents_come_first_and_time_only_moves_forward(run, rule):
    result = run(rule)
    nodes = result.nodes
    assert (nodes[0].parent, nodes[0].kind, nodes[0].spent) == (-1, "start", 0)
    for index, node in enumerate(nodes[1:], start=1):
        parent = nodes[node.parent]
        assert 0 <= node.parent < index
        assert node.depth == parent.depth + 1
        assert node.route_frames > parent.route_frames
        assert node.route_frames <= node.spent
        assert node.spent > nodes[index - 1].spent
    assert nodes[-1].spent <= result.frames


@pytest.mark.parametrize("rule", RULES)
def test_score_never_drops_along_a_branch(run, rule):
    nodes = run(rule).nodes
    assert all(node.score >= nodes[node.parent].score for node in nodes[1:])


@pytest.mark.parametrize("rule", RULES)
def test_counters_agree_with_the_tree(run, rule):
    result = run(rule)
    assert result.falls == sum(node.kind == "fell" for node in result.nodes)
    # Where falling is forbidden, a point made by the fatal move does not count.
    kept = [node for node in result.nodes if node.kind != "fell" or rule == "none"]
    assert result.best_score == max(node.score for node in kept)
    assert result.won == (result.nodes[-1].kind == "won")
    assert result.won or result.frames >= BUDGET
    # A move is only counted beyond the tree if it was blocked.
    assert result.moves >= sum(len(node.inputs) for node in result.nodes)


@pytest.mark.parametrize("rule", RULES)
def test_the_same_arguments_give_the_same_result(run, rule):
    again = search(rule, floor=2, seed=0, budget=BUDGET)
    assert outcome(again) == outcome(run(rule))


def test_normal_play_never_rewinds(run):
    result = run("none")
    assert result.rewinds == 0
    assert [node.parent for node in result.nodes] == list(
        range(-1, len(result.nodes) - 1)
    )


@pytest.mark.parametrize("rule", REWINDING)
def test_nothing_continues_from_a_fall(run, rule):
    nodes = run(rule).nodes
    assert all(nodes[node.parent].kind != "fell" for node in nodes[1:])


def test_each_rule_rewinds_to_where_it_says(run):
    def after_falls(rule: str) -> list[tuple[int, int]]:
        nodes = run(rule).nodes
        return [
            (after.parent, fallen.parent)
            for fallen, after in zip(nodes, nodes[1:], strict=False)
            if fallen.kind == "fell"
        ]

    assert after_falls("restart")
    assert all(resumed == 0 for resumed, _ in after_falls("restart"))
    assert after_falls("undo")
    assert all(resumed == before for resumed, before in after_falls("undo"))


class FallsEveryFewMoves:
    """Stands in for the game: every `period`-th move since power-on is a fall, or a
    blocked press. A state is just how far along the branch we are."""

    fall_every, block_every = 7, 5

    def __init__(self, *_, **__):
        self.moves = self.here = 0
        self.start_obs, self.start = Obs(0, 0, 0, 9, False, bytes(64)), b"0"
        self.loaded = []

    def step(self, action):
        self.moves += 1
        kind = "moved"
        if self.moves % self.fall_every == 0:
            kind = "fell"
        elif self.moves % self.block_every == 0:
            kind = "blocked"
        self.here += kind != "blocked"
        return Step(Obs(self.here, 0, 0, 9, False, bytes(64)), 1, kind)

    def save(self):
        return str(self.here).encode()

    def load(self, state):
        self.here = int(state)

    def close(self):
        pass


@pytest.mark.parametrize(("rule", "back"), UNDO.items())
def test_undo_takes_back_as_many_moves_as_it_says(monkeypatch, rule, back):
    monkeypatch.setattr("rewind_tree.search.LibbetEnv", FallsEveryFewMoves)
    nodes = search(rule, budget=200).nodes
    reached_start = 0
    falls = 0
    for fallen, after in zip(nodes, nodes[1:], strict=False):
        # The state that was loaded and the place in the tree must agree.
        assert after.x == after.depth
        if fallen.kind == "fell":
            falls += 1
            assert after.depth - 1 == max(0, fallen.depth - back)
            reached_start += fallen.depth < back
            ancestor = nodes.index(fallen)
            for _ in range(min(back, fallen.depth)):
                ancestor = nodes[ancestor].parent
            assert after.parent == ancestor
    assert falls > 20
    # Falling 8 moves back every 7 moves must run into the start of the floor.
    assert bool(reached_start) == (back == 8)


def rewound_to(monkeypatch, *arguments, **options) -> tuple[Result, list[str], int]:
    """A search, what it held each time it went on after a rewind, and the most states
    that it kept for the undo rules at any time."""
    held: list[str] = []
    loaded: list[bytes] = []
    trails: list[Trail] = []
    open_env = searching.open_env

    class Trail(deque):
        most = 0

        def __init__(self, *arguments, **options):
            super().__init__(*arguments, **options)
            trails.append(self)

        def append(self, item):
            super().append(item)
            self.most = max(self.most, len(self))

    class Player(random.Random):
        def randrange(self, *arguments):  # called before every move
            if loaded:
                held.append(hashlib.sha256(loaded[-1]).hexdigest())
                loaded.clear()
            return super().randrange(*arguments)

    def open_and_watch(*arguments, **options):
        env = open_env(*arguments, **options)
        load = env.load

        def watched(state):
            loaded.append(state)
            load(state)

        env.load = watched
        return env

    with monkeypatch.context() as patch:
        patch.setattr(searching, "deque", Trail)
        patch.setattr(searching.random, "Random", Player)
        patch.setattr(searching, "open_env", open_and_watch)
        result = search(*arguments, **options)
    return outcome(result), held, max(trail.most for trail in trails)


@pytest.mark.parametrize("core", ["pyboy", pytest.param("rust", marks=built)])
@pytest.mark.parametrize(("rule", "seed"), [("undo-2", 7), ("undo-8", 131)])
def test_few_states_are_kept_and_the_rest_are_made_again_exactly(
    monkeypatch, rule, seed, core
):
    """Falls soon after each other can lead back further than the states that are
    kept. Those are then played again, and must be the very same bytes."""
    assert searching.KEPT * max(UNDO.values()) <= 64
    made_again = []
    play_again = searching.play_again

    def counted(env, nodes, node, keep):
        made_again.append(node)
        return play_again(env, nodes, node, keep)

    monkeypatch.setattr(searching, "play_again", counted)
    where = {"floor": 3, "seed": seed, "budget": 4000, "core": core}
    monkeypatch.setattr(searching, "KEPT", 10_000)
    everything = rewound_to(monkeypatch, rule, **where)
    assert everything[2] > 20 and not made_again
    monkeypatch.setattr(searching, "KEPT", 1)
    few = rewound_to(monkeypatch, rule, **where)
    assert few[2] <= UNDO[rule] and any(made_again)
    assert few[:2] == everything[:2]


class Corridor:
    """Stands in for the game: every move goes one tile on, nothing ever goes wrong,
    and the score is the tile's number, up to 3."""

    def __init__(self, *_, **__):
        self.here = 0
        self.start_obs, self.start = self.observe(), b"0"

    def observe(self):
        return Obs(self.here, 0, min(self.here, 3), 9, False, bytes(64))

    def step(self, action):
        self.here += 1
        return Step(self.observe(), 1, "moved")

    def save(self):
        return str(self.here).encode()

    def load(self, state):
        self.here = int(state)

    def close(self):
        pass


@pytest.mark.parametrize("rule", ["archive", "archive-progress"])
def test_archives_favour_what_was_seldom_tried(monkeypatch, rule):
    """After each rewind the player goes 20 tiles on, so the tiles near the start are
    passed far more often than those near the end."""
    chosen = []

    class Watched(random.Random):
        def choices(self, entries, weights):
            chosen.append([(entry.seen, entry.score) for entry in entries])
            chosen[-1] = list(zip(chosen[-1], weights, strict=True))
            return super().choices(entries, weights)

    monkeypatch.setattr(searching, "LibbetEnv", Corridor)
    monkeypatch.setattr(searching, "EXPLORE_MOVES", 20)
    monkeypatch.setattr(searching.random, "Random", Watched)
    search(rule, budget=2_000)
    assert len(chosen) == 100
    compared = 0
    for entries in chosen:
        for (seen, score), weight in entries:
            for (more, other), less in entries:
                if more > seen and score == other:
                    assert less < weight
                    compared += 1
                if seen == more and score > other and rule == "archive-progress":
                    assert less < weight
    assert compared


def test_the_archive_takes_the_shorter_way_to_the_same_place(monkeypatch):
    """The first way to tile 1 takes 9 frames and a later one takes 2."""

    class TwoWays(Corridor):
        entered = 0

        def step(self, action):
            self.here += 1
            if self.here == 1:
                TwoWays.entered += 1
            frames = 9 if self.here == 1 and TwoWays.entered == 1 else 2
            self.way = TwoWays.entered
            return Step(self.observe(), frames, "moved")

        def save(self):
            return f"{self.here} {self.way}".encode()

        def load(self, state):
            loads.append(state.decode())
            self.here = int(state.split()[0])

    loads: list[str] = []
    monkeypatch.setattr(searching, "LibbetEnv", TwoWays)
    monkeypatch.setattr(searching, "EXPLORE_MOVES", 1)
    result = search("archive", budget=400)
    ways = [load.split()[1] for load in loads if load.startswith("1 ")]
    assert "1" in ways and "2" in ways
    # Once the shorter way was found, only that one is used.
    assert set(ways[ways.index("2") :]) == {"2"}
    shorter = ways.index("2")
    resumed = [node for node in result.nodes if node.depth == 2]
    assert {result.nodes[node.parent].route_frames for node in resumed[:shorter]} == {9}
    assert {result.nodes[node.parent].route_frames for node in resumed[shorter:]} == {2}


@pytest.mark.parametrize("rule", ["undo", "undo-4", "archive", "archive-progress"])
def test_every_branch_can_be_played_without_rewinding(run, boot, rule):
    """The tree is only honest if following its inputs from the start of the floor
    reaches the same tiles, scores and frame counts that the search recorded."""
    result = run(rule)
    nodes = result.nodes
    parents = {node.parent for node in nodes}
    leaves = [index for index in range(1, len(nodes)) if index not in parents]
    for leaf in leaves[-4:]:
        env = boot(result.floor, result.seed)
        frames = 0
        for index in result.path(leaf):
            node = nodes[index]
            for action in node.inputs:
                step = env.step(action)
                frames += step.frames
            assert (step.kind, step.obs.x, step.obs.y, step.obs.score, frames) == (
                node.kind,
                node.x,
                node.y,
                node.score,
                node.route_frames,
            )


@pytest.mark.parametrize(
    ("rule", "seed"),
    [("undo", 0), ("undo-2", 0), ("archive", 1), ("archive-progress", 1)],
)
def test_every_rewind_restores_the_node_it_continues_from(
    monkeypatch, boot, rule, seed
):
    """The loaded snapshot must be exactly what playing to that node produces, also
    after the archive has swapped a state for one with a shorter route."""
    loads: list[tuple[int, bytes]] = []

    class Recorder(LibbetEnv):
        spent = 0

        def step(self, action):
            step = super().step(action)
            self.spent += step.frames
            return step

        def load(self, state):
            loads.append((self.spent, state))
            super().load(state)

    monkeypatch.setattr("rewind_tree.search.LibbetEnv", Recorder)
    monkeypatch.setattr("rewind_tree.search.EXPLORE_MOVES", 10)  # rewind often
    result = search(rule, floor=2, seed=seed, budget=2000)
    assert len(loads) == result.rewinds > 0

    checked = 0
    ends = [spent for spent, _ in loads[1:]] + [result.frames]
    for (spent, state), end in zip(loads, ends, strict=True):
        after = [node for node in result.nodes if spent < node.spent <= end]
        if not after:
            continue  # only blocked moves were tried from this snapshot
        env = boot(2, seed)
        for action in result.inputs(after[0].parent):
            env.step(action)
        played = env.ram_hash()
        env.load(state)
        assert env.ram_hash() == played
        checked += 1
    assert checked


@pytest.mark.parametrize(("rule", "best"), [("undo", 0), ("none", 1)])
def test_a_point_made_by_the_fatal_move(monkeypatch, rule, best):
    """It counts in normal play, which keeps the score, but not where the attempt
    ends. On this floor, jumping left at once scores a point and falls."""

    class JumpLeft:
        def __init__(self, seed):
            pass

        def randrange(self, stop):
            return ACTION_NAMES.index("jump left")

    monkeypatch.setattr("rewind_tree.search.random.Random", JumpLeft)
    result = search(rule, floor=2, seed=0, budget=1)
    assert [(node.kind, node.score) for node in result.nodes] == [
        ("start", 0),
        ("fell", 1),
    ]
    assert result.best_score == best


@pytest.mark.parametrize("core", ["pyboy", "rust"])
def test_a_seed_below_zero_is_refused(core):
    """The Rust core would run for hours: it cannot wait less than no time."""
    with pytest.raises(BadInput, match="-600"):
        search("undo", seed=-600, core=core)


def test_an_unknown_rule_is_rejected():
    with pytest.raises(ValueError, match="unknown rule"):
        search("cheat")


# --- Replaying a winning route ---------------------------------------------------


# An archive route is replayed in test_export.py, which needs such a run anyway.
@pytest.mark.parametrize(("rule", "seed"), [("none", 23), ("undo", 60)])
def test_a_winning_route_replays_from_power_on(rule, seed):
    result = search(rule, floor=1, seed=seed, budget=6500)
    assert result.won
    assert result.falls or result.rewinds
    assert replay(result)
    # And replay does compare something.
    assert not replay(replace(result, final_hash="0" * 64))
    late = replace(result.nodes[-1], route_frames=result.nodes[-1].route_frames + 1)
    assert not replay(replace(result, nodes=[*result.nodes[:-1], late]))


def test_a_lost_run_cannot_be_replayed(run):
    assert not run("restart").won
    with pytest.raises(ValueError, match="winning run"):
        replay(run("restart"))


# --- Choosing the emulator -------------------------------------------------------


def test_auto_takes_rust_only_if_it_is_built(monkeypatch, tmp_path):
    built = library_path()
    monkeypatch.delenv("REWIND_GB_LIB", raising=False)
    monkeypatch.setattr("rewind_tree.rust_core.CORE", tmp_path)
    monkeypatch.setattr("rewind_tree.rust_core._library", None)  # forget it if loaded
    assert pick_core("auto") == "pyboy"
    with pytest.raises(NotBuilt, match="cargo build"):
        search("undo", floor=0, core="rust")
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path / "library"))
    with pytest.raises(NotBuilt, match="REWIND_GB_LIB names"):
        pick_core("auto")
    assert pick_core("pyboy") == "pyboy"
    if built.is_file():
        monkeypatch.setenv("REWIND_GB_LIB", str(built))
        assert pick_core("auto") == "rust"
    with pytest.raises(ValueError, match="unknown core"):
        pick_core("fast")


@built
@pytest.mark.parametrize("rule", RULES)
def test_both_emulators_grow_the_same_tree(run, rule):
    rust = search(rule, floor=2, seed=0, budget=BUDGET, core="rust")
    assert (rust.core, run(rule).core) == ("rust", "pyboy")
    ignored = {"core": "", "final_hash": ""}
    assert outcome(replace(rust, **ignored)) == outcome(replace(run(rule), **ignored))


@built
def test_pyboy_confirms_a_route_that_rust_found(monkeypatch):
    result = search("undo-2", floor=1, seed=60, budget=6500, core="rust")
    assert result.won and result.rewinds
    assert replay(result)
    assert replay(result, "pyboy")
    middle = result.path(len(result.nodes) - 1)[3]
    wrong = list(result.nodes)
    wrong[middle] = replace(wrong[middle], score=wrong[middle].score + 1)
    assert not replay(replace(result, nodes=wrong), "pyboy")
    # And it really was PyBoy: without it, only the Rust replay still works.
    monkeypatch.setattr("rewind_tree.search.LibbetEnv", None)
    assert replay(result)
    with pytest.raises(TypeError):
        replay(result, "pyboy")
