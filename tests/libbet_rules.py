"""Libbet's rules in plain Python, to check the emulator wrapper against.

Written from the game's published v0.08 source (floormodel.z80, main.z80), not
from rewind_tree, so an error in the wrapper cannot hide here as well.
"""

from __future__ import annotations

from dataclasses import dataclass

HOLE = 0x04
ENTERED = 0x08
# Same order as the wrapper's actions: roll R, L, U, D, then jump R, L, U, D.
OFFSETS = (
    (1, 0),
    (-1, 0),
    (0, -1),
    (0, 1),
    (2, 0),
    (-2, 0),
    (0, -2),
    (0, 2),
)
ROLL_UP = 2


@dataclass
class Floor:
    width: int
    height: int
    tiles: bytearray  # always 8 per row
    x: int
    y: int
    score: int
    max_score: int
    exit_x: int
    exit_open: bool

    @classmethod
    def read(cls, env) -> Floor:
        memory = env.gb.memory
        return cls(
            width=memory[0xC4E8],
            height=memory[0xC4E9],
            tiles=bytearray(memory[0xC4A8:0xC4E8]),
            x=memory[0xC4EA],
            y=memory[0xC4EB],
            score=memory[0xC4ED],
            max_score=memory[0xC4EC],
            exit_x=memory[0xC4EE],
            exit_open=bool(memory[0xC4EF]),
        )

    def destination(self, action: int) -> tuple[int, int] | None:
        """is_valid_move: where the move lands, or None if it is not allowed."""
        dx, dy = OFFSETS[action]
        x, y = self.x + dx, self.y + dy
        if not (0 <= x < self.width and 0 <= y < self.height):
            return None
        shade_change = (self.tiles[8 * y + x] - self.tiles[8 * self.y + self.x]) % 4
        return (x, y) if shade_change < 2 else None

    def leaves(self, action: int) -> bool:
        """check_exitable_cell: a roll up through the open door."""
        return (
            action == ROLL_UP
            and self.y == 0
            and self.exit_open
            and (self.height >= 8 or self.x == self.exit_x)
        )

    def play(self, action: int) -> str:
        """try_move plus the dead-end check in the main loop."""
        target = self.destination(action)
        if target is None:
            if self.leaves(action):
                self.y = 0xFF
                return "won"
            return "blocked"

        source, landed = 8 * self.y + self.x, 8 * target[1] + target[0]
        perfect = False
        if (self.tiles[landed] - self.tiles[source]) % 4 == 1:
            track = 0x10 << (action % 4)  # one point per tile and direction
            if not self.tiles[source] & track:
                self.tiles[source] |= track
                self.score += 1
                perfect = self.score == self.max_score
            self.tiles[landed] |= ENTERED
        if 10 * self.score >= 9 * self.max_score:
            self.exit_open = True
        self.x, self.y = target

        if not self.tiles[landed] & HOLE:
            return "moved"
        if perfect:  # "Sink it": the final point on a trap door clears the floor
            self.y = 0xFF
            return "won"
        self.tiles[landed] |= ENTERED
        self.x, self.y = self.width // 2, self.height - 1  # cursor_to_home
        return "fell"
