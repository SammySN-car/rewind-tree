"""Play a game step by step, with every step saved so any of them can be resumed.

    python -m rewind_tree.play SESSION --rom roms/game.gba "start .60 a*3 up:32"
    python -m rewind_tree.play SESSION --from 12 "left:16 a"

Each call adds one numbered step to runs/play/SESSION: a save state, a screenshot
and a line in log.jsonl naming the step it grew from. Using --from is a rewind.

Moves are separated by spaces:
    a  b  start  select  l  r  x  y  up  down  left  right    tap a button
    a*5            tap it five times
    up:48          hold it for 48 frames
    up#3           walk three tiles (16 frames each, then a short stop); if the
                   character has to turn round first, tap that direction beforehand
    b+up:32        hold several buttons together
    .60            wait 60 frames
    touch:128,96   tap the lower DS screen, 256 by 192 pixels
    !              keep a picture of this moment too; this takes one frame

For the two GBA games whose memory layout is known, a call stops as soon as a
battle starts, so the remaining presses do not land in the battle menu.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import ROOT, BadInput, run_command
from .libretro import BUTTONS, Machine

CORES = {
    ".gba": "mgba",
    ".gb": "mgba",
    ".gbc": "mgba",
    ".nds": "melondsds",
}
OPTIONS = {
    "melonds_touch_mode": "touch",
    "melonds_boot_mode": "direct",
    # With a drawing thread, the core now and then waits forever when a state is saved
    # or loaded just as that thread is done. (A `Machine` that does not accept the
    # list of options, as the one here, has no such thread anyway.)
    "melonds_threaded_renderer": "disabled",
}
TAP, GAP = 6, 18  # frames held, then released
TILE = 16  # frames to walk one tile
KEYFRAME_EVERY = 10  # steps between full save states; the others store changes
EMPTY = (200, 0, 200)  # unused sheet cells, so they never look like a black screen

# US revision 0 addresses, from the pret decompilation projects' symbol maps.
GBA_GAMES = {
    b"BPRE": {
        "save1": 0x03005008,
        "party_count": 0x02024029,
        "party": 0x02024284,
        "main": 0x030030F0,
    },
    b"BPEE": {
        "save1": 0x03005D8C,
        "party_count": 0x020244E9,
        "party": 0x020244EC,
        "main": 0x030022C0,
    },
}


def parse(script: str) -> list[tuple]:
    moves: list[tuple] = []
    for word in script.split():
        if word == "!":
            moves.append(("picture",))
        elif re.fullmatch(r"\.\d+", word):
            moves.append(("hold", (), int(word[1:])))
        elif match := re.fullmatch(r"touch:(\d+),(\d+)", word):
            moves.append(("touch", int(match[1]), int(match[2])))
        elif match := re.fullmatch(r"(up|down|left|right)#([1-9]\d*)", word):
            # Holding for the full time would start one tile too many.
            moves.append(("hold", (match[1],), TILE * int(match[2]) - 4))
            moves.append(("hold", (), 20))
        elif match := re.fullmatch(r"([a-z+]+)(?:\*(\d+)|:(\d+))?", word):
            buttons = tuple(match[1].split("+"))
            unknown = set(buttons) - set(BUTTONS)
            if unknown:
                raise BadInput(f"unknown button in {word!r}")
            if match[3]:
                moves.append(("hold", buttons, int(match[3])))
            else:
                moves += [("hold", buttons, TAP), ("hold", (), GAP)] * int(
                    match[2] or 1
                )
        else:
            raise BadInput(f"cannot read the move {word!r}")
    return moves


def gba_facts(machine: Machine) -> dict:
    """Position and party from RAM, for the two games whose layout is known."""
    layout = GBA_GAMES.get(machine.read(0x080000AC, 4))
    if not layout:
        return {}
    save1 = machine.uint(layout["save1"])
    if not 0x02000000 <= save1 < 0x02040000:
        return {}
    word = lambda address: machine.uint(address, 2)  # noqa: E731
    party = []
    for slot in range(min(machine.uint(layout["party_count"], 1), 6)):
        at = layout["party"] + 100 * slot
        party.append(
            {
                "level": machine.uint(at + 84, 1),
                "hp": word(at + 86),
                "max": word(at + 88),
            }
        )
    return {
        "map": f"{machine.uint(save1 + 4, 1)}.{machine.uint(save1 + 5, 1)}",
        "x": word(save1),
        "y": word(save1 + 2),
        "battle": bool(machine.uint(layout["main"] + 0x439, 1) & 2),
        "party": party,
    }


def in_battle(machine: Machine) -> bool:
    layout = GBA_GAMES.get(machine.read(0x080000AC, 4))
    return bool(layout and machine.uint(layout["main"] + 0x439, 1) & 2)


def _touch(machine: Machine, x: int, y: int) -> None:
    # The two 256x192 screens are stacked, and the pointer spans both.
    machine.touch = (
        round((x + 0.5) / 256 * 65534 - 32767),
        round((y + 192.5) / 384 * 65534 - 32767),
    )
    machine.run(TAP)
    machine.touch = None
    machine.run(GAP)


def _sheet(pictures: list[np.ndarray]) -> Image.Image:
    height, width = pictures[0].shape[:2]
    columns = min(4, len(pictures))
    rows = -(-len(pictures) // columns)
    sheet = Image.new("RGB", (columns * width, rows * height), EMPTY)
    draw = ImageDraw.Draw(sheet)
    for index, picture in enumerate(pictures):
        at = (index % columns * width, index // columns * height)
        sheet.paste(Image.fromarray(picture), at)
        if len(pictures) > 1:
            box = (at[0], at[1], at[0] + 15, at[1] + 11)
            draw.rectangle(box, fill="white")
            draw.text((at[0] + 2, at[1]), str(index + 1), fill="black")
    return sheet


def write_file(path: Path, data: bytes) -> None:
    """The whole file or none of it, also if the program is stopped half way."""
    part = path.with_name(path.name + ".tmp")
    part.write_bytes(data)
    os.replace(part, path)


def write_state(folder: Path, number: int, parent: int, state: bytes) -> None:
    """Save a step as its changes from the parent, or in full now and then."""
    # A step that was interrupted before it was logged can have left either form.
    for leftover in (f"{number}.state", f"{number}.delta"):
        (folder / leftover).unlink(missing_ok=True)
    depth, at = 0, parent
    while at >= 0 and not (folder / f"{at}.state").exists():
        depth, at = depth + 1, _delta(folder, at)[0]
    if at >= 0 and depth + 1 < KEYFRAME_EVERY:
        before = read_state(folder, parent)
        if len(before) == len(state):
            changes = np.frombuffer(before, np.uint8) ^ np.frombuffer(state, np.uint8)
            data = parent.to_bytes(4, "little") + zlib.compress(changes.tobytes(), 1)
            write_file(folder / f"{number}.delta", data)
            return
    write_file(folder / f"{number}.state", zlib.compress(state, 1))


def _delta(folder: Path, number: int) -> tuple[int, bytes]:
    data = (folder / f"{number}.delta").read_bytes()
    return int.from_bytes(data[:4], "little"), data[4:]


def read_state(folder: Path, number: int) -> bytes:
    changes = []
    while not (folder / f"{number}.state").exists():
        number, data = _delta(folder, number)
        changes.append(data)
    state = zlib.decompress((folder / f"{number}.state").read_bytes())
    if not changes:
        return state
    current = np.frombuffer(state, np.uint8).copy()
    for data in changes:
        current ^= np.frombuffer(zlib.decompress(data), np.uint8)
    return current.tobytes()


def find_core(rom: Path) -> Path:
    """The emulator core for this game, once both are known to be there."""
    name = CORES.get(rom.suffix.lower())
    if name is None:
        known = ", ".join(CORES)
        raise BadInput(f"cannot play {rom.name}: only {known} files are supported")
    if not rom.is_file():
        raise BadInput(f"there is no game at {rom}")
    core = ROOT / "cores" / name / f"{name}_libretro.dll"
    if not core.is_file():
        raise BadInput(
            f"the emulator core {core} is missing. Download {core.name} from "
            "https://buildbot.libretro.com/nightly/windows/x86_64/latest/"
        )
    return core


def new_game(rom: Path | None) -> Path:
    """The game of a new session, once it is known that it can be played."""
    if rom is None:
        raise BadInput("a new session needs --rom")
    find_core(rom.resolve())
    return rom.resolve()


def play(
    folder: Path, script: str, start: int | None, rom: Path | None, note: str = ""
) -> dict:
    moves = parse(script)
    log = folder / "log.jsonl"
    logged = log.read_bytes().rstrip() if log.exists() else b""
    try:
        steps = [json.loads(line) for line in logged.splitlines()]
    except ValueError as error:
        raise BadInput(f"{log} is damaged: {error}") from None
    if steps:
        rom = Path(steps[0]["rom"])
        last = steps[-1]["step"]
        parent = last if start is None else start
        if parent not in {step["step"] for step in steps}:
            raise BadInput(f"step {parent} does not exist; the last is {last}")
    else:
        rom, parent = new_game(rom), -1
    core = find_core(rom)
    work = folder / "core"
    work.mkdir(parents=True, exist_ok=True)
    try:
        machine = Machine(core, rom, OPTIONS, work)
    except RuntimeError as error:
        raise BadInput(str(error)) from None
    machine.run(2)  # the core finishes setting itself up on its first frames
    if steps:
        machine.load(read_state(folder, parent))

    pictures, frames, stopped = [], 0, None
    watching = rom.suffix.lower() == ".gba" and not in_battle(machine)
    for index, (kind, *details) in enumerate(moves):
        if kind == "hold" and watching:
            for _ in range(details[1]):
                machine.run(1, *details[0])
                frames += 1
                if in_battle(machine):
                    stopped = f"battle started; {len(moves) - index - 1} moves left"
                    break
            if stopped:
                break
        elif kind == "hold":
            machine.run(details[1], *details[0])
            frames += details[1]
        elif kind == "touch":
            _touch(machine, *details)
            frames += TAP + GAP
        else:
            pictures.append(machine.picture())
            frames += 1
    if stopped or moves[-1][0] != "picture":
        pictures.append(machine.picture())
        frames += 1

    number = steps[-1]["step"] + 1 if steps else 0
    write_state(folder, number, parent, machine.save())
    sheet = io.BytesIO()
    _sheet(pictures).save(sheet, "PNG")
    write_file(folder / f"{number}.png", sheet.getvalue())
    step = {
        "step": number,
        "parent": parent,
        "moves": script,
        "note": note,
        "frames": frames,
        **({"stopped": stopped} if stopped else {}),
        **(gba_facts(machine) if rom.suffix.lower() == ".gba" else {}),
    }
    if not steps:
        step["rom"] = str(rom)
    # Only now does the step exist: files that the log does not name are ignored.
    lines = [*logged.splitlines(), json.dumps(step).encode()]
    write_file(log, b"\n".join(lines) + b"\n")
    return {**step, "picture": str((folder / f"{number}.png").resolve())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.play",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("session")
    parser.add_argument("moves")
    parser.add_argument("--rom", type=Path, help="needed once, for a new session")
    parser.add_argument("--from", dest="start", type=int, help="step to rewind to")
    parser.add_argument("--note", default="", help="why, for the log")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w-]+", args.session):
        parser.error("use only letters, digits, - and _ in a session name")
    if not args.moves.split():
        parser.error("no moves given; use .1 to wait a single frame")
    folder = ROOT / "runs" / "play" / args.session

    def check() -> None:
        parse(args.moves)
        new_game(args.rom)

    # A session that cannot begin leaves no folder behind.
    if not folder.exists() and (code := run_command(check)):
        return code
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / "lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        print(f"{folder} is in use; if not, delete {lock}", file=sys.stderr)
        return 3

    def step() -> None:
        print(json.dumps(play(folder, args.moves, args.start, args.rom, args.note)))

    try:
        return run_command(step)
    finally:
        lock.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
