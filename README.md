# Rewind Tree

Play 197 free games in your browser, for 20 consoles from the Atari 2600 to the PlayStation 2 and
for the PC. Take back any mistake: hold one button and time runs backwards, in all but the seven
PlayStation 2 games. In twelve games [an AI that learned by playing](#an-ai-teammate) joins you, as
your teammate or against you. It all grew out of an [AI that rewinds its own
mistakes](#an-ai-that-rewinds-its-mistakes), which is here too.

**[Play now](https://sammysn-car.github.io/rewind-tree/web/play/)**: free games, one click, no
account. On a PC the arrows move and **Space** jumps ([all keys](#keys)).

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/player.png">
  <img src="docs/images/player.gif" alt="A girl bounces on a bat, falls beside it and loses. The page turns blue while time runs backwards, and she bounces on as if nothing had happened">
</picture>

*A fall, taken back. The game is [Tobu Tobu Girl
Deluxe](https://tangramgames.itch.io/tobu-tobu-girl-deluxe) by Tangram Games, [CC BY
4.0](https://creativecommons.org/licenses/by/4.0/).*

## Play in your browser

There are **197 free games** to start with, and their authors allow everybody to share them:
[190 with author and licence](web/play/games/README.md), and seven for the PlayStation 2, with
theirs [on the page](https://sammysn-car.github.io/rewind-tree/web/play/). A few to begin with:

| If you like | Try |
|---|---|
| Stories and adventures | Beneath a Steel Sky, Echoes of Glimmer, Annalog, Open World, Anguna: Warriors of Virtue, Infinity, Hollowmere (horror), Dark & Under |
| Action | LibreQuake (PlayStation 2), REKKR, Freedoom, Knuckle Lantern, GothicVania Cemetery, Tobu Tobu Girl Deluxe, Blind Jump, Delve |
| Racing and sport | Sunstreak, SuperForge GT, Pocket Putt |
| Playing with somebody | NitroXide (football with rocket cars), Mega KharBal Deluxe, Gridrider, GENBand, Jump 'n Bump, Super Tilt Bro., Thwaite, Kitty Game |
| Puzzles and planning | Deeper, Highwater, Waternet, µCity Advance, Glitch Dungeon, Libbet and the Magic Floor |

**Play any other game too.** Have your own game for one of the consoles below, such as a Pokémon
game? Click **Open your own game**, choose your file (or a `.zip` with it) and play it with rewind,
sound and saves. Got a fan-made version? Add its patch file as well (`.ips`, `.ups`, `.bps` or
`.xdelta`). Your file stays on your device and is never sent anywhere. Use only games you own; none
of these are supplied here.

**The consoles**

| Maker | Consoles |
|---|---|
| Nintendo | Game Boy, Game Boy Color, Game Boy Advance, DS (beta), NES, Super Nintendo, Virtual Boy, Pokémon mini |
| Sega | Mega Drive, Master System, Game Gear, SG-1000 |
| Atari | 2600, 7800, Lynx |
| Sony | PlayStation (beta), PlayStation 2 (beta) |
| Others | PC Engine, Neo Geo Pocket, WonderSwan, Supervision, Arduboy, WASM-4 |
| PC | Games for the engine of Doom (`.wad`, whole ones only), Jump 'n Bump (`.dat`) |

They run in [18 emulators and engines by other people](web/play/cores/README.md), each with its
own licence. Two of them, Snes9x and Genesis Plus GX, may not be used commercially.

**PlayStation 2** games are in the same list and open the same way, with [one more
emulator](web/play/ps2/source/README.md). They have saves, but no rewind and no AI, as that machine
is too large to be copied many times a second. The browser needs WebGL 2. The free ones reach full
speed on a laptop with a Core i5 of 2022; large commercial games ask for far more, so many will be
slow, and some do not start.

**What it can do**

- **Let the AI play** any game but those for DS, PlayStation 2 and very large discs. It looks for
  pictures it has not seen, tries out what comes next where you cannot see it, and rewinds when it
  is stuck. It explores better than chance in most games we tried, but it does not understand them
  ([how it works](web/play/engine/README.md#the-ai)). Press any button to take over.
- **Play with a trained AI**, beside you or against you, each easy, medium or hard. See [an AI
  teammate](#an-ai-teammate).
- **Play with a friend** at the same computer, both on one keyboard or with a gamepad.
- **Play with a friend over the internet** (beta): it has been tried with browsers on one computer
  only, not yet across two home networks. You send a link in any messenger, your friend sends
  an answer back, and your two browsers connect directly. Only buttons and checksums travel,
  never a game or a save. Each of you can find out the other's internet address, and a public
  server of Cloudflare sees both. Between some networks it does not work ([how, and
  what is shared](web/play/engine/README.md#two-players-over-the-internet)).
- **Rewind** by holding **R** or the button on the screen, or drag the strip of pictures to
  any earlier moment.
- **Keep a moment** before something difficult, and go back to it on another day.
- **Continue** where you stopped. Saves inside the game are kept, too, and can be exported to
  a file or imported from one.
- **Every console looks like itself**: its case around the picture, its buttons in their
  colours and places (six for a Mega Drive, one for an Atari 2600), its keys, and the shape
  that a television gave its picture. In Settings a picture can also get the lines or dots of
  the old screen, and an early Game Boy game its green.
- Speeds up to 4×, full screen where the browser has it, gamepads, and [keys](#keys) you can change.
- Buttons for your thumbs on a phone, upright or sideways:

![The player on six phones, for a Super Nintendo, Mega Drive, Atari 2600, Game Boy Advance, NES and DS game, each with that console's case and buttons](docs/images/phones.png)

*[GothicVania Cemetery](https://github.com/donth77/snes-homebrew) by Tom Donohue,
[Miniplanets](https://github.com/sikthehedgehog/miniplanets) by Javier Degirolmo, [Turtle
Bay](https://github.com/unlink2/turtlebay) by Lukas Myers, [Blind
Jump](https://github.com/evanbowman/blind-jump-portable) by Evan Bowman, [Super Tilt
Bro.](https://github.com/sgadrat/super-tilt-bro) by Sylvain Gadrat and
[Delve](https://github.com/pandymic/delve-nds) by Michal Pandyra.*

### Keys

A game shows its keys when you play it for the first time, and again when you press a key that does
nothing. For about 100 of the games it also says what they do there, such as "jump" or "shoot".

| Key | What it does |
|---|---|
| Arrows | Move |
| **Space** | Jumps, or does what the game needs most |
| X, Z | The buttons A and B |
| S, A | X and Y, where the console has them |
| Q, W | L and R, where the console has them |
| Enter, Backspace | Start and Select |
| **R** (hold) | Rewinds |
| V (hold) | Plays fast |
| P, M, F | Pause, keep this moment, full screen |

- On a Mega Drive A, B and C are on A, S and D, with X, Y and Z above them on Q, W and E.
- A second player at the same keyboard moves with I, J, K and L, and has A on H and B on G.
- **Settings** changes all of these, the console's buttons for each console on its own. If a key is
  taken already, the two change places.
- PlayStation 2 games have fixed keys, which are listed under the picture. There ✕ is on Z, and
  Space jumps, fires or presses ✕, as the game needs it.

### What was tested

It was tested in Chrome on one Windows computer, in windows of PC and phone size with simulated
touches. The newer consoles were tried with a few free games or test programs each, so expect
some games not to work. It has not been tried on a real phone, or in Firefox or Safari. DS
games need a fast device, and a phone is usually too slow for them. PlayStation games run with
a free stand-in for the console's own start-up program, so a few do not work; a disc has to be
one file (`.chd`, `.pbp`, `.iso`, `.bin` or `.exe`), and `.chd` also keeps music that is on
tracks of its own.

To play your own games from a folder on your computer instead, see [the player for your
computer](#play-your-own-games-on-your-computer).

## An AI teammate

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/teammate.png">
  <img src="docs/images/teammate.gif" alt="Left: two fighters attack each other on a stone platform. Right: a blue and a red cross-hair shoot down missiles that fall on a village at night">
</picture>

*Two AIs against each other in [Super Tilt Bro.](https://github.com/sgadrat/super-tilt-bro) by
Sylvain Gadrat, and two side by side in [Thwaite](https://github.com/pinobatch/thwaite-nes) by
Damian Yerrick.*

Many old games are best with two. In these the second controller can go to an AI:

| Game | The AI is | |
|---|---|---|
| Thwaite (NES) | your teammate | Both of you shoot down the missiles that fall on a village |
| Kitty Game (WASM-4) | your teammate | Two cats look for lost kittens in a house that is another one each time |
| Miss Input 1 + 2 (Mega Drive) | your teammate | In the second part: jump through 25 caves full of spikes, and meet at the door |
| Seesaw Space Security Squad (Mega Drive) | your teammate | Push a cannon along a tilting beam and hold off the aliens |
| disk-0 MADNESS (WASM-4) | your teammate | Swallow the discs of your own colour, and change it in time |
| Pickleball: 1985 Edition (NES) | your teammate | Doubles against two of the game's own players, who come in five strengths |
| Mega KharBal Deluxe (Mega Drive) | your teammate | Football with flying cars, two against two |
| Super Uwol! (NES) | your teammate or opponent | Collect the coins of a haunted pyramid together, or be quicker than the other one |
| Air Hockey (NES) | your opponent | Slam the puck into the goal of the other one |
| Super Tilt Bro. (NES) | your opponent | Knock each other off the platform. Even the medium one is not easy |
| Firebrawl (Mega Drive) | your opponent | A quick duel with fireballs that both of you jump over |
| Win 4 Fighter (WASM-4) | your opponent | Punch, guard and throw at the right distance |

Choose **With the AI** when the game starts, and how good it should be. You can also watch two of
them play, and take over at any moment. If a round goes wrong, rewind it: the AI goes back in time
with you.

Each of these players is a small neural network that learned one game by playing it for millions
of moves, on one home computer. In Super Tilt Bro., Super Uwol! and disk-0 MADNESS it began with
random buttons. In all the others a few simple written rules showed it the way at first, and then
it went on alone. In Kitty Game it also has a good nose: it is told which way
leads to the next kitten, and in Miss Input 2 it knows the maps of the caves. A teammate also learned beside older versions
of itself and beside somebody who does nothing, because it cannot know who you are. The networks run
in your browser and need no server. [How they learned, and how to train your own](training/README.md).

## An AI that rewinds its mistakes

An AI plays a small puzzle game with random moves. When it makes a mistake it
rewinds and tries again, and every attempt is drawn as a tree you can click
through.

In *Libbet and the Magic Floor*, taking back one move cleared 212 of 242 floors, against 131
for starting the floor again. In *Big2Small*, on seven puzzles that can be lost without any
sign, the same rule solved 0 of 170 runs, while the best way of going back to saved positions
solved 160.

An emulator is a program that runs console games. A save state is a copy of the whole
machine at one moment, and loading one is the "rewind".

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/demo.png">
  <img src="docs/images/demo.gif" alt="An AI plays at random, falls through trap doors, rewinds each fall and clears the floor while its tree of attempts grows">
</picture>

*A short run, picked from 400 layouts. Moves are sped up and presses that did nothing
are left out.*

**Also here:** a [Game Boy emulator](#a-game-boy-emulator-built-for-rewinding) in Rust
whose save states take 2 microseconds, and a [battle solver](#battle-coach-and-solver)
that estimates the best move in a Pokémon battle by playing it hundreds of times.

**Status:** prototype. The search uses this project's own emulator, or
[PyBoy](https://github.com/Baekalfen/PyBoy) if you have not built it. The clickable
search tree supports only *Libbet and the Magic Floor*.

## Get a copy

You need this only for the AI, the tools and the player for your computer.

```sh
git clone https://github.com/SammySN-car/rewind-tree.git
cd rewind-tree
```

Run every command below in this folder. *Libbet* is included. The parts about GBA and DS
games need commercial games, which are not supplied.

## Play the puzzle and watch the AI

**[Play it now](https://sammysn-car.github.io/rewind-tree/web/).** Play the puzzle yourself, hold
**R** to run time backwards, and watch the AI do the same.

To run your own copy you need only Python, which serves the page:

```sh
python -m http.server --bind 127.0.0.1
```

Then open <http://localhost:8000/web/>. An hour of play needs about 6.4 MB to rewind to
any frame. Sound is off until you turn it on, and also runs backwards when you rewind.
The page was tested in Chrome only. [How it works](web/README.md).

## Try it

Needs Python 3.10 or newer. To keep it apart from your other Python packages, first run
`python -m venv .venv`, then `.venv\Scripts\activate` on Windows or
`source .venv/bin/activate` on Linux and macOS.

```sh
python -m pip install .
rewind-tree tree --rule undo --floor 4x4 --seed 8 --open
```

`--seed` picks the layout, which is one arrangement of tiles, and the random moves. There
are 256 layouts, 0 to 255; larger numbers repeat them with other moves. The command writes
one HTML file to `runs/` in the current folder and opens it. Click a square to see the game
at that moment, use the arrow keys to move along the tree, or press **Regrow the tree** to
watch the search happen.

![A tree of attempts beside the game screen for the selected move](docs/images/tree.png)

*This picture shows a run with another rule, so yours will look different.*

To change the code, install it with `python -m pip install -e ".[dev]"` instead. Your
changes then count at once, and the tools for the tests come with it.

### Build the faster emulator

`rewind-tree` works without this step, using PyBoy. This project's own emulator gives
the same results and was [17 times faster](docs/results/rust-core.md#against-pyboy) in
one test of whole searches. [The player that learns](#can-it-learn-from-its-mistakes)
needs it. Install [Rust](https://rustup.rs), then:

```sh
cd core
cargo build --release
cd ..
```

An installation with `-e` finds it by itself. After a plain `pip install .`, name the
library that was built, in every new terminal. It must be the file, not its folder.

Windows, in PowerShell:

```powershell
$env:REWIND_GB_LIB = "$PWD\core\target\release\rewind_gb.dll"
```

Linux (on macOS the file is called `librewind_gb.dylib`):

```sh
export REWIND_GB_LIB="$PWD/core/target/release/librewind_gb.so"
```

If the variable names something that is not this library, the commands that would use it stop
and say so. If it is not set, they use the library in `core/target/release/` of an
installation with `-e`, if it has been built, and otherwise PyBoy.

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
same 242 layouts, with a limit of 60,000 frames on 4x4 tiles, 100,000 on 6x4 and 150,000
on 6x6. A frame is one picture of the game, about 1/60 second.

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

A run that did not clear the floor counts as the whole limit. One of the 242 layouts,
6x6 seed 115, was let in by mistake: a trap door lies in front of its exit, so no rule
could clear it. That changes no ranking, and it is kept so that the published runs can
be repeated.

![Playing time each rule needed compared with taking back one move](docs/images/rewind-study.svg)

**What it shows.** Taking back one move beat starting again: it cleared 212 layouts
against 131. It was also faster than both archives. How far you rewind mattered little:
two moves back did as well as one, and four or eight cost slightly more time.

The archives also jumped after every 100 moves without a fall, which interrupted good
runs. In an extra run without that, on the 142 layouts of 4x4 and 6x4, `archive` cleared
95 instead of 29 and `archive-progress` 125 as before, both fewer than `undo` (130).
That run was not in the plan.

**What changed.** An earlier study with 10 layouts per size called `undo` and
`archive-progress` a tie. With 242 layouts, `undo` needs less time. Whether it also
clears more floors is still open (212 against 204).

**What it does not show.** In this game the move before a fall is never a dead end, so
there is little reason to go back further. The search finds a route for one known layout
and does not learn; the player in the next section does.

**How it was checked.** The [plan](docs/results/rewind-study-plan.md) was written before
the runs, on layouts not used before. As with the other studies here, plan and results
were published together, so the public history cannot show which came first. All 1,427
winning routes were replayed from power-on without rewinding and ended with identical
memory. A random 60 were also played in PyBoy, a separate emulator, and all 60 matched
move for move. The [full results](docs/results/rewind-study.md) have the error ranges,
limits and every run.

To repeat the smallest of the three sizes:

```sh
rewind-tree study --floors 4x4 --first-seed 34 --seeds 52 --frames 60000 --out runs/4x4.csv
rewind-tree compare runs/4x4.csv --confirm 20
```

With 4 processes the first command takes about 3 minutes with the Rust emulator, longer
on a busy PC, and about half an hour with PyBoy. The first figure comes from the times
saved in the published CSV and leaves out replaying the winning routes. The second is
scaled up from a test with 3 of the 52 layouts.

### Can it learn from its mistakes?

Yes. A small network learned from random play on 119 floors, then played 158 new ones
without rewinding. It cleared 93% of its attempts, and 87% in a repeat with
other floors.

![Share of new floors each player cleared](docs/images/learned-player.svg)

The game hides its trap doors, but the tile shades give them away. The network learned
this by falling in. With the falls left out of its lessons it cleared 51%, no better
than a hand-written player that knows the rules but not the trap doors.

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
and without its falls and two hand-written ones, less play to learn from, and few
floors. The second is the whole study and takes about half an hour with 3 processes.

### Can it learn the hard trap doors too?

Mostly. Some trap doors only show if you follow the moves that lead on from them. A network
built to do that learned them by falling in. On 610 fresh floors it cleared 99% of its games,
against 86% for the kind of network above. On 200 floors with such trap doors it was 90%
against 21%.

The 93% above and this 86% do not contradict each other: the 93% was on other floors, none of
them of the largest size, 8x6. In this study's own first test, on 226 floors, the same kind of
network had 89%.

**But the idea of following the moves was ours, and with it no network is needed.** A
simple rule with nine choices, fitted to the same falls, did slightly better still. We
added that rule after an independent check pointed out it was missing. That check was made
within this project, by separate code written apart from the study; it was not a review by
outside people.
[Results and limits](docs/results/foresight.md).

### When does rewinding help a learner?

Small networks learned *Libbet*'s rules from play, then played 233 new floors without
rewinding.

- **Taking back mistakes** helped somewhat after random play: 2 to 7 points with much
  play on one floor size, and no clear gain with 40,000 frames on floors of all sizes.
  Making every restart expensive never measurably hurt.
- **Practising** with what it had learned so far helped a lot when there was little play:
  89% of new floors cleared, against 39% after random play. Most of that lead is one
  rule. The random players opened the exit but had not learned to walk out; told that
  rule, they cleared 85% to 90% too. With four times the play, random play caught up.

[Results and limits](docs/results/when-rewinding-helps.md).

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

This needs the game, which is [a separate download](roms/README.md). It writes to
`runs/`; without `--puzzles` and `--seeds` it takes a few hours.

## Play your own games on your computer

`python -m rewind_tree.player` opens a player for Game Boy, Game Boy Advance and DS games in
your browser. It uses the two emulator cores named in the [next
section](#play-your-own-gba-and-ds-games-step-by-step). No commercial games are supplied.

- Put your games into `roms/`. A patch (`.ips`, `.ups`, `.bps` or `.xdelta`) goes into
  `roms/patches/` and becomes a game of its own; your original is never changed. If a patch
  does not find its game, name it `NAME.for.ORIGINAL.ips`.
- Hold **R** to go back in time. Save inside the game as usual: rewinding never touches
  that save, and three older ones are kept.
- The player answers only this computer. Your saves are in `runs/player/`.

It has only been run on Windows. Press Ctrl+C in the terminal to stop it.

## Play your own GBA and DS games step by step

**You need your own copy of a commercial game; none is supplied.** Everything about
*Libbet* above works without one.

`rewind_tree.play` is meant for an AI agent, or a patient person. Each call presses
some buttons, saves a screenshot and a numbered step, and can start from any earlier
step.

```sh
python -m rewind_tree.play mygame --rom roms/game.gba "start .120 a*3"
python -m rewind_tree.play mygame "up#3 a"
python -m rewind_tree.play mygame --from 0 "left#2 a"
```

It needs two libretro cores, which are emulators packed as libraries:
[mGBA](https://mgba.io) for GBA and [melonDS DS](https://github.com/JesseTG/melonds-ds)
for DS. Get them from the [libretro build
server](https://buildbot.libretro.com/nightly/windows/x86_64/latest/) and unzip them to
`cores/mgba/` and `cores/melondsds/`. It has only been run on Windows. `cores/` and
`runs/` are looked for in this repository, or in the current folder after a plain `pip
install .`. Git ignores games and cores.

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

**This also needs your own copy of the game, and the cores from the section above.**

The coach plays a saved Pokémon battle hundreds of times in the real game to find a good
plan. The solver practises, learns what every move does, and estimates the best move for
every position. Then it plays new battles to check its own prediction.

```sh
python -m rewind_tree.coach plans mygame 11
python -m rewind_tree.solver mygame 11 --solution runs/mygame.solution.json
python -m rewind_tree.coach review mygame 11 "Growl Tackle" \
    --solution runs/mygame.solution.json --page runs/fight.html
```

`11` is a step saved by `rewind_tree.play` after a battle began but before its first
question. `review` goes through one fight and says whether it turned on a choice or on
luck.

| Battle | Simple plan | Better plan |
|---|---|---|
| Emerald, our Mudkip (7 of 25 HP left) against May's Treecko | Tackle every turn: 21% won | Solver: 46% won; Mud-Slap first, then Tackle does as well |
| Platinum, Barry's Piplup | Scratch every turn: 31% won | Leer first, then Scratch: 90 of 90 won |
| FireRed, first rival | Tackle every turn: 80% won | None found: solver 82%, too close to call |
| Emerald, a Lass's two Pokémon against Mudkip and Wingull | Tackle first, then Water Gun: 75% won | Solver, which may switch: 90% won |
| FireRed, a Camper's two Pokémon against Bulbasaur and Pidgey | Vine Whip every turn: 99% won | None: the solver does worse, 97% |

The solver is not always better: in the last battle it lost to repeating one move. In the two
team battles it also won 3 to 6 points less often than it promised. It does not understand
healing, poison and similar conditions, or recoil, and warns or refuses when it notices them.

The coach and the solver learn the opponent from replays of the same battle, which somebody
who meets it for the first time cannot do.

They support only some versions of five games, and the solver has been tested only in
FireRed and Emerald. Details, error ranges and limits:
[solver](docs/results/battle-solver.md), [coach](docs/results/battle-coach.md), [team
battles](docs/results/team-battles.md), [Pokémon Black](docs/results/pokemon-black.md).

## A Game Boy emulator built for rewinding

`core/` is a small Game Boy emulator written from scratch in Rust. The whole machine is
one flat block of memory, so saving is a plain copy. Measured with `rewind-tree measure`
on one busy Windows 11 PC, single runs with *Libbet*:

| | PyBoy | This core, from Python |
|---|---|---|
| Save | 17 ms | 0.002 ms |
| Load | 4.5 ms | 0.002 ms |
| Size of a saved state | 153,532 bytes | 17,096 bytes |
| Frames per second, not drawn | 5,423 | 55,913 |

These numbers move a lot on a busy PC: without sound, the same PyBoy ran at anything
from 3,800 to 10,500 frames per second
([details](docs/report.md#pyboys-speed-measured-again)). [How to build
it](#build-the-faster-emulator).

It also runs Game Boy Color games and has sound, which is off unless you ask for it. It
passes many public test programs, among them all 87 mooneye tests for the original Game
Boy (66 for picture and processor, 21 for cartridges). It was adjusted to match one set
of test pictures, so those are no independent proof. It still gets some rare timing
wrong, more often on the Color. [Scores, speed and limits](docs/results/rust-core.md).
Use an established emulator to play games.

## Project layout

```text
src/rewind_tree/   game wrapper, search rules, study runner, tree viewer, step
                   player, battle coach and solver, learned player
  player/          the player for games on your own computer
core/              the Game Boy emulator, in Rust
web/               the page: play, rewind and watch the AI
  play/            the player for other games: emulators, free games, AI players, page
    ps2/           the PlayStation 2, with an emulator of its own
training/          how the AI teammates and opponents learned
tests/             checks against the game's own rules
roms/              the bundled game, its licence and credits
docs/              report, research notes and study results
```

## Tests

The tests need the tools that a plain `pip install .` leaves out:

```sh
python -m pip install -e ".[dev]"
python -m pytest
ruff check .
```

The tests take about half an hour. Around 110 skipped tests are normal: they need *Big2Small*,
the GBA and DS emulator cores or the public Game Boy test programs, which are not included.
Build [the Rust emulator](#build-the-faster-emulator) first: without it about 200 are
skipped. The tests of the page are skipped without Chrome.

## Credits and licence

*Libbet and the Magic Floor* is by Damian Yerrick, from a concept by Martin Korth, and
is included unmodified under the zlib licence; see [`roms/README.md`](roms/README.md).
*Big2Small* is by Matthew D. Steele, under GPL-3.0-or-later. It is not included. The
memory addresses and terrain numbers used here come from its source and symbol file. A
first Python model of its rules, used for the published runs, was written after reading
that source. It has been replaced by one written from a description and experiments by
an author who had not seen the source, except for one small correction. Both give
identical results.

`web/rewind_gb.wasm` is this project's emulator, compiled. It also contains parts of the Rust
standard library (MIT or Apache-2.0) and of
[dlmalloc](https://github.com/rust-lang/dlmalloc-rs), its memory allocator (MIT or
Apache-2.0).

The browser page uses the typeface [Anybody](https://github.com/Etcetera-Type-Co/Anybody),
under the [Open Font License](web/anybody-licence.txt).

The player in `web/play/` contains the emulator
[dingbat](https://github.com/mattrbeck/dingbat) by Matthew Beck (MIT) and [17
more](web/play/cores/README.md) under their own licences; all notices are in
[`LICENCES.txt`](web/play/engine/LICENCES.txt). PlayStation 2 games run in
[Play!](https://github.com/jpd002/Play-) by Jean-Philip Desjardins (BSD 2-Clause), with [changes of
this project](web/play/ps2/source/README.md). The free games there belong to their authors
and keep their own licences, some of them for non-commercial use only. Each folder in
`web/play/games/` has a `LICENCE.txt` with the author, the terms and the source. The
pictures of the player above show Tobu Tobu Girl Deluxe (Tangram Games, CC BY 4.0) and Delve
(Michal Pandyra).

These are used but not included:

- [PyBoy](https://github.com/Baekalfen/PyBoy) (LGPL-3.0), NumPy (BSD-3-Clause and
  others) and Pillow (MIT-CMU), which `pip` installs.
- The emulator cores [mGBA](https://mgba.io) (MPL-2.0) and
  [melonDS DS](https://github.com/JesseTG/melonds-ds) (licence on its page).
- The [test programs](docs/results/rust-core.md#where-the-test-programs-come-from) for
  the Rust emulator.

Memory addresses and structures for FireRed, Emerald, Platinum and SoulSilver come from
the [pret](https://github.com/pret) decompilations, projects that rebuild the source of
these games. No files from the games are included.

This project's own code is under the [MIT licence](LICENSE).
