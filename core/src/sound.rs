//! The four sound channels.
//!
//! The state holds only what decides how a game goes on: whether channels play, the
//! length counters and so on. Nothing is ticked; a channel is brought up to date when
//! the game looks at it or changes it. Samples are made by `Speaker`, which lies
//! outside the state, works on a copy and so can never change a game.

use crate::Machine;
use crate::state::{Core, NEVER, Sound};

/// Clock ticks per second, and per step of the sequencer (512 Hz).
const CLOCK: u64 = 4_194_304;
const STEP_SHIFT: u32 = 13;
/// How far the sequencer may lag behind in a state, about a minute.
pub const LONGEST_LAG: u64 = 1 << 28;

const SWEEP: usize = 0;
const WAVE: usize = 2;
const NOISE: usize = 3;
const WAVE_SWITCH: usize = 0x0A;
const NOISE_CLOCK: usize = 0x12;
const PANNING: usize = 0x15;
const NR52: usize = 0x16;
/// First byte of wave memory; registers are counted from FF10.
const WAVE_RAM: usize = 0x20;

/// The longest length of each channel.
const LENGTHS: [u16; 4] = [64, 64, 256, 64];
/// Which eighths of a square wave are high.
const DUTY: [u8; 4] = [0b1000_0000, 0b1000_0001, 0b1110_0001, 0b0111_1110];

/// Bits of FF10..FF2F that always read as 1.
const MASK: [u8; 0x20] = [
    0x80, 0x3F, 0x00, 0xFF, 0xBF, 0xFF, 0x3F, 0x00, 0xFF, 0xBF, 0x7F, 0xFF, 0x9F, 0xFF, 0xBF, 0xFF,
    0xFF, 0x00, 0x00, 0xBF, 0x00, 0x00, 0x70, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
];

impl Sound {
    /// One of the five registers of a channel.
    fn register(&self, channel: usize, number: usize) -> u8 {
        self.registers[5 * channel + number]
    }

    /// Whether a channel's volume unit (DAC) is on. Without it the channel is off.
    fn powered(&self, channel: usize) -> bool {
        if channel == WAVE {
            self.registers[WAVE_SWITCH] & 0x80 != 0
        } else {
            self.register(channel, 2) & 0xF8 != 0
        }
    }

    fn pitch(&self, channel: usize) -> u16 {
        u16::from_le_bytes([self.register(channel, 3), self.register(channel, 4) & 7])
    }

    /// Ticks between two steps of a channel's waveform, or `NEVER`.
    fn period(&self, channel: usize) -> u64 {
        match channel {
            NOISE => {
                let clock = self.registers[NOISE_CLOCK];
                let base = (16 * (clock as u64 & 7)).max(8);
                if clock >> 4 >= 14 {
                    NEVER
                } else {
                    base << (clock >> 4)
                }
            }
            WAVE => 2 * (2048 - self.pitch(channel) as u64),
            _ => 4 * (2048 - self.pitch(channel) as u64),
        }
    }

    // --- The waveforms ---

    /// Bring a channel's waveform up to date. This must happen before anything that
    /// changes its period.
    fn advance(&mut self, channel: usize, now: u64) {
        if self.playing[channel] == 0 || self.next[channel] > now {
            return;
        }
        let period = self.period(channel);
        if period == NEVER {
            self.next[channel] = NEVER;
            return;
        }
        let steps = (now - self.next[channel]) / period + 1;
        self.next[channel] += steps * period;
        match channel {
            NOISE => self.noise = shift_noise(self.noise, steps, self.registers[NOISE_CLOCK]),
            WAVE => {
                self.place[WAVE] = (self.place[WAVE] as u64 + steps) as u8 & 31;
                self.wave_byte = self.registers[self.wave_index()];
                self.wave_read = self.next[WAVE] - period;
            }
            _ => self.place[channel] = (self.place[channel] as u64 + steps) as u8 & 7,
        }
    }

    fn wave_index(&self) -> usize {
        WAVE_RAM + (self.place[WAVE] as usize >> 1 & 15)
    }

    /// The level a channel puts out now, 0 to 15. Its waveform must be up to date.
    fn level(&self, channel: usize) -> u8 {
        if self.playing[channel] == 0 {
            return 0;
        }
        let high = match channel {
            NOISE => self.noise & 1 == 0,
            WAVE => {
                let sample = if self.place[WAVE] & 1 == 0 {
                    self.wave_byte >> 4
                } else {
                    self.wave_byte & 15
                };
                return sample >> [4, 0, 1, 2][self.register(WAVE, 2) as usize >> 5 & 3];
            }
            _ => {
                let duty = DUTY[self.register(channel, 1) as usize >> 6];
                duty >> (self.place[channel] & 7) & 1 != 0
            }
        };
        if high { self.volume[channel] & 15 } else { 0 }
    }

    // --- The sequencer: lengths at 256 Hz, the sweep at 128 Hz, volumes at 64 Hz ---

    /// Do all steps up to now. They come when bit 12 of the divider falls.
    fn catch_up(&mut self, now: u64, div_zero: u64) {
        let count = |time: u64| time.wrapping_sub(div_zero) >> STEP_SHIFT;
        let (done, due) = (count(self.time), count(now));
        self.time = now;
        if self.on != 0 {
            for step in done..due {
                self.sequencer_step(div_zero + ((step + 1) << STEP_SHIFT));
            }
        }
    }

    fn sequencer_step(&mut self, now: u64) {
        let step = self.step;
        self.step = (step + 1) & 7;
        if step & 1 == 0 {
            for channel in 0..4 {
                if self.length_enabled(channel) && self.length[channel] > 0 {
                    self.count_length(channel, now);
                }
            }
            if step & 2 != 0 {
                self.sweep_step(now);
            }
        } else if step == 7 {
            for channel in [0, 1, NOISE] {
                self.volume_step(channel);
            }
        }
    }

    fn length_enabled(&self, channel: usize) -> bool {
        self.register(channel, 4) & 0x40 != 0
    }

    fn count_length(&mut self, channel: usize, now: u64) {
        self.length[channel] -= 1;
        if self.length[channel] == 0 {
            self.stop(channel, now);
        }
    }

    fn stop(&mut self, channel: usize, now: u64) {
        self.advance(channel, now);
        self.playing[channel] = 0;
    }

    fn volume_step(&mut self, channel: usize) {
        self.volume_timer[channel] = self.volume_timer[channel].saturating_sub(1);
        if self.volume_timer[channel] != 0 {
            return;
        }
        let control = self.register(channel, 2);
        self.volume_timer[channel] = or_eight(control & 7);
        if control & 7 != 0 {
            let volume = &mut self.volume[channel];
            *volume = if control & 8 != 0 {
                (*volume + 1).min(15)
            } else {
                volume.saturating_sub(1)
            };
        }
    }

    fn sweep_step(&mut self, now: u64) {
        self.sweep_timer = self.sweep_timer.saturating_sub(1);
        if self.sweep_timer != 0 {
            return;
        }
        let control = self.registers[0];
        self.sweep_timer = or_eight(control >> 4 & 7);
        if self.sweep_on == 0 || control & 0x70 == 0 {
            return;
        }
        let pitch = self.next_pitch(now);
        if pitch < 2048 && control & 7 != 0 {
            self.advance(SWEEP, now);
            self.sweep_pitch = pitch;
            let [low, high] = pitch.to_le_bytes();
            self.registers[3] = low;
            self.registers[4] = self.registers[4] & !7 | high;
            // The next one is only checked.
            self.next_pitch(now);
        }
    }

    /// Where the sweep goes next. If that is too high, the channel stops.
    fn next_pitch(&mut self, now: u64) -> u16 {
        let control = self.registers[0];
        let change = self.sweep_pitch >> (control & 7);
        let pitch = if control & 8 != 0 {
            self.sweep_down = 1;
            self.sweep_pitch - change
        } else {
            self.sweep_pitch + change
        };
        if pitch > 2047 {
            self.stop(SWEEP, now);
        }
        pitch
    }

    // --- Registers ---

    /// Everything must be up to date, see `catch_up`. `high` is the bit of the divider
    /// that drives the sequencer.
    fn write(&mut self, index: usize, value: u8, now: u64, high: bool, color: bool) {
        match index {
            NR52 => return self.switch(value >> 7, high, color),
            WAVE_RAM.. => return self.write_wave(index, value, now, color),
            _ if self.on != 0 => {}
            // Without power the original can still set the length counters.
            0x01 | 0x06 | 0x0B | 0x10 if !color => return self.set_length(index / 5, value),
            _ => return,
        }
        let channel = index / 5;
        if index >= PANNING - 1 {
            self.registers[index] = value;
            return;
        }
        let old = self.registers[index];
        // The volume control and the length leave the waveform alone.
        if index % 5 >= 2 {
            self.advance(channel, now);
        }
        match index % 5 {
            0 if channel == SWEEP && self.sweep_down != 0 && value & 8 == 0 => {
                // Going up again after a step down stops the channel.
                self.stop(channel, now);
            }
            1 => self.set_length(channel, value),
            2 if channel != WAVE => self.change_volume(channel, old, value),
            _ => {}
        }
        self.registers[index] = value;
        if !self.powered(channel) {
            self.stop(channel, now);
        }
        if index == NOISE_CLOCK && self.next[NOISE] == NEVER {
            self.next[NOISE] = now.saturating_add(self.period(NOISE));
        }
        if index % 5 == 4 {
            self.control(channel, old, value, now, color);
        }
    }

    fn set_length(&mut self, channel: usize, value: u8) {
        self.length[channel] = LENGTHS[channel] - (value as u16 & (LENGTHS[channel] - 1));
    }

    /// A write to a running volume unit changes the volume in odd ways, which some
    /// games use to set it without starting the note again.
    fn change_volume(&mut self, channel: usize, old: u8, new: u8) {
        if self.playing[channel] == 0 {
            return;
        }
        let mut volume = self.volume[channel];
        if old & 7 == 0 && self.volume_timer[channel] != 0 {
            volume += 1;
        } else if old & 8 == 0 {
            volume += 2;
        }
        if (old ^ new) & 8 != 0 {
            volume = 16u8.wrapping_sub(volume);
        }
        self.volume[channel] = volume & 15;
    }

    /// NRx4: switches the length counter on or off, and starts the channel.
    fn control(&mut self, channel: usize, old: u8, value: u8, now: u64, color: bool) {
        let start = value & 0x80 != 0;
        // The counter steps at once if it is switched on in the half of its period in
        // which it does not step by itself.
        let half = self.step & 1 != 0 && value & 0x40 != 0;
        if half && old & 0x40 == 0 && self.length[channel] > 0 {
            self.length[channel] -= 1;
            if self.length[channel] == 0 && !start {
                self.stop(channel, now);
            }
        }
        if !start {
            return;
        }
        if self.length[channel] == 0 {
            self.length[channel] = LENGTHS[channel] - half as u16;
        }
        if channel == WAVE {
            if self.playing[WAVE] != 0 && !color {
                self.damage_wave(now);
            }
            self.place[WAVE] = 0;
        } else {
            let control = self.register(channel, 2);
            self.volume[channel] = control >> 4;
            self.volume_timer[channel] = or_eight(control & 7) + (self.step == 7) as u8;
        }
        self.playing[channel] = self.powered(channel) as u8;
        self.noise = if channel == NOISE { 0x7FFF } else { self.noise };
        let delay = if channel == WAVE { WAVE_DELAY } else { 0 };
        self.next[channel] = now
            .saturating_add(self.period(channel))
            .saturating_add(delay);
        if channel == SWEEP {
            let control = self.registers[0];
            self.sweep_pitch = self.pitch(SWEEP);
            self.sweep_timer = or_eight(control >> 4 & 7);
            self.sweep_on = (control & 0x77 != 0) as u8;
            self.sweep_down = 0;
            if control & 7 != 0 {
                self.next_pitch(now);
            }
        }
    }

    fn switch(&mut self, on: u8, high: bool, color: bool) {
        if on == 0 {
            self.registers[..WAVE_RAM].fill(0);
            self.playing = [0; 4];
            if color {
                self.length = [0; 4];
            }
        } else if self.on == 0 {
            // If the bit is set, the first step is a wasted one before step 0.
            self.step = if high { 7 } else { 0 };
            self.place = [0; 4];
            self.wave_byte = 0;
        }
        self.on = on;
    }

    // --- Wave memory ---

    /// Where the CPU gets to in wave memory. While the channel plays that is the byte
    /// it uses, and on the original only just after the channel has read it.
    fn wave_access(&mut self, index: usize, now: u64, color: bool) -> Option<usize> {
        if self.playing[WAVE] == 0 {
            return Some(index);
        }
        self.advance(WAVE, now);
        let just_read = now.wrapping_sub(self.wave_read) < WAVE_WINDOW;
        (color || just_read).then(|| self.wave_index())
    }

    fn write_wave(&mut self, index: usize, value: u8, now: u64, color: bool) {
        if let Some(index) = self.wave_access(index, now, color) {
            self.registers[index] = value;
        }
    }

    /// Starting the channel of the original just before it reads a byte writes that
    /// byte, or the group of four it is in, over the first ones.
    fn damage_wave(&mut self, now: u64) {
        if self.next[WAVE].wrapping_sub(now) != WAVE_DAMAGE {
            return;
        }
        let byte = (self.place[WAVE] as usize + 1) >> 1 & 15;
        if byte < 4 {
            self.registers[WAVE_RAM] = self.registers[WAVE_RAM + byte];
        } else {
            let group = WAVE_RAM + (byte & !3);
            self.registers.copy_within(group..group + 4, WAVE_RAM);
        }
    }

    fn read(&mut self, index: usize, now: u64, color: bool) -> u8 {
        match index {
            NR52 => {
                let bits = self.playing.iter().rev();
                let playing = bits.fold(0, |bits, &on| bits << 1 | on);
                self.on << 7 | MASK[NR52] | playing
            }
            WAVE_RAM.. => {
                let index = self.wave_access(index, now, color);
                index.map_or(0xFF, |index| self.registers[index])
            }
            _ => self.registers[index] | MASK[index],
        }
    }
}

/// Ticks from starting the wave channel to its first read, besides one period.
const WAVE_DELAY: u64 = 6;
/// How long after a read the original lets the CPU at wave memory.
const WAVE_WINDOW: u64 = 2;
/// How long before a read a restart damages wave memory.
const WAVE_DAMAGE: u64 = 2;

/// The bit of the divider that makes the sequencer step when it falls.
fn divider_bit(core: &Core) -> bool {
    core.now.wrapping_sub(core.div_zero) >> (STEP_SHIFT - 1) & 1 != 0
}

/// A timer of 0 counts to 8.
fn or_eight(timer: u8) -> u8 {
    if timer == 0 { 8 } else { timer }
}

/// Shift the noise register many times. The two lowest bits decide the new top bit,
/// and also bit 6 if the register is short.
fn shift_noise(mut noise: u16, mut steps: u64, control: u8) -> u16 {
    let short = control & 8 != 0;
    // It repeats itself after this many steps. The short one first loses old bits.
    let (start, cycle, chunk) = if short { (15, 127, 6) } else { (0, 32_767, 14) };
    if steps > start {
        steps = start + (steps - start) % cycle;
    }
    while steps > 0 {
        // The new bits of several steps depend only on bits that are there already.
        let count = steps.min(chunk) as u32;
        let new = (noise ^ noise >> 1) & ((1 << count) - 1);
        noise = noise >> count | new << (15 - count);
        if short {
            let place = 7 - count;
            noise = noise & !(((1 << count) - 1) << place) | new << place;
        }
        steps -= count as u64;
    }
    noise
}

impl Machine {
    /// The sound unit as it is now, without changing the state.
    fn sound_now(&self) -> Sound {
        let s = &self.state.core;
        let mut sound = s.sound;
        sound.catch_up(s.now, s.div_zero);
        sound
    }

    #[inline(never)]
    pub(crate) fn read_sound(&self, index: usize) -> u8 {
        let now = self.state.core.now;
        self.sound_now().read(index, now, self.color())
    }

    /// The Color's FF76 and FF77: the levels of two channels.
    #[inline(never)]
    pub(crate) fn read_levels(&self, first: usize) -> u8 {
        let mut sound = self.sound_now();
        let mut level = |channel| {
            sound.advance(channel, self.state.core.now);
            sound.level(channel)
        };
        level(first) | level(first + 1) << 4
    }

    #[inline(never)]
    pub(crate) fn write_sound(&mut self, index: usize, value: u8) {
        self.catch_up_sound();
        let color = self.color();
        let s = &mut self.state.core;
        let high = divider_bit(s);
        s.sound.write(index, value, s.now, high, color);
        self.tell_speaker();
    }

    /// Bring lengths, sweep and volumes up to date.
    #[inline(never)]
    pub(crate) fn catch_up_sound(&mut self) {
        self.play();
        let s = &mut self.state.core;
        s.sound.catch_up(s.now, s.div_zero);
    }

    /// The divider is about to be reset, which can make the sequencer step early.
    pub(crate) fn sound_before_reset(&mut self) {
        self.catch_up_sound();
        let s = &mut self.state.core;
        if divider_bit(s) && s.sound.on != 0 {
            s.sound.sequencer_step(s.now);
        }
    }
}

// --- Samples ---

/// Makes samples from a copy of the sound unit. The game never notices.
#[derive(Clone)]
pub struct Speaker {
    rate: u32,
    sound: Sound,
    /// Until when the sound has been played.
    time: u64,
    /// The sample under way: how much of its `CLOCK` parts is done, and the sum of the
    /// levels on the left and right over them.
    done: u64,
    sum: [i64; 2],
    /// What the capacitors at the output hold back, and how much of it is left after
    /// one sample.
    held: [f32; 2],
    keep: f32,
    samples: Vec<i16>,
}

/// The largest level: four channels of 15 at volume 8. The capacitors can add as much
/// again, so a level alone gets half of a sample's range and nothing is ever cut off.
const LOUDEST: f32 = 480.0;
/// Seconds of sound kept if nobody fetches it.
const LONGEST_SECONDS: usize = 60;

impl Speaker {
    /// Add what was heard until `now`.
    fn play_until(&mut self, now: u64, div_zero: u64) {
        while self.time < now {
            // Until then nothing changes.
            let step = (self.time.wrapping_sub(div_zero) >> STEP_SHIFT) + 1;
            let mut until = now.min(div_zero.saturating_add(step << STEP_SHIFT));
            for channel in 0..4 {
                if self.sound.playing[channel] != 0 && self.sound.next[channel] > self.time {
                    until = until.min(self.sound.next[channel]);
                }
            }
            let levels = self.levels();
            self.add(levels, until - self.time);
            self.time = until;
            self.sound.catch_up(until, div_zero);
            (0..4).for_each(|channel| self.sound.advance(channel, until));
        }
    }

    /// The mixed levels on the left and right, from -480 to 480.
    fn levels(&self) -> [i64; 2] {
        let s = &self.sound;
        let mut mixed = [0; 2];
        for channel in 0..4 {
            if s.on != 0 && s.powered(channel) {
                let level = 15 - 2 * s.level(channel) as i64;
                let sides = s.registers[PANNING] >> channel;
                mixed[0] += level * (sides >> 4 & 1) as i64;
                mixed[1] += level * (sides & 1) as i64;
            }
        }
        let volume = s.registers[PANNING - 1] as i64;
        [
            mixed[0] * (1 + (volume >> 4 & 7)),
            mixed[1] * (1 + (volume & 7)),
        ]
    }

    /// A sample is the average level over its time. One tick has `rate` parts of it.
    fn add(&mut self, levels: [i64; 2], ticks: u64) {
        let mut parts = ticks * self.rate as u64;
        while parts > 0 {
            let some = parts.min(CLOCK - self.done);
            for (sum, level) in self.sum.iter_mut().zip(levels) {
                *sum += level * some as i64;
            }
            self.done += some;
            parts -= some;
            if self.done == CLOCK {
                self.finish_sample();
            }
        }
    }

    fn finish_sample(&mut self) {
        let full = self.samples.len() >= 2 * LONGEST_SECONDS * self.rate as usize;
        for side in 0..2 {
            let level = self.sum[side] as f32 / (CLOCK as f32 * LOUDEST);
            let out = level - self.held[side];
            self.held[side] = level - out * self.keep;
            if !full {
                self.samples.push((out * 16_383.0) as i16);
            }
        }
        self.done = 0;
        self.sum = [0; 2];
    }
}

impl Machine {
    /// Make sound samples from now on, this many per second for each side, or none if
    /// `rate` is 0. This never changes how the game behaves.
    pub fn set_sound(&mut self, rate: u32) {
        self.speaker = (rate > 0).then(|| {
            // Rates that no sound card has would only cost time and memory.
            let rate = rate.clamp(1_000, 192_000);
            // The original loses this share of a steady level in each clock tick, and
            // the Color loses it faster.
            let per_tick: f32 = if self.color() { 0.998_943 } else { 0.999_958 };
            Box::new(Speaker {
                rate,
                sound: self.state.core.sound,
                time: self.state.core.now,
                done: 0,
                sum: [0; 2],
                held: [0.0; 2],
                keep: per_tick.powf(CLOCK as f32 / rate as f32),
                samples: Vec::new(),
            })
        });
        self.tell_speaker();
    }

    /// The samples made so far, left and right in turn. A minute is kept at most.
    pub fn samples(&mut self) -> &[i16] {
        self.play();
        self.speaker
            .as_ref()
            .map_or(&[], |speaker| &speaker.samples)
    }

    /// Forget the samples made so far.
    pub fn clear_samples(&mut self) {
        self.play();
        if let Some(speaker) = &mut self.speaker {
            speaker.samples.clear();
        }
    }

    /// Add what was heard since the last change.
    #[inline(always)]
    pub(crate) fn play(&mut self) {
        if let Some(speaker) = &mut self.speaker {
            let s = &self.state.core;
            speaker.play_until(s.now, s.div_zero);
        }
    }

    /// The sound unit has changed: the speaker goes on from a fresh copy.
    pub(crate) fn tell_speaker(&mut self) {
        if self.speaker.is_some() {
            let mut sound = self.sound_now();
            let now = self.state.core.now;
            (0..4).for_each(|channel| sound.advance(channel, now));
            if let Some(speaker) = &mut self.speaker {
                (speaker.sound, speaker.time) = (sound, now);
            }
        }
    }
}
