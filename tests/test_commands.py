"""What every command does with bad input, and where it looks for and puts files."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import rewind_tree
from rewind_tree import big2small_study, cli, learn_study, play_tree, working_folder
from rewind_tree.env import ROM

MAINS = {
    "rewind-tree": cli.main,
    "learn_study": learn_study.main,
    "big2small_study": big2small_study.main,
    "play_tree": play_tree.main,
}
PACKAGE = Path(rewind_tree.__file__).parent
RESULTS = PACKAGE.parents[1] / "docs" / "results"


def errors(capsys, command: str) -> str:
    """What a command that ends with code 2 says, without the usage that argparse
    prints first."""
    name, *arguments = command.split()
    try:
        code = MAINS[name](arguments)
    except SystemExit as stopped:
        code = stopped.code
    text = capsys.readouterr().err
    assert code == 2, text
    return text


@pytest.mark.parametrize(
    ("command", "says"),
    [
        ("rewind-tree tree --seed -600", "--seed: must be 0 to 1,000,000, not -600"),
        ("rewind-tree tree --seed one", "--seed: 'one' is no whole number"),
        ("rewind-tree tree --frames 0", "--frames: must be at least 1, not 0"),
        ("rewind-tree tree --out .", "--out: . is a folder"),
        ("rewind-tree study --seeds 0", "--seeds: must be at least 1, not 0"),
        ("rewind-tree study --frames 0", "--frames: must be at least 1, not 0"),
        ("rewind-tree study --workers 0", "--workers: must be"),
        ("rewind-tree study --first-seed -1", "--first-seed: must be 0 to 255"),
        ("rewind-tree compare nothing.csv", "cannot read nothing.csv"),
        ("rewind-tree compare a.csv --workers 0", "--workers: must be"),
        ("rewind-tree compare a.csv --confirm -1", "--confirm: must be"),
        ("learn_study --workers 0", "--workers: must be"),
        ("learn_study --read nothing.csv", "cannot read nothing.csv"),
        ("big2small_study run --seeds 0", "--seeds: must be at least 1, not 0"),
        ("big2small_study run --workers 0", "--workers: must be"),
        ("big2small_study run --puzzles 40", "--puzzles: must be 0 to 39, not 40"),
        ("big2small_study summary --out nothing.csv", "cannot read nothing.csv"),
        ("play_tree no-such-session", "there is no play session"),
    ],
)
def test_bad_input_is_explained_in_a_line(capsys, command, says):
    assert says in errors(capsys, command)


@pytest.mark.parametrize(
    "command",
    ["rewind-tree compare", "learn_study --read", "big2small_study summary --out"],
)
def test_a_file_that_holds_no_such_results_is_explained(capsys, tmp_path, command):
    def said(text: bytes) -> str:
        path = tmp_path / "file.csv"
        path.write_bytes(text)
        return errors(capsys, f"{command} {path}")

    # The first study was made before the frame limit and the emulator were saved.
    old = (RESULTS / "study-4x4.csv").read_bytes()
    assert "no results file of this command, or an older version" in said(old)
    assert "no results file" in said(b"")
    assert "file.csv" in said(b"\xff\xfe\x00\x01")
    names = {
        "rewind-tree compare": "rewind-study-4x4.csv",
        "learn_study --read": "learned-player.csv",
        "big2small_study summary --out": "big2small.csv",
    }
    header, first = (RESULTS / names[command]).read_bytes().splitlines()[:2]
    assert "has no runs in it" in said(header)
    assert "line 2: cannot read these values" in said(header + b"\n" + first[:9])


def test_the_learned_player_needs_the_rust_core(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("REWIND_GB_LIB", str(tmp_path / "nothing"))
    assert "cargo build" in errors(capsys, f"learn_study --folder {tmp_path / 'new'}")
    assert not (tmp_path / "new").exists()


# --- Where files are --------------------------------------------------------------


def test_files_are_in_the_repository_or_in_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "project" / "src" / "rewind_tree").mkdir(parents=True)
    source = tmp_path / "project" / "src" / "rewind_tree"
    assert working_folder(source) == tmp_path  # any folder may be called src
    (tmp_path / "project" / "pyproject.toml").touch()
    assert working_folder(source) == tmp_path / "project"
    # A package installed inside somebody else's project is not that project's.
    assert working_folder(tmp_path / "project" / "lib" / "rewind_tree") == tmp_path


def test_an_installed_copy_works_from_an_empty_folder(tmp_path):
    """The same files as in the wheel, which the "package" job of CI builds."""
    installed = tmp_path / "site-packages" / "rewind_tree"
    shutil.copytree(PACKAGE, installed, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROM.parent, installed / "libbet")
    before = sorted(installed.parent.rglob("*"))
    empty = tmp_path / "empty"
    empty.mkdir()
    settings = os.environ | {
        "PYTHONPATH": str(installed.parent),
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    def run(*arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", *arguments],
            cwd=empty,
            env=settings,
            capture_output=True,
            text=True,
        )

    small = ("--rule", "archive", "--floor", "2x2", "--core", "pyboy")
    done = run("rewind_tree.cli", "tree", *small)
    assert done.returncode == 0, done.stderr
    assert (empty / "runs" / "archive-2x2-0.html").exists()
    # The session goes here too, and the emulator core is looked for here.
    done = run("rewind_tree.play", "mine", "a", "--rom", str(ROM))
    assert done.returncode == 2
    assert str(empty / "cores" / "mgba") in done.stderr
    assert (empty / "runs" / "play" / "mine").is_dir()
    assert sorted(installed.parent.rglob("*")) == before
