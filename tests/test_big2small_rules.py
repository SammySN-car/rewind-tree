"""The rules of Big2Small, on made-up boards and against the real game.

Only the tests at the end need the ROM.
"""

from __future__ import annotations

import random

import pytest

from rewind_tree.big2small import Big2SmallEnv
from rewind_tree.big2small_rom import (
    ACTIONS,
    ANIMAL_AT,
    CAUGHT,
    CELLS,
    ELEPHANT,
    GOAT,
    MOUSE,
    PUZZLE_SIZE,
    PUZZLES,
    ROM,
)
from rewind_tree.big2small_rules import Rules

UP, DOWN, RIGHT, LEFT = range(4)
AWAY = (0x0F, 0x1F, 0x2F)  # cells of animals that are not on the board
MIDDLE = 0x40  # the first cell of the row on which most of these tests play

needs_rom = pytest.mark.skipif(not ROM.exists(), reason="needs the Big2Small ROM")


def board(terrain=None, elephant=AWAY[0], goat=AWAY[1], mouse=AWAY[2]) -> Rules:
    """An open board, except for the bytes given as {cell number: byte}."""
    block = bytearray(PUZZLE_SIZE)
    for at, value in (terrain or {}).items():
        block[at] = value
    for at, cell in zip(ANIMAL_AT, (elephant, goat, mouse), strict=True):
        block[at] = cell
    return Rules.from_block(block)


def alone(animal: int, cell: int, terrain=None) -> Rules:
    cells = list(AWAY)
    cells[animal] = cell
    return board(terrain, *cells)


def play(rules: Rules, animal: int, way: int, state: int | None = None):
    state = rules.start if state is None else state
    return rules.move(state, ACTIONS.index((animal, way)))


def end(rules: Rules, animal: int, way: int) -> tuple[int, str]:
    """Where the animal stops, and the kind of move, from the start."""
    state, kind = play(rules, animal, way)
    return rules.cells(state)[animal], kind


def terrain_of(rules: Rules, state: int, cell: int) -> int:
    return rules.key(state)[3][CELLS.index(cell)]


# --- Made-up boards ---------------------------------------------------------------


@pytest.mark.parametrize("animal", range(3))
def test_an_animal_slides_to_the_edge(animal):
    ends = [end(alone(animal, 0x44), animal, way) for way in range(4)]
    assert ends == [(cell, "moved") for cell in (0x04, 0x84, 0x49, 0x40)]


@pytest.mark.parametrize("animal", range(3))
def test_a_wall_stops_everyone(animal):
    rules = alone(animal, 0x40, {0x44: 56})
    assert end(rules, animal, RIGHT) == (0x43, "moved")


def test_a_move_that_goes_nowhere_is_refused():
    rules = board({0x41: 99}, elephant=0x40, goat=0x50)
    for way in (UP, DOWN, RIGHT, LEFT):
        state, kind = play(rules, ELEPHANT, way)
        assert (state == rules.start) == (kind == "blocked") == (way != UP)


def test_an_animal_that_is_not_there_cannot_move():
    rules = alone(GOAT, 0x40)
    assert play(rules, MOUSE, RIGHT) == (rules.start, "blocked")


def test_animals_stop_one_another():
    rules = board({}, elephant=0x40, goat=0x45)
    assert end(rules, ELEPHANT, RIGHT) == (0x44, "moved")
    state, _ = play(rules, GOAT, LEFT)
    assert rules.cells(state)[GOAT] == 0x41
    # The same slide again, once the other animal has gone.
    state, _ = play(rules, ELEPHANT, UP, state)
    state, _ = play(rules, GOAT, LEFT, state)
    assert rules.cells(state)[GOAT] == 0x40


@pytest.mark.parametrize("terrain", [1, 7, 8, 9, 10, 11, 12, 13])
@pytest.mark.parametrize("animal", range(3))
def test_low_numbers_are_open_floor(animal, terrain):
    rules = alone(animal, 0x40, {0x44: terrain})
    assert end(rules, animal, RIGHT) == (0x49, "moved")


@pytest.mark.parametrize("water", [26, 52])
def test_only_the_goat_jumps_over_water(water):
    river = {0x44: water}
    assert end(alone(ELEPHANT, 0x40, river), ELEPHANT, RIGHT)[0] == 0x43
    assert end(alone(GOAT, 0x40, river), GOAT, RIGHT)[0] == 0x49
    assert end(alone(MOUSE, 0x40, river), MOUSE, RIGHT)[0] == 0x43


def test_the_goat_needs_a_place_to_land():
    for behind in ({0x45: 30}, {0x45: 60}, {0x45: 54}):
        rules = alone(GOAT, 0x40, {0x44: 30, **behind})
        assert end(rules, GOAT, RIGHT)[0] == 0x43
    assert end(alone(GOAT, 0x40, {0x49: 30}), GOAT, RIGHT)[0] == 0x48
    assert end(board({0x44: 30}, goat=0x40, mouse=0x45), GOAT, RIGHT)[0] == 0x43
    assert end(alone(GOAT, 0x10, {0x00: 30}), GOAT, UP) == (0x10, "blocked")


def test_the_goat_can_start_with_a_jump_and_jump_twice():
    rules = alone(GOAT, 0x40, {0x41: 30, 0x43: 30})
    assert end(rules, GOAT, RIGHT)[0] == 0x49


def test_the_place_where_the_goat_lands_counts():
    assert end(alone(GOAT, 0x40, {0x44: 30, 0x45: 18}), GOAT, RIGHT)[0] == 0x05
    rules = alone(GOAT, 0x40, {0x44: 30, 0x45: 14})
    state, _ = play(rules, GOAT, RIGHT)
    assert terrain_of(rules, state, 0x45) == 8
    rules = alone(GOAT, 0x40, {0x44: 30, 0x45: 23, 0x4E: 0x14})
    assert end(rules, GOAT, RIGHT)[0] == 0x19


@pytest.mark.parametrize("hole", [53, 54, 55])
def test_only_the_mouse_goes_through_a_mouse_hole(hole):
    ends = [end(alone(n, 0x40, {0x44: hole}), n, RIGHT)[0] for n in range(3)]
    assert ends == [0x43, 0x43, 0x49]


def test_only_the_goat_eats_a_bush():
    bush = {0x44: 14}
    assert end(alone(ELEPHANT, 0x40, bush), ELEPHANT, RIGHT)[0] == 0x43
    assert end(alone(MOUSE, 0x40, bush), MOUSE, RIGHT)[0] == 0x43
    rules = board(bush, elephant=0x50, goat=0x40)
    state, kind = play(rules, GOAT, RIGHT)
    assert (rules.cells(state)[GOAT], kind) == (0x49, "moved")
    assert terrain_of(rules, state, 0x44) == 8
    state, _ = play(rules, ELEPHANT, UP, state)  # the row is open now
    state, _ = play(rules, ELEPHANT, DOWN, state)
    assert rules.cells(state)[ELEPHANT] == 0x80


@pytest.mark.parametrize("animal", range(3))
def test_arrows_turn_everyone(animal):
    for arrow, cell in ((18, 0x04), (19, 0x84), (20, 0x49), (21, 0x40)):
        assert end(alone(animal, 0x41, {0x44: arrow}), animal, RIGHT)[0] == cell


def test_an_arrow_does_nothing_to_an_animal_that_starts_on_it():
    assert end(alone(GOAT, 0x44, {0x44: 18}), GOAT, RIGHT)[0] == 0x49


@pytest.mark.parametrize(
    ("teleporter", "animal", "column"),
    [(22, ELEPHANT, 15), (23, GOAT, 14), (24, MOUSE, 14), (25, MOUSE, 15)],
)
def test_a_teleporter_takes_one_kind_of_animal(teleporter, animal, column):
    terrain = {0x44: teleporter, 0x4E: 0x74, 0x4F: 0x74, 0x40 + column: 0x14}
    for n in range(3):
        cell = 0x19 if n == animal else 0x49
        assert end(alone(n, 0x40, terrain), n, RIGHT) == (cell, "moved")


def test_a_teleporter_with_an_animal_on_its_exit_is_only_floor():
    rules = board({0x44: 23, 0x4E: 0x14}, goat=0x40, mouse=0x14)
    assert end(rules, GOAT, RIGHT)[0] == 0x49
    rules = board({0x44: 23, 0x4E: 0x14}, goat=0x40, mouse=0x15)
    assert end(rules, GOAT, RIGHT)[0] == 0x14


def test_an_animal_can_meet_both_others_in_one_slide():
    """The first keeps the teleporter from working, and so sends it to the second."""
    rules = board({0x44: 23, 0x4E: 0x14}, elephant=0x47, goat=0x40, mouse=0x14)
    assert end(rules, GOAT, RIGHT) == (0x46, "moved")


def test_the_terrain_of_an_exit_has_no_effect():
    for terrain in (14, 18, 23, 30, 60):
        rules = alone(GOAT, 0x40, {0x44: 23, 0x4E: 0x14, 0x14: terrain, 0x1E: 0x70})
        state, _ = play(rules, GOAT, RIGHT)
        assert rules.cells(state)[GOAT] == 0x19
        assert terrain_of(rules, state, 0x14) == terrain


def test_an_elephant_pushes_a_pipe_there_and_back():
    rules = board({0x44: 16, 0x45: 60}, elephant=0x40, goat=0x53)
    state, kind = play(rules, ELEPHANT, RIGHT)
    assert (rules.cells(state)[ELEPHANT], kind) == (0x44, "moved")
    assert [terrain_of(rules, state, cell) for cell in range(0x44, 0x47)] == [0, 60, 17]
    for way, cell in ((UP, 0x04), (RIGHT, 0x09), (DOWN, 0x89), (LEFT, 0x80)):
        state, _ = play(rules, ELEPHANT, way, state)
        assert rules.cells(state)[ELEPHANT] == cell

    rules = alone(ELEPHANT, 0x49, {0x46: 17, 0x45: 60})
    state, _ = play(rules, ELEPHANT, LEFT)
    assert rules.cells(state)[ELEPHANT] == 0x46
    assert [terrain_of(rules, state, cell) for cell in range(0x44, 0x47)] == [16, 60, 0]


def test_a_pipe_only_yields_to_an_elephant_at_its_end():
    for animal, terrain in ((GOAT, 16), (MOUSE, 16), (ELEPHANT, 17)):
        rules = alone(animal, 0x40, {0x44: terrain})
        assert end(rules, animal, RIGHT)[0] == 0x43
    assert end(alone(ELEPHANT, 0x49, {0x44: 16}), ELEPHANT, LEFT)[0] == 0x45
    for terrain in (16, 17):
        assert end(alone(ELEPHANT, 0x04, {0x44: terrain}), ELEPHANT, DOWN)[0] == 0x34


def test_an_animal_on_the_far_side_keeps_a_pipe_in_place():
    pipe = {0x44: 16, 0x45: 60}
    rules = board(pipe, elephant=0x40, goat=0x46)
    assert end(rules, ELEPHANT, RIGHT) == (0x43, "moved")
    rules = board(pipe, elephant=0x43, mouse=0x46)
    assert play(rules, ELEPHANT, RIGHT) == (rules.start, "blocked")


def test_a_trap_catches_the_mouse_and_only_the_mouse():
    trap = {0x44: 15}
    for animal in (ELEPHANT, GOAT):
        rules = alone(animal, 0x40, trap)
        state, kind = play(rules, animal, RIGHT)
        assert (rules.cells(state)[animal], kind) == (0x49, "moved")
        assert terrain_of(rules, state, 0x44) == 15
    rules = alone(MOUSE, 0x40, trap)
    state, kind = play(rules, MOUSE, RIGHT)
    assert (rules.cells(state)[MOUSE], kind) == (CAUGHT, "caught")
    assert terrain_of(rules, state, 0x44) == 0
    assert play(rules, MOUSE, LEFT, state) == (state, "blocked")


def test_the_puzzle_is_solved_when_all_stop_on_their_food():
    food = {0x49: 11, 0x50: 12, 0x60: 13}
    rules = board(food, elephant=0x40, goat=0x50, mouse=0x60)
    assert rules.on_food(rules.start) == 2
    state, kind = play(rules, ELEPHANT, RIGHT)
    assert (rules.on_food(state), kind) == (3, "solved")
    rules = board(food, elephant=0x40, goat=0x51, mouse=0x60)
    state, kind = play(rules, ELEPHANT, RIGHT)
    assert (rules.on_food(state), kind) == (2, "moved")
    rules = board({**food, 0x48: 11, 0x49: 0}, elephant=0x40, goat=0x50, mouse=0x60)
    assert play(rules, ELEPHANT, RIGHT)[1] == "moved"  # only passed its food


def test_an_animal_outside_the_puzzle_counts_as_fed_but_a_caught_mouse_does_not():
    rules = board({0x49: 11, 0x1B: 12, 0x2B: 13}, 0x40, 0x1B, 0x2B)
    assert rules.on_food(rules.start) == 2
    assert play(rules, ELEPHANT, RIGHT)[1] == "solved"
    rules = board({0x49: 11, 0x1B: 12, 0x64: 15}, 0x40, 0x1B, 0x60)
    state, _ = play(rules, MOUSE, RIGHT)
    state, kind = play(rules, ELEPHANT, RIGHT, state)
    assert (rules.on_food(state), kind) == (2, "moved")


def test_a_move_without_end_is_an_error():
    square = {0x44: 19, 0x64: 21, 0x62: 18, 0x42: 20}
    with pytest.raises(RuntimeError):
        play(alone(GOAT, 0x40, square), GOAT, RIGHT)
    # It does end if another animal is in the way.
    assert end(board(square, goat=0x40, mouse=0x52), GOAT, RIGHT) == (0x62, "moved")


def test_states_are_numbers_that_fit_in_64_bits():
    changing = {cell: 14 for cell in range(0x20, 0x2A)}
    rules = board({**changing, 0x44: 16, 0x74: 17}, goat=0x89, elephant=0x40)
    state, _ = play(rules, ELEPHANT, RIGHT)
    assert 0 <= rules.start != state < 2**63
    with pytest.raises(ValueError):
        board({cell: 14 for cell in CELLS})


def test_a_block_has_a_fixed_size_and_holds_the_par():
    assert board({0x7A: 0x23, 0x7B: 0x01}).par == 123
    with pytest.raises(ValueError):
        Rules.from_block(bytes(12))


# --- Against the real game --------------------------------------------------------


@needs_rom
def test_puzzles_come_from_the_rom():
    assert [Rules(puzzle).par for puzzle in (0, 1, 39)] == [3, 6, 97]
    for puzzle in (-1, PUZZLES):
        with pytest.raises(ValueError):
            Rules(puzzle)


# Between them, these puzzles have every kind of terrain.
@needs_rom
@pytest.mark.parametrize("puzzle", [0, 23, 31, 34, 36, 39])
def test_the_rules_agree_with_the_real_game(puzzle):
    env, rules, rng = Big2SmallEnv(puzzle), Rules(puzzle), random.Random(puzzle)
    try:
        state = rules.start
        assert rules.key(state) == env.key
        for _ in range(60):
            action = rng.randrange(len(ACTIONS))
            step = env.step(action)
            state, kind = rules.move(state, action)
            assert (rules.key(state), kind) == (step.key, step.kind)
            # After a catch the game can refuse one move that the rules allow; see
            # the note at the top of big2small_rules.py.
            if kind in ("solved", "caught"):
                env.load(env.start)
                state = rules.start
    finally:
        env.close()
