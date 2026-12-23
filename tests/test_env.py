from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass

import pytest
from libbet_rules import HOLE, Floor

from rewind_tree.env import (
    ACTIONS,
    FALL_ANIMATION,
    MAX_SCORE,
    READY_FRAMES,
    ROM,
    LibbetEnv,
    Obs,
    Step,
)

FLOORS_WITH_A_HOLE = [(2, 0), (2, 7), (2, 8), (2, 10)]
WALKS = {  # floor, seed, flawless, the kinds of step this walk must contain
    "2x2": (0, 0, True, {"moved", "blocked", "won"}),
    "2x7": (1, 0, True, {"moved", "blocked", "won"}),
    "4x4-flawless": (2, 0, True, {"moved", "blocked", "fell"}),
    "4x4-normal": (2, 0, False, {"moved", "blocked", "fell"}),
    "4x4-normal-other-seed": (2, 2, False, {"moved", "blocked", "fell"}),
}


# --- Determinism ---------------------------------------------------------------


def test_same_floor_and_seed_start_from_identical_memory(boot):
    known = boot(2, 0)
    again = LibbetEnv(2, 0)
    try:
        assert again.start_obs == known.start_obs
        assert again.ram_hash() == known.ram_hash()
    finally:
        again.close()


def test_different_seeds_give_different_layouts(boot):
    layouts = {boot(2, seed).start_obs.tiles for seed in (0, 1, 2)}
    assert len(layouts) == 3


def test_a_restored_snapshot_replays_to_identical_memory(boot):
    env = boot(2, 0, flawless=False)
    rng = random.Random(1)
    for _ in range(40):
        env.step(rng.randrange(len(ACTIONS)))
    snapshot, at_snapshot = env.save(), env.ram_hash()
    route = [rng.randrange(len(ACTIONS)) for _ in range(60)]

    def play() -> list[tuple[Step, str]]:
        return [(env.step(action), env.ram_hash()) for action in route]

    first = play()
    assert env.ram_hash() != at_snapshot
    env.load(snapshot)
    assert env.ram_hash() == at_snapshot
    assert play() == first


# --- The wrapper against an independent copy of the rules ------------------------


@dataclass(frozen=True)
class Tried:
    before: Obs
    action: int
    expected_kind: str
    expected: Obs
    step: Step


@pytest.fixture(scope="module", params=WALKS)
def walk(request, boot) -> list[Tried]:
    """A long random walk, with the rules' prediction for every move."""
    floor, seed, flawless, must_contain = WALKS[request.param]
    env = boot(floor, seed, flawless)
    rng = random.Random(7)
    tried = []
    for _ in range(400):
        before, rules = env.observe(), Floor.read(env)
        action = rng.randrange(len(ACTIONS))
        kind = rules.play(action)
        expected = Obs(
            rules.x,
            rules.y,
            rules.score,
            rules.max_score,
            rules.exit_open,
            bytes(rules.tiles),
        )
        step = env.step(action)
        tried.append(Tried(before, action, kind, expected, step))
        if step.kind == "won" or (flawless and step.kind == "fell"):
            env.load(env.start)
    # A kind of step that never came up would not have been checked.
    assert {t.expected_kind for t in tried} == must_contain
    return tried


def test_every_move_ends_the_way_the_rules_say(walk):
    wrong = [
        (index, ACTIONS[t.action], t.expected_kind, t.step.kind)
        for index, t in enumerate(walk)
        if t.step.kind != t.expected_kind
    ]
    assert wrong == []


def test_every_move_scores_what_the_rules_say(walk):
    wrong = [
        (
            index,
            ACTIONS[t.action],
            t.expected.score - t.before.score,
            t.step.obs.score - t.before.score,
        )
        for index, t in enumerate(walk)
        if t.step.obs.score != t.expected.score
    ]
    assert wrong == []
    assert any(t.step.obs.score > t.before.score for t in walk)


def test_every_move_leaves_the_floor_as_the_rules_say(walk):
    wrong = [index for index, t in enumerate(walk) if t.step.obs != t.expected]
    assert wrong == []


def test_blocked_moves_change_nothing(walk):
    for t in walk:
        if t.step.kind == "blocked":
            assert t.step.obs == t.before


def test_legal_moves_change_position(walk):
    for t in walk:
        if t.step.kind == "moved":
            assert (t.step.obs.x, t.step.obs.y) != (t.before.x, t.before.y)


def test_score_never_drops_and_rises_by_at_most_one(walk):
    assert {t.step.obs.score - t.before.score for t in walk} == {0, 1}


def test_moves_right_after_a_jump_are_obeyed(boot):
    """Regression: with the wrong ready frames, the first press after a jump was
    lost and a legal move was reported as blocked."""
    env = boot(2, 0)
    rng = random.Random(3)
    jumps, wrong = 0, []
    while jumps < 15:
        rules = Floor.read(env)
        safe_jumps = [
            action
            for action, (_, jump) in enumerate(ACTIONS)
            if jump
            and (target := rules.destination(action))
            and not rules.tiles[8 * target[1] + target[0]] & HOLE
        ]
        if not safe_jumps:
            if env.step(rng.randrange(4)).kind in ("fell", "won"):
                env.load(env.start)
            continue
        jumps += 1
        jumped = env.step(rng.choice(safe_jumps))
        if jumped.kind != "moved":
            wrong.append((jumps, "jump", jumped.kind))
        landed = env.save()
        for action in range(len(ACTIONS)):
            env.load(landed)
            expected = Floor.read(env).play(action)
            got = env.step(action).kind
            if got != expected:
                wrong.append((jumps, ACTIONS[action], expected, got))
        env.load(landed)
        if env.step(rng.randrange(len(ACTIONS))).kind in ("fell", "won"):
            env.load(env.start)
    assert wrong == []


# --- Falling -------------------------------------------------------------------


def ways_into_a_hole(env: LibbetEnv, scoring: bool) -> list[list[int]]:
    """Shortest hole-free route to each tile, then a legal move into a hole."""
    floor = Floor.read(env)
    routes: dict[tuple[int, int], list[int]] = {(floor.x, floor.y): []}
    queue, found = deque(routes), []
    while queue:
        here = queue.popleft()
        floor.x, floor.y = here
        for action in range(len(ACTIONS)):
            target = floor.destination(action)
            if target is None:
                continue
            tile = floor.tiles[8 * target[1] + target[0]]
            if tile & HOLE:
                gain = (tile - floor.tiles[8 * here[1] + here[0]]) % 4
                if gain or not scoring:
                    found.append([*routes[here], action])
            elif target not in routes:
                routes[target] = [*routes[here], action]
                queue.append(target)
    return found


@pytest.mark.parametrize("flawless", [True, False], ids=["flawless", "normal"])
@pytest.mark.parametrize(("floor", "seed"), FLOORS_WITH_A_HOLE)
def test_moving_onto_a_hole_is_a_fall(boot, floor, seed, flawless):
    routes = ways_into_a_hole(boot(floor, seed, flawless), scoring=False)
    assert routes
    for route in routes:
        env = boot(floor, seed, flawless)
        kinds = [env.step(action).kind for action in route]
        assert kinds == ["moved"] * (len(route) - 1) + ["fell"]


@pytest.mark.parametrize(("floor", "seed"), FLOORS_WITH_A_HOLE)
def test_normal_play_returns_to_the_entrance_with_the_score(boot, floor, seed):
    env = boot(floor, seed, flawless=False)
    entrance = (env.start_obs.x, env.start_obs.y)
    routes = ways_into_a_hole(env, scoring=True)
    assert routes
    for route in routes:
        env = boot(floor, seed, flawless=False)
        for action in route[:-1]:
            env.step(action)
        score = env.observe().score
        after = env.step(route[-1]).obs
        assert (after.x, after.y) == entrance
        assert after.score == score + 1
        # The game must be ready again: the next move obeys the rules.
        back = env.save()
        for action in range(len(ACTIONS)):
            env.load(back)
            expected = Floor.read(env).play(action)
            assert env.step(action).kind == expected


@pytest.mark.parametrize("flawless", [True, False], ids=["flawless", "normal"])
@pytest.mark.parametrize(("floor", "seed"), FLOORS_WITH_A_HOLE)
def test_final_point_on_a_hole_clears_the_floor(boot, floor, seed, flawless):
    """The game's "Sink it": such a move wins the floor, it does not lose it."""
    routes = ways_into_a_hole(boot(floor, seed, flawless), scoring=True)
    assert routes
    for route in routes:
        env = boot(floor, seed, flawless)
        for action in route[:-1]:
            env.step(action)
        env.gb.memory[MAX_SCORE] = env.observe().score + 1
        step = env.step(route[-1])
        assert step.obs.score == step.obs.max_score
        assert step.kind == "won"


# --- Which floors can be cleared --------------------------------------------------

LAYOUTS = [(0, 0), (0, 1), (1, 0), (1, 23), (1, 60)]
LAYOUTS += [(2, seed) for seed in (0, 1, 2, 7, 8, 10, 16, 18)]


@pytest.mark.parametrize(("floor", "seed"), LAYOUTS)
def test_possible_tracks_agree_with_the_game_and_the_rules(boot, floor, seed):
    env = boot(floor, seed)
    start = env.start_obs
    assert start.possible_tracks(falling=True) == start.max_score

    # Walk everywhere that can be walked without falling, noting each track.
    rules = Floor.read(env)
    seen, queue, tracks = {(rules.x, rules.y)}, deque([(rules.x, rules.y)]), set()
    while queue:
        here = queue.popleft()
        rules.x, rules.y = here
        shade = rules.tiles[8 * here[1] + here[0]]
        for action in range(len(ACTIONS)):
            target = rules.destination(action)
            if target is None:
                continue
            tile = rules.tiles[8 * target[1] + target[0]]
            if tile & HOLE:
                continue
            if (tile - shade) % 4 == 1:
                tracks.add((here, action % 4))
            if target not in seen:
                seen.add(target)
                queue.append(target)
    assert start.possible_tracks(falling=False) == len(tracks)
    assert start.clearable_without_falls == (len(tracks) / start.max_score >= 0.9)


# --- The ROM ---------------------------------------------------------------------


def test_animation_constants_match_the_roms_table():
    """Two bytes per frame. Byte 0 bit 6: a move can begin here. Byte 1 bit 6:
    the fall back to the entrance starts here (rolling.z80, Libbet_framelist)."""
    table = ROM.read_bytes()[0x1D54 : 0x1D54 + 2 * 35]
    ready = [frame for frame in range(35) if table[2 * frame] & 0x40]
    assert set(ready) == READY_FRAMES
    (fall,) = [frame for frame in range(35) if table[2 * frame + 1] & 0x40]
    assert FALL_ANIMATION == range(fall, min(f for f in ready if f > fall))


def test_a_different_rom_is_rejected(tmp_path):
    data = bytearray(ROM.read_bytes())
    data[0x4000] ^= 1
    other = tmp_path / "other.gb"
    other.write_bytes(data)
    with pytest.raises(ValueError, match="not Libbet v0.08"):
        LibbetEnv(rom=other)
