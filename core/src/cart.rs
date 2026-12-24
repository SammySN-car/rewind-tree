//! Cartridges (plain ROM, MBC1, MBC3 with its clock, MBC5) and power-on.

use std::sync::Arc;

use crate::state::{COLOR_RAM, Core, MAGIC, MAX_CART_RAM, MAX_TAIL, NEVER, Sound, State};
use crate::{FRAME, Machine, Model};

const SECOND: u64 = 4_194_304;

// Values of `Core::model` besides 0. A Color runs older games with fixed colours.
const COLOR_OLD_GAME: u32 = 1;
pub const COLOR_GAME: u32 = 2;

// Offsets in the extra memory of a Color.
pub const WRAM_BANKS: usize = 0x2000;
pub const BG_COLOURS: usize = 0x8000;
pub const OBJ_COLOURS: usize = 0x8040;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mapper {
    None,
    /// The bank number has this many low bits: 5, or 4 on multi-game cartridges.
    Mbc1(u8),
    Mbc3,
    Mbc5,
}

/// The parts of a cartridge that never change.
#[derive(Clone)]
pub struct Cart {
    /// Padded so its length is a power of two and at least 32 KiB.
    pub rom: Arc<[u8]>,
    mapper: Mapper,
    has_clock: bool,
    /// Where cartridge RAM starts in the tail of the state, and its size.
    pub ram_start: usize,
    pub ram_len: usize,
    /// `Core::model`: the machine it runs on.
    pub model: u32,
    /// A checksum of the ROM, so states cannot be mixed up between games.
    pub id: u32,
}

impl Cart {
    pub fn new(rom: Arc<[u8]>, model: Option<Model>) -> Result<Self, String> {
        if rom.len() < 0x150 || rom.len() > 0x80_0000 {
            return Err(format!("{} bytes is not a Game Boy ROM size", rom.len()));
        }
        let kind = rom[0x147];
        let mapper = match kind {
            0x00 | 0x08 | 0x09 => Mapper::None,
            0x01..=0x03 => Mapper::Mbc1(if is_multi_game(&rom) { 4 } else { 5 }),
            0x0F..=0x13 => Mapper::Mbc3,
            0x19..=0x1E => Mapper::Mbc5,
            _ => return Err(format!("cartridge type {kind:#04x} is not supported")),
        };
        let needs_color = rom[0x143] & 0xC0 == 0xC0;
        let model = match model {
            Some(Model::Original) if needs_color => {
                return Err("this game needs a Game Boy Color".into());
            }
            Some(Model::Original) => 0,
            None if !needs_color => 0,
            _ if rom[0x143] & 0x80 != 0 => COLOR_GAME,
            _ => COLOR_OLD_GAME,
        };
        let has_ram = matches!(
            kind,
            0x02 | 0x03 | 0x08 | 0x09 | 0x10 | 0x12 | 0x13 | 0x1A | 0x1B | 0x1D | 0x1E
        );
        let ram_len = match rom[0x149] {
            _ if !has_ram => 0,
            0 => 0,
            1 => 0x800,
            2 => 0x2000,
            3 => 0x8000,
            4 => 0x20000,
            5 => 0x10000,
            size => return Err(format!("unknown cartridge RAM size {size:#04x}")),
        };
        debug_assert!(ram_len <= MAX_CART_RAM);
        // FNV-1a: small, and only meant to catch mistakes.
        let id = rom.iter().fold(0x811C_9DC5u32, |hash, &byte| {
            (hash ^ byte as u32).wrapping_mul(0x0100_0193)
        });
        let size = rom.len().next_power_of_two().max(0x8000);
        let rom = if rom.len() == size {
            rom
        } else {
            let mut padded = rom.to_vec();
            padded.resize(size, 0xFF);
            padded.into()
        };
        Ok(Cart {
            rom,
            mapper,
            has_clock: matches!(kind, 0x0F | 0x10),
            ram_start: if model == 0 { 0 } else { COLOR_RAM },
            ram_len,
            model,
            id,
        })
    }
}

/// Multi-game MBC1 cartridges wire the bank number differently, and the header
/// does not say so. They hold several games, so a second logo appears at 0x40104.
fn is_multi_game(rom: &[u8]) -> bool {
    let logo = 0x104..0x134;
    rom.len() == 0x10_0000 && rom[logo.clone()] == rom[0x4_0000..][logo]
}

/// Video memory as the boot ROM leaves it: the logo from the cartridge header, at
/// twice its size, and a small trademark sign.
fn boot_logo(rom: &[u8]) -> [u8; 0x2000] {
    const TRADEMARK: [u8; 8] = [0x3C, 0x42, 0xB9, 0xA5, 0xB9, 0xA5, 0x42, 0x3C];
    let mut vram = [0; 0x2000];
    let nibbles = rom[0x104..0x134].iter().flat_map(|b| [b >> 4, b & 15]);
    for (index, nibble) in nibbles.enumerate() {
        let wide = (0..8).fold(0, |row, bit| row | (nibble >> (bit / 2) & 1) << bit);
        vram[0x10 + 4 * index] = wide;
        vram[0x12 + 4 * index] = wide;
    }
    for (row, bits) in TRADEMARK.into_iter().enumerate() {
        vram[0x190 + 2 * row] = bits;
    }
    for column in 0..12 {
        vram[0x1904 + column] = 1 + column as u8;
        vram[0x1924 + column] = 13 + column as u8;
    }
    vram[0x1910] = 0x19;
    vram
}

/// The palettes the Color's boot ROM sets: white for its own games, and four
/// colours for older ones. Real machines pick others for some Nintendo games.
fn set_first_colours(tail: &mut [u8], model: u32) {
    let rgb = |[r, g, b]: [u16; 3]| r | g << 5 | b << 10;
    let mut set = |at: usize, colour: u16| {
        tail[at..at + 2].copy_from_slice(&colour.to_le_bytes());
    };
    if model == COLOR_GAME {
        (BG_COLOURS..OBJ_COLOURS)
            .step_by(2)
            .for_each(|at| set(at, 0x7FFF));
        return;
    }
    let background = [[31, 31, 31], [15, 31, 6], [0, 12, 24], [0, 0, 0]];
    let sprites = [[31, 31, 31], [31, 16, 16], [18, 7, 7], [0, 0, 0]];
    for index in 0..4 {
        set(BG_COLOURS + 2 * index, rgb(background[index]));
        set(OBJ_COLOURS + 2 * index, rgb(sprites[index]));
        set(OBJ_COLOURS + 8 + 2 * index, rgb(sprites[index]));
    }
}

impl State {
    /// The state the boot ROM leaves behind, as listed in Pan Docs. RAM is random
    /// on real hardware and zero here.
    pub fn power_on(cart: &Cart) -> Self {
        // Any start works for a clock that is this far past a divider reset.
        let now = FRAME;
        let mut registers = [0; 0x30];
        registers[..0x17].copy_from_slice(&[
            0x80, 0xBF, 0xF3, 0xFF, 0xBF, 0, 0x3F, 0, 0xFF, 0xBF, 0x7F, 0xFF, 0x9F, 0xFF, 0xBF, 0,
            0xFF, 0, 0, 0xBF, 0x77, 0xF3, 0xF1,
        ]);
        let checksum_flags = if cart.rom[0x14D] == 0 { 0x80 } else { 0xB0 };
        let mut core = Core {
            magic: MAGIC,
            rom_id: cart.id,
            cart_ram_len: cart.ram_len as u32,
            model: cart.model,
            now,
            next_event: 0,
            ppu_at: NEVER,
            timer_at: NEVER,
            dma_at: NEVER,
            serial_at: NEVER,
            line_start: 0,
            frame_at: 0,
            div_zero: now - 0xABC8,
            tima_time: now,
            reload_time: 0,
            dma_start: NEVER,
            rtc: now,
            sound: Sound {
                time: now,
                next: [now, 0, 0, 0],
                wave_read: 0,
                length: [64, 64, 256, 64],
                sweep_pitch: 0,
                noise: 0x7FFF,
                registers,
                on: 1,
                step: 0,
                // The boot chime still plays, but has faded to silence.
                playing: [1, 0, 0, 0],
                volume: [0; 4],
                volume_timer: [0; 4],
                place: [0; 4],
                wave_byte: 0,
                sweep_timer: 0,
                sweep_on: 0,
                sweep_down: 0,
                unused: [0; 6],
            },
            rom_base: [0, 0x4000],
            ram_base: 0,
            sp: 0xFFFE,
            pc: 0x0100,
            rom_bank: 1,
            hblank_dot: 0,
            pipe: Default::default(),
            r: [0x00, 0x13, 0x00, 0xD8, 0x01, 0x4D, checksum_flags, 0x01],
            ime: 0,
            cpu_state: 0,
            int_flag: 1,
            int_enable: 0,
            buttons: 0,
            joyp_select: 0,
            sb: 0,
            sc: 0,
            tima: 0,
            tma: 0,
            tac: 0,
            reload_pending: 0,
            dma_reg: 0xFF,
            dma_active: 0,
            dma_page: 0,
            dma_next_page: 0,
            dma_index: 0,
            dma_byte: 0,
            lcdc: 0x91,
            scy: 0,
            scx: 0,
            lyc: 0,
            bgp: 0xFC,
            obp: [0xFF; 2],
            wy: 0,
            wx: 0,
            ppu_phase: 0,
            line: 0,
            ly: 0,
            ly_compare: 0,
            lyc_match: 1,
            stat_enable: 0,
            stat_source: 0,
            stat_level: 0,
            short_line: 0,
            window_reached: 0,
            window_line: 0,
            window_used: 0,
            tile_latch: 0,
            window_next: 0,
            frame_done: 0,
            mbc_low: if cart.mapper == Mapper::None { 0 } else { 1 },
            mbc_high: 0,
            mbc_mode: 0,
            ram_enabled: (cart.mapper == Mapper::None) as u8,
            rtc_select: 0,
            clock: [0; 5],
            rtc_latch_armed: 0,
            rtc_latched: [0; 5],
            cycle: 4,
            fast: 0,
            speed_armed: 0,
            vram_bank: 0,
            wram_bank: 1,
            wram_bank_written: 0,
            bg_colour_index: 0,
            obj_colour_index: 0,
            copy_left: 0x7F,
            copy_on: 0,
            copy_from: [0; 2],
            copy_to: [0; 2],
            spare_ports: [0; 5],
            first_picture: 0,
            unused: [0; 7],
            hram: [0; 0x7F],
            oam: [0; 0xA0],
            wram: [0; 0x2000],
            vram: boot_logo(&cart.rom),
        };
        let mut tail = [0; MAX_TAIL];
        if cart.model != 0 {
            // B, C, D, E, H, L, F, A.
            core.r = match cart.model {
                COLOR_GAME => [0x00, 0x00, 0xFF, 0x56, 0x00, 0x0D, 0x80, 0x11],
                _ => [0x00, 0x00, 0x00, 0x08, 0x00, 0x7C, 0x80, 0x11],
            };
            core.div_zero = now
                - if cart.model == COLOR_GAME {
                    0x1E9C
                } else {
                    0x2674
                };
            core.joyp_select = 0x30;
            if cart.model != COLOR_GAME {
                core.bg_colour_index = 0x88;
                core.obj_colour_index = 0x90;
            }
            set_first_colours(&mut tail, cart.model);
        }
        State { core, tail }
    }
}

impl Machine {
    /// Whether this is a Game Boy Color.
    #[inline(always)]
    pub(crate) fn color(&self) -> bool {
        self.state.core.model != 0
    }

    /// Whether it also runs a game that knows about colours.
    #[inline(always)]
    pub(crate) fn color_game(&self) -> bool {
        self.state.core.model == COLOR_GAME
    }

    #[inline(always)]
    pub(crate) fn read_rom(&self, address: u16) -> u8 {
        let base = self.state.core.rom_base[(address >> 14 & 1) as usize] as usize;
        let rom = &self.cart.rom;
        rom[(base | address as usize & 0x3FFF) & (rom.len() - 1)]
    }

    pub(crate) fn read_cart_ram(&self, address: u16) -> u8 {
        let s = &self.state.core;
        if s.ram_enabled == 0 {
            0xFF
        } else if s.rtc_select != 0 {
            s.rtc_latched[s.rtc_select as usize % 5]
        } else if self.cart.ram_len == 0 {
            0xFF
        } else {
            self.state.tail[self.cart_ram_index(address)]
        }
    }

    pub(crate) fn write_cart_ram(&mut self, address: u16, value: u8) {
        if self.state.core.ram_enabled == 0 {
        } else if self.state.core.rtc_select != 0 {
            self.write_clock(value);
        } else if self.cart.ram_len != 0 {
            self.state.tail[self.cart_ram_index(address)] = value;
        }
    }

    fn cart_ram_index(&self, address: u16) -> usize {
        let index = self.state.core.ram_base as usize | address as usize & 0x1FFF;
        self.cart.ram_start + (index & (self.cart.ram_len - 1))
    }

    /// A write below 0x8000 sets a mapper register.
    pub(crate) fn write_mapper(&mut self, address: u16, value: u8) {
        let area = address >> 13;
        let s = &mut self.state.core;
        match self.cart.mapper {
            Mapper::None => (),
            Mapper::Mbc1(low_bits) => {
                match area {
                    0 => s.ram_enabled = (value & 15 == 10) as u8,
                    1 => s.mbc_low = (value & 31).max(1),
                    2 => s.mbc_high = value & 3,
                    _ => s.mbc_mode = value & 1,
                }
                let high = (s.mbc_high as u32) << low_bits;
                let low = s.mbc_low as u32 & ((1 << low_bits) - 1);
                let in_mode_1 = |bank: u32| if s.mbc_mode != 0 { bank } else { 0 };
                s.rom_base = [in_mode_1(high) << 14, (high | low) << 14];
                s.ram_base = in_mode_1(s.mbc_high as u32) << 13;
            }
            Mapper::Mbc3 => match area {
                0 => s.ram_enabled = (value & 15 == 10) as u8,
                1 => s.rom_base[1] = (value as u32).max(1) << 14,
                2 => {
                    let clock = self.cart.has_clock && (0x08..=0x0C).contains(&value);
                    // Registers 8..=12 are kept as 5..=9, so zero can mean RAM.
                    s.rtc_select = if clock { 5 + (value - 8) } else { 0 };
                    s.ram_base = (value as u32 & 7) << 13;
                }
                _ => {
                    if s.rtc_latch_armed != 0 && value == 1 {
                        self.latch_clock();
                    }
                    self.state.core.rtc_latch_armed = (value == 0) as u8;
                }
            },
            Mapper::Mbc5 => {
                match address >> 12 {
                    0 | 1 => s.ram_enabled = (value == 10) as u8,
                    2 => s.rom_bank = s.rom_bank & 0x100 | value as u16,
                    3 => s.rom_bank = s.rom_bank & 0xFF | (value as u16 & 1) << 8,
                    4 | 5 => s.ram_base = (value as u32 & 15) << 13,
                    _ => {}
                }
                s.rom_base[1] = (s.rom_bank as u32) << 14;
            }
        }
    }

    // --- The MBC3 clock. It counts emulated time, so runs stay repeatable. ---

    /// Count the seconds that have passed since the registers were last right.
    fn catch_up_clock(&mut self) {
        let s = &mut self.state.core;
        if s.clock[4] & CLOCK_STOPPED != 0 {
            return;
        }
        let seconds = s.now.saturating_sub(s.rtc) / SECOND;
        s.rtc += seconds * SECOND;
        let mut carry = seconds;
        for (register, (normal, bits)) in s.clock.iter_mut().zip([(60, 6), (60, 6), (24, 5)]) {
            carry = count_on(register, carry, normal, bits);
        }
        let days = (s.clock[4] as u64 & 1) << 8 | s.clock[3] as u64;
        let days = days + carry;
        s.clock[3] = days as u8;
        s.clock[4] = s.clock[4] & !1 | (days >> 8 & 1) as u8;
        if days > 511 {
            s.clock[4] |= 0x80;
        }
    }

    fn latch_clock(&mut self) {
        self.catch_up_clock();
        self.state.core.rtc_latched = self.state.core.clock;
    }

    fn write_clock(&mut self, value: u8) {
        self.catch_up_clock();
        let s = &mut self.state.core;
        // Registers 1..=5 are selected as 5..=9.
        let register = s.rtc_select as usize % 5;
        let value = value & CLOCK_BITS[register];
        let stopped = |s: &Core| s.clock[4] & CLOCK_STOPPED != 0;
        let before = stopped(s);
        s.clock[register] = value;
        s.rtc_latched[register] = value;
        // Between whole seconds, `rtc` is when this second began, or while the clock
        // is stopped how much of it has passed.
        if register == 0 {
            s.rtc = if before { 0 } else { s.now };
        }
        if before != stopped(s) {
            s.rtc = s.now.saturating_sub(s.rtc);
        }
    }
}

/// The bits each clock register has: seconds, minutes, hours, days, and the ninth bit
/// of the days with two flags.
const CLOCK_BITS: [u8; 5] = [0x3F, 0x3F, 0x1F, 0xFF, 0xC1];
const CLOCK_STOPPED: u8 = 0x40;

/// Count a clock register up and return how often it starts again with a carry. A
/// value that is too large for a clock counts on until its bits are used up, and
/// starts again without one.
fn count_on(register: &mut u8, mut steps: u64, normal: u64, bits: u32) -> u64 {
    let mut value = *register as u64;
    if value >= normal {
        let left = (1u64 << bits).saturating_sub(value);
        if steps < left {
            *register += steps as u8;
            return 0;
        }
        (value, steps) = (0, steps - left);
    }
    let total = value + steps;
    *register = (total % normal) as u8;
    total / normal
}
