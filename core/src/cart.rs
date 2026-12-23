//! Cartridges: plain ROM, MBC1, MBC3 with its clock, and MBC5.

use std::sync::Arc;

use crate::state::{MAX_CART_RAM, State};
use crate::{FRAME, Machine};

const SECOND: u64 = 4_194_304;
const DAY: u64 = 86_400;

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
    pub ram_len: usize,
    /// A checksum of the ROM, so states cannot be mixed up between games.
    pub id: u32,
}

impl Cart {
    pub fn new(rom: Arc<[u8]>) -> Result<Self, String> {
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
        if rom[0x143] == 0xC0 {
            return Err("this game needs a Game Boy Color".into());
        }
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
            ram_len,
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

impl State {
    /// The state the boot ROM leaves behind on an original Game Boy, as listed in
    /// Pan Docs. RAM is random on real hardware and zero here.
    pub fn power_on(cart: &Cart) -> Self {
        use crate::state::{Core, MAGIC, NEVER};
        // Any start works for a clock that is this far past a divider reset.
        let now = FRAME;
        let mut sound = [0; 0x30];
        sound[..0x17].copy_from_slice(&[
            0x80, 0xBF, 0xF3, 0xFF, 0xBF, 0, 0x3F, 0, 0xFF, 0xBF, 0x7F, 0xFF, 0x9F, 0xFF, 0xBF, 0,
            0xFF, 0, 0, 0xBF, 0x77, 0xF3, 0xF1,
        ]);
        let checksum_flags = if cart.rom[0x14D] == 0 { 0x80 } else { 0xB0 };
        let core = Core {
            magic: MAGIC,
            rom_id: cart.id,
            cart_ram_len: cart.ram_len as u32,
            reserved: 0,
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
            // The boot chime has set channel 1 off without a length limit.
            sound_end: [NEVER, 0, 0, 0],
            rtc: now,
            rom_base: [0, 0x4000],
            ram_base: 0,
            sp: 0xFFFE,
            pc: 0x0100,
            rom_bank: 1,
            hblank_dot: 0,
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
            drawn: 0,
            frame_done: 0,
            mbc_low: if cart.mapper == Mapper::None { 0 } else { 1 },
            mbc_high: 0,
            mbc_mode: 0,
            ram_enabled: (cart.mapper == Mapper::None) as u8,
            rtc_select: 0,
            rtc_halted: 0,
            rtc_carry: 0,
            rtc_latch_armed: 0,
            rtc_latched: [0; 5],
            sound_on: 1,
            sound,
            hram: [0; 0x7F],
            oam: [0; 0xA0],
            spare: [0; 6],
            wram: [0; 0x2000],
            vram: [0; 0x2000],
        };
        State {
            core,
            cart_ram: [0; MAX_CART_RAM],
        }
    }
}

impl Machine {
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
            self.state.cart_ram[self.cart_ram_index(address)]
        }
    }

    pub(crate) fn write_cart_ram(&mut self, address: u16, value: u8) {
        if self.state.core.ram_enabled == 0 {
        } else if self.state.core.rtc_select != 0 {
            self.write_clock(value);
        } else if self.cart.ram_len != 0 {
            self.state.cart_ram[self.cart_ram_index(address)] = value;
        }
    }

    fn cart_ram_index(&self, address: u16) -> usize {
        (self.state.core.ram_base as usize | address as usize & 0x1FFF) & (self.cart.ram_len - 1)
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

    fn clock_ticks(&self) -> u64 {
        let s = &self.state.core;
        if s.rtc_halted != 0 {
            s.rtc
        } else {
            s.now.wrapping_sub(s.rtc)
        }
    }

    fn latch_clock(&mut self) {
        let seconds = self.clock_ticks() / SECOND;
        let days = seconds / DAY;
        let s = &mut self.state.core;
        if days > 511 {
            s.rtc_carry = 1;
        }
        s.rtc_latched = [
            (seconds % 60) as u8,
            (seconds / 60 % 60) as u8,
            (seconds / 3600 % 24) as u8,
            days as u8,
            (days >> 8 & 1) as u8 | s.rtc_halted << 6 | s.rtc_carry << 7,
        ];
    }

    fn write_clock(&mut self, value: u8) {
        let ticks = self.clock_ticks();
        let (seconds, mut part) = (ticks / SECOND, ticks % SECOND);
        let mut fields = [
            seconds % 60,
            seconds / 60 % 60,
            seconds / 3600 % 24,
            (seconds / DAY) & 511,
        ];
        let s = &mut self.state.core;
        let value64 = value as u64;
        match s.rtc_select {
            5 => {
                fields[0] = value64 % 60;
                part = 0;
            }
            6 => fields[1] = value64 % 60,
            7 => fields[2] = value64 % 24,
            8 => fields[3] = fields[3] & 0x100 | value64,
            _ => {
                fields[3] = fields[3] & 0xFF | (value64 & 1) << 8;
                s.rtc_halted = value >> 6 & 1;
                s.rtc_carry = value >> 7;
            }
        }
        let seconds = fields[0] + 60 * fields[1] + 3600 * fields[2] + DAY * fields[3];
        let ticks = seconds * SECOND + part;
        s.rtc = if s.rtc_halted != 0 {
            ticks
        } else {
            s.now.wrapping_sub(ticks)
        };
        s.rtc_latched[s.rtc_select as usize % 5] = value;
    }
}
