# Rewind Tree

An AI plays a small puzzle game with random moves. When it makes a mistake it
rewinds and tries again, and every attempt is drawn as a tree you can click
through.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/demo.png">
  <img src="docs/images/demo.gif" alt="An AI plays at random, falls through trap doors, rewinds each fall and clears the floor while its tree of attempts grows">
</picture>

*A short run, picked from 400 layouts. Moves are sped up and presses that did nothing are left out.*

**Also here:** a [Game Boy emulator](#a-game-boy-emulator-built-for-rewinding) in Rust
whose save states take 2 microseconds, and a [battle solver](#battle-coach-and-solver)
that works out the best move in a Pokémon battle by playing it hundreds of times.

**Status:** prototype. The search uses this project's own emulator, or
[PyBoy](https://github.com/Baekalfen/PyBoy) if you have not built it. The clickable
search tree supports only *Libbet and the Magic Floor*.

## Play it in your browser

Play the game yourself, hold **R** to run time backwards, and watch the AI do the same.
There is nothing to install except Python, which serves the page. In this folder run

```sh
python -m http.server --bind 127.0.0.1
```

and open <http://localhost:8000/web/>. An hour of play needs about 6.4 MB to rewind to
any frame. Sound is off until you turn it on, and also runs backwards when you rewind. The
page was tested in Chrome only. [How it works](web/README.md).

## Try it

Needs Python 3.10 or newer. In a copy of this repository:

```sh
python -m pip install .
rewind-tree tree --rule undo --floor 4x4 --seed 8 --open
```

This writes one HTML file to `runs/` in the current folder and opens it. Click a square
to see the game at that moment, use the arrow keys to move along the tree, or press
**Regrow the tree** to watch the search happen.

![A tree of attempts beside the game screen for the selected move](docs/images/tree.png)

To change the code, install it with `python -m pip install -e ".[dev]"` instead. Your
changes then count at once, and the tools for the tests come with it.

### Build the faster emulator

`rewind-tree` works without this step, using PyBoy. With this project's own emulator whole
searches run about ten times faster and give the same results, and
[the player that learns](#can-it-learn-from-its-mistakes) needs it. Install
[Rust](https://rustup.rs), then:

```sh
cd core
cargo build --release
```

An installation with `-e` finds it by itself. After a plain `pip install .`, set
`REWIND_GB_LIB` to the library that was built in `core/target/release/`: `rewind_gb.dll`
on Windows, `librewind_gb.so` on Linux or `librewind_gb.dylib` on a Mac.

### Commands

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

A run that did not clear the floor counts as the whole limit. One of the 242 layouts, 6x6
seed 115, was let in by mistake: a trap door lies in front of its exit, so no rule could
clear it. That changes no ranking, and it is kept so that the published runs can be
repeated.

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

To repeat the smallest of the three sizes:

```sh
rewind-tree study --floors 4x4 --first-seed 34 --seeds 52 --frames 60000 --out runs/4x4.csv
rewind-tree compare runs/4x4.csv --confirm 20
```

With 4 processes the first command takes about 7 minutes with the Rust emulator and about
half an hour with PyBoy.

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

This needs [the Rust emulator](#build-the-faster-emulator):

```sh
python -m rewind_tree.learn_study --quick
python -m rewind_tree.learn_study --on test --out runs/learned-player.csv
```

The first takes about two minutes and gives a rough result: only the learned player with
and without its falls and two hand-written ones, less play to learn from, and few floors.
The second is the whole study and takes about half an hour with 3 processes.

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

```sh
python -m rewind_tree.big2small_study run --puzzles 38 --seeds 5
```

This needs the game, which is [a separate download](roms/README.md). It writes to `runs/`;
without `--puzzles` and `--seeds` it takes a few hours.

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
`cores/` and `runs/` are looked for in this repository, or in the current folder after a
plain `pip install .`. Games and cores are ignored by git; no commercial games are
included.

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
| Emerald, a Lass's two Pokémon against Mudkip and Wingull | Tackle first, then Water Gun: 75% won | Solver, which may switch: 90% won |
| FireRed, a Camper's two Pokémon against Bulbasaur and Pidgey | Vine Whip every turn: 99% won | None: the solver does worse, 97% |

Details, error ranges and mistakes made on the way: [solver](docs/results/battle-solver.md),
[coach](docs/results/battle-coach.md), [team battles](docs/results/team-battles.md),
[Pokémon Black](docs/results/pokemon-black.md). The coach supports the US versions of
FireRed, Emerald, Platinum and SoulSilver, and Pokémon Black (US and Europe). In FireRed and
Emerald your side may have several Pokémon, and plans may switch; DS battles need exactly
one. The solver handles up to two of yours that can fight, against opponents that come out
one at a time, without status conditions. It has been tested in FireRed and Emerald.

## A Game Boy emulator built for rewinding

`core/` is a small Game Boy emulator written from scratch in Rust. The whole machine is
one flat block of memory, so saving is a plain copy. Measured with `rewind-tree measure`
on one busy Windows 11 PC, with *Libbet*:

| | PyBoy | This core, from Python |
|---|---|---|
| Save | 17 ms | 0.002 ms |
| Load | 4.5 ms | 0.002 ms |
| Size of a saved state | 153,532 bytes | 17,096 bytes |
| Frames per second, not drawn | 5,423 | 55,913 |

What else the PC is doing changes these numbers a lot: the same PyBoy ran at anything from
2,800 to 10,500 frames per second
([details](docs/report.md#pyboys-speed-measured-again)). Whole
searches run about ten times faster and give the same tree, move for move.
[How to build it](#build-the-faster-emulator).

It passes the public blargg processor and timing tests and all 66 mooneye tests for the
original Game Boy. It also runs Game Boy Color games. It matches the dmg-acid2 and
cgb-acid2 pictures, and all 51 mealybug pictures for the two models it copies, which
change the screen in the middle of a line. It was adjusted with the mealybug pictures, so
those are no independent proof.

It has sound, which is off unless you ask for it (`Machine.sound()`), and passes blargg's
sound and sprite memory tests. It still gets some rare timing wrong, more often on the
Color. [Scores, speed and limits](docs/results/rust-core.md). Use an
established emulator to play games.

## Project layout

```text
src/rewind_tree/   game wrapper, search rules, study runner, tree viewer, step
                   player, battle coach and solver, learned player
core/              the Game Boy emulator, in Rust
web/               the page: play, rewind and watch the AI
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
*Big2Small* is by Matthew D. Steele, under GPL-3.0-or-later. It is not included. The
memory addresses and terrain numbers used here come from its source and symbol file. A
first Python model of its rules, used for the published runs, was written after reading
that source. It has been replaced by one written from a description and experiments by an
author who had not seen the source, except for one small correction. Both give identical
results.

PyBoy is a separate LGPL-3.0 dependency. This project's own code is under the
[MIT licence](LICENSE).
