# Rewind Tree

An AI plays a small puzzle game with random moves. When it makes a mistake it
rewinds and tries again, and every attempt is drawn as a tree you can click
through.

![A tree of attempts beside the game screen for the selected move](docs/images/tree.png)

**Also here:** a [Game Boy emulator](#a-game-boy-emulator-built-for-rewinding) in Rust
whose save states take 2 microseconds, and a [battle solver](#battle-coach-and-solver)
that works out the best move in a Pokémon battle by playing it hundreds of times.

**Status:** prototype. The search uses this project's own emulator, or
[PyBoy](https://github.com/Baekalfen/PyBoy) if you have not built it. The clickable
search tree supports only *Libbet and the Magic Floor*.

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
| `rewind-tree compare` | Works out the differences, with error ranges |
| `rewind-tree measure` | Times the emulator and its save states on your PC |

## The game

Libbet rolls or jumps between tiles and leaves tracks. Leaving 90% of the possible
tracks opens the exit. Some tiles are trap doors, which look like
any other tile until you fall in.

In the real game a fall only sends you back to the entrance with your score kept,
so nothing can go badly wrong. To make mistakes count, this project adds a rule:
**clear the floor without falling.**

## Which way of rewinding works best?

Every rule picks its moves at random, so only the rewinding differs. Each played the
same 242 floor layouts, with a limit of 60,000 frames on 4x4, 100,000 on 6x4 and
150,000 on 6x6.

| After a fall | 4x4 cleared | 6x4 cleared | 6x6 cleared | Average share of the limit used |
|---|---|---|---|---|
| `restart`: start the floor again | 42/52 | 45/90 | 44/100 | 64% |
| `undo`: take back one move | 51/52 | 79/90 | 82/100 | 43% |
| `undo-2`: take back two moves | 51/52 | 80/90 | 79/100 | 44% |
| `undo-4`: take back four moves | 51/52 | 79/90 | 78/100 | 45% |
| `undo-8`: take back eight moves | 51/52 | 80/90 | 77/100 | 46% |
| `archive`: go to a rarely tried saved state | 20/52 | 9/90 | 0/100 | 96% |
| `archive-progress`: the same, favouring high scores | 48/52 | 77/90 | 79/100 | 53% |
| `none`: control, falls allowed as in the real game | 51/52 | 83/90 | 91/100 | 36% |

A run that did not clear the floor counts as the whole limit.

![Playing time each rule needed compared with taking back one move](docs/images/rewind-study.svg)

**What it shows.** Taking back one move beat starting again: it cleared 212 layouts
against 131. It was also faster than both archives. How far you rewind mattered little:
two moves back did as well as one, and four or eight cost slightly more time.

**What changed.** An earlier study with 10 layouts per size called `undo` and
`archive-progress` a tie. With 242 layouts, `undo` needs less time. Whether it also
clears more floors is still open (212 against 204).

**What it does not show.** In this game the move before a fall is never a dead end, so
there is little reason to go back further. The search finds a route for one known layout
and does not learn; the player in the next section does.

**How it was checked.** The [plan](docs/results/rewind-study-plan.md) was written before
the runs, on layouts not used before. All 1,427 winning routes were replayed from
power-on without rewinding and ended with identical memory. A random 60 were also played
in PyBoy, a separate emulator, and all 60 matched move for move. The
[full results](docs/results/rewind-study.md) have the error ranges, limits and every run.

```sh
rewind-tree study --floors 4x4 --first-seed 34 --seeds 52 --frames 60000 --out runs/4x4.csv
rewind-tree compare runs/4x4.csv --confirm 20
```

### Can it learn from its mistakes?

Yes. A small network learned from random play on 119 floors, then played 158 new ones
without rewinding. It cleared 93% of its attempts, and 87% in a repeat with
other floors.

![Share of new floors each player cleared](docs/images/learned-player.svg)

The game hides its trap doors, but the tile shades give them away. The network learned
this by falling in. With the falls left out of its lessons it cleared 51%, no better than
a hand-written player that knows the rules but not the trap doors.

**Rewinding was not what helped.** Starting the floor again after each fall taught it
practically as much (91%). A hand-written expert that works out the trap doors cleared
every floor. The network learned what each move does; looking ahead was written by hand.
[Results and limits](docs/results/learned-player.md).

```sh
python -m rewind_tree.learn_study --on test --out runs/learned-player.csv
```

### When nothing announces a mistake

*Big2Small* is a puzzle game where a position can be lost without any sign: 7 of the 39
puzzles that could be counted completely have such dead ends. On those seven:

| Rule | Runs that solved the puzzle |
|---|---|
| Take back one move, start again, or never rewind | 0 of 170 each |
| Go to a rarely visited saved position | 71 of 170 |
| The same, favouring positions with more animals on their food | 160 of 170 |

So taking back one move, the best way to rewind in *Libbet*, fails here, and saved
positions win. This is not mainly because of the dead ends: the same rules also won on
puzzles without any, because random play keeps returning to the same places.

Two cautions. The saved-position rules had one setting tuned on other puzzles, where no
setting tried helped the other rules. And a plain systematic search was faster still on
most puzzles.

These runs were played in a Python model checked against the game, and all 744 winning
routes were replayed in the real one. [Results and limits](docs/results/big2small.md).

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

## Battle coach and solver

The coach plays a saved Pokémon battle hundreds of times in the real game to find a good
plan. The solver goes further: it practises, learns what every move does, and computes the
best move for every position. Then it plays new battles to check its own prediction.

```sh
python -m rewind_tree.coach plans mygame 11
python -m rewind_tree.solver mygame 11 --solution runs/mygame.solution.json
python -m rewind_tree.coach review mygame 11 "Growl Tackle" \
    --solution runs/mygame.solution.json --page runs/fight.html
```

`11` is a step saved by `rewind_tree.play` after a battle began but before its first
question. `review` goes through one fight, gives the chance of winning with each move at
every turn, and says whether a swing came from the choice or from luck. `--page` draws
that as a page you can step through.

| Battle | Simple plan | Better plan |
|---|---|---|
| Emerald, May's Treecko with 7 of 25 HP left | Tackle every turn: 21% won | Solver: 46% won; Mud-Slap first, then Tackle does as well |
| Platinum, Barry's Piplup | Scratch every turn: 31% won | Leer first, then Scratch: 90 of 90 won |
| FireRed, first rival | Tackle every turn: 80% won | None found: solver 82%, too close to call |

Details, error ranges and mistakes made on the way: [solver](docs/results/battle-solver.md),
[coach](docs/results/battle-coach.md), [Pokémon Black](docs/results/pokemon-black.md). The
coach supports the US versions of FireRed, Emerald, Platinum and SoulSilver, and Pokémon
Black (US and Europe), with one Pokémon on your side. The solver also needs a
single opponent without status conditions, and has been tested in FireRed and Emerald.

## A Game Boy emulator built for rewinding

`core/` is a small Game Boy emulator written from scratch in Rust. The whole machine is
one flat block of memory, so saving is a plain copy. On one busy Windows 11 PC, with
*Libbet*:

| | PyBoy | This core, from Python |
|---|---|---|
| Save | 21 ms | 0.002 ms |
| Load | 5.9 ms | 0.002 ms |
| Size of a saved state | 153,532 bytes | 17,032 bytes |
| Frames per second, not drawn | 4,992 | 33,848 |

Whole searches run about ten times faster and give the same tree, move for move. Build it
with a recent Rust, and `rewind-tree` will use it by itself:

```sh
cd core && cargo build --release
```

It passes the public blargg processor and timing tests and all 66 mooneye tests for the
original Game Boy. It also runs Game Boy Color games. It matches the dmg-acid2 and
cgb-acid2 pictures, and all 51 mealybug pictures for the two models it copies, which
change the screen in the middle of a line. It was adjusted with the mealybug pictures, so
those are no independent proof.

It has no sound, does not copy the sprite memory bug, and gets some rare timing wrong,
more often on the Color. [Scores, speed and limits](docs/results/rust-core.md). Use an
established emulator to play games.

## Project layout

```text
src/rewind_tree/   game wrapper, search rules, study runner, tree viewer, step
                   player, battle coach and solver, learned player
core/              the Game Boy emulator, in Rust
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
*Big2Small* is by Matthew D. Steele, under GPL-3.0-or-later. It is not included; its rules
were written anew in Python after reading its source. PyBoy is a separate LGPL-3.0
dependency. This project's own code is under the
[MIT licence](LICENSE).
