# The page: play it, rewind it, watch the AI

The Rust emulator from `core/`, compiled to WebAssembly, running *Libbet and the Magic
Floor* in the browser. There is nothing to install and nothing is sent anywhere.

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
| `rewind_gb.wasm` | `core/`, compiled; built from commit `1e84760` |

## Going back in time

The emulator repeats itself exactly, so the history only keeps one byte for the buttons
of each frame. Twice a second it also saves what differs from the start of the floor. To
show a moment, the page loads the save before it and plays at most 30 frames.

If you let go in the middle of a move, you go back to just before it. Otherwise it would
only end the same way again.

One hour of random play on a 6x6 floor, in Chrome on a busy PC:

| | |
|---|---|
| History | 5.5 MB (complete states for every frame: 3.7 GB) |
| Going back one frame | 0.6 ms in the middle, 2.1 ms at worst |
| Going to any moment of the hour | 0.6 ms on average |
| One frame of play | 0.03 ms, or 0.12 ms when drawn |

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
(83,861 bytes, SHA-256 `64f94fa86ef4fa04e73441f1fe299af634e6a04731d5823865c073b1446e09f3`).
Another system or version gives a file that differs in a few names but plays the same.

## Tests

`pytest tests/test_web.py` drives the page in a real Chrome without a window: keyboard,
mouse, touch, the AI, and going back to random frames. It is skipped if Chrome is not
installed; `CHROME` can name another copy.
