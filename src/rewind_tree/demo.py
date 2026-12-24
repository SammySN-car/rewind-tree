"""The looping picture in the README: an AI falls, rewinds and clears a floor.

`python -m rewind_tree.demo` makes `runs/demo.gif`, and `demo.png` for people who want
no motion. The published pair is in `docs/images`; use `--out` to replace it. Ordinary
moves are cut short and presses that did nothing are left out; every fall is shown in
full, and then backwards. The published files were made with the Rust core.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import ROOT, new_file, run_command
from .env import LibbetEnv
from .search import Node, Result, open_env, search

OUT = ROOT / "docs" / "images" / "demo.gif"  # the published one
FLOOR, SEED = 2, 138  # a short run with five falls, picked out of 400

BLACK, WHITE, LIGHT, DARK, HERE = range(5)  # the colours used, by number
PALETTE = (0, 0, 0, 255, 255, 255, 170, 170, 170, 85, 85, 85, 255, 127, 180)
GAME = (320, 288)
SIZE = (GAME[0] + 336, GAME[1])
STEP, PER_ROW, EDGE = 14, 23, 14  # the tree: pixels between moves, moves in a row
TREE_TOP = 88


class Recorder:
    """Plays a finished search again and keeps pictures of the moves that matter."""

    def __init__(self, result: Result) -> None:
        self.result = result
        self.env: LibbetEnv = open_env(
            result.core, result.floor, result.seed, render=True
        )
        self.film: list[Image.Image] = []
        self.every = 0  # keep one picture in this many frames, or none
        self.tick, self.env._tick = self.env._tick, self._tick

    def _tick(self, count: int) -> None:
        for _ in range(count):
            self.tick(1)
            self.frame += 1
            if self.every and self.frame % self.every == 0:
                self.film.append(self.picture())

    def picture(self) -> Image.Image:
        shades = Image.open(io.BytesIO(self.env.picture())).convert("L")
        numbers = shades.point(lambda v: (BLACK, DARK, LIGHT, WHITE)[round(v / 85)])
        small = Image.frombytes("P", numbers.size, numbers.tobytes())
        return small.resize(GAME, Image.Resampling.NEAREST)

    def moves(self):
        """Every node after the start, with the pictures on the way to it."""
        self.frame = 0
        states = [self.env.start]
        for node in self.result.nodes[1:]:
            self.env.load(states[node.parent])
            self.every = 0
            for action in node.inputs[:-1]:
                self.env.step(action)
            self.film, self.frame = [], 0
            self.every = 3 if node.kind == "fell" else 0
            self.env.step(node.inputs[-1])
            states.append(self.env.save())
            yield node, [*self.film, self.picture()]
        self.env.close()


def positions(nodes: list[Node]) -> list[tuple[int, int]]:
    """Where to draw each node: the route straight on, falls below their fork."""
    stubs = [0] * (nodes[-1].depth + PER_ROW)
    lanes = []
    for node in nodes:
        stubs[node.depth] += node.kind == "fell"
        lanes.append(stubs[node.depth] if node.kind == "fell" else 0)
    tops, top = [], TREE_TOP
    for start in range(0, nodes[-1].depth + 1, PER_ROW):
        tops.append(top)
        top += STEP * (max(stubs[start : start + PER_ROW]) + 1) + 6
    if top > SIZE[1]:
        raise ValueError("the tree of this run is too tall for the picture")
    return [
        (
            GAME[0] + EDGE + STEP * (node.depth % PER_ROW),
            tops[node.depth // PER_ROW] + STEP * lane,
        )
        for node, lane in zip(nodes, lanes, strict=True)
    ]


def draw_tree(
    draw: ImageDraw.ImageDraw, nodes: list[Node], places: list, here: int
) -> None:
    for node, (x, y) in zip(nodes[1:], places[1:], strict=False):
        from_x, from_y = places[node.parent]
        if x < from_x:  # a new row
            draw.line([(from_x, from_y), (SIZE[0], from_y)], WHITE, 2)
            draw.line([(GAME[0] + 4, y), (x, y)], WHITE, 2)
        elif node.kind == "fell":
            draw.line([(from_x, from_y), (from_x, y), (x, y)], DARK, 2)
        else:
            draw.line([(from_x, from_y), (x, y)], WHITE, 2)
    for node, (x, y) in zip(nodes, places, strict=False):
        if node.kind == "fell":
            draw.line([(x - 4, y - 4), (x + 4, y + 4)], WHITE, 3)
            draw.line([(x + 4, y - 4), (x - 4, y + 4)], WHITE, 3)
        elif node.kind == "won":
            draw.rectangle([x - 6, y - 6, x + 6, y + 6], BLACK)
            draw.arc([x - 6, y - 6, x + 6, y + 6], 180, 360, WHITE, 3)
            draw.line([(x - 5, y), (x - 5, y + 6)], WHITE, 3)
            draw.line([(x + 5, y), (x + 5, y + 6)], WHITE, 3)
        else:
            size = 5 if node.kind == "start" else 4
            draw.rectangle([x - size, y - size, x + size, y + size], WHITE)
            if node.kind == "start":
                draw.rectangle([x - 2, y - 2, x + 2, y + 2], BLACK)
    x, y = places[here]
    draw.rectangle([x - 8, y - 8, x + 8, y + 8], outline=HERE, width=2)


def compose(
    game: Image.Image, nodes: list[Node], places: list, here: int, title: str
) -> Image.Image:
    image = Image.new("P", SIZE, BLACK)
    image.putpalette(PALETTE)
    image.paste(game, (0, 0))
    draw = ImageDraw.Draw(image)
    left = GAME[0] + EDGE
    rewinding = title.startswith("Rewind")
    if rewinding:
        draw.rectangle([left - 6, 10, SIZE[0] - 12, 40], HERE)
    big, small = ImageFont.load_default(22), ImageFont.load_default(16)
    draw.text((left, 11), title, BLACK if rewinding else WHITE, big)
    falls = sum(node.kind == "fell" for node in nodes)
    moves = sum(len(node.inputs) for node in nodes)
    draw.text((left, 49), f"Moves tried: {moves}   Falls: {falls}", WHITE, small)
    draw_tree(draw, nodes, places, here)
    return image


def scenes(result: Result):
    """(picture, milliseconds) for the whole film."""
    nodes, places = result.nodes, positions(result.nodes)
    recorder = Recorder(result)
    first = recorder.picture()
    yield compose(first, nodes[:1], places, 0, "An AI plays at random"), 1200
    for index, (node, film) in enumerate(recorder.moves(), 1):
        if node.kind == "fell":
            before = nodes[:index]
            for picture in film:
                yield (
                    compose(picture, before, places, node.parent, "Playing at random"),
                    50,
                )
            fallen = nodes[: index + 1]
            yield compose(film[-1], fallen, places, index, "Fell!"), 700
            for picture in film[-2::-1]:
                yield compose(picture, fallen, places, index, "Rewinding"), 50
            yield compose(film[0], fallen, places, node.parent, "Rewinding"), 300
        else:
            sofar = nodes[: index + 1]
            yield compose(film[-1], sofar, places, index, "Playing at random"), 60
    yield compose(film[-1], nodes, places, index, "Floor cleared"), 3500


def make(out: Path, floor: int = FLOOR, seed: int = SEED, core: str = "auto") -> None:
    result = search("undo", floor, seed, core=core)
    if not result.won:
        raise ValueError(f"the AI did not clear floor {floor}, layout {seed}")
    pictures, times = zip(*scenes(result), strict=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    pictures[-1].save(out.with_suffix(".png"), optimize=True)
    pictures[0].save(
        out,
        save_all=True,
        append_images=pictures[1:],
        duration=list(times),
        loop=0,
        optimize=False,
    )
    print(
        f"{out}: {out.stat().st_size / 1e6:.2f} MB, {len(pictures)} pictures, "
        f"{sum(times) / 1000:.0f} s, {result.moves} moves, {result.falls} falls"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=new_file, default=ROOT / "runs" / "demo.gif")
    parser.add_argument("--floor", type=int, default=FLOOR)
    parser.add_argument("--seed", type=int, default=SEED)
    options = parser.parse_args(argv)
    return run_command(lambda: make(options.out, options.floor, options.seed))


if __name__ == "__main__":
    raise SystemExit(main())
