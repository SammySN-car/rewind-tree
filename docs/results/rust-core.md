# The Rust core: picture timing, Game Boy Color and sound

`core/` used to draw every line in one piece, so games that change a video register
in the middle of a line looked wrong, and it had no Game Boy Color and no sound. Now it
has all three.
All programs named here come from
[game-boy-test-roms v7.0](https://github.com/c-sp/game-boy-test-roms/releases/tag/v7.0)
([licences](#where-the-test-programs-come-from)).

## How lines are drawn now

`core/src/pipe.rs` works like the real picture unit: a fetcher fills a queue of eight
pixels, and one pixel leaves it per clock tick. This is slow, so it only runs for
lines that need it: when a register changes while the line is being drawn, for one
rare window position, and for colour pictures. All other lines use a formula for
their length and a fast renderer. A test compares both ways on hundreds of random
scenes; they must agree on every pixel and on the end of every line.

## Pictures

The mealybug programs change registers in mid-line. A picture counts only if all
23,040 pixels match.

| Pictures | Before | Now |
|---|---|---|
| mealybug, original Game Boy (`dmg_blob`) | 1 of 24 | **24 of 24** |
| mealybug, Game Boy Color revision C (`cgb_c`) | not supported | **27 of 27** |
| dmg-acid2 | match | match |
| cgb-acid2 | not supported | **match** |
| cgb-acid-hell | not supported | 2 pixels wrong |

Wrong pixels on the original Game Boy before; all are zero now:

| Program | Before | Program | Before |
|---|---|---|---|
| m2_win_en_toggle | 0 | m3_lcdc_win_map_change | 1,636 |
| m3_bgp_change | 2,218 | m3_obp0_change | 432 |
| m3_bgp_change_sprites | 8,764 | m3_scx_high_5_bits | 8,612 |
| m3_lcdc_bg_en_change | 3,605 | m3_scx_low_3_bits | 540 |
| m3_lcdc_bg_map_change | 1,442 | m3_scy_change | 6,639 |
| m3_lcdc_obj_en_change | 146 | m3_window_timing | 509 |
| m3_lcdc_obj_en_change_variant | 1,334 | m3_window_timing_wx_0 | 1,922 |
| m3_lcdc_obj_size_change | 753 | m3_wx_4_change | 11,441 |
| m3_lcdc_obj_size_change_scx | 530 | m3_wx_4_change_sprites | 10 |
| m3_lcdc_tile_sel_change | 1,734 | m3_wx_5_change | 11,270 |
| m3_lcdc_tile_sel_win_change | 2,198 | m3_wx_6_change | 7,503 |
| m3_lcdc_win_en_change_multiple | 8,749 | | |
| m3_lcdc_win_en_change_multiple_wx | 5,707 | | |

How many ticks after a write each register takes effect was measured by trying values
against these same pictures. They are therefore a fit, not an independent check.
Revision D of the Color differs in seven of the pictures, and is not modelled.

## Other programs

"Before" is the build without the exact picture timing, "first" is the one that brought
it, and "now" also has the repairs and the sound described below.

| Programs | Before | First | Now |
|---|---|---|---|
| blargg cpu_instrs, instr_timing, mem_timing | pass | pass | pass |
| blargg oam_bug, original Game Boy | 3 of 8 | 3 of 8 | **8 of 8** |
| blargg dmg_sound, original Game Boy | not run | not run | **12 of 12** |
| blargg cgb_sound, Color | not supported | not run | **12 of 12** |
| rtc3test (cartridge clock), pictures | not run | 2 of 3 parts | **3 of 3 parts** |
| mooneye for the original Game Boy, picture and processor | 66 of 66 | 66 of 66 | 66 of 66 |
| mooneye for the original Game Boy, cartridges | 21 of 21 | 21 of 21 | 21 of 21 |
| mooneye and same-suite for the Color | not supported | 85 of 85 | 85 of 85 |
| gbmicrotest | 380 of 513 | 480 of 513 | 480 of 513 |
| gambatte, original Game Boy | 1,156 of 1,826 | 1,551 of 1,826 | 1,592 of 1,826 |
| gambatte, Color | not supported | 2,495 of 3,278 | 2,543 of 3,278 |
| age, original Game Boy | 3 of 14 | 11 of 14 | 12 of 14 |
| age, Color | not supported | 22 of 35 | 23 of 35 |

`cargo test` checks the blargg, rtc3test and mooneye rows and the pictures if it finds
the programs. It also compares the gambatte programs for the original that report in
hexadecimal with the exact list of known failures in
`core/tests/gambatte_failures.txt`, so a change for the better or the worse is noticed.
The other rows were counted once by hand. gambatte tests that need a recording of the
sound are left out.

The first build with exact picture timing lost ten gambatte tests for the original that
had passed before. They all pass again: the interrupt for a new line and the one for the
end of the last line now join or stay apart as on the real machine, and HALT reads the
next instruction before it sleeps.

Eight gambatte tests that passed without a sound unit now fail. They expected a channel
to be still playing, and before, the end of a sound was only guessed. In the same groups
76 others were gained.

- Color, `speedchange`: `speedchange_ch2_nr52_1a` and `_2a`,
  `speedchange2_ch2_nr52_ds_1a` and `_ds_2a`, `speedchange5_ch2_nr52_1a` and `_2a`
- Color, `sound`: `ch1_init_reset_sweep_counter_timing_nr52_3`
- original, `sound`: `ch1_init_reset_sweep_counter_timing_nr52_1`

## Game Boy Color

Works: double speed, both video banks, all work RAM banks, colour palettes, tile
attributes, sprite order, and block copies to video memory (at once or one per line).
Games made for the original run in colour too, but always with the same standard
palette; a real Color picks others for some games.

In Python, `Machine(rom, color=True)` chooses a Color and `color_picture()` returns
red, green and blue. Without `color`, only games that need a Color get one. `picture()`
still returns grey levels on both.

## Sound

All four channels work, with length counters, volume changes and the pitch sweep. Sound
is off until it is asked for:

```python
game.sound(48_000)  # samples per second, or 0 to stop
game.run(60)
samples = game.samples()  # 16-bit numbers, a column each for left and right
```

A sample is the average level over its time, followed by a model of the capacitors at the
output, which remove a steady level. What the game can read, such as which channels still
play, is the same with and without samples. Samples are not part of a state: after loading
one, the sound simply goes on from there. Tests compare whole states with and without a
listener, and check the pitch, level and sides of a plain tone. The result was not
compared with a recording of a real Game Boy.

A steady level fills at most half of the range of a sample. The capacitors can add as
much again when the level jumps from one end to the other, so nothing is ever cut off. In
random play of about 80 seconds the highest sample was 10,503 in Libbet and 19,163 in
Big2Small, of 32,767. A player can make the sound louder if it takes care of such peaks.

## Cartridge clock

The clock of MBC3 cartridges used to change impossible times, such as 63 seconds, into
possible ones. The chip keeps them and counts on until the bits are used up, and so does
the core now. What remains:

- It counts the time of the emulated game, not of the real world, and stands still while
  the game does not run.
- It is part of a state, but not of the cartridge RAM a caller can fetch and keep.

## Speed and size

Builds took turns in one process on a busy PC, and processor cycles were counted. "Old"
is the build from before the exact picture timing. The numbers are medians for a frame on
two processor cores, against the old build:

| Original Game Boy | First, not drawn | Now, not drawn | Now, drawn |
|---|---|---|---|
| Libbet, title screen | 0% to +16% | **-77% to -78%** | -6% to +3% |
| Libbet, playing | -4% to +3% | **-30%** | -3% to +4% |
| Big2Small, title screen | +16% to +23% | **-59% to -64%** | +4% to +6% |
| Big2Small, playing | +3% to +7% | **-61% to -66%** | +1% |
| dmg-acid2 (sprites on many lines) | +9% to +11% | -72% to -73% | +3% to +7% |
| scxly (an interrupt on every line) | +9% to +12% | **+27% to +30%** | +6% to +7% |
| m3_bgp_change, m3_wx_4_change | 5 to 8 times as long | 5 to 9 times as long | 3 to 5 times as long |

The games were asked for 1,500 frames at a time; asked for one at a time they save less
(title screens about -60% and -53%). The gain comes from HALT: while the processor sleeps
and nobody looks, whole lines in which nothing can happen are skipped at once. A test
compares the state with that of a run without skipping. Programs that wake up on every
line cannot gain from this and pay for the more exact HALT, so scxly got slower again. The
mealybug programs change registers in every line and always need the exact way.

Before sound was added, Big2Small's title screen was still faster: the new build takes 7%
to 17% longer there, about half a microsecond per frame, although that screen never uses
sound. The cause was not found. Other scenes differ by -3% to +4%.

Saving takes -1% to +8% and loading -1% to +11% longer than with the old build.

Sound is far more expensive than the game itself. At 48,000 samples per second a frame
that is not drawn took 100 to 430 µs in random play of Libbet and Big2Small (medians 350
and 180 µs) instead of 2 to 50 µs, on a busy PC. The cost depends on which channels play
and at what pitch, not on the screen: both title screens took about 330 µs. A program
that switches the sound unit off gets it for about 10 µs. That is still more than 2,000
frames per second, but searches should leave sound off.

| Libbet, driven from Python | Original | Color |
|---|---|---|
| Frame, not drawn | 14 µs | 29 µs |
| Frame, drawn | 69 µs | 399 µs |
| Save | 0.9 µs | 1.9 µs |
| Load | 0.9 µs | 1.7 µs |

A state of an original Game Boy grew from 16,960 to 17,096 bytes, 64 of them for sound. One
of a Color has 49,992 bytes. Both come on top of the cartridge's own RAM. States saved by
earlier builds are refused.

### The same game, however it is run

A search only makes sense if a frame has the same result every time. These things may not
change it: drawing all, some or no frames, running many frames at once or one by one,
making sound, and going back to a saved state. `cargo test` runs 100 random programs in
all these ways, half of them on each model, and compares the whole state after each part. The programs
sleep, stop, change speed and write to any hardware register. For this page 2,500 such
programs were run, without a difference.

This test was added after a review found a fault that the older tests had missed. After
the STOP instruction with a button held, the core skipped lines if nothing was drawn, and
the program woke up at another time than with drawing. Libbet and Big2Small gave the same
results before and after the repair.

Six Libbet searches with different rules gave exactly the same trees with the old build
and with this one, and a whole search compared with PyBoy did too.

### Against PyBoy

`rewind-tree measure` on one busy Windows 11 PC, single runs with Libbet:

| | PyBoy | This core, from Python |
|---|---|---|
| Save | 17 ms | 0.002 ms |
| Load | 4.5 ms | 0.002 ms |
| Size of a saved state | 153,532 bytes | 17,096 bytes |
| Frames per second, not drawn | 5,423 | 55,913 |

Seven more runs of the same command on this core gave 33,000 to 46,000 frames per second
and 0.001 to 0.004 ms for a save, so read these as rough sizes. The 2 µs here and the
0.9 µs in the table before it therefore do not contradict each other. `measure` times 200
single saves with the clock, each followed by a load. The paired comparison above
repeats a save thousands of times in a row and counts processor cycles, which other
programs disturb less.

Whole searches gain more than frames do, probably because rewinding saves often. All
eight rules on three 4x4 layouts, 24 searches, took 18 seconds with this core and 304
with PyBoy, about 17 times as long, with the same results. The two ran one after the
other, once, on a busy PC, and replaying the winning routes is not counted:

```sh
rewind-tree study --floors 4x4 --first-seed 34 --seeds 3 --workers 1 --out runs/rust.csv
rewind-tree study --floors 4x4 --first-seed 34 --seeds 3 --workers 1 --core pyboy --out runs/pyboy.csv
```

## Where the test programs come from

None of them is in this repository. The tests use a downloaded copy of the collection,
and only file names, expected results and checksums are kept in `core/tests/`. The
licences below were noted in the [research](../research/emulator_and_rewind.md).

| Programs | Licence |
|---|---|
| [mooneye](https://github.com/Gekkio/mooneye-test-suite) | MIT |
| [mealybug](https://github.com/mattcurrie/mealybug-tearoom-tests) | MIT |
| [dmg-acid2](https://github.com/mattcurrie/dmg-acid2) | MIT |
| [gbmicrotest](https://github.com/aappleby/GBMicrotest) | MIT |
| [same-suite](https://github.com/LIJI32/SameSuite) | X11, much like MIT |
| [rtc3test](https://github.com/aaaaaa123456789/rtc3test) | Unlicense |
| [blargg](https://github.com/retrio/gb-test-roms) | none stated |
| gambatte, age, cgb-acid2, cgb-acid-hell | not checked; see [the collection](https://github.com/c-sp/game-boy-test-roms) |

## Known limits

- No infrared or link partner.
- Color: details of the moments around a speed change, of block copies that meet HALT,
  STOP or sprite copies, and of sprite copies from unusual places.
- Color revisions other than C, and Super Game Boy.
