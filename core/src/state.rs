//! Everything that can change while a game runs, as plain integers.
//!
//! `State` holds no pointers, no `bool`s, no enums and no padding, so saving is
//! one copy and any bytes of the right length are a valid value of the type.

use crate::FRAME;
use crate::cart::COLOR_GAME;
use crate::pipe::SPRITE_DOTS;
use crate::ppu::{DRAW, DRAW_DOT, HBLANK, HEIGHT, OFF};
use crate::sound::LONGEST_LAG;

/// The largest cartridge RAM a supported mapper can address.
pub const MAX_CART_RAM: usize = 0x20000;
/// First field of every state; change the last digit when the layout changes.
pub const MAGIC: u32 = u32::from_le_bytes(*b"RGB3");
/// A time that never comes, for events that are switched off.
pub const NEVER: u64 = u64::MAX;

/// Declares the struct and checks at compile time that it has no padding.
macro_rules! flat {
    ($(#[$meta:meta])* pub struct $name:ident { $($(#[$doc:meta])* $field:ident: $ty:ty,)* }) => {
        $(#[$meta])*
        #[repr(C)]
        #[derive(Clone, Copy, PartialEq, Eq)]
        pub struct $name { $($(#[$doc])* pub $field: $ty,)* }
        const _: () = assert!(size_of::<$name>() == 0 $(+ size_of::<$ty>())*);
    };
}

flat! {
    /// The pixel pipeline in the middle of a line, see `pipe`.
    #[derive(Default)]
    pub struct Pipe {
        /// The dot of the line that comes next.
        dot: u16,
        /// Whether the pipeline is drawing this line, or `END_UNKNOWN`.
        on: u8,
        column: u8,
        /// Pixels thrown away so far for fine scrolling, and whether that is done.
        skipped: u8,
        aligned: u8,

        /// The tile being fetched.
        step: u8,
        area: u8,
        window_column: u8,
        tile: u8,
        next_attributes: u8,
        low: u8,
        high: u8,

        /// The queue: two bit planes, first pixel on the left.
        queued: u8,
        pixels: [u8; 2],
        attributes: u8,

        /// The window began in this very column.
        window_fresh: u8,
        last_wx: u8,

        /// The sprites on this line, as OAM offsets from left to right.
        sprites: [u8; 10],
        sprite_count: u8,
        sprite_next: u8,
        sprite_step: u8,
        sprite_low: u8,
        /// LCDC bit 1 as the queue sees it, one dot after the fetcher does.
        show_sprites: u8,
        /// Sprite pixels for the next eight columns and the sprites they are from.
        obj: [u8; 8],
        obj_from: [u8; 8],

        /// The first visible pixel, for one more dot.
        first: [u8; 3],
        first_pending: u8,
        /// A misread of the Color, for the dot in which LCDC changes.
        glitch: u8,
        /// The column at the start of the fetch.
        fetch_column: u8,
    }
}

flat! {
    /// The sound unit, see `sound`. Channels are numbered from 0.
    pub struct Sound {
        /// The sequencer has done all its steps up to this time.
        time: u64,
        /// When each channel's waveform moves on. It may lie in the past, as waveforms
        /// are only brought up to date when they matter.
        next: [u64; 4],
        /// When channel 2 last read from wave memory.
        wave_read: u64,
        length: [u16; 4],
        /// The pitch the sweep of channel 0 works with.
        sweep_pitch: u16,
        /// The shift register of channel 3.
        noise: u16,
        /// FF10..FF3F as last written; the last 16 are wave memory.
        registers: [u8; 0x30],
        on: u8,
        /// The sequencer's next step, 0..=7.
        step: u8,
        playing: [u8; 4],
        volume: [u8; 4],
        volume_timer: [u8; 4],
        /// Where in its waveform each channel is.
        place: [u8; 4],
        /// The byte channel 2 is playing.
        wave_byte: u8,
        sweep_timer: u8,
        sweep_on: u8,
        /// The sweep has gone down since the channel was started.
        sweep_down: u8,
        unused: [u8; 6],
    }
}

flat! {
    /// The machine without its cartridge RAM. Times are in clock ticks
    /// (4,194,304 per second) since power-on.
    pub struct Core {
        // Checked on load, so a state cannot be put into the wrong game.
        magic: u32,
        rom_id: u32,
        cart_ram_len: u32,
        /// 0 on an original Game Boy, else see the constants in `cart`.
        model: u32,

        now: u64,
        /// The earliest of the `*_at` times below.
        next_event: u64,
        ppu_at: u64,
        timer_at: u64,
        dma_at: u64,
        serial_at: u64,

        /// When dot 0 of the current line was.
        line_start: u64,
        /// With the screen off, when the current frame ends.
        frame_at: u64,
        /// When the 16-bit divider was last zero.
        div_zero: u64,
        /// The time `tima` was last brought up to date.
        tima_time: u64,
        /// The last time TIMA was reloaded from TMA.
        reload_time: u64,
        /// When a requested sprite DMA copies its first byte.
        dma_start: u64,
        /// When the current second of the cartridge clock began, or while the clock is
        /// stopped the part of it that has passed.
        rtc: u64,
        sound: Sound,

        /// ROM offsets of the banks at 0x0000 and 0x4000.
        rom_base: [u32; 2],
        ram_base: u32,

        sp: u16,
        pc: u16,
        rom_bank: u16,
        /// First dot of HBlank on the current line.
        hblank_dot: u16,
        pipe: Pipe,

        /// B, C, D, E, H, L, F, A: the order opcodes use, with F in the free slot.
        r: [u8; 8],
        ime: u8,
        /// Unusual CPU conditions, see the constants in `cpu`. Zero is normal.
        cpu_state: u8,
        int_flag: u8,
        int_enable: u8,

        buttons: u8,
        joyp_select: u8,
        sb: u8,
        sc: u8,

        tima: u8,
        tma: u8,
        tac: u8,
        /// TIMA has overflowed and is reloaded one machine cycle later.
        reload_pending: u8,

        dma_reg: u8,
        dma_active: u8,
        dma_page: u8,
        dma_next_page: u8,
        dma_index: u8,
        /// The byte on the bus, which conflicting CPU reads see.
        dma_byte: u8,

        lcdc: u8,
        scy: u8,
        scx: u8,
        lyc: u8,
        bgp: u8,
        obp: [u8; 2],
        wy: u8,
        wx: u8,
        ppu_phase: u8,
        /// The line being drawn, 0..=153. LY reads 0 for most of line 153.
        line: u8,
        ly: u8,
        /// The value LYC is compared with, or 0xFF for a moment between lines.
        ly_compare: u8,
        /// STAT bit 2.
        lyc_match: u8,
        /// The STAT bits that allow interrupts.
        stat_enable: u8,
        /// The mode condition that is now true, as its STAT enable bit.
        stat_source: u8,
        /// The level of the shared interrupt line; only a rise interrupts.
        stat_level: u8,
        /// The line right after the screen is switched on has no sprite search.
        short_line: u8,
        /// WY has matched during this frame.
        window_reached: u8,
        window_line: u8,
        window_used: u8,
        /// What the Color's tile memory gave last, see `pipe`.
        tile_latch: u8,
        /// The next line is all window, see `Machine::look_for_window`.
        window_next: u8,
        frame_done: u8,

        mbc_low: u8,
        mbc_high: u8,
        mbc_mode: u8,
        ram_enabled: u8,
        rtc_select: u8,
        /// Seconds, minutes, hours, days, and one more bit of the days with flags.
        clock: [u8; 5],
        rtc_latch_armed: u8,
        rtc_latched: [u8; 5],

        /// Clock ticks per machine cycle: 4, or 2 at double speed.
        cycle: u8,
        /// 1 at double speed.
        fast: u8,
        speed_armed: u8,
        vram_bank: u8,
        /// The bank at 0xD000, and what was written to choose it.
        wram_bank: u8,
        wram_bank_written: u8,
        bg_colour_index: u8,
        obj_colour_index: u8,
        /// Block copies to video memory: 16-byte blocks left, less one.
        copy_left: u8,
        /// Whether one block is copied in each HBlank.
        copy_on: u8,
        copy_from: [u8; 2],
        copy_to: [u8; 2],
        /// Registers without a known use: FF6C and FF72..FF75.
        spare_ports: [u8; 5],
        /// The screen stays blank for the first picture after it is switched on.
        first_picture: u8,
        unused: [u8; 7],

        hram: [u8; 0x7F],
        oam: [u8; 0xA0],
        wram: [u8; 0x2000],
        vram: [u8; 0x2000],
    }
}

impl Core {
    /// Whether a run could have led here. A damaged state might otherwise wait for
    /// a time that never comes, or draw outside the picture.
    pub fn is_possible(&self) -> bool {
        let soon = self.now.saturating_add(2 * FRAME);
        let since_line = self.now.wrapping_sub(self.line_start);
        let on_or_off = [
            self.fast,
            self.speed_armed,
            self.vram_bank,
            self.copy_on,
            self.short_line,
            self.lyc_match,
            self.window_used,
            self.window_next,
            self.sound.on,
            self.sound.sweep_on,
            self.sound.sweep_down,
            self.first_picture,
        ];
        let events = [self.ppu_at, self.timer_at, self.dma_at, self.serial_at];
        let drawing = matches!(self.ppu_phase, DRAW | HBLANK);
        on_or_off.iter().all(|&value| value < 2)
            && (self.fast == 0 || self.model == COLOR_GAME)
            && self.cycle == 4 >> self.fast
            && self.now < NEVER / 4
            && events.iter().min() == Some(&self.next_event)
            && (self.ppu_at.saturating_add(FRAME) > self.now && self.ppu_at < soon)
            && self.frame_at < soon
            && (self.div_zero <= self.tima_time && self.tima_time <= self.now)
            && self.line_start <= self.now
            && (self.div_zero <= self.sound.time && self.sound.time <= self.now)
            && self.now - self.sound.time < 2 * LONGEST_LAG
            && self.sound.playing.iter().all(|&playing| playing < 2)
            && self.sound.volume.iter().all(|&volume| volume < 16)
            && self.sound.length.iter().all(|&length| length <= 256)
            && (self.sound.step < 8 && self.sound.sweep_pitch < 2048)
            && (self.ppu_phase == OFF || since_line < FRAME)
            && self.ppu_phase <= HBLANK
            && self.line < if drawing { HEIGHT as u8 } else { 154 }
            && (self.ppu_phase != HBLANK || since_line >= DRAW_DOT)
            && self.pipe.sprite_step < SPRITE_DOTS
            && self.pipe.sprite_next <= self.pipe.sprite_count
            && self.pipe.sprite_count <= 10
    }
}

/// Extra memory of a Game Boy Color: the second video bank, work RAM banks 2-7
/// and two palettes of 64 bytes.
pub const COLOR_RAM: usize = 0x2000 + 0x6000 + 0x80;
pub const MAX_TAIL: usize = COLOR_RAM + MAX_CART_RAM;

/// The core followed directly by `COLOR_RAM` bytes, on a Game Boy Color only, and
/// by cartridge RAM. A saved state ends there, so games pay only for what they have.
#[repr(C)]
#[derive(Clone)]
pub struct State {
    pub core: Core,
    pub tail: [u8; MAX_TAIL],
}
const _: () = assert!(size_of::<State>() == size_of::<Core>() + MAX_TAIL);
