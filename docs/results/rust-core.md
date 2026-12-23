# The Rust core: picture timing and Game Boy Color

`core/` used to draw every line in one piece, so games that change a video register
in the middle of a line looked wrong, and it had no Game Boy Color. Now it has both.
All programs named here come from
[game-boy-test-roms v7.0](https://github.com/c-sp/game-boy-test-roms/releases/tag/v7.0).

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

| Programs | Before | Now |
|---|---|---|
| blargg cpu_instrs, instr_timing, mem_timing | pass | pass |
| mooneye for the original Game Boy, picture and processor | 66 of 66 | 66 of 66 |
| mooneye for the original Game Boy, cartridges | 21 of 21 | 21 of 21 |
| mooneye and same-suite for the Color | not supported | 85 of 85 |
| gbmicrotest | 380 of 513 | 480 of 513 |
| gambatte, original Game Boy | 1,156 of 1,826 | 1,551 of 1,826 |
| gambatte, Color | not supported | 2,495 of 3,278 |
| age, original Game Boy | 3 of 14 | 11 of 14 |
| age, Color | not supported | 22 of 35 |

The first four rows are checked on every push, together with the pictures. The other
rows were counted once by hand. gambatte tests that need sound are left out.

The mealybug, cgb-acid and gbmicrotest counts were made again with a separate Python
script and are the same.

Ten gambatte tests for the original Game Boy passed before and fail now, while 405
others were gained. All ten are about an interrupt in the same few ticks as something
else:

- halt: `late_m0int_halt_m0stat_scx3_3a` and `_3b`, `late_m0irq_halt_dec_scx3_2`,
  `late_m0irq_halt_m0stat_scx3_3b`
- `lcdirq_precedence/m1irq_lcdstat18`, `lycEnable/ff41_disable_2`,
  `m1/m1irq_m0disable_3`
- `m2int_m0irq/m2int_m0irq_scx3_ifw_2` and `_ifw_4`
- `miscmstatirq/lycstatwirq_trigger_m0_late_ly44_lyc44_08_40_4`

## Game Boy Color

Works: double speed, both video banks, all work RAM banks, colour palettes, tile
attributes, sprite order, and block copies to video memory (at once or one per line).
Games made for the original run in colour too, but always with the same standard
palette; a real Color picks others for some games.

In Python, `Machine(rom, color=True)` chooses a Color and `color_picture()` returns
red, green and blue. Without `color`, only games that need a Color get one. `picture()`
still returns grey levels on both.

## Speed and size

Old and new build took turns in one process on a busy PC. The changes are medians of 20
such pairs on each of three processor cores.

| Original Game Boy | Change per frame, not drawn | Change per frame, drawn |
|---|---|---|
| Libbet | -11% to 0% | -8% to -3% |
| Big2Small | -12% to -2% | -7% to -6% |
| dmg-acid2 (sprites on many lines) | +2% to +10% | -2% to 0% |
| scxly (an interrupt on every line) | **+8% to +14%** | +2% to +6% |
| three mealybug programs (many writes in every line) | **4 to 10 times as long** | 2 to 6 times as long |

A second measurement, made separately, was less kind. It counted processor cycles in 40
alternating pairs for each case, on two processor cores:

| Not drawn | Change per frame |
|---|---|
| Libbet, playing | -4% to +3% |
| Libbet, title screen | +9% to +16% |
| Big2Small, playing | +3% to +7% |
| Big2Small, title screen | +16% to +23% |

So play costs about the same, and screens where the game mostly waits cost more. Whole
Libbet searches took the same time: a median of 4.28 s against 4.27 s in 7 runs each.
Waiting screens and programs that wake up on every line miss the 5% this work aimed for. The mealybug programs are the worst case, as all
their lines now need the exact way; they still run at 800 frames per second or more.
Saving takes the same time as before within 3%. Loading takes 5% to 7% longer, because
it now checks for damaged states.

| Libbet, driven from Python | Original | Color |
|---|---|---|
| Frame, not drawn | 18 µs | 28 µs |
| Frame, drawn | 57 µs | 392 µs |
| Save | 0.9 µs | 1.8 µs |
| Load | 0.8 µs | 1.8 µs |

A state of an original Game Boy grew from 16,960 to 17,032 bytes. One of a Color has
49,928 bytes. Both come on top of the cartridge's own RAM.

Fourteen Libbet searches gave exactly the same trees with the old and the new build,
and so did searches compared with PyBoy.

## Known limits

- No sound, infrared or link partner.
- No sprite memory corruption (blargg's oam_bug fails 5 of its 8 parts, as before).
- The first picture after the screen is switched on should be blank and is not.
- Color: details of the moments around a speed change, of block copies that meet HALT,
  STOP or sprite copies, and of sprite copies from unusual places.
- Color revisions other than C, and Super Game Boy.
