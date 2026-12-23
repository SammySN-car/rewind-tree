//! Public test ROMs. They are not in this repository. Unzip a release of
//! https://github.com/c-sp/game-boy-test-roms and point `REWIND_GB_TEST_ROMS` at
//! the folder that contains `blargg`; without it these tests say so and pass.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::thread;

use rewind_gb::Machine;

const FRAMES_PER_SECOND: u32 = 60;

fn folder() -> Option<PathBuf> {
    let folder = std::env::var_os("REWIND_GB_TEST_ROMS").map(PathBuf::from);
    if folder.is_none() {
        eprintln!("SKIPPED: set REWIND_GB_TEST_ROMS to run the public test ROMs");
    }
    folder
}

fn boot(path: &Path) -> Result<Box<Machine>, String> {
    let rom = std::fs::read(path).map_err(|error| error.to_string())?;
    let mut machine = Machine::new(rom.into())?;
    machine.draw = false;
    Ok(machine)
}

/// Blargg's programs report through the link port.
fn blargg(path: &Path, seconds: u32) -> Result<(), String> {
    let mut machine = boot(path)?;
    let mut text = String::new();
    for _ in 0..seconds * FRAMES_PER_SECOND {
        machine.run_frame();
        text = String::from_utf8_lossy(&machine.serial).into_owned();
        if text.contains("Passed") {
            return Ok(());
        } else if text.contains("Failed") {
            break;
        }
    }
    Err(format!("reported {text:?}"))
}

/// Mooneye's programs end with LD B,B and Fibonacci numbers in the registers.
fn mooneye(path: &Path) -> Result<(), String> {
    let mut machine = boot(path)?;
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
        } else if path.extension().is_some_and(|end| end == "gb") {
            found.push(path);
        }
    }
    found.sort();
}

/// Programs written for other models, which an original Game Boy also fails.
fn for_other_models(name: &str) -> bool {
    ["-S.gb", "-sgb.gb", "-sgb2.gb", "-dmg0.gb", "-mgb.gb"]
        .iter()
        .any(|end| name.ends_with(end))
}

#[test]
fn blargg_programs_pass() {
    let Some(folder) = folder() else { return };
    let mut failed = false;
    for (name, seconds) in [
        ("cpu_instrs/cpu_instrs.gb", 60),
        ("instr_timing/instr_timing.gb", 3),
        ("mem_timing/mem_timing.gb", 5),
    ] {
        let result = blargg(&folder.join("blargg").join(name), seconds);
        println!("{name}: {result:?}");
        failed |= result.is_err();
    }
    assert!(!failed);
}

/// Exactly the listed programs may fail, so a fix or a break is both noticed.
#[test]
fn mooneye_programs_match_the_known_results() {
    let Some(folder) = folder() else { return };
    let suite = folder.join("mooneye-test-suite");
    let mut roms = Vec::new();
    roms_below(&suite.join("acceptance"), &mut roms);
    roms_below(&suite.join("emulator-only"), &mut roms);
    let name = |path: &Path| {
        let name = path.strip_prefix(&suite).expect("found below the suite");
        name.to_string_lossy().replace('\\', "/")
    };
    roms.retain(|path| !for_other_models(&name(path)) && !name(path).contains("/mbc2/"));

    let mut failed = BTreeSet::new();
    thread::scope(|scope| {
        let share = roms.len().div_ceil(3);
        let workers: Vec<_> = roms
            .chunks(share)
            .map(|part| scope.spawn(|| part.iter().map(|rom| (rom, mooneye(rom))).collect()))
            .collect();
        for worker in workers {
            let results: Vec<(&PathBuf, Result<(), String>)> = worker.join().expect("no panic");
            for (rom, result) in results {
                let verdict = result.as_ref().map_or_else(|why| why.as_str(), |()| "pass");
                println!("{}: {verdict}", name(rom));
                if result.is_err() {
                    failed.insert(name(rom));
                }
            }
        }
    });
    let known: BTreeSet<String> = KNOWN_FAILURES.iter().map(|&name| name.into()).collect();
    assert_eq!(failed, known);
}

const KNOWN_FAILURES: &[&str] = &[];
