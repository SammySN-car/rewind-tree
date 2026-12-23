# Rewind Tree

An AI plays a small puzzle game with random moves. When it makes a mistake it
rewinds and tries again, and every attempt is drawn as a tree you can click
through.

![A tree of attempts beside the game screen for the selected move](docs/images/tree.png)

**Status:** prototype. The search and the tree support one game, *Libbet and the
Magic Floor*, using the [PyBoy](https://github.com/Baekalfen/PyBoy) emulator. A
separate step-by-step player also runs your own GBA and DS games.

## Try it

Needs Python 3.10 or newer.

```sh
python -m pip install -e ".[dev]"
rewind-tree tree --rule undo --floor 4x4 --seed 8 --open
```

This writes one HTML file to `runs/` and opens it. Click a square to see the game
at that moment, use the arrow keys to move along the tree, or press **Regrow the
tree** to watch the search happen.

| Command | What it does |
|---|---|
| `rewind-tree tree` | Runs one search and saves its tree |
| `rewind-tree study` | Compares every rewind rule on the same floors |
| `rewind-tree measure` | Times the emulator and its save states on your PC |

## The game

Libbet rolls or jumps between tiles and leaves tracks. Leaving 90% of the possible
tracks opens the exit. Some tiles are trap doors.

In the real game a fall only sends you back to the entrance with your score kept,
so nothing can go badly wrong. To make mistakes count, this project adds a rule:
**clear the floor without falling.**

## Which way of rewinding works best?

Every rule picks its moves at random, so only the rewinding differs. Each played
the same 10 layouts per floor size, for at most 60,000 frames on 4x4 and 100,000
on 6x4.

| After a fall | 4x4 cleared | Median frames | 6x4 cleared | Median frames |
|---|---|---|---|---|
| `restart`: start the floor again | 5/10 | 50,277 | 6/10 | 47,808 |
| `undo`: rewind one move | 9/10 | 13,699 | 9/10 | 33,003 |
| `archive`: go to a rarely tried saved state | 4/10 | over 60,000 | 1/10 | over 100,000 |
| `archive-progress`: the same, favouring high scores | 9/10 | 15,806 | 8/10 | 42,902 |
| `none`: control, falls allowed as in the real game | 10/10 | 13,192 | 10/10 | 27,072 |

Failed runs count as the full budget in the medians. All 71 winning routes were
replayed from power-on without rewinding and ended with identical memory. Every run
is in [`docs/results`](docs/results).

**What it shows.** Undoing one move beat restarting. On the 12 layouts where
`restart` fell at least once, it cleared 3 and `undo` cleared 10. On the other 8 the
two played identically, because nothing went wrong.

**What it does not show.** The cleverer archive did not beat a plain undo. That fits
this game: every safe tile can be reached again from every other, so there is little
reason to rewind further than one move. It says nothing about games where a mistake
only hurts much later.

**Limits.** Ten layouts per size is a small sample, and close results such as 9 and
8 should be read as a tie. Layouts were used only if they had a trap door and could
be cleared without falling. `archive-progress` was designed after `archive` did badly
in a small trial, before this study was run. The search finds a route for one known
layout; it does not learn to play.

```sh
rewind-tree study --floors 4x4 --frames 60000 --out docs/results/study-4x4.csv
rewind-tree study --floors 6x4 --frames 100000 --out docs/results/study-6x4.csv
```

## Play your own GBA and DS games step by step

`rewind_tree.play` is meant for an AI agent, or a patient person. Each call presses
some buttons, saves a screenshot and a numbered step, and can start from any earlier
step.

```sh
python -m rewind_tree.play mygame --rom roms/game.gba "start .120 a*3"
python -m rewind_tree.play mygame "up#3 a"
python -m rewind_tree.play mygame --from 0 "left#2 a"
```

It needs the libretro cores for [mGBA](https://mgba.io) and
[melonDS DS](https://github.com/JesseTG/melonds-ds), from the
[libretro build server](https://buildbot.libretro.com/nightly/windows/x86_64/latest/),
unzipped to `cores/mgba/` and `cores/melondsds/`. It has only been run on Windows.
Games and cores are ignored by git; no commercial games are included.

To see a session as a clickable tree, with every rewind shown before and after:

```sh
python -m rewind_tree.play_tree mygame --open
```

The page is saved in the session's folder under `runs/`, which git ignores. It
contains pictures from the game, so do not share it for games you do not own the
rights to.

Five agents used it to play the start of five Pokémon games:
[playtest notes](docs/results/pokemon-playtest.md).

## Battle coach

`rewind_tree.coach` plays a saved FireRed battle hundreds of times to find a good plan,
or goes through one fight and estimates the chance of winning with each move.

```sh
python -m rewind_tree.coach plans mygame 11
python -m rewind_tree.coach review mygame 11 "Growl Growl Tackle"
```

`11` is a step saved by `rewind_tree.play` after a battle began but before its first
question. It supports FireRed (US, revision 0) with one Pokémon on your side. In the
first rival battle, Tackle every turn and two Growls then Tackle won about equally
often (81% and 83% of 1,500 fights each): [results](docs/results/battle-coach.md).

## Why a custom emulator may come next

On one Windows 11 PC, PyBoy ran this game at about 10,500 frames per second, but one
save took about 9.5 ms, as long as emulating 100 frames. Rewinding depends on cheap
saves, which is the main case for a purpose-built core in Rust. The plan and the
research behind it are in [`docs/report.md`](docs/report.md).

## Project layout

```text
src/rewind_tree/   game wrapper, search rules, study runner, tree viewer, step
                   player, battle coach
tests/             checks against the game's own rules
roms/              the bundled game, its licence and credits
docs/              report, research notes and study results
```

## Tests

```sh
pytest
ruff check .
```

## Credits and licence

*Libbet and the Magic Floor* is by Damian Yerrick, from a concept by Martin Korth,
and is included unmodified under the zlib licence; see [`roms/README.md`](roms/README.md).
PyBoy is a separate LGPL-3.0 dependency. This project's own code is under the
[MIT licence](LICENSE).
