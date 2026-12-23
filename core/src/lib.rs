//! A headless Game Boy (DMG) core built for programs that rewind a lot.
//!
//! All mutable state lives in one flat struct (`State`), so saving and loading
//! are a single memory copy of about 17 KiB plus the cartridge's own RAM. The
//! ROM is shared, and the picture and serial output are kept outside the state.
//!
//! The CPU advances the rest of the machine one machine cycle at a time, at the
//! moment of each memory access. Other parts are not ticked: each knows when it
//! next has something to do, and the machine keeps the earliest such time.
//! That also makes HALT cheap, as time can jump straight to the next event.
//!
//! No boot ROM is used. Machines start in the documented state it leaves behind,
//! with all RAM zero, so the same inputs always give the same run.
//!
//! Known limits: no sound output, no Game Boy Color, and a renderer that is not
//! exact when a game changes video registers in the middle of a line.

#![deny(unsafe_code)]

mod bus;
#[allow(unsafe_code)]
mod capi;
mod cart;
mod cpu;
mod ppu;
mod state;

use std::sync::Arc;

use cart::Cart;
pub use ppu::{HEIGHT, WIDTH};
pub use state::{Core, State};

/// Clock ticks in one frame, 59.73 of which make a second.
pub const FRAME: u64 = 70_224;

/// Bits for `set_buttons`, matching the order of the joypad register.
pub mod button {
    pub const RIGHT: u8 = 0x01;
    pub const LEFT: u8 = 0x02;
    pub const UP: u8 = 0x04;
    pub const DOWN: u8 = 0x08;
    pub const A: u8 = 0x10;
    pub const B: u8 = 0x20;
    pub const SELECT: u8 = 0x40;
    pub const START: u8 = 0x80;
}

/// A saved state for Rust callers. The C interface uses the same bytes in place.
#[derive(Clone, PartialEq, Eq)]
pub struct Snapshot {
    core: Box<Core>,
    cart_ram: Box<[u8]>,
}

/// One running game.
#[derive(Clone)]
pub struct Machine {
    pub(crate) state: State,
    cart: Cart,
    screen: Box<[u8; WIDTH * HEIGHT]>,
    /// Draw while running. This never changes how the game behaves.
    pub draw: bool,
    /// The first 64 KiB the game sent through the link port. Not part of a state.
    pub serial: Vec<u8>,
    /// Set whenever the game executes `LD B,B`.
    pub breakpoint: bool,
}

impl Machine {
    /// Insert a cartridge and power on. Clone the `Arc` to share one ROM.
    pub fn new(rom: Arc<[u8]>) -> Result<Box<Self>, String> {
        let cart = Cart::new(rom)?;
        let mut machine = Box::new(Machine {
            state: State::power_on(&cart),
            cart,
            screen: Box::new([0; WIDTH * HEIGHT]),
            draw: true,
            serial: Vec::new(),
            breakpoint: false,
        });
        machine.start_screen();
        Ok(machine)
    }

    /// Hold exactly these buttons until the next call.
    pub fn set_buttons(&mut self, held: u8) {
        let before = self.joypad_lines();
        self.state.core.buttons = held;
        self.joypad_interrupt(before);
    }

    /// Run to the start of the next vertical blank. If the screen is off there is
    /// none, and the frame ends after its usual length instead.
    pub fn run_frame(&mut self) {
        self.state.core.frame_done = 0;
        while self.state.core.frame_done == 0 {
            self.step();
        }
    }

    /// Run until the instruction at `pc` is next, for at most `frames` frame
    /// ends. Returns whether it was reached.
    pub fn run_to(&mut self, pc: u16, frames: u32) -> bool {
        for _ in 0..frames {
            self.state.core.frame_done = 0;
            while self.state.core.frame_done == 0 {
                if self.state.core.pc == pc {
                    return true;
                }
                self.step();
            }
        }
        self.state.core.pc == pc
    }

    pub fn save(&self) -> Snapshot {
        Snapshot {
            core: Box::new(self.state.core),
            cart_ram: self.state.cart_ram[..self.cart.ram_len].into(),
        }
    }

    /// Save into an existing snapshot of the same game without allocating.
    pub fn save_to(&self, snapshot: &mut Snapshot) {
        *snapshot.core = self.state.core;
        let ram = &self.state.cart_ram[..self.cart.ram_len];
        snapshot.cart_ram.copy_from_slice(ram);
    }

    /// Return to a saved moment. The picture is not part of a state: it is right
    /// again after the next full frame.
    pub fn load(&mut self, snapshot: &Snapshot) -> Result<(), &'static str> {
        self.accepts(&snapshot.core)?;
        self.state.core = *snapshot.core;
        self.state.cart_ram[..self.cart.ram_len].copy_from_slice(&snapshot.cart_ram);
        Ok(())
    }

    /// Whether a state belongs to this game and this version of the core.
    pub(crate) fn accepts(&self, core: &Core) -> Result<(), &'static str> {
        if core.magic != state::MAGIC {
            Err("this is not a state from this version of the core")
        } else if core.rom_id != self.cart.id || core.cart_ram_len as usize != self.cart.ram_len {
            Err("this state belongs to a different game")
        } else {
            Ok(())
        }
    }

    /// Bytes in one saved state.
    pub fn state_len(&self) -> usize {
        size_of::<Core>() + self.cart.ram_len
    }

    /// Rows of shades, 0 (lightest) to 3 (darkest), after the game's palettes.
    pub fn screen(&self) -> &[u8; WIDTH * HEIGHT] {
        &self.screen
    }

    /// Clock ticks since power-on.
    pub fn time(&self) -> u64 {
        self.state.core.now
    }

    pub fn pc(&self) -> u16 {
        self.state.core.pc
    }
}
