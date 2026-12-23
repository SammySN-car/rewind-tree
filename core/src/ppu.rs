//! The picture unit: line timing, its interrupts, and a line renderer.
//!
//! A line is 456 dots (clock ticks). Dots 4..84 search for sprites (mode 2),
//! 84..HBlank draw (mode 3), and the rest is idle (mode 0). Pixels are drawn at
//! the start of HBlank, or up to the current one when a register changes earlier.

use crate::bus::{STAT, VBLANK};
use crate::{FRAME, Machine};

pub const WIDTH: usize = 160;
pub const HEIGHT: usize = 144;

const LINE_DOTS: u64 = 456;
const DRAW_DOT: u64 = 84;
/// HBlank on a line without scrolling, window or sprites.
const HBLANK_DOT: u64 = 256;

// What happens at the next event (`ppu_phase`).
const OFF: u8 = 0;
const LINE_START: u8 = 1;
const LINE_NAMED: u8 = 2;
const LAST_LINE_GAP: u8 = 3;
const LAST_LINE_ZERO: u8 = 4;
const DRAW: u8 = 5;
const HBLANK: u8 = 6;

// STAT bits that enable an interrupt, one for each condition.
const ON_HBLANK: u8 = 0x08;
const ON_VBLANK: u8 = 0x10;
const ON_SEARCH: u8 = 0x20;
const ON_LYC: u8 = 0x40;

const NO_LINE: u8 = 0xFF;

impl Machine {
    // --- Timing ---

    /// The boot ROM hands over near the end of a frame, during line 153.
    pub(crate) fn start_screen(&mut self) {
        let s = &mut self.state.core;
        s.line = 153;
        s.line_start = s.now - 400;
        s.stat_source = ON_VBLANK;
        s.frame_at = s.line_start + 145 * LINE_DOTS;
        self.next_phase(LINE_START, LINE_DOTS);
        self.plan_events();
    }

    fn next_phase(&mut self, phase: u8, dot: u64) {
        let s = &mut self.state.core;
        s.ppu_phase = phase;
        s.ppu_at = s.line_start + dot;
    }

    pub(crate) fn ppu_event(&mut self) {
        let s = &mut self.state.core;
        match s.ppu_phase {
            LINE_START => {
                s.line_start = s.ppu_at;
                s.short_line = 0;
                s.line = if s.line >= 153 { 0 } else { s.line + 1 };
                s.ly = s.line;
                if s.line == 0 {
                    s.window_reached = 0;
                    s.window_line = 0;
                } else {
                    s.ly_compare = NO_LINE;
                }
                self.next_phase(LINE_NAMED, 4);
            }
            LINE_NAMED => {
                s.ly_compare = s.line;
                match s.line {
                    0..144 => {
                        s.stat_source = ON_SEARCH;
                        s.window_reached |= (s.wy == s.line) as u8;
                        self.next_phase(DRAW, DRAW_DOT);
                    }
                    144 => {
                        s.int_flag |= VBLANK;
                        self.end_frame();
                        // The sprite search interrupt also fires here.
                        self.state.core.stat_source = ON_SEARCH | ON_VBLANK;
                        self.update_stat();
                        self.state.core.stat_source = ON_VBLANK;
                        self.next_phase(LINE_START, LINE_DOTS);
                    }
                    153 => {
                        s.ly = 0;
                        self.next_phase(LAST_LINE_GAP, 8);
                    }
                    _ => self.next_phase(LINE_START, LINE_DOTS),
                }
            }
            LAST_LINE_GAP => {
                s.ly_compare = NO_LINE;
                self.next_phase(LAST_LINE_ZERO, 12);
            }
            LAST_LINE_ZERO => {
                s.ly_compare = 0;
                self.next_phase(LINE_START, LINE_DOTS);
            }
            DRAW => {
                s.stat_source = 0;
                s.drawn = 0;
                let end = HBLANK_DOT + self.drawing_delay();
                self.state.core.hblank_dot = end as u16;
                self.next_phase(HBLANK, end);
            }
            HBLANK => {
                self.draw_to(WIDTH as u8);
                let s = &mut self.state.core;
                s.window_line += s.window_used;
                s.window_used = 0;
                s.stat_source = ON_HBLANK;
                self.next_phase(LINE_START, LINE_DOTS);
            }
            _ => {
                // The screen is off, but callers still want regular frames.
                self.end_frame();
                self.state.core.ppu_at = self.state.core.frame_at;
                if self.draw {
                    self.screen.fill(0);
                }
                return;
            }
        }
        self.update_stat();
    }

    fn end_frame(&mut self) {
        let s = &mut self.state.core;
        s.frame_done = 1;
        s.frame_at = s.ppu_at + FRAME;
    }

    /// Recompute the shared interrupt line. Only a rise requests an interrupt, so
    /// one condition can hide another.
    fn update_stat(&mut self) {
        let s = &mut self.state.core;
        // Games write 0xFF to LYC to mean never, so it must not match the gap.
        s.lyc_match = (s.ly_compare == s.lyc && s.lyc != NO_LINE) as u8;
        let active = s.stat_source | (s.lyc_match * ON_LYC);
        let level = (active & s.stat_enable != 0) as u8;
        if level > s.stat_level {
            s.int_flag |= STAT;
        }
        s.stat_level = level;
    }

    /// Extra dots before HBlank: fine scrolling, the window and each sprite.
    fn drawing_delay(&self) -> u64 {
        let s = &self.state.core;
        let window = self.window_start();
        let mut delay = 0;
        let (sprites, count) = self.line_sprites();
        let mut tiles_seen = 0u64;
        for &sprite in &sprites[..count] {
            let x = s.oam[sprite as usize + 1] as usize;
            if x >= WIDTH + 8 {
                continue;
            }
            // Position within the background or window tile under the sprite.
            // One fully off the left edge waits the longest, whatever the scroll.
            let (column, area) = match window {
                _ if x == 0 => (0, 63),
                Some(start) if x >= start as usize + 8 => (x - 8 - start as usize, 32),
                _ => (x + (s.scx as usize & 7), 0),
            };
            let tile = 1 << (column / 8 + area);
            delay += 6;
            if tiles_seen & tile == 0 {
                tiles_seen |= tile;
                delay += 5 - (column as u64 & 7).min(5);
            }
        }
        // Mooneye's sprite timing test sees only whole machine cycles of this sum.
        (delay & !3) + (s.scx as u64 & 7) + if window.is_some() { 6 } else { 0 }
    }

    // --- Registers and access to video memory ---

    fn screen_on(&self) -> bool {
        self.state.core.ppu_phase != OFF
    }

    /// The current dot, or none if the screen is off or in vertical blank.
    fn dot(&self) -> Option<u64> {
        let s = &self.state.core;
        (self.screen_on() && s.line < 144).then(|| s.now - s.line_start)
    }

    fn before_hblank(&self, dot: u64) -> bool {
        // Until drawing starts, `hblank_dot` still belongs to the line above.
        dot < DRAW_DOT || dot < self.state.core.hblank_dot as u64
    }

    pub(crate) fn vram_readable(&self) -> bool {
        let first = if self.state.core.short_line != 0 {
            84
        } else {
            80
        };
        self.dot()
            .is_none_or(|dot| dot < first || !self.before_hblank(dot))
    }

    pub(crate) fn vram_writable(&self) -> bool {
        self.dot()
            .is_none_or(|dot| dot < DRAW_DOT || !self.before_hblank(dot))
    }

    pub(crate) fn oam_readable(&self) -> bool {
        let short = self.state.core.short_line != 0;
        self.dot()
            .is_none_or(|dot| (short && dot < DRAW_DOT) || !self.before_hblank(dot))
    }

    pub(crate) fn oam_writable(&self) -> bool {
        let short = self.state.core.short_line != 0;
        self.dot().is_none_or(|dot| {
            // There is a gap between the sprite search and drawing.
            dot < 4 || (80..84).contains(&dot) || (short && dot < 80) || !self.before_hblank(dot)
        })
    }

    fn mode(&self) -> u8 {
        let s = &self.state.core;
        match self.dot() {
            None if !self.screen_on() => 0,
            None => (s.line > 144 || s.now - s.line_start >= 4) as u8,
            Some(0..4) => 0,
            Some(4..DRAW_DOT) => 2 * (1 - s.short_line),
            Some(dot) if self.before_hblank(dot) => 3,
            Some(_) => 0,
        }
    }

    pub(crate) fn read_ppu(&self, port: u8) -> u8 {
        let s = &self.state.core;
        match port {
            0x40 => s.lcdc,
            0x41 => 0x80 | s.stat_enable | s.lyc_match << 2 | self.mode(),
            0x42 => s.scy,
            0x43 => s.scx,
            0x44 => s.ly,
            0x45 => s.lyc,
            0x46 => s.dma_reg,
            0x47 => s.bgp,
            0x48 => s.obp[0],
            0x49 => s.obp[1],
            0x4A => s.wy,
            _ => s.wx,
        }
    }

    pub(crate) fn write_ppu(&mut self, port: u8, value: u8) {
        if self.state.core.ppu_phase == HBLANK && !matches!(port, 0x41 | 0x44..=0x46) {
            // Drawing is under way: finish the pixels that used the old value.
            let s = &self.state.core;
            let dot = s.now - s.line_start;
            self.draw_to(dot.saturating_sub(DRAW_DOT + 12).min(WIDTH as u64) as u8);
        }
        let s = &mut self.state.core;
        match port {
            0x40 => self.write_lcdc(value),
            0x41 => {
                if self.screen_on() {
                    // The original Game Boy briefly enables every condition.
                    self.state.core.stat_enable = 0x78;
                    self.update_stat();
                }
                self.state.core.stat_enable = value & 0x78;
                if self.screen_on() {
                    self.update_stat();
                }
            }
            0x42 => s.scy = value,
            0x43 => s.scx = value,
            0x45 => {
                s.lyc = value;
                if self.screen_on() {
                    self.update_stat();
                }
            }
            0x46 => self.start_dma(value),
            0x47 => s.bgp = value,
            0x48 => s.obp[0] = value,
            0x49 => s.obp[1] = value,
            0x4A => s.wy = value,
            0x4B => s.wx = value,
            _ => {}
        }
    }

    fn write_lcdc(&mut self, value: u8) {
        let was_on = self.screen_on();
        let s = &mut self.state.core;
        s.lcdc = value;
        let turn_on = value & 0x80 != 0;
        if turn_on == was_on {
            return;
        }
        s.line = 0;
        s.ly = 0;
        s.stat_source = 0;
        s.window_line = 0;
        s.window_used = 0;
        if turn_on {
            // The first line starts 4 dots in and has no sprite search.
            s.line_start = s.now - 4;
            s.short_line = 1;
            s.ly_compare = 0;
            s.window_reached = (s.wy == 0) as u8;
            self.next_phase(DRAW, DRAW_DOT);
            self.update_stat();
        } else {
            s.ppu_phase = OFF;
            s.ppu_at = s.frame_at.max(s.now + 4);
            s.stat_level &= ((s.lyc_match * ON_LYC) & s.stat_enable != 0) as u8;
        }
        self.plan_events();
    }

    // --- Drawing ---

    /// The up to ten sprites on this line, as OAM offsets in memory order.
    fn line_sprites(&self) -> ([u8; 10], usize) {
        let s = &self.state.core;
        let mut found = [0; 10];
        let mut count = 0;
        if s.lcdc & 0x02 != 0 {
            let height = if s.lcdc & 0x04 != 0 { 16 } else { 8 };
            for (index, sprite) in s.oam.as_chunks::<4>().0.iter().enumerate() {
                if (s.line + 16).wrapping_sub(sprite[0]) < height {
                    found[count] = 4 * index as u8;
                    count += 1;
                    if count == found.len() {
                        break;
                    }
                }
            }
            // Smaller X is in front; a stable sort keeps memory order for ties.
            found[..count].sort_by_key(|&sprite| s.oam[sprite as usize + 1]);
        }
        (found, count)
    }

    /// The first pixel column covered by the window, if it shows on this line.
    fn window_start(&self) -> Option<u8> {
        let s = &self.state.core;
        (s.lcdc & 0x21 == 0x21 && s.window_reached != 0 && s.wx < 167)
            .then(|| s.wx.saturating_sub(7))
    }

    /// Draw the current line up to a column with the registers as they are now.
    fn draw_to(&mut self, end: u8) {
        let s = &mut self.state.core;
        let start = s.drawn;
        if end <= start {
            return;
        }
        s.drawn = end;
        let window = self.window_start().filter(|&column| column < end);
        if window.is_some() {
            // This counts even when nobody looks, as later lines depend on it.
            self.state.core.window_used = 1;
        }
        if !self.draw {
            return;
        }
        let (start, end) = (start as usize, end as usize);
        let mut colours = [0u8; WIDTH];
        let s = &self.state.core;
        if s.lcdc & 1 != 0 {
            let split = window.map_or(end, |column| (column as usize).max(start));
            let map = 0x1800 | (s.lcdc as usize & 0x08) << 7;
            let row = s.line.wrapping_add(s.scy) as usize;
            self.draw_tiles(&mut colours[start..split], map, start + s.scx as usize, row);
            if split < end {
                let map = 0x1800 | (s.lcdc as usize & 0x40) << 4;
                let column = split + 7 - s.wx as usize;
                let row = s.window_line as usize;
                self.draw_tiles(&mut colours[split..end], map, column, row);
            }
        }
        let mut shades = colours.map(|colour| s.bgp >> (2 * colour) & 3);
        self.draw_sprites(&colours, &mut shades);
        let line = WIDTH * s.line as usize;
        self.screen[line + start..line + end].copy_from_slice(&shades[start..end]);
    }

    /// Fill `out` with colour numbers from a tile map, starting at a pixel.
    fn draw_tiles(&self, out: &mut [u8], map: usize, mut column: usize, row: usize) {
        let s = &self.state.core;
        let mut out = out.iter_mut();
        loop {
            let tile = s.vram[map | ((row / 8) & 31) << 5 | (column / 8) & 31] as usize;
            // Without LCDC bit 4, tiles 0..=127 come from the third block.
            let block = if s.lcdc & 0x10 == 0 && tile < 128 {
                0x1000
            } else {
                0
            };
            let address = block | tile << 4 | (row & 7) << 1;
            let (low, high) = (s.vram[address], s.vram[address | 1]);
            for bit in (0..8 - (column & 7)).rev() {
                let Some(pixel) = out.next() else { return };
                *pixel = (high >> bit & 1) << 1 | low >> bit & 1;
            }
            column = (column | 7) + 1;
        }
    }

    fn draw_sprites(&self, background: &[u8; WIDTH], shades: &mut [u8; WIDTH]) {
        let s = &self.state.core;
        let (sprites, count) = self.line_sprites();
        let mut taken = [false; WIDTH];
        for &sprite in &sprites[..count] {
            let at = sprite as usize;
            let [y, x, tile, flags] = [s.oam[at], s.oam[at + 1], s.oam[at + 2], s.oam[at + 3]];
            let tall = s.lcdc & 0x04 != 0;
            let mut row = (s.line + 16).wrapping_sub(y) as usize;
            if flags & 0x40 != 0 {
                row ^= if tall { 15 } else { 7 };
            }
            let tile = if tall { tile & 0xFE } else { tile } as usize;
            let address = tile << 4 | row << 1;
            let (low, high) = (s.vram[address], s.vram[address | 1]);
            let palette = s.obp[(flags >> 4 & 1) as usize];
            for step in 0..8 {
                let column = (x as usize + step).wrapping_sub(8);
                if column >= WIDTH || taken[column] {
                    continue;
                }
                let bit = if flags & 0x20 != 0 { step } else { 7 - step };
                let colour = (high >> bit & 1) << 1 | low >> bit & 1;
                if colour != 0 {
                    // The front sprite owns the pixel even if it then hides
                    // behind the background.
                    taken[column] = true;
                    if flags & 0x80 == 0 || background[column] == 0 {
                        shades[column] = palette >> (2 * colour) & 3;
                    }
                }
            }
        }
    }
}
