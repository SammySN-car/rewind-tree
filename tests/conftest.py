from __future__ import annotations

import pytest

from rewind_tree.env import LibbetEnv


@pytest.fixture(scope="session")
def boot():
    """Return a booted floor, rewound to its start. Each is only booted once."""
    booted: dict[tuple[int, int, bool], LibbetEnv] = {}

    def get(floor: int, seed: int, flawless: bool = True) -> LibbetEnv:
        key = (floor, seed, flawless)
        if key not in booted:
            booted[key] = LibbetEnv(floor, seed, flawless=flawless)
        env = booted[key]
        env.load(env.start)
        return env

    yield get
    for env in booted.values():
        env.close()
