//! dingbat for the page, as plain WebAssembly: it imports nothing, so a game can do
//! nothing but calculate. One instance plays one game.
//!
//! JavaScript writes into a buffer that `room` or `rom_room` returns and reads from
//! the addresses that `out`, `picture` and `sound` return. An address is good until
//! the next call. The only thing here that Rust calls unsafe is the export of names.

use std::cell::RefCell;
use std::panic;

use dingbat_core::common::calendar::set_local_zone_offset_hook;
use dingbat_core::common::host::{SharedI64, set_unix_now_override};
use dingbat_core::common::input::Input;
use dingbat_core::common::serialize::{last_state_error, set_last_state_error};
use dingbat_core::common::web_audio::AUDIO_BUFFER;
use dingbat_core::gb::{self, Gb, MbcKind};
use dingbat_core::gba::{self, Gba};
use dingbat_core::nds::nds::{bgr555_to_rgba, new_nds};
use dingbat_core::nds::types::{Nds, NdsBoot, NdsButton};

enum Machine {
    Gb(Box<Gb>),
    Gba(Box<Gba>),
    Ds(Box<Nds>),
}

#[derive(Default)]
struct Page {
    machine: Option<Machine>,
    rom: Vec<u8>,
    room: Vec<u8>,
    out: Vec<u8>,
    picture: Vec<u32>,
    sound: Vec<i16>,
    colours: Vec<u32>,
}

thread_local! {
    static PAGE: RefCell<Page> = RefCell::new(Page::default());
    static ERROR: RefCell<String> = const { RefCell::new(String::new()) };
}
/// Seconds to add to the clock for the time at this place.
static ZONE: SharedI64 = SharedI64::new(0);

/// The buttons in the order of the bits of `held`. The first machines lack X and Y.
const BUTTONS: [(Option<Input>, NdsButton); 12] = [
    (Some(Input::A), NdsButton::nbA),
    (Some(Input::B), NdsButton::nbB),
    (None, NdsButton::nbX),
    (None, NdsButton::nbY),
    (Some(Input::L), NdsButton::nbL),
    (Some(Input::R), NdsButton::nbR),
    (Some(Input::START), NdsButton::nbStart),
    (Some(Input::SELECT), NdsButton::nbSelect),
    (Some(Input::UP), NdsButton::nbUp),
    (Some(Input::DOWN), NdsButton::nbDown),
    (Some(Input::LEFT), NdsButton::nbLeft),
    (Some(Input::RIGHT), NdsButton::nbRight),
];

fn set_clock(seconds: f64, zone: i32) {
    set_unix_now_override(Some(seconds as i64));
    ZONE.set(zone as i64);
}

/// Room for a game. It becomes the cartridge without being copied, as a DS game can
/// have 512 MB. The game before it is gone.
#[unsafe(no_mangle)]
pub extern "C" fn rom_room(len: usize) -> *mut u8 {
    PAGE.with_borrow_mut(|page| {
        page.machine = None;
        page.rom = vec![0; len];
        page.rom.as_mut_ptr()
    })
}

/// Room for a save file or a state.
#[unsafe(no_mangle)]
pub extern "C" fn room(len: usize) -> *mut u8 {
    PAGE.with_borrow_mut(|page| {
        page.room.resize(len, 0);
        page.room.as_mut_ptr()
    })
}

/// Switch on the game from `rom_room`, or the one that runs. System 1 is the Game
/// Boy, 2 the Advance and 3 the DS. The first `save` bytes of `room` are the save file.
#[unsafe(no_mangle)]
pub extern "C" fn start(system: u32, save: usize, clock: f64, zone: i32) -> bool {
    panic::set_hook(Box::new(|about| ERROR.set(about.to_string())));
    set_local_zone_offset_hook(Some(|_| ZONE.get()));
    set_clock(clock, zone);
    PAGE.with_borrow_mut(|page| {
        let mut rom = std::mem::take(&mut page.rom);
        match page.machine.take() {
            Some(Machine::Gb(gb)) => rom = gb.cartridge.rom,
            Some(Machine::Gba(gba)) => {
                rom = gba.cartridge.rom;
                rom.truncate(gba.cartridge.rom_size as usize);
            }
            Some(Machine::Ds(ds)) => rom = ds.cart.rom,
            None => {}
        }
        let save = &page.room[..save.min(page.room.len())];
        match switch_on(system, rom, save) {
            Ok(machine) => page.machine = Some(machine),
            Err(error) => ERROR.set(error.to_string()),
        }
        AUDIO_BUFFER.take();
        page.machine.is_some()
    })
}

fn switch_on(system: u32, rom: Vec<u8>, save: &[u8]) -> std::io::Result<Machine> {
    Ok(match system {
        1 => {
            let mut gb = gb::new_gb_from_bytes(rom, None, true, false, false, false)?;
            gb.post_init();
            insert_save(&mut gb.cartridge, save);
            Machine::Gb(gb)
        }
        2 => {
            let save = Some(save.to_vec());
            let mut gba = gba::new_gba_from_bytes(rom, None, save, false, true, false)?;
            gba.post_init()?;
            Machine::Gba(gba)
        }
        _ => {
            let none = Vec::new;
            let mut ds = new_nds(rom, none(), none(), none(), false, NdsBoot::Direct);
            if !save.is_empty() {
                ds.cart.backup.set_data(save.to_vec());
            }
            Machine::Ds(ds)
        }
    })
}

/// What dingbat does with a save file on a disk. After the memory comes the clock.
fn insert_save(cart: &mut gb::Mbc, save: &[u8]) {
    let len = save.len().min(cart.ram.len());
    cart.ram[..len].copy_from_slice(&save[..len]);
    match &cart.kind {
        MbcKind::Mbc3(chip) if chip.has_rtc => cart.rtc_load_footer(save),
        MbcKind::Huc3(_) => cart.huc3_load_footer(save),
        MbcKind::Tama5(_) => cart.tama5_load_footer(save),
        MbcKind::Mbc6(_) => cart.mbc6_load_footer(save),
        _ => {}
    }
}

fn take_save(cart: &gb::Mbc) -> Vec<u8> {
    if !cart.has_battery {
        return Vec::new();
    }
    let clock = match &cart.kind {
        MbcKind::Mbc3(chip) if chip.has_rtc => cart.rtc_footer(),
        MbcKind::Huc3(_) => cart.huc3_footer(),
        MbcKind::Tama5(_) => cart.tama5_footer(),
        MbcKind::Mbc6(_) => cart.mbc6_footer(),
        _ => Vec::new(),
    };
    [&cart.ram[..], &clock].concat()
}

/// Play one frame. `touch` is y * 256 + x on the lower screen of a DS, or negative.
/// `clock` is in seconds since 1970, and all that a game learns of the time outside.
#[unsafe(no_mangle)]
pub extern "C" fn run(held: u32, touch: i32, clock: f64, zone: i32, draw: bool) {
    set_clock(clock, zone);
    PAGE.with_borrow_mut(|page| {
        let Some(machine) = page.machine.as_mut() else { return };
        for (bit, (input, button)) in BUTTONS.into_iter().enumerate() {
            let down = held >> bit & 1 != 0;
            match (&mut *machine, input) {
                (Machine::Gb(gb), Some(input)) => gb.handle_input(input, down),
                (Machine::Gba(gba), Some(input)) => gba.handle_input(input, down),
                (Machine::Ds(ds), _) => ds.set_button(button, down),
                _ => {}
            }
        }
        page.sound.clear();
        let whole = |sound: f32| (sound * 32767.0) as i16;
        match machine {
            Machine::Gb(gb) => gb.step_frame(),
            Machine::Gba(gba) => gba.step_frame(),
            Machine::Ds(ds) => {
                let at = touch.max(0) as isize;
                ds.set_touch(at & 255, (at >> 8).min(191), touch >= 0);
                ds.run_frame();
                page.sound.extend(ds.spu.take_samples().into_iter().map(whole));
            }
        }
        page.sound.extend(AUDIO_BUFFER.take().into_iter().map(whole));
        if !draw {
            return;
        }
        if page.colours.is_empty() {
            page.colours = (0..0x8000).map(bgr555_to_rgba).collect();
        }
        let screens: [&[u16]; 2] = match machine {
            Machine::Gb(gb) => [&gb.ppu.framebuffer, &[]],
            Machine::Gba(gba) => [&gba.ppu.framebuffer, &[]],
            Machine::Ds(ds) => [&ds.gpu.top, &ds.gpu.bottom],
        };
        let dots = screens.into_iter().flatten();
        page.picture.clear();
        page.picture.extend(dots.map(|dot| page.colours[*dot as usize & 0x7FFF]));
    })
}

/// The picture of the last frame that was drawn: red, green, blue, 255. The two
/// screens of a DS are one above the other.
#[unsafe(no_mangle)]
pub extern "C" fn picture() -> *const u32 {
    PAGE.with_borrow(|page| page.picture.as_ptr())
}

/// The sound of the last frame, left and right in turn.
#[unsafe(no_mangle)]
pub extern "C" fn sound() -> *const i16 {
    PAGE.with_borrow(|page| page.sound.as_ptr())
}

/// How many numbers there are in `sound`.
#[unsafe(no_mangle)]
pub extern "C" fn sound_len() -> usize {
    PAGE.with_borrow(|page| page.sound.len())
}

fn put_out(make: impl FnOnce(&mut Machine) -> Vec<u8>) -> usize {
    PAGE.with_borrow_mut(|page| {
        page.out = page.machine.as_mut().map(make).unwrap_or_default();
        page.out.len()
    })
}

/// What `state`, `battery` and `error` have written. They return its length.
#[unsafe(no_mangle)]
pub extern "C" fn out() -> *const u8 {
    PAGE.with_borrow(|page| page.out.as_ptr())
}

/// The whole machine as it is now, without the game.
#[unsafe(no_mangle)]
pub extern "C" fn state() -> usize {
    put_out(|machine| match machine {
        Machine::Gb(gb) => gb.state_bytes(false),
        Machine::Gba(gba) => gba.state_bytes(false),
        Machine::Ds(ds) => ds.state_bytes(false),
    })
}

/// Go to the state in `room`. If this returns false, nothing has changed.
#[unsafe(no_mangle)]
pub extern "C" fn load() -> bool {
    set_last_state_error("");
    AUDIO_BUFFER.take();
    let done = PAGE.with_borrow_mut(|page| match page.machine.as_mut() {
        Some(Machine::Gb(gb)) => gb.load_state_bytes(&page.room),
        Some(Machine::Gba(gba)) => gba.load_state_bytes(&page.room),
        Some(Machine::Ds(ds)) => ds.load_state_bytes(&page.room),
        None => false,
    });
    if !done {
        ERROR.set(last_state_error());
    }
    done
}

/// The save memory, as other emulators keep it in a file. 0 if there is none.
#[unsafe(no_mangle)]
pub extern "C" fn battery() -> usize {
    put_out(|machine| match machine {
        Machine::Gb(gb) => take_save(&gb.cartridge),
        Machine::Gba(gba) => gba.battery_file_bytes(),
        Machine::Ds(ds) => ds.cart.backup.data.clone(),
    })
}

/// The registers of the chip that holds the save memory of a DS game: its last command,
/// address and status, as one number. They change while a game saves, also when it writes
/// what is there already. An infrared port on the same line does not change them. 0 for
/// the other machines.
#[unsafe(no_mangle)]
pub extern "C" fn chip() -> f64 {
    PAGE.with_borrow(|page| match &page.machine {
        Some(Machine::Ds(ds)) => {
            let chip = &ds.cart.backup;
            let what = u16::from_be_bytes([chip.status, chip.cmd]);
            ((what as u64) << 32 | chip.address as u64) as f64
        }
        _ => 0.0,
    })
}

/// Whether a DS game has switched the machine off.
#[unsafe(no_mangle)]
pub extern "C" fn off() -> bool {
    PAGE.with_borrow_mut(|page| match page.machine.as_mut() {
        Some(Machine::Ds(ds)) => ds.powered_off(),
        _ => false,
    })
}

/// Why something failed, also after the core has stopped for good.
#[unsafe(no_mangle)]
pub extern "C" fn error() -> *const u8 {
    ERROR.with_borrow(|text| text.as_ptr())
}

#[unsafe(no_mangle)]
pub extern "C" fn error_len() -> usize {
    ERROR.with_borrow(|text| text.len())
}
