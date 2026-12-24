"""Show a step-by-step play session as one offline page: the clickable tree.

    python -m rewind_tree.play_tree SESSION [--out FILE] [--open]

Reads runs/play/SESSION (log.jsonl and the numbered pictures that play.py wrote) and
changes neither. The page holds every picture at full size, so keep it to yourself if
the game is not yours to share.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import webbrowser
from pathlib import Path, PureWindowsPath

from PIL import Image

from . import ROOT, BadInput, new_file, run_command
from .play import parse
from .viewer import write_html

SCREENS = ((256, 384), (240, 160), (160, 144))  # DS, GBA, Game Boy
THUMB = 160  # width of the small picture drawn inside the tree


def read_log(path: Path) -> list[dict]:
    """The steps in the order they were played, each after the step it grew from.

    Entries without moves are left out, and their followers join the step before them.
    Where a number was used twice, the later entry counts, because its picture replaced
    the earlier one.
    """
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except ValueError as error:
            raise BadInput(f"{path.name}, line {number}: {error}") from None
    steps: dict[int, dict] = {}
    skipped: dict[int, int] = {}
    for entry in entries:
        if not entry["moves"].strip():
            skipped[entry["step"]] = entry["parent"]
        else:
            steps[entry["step"]] = dict(entry)
    if not steps:
        raise BadInput(f"{path} has no steps yet")
    seen: set[int] = set()
    for number, step in steps.items():
        while step["parent"] not in steps and step["parent"] in skipped:
            step["parent"] = skipped[step["parent"]]
        if (step["parent"] not in seen) if seen else (step["parent"] >= 0):
            raise BadInput(
                f"step {number} grew from step {step['parent']}, "
                "which is not in the log before it"
            )
        seen.add(number)
    return list(steps.values())


def _wait(frames: int) -> str:
    if frames < 6:
        return f"{frames} frame{'s' * (frames != 1)}"
    return f"{frames / 60:.1f}".removesuffix(".0") + " s"


def _words(move: str) -> str:
    """One move of play.py's notation in plain words."""
    if re.fullmatch(r"\.\d+", move):
        return f"wait {_wait(int(move[1:]))}"
    if match := re.fullmatch(r"touch:(\d+),(\d+)", move):
        return f"touch {match[1]}, {match[2]}"
    if match := re.fullmatch(r"(up|down|left|right)#(\d+)", move):
        return f"walk {match[1]} {match[2]} tile{'s' * (match[2] != '1')}"
    if match := re.fullmatch(r"([a-z+]+)(?:\*(\d+)|:(\d+))?", move):
        buttons = " + ".join(
            name.upper() if len(name) == 1 else name.capitalize()
            for name in match[1].split("+")
        )
        if match[3]:
            return f"hold {buttons} {_wait(int(match[3]))}"
        return f"{buttons} ×{match[2]}" if match[2] else buttons
    return move


def describe_moves(script: str, stopped: str | None) -> tuple[list[list[str]], list]:
    """The moves that led to each picture, in words, and those that were never made.

    play.py stops when a battle starts and counts what was left in its own units, in
    which a tap is two: pressing and letting go.
    """
    made, unmade = [[]], []
    left = re.search(r"(\d+) moves left", stopped or "")
    room = len(parse(script)) - int(left[1]) if left else None
    for move in script.split():
        if room is not None and room <= 0:
            if move != "!":
                unmade.append(_words(move))
            continue
        if room is not None:
            room -= len(parse(move))
        if move == "!":
            made.append([])
        else:
            made[-1].append(_words(move))
    if not made[-1] and not stopped:
        made.pop()  # the script ended with a picture
    return made, unmade


def _flat(picture: Image.Image) -> bool:
    return all(low == high for low, high in picture.getextrema())


def read_sheet(path: Path) -> tuple[Image.Image, tuple[int, int]]:
    """A step's contact sheet and the size of one screen on it."""
    sheet = Image.open(path).convert("RGB")
    for wide, high in SCREENS:
        if sheet.width % wide == 0 and sheet.height % high == 0:
            return sheet, (wide, high)
    raise BadInput(f"{path.name}: {sheet.width}x{sheet.height} fits no known game")


def _uri(picture: Image.Image, **options) -> str:
    data = io.BytesIO()
    picture.save(data, "WEBP", **options)
    return "data:image/webp;base64," + base64.b64encode(data.getvalue()).decode()


def to_dict(folder: Path) -> dict:
    """What viewer.html reads. Nodes are in playing order, so a parent always comes
    before its children, and parents and other links are positions in that list."""
    steps = read_log(folder / "log.jsonl")
    index = {step["step"]: i for i, step in enumerate(steps)}
    parents = [index.get(step["parent"], -1) for step in steps]
    parents[0] = -1
    main, at = set(), len(steps) - 1
    while at >= 0:
        main.add(at)
        at = parents[at]
    newest = list(range(len(steps)))  # the last step played after each one
    for i in range(len(steps) - 1, 0, -1):
        newest[parents[i]] = max(newest[parents[i]], newest[i])

    nodes, pictures, thumbs, size, spent = [], [], [], None, 0
    for i, step in enumerate(steps):
        made, unmade = describe_moves(step["moves"], step.get("stopped"))
        spent += step["frames"]
        before = nodes[parents[i]]["route_frames"] if i else 0
        node = {
            "parent": parents[i],
            "step": step["step"],
            "kind": "moved" if i else "start",
            "main": i in main,
            # Played after a step that is not its parent: the player went back.
            "rewind": i > 0 and parents[i] != i - 1,
            # The step that was played instead, for steps off the main route.
            "left_by": None if i in main else newest[i] + 1,
            "note": step.get("note", "").strip(),
            "moves": made,
            "unmade": unmade,
            "stopped": step.get("stopped"),
            "route_frames": before + step["frames"],
            "spent": spent,
            "shot": None,
        }
        for name in ("map", "x", "y", "battle", "party"):
            if name in step:
                node[name] = step[name]
        path = folder / f"{step['step']}.png"
        if path.exists():
            sheet, found = read_sheet(path)
            if size and found != size:
                raise BadInput(f"{path.name}: its screens differ in size from others")
            size, columns = found, sheet.width // found[0]
            # Older sheets end with one screen more than the moves asked for: the last
            # one again, a frame later.
            count = min(len(made), columns * (sheet.height // size[1]))
            node |= {"shot": len(pictures), "columns": columns, "screens": count}
            pictures.append(_uri(sheet, lossless=True, quality=80, method=4))
            thumbs.append(_uri(_thumb(sheet, size, count), quality=75, method=6))
        nodes.append(node)
    return {
        "game": _title(steps[0].get("rom", "")) or folder.name,
        "kind": "play",
        "session": folder.name,
        "frames": spent,
        "screen": size or SCREENS[1],
        "nodes": nodes,
        "pictures": pictures,
        "thumbs": thumbs,
    }


def _title(rom: str) -> str:
    """The game's name from its file name, without catalogue numbers and tags."""
    name = re.sub(r"[(\[][^)\]]*[)\]]", "", PureWindowsPath(rom).stem)
    return " ".join(re.sub(r"^\d+ - ", "", name).split())


def _thumb(sheet: Image.Image, size: tuple[int, int], count: int) -> Image.Image:
    """The last screen that shows something; for the DS only its upper half."""
    wide, high = size
    columns = sheet.width // wide
    seen = high // 2 if high > wide else high
    for index in range(count - 1, -1, -1):
        x, y = index % columns * wide, index // columns * high
        picture = sheet.crop((x, y, x + wide, y + seen))
        if index == 0 or not _flat(picture):
            break
    return picture.resize((THUMB, round(seen * THUMB / wide)), Image.Resampling.LANCZOS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rewind_tree.play_tree",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("session", help="the name used with rewind_tree.play")
    parser.add_argument(
        "--out", type=new_file, help="default: tree.html in the session"
    )
    parser.add_argument("--open", action="store_true", help="open it in the browser")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[\w-]+", args.session):
        parser.error("use only letters, digits, - and _ in a session name")
    folder = ROOT / "runs" / "play" / args.session
    return run_command(lambda: _write(folder, args))


def _write(folder: Path, args: argparse.Namespace) -> None:
    if not (folder / "log.jsonl").exists():
        raise BadInput(f"there is no play session in {folder}")
    path = args.out or folder / "tree.html"
    data = to_dict(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_html(data, path)
    nodes = data["nodes"]
    print(
        f"{data['game']}: steps {len(nodes)}, "
        f"rewinds {sum(node['rewind'] for node in nodes)}, "
        f"steps left behind {sum(not node['main'] for node in nodes)}"
    )
    print(f"Tree: {path.resolve()} ({path.stat().st_size / 1e6:.1f} MB)")
    if args.open:
        webbrowser.open(path.resolve().as_uri())


if __name__ == "__main__":
    raise SystemExit(main())
