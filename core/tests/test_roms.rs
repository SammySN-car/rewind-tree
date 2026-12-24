//! Public test ROMs. They are not in this repository. Unzip a release of
//! https://github.com/c-sp/game-boy-test-roms and point `REWIND_GB_TEST_ROMS` at
//! the folder that contains `blargg`; without it these tests say so and pass.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::thread;

use rewind_gb::{Machine, Model, button};

const FRAMES_PER_SECOND: u32 = 60;

fn folder() -> Option<PathBuf> {
    let folder = std::env::var_os("REWIND_GB_TEST_ROMS").map(PathBuf::from);
    if folder.is_none() {
        eprintln!("SKIPPED: set REWIND_GB_TEST_ROMS to run the public test ROMs");
    }
    folder
}

fn boot(path: &Path, model: Model) -> Result<Box<Machine>, String> {
    let rom = std::fs::read(path).map_err(|error| error.to_string())?;
    let mut machine = Machine::new_as(rom.into(), model)?;
    machine.draw = false;
    Ok(machine)
}

/// Blargg's programs report through the link port, or in cartridge RAM after a
/// signature.
fn blargg(path: &Path, model: Model, seconds: u32) -> Result<(), String> {
    let mut machine = boot(path, model)?;
    let mut text = String::new();
    for _ in 0..seconds * FRAMES_PER_SECOND {
        machine.run_frame();
        let signature = [0xA001, 0xA002, 0xA003].map(|address| machine.peek(address));
        let report = if signature == [0xDE, 0xB0, 0x61] {
            let bytes = (0xA004..0xB000).map(|address| machine.peek(address));
            bytes.take_while(|&byte| byte != 0).collect()
        } else {
            machine.serial.clone()
        };
        text = String::from_utf8_lossy(&report).into_owned();
        if text.contains("Passed") {
            return Ok(());
        } else if text.contains("Failed") {
            break;
        }
    }
    Err(format!("reported {text:?}"))
}

/// Mooneye's programs end with LD B,B and Fibonacci numbers in the registers.
fn mooneye(path: &Path, model: Model) -> Result<(), String> {
    let mut machine = boot(path, model)?;
    for _ in 0..120 * FRAMES_PER_SECOND {
        machine.run_frame();
        if machine.breakpoint {
            return match machine.registers()[2..] {
                [3, 5, 8, 13, 21, 34] => Ok(()),
                _ => Err("a check failed".into()),
            };
        }
    }
    Err("did not finish".into())
}

fn roms_below(folder: &Path, found: &mut Vec<PathBuf>) {
    for entry in std::fs::read_dir(folder).expect("the test ROM folder should be readable") {
        let path = entry.expect("the entry should be readable").path();
        if path.is_dir() {
            roms_below(&path, found);
        } else if path
            .extension()
            .is_some_and(|end| end == "gb" || end == "gbc")
        {
            found.push(path);
        }
    }
    found.sort();
}

/// Programs written for other models, which a real one of this model also fails.
fn for_other_models(name: &str, model: Model) -> bool {
    let ends: &[&str] = match model {
        Model::Original => &["-S.gb", "-sgb.gb", "-sgb2.gb", "-dmg0.gb", "-mgb.gb"],
        Model::Color => &[
            "-S.gb",
            "-GS.gb",
            "-A.gb",
            "-sgb.gb",
            "-sgb2.gb",
            "-dmg0.gb",
            "-mgb.gb",
            "-cgb0.gb",
            "-dmgABC.gb",
            "-dmgABCmgb.gb",
        ],
    };
    ends.iter().any(|end| name.ends_with(end))
}

#[test]
fn blargg_programs_pass() {
    let Some(folder) = folder() else { return };
    let mut failed = false;
    for (name, model, seconds) in [
        ("cpu_instrs/cpu_instrs.gb", Model::Original, 60),
        ("instr_timing/instr_timing.gb", Model::Original, 3),
        ("mem_timing/mem_timing.gb", Model::Original, 5),
        ("oam_bug/oam_bug.gb", Model::Original, 25),
        ("dmg_sound/dmg_sound.gb", Model::Original, 45),
        ("cgb_sound/cgb_sound.gb", Model::Color, 45),
    ] {
        let result = blargg(&folder.join("blargg").join(name), model, seconds);
        println!("{model:?} {name}: {result:?}");
        failed |= result.is_err();
    }
    assert!(!failed);
}

/// Run every program below some folders, and list those that fail.
fn failures(folder: &Path, below: &[&str], model: Model) -> BTreeSet<String> {
    let mut roms = Vec::new();
    for part in below {
        roms_below(&folder.join(part), &mut roms);
    }
    let name = |path: &Path| {
        let name = path.strip_prefix(folder).expect("found below the folder");
        name.to_string_lossy().replace('\\', "/")
    };
    roms.retain(|path| !for_other_models(&name(path), model) && !name(path).contains("/mbc2/"));

    let mut failed = BTreeSet::new();
    thread::scope(|scope| {
        let share = roms.len().div_ceil(3);
        let workers: Vec<_> = roms
            .chunks(share)
            .map(|part| scope.spawn(|| part.iter().map(|rom| (rom, mooneye(rom, model))).collect()))
            .collect();
        for worker in workers {
            let results: Vec<(&PathBuf, Result<(), String>)> = worker.join().expect("no panic");
            for (rom, result) in results {
                let verdict = result.as_ref().map_or_else(|why| why.as_str(), |()| "pass");
                println!("{model:?} {}: {verdict}", name(rom));
                if result.is_err() {
                    failed.insert(name(rom));
                }
            }
        }
    });
    failed
}

fn set(names: &[&str]) -> BTreeSet<String> {
    names.iter().map(|&name| name.into()).collect()
}

/// Exactly the listed programs may fail, so a fix or a break is both noticed.
#[test]
fn mooneye_programs_match_the_known_results() {
    let Some(folder) = folder() else { return };
    let below = [
        "mooneye-test-suite/acceptance",
        "mooneye-test-suite/emulator-only",
    ];
    let failed = failures(&folder, &below, Model::Original);
    assert_eq!(failed, set(KNOWN_FAILURES));
}

const KNOWN_FAILURES: &[&str] = &[];

/// The same on a Game Boy Color, with other programs that report the same way.
#[test]
fn color_programs_match_the_known_results() {
    let Some(folder) = folder() else { return };
    let below = [
        "mooneye-test-suite/acceptance",
        "mooneye-test-suite/emulator-only",
        "mooneye-test-suite/misc",
        "same-suite/dma",
        "same-suite/interrupt",
        "same-suite/ppu",
    ];
    let failed = failures(&folder, &below, Model::Color);
    assert_eq!(failed, set(KNOWN_COLOR_FAILURES));
}

const KNOWN_COLOR_FAILURES: &[&str] = &[];

/// The gambatte programs whose name ends in the number they should show. They are
/// run on an original Game Boy, and `gambatte_failures.txt` lists those that show
/// another one.
#[test]
fn gambatte_programs_match_the_known_results() {
    let Some(folder) = folder() else { return };
    let mut roms = Vec::new();
    roms_below(&folder.join("gambatte"), &mut roms);
    let expected = |path: &Path| -> Option<String> {
        let name = path.file_stem()?.to_string_lossy();
        let (_, rest) = name.split_once("dmg08")?;
        let digits = rest.strip_prefix("_cgb04c").unwrap_or(rest);
        let digits = digits.strip_prefix("_out")?.split('_').next()?;
        digits
            .chars()
            .all(|digit| digit.is_ascii_hexdigit())
            .then(|| digits.into())
    };
    let shown = |path: &Path, digits: usize| {
        let mut rom = std::fs::read(path).expect("a readable ROM");
        // Some ask for a Color but are meant for both.
        rom[0x143] &= 0x3F;
        let mut machine = Machine::new_as(rom.into(), Model::Original).expect("runs");
        machine.draw = false;
        (0..16).for_each(|_| machine.run_frame());
        let tiles = (0..digits).map(|column| machine.peek(0x9800 + column as u16));
        let digit = |tile: u8| char::from_digit(tile as u32, 16).unwrap_or('?');
        tiles.map(digit).collect::<String>().to_uppercase()
    };
    let mut failed = BTreeSet::new();
    let mut count = 0;
    for rom in &roms {
        let Some(expected) = expected(rom) else {
            continue;
        };
        count += 1;
        if shown(rom, expected.len()) != expected.to_uppercase() {
            let name = rom.strip_prefix(folder.join("gambatte")).expect("below it");
            failed.insert(name.to_string_lossy().replace('\\', "/"));
        }
    }
    println!("gambatte: {} of {count} show another number", failed.len());
    let known: BTreeSet<String> = include_str!("gambatte_failures.txt")
        .lines()
        .map(String::from)
        .collect();
    let (new, gone): (Vec<_>, Vec<_>) = failed
        .symmetric_difference(&known)
        .partition(|&name| failed.contains(name));
    assert!(
        new.is_empty() && gone.is_empty(),
        "fail now: {new:#?}, pass now: {gone:#?}"
    );
}

/// The clock programs. The checksums are those of the reference pictures, as shades.
#[test]
fn clock_programs_show_their_reference_pictures() {
    let Some(folder) = folder() else { return };
    for (name, moves_down, seconds, checksum) in [
        ("basic tests", 0, 13, 0x7B9A_A929),
        ("range tests", 1, 8, 0x0C15_5F38),
        ("sub-second writes", 2, 26, 0x4E80_C075),
    ] {
        let rom = folder.join("rtc3test/rtc3test.gb");
        let mut machine = boot(&rom, Model::Original).expect("rtc3test");
        machine.draw = true;
        let mut run = |frames, buttons| {
            machine.set_buttons(buttons);
            (0..frames).for_each(|_| machine.run_frame());
        };
        run(60, 0);
        for _ in 0..moves_down {
            run(4, button::DOWN);
            run(10, 0);
        }
        run(4, button::A);
        run((seconds + 1) * FRAMES_PER_SECOND, 0);
        let shown = fnv(machine.screen());
        assert_eq!(shown, checksum, "{name}: {shown:08x}");
    }
}

/// FNV-1a.
fn fnv(bytes: &[u8]) -> u32 {
    bytes.iter().fold(0x811C_9DC5, |hash, &byte| {
        (hash ^ byte as u32).wrapping_mul(0x0100_0193)
    })
}

/// Each line of `pictures.txt` holds a model, a program and a checksum (FNV-1a) of
/// the reference picture that comes with it, as shades or as 15-bit colours. For
/// the mealybug programs these are the `dmg_blob` and `cgb_c` pictures.
#[test]
fn pictures_match_the_known_results() {
    let Some(folder) = folder() else { return };
    let mut wrong = BTreeSet::new();
    let lines = include_str!("pictures.txt").lines();
    assert_eq!(lines.clone().count(), 56);
    for line in lines {
        let (name, checksum) = line.rsplit_once(' ').expect("a checksum");
        let (model, rom) = name.split_once(' ').expect("a model and a program");
        let model = match model {
            "original" => Model::Original,
            "color" => Model::Color,
            _ => panic!("no such model: {model}"),
        };
        let mut machine = boot(&folder.join(rom), model).expect(rom);
        machine.draw = true;
        for _ in 0..2 * FRAMES_PER_SECOND {
            machine.run_frame();
            // The mealybug programs end like this, others keep showing a picture.
            if machine.breakpoint && rom.contains("mealybug") {
                break;
            }
        }
        let pixels = match model {
            Model::Original => machine.screen().to_vec(),
            Model::Color => {
                let colours = machine.colours().iter();
                colours.flat_map(|colour| colour.to_le_bytes()).collect()
            }
        };
        let right = format!("{:08x}", fnv(&pixels)) == checksum;
        println!("{name}: {}", if right { "right" } else { "wrong" });
        if !right {
            wrong.insert(name.to_string());
        }
    }
    assert_eq!(wrong, set(KNOWN_WRONG_PICTURES));
}

/// This one has two wrong pixels.
const KNOWN_WRONG_PICTURES: &[&str] = &["color cgb-acid-hell/cgb-acid-hell.gbc"];
