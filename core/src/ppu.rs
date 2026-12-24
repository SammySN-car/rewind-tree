//! The picture unit: line timing, its interrupts, and a line renderer.
//!
//! A line is 456 dots (clock ticks). Dots 4..84 search for sprites (mode 2),
//! 84..HBlank draw (mode 3), and the rest is idle (mode 0). A line is drawn at
//! once when HBlank begins. Only if a register changes while it is being drawn
//! does the slower pipeline in `pipe` take over, which works dot by dot.

use crate::bus::{STAT, VBLANK};
use crate::cart::COLOR_GAME;
use crate::pipe::{END_UNKNOWN, USE_LATCH, USE_NUMBER};
use crate::sound::LONGEST_LAG;
use crate::{FRAME, Machine};

pub const WIDTH: usize = 160;
pub const HEIGHT: usize = 144;

/// The WX value that puts the window into the very last column.
pub const WX_LAST: u8 = 166;

const LINE_DOTS: u64 = 456;
pub const DRAW_DOT: u64 = 84;
/// HBlank on a line without scrolling, window or sprites.
const HBLANK_DOT: u16 = 253;

// What happens at the next event (`ppu_phase`).
pub const OFF: u8 = 0;
const LINE_START: u8 = 1;
const LINE_NAMED: u8 = 2;
const LAST_LINE_GAP: u8 = 3;
const LAST_LINE_ZERO: u8 = 4;
pub const DRAW: u8 = 5;
pub const HBLANK: u8 = 6;

// STAT bits that enable an interrupt, one for each condition.
const ON_HBLANK: u8 = 0x08;
const ON_VBLANK: u8 = 0x10;
const ON_SEARCH: u8 = 0x20;
const ON_LYC: u8 = 0x40;

/// One past the last column as `pipe` counts them.
pub const PIPE_END: u8 = WIDTH as u8 + 8;
const NO_LINE: u8 = 0xFF;

impl Machine {
    // --- Timing ---

    /// The boot ROM hands over during vertical blank.
    pub(crate) fn start_screen(&mut self) {
        let s = &mut self.state.core;
        (s.line, s.line_start) = match s.model {
            0 => (153, s.now - 396),
            COLOR_GAME => (144, s.now - 164),
            // Only roughly known.
            _ => (148, s.now - 344),
        };
        if s.model != 0 {
            s.ly = s.line;
            s.ly_compare = s.line;
            s.lyc_match = 0;
        }
        s.stat_source = ON_VBLANK;
        s.frame_at = s.line_start + (298 - s.line as u64) * LINE_DOTS;
        self.next_phase(LINE_START, LINE_DOTS);
        self.plan_events();
    }

    fn next_phase(&mut self, phase: u8, dot: u64) {
        let s = &mut self.state.core;
        s.ppu_phase = phase;
        s.ppu_at = s.line_start + dot;
    }

    #[inline(never)]
    pub(crate) fn ppu_event(&mut self) {
        let s = &mut self.state.core;
        // At double speed the Color's CPU notices these sooner.
        let early = 2 * s.fast as u64;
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
                if (1..=144).contains(&s.line) {
                    // On the original the HBlank of the line above lasts a little longer.
                    let hblank = if s.model == 0 { ON_HBLANK } else { 0 };
                    s.stat_source = ON_SEARCH | hblank & s.stat_source;
                }
                self.next_phase(LINE_NAMED, 4 - early);
            }
            LINE_NAMED => {
                s.ly_compare = s.line;
                match s.line {
                    0..144 => {
                        if s.line == 0 {
                            s.stat_source = ON_SEARCH;
                        } else {
                            // That HBlank ends just before LY is compared with LYC.
                            s.stat_level &= (s.stat_enable & ON_SEARCH != 0) as u8;
                            s.stat_source = 0;
                        }
                        s.window_reached |= (s.wy == s.line && s.lcdc & 0x20 != 0) as u8;
                        self.next_phase(DRAW, DRAW_DOT);
                    }
                    144 => {
                        s.int_flag |= VBLANK;
                        if std::mem::take(&mut s.first_picture) != 0 {
                            self.blank_picture();
                        }
                        self.end_frame();
                        self.state.core.stat_source = ON_VBLANK;
                        self.next_phase(LINE_START, LINE_DOTS);
                    }
                    153 => {
                        // At double speed LY shows 153 for longer.
                        if s.fast == 0 {
                            s.ly = 0;
                        }
                        self.next_phase(LAST_LINE_GAP, 8 - early);
                    }
                    _ => self.next_phase(LINE_START, LINE_DOTS),
                }
            }
            LAST_LINE_GAP => {
                s.ly = 0;
                s.ly_compare = NO_LINE;
                self.next_phase(LAST_LINE_ZERO, 12 - early);
            }
            LAST_LINE_ZERO => {
                s.ly_compare = 0;
                self.next_phase(LINE_START, LINE_DOTS);
            }
            DRAW => {
                s.stat_source = 0;
                s.window_used = 0;
                if self.sprite_lines.is_none() {
                    self.find_sprite_lines();
                }
                if self.exact || self.needs_pipe() {
                    self.start_pipe();
                    let end = self.pipe_end();
                    self.plan_hblank(end);
                } else {
                    let end = self.plain_end();
                    self.plan_hblank(end);
                }
            }
            HBLANK if s.pipe.on == END_UNKNOWN => {
                s.pipe.on = 1;
                let end = self.pipe_end();
                self.plan_hblank(end);
            }
            HBLANK => {
                if s.pipe.on != 0 {
                    self.run_pipe(u16::MAX);
                    self.state.core.pipe = Default::default();
                } else {
                    self.draw_line();
                }
                let s = &mut self.state.core;
                s.window_line = s.window_line.wrapping_add(s.window_used);
                s.window_used = 0;
                s.stat_source = ON_HBLANK;
                if s.copy_on != 0 {
                    self.request_copy();
                }
                self.next_phase(LINE_START, LINE_DOTS);
            }
            _ => {
                // The screen is off, but callers still want regular frames.
                self.end_frame();
                self.state.core.ppu_at = self.state.core.frame_at;
                self.blank_picture();
                return;
            }
        }
        self.update_stat();
    }

    /// While the CPU sleeps and nobody looks, whole lines in which nothing can
    /// happen to it need no events. This leaves the state that they would have led
    /// to at the end of the last line.
    pub(crate) fn skip_lines(&mut self) {
        let s = &self.state.core;
        if s.ppu_phase != LINE_START
            || self.draw
            || self.exact
            || s.copy_on != 0
            || s.window_next != 0
            || s.wx == WX_LAST
            || s.stat_enable & (ON_HBLANK | ON_VBLANK | ON_SEARCH) != 0
        {
            return;
        }
        // Stop before vertical blank, before the unusual line 153, before a line
        // that may interrupt, and before the next event of another part.
        let mut end = match s.line {
            0..=142 => 143,
            144..=151 => 152,
            _ => return,
        };
        if s.stat_enable & ON_LYC != 0 && (s.line + 1..=end).contains(&s.lyc) {
            end = s.lyc - 1;
        }
        let other = s.timer_at.min(s.dma_at).min(s.serial_at);
        let lines = (other.saturating_sub(s.line_start) / LINE_DOTS)
            .saturating_sub(1)
            .min((end - s.line) as u64);
        if lines == 0 {
            return;
        }
        let window = s.lcdc & 0x20 != 0;
        let s = &mut self.state.core;
        let first = s.line + 1;
        s.line += lines as u8;
        s.line_start += lines * LINE_DOTS;
        s.ppu_at = s.line_start + LINE_DOTS;
        s.short_line = 0;
        s.ly = s.line;
        s.ly_compare = s.line;
        s.lyc_match = (s.line == s.lyc) as u8;
        s.stat_level = 0;
        if s.line < HEIGHT as u8 {
            let reached = if s.window_reached != 0 { first } else { s.wy };
            if window && (first..=s.line).contains(&reached) {
                s.window_reached = 1;
                if s.wx < WX_LAST {
                    s.window_line = s.window_line.wrapping_add(s.line - reached + 1);
                }
            }
            let dot = self.plain_end();
            self.state.core.hblank_dot = dot + self.state.core.fast as u16;
        }
        self.plan_events();
    }

    fn plan_hblank(&mut self, dot: u16) {
        self.state.core.hblank_dot = dot + self.state.core.fast as u16;
        self.next_phase(HBLANK, dot as u64 + 1);
    }

    fn blank_picture(&mut self) {
        if self.draw {
            self.screen.fill(0);
            self.colours.fill(0x7FFF);
        }
    }

    fn end_frame(&mut self) {
        let s = &mut self.state.core;
        s.frame_done = 1;
        s.frame_at = s.ppu_at + FRAME;
        if s.now - s.sound.time > LONGEST_LAG {
            self.catch_up_sound();
        }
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

    /// First dot of HBlank, if `needs_pipe` is false and no register changes.
    /// Fine scrolling, the window and each sprite make the line longer.
    fn plain_end(&self) -> u16 {
        let s = &self.state.core;
        let (window, blank) = if s.window_reached == 0 {
            (None, None)
        } else {
            (self.window_start(), self.blank_column())
        };
        let scroll = s.scx & 7;
        let mut end = HBLANK_DOT + 2 * s.short_line as u16 + scroll as u16;
        if window.is_some() {
            // Before column 1 the window waits for the fine scrolling.
            end += 6 + (s.wx == 0 && scroll != 0) as u16;
        }
        if s.lcdc & 0x02 == 0 && !self.color() {
            return end;
        }
        let (sprites, count) = self.line_sprites();
        let mut tiles_seen = 0u64;
        for &sprite in &sprites[..count] {
            let x = s.oam[sprite as usize + 1];
            if x >= PIPE_END {
                break;
            }
            // Position within the background or window tile under the sprite. One
            // fully off the left edge waits the longest, whatever the scroll.
            let (column, area, more) = match (window, blank) {
                (Some(start), _) if x >= start => (x - start, 32, false),
                _ if x == 0 => (0, 0, false),
                (_, Some(blank)) if x > blank => (x + scroll - 1, 0, x <= blank + 8),
                _ => (x + scroll, 0, false),
            };
            let tile = 1 << (column / 8 + area);
            end += 6;
            if tiles_seen & tile == 0 {
                tiles_seen |= tile;
                end += 5 - (column as u16 % 8 + more as u16).min(5);
            }
        }
        end
    }

    /// Whether the STAT interrupt raised by the last event came too late in this
    /// machine cycle for a halted CPU to notice it.
    pub(crate) fn stat_is_late(&self) -> bool {
        let s = &self.state.core;
        match s.ppu_phase {
            LINE_NAMED => s.line != 144 || s.model == 0,
            LINE_START if s.line < 144 => {
                let grace = if s.model != 0 { 5 } else { 3 };
                s.now - s.line_start < s.hblank_dot as u64 + grace
            }
            _ => false,
        }
    }

    // --- Registers and access to video memory ---

    fn screen_on(&self) -> bool {
        self.state.core.ppu_phase != OFF
    }

    /// The current dot, or none if the screen is off or in vertical blank.
    pub(crate) fn dot(&self) -> Option<u64> {
        let s = &self.state.core;
        (self.screen_on() && s.line < 144).then(|| s.now - s.line_start)
    }

    fn before_hblank(&self, dot: u64) -> bool {
        // Until drawing starts, `hblank_dot` still belongs to the line above.
        dot < DRAW_DOT || dot < self.state.core.hblank_dot as u64
    }

    /// Whether the Color may copy a block to video memory now.
    pub(crate) fn in_hblank(&self) -> bool {
        self.state.core.line < HEIGHT as u8 && self.mode() == 0
    }

    /// Whether the pipeline is using the Color's palettes.
    pub(crate) fn palette_locked(&self) -> bool {
        let end = self.state.core.hblank_dot as u64 + 2;
        self.dot().is_some_and(|dot| dot >= DRAW_DOT && dot < end)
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
        let early = 2 * s.fast as u64;
        match self.dot() {
            None if !self.screen_on() => 0,
            None => (s.line > 144 || s.now - s.line_start >= 4 - early) as u8,
            // The Color still shows vertical blank as line 0 begins.
            Some(dot) if dot < 4 - early => (s.line == 0 && s.fast != 0) as u8,
            Some(dot) if dot < DRAW_DOT - early => 2 * (1 - s.short_line),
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
            return self.write_mid_line(port, value);
        }
        self.write_ppu_now(port, value);
    }

    /// The window was switched on or moved to the last column after the line passed
    /// it. This is too late for the line itself, see `look_for_window`.
    fn window_comes_late(&mut self) {
        let color = self.color();
        let s = &mut self.state.core;
        if s.ppu_phase == LINE_START
            && s.line < HEIGHT as u8
            && (s.wx, s.window_next) == (WX_LAST, 0)
            && s.window_reached != 0
            && s.lcdc & 0x20 != 0
            && !color
        {
            s.window_next = 1;
            s.window_line = s.window_line.wrapping_add(1);
        }
    }

    /// Drawing is under way: the pixels before this write used the old value.
    #[cold]
    fn write_mid_line(&mut self, port: u8, value: u8) {
        if self.state.core.pipe.on == 0 {
            self.start_pipe();
        }
        // Each register takes effect a few dots before or after the end of the
        // machine cycle that writes it. Test programs show how many.
        let s = &self.state.core;
        let lcdc = s.lcdc;
        let dot = (s.now - s.line_start) as u16;
        if s.model != 0 {
            self.run_to_color_write(port, value, dot);
        } else {
            self.run_to_write(port, value, dot);
        }
        self.write_ppu_now(port, value);
        let s = &mut self.state.core;
        s.pipe.show_sprites = s.lcdc & 0x02;
        // Sprites, the window and SCX decide where the line ends. Finding that out
        // takes long, and some programs write many other values on every line.
        let moves_end = match port {
            0x40 => (lcdc ^ value) & 0x22 != 0,
            0x43 | 0x4A | 0x4B => true,
            _ => false,
        };
        // The screen may also have been switched off.
        if s.ppu_phase == HBLANK && moves_end {
            // Each column takes at least one dot, so this can wait until then.
            s.pipe.on = END_UNKNOWN;
            let soonest = s.pipe.dot + (PIPE_END - s.pipe.column.min(PIPE_END)) as u16;
            s.hblank_dot = soonest + s.fast as u16;
            self.next_phase(HBLANK, soonest as u64);
            self.plan_events();
        }
    }

    fn run_to_write(&mut self, port: u8, value: u8, dot: u16) {
        match port {
            0x40 => {
                // Sprites are switched one dot before the background.
                let mixed = self.state.core.lcdc & !0x06 | value & 0x06;
                self.run_pipe(dot - 2);
                self.write_ppu_now(port, mixed);
                self.run_pipe(dot - 1);
            }
            0x42 | 0x43 => self.run_pipe(dot - 1),
            0x47..=0x49 => {
                // For one dot the original shows the bits of both values.
                let both = self.read_ppu(port) | value;
                self.run_pipe(dot - 2);
                self.write_ppu_now(port, both);
                self.run_pipe(dot - 1);
            }
            0x4A => self.run_pipe(dot + 2),
            _ => self.run_pipe(dot),
        }
    }

    /// The same for the Color, or rather for its revision C. Others differ.
    fn run_to_color_write(&mut self, port: u8, value: u8, dot: u16) {
        let s = &self.state.core;
        let old = s.lcdc;
        let sooner = dot - s.fast as u16;
        match port {
            0x40 => {
                self.run_pipe(sooner);
                self.write_ppu_now(port, old & !0x23 | value & 0x23);
                let pipe = &mut self.state.core.pipe;
                pipe.show_sprites = value & 0x02;
                if (old ^ value) & 0x10 != 0 {
                    pipe.glitch = if value & 0x10 != 0 {
                        USE_LATCH
                    } else {
                        USE_NUMBER
                    };
                }
                self.run_pipe(sooner + 1);
                self.state.core.pipe.glitch = 0;
            }
            0x42 | 0x43 => self.run_pipe(sooner + 1),
            0x47..=0x49 => self.run_pipe(sooner - 1),
            0x4A => self.run_pipe(sooner + 2),
            _ => self.run_pipe(dot),
        }
    }

    fn write_ppu_now(&mut self, port: u8, value: u8) {
        let s = &mut self.state.core;
        match port {
            0x40 => {
                self.write_lcdc(value);
                self.window_comes_late();
            }
            0x41 => {
                if self.screen_on() && !self.color() {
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
            0x4A => {
                s.wy = value;
                if s.ppu_phase != OFF && s.line < 144 && s.now - s.line_start >= 4 {
                    s.window_reached |= (value == s.line && s.lcdc & 0x20 != 0) as u8;
                }
            }
            0x4B => {
                s.wx = value;
                self.window_comes_late();
            }
            _ => {}
        }
    }

    fn write_lcdc(&mut self, value: u8) {
        let was_on = self.screen_on();
        let s = &mut self.state.core;
        s.lcdc = value;
        let turn_on = value & 0x80 != 0;
        if turn_on == was_on {
            if was_on && s.line < 144 && s.now - s.line_start >= 4 {
                s.window_reached |= (s.wy == s.line && s.lcdc & 0x20 != 0) as u8;
            }
            return;
        }
        s.line = 0;
        s.ly = 0;
        s.stat_source = 0;
        s.window_line = 0;
        s.window_used = 0;
        s.window_next = 0;
        s.pipe = Default::default();
        s.first_picture = turn_on as u8;
        if turn_on {
            // The first line starts 4 dots in and has no sprite search.
            s.line_start = s.now - 4;
            s.short_line = 1;
            s.ly_compare = 0;
            s.window_reached = (s.wy == 0 && value & 0x20 != 0) as u8;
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

    /// The up to ten sprites on this line from left to right, as OAM offsets. It
    /// does not matter here whether sprites are switched on.
    pub(crate) fn line_sprites(&self) -> ([u8; 10], usize) {
        let s = &self.state.core;
        let mut found = [0; 10];
        let mut count = 0;
        let height = if s.lcdc & 0x04 != 0 { 16 } else { 8 };
        if let Some(lines) = &self.sprite_lines
            && !lines[s.line as usize % HEIGHT]
        {
            let shows = |y: u8| (s.line + 16).wrapping_sub(y) < height as u8;
            debug_assert!(!s.oam.iter().step_by(4).any(|&y| shows(y)));
            return (found, 0);
        }
        // Look at all sprites without branches: first a byte for each, 0 or 1.
        let mut shows = [0u8; 40];
        for (shows, sprite) in shows.iter_mut().zip(s.oam.as_chunks::<4>().0) {
            // Whole numbers suit the processor better; the lowest byte is Y.
            let row = (s.line as u32 + 16).wrapping_sub(u32::from_le_bytes(*sprite));
            *shows = (row & 0xFF < height) as u8;
        }
        // Then a bit for each: the product moves the lowest bits into the top byte.
        let groups = shows.as_chunks::<8>().0.iter().enumerate();
        let mut left = groups.fold(0u64, |bits, (group, &shows)| {
            let shows = u64::from_le_bytes(shows);
            let byte = shows.wrapping_mul(0x0102_0408_1020_4080) >> 56;
            bits | byte << (8 * group)
        });
        while left != 0 && count < found.len() {
            found[count] = 4 * left.trailing_zeros() as u8;
            left &= left - 1;
            count += 1;
        }
        // Smaller X is in front; a stable sort keeps memory order for ties.
        if count > 1 {
            found[..count].sort_by_key(|&sprite| s.oam[sprite as usize + 1]);
        }
        (found, count)
    }

    /// Looking for sprites would be most of the work for a line that nobody looks
    /// at, so find the lines that have none, even if all sprites were tall.
    fn find_sprite_lines(&mut self) {
        let mut lines = [false; HEIGHT];
        for [y, ..] in self.state.core.oam.as_chunks::<4>().0 {
            let end = (*y as usize).min(HEIGHT);
            lines[(*y as usize).saturating_sub(16).min(end)..end].fill(true);
        }
        self.sprite_lines = Some(lines);
    }

    /// The first column covered by the window, counted as in `pipe`, if it shows on
    /// this line.
    fn window_start(&self) -> Option<u8> {
        let s = &self.state.core;
        (s.lcdc & 0x20 != 0 && s.window_reached != 0 && s.wx <= WX_LAST).then(|| s.wx + 1)
    }

    /// Where the original Game Boy adds an empty pixel, see `pipe_dot`.
    fn blank_column(&self) -> Option<u8> {
        let s = &self.state.core;
        let column = s.wx.saturating_add(1);
        let between_tiles = column.wrapping_add(s.scx) & 7 == 0;
        if s.lcdc & 0x20 != 0
            || s.window_reached == 0
            || !between_tiles
            || column >= PIPE_END
            || self.color()
        {
            return None;
        }
        // A sprite in the same column gives the fetcher time to move on.
        let (sprites, count) = self.line_sprites();
        let mut sprites = sprites[..count].iter();
        let sprite = sprites.any(|&at| s.oam[at as usize + 1] == column);
        (s.lcdc & 0x02 == 0 || !sprite).then_some(column)
    }

    /// Whether only the pipeline gets this line right, even without changes.
    fn needs_pipe(&self) -> bool {
        let s = &self.state.core;
        s.window_next != 0 || s.window_reached != 0 && s.wx == WX_LAST && !self.color()
    }

    /// Draw the current line with the registers as they are now.
    fn draw_line(&mut self) {
        let window = self.window_start();
        if self.draw && self.color() {
            let latch = self.state.core.tile_latch;
            self.start_pipe();
            self.run_pipe(u16::MAX);
            self.state.core.pipe = Default::default();
            self.state.core.tile_latch = latch;
        }
        let s = &mut self.state.core;
        // This counts even when nobody looks, as later lines depend on it.
        s.window_used = window.is_some() as u8;
        if !self.draw || s.model != 0 {
            return;
        }
        let mut colours = [0u8; WIDTH];
        let s = &self.state.core;
        if s.lcdc & 1 != 0 {
            let split = window.map_or(WIDTH, |column| (column as usize).max(8) - 8);
            let map = 0x1800 | (s.lcdc as usize & 0x08) << 7;
            let row = s.line.wrapping_add(s.scy) as usize;
            self.draw_tiles(&mut colours[..split], map, s.scx as usize, row);
            if let Some(blank) = self.blank_column() {
                // Everything after it comes one pixel later.
                let first = (blank as usize).max(8) - 8;
                let column = first + s.scx as usize + 255;
                self.draw_tiles(&mut colours[first..], map, column, row);
                if blank >= 8 {
                    colours[first] = 0;
                }
            }
            if split < WIDTH {
                let map = 0x1800 | (s.lcdc as usize & 0x40) << 4;
                let row = s.window_line as usize;
                let column = split + 7 - s.wx as usize;
                self.draw_tiles(&mut colours[split..], map, column, row);
            }
        }
        let mut shades = colours.map(|colour| s.bgp >> (2 * colour) & 3);
        if s.lcdc & 2 != 0 {
            self.draw_sprites(&colours, &mut shades);
        }
        self.screen[WIDTH * s.line as usize..][..WIDTH].copy_from_slice(&shades);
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Model;

    /// Numbers below a limit that look random but are the same in every run.
    fn numbers(seed: u64) -> impl FnMut(u64) -> u8 {
        let mut random = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1;
        move |below| {
            random ^= random << 13;
            random ^= random >> 7;
            random ^= random << 17;
            ((random >> 32) % below) as u8
        }
    }

    /// A machine with random video memory and registers, at the start of a frame.
    fn random_scene(mut next: impl FnMut(u64) -> u8, model: Model) -> Box<Machine> {
        let mut machine = Machine::new_as(vec![0; 0x8000].into(), model).unwrap();
        let s = &mut machine.state.core;
        s.vram.fill_with(|| next(256));
        let crowded = next(2) == 0;
        for sprite in s.oam.as_chunks_mut::<4>().0 {
            let x = if crowded { next(40) } else { next(176) };
            *sprite = [next(160), x, next(256), next(256)];
        }
        s.lcdc = 0x80 | next(128);
        s.scx = next(256);
        s.scy = next(256);
        s.wy = next(100);
        s.wx = if next(2) == 0 { next(20) } else { next(180) };
        [s.bgp, s.obp[0], s.obp[1]] = [next(256), next(256), next(256)];
        machine
    }

    fn run_one_event(machine: &mut Machine) {
        machine.state.core.now = machine.state.core.next_event;
        machine.run_events();
    }

    /// The quick way to draw and time a line must agree with the pipeline.
    #[test]
    fn plain_lines_match_the_pipeline() {
        for seed in 0..400 {
            for model in [Model::Original, Model::Color] {
                let mut next = numbers(seed);
                let mut quick = random_scene(&mut next, model);
                let mut exact = quick.clone();
                exact.exact = true;
                while quick.state.core.now < 2 * FRAME + 5000 {
                    if quick.state.core.ppu_phase != HBLANK && next(20) == 0 {
                        let (port, value) = match next(4) {
                            0 => (0x4B, next(170)),
                            1 => (0x43, next(256)),
                            _ => (0x40, 0x80 | next(128)),
                        };
                        quick.write_ppu(port, value);
                        exact.write_ppu(port, value);
                    }
                    run_one_event(&mut quick);
                    run_one_event(&mut exact);
                    let [a, b] = [&quick, &exact].map(|m| &m.state.core);
                    let place = format!(
                        "seed {seed}, {model:?}, line {}, LCDC {:02X}, SCX {}, WX {}, WY {}",
                        a.line, a.lcdc, a.scx, a.wx, a.wy
                    );
                    assert_eq!(a.hblank_dot, b.hblank_dot, "HBlank, {place}");
                    assert_eq!(a.window_line, b.window_line, "window row, {place}");
                    assert!(quick.screen == exact.screen, "picture, {place}");
                    assert!(quick.colours == exact.colours, "colours, {place}");
                }
            }
        }
    }
    /// After any writes in the middle of a line, its planned end is right, or known
    /// to be open and not too late.
    #[test]
    fn writes_leave_the_planned_end_right() {
        let (mut fixed, mut open) = (0, 0);
        for seed in 0..300 {
            for model in [Model::Original, Model::Color] {
                let mut next = numbers(seed);
                let mut machine = random_scene(&mut next, model);
                while machine.state.core.now < 2 * FRAME + 5000 {
                    let s = &mut machine.state.core;
                    if s.ppu_phase != HBLANK || s.now + 4 >= s.next_event || next(4) == 0 {
                        run_one_event(&mut machine);
                        continue;
                    }
                    s.now = s.now / 4 * 4 + 4 * (1 + next(3) as u64);
                    if s.now >= s.next_event {
                        machine.run_events();
                        continue;
                    }
                    let port = [0x40, 0x42, 0x43, 0x47, 0x48, 0x49, 0x4A, 0x4B][next(8) as usize];
                    let value = if port == 0x40 { 0x80 } else { 0 } | next(170);
                    machine.write_ppu(port, value);
                    let end = machine.pipe_end() as u64;
                    let s = &machine.state.core;
                    let planned = s.ppu_at - s.line_start;
                    if s.pipe.on == END_UNKNOWN {
                        open += 1;
                        assert!(planned <= end, "seed {seed}, {model:?}, line {}", s.line);
                    } else {
                        fixed += 1;
                        assert_eq!(planned, end + 1, "seed {seed}, {model:?}, line {}", s.line);
                    }
                }
            }
        }
        assert!(fixed > 10_000 && open > 10_000, "{fixed} {open}");
    }
}
