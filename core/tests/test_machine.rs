//! Checks that need nothing but the bundled game and tiny made-up programs.

use std::sync::Arc;

use rewind_gb::{FRAME, Machine, Model, WIDTH, button};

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
    assert!(Machine::new(colour_only.clone().into()).is_ok());
    let error = Machine::new_as(colour_only.into(), Model::Original).err();
    assert!(error.expect("an error").contains("Color"));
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
        let model = [Model::Original, Model::Color][round / 4 % 2];
        rom[0x143] = 0x80;
        let mut machine = Machine::new_as(rom.into(), model).expect("a supported cartridge");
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

// --- Game Boy Color ---

/// A game made for the Color. The program goes to 0x150, `later` to 0x1000.
fn boot_color(program: &[u8], later: &[u8]) -> Box<Machine> {
    boot_both(program, later).1
}

/// The same game on an original Game Boy and on a Color.
fn boot_both(program: &[u8], later: &[u8]) -> (Box<Machine>, Box<Machine>) {
    let mut rom = cartridge(0x00, 0, program);
    rom[0x143] = 0x80;
    rom[0x1000..0x1000 + later.len()].copy_from_slice(later);
    let on = |model| Machine::new_as(rom.clone().into(), model).expect("a supported cartridge");
    (on(Model::Original), on(Model::Color))
}

const LOOP: [u8; 2] = [0x18, 0xFE];

#[test]
fn color_memory_banks_are_separate_and_saved() {
    let (mut original, mut machine) = boot_both(&LOOP, &[]);
    machine.run_frame();
    // One byte in each bank: the bank register, its values and an address.
    for (register, banks, address) in [(0xFF4F, 0..2, 0x8123), (0xFF70, 1..8, 0xD123)] {
        for bank in banks.clone() {
            machine.poke(register, bank);
            machine.poke(address, 0x50 + bank);
        }
        let saved = machine.save();
        machine.poke(address, 0);
        machine.load(&saved).expect("our own state");
        for bank in banks.rev() {
            machine.poke(register, bank);
            assert_eq!(machine.peek(address), 0x50 + bank, "{register:04X}");
        }
    }
    // Bank 0 means bank 1, and the memory below never changes.
    machine.poke(0xC123, 0x77);
    machine.poke(0xFF70, 0);
    assert_eq!((machine.peek(0xD123), machine.peek(0xC123)), (0x51, 0x77));

    assert!(original.load(&machine.save()).is_err());
    assert!(machine.load(&original.save()).is_err());
    assert_eq!(machine.state_len(), original.state_len() + 0x8080);
}

#[test]
fn double_speed_doubles_the_work_but_not_the_frames() {
    // [prepare the switch; stop]; loop: inc hl; jr loop
    let count = [0x23, 0x18, 0xFD];
    let switch = [0x3E, 0x01, 0xE0, 0x4D, 0x10, 0x00];
    let run = |program: &[u8]| {
        let mut machine = boot_color(program, &[]);
        (0..10).for_each(|_| machine.run_frame());
        let hl = |machine: &Machine| {
            let registers = machine.registers();
            u16::from_be_bytes([registers[6], registers[7]])
        };
        let (start, before) = (machine.time(), hl(&machine));
        (0..2).for_each(|_| machine.run_frame());
        assert!((machine.time() - start).abs_diff(2 * FRAME) < 20);
        (hl(&machine).wrapping_sub(before), machine.peek(0xFF4D) >> 7)
    };
    let (slow, slow_bit) = run(&count);
    let (fast, fast_bit) = run(&[&switch[..], &count].concat());
    assert_eq!((slow_bit, fast_bit), (0, 1));
    assert!((slow as u64).abs_diff(2 * FRAME / 20) < 3, "{slow}");
    assert!(fast.abs_diff(2 * slow) < 3, "{slow} then {fast}");
}

/// Copy 0x1000.. to 0x8800.. with this value in FF55.
fn copy_program(length: u8) -> Vec<u8> {
    let mut program = Vec::new();
    for (port, value) in [
        (0x51, 0x10),
        (0x52, 0x00),
        (0x53, 0x08),
        (0x54, 0x00),
        (0x55, length),
    ] {
        program.extend([0x3E, value, 0xE0, port]);
    }
    program.extend(LOOP);
    program
}

#[test]
fn blocks_are_copied_at_once_or_one_per_line() {
    let data: Vec<u8> = (1..=0x40).collect();
    let copied = |machine: &Machine| -> usize {
        let at = |offset| machine.peek(0x8800 + offset as u16);
        (0..0x50).take_while(|&offset| at(offset) != 0).count()
    };
    let mut machine = boot_color(&copy_program(0x03), &data);
    machine.run_frame();
    assert_eq!((copied(&machine), machine.peek(0xFF55)), (0x40, 0xFF));
    assert_eq!(machine.peek(0x883F), 0x40);

    // This one starts during vertical blank and so waits for the first line.
    let mut machine = boot_color(&copy_program(0x83), &data);
    let mut seen = Vec::new();
    for _ in 0..20_000 {
        machine.step();
        let now = (copied(&machine), machine.peek(0xFF55), machine.peek(0xFF44));
        if now.0 % 16 == 0
            && seen
                .last()
                .is_none_or(|last: &(usize, u8, u8)| last.0 != now.0)
        {
            seen.push(now);
        }
    }
    let expected = [(0x10, 2, 0), (0x20, 1, 1), (0x30, 0, 2), (0x40, 0xFF, 3)];
    assert_eq!(seen[1..], expected);
}

#[test]
fn color_pictures_use_attributes_and_palettes() {
    let mut machine = boot_color(&LOOP, &[]);
    machine.run_frame();
    // Tile 1 of the second bank: the left pixel has colour 1, the rest 0.
    machine.poke(0xFF4F, 1);
    machine.poke(0x8010, 0x80);
    // Map: the first two tiles are that one with palette 3, the second flipped.
    machine.poke(0x9800, 0x08 | 3);
    machine.poke(0x9801, 0x20 | 0x08 | 3);
    machine.poke(0xFF4F, 0);
    machine.poke(0x9800, 1);
    machine.poke(0x9801, 1);
    // Colours 0 and 1 of background palette 3.
    machine.poke(0xFF68, 0x80 | (3 * 8));
    for byte in [0x34, 0x12, 0x78, 0x56] {
        machine.poke(0xFF69, byte);
    }
    for exact in [false, true] {
        machine.exact = exact;
        machine.run_frame();
        machine.run_frame();
        let mut row = [0x1234; 16];
        (row[0], row[15]) = (0x5678, 0x5678);
        assert_eq!(machine.colours()[..16], row);
        assert_eq!(machine.colours()[16], 0x7FFF);
        assert_eq!(machine.colours()[WIDTH], 0x1234);
    }
}

#[test]
fn palettes_are_out_of_reach_while_a_line_is_drawn() {
    let mut machine = boot_color(&LOOP, &[]);
    machine.run_frame();
    machine.poke(0xFF69, 0x12);
    let mut seen = [0; 4];
    for _ in 0..10_000 {
        machine.step();
        let mode = machine.peek(0xFF41) & 3;
        seen[mode as usize] += 1;
        // The palettes come back a moment after the line ends, in mode 0.
        match mode {
            0 => {}
            3 => assert_eq!(machine.peek(0xFF69), 0xFF),
            _ => assert_eq!(machine.peek(0xFF69), 0x12),
        }
    }
    assert!(seen.iter().all(|&count| count > 100));
}

/// Which lines have sprites is remembered outside the state.
#[test]
fn a_loaded_state_brings_its_own_sprites() {
    let mut machine = boot(cartridge(0x00, 0, &LOOP));
    machine.poke(0xFF40, 0x93);
    machine.poke(0x8010, 0xFF);
    (0..2).for_each(|_| machine.run_frame());
    let empty = machine.save();
    let empty_picture = *machine.screen();
    for (offset, value) in [50, 40, 1, 0].into_iter().enumerate() {
        machine.poke(0xFE00 + offset as u16, value);
    }
    let sprite = machine.save();
    machine.run_frame();
    let picture = *machine.screen();
    assert!(picture != empty_picture);
    for (state, expected) in [(&empty, &empty_picture), (&sprite, &picture)] {
        machine.load(state).expect("our own state");
        machine.run_frame();
        assert!(machine.screen() == expected);
        // The lines have to be looked at again after a write like this.
        machine.poke(0xFE9F, 0);
        machine.run_frame();
    }
}

#[test]
fn an_older_game_on_a_color_runs_in_colour() {
    let mut machine = Machine::new_as(libbet(), Model::Color).expect("Libbet runs");
    play(&mut machine, 700);
    let colours: std::collections::BTreeSet<_> = machine.colours().iter().collect();
    assert!(colours.len() > 2);
}
