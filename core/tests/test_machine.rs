//! Checks that need nothing but the bundled game and tiny made-up programs.

use std::sync::Arc;

use rewind_gb::{FRAME, Machine, button};

fn libbet() -> Arc<[u8]> {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../roms/libbet/libbet.gb");
    std::fs::read(path).expect("the bundled game").into()
}

/// A 32 KiB cartridge of the given type whose program starts at 0x150.
fn cartridge(kind: u8, ram_size: u8, program: &[u8]) -> Vec<u8> {
    let mut rom = vec![0; 0x8000];
    rom[0x100..0x104].copy_from_slice(&[0x00, 0xC3, 0x50, 0x01]);
    rom[0x147] = kind;
    rom[0x149] = ram_size;
    rom[0x150..0x150 + program.len()].copy_from_slice(program);
    rom
}

fn boot(rom: Vec<u8>) -> Box<Machine> {
    Machine::new(rom.into()).expect("a supported cartridge")
}

/// A repeatable stream of button presses.
fn inputs() -> impl Iterator<Item = u8> {
    let choices = [
        button::RIGHT,
        button::LEFT,
        button::UP,
        button::DOWN,
        button::A,
        button::START,
        0,
    ];
    let mut seed = 1u32;
    std::iter::from_fn(move || {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        Some(choices[(seed >> 16) as usize % choices.len()])
    })
}

fn play(machine: &mut Machine, frames: usize) {
    let presses = inputs().flat_map(|buttons| [buttons; 5]);
    for buttons in presses.take(frames) {
        machine.set_buttons(buttons);
        machine.run_frame();
    }
}

#[test]
fn a_restored_state_replays_to_the_same_state() {
    let mut machine = Machine::new(libbet()).expect("Libbet runs");
    play(&mut machine, 700);
    // Also stop in the middle of a frame, where more of the machine is busy.
    for extra_steps in [0, 1, 997, 5_003] {
        for _ in 0..extra_steps {
            machine.step();
        }
        let saved = machine.save();
        play(&mut machine, 300);
        let first = machine.save();
        assert!(saved != first);
        machine.load(&saved).expect("our own state");
        assert!(machine.save() == saved);
        play(&mut machine, 300);
        assert!(machine.save() == first);
    }
}

#[test]
fn drawing_does_not_change_the_game() {
    let run = |draw| {
        let mut machine = Machine::new(libbet()).expect("Libbet runs");
        machine.draw = draw;
        play(&mut machine, 1_000);
        machine
    };
    let (drawn, hidden) = (run(true), run(false));
    assert!(drawn.save() == hidden.save());
    assert!(drawn.screen().iter().any(|&shade| shade != 0));
    assert!(hidden.screen().iter().all(|&shade| shade == 0));
}

#[test]
fn a_state_from_another_game_is_refused() {
    let mut libbet = Machine::new(libbet()).expect("Libbet runs");
    let other = boot(cartridge(0x00, 0, &[0x18, 0xFE]));
    let before = libbet.save();
    assert!(libbet.load(&other.save()).is_err());
    assert!(libbet.save() == before);
}

#[test]
fn frames_have_the_right_length_with_the_screen_on_or_off() {
    let screen_off = [0xAF, 0xE0, 0x40, 0x18, 0xFE]; // xor a; ldh [LCDC],a; loop
    let screen_on = [0x00, 0x00, 0x00, 0x18, 0xFE];
    for program in [screen_off, screen_on] {
        let mut machine = boot(cartridge(0x00, 0, &program));
        machine.run_frame();
        let start = machine.time();
        for _ in 0..100 {
            machine.run_frame();
        }
        let error = (machine.time() - start).abs_diff(100 * FRAME);
        assert!(error < 20, "100 frames were {error} ticks off");
    }
}

#[test]
fn a_crashed_or_stopped_program_still_ends_its_frames() {
    let locked = [0xD3];
    let halted_for_good = [0xF3, 0xAF, 0xE0, 0xFF, 0x76]; // di; IE = 0; halt
    let stopped = [0x10, 0x00, 0x18, 0xFE];
    for program in [&locked[..], &halted_for_good, &stopped] {
        let mut machine = boot(cartridge(0x00, 0, program));
        let start = machine.time();
        for _ in 0..10 {
            machine.run_frame();
        }
        assert!((machine.time() - start).abs_diff(10 * FRAME) < FRAME);
    }
}

#[test]
fn cartridge_ram_is_saved_and_needs_unlocking() {
    let mut machine = boot(cartridge(0x1B, 2, &[0x18, 0xFE]));
    assert_eq!(machine.peek(0xA000), 0xFF);
    machine.poke(0x0000, 0x0A);
    machine.poke(0xA123, 0x5A);
    let saved = machine.save();
    machine.poke(0xA123, 0);
    machine.load(&saved).expect("our own state");
    assert_eq!(machine.peek(0xA123), 0x5A);
    let without_ram = boot(cartridge(0x19, 0, &[0x18, 0xFE]));
    assert_eq!(machine.state_len(), without_ram.state_len() + 0x2000);
}

#[test]
fn unsupported_cartridges_are_named() {
    let error = |rom: Vec<u8>| Machine::new(rom.into()).err().expect("an error");
    assert!(error(vec![0; 10]).contains("size"));
    assert!(error(cartridge(0xFC, 0, &[])).contains("0xfc"));
    let mut colour_only = cartridge(0x00, 0, &[]);
    colour_only[0x143] = 0xC0;
    assert!(error(colour_only).contains("Color"));
}

/// Random bytes reach odd register writes no real game makes. Overflow checks
/// are on in tests, so this also looks for arithmetic slips.
#[test]
fn random_programs_neither_crash_the_core_nor_break_replays() {
    let mut seed = 7u32;
    let mut random = move || {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        (seed >> 24) as u8
    };
    for round in 0..rounds() {
        let kind = [0x00, 0x03, 0x10, 0x1B][round % 4];
        let mut rom = cartridge(kind, 3, &[]);
        rom[0x150..].fill_with(&mut random);
        // Undefined opcodes would end most programs at once.
        for byte in &mut rom[0x150..] {
            if matches!(
                byte,
                0xD3 | 0xDB | 0xDD | 0xE3 | 0xE4 | 0xEB..=0xED | 0xF4 | 0xFC | 0xFD
            ) {
                *byte = 0xE0;
            }
        }
        let mut machine = boot(rom);
        play(&mut machine, 20);
        let saved = machine.save();
        play(&mut machine, 20);
        let first = machine.save();
        machine.load(&saved).expect("our own state");
        play(&mut machine, 20);
        assert!(machine.save() == first, "round {round}");
    }
}

fn rounds() -> usize {
    let wanted = std::env::var("REWIND_GB_FUZZ_ROUNDS").ok();
    wanted.and_then(|text| text.parse().ok()).unwrap_or(200)
}

#[test]
fn a_line_compare_of_255_never_interrupts() {
    // LYC = 255; STAT = LYC interrupt; IE = STAT; IF = 0; ei; loop
    let program = [
        0x3E, 0xFF, 0xE0, 0x45, 0x3E, 0x40, 0xE0, 0x41, 0x3E, 0x02, 0xE0, 0xFF, 0xAF, 0xE0, 0x0F,
        0xFB, 0x18, 0xFE,
    ];
    let mut machine = boot(cartridge(0x00, 0, &program));
    assert!(!machine.run_to(0x48, 10));
}
