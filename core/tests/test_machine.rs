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

/// A sleeping processor jumps over whole lines, but only if nothing is drawn. Random
/// screen, timer and interrupt settings must lead to the same state either way.
#[test]
fn sleeping_past_whole_lines_changes_nothing() {
    // ld hl,C000; loop: ei; halt; nop; jr loop
    let sleep = [0x21, 0x00, 0xC0, 0xFB, 0x76, 0x00, 0x18, 0xFB];
    // Write LY, DIV, IF and TIMA to work RAM at every interrupt.
    let mut log = Vec::new();
    for port in [0x44, 0x04, 0x0F, 0x05] {
        log.extend([0xF0, port, 0x22]); // ldh a,[port]; ld [hl+],a
    }
    // ld a,h; and 1F; or C0; ld h,a; reti
    log.extend([0x7C, 0xE6, 0x1F, 0xF6, 0xC0, 0x67, 0xD9]);
    let mut rom = cartridge(0x00, 0, &sleep);
    rom[0x143] = 0x80;
    rom[0x200..0x200 + log.len()].copy_from_slice(&log);
    for vector in (0x40..=0x60).step_by(8) {
        rom[vector..vector + 3].copy_from_slice(&[0xC3, 0x00, 0x02]);
    }
    let rom: Arc<[u8]> = rom.into();

    let mut seed = 3u32;
    let mut random = move |below: u32| {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        ((seed >> 16) % below) as u8
    };
    let mut wake_ups = 0;
    for round in 0..300 {
        let model = [Model::Original, Model::Color][round % 2];
        let mut hidden = Machine::new_as(rom.clone(), model).expect("a supported cartridge");
        let mut drawn = hidden.clone();
        hidden.draw = false;
        for frame in 0..12 {
            let line = random(160);
            let writes = [
                (0xFF40, 0x80 | random(128)),
                (0xFF41, [0x00, 0x40, 0x40, 0x48, 0x78][random(5) as usize]),
                (0xFF43, random(256)),
                (0xFF45, [line, line, 0xFF][random(3) as usize]),
                (0xFF46, 0xC0),
                (0xFF4A, random(160)),
                (0xFF4B, [7, random(180), 166][random(3) as usize]),
                (0xFF06, random(256)),
                (0xFF07, [0, 4, 5, 6, 7][random(5) as usize]),
                (0xFF02, [0x00, 0x81][random(2) as usize]),
                (0xFFFF, 1 | [0, 0, 2, 4, 6, 8][random(6) as usize]),
            ];
            for (address, value) in writes {
                if random(3) == 0 {
                    hidden.poke(address, value);
                    drawn.poke(address, value);
                }
            }
            hidden.run_frame();
            drawn.run_frame();
            assert!(
                hidden.save() == drawn.save(),
                "round {round}, frame {frame}"
            );
        }
        wake_ups += hidden.peek(0xC00F) as usize;
    }
    assert!(wake_ups > 0);
}

#[test]
fn the_first_picture_after_switching_the_screen_on_is_blank() {
    for model in [Model::Original, Model::Color] {
        let rom = cartridge(0x00, 0, &LOOP);
        let mut machine = Machine::new_as(rom.into(), model).expect("a supported cartridge");
        machine.poke(0x8000, 0xFF);
        let blank = |machine: &Machine| {
            let colours = machine.colours().iter().all(|&colour| colour == 0x7FFF);
            colours && machine.screen().iter().all(|&shade| shade == 0)
        };
        machine.run_frame();
        machine.run_frame();
        assert!(!blank(&machine));
        machine.poke(0xFF40, 0x11);
        machine.run_frame();
        assert!(blank(&machine));
        machine.poke(0xFF40, 0x91);
        machine.run_frame();
        assert!(blank(&machine));
        machine.run_frame();
        assert!(!blank(&machine));
    }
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
            if is_undefined(*byte) {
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

fn is_undefined(opcode: u8) -> bool {
    matches!(
        opcode,
        0xD3 | 0xDB | 0xDD | 0xE3 | 0xE4 | 0xEB..=0xED | 0xF4 | 0xFC | 0xFD
    )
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

// --- The cartridge clock ---

const SECOND: u64 = 4_194_304;

fn run_for(machine: &mut Machine, ticks: u64) {
    let end = machine.time() + ticks;
    while machine.time() < end {
        machine.step();
    }
}

/// Latch the clock and read seconds, minutes, hours, days and flags.
fn read_clock(machine: &mut Machine) -> [u8; 5] {
    machine.poke(0x6000, 0);
    machine.poke(0x6000, 1);
    [8, 9, 10, 11, 12].map(|register| {
        machine.poke(0x4000, register);
        machine.peek(0xA000)
    })
}

fn set_clock(machine: &mut Machine, values: [u8; 5]) {
    for (register, value) in (8..).zip(values) {
        machine.poke(0x4000, register);
        machine.poke(0xA000, value);
    }
}

#[test]
fn the_clock_counts_carries_and_wraps() {
    let cases = [
        // One second later. Values too large for a clock wrap without a carry.
        ([10, 20, 5, 7, 0], [11, 20, 5, 7, 0]),
        ([59, 20, 5, 7, 0], [0, 21, 5, 7, 0]),
        ([59, 59, 23, 7, 0], [0, 0, 0, 8, 0]),
        ([59, 59, 23, 255, 0], [0, 0, 0, 0, 1]),
        ([59, 59, 23, 255, 1], [0, 0, 0, 0, 0x80]),
        ([60, 20, 5, 7, 0], [61, 20, 5, 7, 0]),
        ([63, 20, 5, 7, 0], [0, 20, 5, 7, 0]),
        ([59, 63, 5, 7, 0], [0, 0, 5, 7, 0]),
        ([59, 59, 31, 7, 0], [0, 0, 0, 7, 0]),
        // The registers keep only the bits they have.
        ([0xFF, 0xFF, 0xFF, 0xFF, 0x3F], [0, 63, 31, 255, 1]),
        // Stopped, and with a carry from before.
        ([10, 20, 5, 7, 0x40], [10, 20, 5, 7, 0x40]),
        ([10, 20, 5, 7, 0x80], [11, 20, 5, 7, 0x80]),
    ];
    for (before, after) in cases {
        let mut machine = boot(cartridge(0x10, 3, &LOOP));
        machine.poke(0x0000, 0x0A);
        set_clock(&mut machine, before);
        run_for(&mut machine, SECOND - 100);
        let early = read_clock(&mut machine);
        assert_eq!(early[0], before[0] & 0x3F, "{before:?} counts too soon");
        run_for(&mut machine, 200);
        assert_eq!(read_clock(&mut machine), after, "{before:?}");
    }
}

/// Counting many seconds at once must be the same as one after another.
#[test]
fn the_clock_can_be_read_after_a_long_time() {
    let starts = [[62, 61, 30, 5, 0], [0, 0, 0, 0, 0], [59, 63, 23, 255, 1]];
    for start in starts {
        let mut often = boot(cartridge(0x10, 3, &[0x76, 0x18, 0xFD]));
        often.draw = false;
        often.poke(0x0000, 0x0A);
        set_clock(&mut often, start);
        let mut once = often.clone();
        for _ in 0..200 {
            run_for(&mut often, SECOND / 2 + 12_345);
            read_clock(&mut often);
        }
        let time = often.time() - once.time();
        run_for(&mut once, time);
        assert_eq!(read_clock(&mut once), read_clock(&mut often), "{start:?}");
    }
}

#[test]
fn a_stopped_clock_keeps_its_part_of_a_second() {
    let mut machine = boot(cartridge(0x10, 3, &LOOP));
    machine.poke(0x0000, 0x0A);
    set_clock(&mut machine, [0; 5]);
    run_for(&mut machine, SECOND * 3 / 4);
    let flags = |machine: &mut Machine, value| {
        machine.poke(0x4000, 12);
        machine.poke(0xA000, value);
    };
    flags(&mut machine, 0x40);
    run_for(&mut machine, 5 * SECOND);
    assert_eq!(read_clock(&mut machine)[0], 0);
    flags(&mut machine, 0);
    run_for(&mut machine, SECOND / 8);
    assert_eq!(read_clock(&mut machine)[0], 0);
    run_for(&mut machine, SECOND / 4);
    assert_eq!(read_clock(&mut machine)[0], 1);
}

// --- Processor and serial port ---

#[test]
fn halt_reads_the_next_byte_twice_if_an_interrupt_waits() {
    // xor a; ldh [IF],a; inc a; ldh [IE],a; [ldh [IF],a]; ld b,0; di; halt; inc b; loop
    let run = |waiting: bool| {
        let mut program = vec![0xAF, 0xE0, 0x0F, 0x3C, 0xE0, 0xFF];
        program.extend(if waiting { [0xE0, 0x0F] } else { [0x00, 0x00] });
        program.extend([0x06, 0x00, 0xF3, 0x76, 0x04]);
        program.extend(LOOP);
        let mut machine = boot(cartridge(0x00, 0, &program));
        machine.run_frame();
        machine.run_frame();
        machine.registers()[2]
    };
    assert_eq!((run(false), run(true)), (1, 2));
}

/// Eight bits take 4096 ticks, or 128 with the Color's fast clock, and half of that
/// at double speed.
#[test]
fn serial_transfers_take_the_right_time_at_both_speeds() {
    let switch = [0x3E, 0x01, 0xE0, 0x4D, 0x10, 0x00];
    for (fast_cpu, program) in [(false, vec![]), (true, switch.to_vec())] {
        for (control, ticks) in [(0x81, 4096), (0x83, 128)] {
            let mut machine = boot_color(&[&program[..], &LOOP].concat(), &[]);
            (0..5).for_each(|_| machine.run_frame());
            assert_eq!(machine.peek(0xFF4D) >> 7, fast_cpu as u8);
            // The first bit is cut short unless the divider has just been reset.
            machine.poke(0xFF04, 0);
            machine.poke(0xFF02, control);
            let start = machine.time();
            while machine.peek(0xFF02) & 0x80 != 0 {
                machine.step();
            }
            let expected = ticks >> fast_cpu as u32;
            let error = (machine.time() - start).abs_diff(expected);
            assert!(error <= 12, "{control:02X}, {fast_cpu}: {error} ticks off");
        }
    }
}

// --- Sound ---

/// A machine whose sound registers are all at rest.
fn quiet(model: Model) -> Box<Machine> {
    let rom = cartridge(0x00, 0, &LOOP);
    let mut machine = Machine::new_as(rom.into(), model).expect("a supported cartridge");
    machine.poke(0xFF26, 0x00);
    machine.poke(0xFF26, 0x80);
    machine.poke(0xFF24, 0x77);
    machine.poke(0xFF25, 0xFF);
    machine
}

/// Volume 15 without an envelope, then a pitch and the start bit.
fn start_square(machine: &mut Machine, pitch: u16) {
    let [low, high] = pitch.to_le_bytes();
    for (port, value) in [(0x11, 0x80), (0x12, 0xF0), (0x13, low), (0x14, 0x80 | high)] {
        machine.poke(0xFF00 | port, value);
    }
}

#[test]
fn sound_channels_stop_when_their_length_is_over() {
    for model in [Model::Original, Model::Color] {
        // The first register of each channel, a length of 10 and the longest one.
        for (channel, first, short, longest) in [
            (0, 0xFF10, 64 - 10, 64),
            (1, 0xFF15, 64 - 10, 64),
            (2, 0xFF1A, 256 - 10, 256),
            (3, 0xFF1F, 64 - 10, 64),
        ] {
            for (value, length) in [(short as u8, 10), (0, longest)] {
                let mut machine = quiet(model);
                let playing = |machine: &Machine| machine.peek(0xFF26) >> channel & 1 != 0;
                machine.poke(first, 0x80);
                machine.poke(first + 1, value);
                machine.poke(first + 2, 0xF0);
                machine.poke(first + 4, 0xC0);
                let start = machine.time();
                assert!(playing(&machine));
                while playing(&machine) {
                    machine.step();
                }
                // The counter goes down 256 times a second, at fixed moments.
                let steps = (machine.time() - start) as f64 / 16_384.0;
                let error = length as f64 - steps;
                assert!((-0.01..=1.01).contains(&error), "{channel}: {steps}");
                // Without the length bit it never ends.
                machine.poke(first + 4, 0x80);
                (0..80).for_each(|_| machine.run_frame());
                assert!(playing(&machine), "{channel}");
            }
        }
    }
}

#[test]
fn listening_does_not_change_the_game() {
    for model in [Model::Original, Model::Color] {
        let run = |rate| {
            let mut machine = Machine::new_as(libbet(), model).expect("Libbet runs");
            machine.set_sound(rate);
            play(&mut machine, 1_000);
            machine
        };
        let (mut heard, mut silent) = (run(48_000), run(0));
        assert!(heard.save() == silent.save());
        assert!(silent.samples().is_empty());
        let seconds = 1_000.0 * FRAME as f64 / SECOND as f64;
        let expected = 2 * (48_000.0 * seconds) as usize;
        assert!(heard.samples().len().abs_diff(expected) < 2_000);
        assert!(heard.samples().iter().any(|&sample| sample.abs() > 500));
    }
}

/// Random writes to the sound registers, resets of the divider and jumps between
/// saved states: with and without a listener the state must stay the same.
#[test]
fn random_sounds_leave_the_same_state_with_and_without_a_listener() {
    let mut seed = 5u32;
    let mut random = move |below: u32| {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        (seed >> 12) % below
    };
    for round in 0..60 {
        let mut silent = quiet([Model::Original, Model::Color][round % 2]);
        let mut heard = silent.clone();
        heard.set_sound([8_000, 44_100, 48_000][round % 3]);
        let mut saved = silent.save();
        for step in 0..400 {
            let port = [0xFF04, 0xFF10 + random(0x30) as u16][(random(20) != 0) as usize];
            // Switching the power off all the time would leave little to test.
            let on = if port == 0xFF26 { 0x80 } else { 0 };
            let value = random(256) as u8 | on;
            let ticks = random(40_000) as u64;
            for machine in [&mut silent, &mut heard] {
                machine.poke(port, value);
                run_for(machine, ticks);
            }
            assert!(silent.save() == heard.save(), "round {round}, step {step}");
            for port in [0xFF26, 0xFF30, 0xFF76, 0xFF77] {
                assert_eq!(silent.peek(port), heard.peek(port));
            }
            match random(30) {
                0 => saved = silent.save(),
                1 => {
                    silent.load(&saved).expect("our own state");
                    heard.load(&saved).expect("our own state");
                }
                _ => {}
            }
        }
    }
}

#[test]
fn a_square_wave_has_its_pitch_level_and_sides() {
    let mut machine = quiet(Model::Original);
    // 131072 / (2048 - 1748) is 437 Hz.
    start_square(&mut machine, 1748);
    machine.poke(0xFF25, 0x10); // Channel 1, on the left only.
    machine.set_sound(48_000);
    run_for(&mut machine, SECOND);
    let samples = machine.samples().to_vec();
    assert!(samples.len().abs_diff(96_000) < 10);
    let [left, right] = [0, 1].map(|side| -> Vec<i16> {
        let one_side = samples.iter().skip(side).step_by(2);
        one_side.copied().collect()
    });
    assert!(right.iter().all(|&sample| sample == 0));
    let rises = left.windows(2).filter(|pair| pair[0] < 0 && pair[1] >= 0);
    assert!(rises.count().abs_diff(437) <= 1);
    // One of four channels swings over an eighth of the range, 8192. The capacitor
    // takes a fifth of a level away during each half of the wave, which makes the
    // steps between the halves 2 / (1 + 0.82) times as large and so 9009.
    let late = &left[24_000..];
    let swing = *late.iter().max().unwrap() as i32 - *late.iter().min().unwrap() as i32;
    assert!((8_950..9_075).contains(&swing), "{swing}");

    machine.clear_samples();
    assert!(machine.samples().is_empty());
    machine.poke(0xFF26, 0);
    run_for(&mut machine, SECOND);
    machine.clear_samples();
    run_for(&mut machine, SECOND / 10);
    assert!(machine.samples().iter().all(|&sample| sample.abs() < 2));
    machine.set_sound(0);
    run_for(&mut machine, SECOND / 10);
    assert!(machine.samples().is_empty());
}

#[test]
fn unfetched_samples_and_long_silence_have_limits() {
    let mut machine = boot(cartridge(0x00, 0, &[0x76, 0x18, 0xFD]));
    machine.draw = false;
    machine.set_sound(1_000);
    // The state has to stay valid although the game never touches the sound unit.
    for _ in 0..150 * 60 {
        machine.run_frame();
    }
    assert_eq!(machine.samples().len(), 2 * 60 * 1_000);
    let saved = machine.save();
    machine.load(&saved).expect("our own state");
}

#[test]
fn volumes_fade_at_their_own_pace() {
    // A step comes every `pace` 64ths of a second, up or down.
    for (control, start, end, pace) in [(0xF2, 15, 0, 2), (0x09, 0, 15, 1), (0x80, 8, 8, 1)] {
        let mut machine = quiet(Model::Color);
        start_square(&mut machine, 1948);
        machine.poke(0xFF12, control);
        machine.poke(0xFF14, 0x87);
        let mut loudest = Vec::new();
        for _ in 0..40 {
            let until = machine.time() + SECOND / 64;
            let mut level = 0;
            while machine.time() < until {
                machine.step();
                level = level.max(machine.peek(0xFF76) & 15);
            }
            loudest.push(level);
        }
        assert!(
            loudest[0].abs_diff(start) <= 1,
            "{control:02X}: {loudest:?}"
        );
        assert_eq!(loudest[39], end, "{control:02X}: {loudest:?}");
        let changes = loudest.iter().filter(|&&level| level != end).count() as i32;
        let expected = pace * end.abs_diff(start) as i32;
        assert!(
            (changes - expected).abs() <= 1,
            "{control:02X}: {loudest:?}"
        );
    }
}

/// Lengths step with the divider. If its bit is set when the power comes on, the first
/// step does nothing.
#[test]
fn the_divider_decides_when_lengths_step() {
    for (wait, end) in [(1_000, 24_576), (5_000, 16_384)] {
        let mut machine = quiet(Model::Original);
        machine.poke(0xFF26, 0);
        machine.poke(0xFF04, 0);
        let start = machine.time();
        run_for(&mut machine, wait);
        machine.poke(0xFF26, 0x80);
        for (port, value) in [(0xFF16, 64 - 2), (0xFF17, 0xF0), (0xFF19, 0xC0)] {
            machine.poke(port, value);
        }
        while machine.peek(0xFF26) & 2 != 0 {
            machine.step();
        }
        let error = (machine.time() - start).abs_diff(end);
        assert!(error <= 12, "{wait}: {error} ticks off");
    }
}

/// The core jumps over many steps of the noise at once. Here they are taken singly.
#[test]
fn noise_follows_its_shift_register() {
    const PERIOD: u64 = 256;
    for short in [false, true] {
        let mut machine = quiet(Model::Color);
        machine.poke(0xFF21, 0xF0);
        machine.poke(0xFF22, 0x50 | (short as u8) << 3);
        machine.poke(0xFF23, 0x80);
        let mut register = 0x7FFFu16;
        let start = machine.time() + PERIOD / 2;
        let mut steps = 0;
        let mut highs = 0;
        for read in 0..2_000 {
            let more = read * 7 % if read % 100 == 0 { 40_000 } else { 23 };
            for _ in 0..more {
                let new = (register ^ register >> 1) & 1;
                register = register >> 1 | new << 14;
                if short {
                    register = register & !0x40 | new << 6;
                }
            }
            steps += more;
            let wait = (start + steps * PERIOD).saturating_sub(machine.time());
            run_for(&mut machine, wait);
            let high = register & 1 == 0;
            let level = machine.peek(0xFF77) >> 4;
            assert_eq!(level, 15 * high as u8, "{short}, step {steps}");
            highs += high as u32;
        }
        assert!((800..1_200).contains(&highs), "{highs}");
    }
}

// --- The game must not notice how it is run ---

/// A stopped processor wakes one event after a button goes down, so with a button held
/// it must not jump over events.
#[test]
fn waking_from_stop_does_not_depend_on_drawing() {
    // stop; ldh a,[LY]; ld [C000],a; loop
    let program = [0x10, 0x00, 0xF0, 0x44, 0xEA, 0x00, 0xC0, 0x18, 0xFE];
    let (original, color) = boot_both(&program, &[]);
    for mut machine in [original, color] {
        (0..3).for_each(|_| machine.run_frame());
        machine.set_buttons(button::A);
        let run = |draw: [bool; 4]| {
            let mut machine = machine.clone();
            for draw in draw {
                machine.draw = draw;
                machine.run_frame();
            }
            (machine.peek(0xC000), machine.save())
        };
        let (line, state) = run([false; 4]);
        assert_eq!(line, 145);
        for draw in [[true; 4], [false, false, false, true]] {
            assert!(run(draw) == (line, state.clone()));
        }
    }
}

/// Programs that sleep, stop, change speed and write to hardware registers at random
/// must reach the same states whether all, some or no frames are drawn, with and without
/// sound, and when a fresh machine takes over from a saved state.
#[test]
fn random_programs_do_not_notice_how_they_are_run() {
    let mut seed = 11u32;
    let mut random = move |below: u32| {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        ((seed >> 12) % below) as u8
    };
    let (mut stops, mut sleeps) = (0, 0);
    let rounds = rounds() / 2;
    for round in 0..rounds {
        let mut program = Vec::new();
        while program.len() < 120 {
            match random(16) {
                0 => program.extend([0x10, 0x00]),                          // stop
                1 => program.extend([0xFB, 0x76, 0x00]),                    // ei; halt; nop
                2 => program.extend([0x76, 0x00]),                          // halt; nop
                3 => program.extend([0x3E, 0x01, 0xE0, 0x4D, 0x10, 0x00]),  // other speed
                4 => program.extend([0xF0, 0x44, 0xEA, random(256), 0xC0]), // keep LY
                5 => program.extend([0x3E, random(32), 0xE0, 0xFF]),        // interrupts
                6 => program.extend([0x3E, 0x81 | random(128), 0xE0, 0x40]), // screen
                7 => program.extend([0x3E, random(8) << 3, 0xE0, 0x41]),    // STAT
                8 => program.extend([0x3E, random(154), 0xE0, 0x45]),       // LYC
                9 => program.extend([0x3E, 4 | random(4), 0xE0, 0x07]),     // timer
                10 => program.extend([random(256), random(256)]),
                // Any register, also of the sound unit and the Color.
                _ => program.extend([0x3E, random(256), 0xE0, random(0x78)]),
            }
        }
        for byte in &mut program {
            if is_undefined(*byte) {
                *byte = 0;
            }
        }
        program.extend([0xC3, 0x50, 0x01]); // jp 0150
        let mut rom = cartridge(0x1B, 3, &program);
        // Interrupts return, as falling into the start again would grow the stack.
        for vector in (0x40..=0x60).step_by(8) {
            rom[vector] = 0xD9;
        }
        rom[0x143] = 0x80;
        let rom: Arc<[u8]> = rom.into();
        let model = [Model::Original, Model::Color][round % 2];
        let start = || Machine::new_as(rom.clone(), model).expect("a supported cartridge");
        let mut plain = start();
        let mut others = [(); 5].map(|_| start());
        others[1].exact = true;
        others[3].set_sound(8_000);

        for part in 0..8 {
            let frames = 1 + random(4);
            let buttons = [0, 1 << random(8)][random(2) as usize];
            let picked = random(16);
            let before = plain.time();
            let run = |machine: &mut Machine, drawn: u8| {
                machine.set_buttons(buttons);
                for frame in 0..frames {
                    machine.draw = drawn >> frame & 1 != 0;
                    machine.run_frame();
                }
                machine.save()
            };
            let last = 1 << (frames - 1);
            let expected = run(&mut plain, 0);
            assert!(plain.time() > before);
            for (way, drawn) in [15, picked, last, picked, last].into_iter().enumerate() {
                let machine = &mut others[way];
                let state = run(machine, drawn);
                // The exact way to draw can leave a half drawn line in the state.
                let same = if machine.exact {
                    let memory = |machine: &Machine| -> Vec<u8> {
                        (0xC000..0xE000).map(|at| machine.peek(at)).collect()
                    };
                    machine.time() == plain.time() && memory(machine) == memory(&plain)
                } else {
                    state == expected
                };
                assert!(same, "round {round}, part {part}, way {way}: another state");
                if way == 4 {
                    *machine = start();
                    machine.load(&state).expect("our own state");
                }
            }
        }
        stops += program.windows(2).any(|pair| pair == [0x10, 0x00]) as usize;
        sleeps += program.contains(&0x76) as usize;
    }
    assert!(stops * 2 > rounds && sleeps * 2 > rounds);
}

/// The capacitors hold a steady level back, so a jump from one end to the other starts
/// at the middle and goes twice as far as the level itself. That must still fit.
#[test]
fn the_loudest_sound_is_not_cut_off() {
    for model in [Model::Original, Model::Color] {
        let mut machine = quiet(model);
        machine.poke(0xFF04, 0);
        (0xFF30..0xFF40).for_each(|port| machine.poke(port, 0xFF));
        // Full volume and slow waves, so all four are high when their lengths are over.
        for (port, value) in [
            (0x11, 0xC0 | (64 - 2)),
            (0x12, 0xF0),
            (0x16, 0xC0 | (64 - 2)),
            (0x17, 0xF0),
            (0x1A, 0x80),
            (0x1B, 254),
            (0x1C, 0x20),
            (0x20, 64 - 2),
            (0x21, 0xF0),
            (0x22, 0x70),
            (0x14, 0xC0),
            (0x19, 0xC0),
            (0x1E, 0xC0),
            (0x23, 0xC0),
        ] {
            machine.poke(0xFF00 | port, value);
        }
        machine.set_sound(192_000);
        run_for(&mut machine, 24_000);
        assert_eq!(machine.peek(0xFF26) & 15, 15);
        run_for(&mut machine, 1_000);
        assert_eq!(machine.peek(0xFF26) & 15, 0);
        let loudest = machine.samples().iter().map(|sample| sample.unsigned_abs());
        let loudest = loudest.max().unwrap();
        // A steady level alone takes half of the range.
        assert!((20_000..32_767).contains(&loudest), "{model:?}: {loudest}");
    }
}
