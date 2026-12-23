//! Memory map, timer, sprite DMA, serial port, joypad and sound registers.

use crate::Machine;
use crate::cart::{BG_COLOURS, OBJ_COLOURS, WRAM_BANKS};
use crate::state::NEVER;

pub const VBLANK: u8 = 1;
pub const STAT: u8 = 2;
const TIMER: u8 = 4;
const SERIAL: u8 = 8;
pub const JOYPAD: u8 = 16;

/// Ticks per TIMA step, as a power of two, for each value of TAC bits 0-1.
const TIMER_SHIFT: [u32; 4] = [10, 4, 6, 8];
/// Ticks per serial bit, as a power of two (8192 Hz).
const SERIAL_SHIFT: u32 = 9;
/// The same for the Color's fast mode (262144 Hz).
const FAST_SERIAL_SHIFT: u32 = 4;
/// Bytes kept from the link port, so a chatty game cannot fill the memory.
const SERIAL_LIMIT: usize = 0x1_0000;

/// Bits of FF10..FF2F that always read as 1.
const SOUND_MASK: [u8; 0x20] = [
    0x80, 0x3F, 0x00, 0xFF, 0xBF, 0xFF, 0x3F, 0x00, 0xFF, 0xBF, 0x7F, 0xFF, 0x9F, 0xFF, 0xBF, 0xFF,
    0xFF, 0x00, 0x00, 0xBF, 0x00, 0x00, 0x70, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
];
const NR52: usize = 0x16;

impl Machine {
    // --- One machine cycle ---

    #[inline(always)]
    pub(crate) fn idle(&mut self) {
        self.state.core.now += self.state.core.cycle as u64;
        if self.state.core.now >= self.state.core.next_event {
            self.run_events();
        }
    }

    #[inline(always)]
    pub(crate) fn read(&mut self, address: u16) -> u8 {
        self.idle();
        if self.state.core.dma_active != 0 {
            self.read_during_dma(address)
        } else {
            self.read_bus::<true>(address)
        }
    }

    #[inline(always)]
    pub(crate) fn write(&mut self, address: u16, value: u8) {
        self.idle();
        if self.state.core.dma_active != 0 && self.dma_conflict(address) {
            return;
        }
        self.write_bus::<true>(address, value);
    }

    /// Let every part whose time has come do its work.
    #[inline(never)]
    pub(crate) fn run_events(&mut self) {
        let now = self.state.core.now;
        if self.state.core.dma_at <= now {
            self.dma_event();
        }
        if self.state.core.timer_at <= now {
            self.timer_event();
        }
        if self.state.core.serial_at <= now {
            self.state.core.serial_at = NEVER;
            self.state.core.sb = 0xFF;
            self.state.core.sc &= 0x7F;
            self.state.core.int_flag |= SERIAL;
        }
        while self.state.core.ppu_at <= now {
            self.ppu_event();
        }
        self.plan_events();
    }

    /// Must be called whenever one of the event times changes.
    pub(crate) fn plan_events(&mut self) {
        let s = &mut self.state.core;
        s.next_event = s.ppu_at.min(s.timer_at).min(s.dma_at).min(s.serial_at);
    }

    // --- Memory map ---

    /// Read memory without side effects or timing. `CPU` applies the PPU's locks
    /// on video memory, which a caller from outside does not want.
    #[inline(always)]
    pub(crate) fn read_bus<const CPU: bool>(&self, address: u16) -> u8 {
        let s = &self.state.core;
        match address >> 13 {
            0..=3 => self.read_rom(address),
            6 => s.wram[address as usize & 0x1FFF],
            7 if address >= 0xFF80 && address != 0xFFFF => s.hram[address as usize - 0xFF80],
            _ => self.read_rest::<CPU>(address),
        }
    }

    #[inline(never)]
    fn read_rest<const CPU: bool>(&self, address: u16) -> u8 {
        let s = &self.state.core;
        match address {
            0x8000..=0x9FFF if CPU && !self.vram_readable() => 0xFF,
            0x8000..=0x9FFF if s.vram_bank != 0 => self.state.tail[address as usize & 0x1FFF],
            0x8000..=0x9FFF => s.vram[address as usize & 0x1FFF],
            0xA000..=0xBFFF => self.read_cart_ram(address),
            0xE000..=0xFDFF => s.wram[address as usize & 0x1FFF],
            0xFE00..=0xFE9F if CPU && !self.oam_readable() => 0xFF,
            0xFE00..=0xFE9F => s.oam[address as usize - 0xFE00],
            0xFEA0..=0xFEFF => 0,
            0xFF00..=0xFF7F => self.read_io(address as u8),
            _ => s.int_enable,
        }
    }

    #[inline(always)]
    pub(crate) fn write_bus<const CPU: bool>(&mut self, address: u16, value: u8) {
        let s = &mut self.state.core;
        match address >> 13 {
            6 => s.wram[address as usize & 0x1FFF] = value,
            7 if address >= 0xFF80 && address != 0xFFFF => {
                s.hram[address as usize - 0xFF80] = value;
            }
            _ => self.write_rest::<CPU>(address, value),
        }
    }

    #[inline(never)]
    fn write_rest<const CPU: bool>(&mut self, address: u16, value: u8) {
        match address {
            0..=0x7FFF => self.write_mapper(address, value),
            0x8000..=0x9FFF => {
                if !CPU || self.vram_writable() {
                    let bank = if self.state.core.vram_bank != 0 {
                        &mut self.state.tail[..]
                    } else {
                        &mut self.state.core.vram[..]
                    };
                    bank[address as usize & 0x1FFF] = value;
                }
            }
            0xA000..=0xBFFF => self.write_cart_ram(address, value),
            0xE000..=0xFDFF => self.state.core.wram[address as usize & 0x1FFF] = value,
            0xFE00..=0xFE9F => {
                if !CPU || self.oam_writable() {
                    self.state.core.oam[address as usize - 0xFE00] = value;
                    self.sprite_lines = None;
                }
            }
            0xFF00..=0xFF7F => self.write_io(address as u8, value),
            0xFFFF => self.state.core.int_enable = value,
            _ => {}
        }
    }

    /// Read memory as a debugger would: no time passes and nothing is locked.
    pub fn peek(&self, address: u16) -> u8 {
        self.read_bus::<false>(address)
    }

    /// Write memory as a debugger would. Below 0x8000 this still reaches the
    /// mapper, not the ROM.
    pub fn poke(&mut self, address: u16, value: u8) {
        self.write_bus::<false>(address, value);
    }

    fn read_io(&self, port: u8) -> u8 {
        let s = &self.state.core;
        match port {
            0x00 => 0xC0 | s.joyp_select | self.joypad_lines(),
            0x01 => s.sb,
            0x02 if self.color_game() => 0x7C | s.sc,
            0x02 => 0x7E | s.sc,
            0x04 => (self.divider() >> 8) as u8,
            0x05 => s.tima.wrapping_add(self.tima_steps() as u8),
            0x06 => s.tma,
            0x07 => 0xF8 | s.tac,
            0x0F => 0xE0 | s.int_flag,
            0x10..=0x2F => self.read_sound(port as usize - 0x10),
            0x30..=0x3F => s.sound[port as usize - 0x10],
            0x40..=0x4B => self.read_ppu(port),
            _ if self.color() => self.read_color_io(port),
            _ => 0xFF,
        }
    }

    fn write_io(&mut self, port: u8, value: u8) {
        let s = &mut self.state.core;
        match port {
            0x00 => {
                let before = self.joypad_lines();
                self.state.core.joyp_select = value & 0x30;
                self.joypad_interrupt(before);
            }
            0x01 => s.sb = value,
            0x02 => self.write_serial_control(value),
            0x04 => self.reset_divider(),
            0x05 => {
                // In the cycle of a reload the new TMA value wins.
                if s.reload_time != s.now {
                    s.reload_pending = 0;
                    s.tima = value;
                    s.tima_time = s.now;
                    self.plan_timer();
                }
            }
            0x06 => {
                self.sync_tima();
                let s = &mut self.state.core;
                s.tma = value;
                if s.reload_time == s.now {
                    s.tima = value;
                }
                self.plan_timer();
            }
            0x07 => {
                let before = self.timer_signal();
                self.sync_tima();
                self.state.core.tac = value & 7;
                self.timer_edge(before);
            }
            0x0F => s.int_flag = value & 0x1F,
            0x10..=0x3F => self.write_sound(port as usize - 0x10, value),
            0x40..=0x4B => self.write_ppu(port, value),
            _ if self.color() => self.write_color_io(port, value),
            _ => {}
        }
    }

    // --- Timer. TIMA counts falling edges of one bit of the 16-bit divider. ---

    fn divider(&self) -> u64 {
        let s = &self.state.core;
        s.now.wrapping_sub(s.div_zero) << s.fast
    }

    /// When the divider reaches a count.
    fn divider_time(&self, count: u64) -> u64 {
        let s = &self.state.core;
        s.div_zero.wrapping_add(count >> s.fast)
    }

    fn timer_shift(&self) -> u32 {
        TIMER_SHIFT[self.state.core.tac as usize & 3]
    }

    /// The input TIMA watches: the selected divider bit, if the timer is on.
    fn timer_signal(&self) -> bool {
        self.state.core.tac & 4 != 0 && self.divider() >> (self.timer_shift() - 1) & 1 != 0
    }

    /// How many steps TIMA has taken since it was last brought up to date.
    fn tima_steps(&self) -> u64 {
        let s = &self.state.core;
        if s.tac & 4 == 0 {
            return 0;
        }
        let shift = self.timer_shift();
        (self.divider() >> shift) - (s.tima_time.wrapping_sub(s.div_zero) << s.fast >> shift)
    }

    fn sync_tima(&mut self) {
        // An overflow is an event of its own, so this never wraps.
        let steps = self.tima_steps() as u8;
        self.state.core.tima = self.state.core.tima.wrapping_add(steps);
        self.state.core.tima_time = self.state.core.now;
    }

    /// Work out when TIMA next overflows. `tima` must be up to date.
    fn plan_timer(&mut self) {
        if self.state.core.reload_pending == 0 {
            self.state.core.timer_at = if self.state.core.tac & 4 == 0 {
                NEVER
            } else {
                let shift = self.timer_shift();
                let steps = 0x100 - self.state.core.tima as u64;
                self.divider_time(((self.divider() >> shift) + steps) << shift)
            };
        }
        self.plan_events();
    }

    fn timer_event(&mut self) {
        let s = &mut self.state.core;
        s.tima_time = s.now;
        if s.reload_pending == 0 {
            // TIMA reads zero for one cycle before the reload and interrupt.
            s.tima = 0;
            s.reload_pending = 1;
            s.timer_at = s.now + s.cycle as u64;
        } else {
            s.reload_pending = 0;
            s.tima = s.tma;
            s.reload_time = s.now;
            s.int_flag |= TIMER;
            self.plan_timer();
        }
    }

    /// After a register write: if the watched input fell, TIMA steps once more.
    fn timer_edge(&mut self, before: bool) {
        if before && !self.timer_signal() {
            let s = &mut self.state.core;
            s.tima = s.tima.wrapping_add(1);
            if s.tima == 0 {
                s.reload_pending = 1;
                s.timer_at = s.now + s.cycle as u64;
            }
        }
        self.plan_timer();
    }

    pub(crate) fn reset_divider(&mut self) {
        let before = self.timer_signal();
        self.sync_tima();
        self.state.core.div_zero = self.state.core.now;
        self.timer_edge(before);
    }

    // --- Serial port, with nothing connected ---

    fn write_serial_control(&mut self, value: u8) {
        let color = self.color_game();
        self.state.core.sc = value & if color { 0x83 } else { 0x81 };
        self.state.core.serial_at = NEVER;
        if value & 0x81 == 0x81 {
            if self.serial.len() < SERIAL_LIMIT {
                self.serial.push(self.state.core.sb);
            }
            // The bit clock is part of the divider, so the first bit is cut short.
            let shift = if color && value & 2 != 0 {
                FAST_SERIAL_SHIFT
            } else {
                SERIAL_SHIFT
            };
            let bits = (self.divider() >> shift) + 8;
            self.state.core.serial_at = self.divider_time(bits << shift);
        }
        self.plan_events();
    }

    // --- Joypad ---

    /// The low four bits of the joypad register: 0 means pressed.
    pub(crate) fn joypad_lines(&self) -> u8 {
        let s = &self.state.core;
        let mut pressed = 0;
        if s.joyp_select & 0x10 == 0 {
            pressed |= s.buttons & 15;
        }
        if s.joyp_select & 0x20 == 0 {
            pressed |= s.buttons >> 4;
        }
        pressed ^ 15
    }

    pub(crate) fn joypad_interrupt(&mut self, before: u8) {
        if before & !self.joypad_lines() != 0 {
            self.state.core.int_flag |= JOYPAD;
        }
    }

    // --- Sprite DMA: 160 bytes, one per machine cycle ---

    pub(crate) fn start_dma(&mut self, page: u8) {
        let s = &mut self.state.core;
        s.dma_reg = page;
        // Above 0xDFFF the source address wraps into work RAM.
        s.dma_next_page = if page >= 0xE0 { page - 0x20 } else { page };
        s.dma_start = s.now + 2 * s.cycle as u64;
        if s.dma_active == 0 {
            s.dma_at = s.dma_start;
        }
        self.plan_events();
    }

    fn dma_event(&mut self) {
        let s = &mut self.state.core;
        if s.dma_start <= s.now {
            s.dma_start = NEVER;
            s.dma_page = s.dma_next_page;
            s.dma_index = 0;
            s.dma_active = 1;
        }
        if s.dma_index as usize >= s.oam.len() {
            s.dma_active = 0;
            s.dma_at = s.dma_start;
            return;
        }
        s.dma_at = s.now + s.cycle as u64;
        let index = s.dma_index;
        s.dma_index += 1;
        let source = u16::from_be_bytes([s.dma_page, index]);
        let byte = self.read_bus::<false>(source);
        self.state.core.dma_byte = byte;
        self.state.core.oam[index as usize] = byte;
        self.sprite_lines = None;
    }

    /// Whether the DMA is using the bus this address is on. Video RAM has its own.
    fn dma_conflict(&self, address: u16) -> bool {
        let video = |address: u16| address >> 13 == 4;
        match address {
            0..=0xFDFF => video(address) == video((self.state.core.dma_page as u16) << 8),
            0xFE00..=0xFEFF => true,
            _ => false,
        }
    }

    #[cold]
    fn read_during_dma(&self, address: u16) -> u8 {
        if !self.dma_conflict(address) {
            self.read_bus::<true>(address)
        } else if address >= 0xFE00 {
            0xFF
        } else {
            self.state.core.dma_byte
        }
    }

    // --- Game Boy Color ---

    fn read_color_io(&self, port: u8) -> u8 {
        let s = &self.state.core;
        let game = self.color_game();
        match port {
            0x4D if game => 0x7E | s.fast << 7 | s.speed_armed,
            0x4F => 0xFE | s.vram_bank,
            // Copies count down; bit 7 is clear while one is under way.
            0x55 if game => s.copy_left | (1 - s.copy_on) << 7,
            // The infrared port sees no light.
            0x56 if game => 0x3E,
            0x68 => 0x40 | s.bg_colour_index,
            0x6A => 0x40 | s.obj_colour_index,
            0x69 | 0x6B if !game || self.palette_locked() => 0xFF,
            0x69 => self.state.tail[BG_COLOURS + (s.bg_colour_index & 0x3F) as usize],
            0x6B => self.state.tail[OBJ_COLOURS + (s.obj_colour_index & 0x3F) as usize],
            0x6C if game => 0xFE | s.spare_ports[0],
            0x70 if game => 0xF8 | s.wram_bank_written,
            0x72 | 0x73 => s.spare_ports[port as usize - 0x71],
            0x74 if game => s.spare_ports[3],
            0x75 => 0x8F | s.spare_ports[4],
            // The four sound channels' levels: silence.
            0x76 | 0x77 => 0,
            _ => 0xFF,
        }
    }

    fn write_color_io(&mut self, port: u8, value: u8) {
        let game = self.color_game();
        let locked = self.palette_locked();
        let s = &mut self.state.core;
        match port {
            0x72 | 0x73 => s.spare_ports[port as usize - 0x71] = value,
            0x75 => s.spare_ports[4] = value & 0x70,
            _ if !game => {}
            0x4D => s.speed_armed = value & 1,
            0x4F => s.vram_bank = value & 1,
            0x51 => s.copy_from[0] = value,
            0x52 => s.copy_from[1] = value & 0xF0,
            0x53 => s.copy_to[0] = value & 0x1F,
            0x54 => s.copy_to[1] = value & 0xF0,
            0x55 => self.start_copy(value),
            0x68 => s.bg_colour_index = value & 0xBF,
            0x6A => s.obj_colour_index = value & 0xBF,
            0x69 | 0x6B => {
                let (base, index) = if port == 0x69 {
                    (BG_COLOURS, &mut s.bg_colour_index)
                } else {
                    (OBJ_COLOURS, &mut s.obj_colour_index)
                };
                if !locked {
                    self.state.tail[base + (*index & 0x3F) as usize] = value;
                }
                // Bit 7 asks to move on after each write, even a failed one.
                if *index & 0x80 != 0 {
                    *index = 0x80 | index.wrapping_add(1) & 0x3F;
                }
            }
            0x6C => s.spare_ports[0] = value & 1,
            0x70 => self.switch_wram(value & 7),
            0x74 => s.spare_ports[3] = value,
            _ => {}
        }
    }

    /// Put another bank at 0xD000. The current one always lies in `wram`, which
    /// keeps every memory access as simple as on the original Game Boy; bank 1
    /// waits in the place of the current bank.
    fn switch_wram(&mut self, bank: u8) {
        self.state.core.wram_bank_written = bank;
        let bank = bank.max(1);
        let old = std::mem::replace(&mut self.state.core.wram_bank, bank);
        if old == bank {
            return;
        }
        for bank in [old, bank] {
            if (2..8).contains(&bank) {
                let at = WRAM_BANKS + 0x1000 * (bank as usize - 2);
                let place = &mut self.state.tail[at..at + 0x1000];
                self.state.core.wram[0x1000..].swap_with_slice(place);
            }
        }
    }

    /// FF55: copy blocks to video memory, at once or one in each HBlank.
    fn start_copy(&mut self, value: u8) {
        let s = &mut self.state.core;
        s.copy_left = value & 0x7F;
        if s.copy_on != 0 && value & 0x80 == 0 {
            // This only stops the copies under way.
            s.copy_on = 0;
            return;
        }
        s.copy_on = value >> 7;
        if s.copy_on == 0 || self.in_hblank() {
            self.request_copy();
        }
    }

    /// The CPU waits while blocks are copied: 32 ticks each at either speed.
    pub(crate) fn copy_blocks(&mut self, setup: u32) {
        let hblank = self.state.core.copy_on != 0;
        for _ in 0..setup {
            self.idle();
        }
        loop {
            for _ in 0..16 {
                let s = &self.state.core;
                let byte = self.read_bus::<false>(u16::from_be_bytes(s.copy_from));
                let to = u16::from_be_bytes(s.copy_to) & 0x1FFF;
                self.write_bus::<true>(0x8000 | to, byte);
                let s = &mut self.state.core;
                s.copy_from = u16::from_be_bytes(s.copy_from)
                    .wrapping_add(1)
                    .to_be_bytes();
                s.copy_to = (to + 1).to_be_bytes();
                s.now += 2;
                if s.now >= s.next_event {
                    self.run_events();
                }
            }
            let s = &mut self.state.core;
            s.copy_left = s.copy_left.wrapping_sub(1) & 0x7F;
            if s.copy_left == 0x7F {
                s.copy_on = 0;
                break;
            }
            if hblank {
                break;
            }
        }
    }

    /// STOP with a speed change prepared in FF4D. Only the screen goes on while the
    /// new clock settles.
    pub(crate) fn switch_speed(&mut self) {
        self.reset_divider();
        let s = &mut self.state.core;
        s.speed_armed = 0;
        s.fast ^= 1;
        s.cycle = 4 >> s.fast;
        let pause = (0x20000 >> s.fast) + 4 * s.fast as u64;
        s.timer_at = NEVER;
        let [dma, serial] =
            [&mut s.dma_at, &mut s.serial_at].map(|at| std::mem::replace(at, NEVER));
        self.plan_events();
        let end = self.state.core.now + pause;
        while self.state.core.now < end {
            self.state.core.now = self.state.core.next_event.min(end);
            if self.state.core.next_event <= self.state.core.now {
                self.run_events();
            }
        }
        let s = &mut self.state.core;
        s.dma_at = dma.saturating_add(pause);
        s.serial_at = serial.saturating_add(pause);
        s.div_zero = s.now;
        s.tima_time = s.now;
        self.plan_timer();
    }

    // --- Sound registers. Nothing is played, but they read back as expected. ---

    fn read_sound(&self, index: usize) -> u8 {
        let s = &self.state.core;
        if index != NR52 {
            return s.sound[index] | SOUND_MASK[index];
        }
        let playing = s.sound_end.iter().enumerate();
        let playing = playing.fold(0, |bits, (channel, &end)| {
            bits | ((end > s.now) as u8) << channel
        });
        s.sound_on << 7 | SOUND_MASK[NR52] | playing
    }

    fn write_sound(&mut self, index: usize, value: u8) {
        let s = &mut self.state.core;
        if index == NR52 {
            s.sound_on = value >> 7;
            if s.sound_on == 0 {
                s.sound[..0x20].fill(0);
                s.sound_end = [0; 4];
            }
            return;
        }
        if s.sound_on == 0 && index < 0x20 {
            return;
        }
        s.sound[index] = value;
        if index >= 0x14 {
            return;
        }
        let (channel, register) = (index / 5, index % 5);
        let first = channel * 5;
        // A channel is silent whenever its volume unit (DAC) is off.
        let powered = if channel == 2 {
            s.sound[first] & 0x80 != 0
        } else {
            s.sound[first + 2] & 0xF8 != 0
        };
        if !powered {
            s.sound_end[channel] = 0;
        } else if register == 4 && value & 0x80 != 0 {
            // The length counter steps at 256 Hz. It is only modelled from here.
            let longest = if channel == 2 { 256 } else { 64 };
            let length = longest - s.sound[first + 1] as u64 % longest;
            s.sound_end[channel] = if value & 0x40 != 0 {
                s.now + (length << 14)
            } else {
                NEVER
            };
        }
    }
}
