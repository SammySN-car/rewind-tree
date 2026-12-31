# The page: play it, rewind it, watch the AI

The Rust emulator from `core/`, compiled to WebAssembly, running *Libbet and the Magic
Floor* in the browser. Only Python is needed, to serve the page, and nothing is sent
anywhere.

Browsers do not load these files from a folder, so start a small server in the
**repository's** main folder and open <http://localhost:8000/web/>:

```sh
python -m http.server --bind 127.0.0.1
```

| File | What it does |
|---|---|
| `game.js` | The emulator, one move of the game, and the history |
| `search.js` | The rewind rules, and Python's random numbers |
| `tree.js` | Draws the tree |
| `app.js` | Keys, touch, timing and words |
| `sound.js` | Turns sound on and off, and sound backwards |
| `speaker.js` | Plays the samples in the browser's sound thread |
| `wake.js` | Shows the pictures that a rewind undoes, to the right of the screen |
| `look.css` | Colours, type and controls |
| `style.css` | Where things are on this page |
| `anybody.woff2` | The typeface [Anybody](https://github.com/Etcetera-Type-Co/Anybody), under the [Open Font License](anybody-licence.txt) |
| `rewind_gb.wasm` | `core/`, compiled; built from the core in this repository at the same commit |

`look.css`, `wake.js`, `speaker.js` and the typeface are the same files as in the player
for the games on your own computer (`src/rewind_tree/player/page/`). Each folder has its own
copy, because each has to work alone; a test compares them.

## The player for other games

`play/` runs games for 22 consoles and two PC engines in the browser, with the same rewind: free
games that come with it, or a file that the visitor opens. The file is read on the visitor's
device and is not sent anywhere, not even when two people play over the internet. Open <http://localhost:8000/web/play/> with the server from above.

PlayStation 2 games are in the same list, but `play/ps2/` runs them, with another emulator and
without rewind: see [its README](play/ps2/source/README.md). That emulator needs memory shared
between threads, so `play/sw.js` gives the page the headers for it when such a game is opened.

| File | What it does |
|---|---|
| `play/index.html`, `front.js`, `front.css` | The first view, opening files, and what the browser keeps |
| `play/demo.js` | The puzzle in the first view, playing by itself |
| `play/shop.js` | The shelves of the free games, and the search |
| `play/download.js` | Loads a free game, with progress and a way to stop it |
| `play/view.js`, `stage.js`, `player.css` | The player: what it is made of and what it does |
| `play/link.js` | The connection to an engine, whatever carries it |
| `play/friend.js` | Playing with a friend over the internet: the invitation and the answer |
| `play/meeting.js` | The direct connection between the two browsers, and the codes for it |
| `play/console.js` | How each console looks: its case, buttons and screen |
| `play/screen.js`, `tape.js`, `input.js`, `sound.js`, `settings.js` | Its parts |
| `play/engine/client.js` | The engine, which runs beside the page |
| `play/partners/` | The AI players for the second controller; [how they learned](../training/README.md) |

Everything from `view.js` to `settings.js`, with `speaker.js` and `wake.js`, is the same as in
the player on your own computer, which connects it to a program instead; a test compares the
files. The page can be installed as an app. It has no service worker, so an old version can
never be shown, but it does not work without a network either.

Nothing of the emulator is loaded before somebody starts a game. A rule in `index.html` (a
Content-Security-Policy) lets the page load files only from its own site, and run no scripts
that are written into the page. That rule does not cover connections between two browsers. The page
makes one only after somebody has agreed to play over the internet, and asks one server for it, which is
named in `play/meeting.js`. A new free game needs an entry in `play/games/games.json` and
a folder; `play/games/list.py` then writes the list of all games. In the entry, `does` tells what the
console's buttons do (`{"a": "jump"}`), and its `main` which one Space presses, if it is not the usual
one of that console. If a game gets a newer file, the SHA-256 of the
old one goes into its `before`, a list with the newest first, and the browser carries over what somebody has saved in it. That of a game
which leaves the page goes into `removed` at the end, so that its players can still export their saves.

## The look

Two colours carry meaning and nothing else is coloured: **yellow is now**, the moment you
are at, and **blue is time running backwards**. While you or the AI rewind, the whole field
around the game turns blue from right to left, the pictures that are undone leave the screen
to the right, and the moves that are undone turn blue in the tree. If your system asks for
less motion, only the colour changes. Light and dark follow your system.

## What the page adds to the game

- **Which moves work.** Libbet can only go to a tile of her own shade or the next one:
  dark, striped, checkered, white, and dark again. The row of tiles under the picture
  marks the shade she is on, and a move that is not possible is explained. The game
  itself is not changed.
- **Another layout.** 51% of the 4x4 layouts have no trap doors, and in others the exit
  cannot be opened without a fall. This button skips both kinds, except on 2x2, where
  there are never any trap doors. It reads the game's map for that, which shows more than
  the picture does; neither you nor the AI are told where the trap doors are. A number
  you type is always used as it is. There are 256 layouts: numbers above 255 repeat them,
  with other random moves for the AI.
- **Back to your game.** Starting the AI, another floor or another layout keeps every
  game you have played in until you close the page.
- **Arrow keys and Space** scroll the page, if there is anything to scroll, when the
  picture is out of sight or your last click was outside the game.

## Going back in time

The emulator repeats itself exactly, so the history only keeps one byte for the buttons
of each frame. Twice a second it also saves what differs from the start of the floor. To
show a moment, the page loads the save before it and plays at most 30 frames.

If you let go in the middle of a move, you go back to just before it. Otherwise it would
only end the same way again.

One hour of random play on a 6x6 floor, in Chrome on a PC:

| | |
|---|---|
| History | 6.4 MB (complete states for every frame: 3.7 GB) |
| Going back one frame | 0.3 ms in the middle, 2.5 ms at worst |
| The same with sound | 0.4 ms in the middle, 5.8 ms at worst |
| Going to any moment of the hour | 0.3 ms on average, 3.8 ms at worst |
| One frame of play | 0.02 ms, 0.08 ms when drawn, 0.18 ms with sound as well |

## Sound

Sound is off until you press **Sound**. You hear the game at normal speed. While you
rewind, the same sound runs backwards, faster and higher as the rewind speeds up. There is
silence while the AI plays faster than normal or shows a rewind, when the game stands
still, and in a hidden tab.

- The history keeps no sound. To rewind, the page plays 12 frames again with sound on, and
  turns the samples round. The game cannot notice: a test compares its whole state after
  every frame with that of a copy without sound.
- Pictures come unevenly, so about 50 ms of sound is kept ready. In 38 seconds of the AI
  at normal speed, every sample that was made came out once and in order, after a start of
  44 ms that is smoothed. This was measured from the samples, not judged by ear. If the page
  is held up for longer than 50 ms, there is a short gap, without a click.
- The loudest sample was 28% of the maximum.
- Browsers only allow this at an address with HTTPS or on your own computer.

## The same search as in Python

With the same rule, floor and layout number, the page makes the same moves as
`rewind-tree tree`: the same tiles, score, falls and frames. The tests compare whole
searches. The page stops after 60,000 frames, or 100,000 on 6x4 and 150,000 on larger
floors.

## Build the emulator again

```sh
rustup target add wasm32-unknown-unknown
python web/build.py
```

Do this after a change in `core/`. The file here was made with Rust 1.100.1 on Windows
(101,061 bytes, SHA-256 `497638c501964d2c12565f04f62c7e7948a9dbaa09b19a4f3726440d5b361a22`).
Another system or version gives a file that differs in a few names but plays the same.

## Tests

`pytest tests/test_web.py` drives the page in a real Chrome without a window: keyboard,
mouse, touch, the AI, sound, and going back to random frames. The tests are silent. They
are skipped if Chrome is not installed; `CHROME` can name another copy.

`pytest tests/test_play_page.py` does the same for `play/`, with a small engine in place of the
emulators (`tests/play_engine.js`).
