//! Everything that can change while a game runs, as plain integers.
//!
//! `State` holds no pointers, no `bool`s, no enums and no padding, so saving is
//! one copy and any bytes of the right length are a valid value of the type.

/// The largest cartridge RAM a supported mapper can address.
pub const MAX_CART_RAM: usize = 0x20000;
/// First field of every state; change the last digit when the layout changes.
pub const MAGIC: u32 = u32::from_le_bytes(*b"RGB1");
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
    /// The machine without its cartridge RAM. Times are in clock ticks
    /// (4,194,304 per second) since power-on.
    pub struct Core {
        // Checked on load, so a state cannot be put into the wrong game.
        magic: u32,
        rom_id: u32,
        cart_ram_len: u32,
        reserved: u32,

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
        /// When each sound channel's length counter runs out.
        sound_end: [u64; 4],
        /// When the cartridge clock read zero, or its value while stopped.
        rtc: u64,

        /// ROM offsets of the banks at 0x0000 and 0x4000.
        rom_base: [u32; 2],
        ram_base: u32,

        sp: u16,
        pc: u16,
        rom_bank: u16,
        /// First dot of HBlank on the current line.
        hblank_dot: u16,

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
        /// Pixels of this line already drawn.
        drawn: u8,
        frame_done: u8,

        mbc_low: u8,
        mbc_high: u8,
        mbc_mode: u8,
        ram_enabled: u8,
        rtc_select: u8,
        rtc_halted: u8,
        rtc_carry: u8,
        rtc_latch_armed: u8,
        rtc_latched: [u8; 5],

        sound_on: u8,
        /// FF10..FF3F as last written.
        sound: [u8; 0x30],

        hram: [u8; 0x7F],
        oam: [u8; 0xA0],
        /// Fills the struct to a multiple of eight bytes.
        spare: [u8; 6],
        wram: [u8; 0x2000],
        vram: [u8; 0x2000],
    }
}

/// The core followed directly by cartridge RAM. A saved state is the first
/// `size_of::<Core>() + cart_ram_len` bytes, so games pay only for RAM they have.
#[repr(C)]
#[derive(Clone)]
pub struct State {
    pub core: Core,
    pub cart_ram: [u8; MAX_CART_RAM],
}
const _: () = assert!(size_of::<State>() == size_of::<Core>() + MAX_CART_RAM);
