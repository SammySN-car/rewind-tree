# The engine of the player for other games

It runs games for 21 consoles, for the engine of Doom and Jump 'n Bump in the browser, and can take back any moment of them. The page
only uses `client.js`. There is no build step for the files here, and nothing is sent anywhere.

| File | What it does |
|---|---|
| `client.js` | What the page sees: the list of games, opening one, saves, what is kept |
| `worker.js` | One worker for each running game |
| `player.js` | Timing, rewinding, the timeline and moments |
| `history.js` | A second worker: states, stored as what changed, and compressed |
| `helper.js` | How the first asks the second, and what happens if that one has stopped |
| `core.js` | An emulator, one of `../cores/*.wasm` |
| `cart.js` | Runs a WASM-4 game, which is WebAssembly itself |
| `systems.js` | The consoles: which emulator, which files, which buttons |
| `load.js` | Gets files from this site, again if the connection falls asleep |
| `pilot.js` | The AI that plays any of these games |
| `zip.js` | Finds the game in a .zip file |
| `files.js` | Reading a game's file and checking it |
| `patches.js`, `lzma.js`, `sums.js` | IPS, UPS, BPS and xdelta patches, and checksums |
| `saves.js`, `store.js` | What a cartridge remembers, and where the browser keeps it |
| `pictures.js` | Small pictures for the timeline |

## Going back in time

The emulator repeats itself exactly if it gets the same buttons and the same time of day. So
the history keeps those for each frame, and a whole state 4 times a second (2 for DS and
PlayStation). To go back, it loads a state and plays the frames after it again. The clock that a game sees comes
from the history too, not from the computer.

A few of the emulators are not that exact. In our tests the pictures after going back were the same, but
the sound of Mega Drive, Neo Geo Pocket and Virtual Boy games can differ a little for a moment.

Jump 'n Bump has no states of its own. There the state is the whole memory of the emulator, 3.3 MB, which is
simple and exact, but fits only the very build that made it. A state says which one that is, and `core.js` refuses
those of another. So a new build of that emulator ends the places and moments that were kept with the old one.
Doom's engine has nothing that a game saves by itself, and no menu for it here: the place where you are is kept for you.

On a device with 8 GB of memory the history has 10 minutes, or 5 for DS and PlayStation, and at most 192 MB.
With less memory it is shorter. If its worker stops, a new one begins with an empty history. Going back runs up to 8 times as fast as playing if the button is
held, but always at normal speed for DS and never above 2× for PlayStation.

## What is kept, and when

Everything is in IndexedDB, under the SHA-256 of the game after patching, so the same game
always finds its save.

| | |
|---|---|
| Saves of the game itself | When the game has written nothing for half a second (GBA and DS: 1.5 seconds) of its own time, with 3 older versions |
| The place where you are | Every 2 seconds (5 for Jump 'n Bump, 10 for DS and PlayStation), on pause, when the page is hidden or closed, and as soon as the game begins to save |
| Moments | At once. The 20 newest automatic ones are kept, and all of your own |
| The game's file | Only if you ask for it |

A page that is reloaded or closed does not always have the time to say so. So the place is stored with the first
byte that a game saves, and again up to ten times a second (DS: every 2 seconds) until the save is complete.

A DS game often writes what is there already, for as long as 13 seconds in the middle of a save. The memory shows nothing
of that, but the chip that holds it does: `chip()` of the core. So a save is complete when both have rested. Should a
chip never rest, 30 seconds without a change of the memory are enough.

Half a save never takes the place of a whole one: a game that is left while it saves goes on saving when it is
opened again, and a restart begins with the last whole save. Only a game that writes for more than a minute without
end is stored as it is, marked as unfinished, with the last whole save behind it. An older save can be put back. If a
save cannot be written, the player is told and can export it, and it is tried again.

A game can only run in one tab. Another tab that opens it lets the first one save and stop.

## The AI

`pilot.js` plays any game but those for DS and discs above 64 MB, which are too large to be there twice. It sees only
pictures, made very small, and remembers them. One that it has not seen before is progress. While one step
is played, it tries ways to go on from there on a second machine that nobody sees, and takes the way with the
most new pictures. When nothing new comes for a while, or the game is back at its beginning, it goes back in
time, further with each failure.

Nine games, three times each, 45 seconds of play: it saw more different pictures than pressing buttons at
random in 22 of 27 runs, the same number in one, and fewer in 4. So it explores better than chance, but it does
not understand a game, and nothing here says that it can finish one.

What it does is never stored. The place from before is under Moments.

## Patches

UPS, BPS and most xdelta patches carry checksums, so a wrong game or a damaged patch is refused.
IPS patches have none: the game is only checked for whether it can start, and the page says so.

## Free games

`../games/games.json` lists them. Each folder in `../games/` has the unmodified game, a picture of it,
and `LICENCE.txt`, which also says where the file and its source are from. The GBA, DS and Mega Drive files are
called `game.bin`. *Libbet* is the file in `roms/libbet/`, so the site has to be served from the
repository's main folder. Some of the games may only be shared free of charge and unmodified.

## Tests

`pytest tests/test_play_engine.py` runs the engine in a real Chrome, with the free games.
