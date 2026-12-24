//! The C interface, used from Python through `ctypes`. All unsafe code is here.
//!
//! Rules for callers: a handle comes from `rgb_new` or `rgb_new_on`, is used by one thread at a
//! time, and is not used after `rgb_free`. Every pointer must cover the length
//! passed beside it.

use std::ffi::c_char;
use std::{ptr, slice};

use crate::state::{Core, State};
use crate::{Machine, Model};

/// Start a game from a copy of `rom` on an original Game Boy, or on a Color if it
/// needs one. On failure this returns null and writes a message of at most
/// `error_len` bytes, including its final zero, to `error`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_new(
    rom: *const u8,
    rom_len: usize,
    error: *mut c_char,
    error_len: usize,
) -> *mut Machine {
    // SAFETY: the caller passes a readable buffer of this length.
    let rom = unsafe { rom_bytes(rom, rom_len) };
    // SAFETY: the caller passes a writable buffer of this length.
    unsafe { hand_over(Machine::new(rom.into()), error, error_len) }
}

/// The same on a machine of the caller's choice.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_new_on(
    rom: *const u8,
    rom_len: usize,
    color: bool,
    error: *mut c_char,
    error_len: usize,
) -> *mut Machine {
    let model = if color { Model::Color } else { Model::Original };
    // SAFETY: the caller passes a readable buffer of this length.
    let rom = unsafe { rom_bytes(rom, rom_len) };
    // SAFETY: the caller passes a writable buffer of this length.
    unsafe { hand_over(Machine::new_as(rom.into(), model), error, error_len) }
}

/// A null pointer counts as an empty ROM, which is then refused with a message.
unsafe fn rom_bytes<'a>(rom: *const u8, len: usize) -> &'a [u8] {
    if rom.is_null() {
        return &[];
    }
    // SAFETY: the caller passes a readable buffer of this length.
    unsafe { slice::from_raw_parts(rom, len) }
}

unsafe fn hand_over(
    result: Result<Box<Machine>, String>,
    error: *mut c_char,
    error_len: usize,
) -> *mut Machine {
    match result {
        Ok(machine) => Box::into_raw(machine),
        Err(message) => {
            if error_len > 0 {
                let len = message.len().min(error_len - 1);
                // SAFETY: `len + 1` bytes fit in the caller's buffer.
                unsafe {
                    ptr::copy_nonoverlapping(message.as_ptr(), error.cast(), len);
                    *error.add(len) = 0;
                }
            }
            ptr::null_mut()
        }
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_free(machine: *mut Machine) {
    if !machine.is_null() {
        // SAFETY: the pointer came from `Box::into_raw` in `hand_over`.
        drop(unsafe { Box::from_raw(machine) });
    }
}

/// Hold `buttons` and run `frames` frames. With `draw`, the last one is drawn.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_run(machine: *mut Machine, frames: u32, buttons: u8, draw: bool) {
    // SAFETY: a valid handle, used by this thread only.
    let machine = unsafe { &mut *machine };
    machine.set_buttons(buttons);
    for left in (0..frames).rev() {
        machine.draw = draw && left == 0;
        machine.run_frame();
    }
}

/// Run until `pc` is the next instruction. Returns whether that happened within
/// `frames` frames.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_run_to(machine: *mut Machine, pc: u16, frames: u32) -> bool {
    // SAFETY: a valid handle, used by this thread only.
    let machine = unsafe { &mut *machine };
    machine.draw = false;
    machine.run_to(pc, frames)
}

/// Where the state lives. It stays there until `rgb_free`, so copying
/// `rgb_state_len` bytes from this address at any time saves the game.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_state(machine: *const Machine) -> *const u8 {
    // SAFETY: a valid handle. No reference is made, only an address.
    unsafe { (&raw const (*machine).state).cast() }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_state_len(machine: *const Machine) -> usize {
    // SAFETY: a valid handle.
    unsafe { &*machine }.state_len()
}

/// Return to a saved state. Returns false, changing nothing, if it has the wrong
/// length, is damaged, or belongs to another game, model or version of this library.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_load(machine: *mut Machine, saved: *const u8, len: usize) -> bool {
    // SAFETY: a valid handle, used by this thread only.
    let machine = unsafe { &mut *machine };
    if len != machine.state_len() {
        return false;
    }
    let core: *const Core = saved.cast();
    // SAFETY: a state of this length begins with a `Core`, which is `repr(C)`
    // without padding (checked when compiling) and made of integers only, so any
    // bytes are a valid value. Buffers are nearly always aligned well enough to
    // look at it in place, which saves a copy.
    let accepted = unsafe {
        if core.is_aligned() {
            machine.accepts(&*core)
        } else {
            machine.accepts(&core.read_unaligned())
        }
    };
    if accepted.is_err() {
        return false;
    }
    machine.play();
    machine.sprite_lines = None;
    let state: *mut State = &mut machine.state;
    // SAFETY: `len` bytes are readable at `saved`, and `state_len` never exceeds
    // the size of `State`, for which any bytes are valid as well.
    unsafe { ptr::copy_nonoverlapping(saved, state.cast(), len) };
    machine.tell_speaker();
    true
}

/// Copy memory as the game's program sees it, wrapping at 0xFFFF.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_read(machine: *const Machine, address: u16, out: *mut u8, len: usize) {
    if len == 0 {
        return; // A slice may not be made of a null pointer, not even an empty one.
    }
    // SAFETY: a valid handle and a writable buffer of this length.
    let (machine, out) = unsafe { (&*machine, slice::from_raw_parts_mut(out, len)) };
    for (offset, byte) in out.iter_mut().enumerate() {
        *byte = machine.peek(address.wrapping_add(offset as u16));
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_peek(machine: *const Machine, address: u16) -> u8 {
    // SAFETY: a valid handle.
    unsafe { &*machine }.peek(address)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_poke(machine: *mut Machine, address: u16, value: u8) {
    // SAFETY: a valid handle, used by this thread only.
    unsafe { &mut *machine }.poke(address, value);
}

/// 144 rows of 160 bytes, 0 (lightest) to 3 (darkest), until `rgb_free`. A Game Boy
/// Color does not draw these, see `rgb_colors`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_screen(machine: *const Machine) -> *const u8 {
    // SAFETY: a valid handle.
    unsafe { &*machine }.screen().as_ptr()
}

/// 144 rows of 160 colours of 15 bits, red lowest, until `rgb_free`. Null on an
/// original Game Boy.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_colors(machine: *const Machine) -> *const u16 {
    // SAFETY: a valid handle.
    let colours = unsafe { &*machine }.colours();
    if colours.is_empty() {
        ptr::null()
    } else {
        colours.as_ptr()
    }
}

/// Make sound from now on, with `rate` samples per second (1000 to 192000) for each
/// side, or none with a rate of 0. Sound never changes how the game behaves and is not
/// part of a state.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_set_sound(machine: *mut Machine, rate: u32) {
    // SAFETY: a valid handle, used by this thread only.
    unsafe { &mut *machine }.set_sound(rate);
}

/// Move the samples made since the last call to `out`: 16-bit numbers, left and right
/// in turn. If `len` of them are too few this copies nothing and keeps them. Returns
/// how many there are. At most a minute is kept, and what follows is lost.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_samples(machine: *mut Machine, out: *mut i16, len: usize) -> usize {
    // SAFETY: a valid handle, used by this thread only.
    let machine = unsafe { &mut *machine };
    let samples = machine.samples();
    let count = samples.len();
    if count > 0 && count <= len {
        // SAFETY: at most `len` samples are written to the caller's buffer.
        unsafe { ptr::copy_nonoverlapping(samples.as_ptr(), out, count) };
        machine.clear_samples();
    }
    count
}

/// Copy up to `len` bytes the game sent through the link port, and return how
/// many it has sent in all.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_serial(machine: *const Machine, out: *mut u8, len: usize) -> usize {
    // SAFETY: a valid handle.
    let sent = &unsafe { &*machine }.serial;
    // SAFETY: at most `len` bytes are written to the caller's buffer.
    unsafe { ptr::copy_nonoverlapping(sent.as_ptr(), out, sent.len().min(len)) };
    sent.len()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What identifies the version and the game. Damage there is always refused.
    const HEADER: usize = 16;

    /// Everything the game does here is write to random addresses.
    fn busy_rom(seed: u32) -> Vec<u8> {
        let mut rom: Vec<u8> = (0..0x8000u32)
            .map(|at| (seed ^ at).wrapping_mul(0x9E37_79B9).rotate_left(11) as u8)
            .map(|byte| if byte >= 0xD3 { 0xE0 } else { byte })
            .collect();
        rom[0x100..0x104].copy_from_slice(&[0x00, 0xC3, 0x50, 0x01]);
        rom[0x143] = 0x80;
        rom[0x147] = 0x10;
        rom[0x149] = 2;
        rom
    }

    fn state(machine: *mut Machine) -> Vec<u8> {
        // SAFETY: a valid handle, whose state is this long.
        unsafe { slice::from_raw_parts(rgb_state(machine), rgb_state_len(machine)).to_vec() }
    }

    #[test]
    fn null_pointers_without_a_length_are_fine() {
        // SAFETY: nothing is read or written through these null pointers.
        unsafe {
            for len in [0, 0x8000] {
                assert!(rgb_new(ptr::null(), len, ptr::null_mut(), 0).is_null());
                assert!(rgb_new_on(ptr::null(), len, true, ptr::null_mut(), 0).is_null());
            }
            let rom = busy_rom(1);
            let machine = rgb_new(rom.as_ptr(), rom.len(), ptr::null_mut(), 0);
            rgb_read(machine, 0, ptr::null_mut(), 0);
            assert!(!rgb_load(machine, ptr::null(), 0));
            assert_eq!(rgb_serial(machine, ptr::null_mut(), 0), 0);
            assert_eq!(rgb_samples(machine, ptr::null_mut(), 0), 0);
            rgb_free(machine);
            rgb_free(ptr::null_mut());
        }
    }

    /// A damaged state is refused or runs somehow, but never crashes or hangs.
    #[test]
    fn damaged_states_are_harmless() {
        let mut random = 1u64;
        let mut next = move |below: usize| {
            random ^= random << 13;
            random ^= random >> 7;
            random ^= random << 17;
            (random >> 24) as usize % below
        };
        let (mut refused, mut ran) = (0, 0);
        let rounds = std::env::var("REWIND_GB_FUZZ_ROUNDS").ok();
        let rounds = rounds.and_then(|text| text.parse().ok()).unwrap_or(3000);
        for round in 0..rounds {
            let rom = busy_rom(round / 50);
            // SAFETY: the buffers have the lengths passed beside them, and the
            // handle is used only here.
            unsafe {
                let color = round % 2 == 1;
                let machine = rgb_new_on(rom.as_ptr(), rom.len(), color, ptr::null_mut(), 0);
                assert!(!machine.is_null());
                rgb_run(machine, round % 7, 0, true);
                let mut bad = state(machine);
                // Most of a state is memory, where any byte is as good as another.
                for _ in 0..1 + next(4) {
                    let at = HEADER + next(440);
                    bad[at] = [0xFF, next(256) as u8, bad[at] ^ 1 << next(8)][next(3)];
                }
                let before = state(machine);
                if rgb_load(machine, bad.as_ptr(), bad.len()) {
                    assert!(state(machine) == bad);
                    rgb_run(machine, 3, 0, true);
                    ran += 1;
                } else {
                    assert!(state(machine) == before);
                    refused += 1;
                }
                rgb_free(machine);
            }
        }
        assert!(refused > 300 && ran > 300, "{refused} refused, {ran} ran");
    }

    #[test]
    fn a_loaded_state_brings_its_own_sprites() {
        let mut rom = busy_rom(1);
        rom[0x100..0x102].copy_from_slice(&[0x18, 0xFE]);
        // SAFETY: as above.
        unsafe {
            let machine = rgb_new(rom.as_ptr(), rom.len(), ptr::null_mut(), 0);
            let start = state(machine);
            rgb_poke(machine, 0xFF40, 0x93);
            rgb_poke(machine, 0xFE00, 50);
            rgb_poke(machine, 0xFE01, 40);
            let sprite = state(machine);
            // Remember lines without sprites, then load a state that has one.
            assert!(rgb_load(machine, start.as_ptr(), start.len()));
            rgb_run(machine, 2, 0, false);
            assert!(rgb_load(machine, sprite.as_ptr(), sprite.len()));
            assert!((*machine).sprite_lines.is_none());
            rgb_free(machine);
        }
    }

    #[test]
    fn a_state_need_not_be_aligned() {
        let rom = busy_rom(1);
        // SAFETY: as above.
        unsafe {
            let machine = rgb_new(rom.as_ptr(), rom.len(), ptr::null_mut(), 0);
            let mut shifted = vec![0];
            shifted.extend(state(machine));
            let good = &shifted[1..];
            rgb_run(machine, 1, 0, false);
            assert!(rgb_load(machine, good.as_ptr(), good.len()));
            assert!(state(machine) == good);
            assert!(!rgb_load(machine, good.as_ptr(), good.len() - 1));
            rgb_free(machine);
        }
    }
}
