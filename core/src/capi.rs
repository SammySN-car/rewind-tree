//! The C interface, used from Python through `ctypes`. All unsafe code is here.
//!
//! Rules for callers: a handle comes from `rgb_new`, is used by one thread at a
//! time, and is not used after `rgb_free`. Every pointer must cover the length
//! passed beside it.

use std::ffi::c_char;
use std::{ptr, slice};

use crate::Machine;
use crate::state::State;

/// Magic number, ROM checksum and RAM size: equal for states that fit together.
const HEADER: usize = 16;

/// Start a game from a copy of `rom`. On failure this returns null and writes a
/// message of at most `error_len` bytes, including its final zero, to `error`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_new(
    rom: *const u8,
    rom_len: usize,
    error: *mut c_char,
    error_len: usize,
) -> *mut Machine {
    // SAFETY: the caller passes a readable buffer of this length.
    let rom = unsafe { slice::from_raw_parts(rom, rom_len) };
    match Machine::new(rom.into()) {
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
        // SAFETY: the pointer came from `Box::into_raw` in `rgb_new`.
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
/// length or belongs to another game or version of this library.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_load(machine: *mut Machine, saved: *const u8, len: usize) -> bool {
    // SAFETY: a valid handle, used by this thread only.
    let machine = unsafe { &mut *machine };
    if len != machine.state_len() {
        return false;
    }
    let state: *mut State = &mut machine.state;
    let state: *mut u8 = state.cast();
    // SAFETY: `len` bytes are readable at `saved`, and `state_len` never exceeds
    // the size of `State`. `State` is `repr(C)` without padding (checked when
    // compiling) and made of integers only, so any bytes are a valid value.
    unsafe {
        if slice::from_raw_parts(saved, HEADER) != slice::from_raw_parts(state, HEADER) {
            return false;
        }
        ptr::copy_nonoverlapping(saved, state, len);
    }
    true
}

/// Copy memory as the game's program sees it, wrapping at 0xFFFF.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_read(machine: *const Machine, address: u16, out: *mut u8, len: usize) {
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

/// 144 rows of 160 bytes, 0 (lightest) to 3 (darkest), until `rgb_free`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rgb_screen(machine: *const Machine) -> *const u8 {
    // SAFETY: a valid handle.
    unsafe { &*machine }.screen().as_ptr()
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
