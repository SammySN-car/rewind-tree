//! The pixel pipeline, one dot at a time.
//!
//! A fetcher reads one background tile after another into a queue of eight
//! pixels, and one pixel leaves the queue per dot. Sprites stop the queue while
//! they are fetched, and the window empties it. This is slow, so it only runs
//! for lines that change a register while they are drawn, and for colour
//! pictures. It lives in the state because a game can be saved in mid-line.
//!
//! Columns are counted from 8 pixels left of the screen, as sprites count them.

use crate::Machine;
use crate::cart::{BG_COLOURS, OBJ_COLOURS};
use crate::ppu::{PIPE_END, WIDTH, WX_LAST};
use crate::state::Pipe;

/// The dot at which the first pixel leaves the queue.
const FIRST_DOT: u16 = 85;

/// `Pipe::on` if a register write may have moved the end of the line.
pub const END_UNKNOWN: u8 = 2;

// What the fetcher does at each step. The odd dots only wait for the memory.
const READ_MAP: u8 = 1;
const READ_LOW: u8 = 3;
const READ_HIGH: u8 = 5;
/// The tile is complete and waits for the queue to empty.
const FETCHED: u8 = 6;
pub const SPRITE_DOTS: u8 = 6;

// A queued sprite pixel: colour in bits 0-1, palette in bits 2-4, and:
const BEHIND: u8 = 0x80;

// Where a line's tiles come from (`Pipe::area`).
const BACKGROUND: u8 = 0;
const WINDOW: u8 = 1;
/// The window was reached in the very last column, which cannot show it.
const TOO_LATE: u8 = 2;

// The Color reads the wrong tile byte in the very dot in which LCDC bit 4 changes
// (`Pipe::glitch`): if the bit is being set, whatever was last read from the lower
// two blocks of tiles, and if it is being cleared, the number of the tile.
pub const USE_LATCH: u8 = 1;
pub const USE_NUMBER: u8 = 2;

impl Pipe {
    /// Where it is in OAM, in bounds even for a damaged state.
    fn next_sprite(&self) -> usize {
        (self.sprites[self.sprite_next as usize % 10] as usize % 160) & !3
    }
}

impl Machine {
    /// Begin the current line again from its first dot.
    pub(crate) fn start_pipe(&mut self) {
        let (sprites, sprite_count) = self.line_sprites();
        let s = &mut self.state.core;
        s.pipe = Pipe {
            on: 1,
            dot: FIRST_DOT + 2 * s.short_line as u16,
            queued: 8,
            area: s.window_next,
            // The queue starts with a tile that is never seen.
            window_column: 1,
            last_wx: s.wx,
            show_sprites: s.lcdc & 0x02,
            sprites,
            sprite_count: sprite_count as u8,
            ..Pipe::default()
        };
        s.window_used = s.window_next;
        s.window_next = 0;
    }

    /// Run up to a dot, without it, or to the end of the line.
    pub(crate) fn run_pipe(&mut self, until: u16) {
        while self.state.core.pipe.dot < until && self.state.core.pipe.column < PIPE_END {
            self.pipe_dot();
            self.state.core.pipe.dot += 1;
        }
    }

    /// The first dot after the line, if no register changes any more.
    pub(crate) fn pipe_end(&mut self) -> u16 {
        let s = &self.state.core;
        let before = (
            s.pipe,
            s.window_line,
            s.window_used,
            s.window_next,
            s.tile_latch,
        );
        let draw = std::mem::replace(&mut self.draw, false);
        self.run_pipe(u16::MAX);
        self.draw = draw;
        let s = &mut self.state.core;
        let end = s.pipe.dot;
        (
            s.pipe,
            s.window_line,
            s.window_used,
            s.window_next,
            s.tile_latch,
        ) = before;
        end
    }

    fn pipe_dot(&mut self) {
        let color = self.color();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        if p.first_pending != 0 {
            // The first pixel still sees LCDC one dot after it left the queue.
            p.first_pending = 0;
            let [bg, obj, palette] = p.first;
            self.paint(8, bg, obj, palette);
        }

        let s = &mut self.state.core;
        let p = &mut s.pipe;
        if p.step == FETCHED && p.queued == 0 {
            p.pixels = [p.low, p.high];
            p.attributes = p.next_attributes;
            p.queued = 8;
            p.step = 0;
            p.window_column = p.window_column.wrapping_add(1);
        }
        if p.sprite_step > 0 {
            if s.lcdc & 0x02 != 0 || color {
                self.sprite_dot();
                return;
            }
            p.sprite_step = 0;
            p.sprite_next += 1;
        }

        if p.column == 0 && p.aligned == 0 {
            if p.skipped == 0 && self.sprite_here() {
                return;
            }
            let s = &mut self.state.core;
            let p = &mut s.pipe;
            // Fine scrolling throws pixels away until their count matches SCX.
            let aligned = (p.skipped ^ s.scx) & 7 == 0;
            if !aligned {
                p.skipped = p.skipped.wrapping_add(1);
                p.queued = p.queued.saturating_sub(1);
                p.pixels = p.pixels.map(|plane| plane << 1);
            }
            p.aligned = aligned as u8;
            let window_waits = s.wx == 0 && p.skipped != 0 && s.lcdc & 0x20 != 0;
            if !aligned || (window_waits && s.window_reached != 0) {
                self.fetch_dot();
                return;
            }
        }
        self.look_for_window();
        if self.sprite_here() {
            return;
        }

        let s = &mut self.state.core;
        let p = &mut s.pipe;
        let ready = p.queued > 0;
        let blank = (!color || p.area == WINDOW)
            && s.window_reached != 0
            && p.window_fresh == 0
            && p.column == s.wx.saturating_add(1)
            && (p.step, p.queued) == (0, 8);
        self.fetch_dot();
        if blank {
            // The original Game Boy adds an empty pixel if the window begins
            // again, or is switched off, exactly between two tiles. The Color
            // only does the former.
            self.next_pixel(0);
        } else if ready {
            let p = &mut self.state.core.pipe;
            let pixel = p.pixels[1] >> 7 << 1 | p.pixels[0] >> 7;
            p.pixels = p.pixels.map(|plane| plane << 1);
            p.queued -= 1;
            p.window_fresh = 0;
            self.next_pixel(pixel);
        }
    }

    fn look_for_window(&mut self) {
        let color = self.color();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        let last_wx = std::mem::replace(&mut p.last_wx, s.wx);
        if s.lcdc & 0x20 == 0 || s.window_reached == 0 {
            return;
        }
        let start = s.wx.saturating_add(1);
        if s.wx == WX_LAST && !color {
            // On the original this does not show the window here, but makes the
            // whole next line window.
            if p.column == start && s.window_next == 0 {
                s.window_next = 1;
                s.window_line = s.window_line.wrapping_add(1 - s.window_used);
                p.area = TOO_LATE;
            }
            return;
        }
        // One column late is still in time, if only the enable bit was missing.
        let late = !color && p.column == start.saturating_add(1) && last_wx == s.wx;
        if p.area == BACKGROUND && (p.column == start || late) {
            p.area = WINDOW;
            p.window_fresh = 1;
            p.window_column = 0;
            p.queued = 0;
            p.step = 0;
            // Beginning a second time on the same line moves to the next row.
            s.window_line = s.window_line.wrapping_add(s.window_used);
            s.window_used = 1;
        }
    }

    // --- Background and window ---

    fn fetch_dot(&mut self) {
        let color = self.color_game();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        if p.area == WINDOW && p.step == READ_MAP && s.lcdc & 0x20 == 0 {
            p.area = BACKGROUND;
        }
        let (map, column, row) = if p.area == WINDOW {
            (0x40, p.window_column, s.window_line)
        } else {
            // This only matters if SCX has changed since the line began.
            let column = if s.model != 0 {
                p.fetch_column
            } else {
                p.column
            };
            let column = (s.scx as u16 + column as u16) >> 3;
            (0x08, column as u8, s.scy.wrapping_add(s.line))
        };
        match p.step {
            0 => p.fetch_column = p.column,
            READ_MAP => {
                let map = if s.lcdc & map != 0 { 0x1C00 } else { 0x1800 };
                let at = map | (row as usize >> 3) << 5 | column as usize & 31;
                p.tile = s.vram[at];
                p.next_attributes = if color { self.state.tail[at] } else { 0 };
            }
            READ_LOW | READ_HIGH => {
                let block = if s.lcdc & 0x10 == 0 && p.tile < 128 {
                    0x1000
                } else {
                    0
                };
                let attributes = p.next_attributes;
                let flip = if attributes & 0x40 != 0 { 7 } else { 0 };
                let high = (p.step == READ_HIGH) as usize;
                let row = ((row & 7) ^ flip) as usize;
                let at = block | (p.tile as usize) << 4 | row << 1 | high;
                let bank = if attributes & 0x08 != 0 {
                    &self.state.tail[..]
                } else {
                    &s.vram[..]
                };
                let mut byte = bank[at];
                if p.glitch == USE_LATCH {
                    byte = s.tile_latch;
                } else if s.lcdc & 0x10 != 0 {
                    s.tile_latch = byte;
                }
                if p.glitch == USE_NUMBER {
                    byte = p.tile;
                }
                let byte = if attributes & 0x20 != 0 {
                    byte.reverse_bits()
                } else {
                    byte
                };
                if high != 0 {
                    p.high = byte;
                } else {
                    p.low = byte;
                }
            }
            _ => {}
        }
        p.step = (p.step + 1).min(FETCHED);
    }

    // --- Sprites ---

    /// Whether a sprite in this column holds up the queue for this dot.
    fn sprite_here(&mut self) -> bool {
        let color = self.color();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        if s.lcdc & 0x02 == 0 && !color {
            return false;
        }
        while p.sprite_next < p.sprite_count {
            let x = s.oam[p.next_sprite() + 1];
            if x > p.column {
                return false;
            }
            if x == p.column {
                // The fetcher finishes its tile first.
                let wait = p.step < READ_HIGH || p.queued == 0;
                self.fetch_dot();
                if !wait {
                    self.sprite_dot();
                }
                return true;
            }
            p.sprite_next += 1;
        }
        false
    }

    fn sprite_dot(&mut self) {
        let color = self.color_game();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        let at = p.next_sprite();
        let [y, x, tile, flags] = [s.oam[at], s.oam[at + 1], s.oam[at + 2], s.oam[at + 3]];
        if matches!(p.sprite_step, READ_LOW | READ_HIGH) {
            let last_row = if s.lcdc & 0x04 != 0 { 15 } else { 7 };
            let flip = if flags & 0x40 != 0 { last_row } else { 0 };
            let row = ((s.line + 16).wrapping_sub(y) & last_row) ^ flip;
            let tile = tile & !(last_row >> 3);
            let high = (p.sprite_step == READ_HIGH) as usize;
            let address = (tile as usize) << 4 | (row as usize) << 1 | high;
            let byte = if color && flags & 0x08 != 0 {
                self.state.tail[address]
            } else {
                s.vram[address]
            };
            let byte = if flags & 0x20 != 0 {
                byte.reverse_bits()
            } else {
                byte
            };
            s.tile_latch = byte;
            if high == 0 {
                p.sprite_low = byte;
            } else {
                let palette = if color { flags & 7 } else { flags >> 4 & 1 };
                for (index, bit) in (0..8).rev().enumerate() {
                    let colour = (byte >> bit & 1) << 1 | p.sprite_low >> bit & 1;
                    let slot = (x as usize + index) & 7;
                    // Smaller X wins, but on a Color the place in OAM decides.
                    let empty = p.obj[slot] & 3 == 0;
                    if colour != 0 && (empty || (color && (at as u8) < p.obj_from[slot])) {
                        p.obj[slot] = flags & BEHIND | palette << 2 | colour;
                        p.obj_from[slot] = at as u8;
                    }
                }
            }
        }
        p.sprite_step += 1;
        if p.sprite_step >= SPRITE_DOTS {
            p.sprite_step = 0;
            p.sprite_next += 1;
        }
    }

    // --- Output ---

    /// Join a background pixel with the sprite pixel of this column.
    fn next_pixel(&mut self, bg: u8) {
        let color = self.color();
        let s = &mut self.state.core;
        let p = &mut s.pipe;
        let column = p.column;
        p.column += 1;
        let obj = std::mem::take(&mut p.obj[column as usize & 7]);
        // Bits 2-4 hold the palette and bit 7 the priority, as for sprites.
        let bg = p.attributes & 0x80 | (p.attributes & 7) << 2 | bg;
        if column == 8 && !color {
            p.first = [bg, obj, s.bgp];
            p.first_pending = 1;
        }
        if column >= 8 {
            let bgp = s.bgp;
            self.paint(column, bg, obj, bgp);
        }
    }

    fn paint(&mut self, column: u8, mut bg: u8, obj: u8, bgp: u8) {
        if !self.draw {
            return;
        }
        let color = self.color();
        let color_game = self.color_game();
        let s = &self.state.core;
        let mut on_top = (bg | obj) & BEHIND == 0;
        if s.lcdc & 0x01 == 0 {
            // In a Color game this bit only takes the background's priority.
            on_top = true;
            if !color_game {
                bg = 0;
            }
        }
        let show = obj & 3 != 0 && s.pipe.show_sprites != 0 && (bg & 3 == 0 || on_top);
        let at = WIDTH * s.line as usize + column as usize - 8;
        if color {
            let shade = |palette: u8, pixel: u8| palette >> (2 * (pixel & 3)) & 3;
            let (base, pixel) = match (show, color_game) {
                (true, true) => (OBJ_COLOURS, obj & 0x1F),
                (true, false) => {
                    let palette = s.obp[(obj >> 2 & 1) as usize];
                    (OBJ_COLOURS, obj & 0x1C | shade(palette, obj))
                }
                (false, true) => (BG_COLOURS, bg & 0x1F),
                (false, false) => (BG_COLOURS, shade(bgp, bg)),
            };
            let from = base + 2 * pixel as usize;
            let colour = [self.state.tail[from], self.state.tail[from + 1]];
            self.colours[at] = u16::from_le_bytes(colour) & 0x7FFF;
        } else {
            let (palette, pixel) = if show {
                (s.obp[(obj >> 2 & 1) as usize], obj)
            } else {
                (bgp, bg)
            };
            self.screen[at] = palette >> (2 * (pixel & 3)) & 3;
        }
    }
}
