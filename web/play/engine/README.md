# The engine of the player for other games

It runs games for 21 consoles, for the engine of Doom and Jump 'n Bump in the browser, and can
take back any moment of them. The page only uses `client.js`. There is no build step for the files here, and nothing is sent anywhere, unless [two people play
over the internet](#two-players-over-the-internet).

| File | What it does |
|---|---|
| `client.js` | What the page sees: the list of games, opening one, saves, what is kept |
| `worker.js` | One worker for each running game |
| `player.js` | Timing, rewinding, the timeline and moments |
| `together.js` | The same for two people who play over the internet |
| `wire.js` | The messages between those two, and what is refused |
| `history.js` | A second worker: states, stored as what changed, and compressed |
| `helper.js` | How the first asks the second, and what happens if that one has stopped |
| `core.js` | An emulator, one of `../cores/*.wasm` |
| `flash.js` | What a Neo Geo Pocket game saves into its own cartridge |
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

The emulator of the Mega Drive, Master System, Game Gear and SG-1000 leaves the memory of the cartridge out of its
states. So `core.js` puts it behind them, and it goes back with the game like that of all others.

A Neo Geo Pocket game saves into its own cartridge. Its emulator hands that out only within a state, and
`flash.js` takes it from there and puts it back. A file is the same as an `.ngf` file of other emulators. If a game's
file is shorter than its chip, the rest is added, as the game would otherwise save beyond its end.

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

Who goes back more than ten seconds and closes the page there comes back to that place. The point they came from
is a moment then, as when they play on from there. It is stored at once as it is and packed later, on the next visit if need be.

When a free game gets a newer file, its saves go over to that. Its places and moments cannot, as they belong to the
very program that made them. A free game that is gone stays among the visitor's own ones, so that its save can be exported.

A page that is reloaded or closed does not always have the time to say so. So the place is stored with the first
byte that a game saves, and again up to ten times a second (DS: every 2 seconds) until the save is complete.

A DS game often writes what is there already, for as long as 13 seconds in the middle of a save. The memory shows nothing
of that, but the chip that holds it does: `chip()` of the core. So a save is complete when both have rested. Should a
chip never rest, 30 seconds without a change of the memory are enough.

Each byte of that memory counts, and only a clock behind it does not, which changes without a save.

Half a save never takes the place of a whole one: a game that is left while it saves goes on saving when it is
opened again, and a restart begins with the last whole save. Only a game that writes for more than a minute without
end is stored as it is, marked as unfinished, with the last whole save behind it. An older save can be put back. If a
save cannot be written, the player is told and can export it, and it is tried again. A game without a memory
for saves takes none from a file.

A game can only run in one tab. Another tab that opens it lets the first one save and stop.

## Two players over the internet

This is a beta. It has been tried with two browsers on one computer, also with a slow and unsteady way that was
simulated between them, but not yet across two home networks, nor with real phones.

Both browsers run the same emulator, and only the buttons travel. A frame is played when the buttons of both are
there for it. So what somebody presses counts a few frames later on both sides, between 1 and 15, as
long as it needs to travel. Each side measures how early the buttons of the other one come, and who is ahead goes
up to 4% slower. Every two seconds both compare a checksum of the whole machine.

**Why not in another way.** Playing on without the friend's buttons and correcting that later would hide the
delay. But going back a few frames and playing them again gave another state in our test for the Mega Drive, Master
System, SG-1000, Atari 7800 and Lynx, and then the two would slowly part. Two machines with the same buttons from
the start stayed the same in all 32 games that we tried. Sending picture and sound instead takes 10 to 30
times as much data, makes the picture softer, and only one of the two would have it at once.

**It begins with a machine that was just switched on**, with the first player's clock and without a save. So no
game, no save and no state of a machine has to be sent. Nothing is stored either, not even what somebody saves inside
the game, and the page tells both before they agree. The place and the saves of both stay as they were. With a file of their own both need the same one, and the page compares its SHA-256.

**Going back** is only possible for both. A button takes them back a few seconds, to a copy that each has kept
itself and whose checksums were alike. The same happens if the machines ever differ, and after the third
time in a minute the game ends and says so. A pause, an open dialog or a hidden page of one stops both.

**Connecting.** There is no server of ours. The invitation and the answer hold what the browsers need to find each other:
their addresses, a fingerprint of the encryption, two passwords for this one connection and the game. They are in the part
of the link after `#`, which browsers do not send to the site. For a file of their own the invitation also holds the
game's name and SHA-256.

After an answer was pasted, the page tries for five minutes to connect, as a phone puts pages to sleep that nobody sees.

**The same files.** Both pages say a checksum of the emulator and `VERSION` in `wire.js`, which is a checksum of the files that
both need to be alike. After a change of one of them a test fails and says what to write there. If the two differ, each
page gets its files again past the browser's memory, and asks both to reload.

**What is shared.** Each of the two can learn the other's internet address. `STUN` in `../meeting.js` names the one server that
is asked for the own address, and it is asked only after somebody has pressed **Make an invitation** or **Join**. There is no
server that passes the game on if the two networks allow no direct connection. Then it does not work, and the page says so.

**What the friend can do.** Press the second player's buttons, pause, ask to go back or to begin again, and leave. Every
message has a fixed form. Its type, length and all numbers are checked, others are refused, and too many of those
end the game. So do more than six orders to go back within five seconds. A friend with a changed page could still make the game wait, or make it differ until it ends.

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
`pytest tests/test_together.py` connects two players by a simulated bad way, and `pytest tests/test_friend_page.py`
does it with two browsers on this computer. Neither asks a server outside.
