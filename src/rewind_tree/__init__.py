"""Search a handheld game by rewinding, and show every attempt as a tree."""

from __future__ import annotations

import argparse
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

__version__ = "0.1.0"

# PyBoy's screen library says this on every start. It is no problem of the user's.
warnings.filterwarnings("ignore", "Using SDL2 binaries from pysdl2-dll", UserWarning)


def working_folder(package: Path) -> Path:
    """Where `runs/`, `cores/` and `roms/` with your own games are.

    In a copy of the repository that is the repository. Once the package has been
    installed it is the current folder, as nothing of yours belongs in site-packages.
    """
    project = package.parent.parent
    if package.parent.name == "src" and (project / "pyproject.toml").is_file():
        return project
    return Path.cwd()


ROOT = working_folder(Path(__file__).resolve().parent)


# --- What the user gives a command ------------------------------------------------


class BadInput(ValueError):
    """The user asked for something that cannot work. The message says what."""


def whole(least: int, most: int | None = None) -> Callable[[str], int]:
    """An argparse type: a whole number from `least` to `most`."""

    def read(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is no whole number") from None
        if value < least or (most is not None and value > most):
            limit = f"at least {least}" if most is None else f"{least} to {most:,}"
            raise argparse.ArgumentTypeError(f"must be {limit}, not {value}")
        return value

    return read


# Windows cannot wait for more processes than this.
worker_count = whole(1, 61 if sys.platform == "win32" else None)
seed_number = whole(0, 1_000_000)  # the game waits this many frames before it starts


def new_file(text: str) -> Path:
    """An argparse type: a file to write."""
    path = Path(text)
    if path.is_dir():
        raise argparse.ArgumentTypeError(f"{text} is a folder; add a file name")
    return path


def run_command(command: Callable[[], int | None]) -> int:
    """The exit code of a command. Bad input gives its message and 2."""
    try:
        return command() or 0
    except BadInput as error:
        print(error, file=sys.stderr)
        return 2
