//! Times the core without Python: `cargo run --release --example bench [rom]`.

use std::hint::black_box;
use std::time::Instant;

use rewind_gb::{Machine, button};

/// The fastest of several rounds, as other programs only ever add time.
fn best(rounds: u32, repeats: u32, mut work: impl FnMut()) -> f64 {
    let round = |_| {
        let start = Instant::now();
        (0..repeats).for_each(|_| work());
        start.elapsed().as_secs_f64() / repeats as f64
    };
    (0..rounds).map(round).fold(f64::INFINITY, f64::min)
}

fn main() {
    let bundled = concat!(env!("CARGO_MANIFEST_DIR"), "/../roms/libbet/libbet.gb");
    let path = std::env::args().nth(1).unwrap_or(bundled.into());
    let rom = std::fs::read(&path).expect("a readable ROM file");
    let mut machine = Machine::new(rom.into()).expect("a supported cartridge");
    for frame in 0..900 {
        let pressed = (535..538).contains(&frame);
        machine.set_buttons(if pressed { button::START } else { 0 });
        machine.run_frame();
    }
    println!("state: {} bytes", machine.state_len());
    for draw in [false, true] {
        machine.draw = draw;
        let time = best(10, 2_000, || machine.run_frame());
        println!("draw {draw}: {:.0} frames/s", 1.0 / time);
    }
    let mut snapshot = machine.save();
    let time = best(10, 20_000, || machine.save_to(black_box(&mut snapshot)));
    println!("save: {:.2} us", 1e6 * time);
    let time = best(10, 20_000, || {
        machine.load(black_box(&snapshot)).expect("our own state");
    });
    println!("load: {:.2} us", 1e6 * time);
}
