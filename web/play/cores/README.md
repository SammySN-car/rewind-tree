# The emulators for the browser

`dingbat.wasm` plays Game Boy, Game Boy Advance and DS games and comes first here. The others are
[below](#the-others).

`dingbat.wasm` is [Dingbat](https://github.com/mattrbeck/dingbat) by Matthew Beck (MIT licence, see
[LICENCES.txt](../engine/LICENCES.txt)). It is plain WebAssembly: it needs nothing from the browser, not even
a clock, and gets the time of day with every frame.

| | |
|---|---|
| Source | commit `de75a843b9108fd8d76714e9a96f3454d5a7065d` |
| Change | `dingbat/one-copy.patch`: a DS game is in the memory once instead of twice |
| Around it | `dingbat/src/lib.rs` |
| Made with | Rust 1.100.1 on Windows, libraries as in `dingbat/Cargo.lock` |
| Size | 2,431,065 bytes |
| SHA-256 | `6b28bec68ff09a1ada98160364f5102eb2cc432348c8148ea078ec3d38617080` |

To build it again (about a minute; it needs Git and the network):

```sh
rustup target add wasm32-unknown-unknown
RUSTUP_TOOLCHAIN=1.100.1 python web/play/cores/build.py
```

It stops if Rust has another version, and compares the result with the checksum above. All builds so
far, in different folders, gave the same bytes. Another system may give a file that differs but plays the same: then
the script says so and ends with an error, and `--any` lets another version of Rust try.

## The others

They have the interface of [libretro](https://www.libretro.com/), and `libretro/shim.c` gives each the same
few functions that dingbat.wasm has. So the page plays, saves and rewinds them all in one way. None needs
anything from the browser, and none contains a console maker's program code: the PlayStation, the Pokémon
mini and the Neo Geo Pocket have free replacements for it. Vectrex is missing for that reason, as its emulator has the
original start-up program inside.

| File | Consoles | Licence | Bytes |
|---|---|---|---|
| `fceumm.wasm` | NES (FCEUmm) | GPL-2.0-or-later | 1,274,056 |
| `snes9x.wasm` | Super Nintendo (Snes9x) | Snes9x licence: not for commercial use | 2,966,508 |
| `genesis.wasm` | Mega Drive, Master System, Game Gear and SG-1000 (Genesis Plus GX) | Genesis Plus GX licence: not for commercial use | 2,958,857 |
| `pce.wasm` | PC Engine (Beetle PCE Fast (Mednafen)) | GPL-2.0-or-later | 693,241 |
| `psx.wasm` | PlayStation (PCSX-ReARMed) | GPL-2.0-or-later | 911,708 |
| `stella.wasm` | Atari 2600 (Stella 2014) | GPL-2.0-or-later | 1,018,468 |
| `prosystem.wasm` | Atari 7800 (ProSystem) | GPL-2.0-or-later | 94,180 |
| `handy.wasm` | Atari Lynx (Handy) | Zlib | 167,853 |
| `ngp.wasm` | Neo Geo Pocket (Beetle NeoPop (Mednafen)) | GPL-2.0-or-later | 239,386 |
| `wswan.wasm` | WonderSwan (Beetle Cygne (Mednafen)) | GPL-2.0-or-later | 221,852 |
| `vb.wasm` | Virtual Boy (Beetle VB (Mednafen)) | GPL-2.0-or-later | 141,881 |
| `pokemini.wasm` | Pokémon mini (PokeMini) | GPL-3.0-or-later | 222,657 |
| `potator.wasm` | Supervision (Potator) | Unlicense | 57,107 |
| `wasm4.wasm` | WASM-4 (its own native runtime) | ISC | 40,728 |
| `ardens.wasm` | Arduboy (Ardens) | MIT | 517,872 |
| `jumpnbump.wasm` | Jump 'n Bump | GPL-2.0-or-later | 75,706 |
| `prboom.wasm` | Games for the engine of Doom (PrBoom) | GPL-2.0-or-later | 2,059,652 |

Sources, commits, options and checksums are in `libretro/cores.json`, the licence texts in
`libretro/licences/`. **Snes9x and Genesis Plus GX may not be used commercially.**

A Neo Geo Pocket game saves into its cartridge, so its state grows with the first save. The
shim takes care of that (`SAVES_IN_ROM`), or no rewind could go back past a save.

Some have a patch beside `cores.json`. ProSystem did not know the instructions of the 6502 that
its makers never wrote down, and many newer games for the Atari 7800 use them. PCSX-ReARMed has
two changes. Its states left out a few parts of the machine, such as the timers' exact place, so
a game could go on a little differently after a rewind. And when a game sent several lists of
drawings that point to each other, it drew only the first, so The Stacks had no text. Genesis
Plus GX forgot every tile when it loaded a state of a Game Gear game, so the picture stayed empty
after a rewind.

The Virtual Boy has two pads. The buttons X, Y, L2 and R2 are its right one (`VIRTUAL_BOY`).

For the PlayStation the shim also adds the memory card to the states, and hands over the disc as
a file, as this emulator reads nothing else (`PLAYSTATION`). Its second pad is only plugged in
while somebody plays with it: some games would wait for that player for ever.

`wasm4.wasm` has no interpreter in it. A WASM-4 game is WebAssembly itself, so the browser runs it,
with 64 KB of memory of its own and nothing but the console's functions
([cart.js](../engine/cart.js)). `wasm4.patch` adds that and the values of the game's variables to
the states. `ardens.patch` builds only the part of Ardens without windows and debugger, and its
states have all that a game needs to go on in exactly the same way. An Arduboy game may also be an
.arduboy file, with the contents of the additional memory chip (`STATES_GROW`: its states are longer).

### Two engines for the PC

They play no console but the data file of a game: `.dat` for Jump 'n Bump, `.wad` for Doom's engine.

**Jump 'n Bump has no saved states.** Its shim (`WHOLE_MEMORY`) tells instead where the memory in use
ends, and `core.js` copies all of that. The program rests between two frames, so nothing else is to be
known. The game's file is let go after the start, as the emulator has unpacked it. Each build has a
`mark` in its memory, made from its source and settings, because in another one everything may lie
elsewhere: a state with another mark is refused. The patch gives the page a block to look at with the
rabbits and the level, lets a rabbit jump with Up as well, and ends the start if the file is not one of this game.

**PrBoom's states** are kept only as long as they are (`SHORT_STATES`), as it asks for room for the
largest level there could be. The `.wad` is not copied: the emulator thinks that it maps a file into its
memory (`MAPS_A_FILE`). Its states left things out, so the patch adds them: the pictures that melt
into each other, the screens between levels and at the end, the menu, the map and where its music
is cut. Options, saving and leaving are gone from the menu, as they are in no state or do nothing on a page. Its own data
file `prboom.wad` is inside. The emulators of Roland's SC-55 and SC-88 are left out: they do nothing without
those devices' programs, and one has another licence.

To build them again you need Git, GNU make, Python and Emscripten 7.0.5 on the path:

```sh
python web/play/cores/libretro/build.py            # all, or name some
```
