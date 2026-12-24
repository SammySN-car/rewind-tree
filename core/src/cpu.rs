//! The SM83 processor. Every bus access and internal delay is one call to
//! `read`, `write` or `idle`, and each of those advances the machine one cycle.

use crate::Machine;
use crate::bus::{JOYPAD, STAT, VBLANK};

/// EI was the last instruction: interrupts are enabled after the next one.
const EI_DELAY: u8 = 1;
const HALTED: u8 = 2;
/// The byte after a HALT is about to be read without moving PC.
const HALT_BUG: u8 = 4;
/// STOP, until a button is pressed.
const STOPPED: u8 = 8;
/// An undefined opcode froze the CPU.
const LOCKED: u8 = 16;
/// A block copy to video memory is due (Game Boy Color).
const COPY: u8 = 64;
/// The same, but HBlank began while the CPU was halted.
const COPY_ASLEEP: u8 = 128;
/// This is the instruction right after EI.
const AFTER_EI: u8 = 32;

const B: usize = 0;
const C: usize = 1;
const H: usize = 4;
const L: usize = 5;
const F: usize = 6;
const A: usize = 7;
const HL: usize = 4;

const Z: u8 = 0x80;
const N: u8 = 0x40;
const HC: u8 = 0x20;
const CY: u8 = 0x10;

#[inline(always)]
fn flag(on: bool, bit: u8) -> u8 {
    if on { bit } else { 0 }
}

impl Machine {
    /// Run one instruction, one interrupt dispatch, or one stretch of HALT.
    #[inline(always)]
    pub fn step(&mut self) {
        if self.state.core.cpu_state != 0 && self.step_unusual() {
            return;
        }
        let op = self.fetch();
        self.finish_step(op);
    }

    /// Interrupts are noticed while the next opcode is being read, which is then
    /// thrown away.
    #[inline(always)]
    fn finish_step(&mut self, op: u8) {
        let s = &self.state.core;
        if s.int_flag & s.int_enable != 0 && s.ime != 0 {
            self.interrupt();
        } else {
            self.execute(op);
        }
    }

    /// Copy a block to video memory as soon as the CPU can.
    pub(crate) fn request_copy(&mut self) {
        let asleep = self.state.core.cpu_state & HALTED != 0;
        self.state.core.cpu_state |= if asleep { COPY_ASLEEP } else { COPY };
    }

    /// Handles a nonzero `cpu_state`. True if that used up the step.
    #[inline(never)]
    fn step_unusual(&mut self) -> bool {
        let s = &mut self.state.core;
        s.cpu_state &= !AFTER_EI;
        if s.cpu_state & COPY != 0 && s.cpu_state & (LOCKED | STOPPED) == 0 {
            s.cpu_state &= !COPY;
            self.copy_blocks(2);
            return true;
        }
        if s.cpu_state & (LOCKED | STOPPED | HALTED) != 0 {
            // Nothing can wake the CPU before the next event, so jump to it. A button
            // ends STOP right after that event, so then no event may be left out.
            let wakes = s.cpu_state & STOPPED != 0 && s.buttons != 0;
            if s.int_flag & s.int_enable == 0 && !wakes {
                self.skip_lines();
            }
            let s = &mut self.state.core;
            let cycle = s.cycle as u64;
            s.now = if s.int_flag & s.int_enable != 0 {
                s.now + cycle
            } else {
                // Cycles need not begin at a multiple of four after a speed change.
                let offset = s.now & (cycle - 1);
                let whole = (s.next_event.saturating_sub(offset) + cycle - 1) & !(cycle - 1);
                (whole + offset).max(s.now + cycle)
            };
            let before = s.int_flag;
            self.run_events();
            let raised = self.state.core.int_flag & !before;
            if raised & self.state.core.int_enable != 0 && raised & (VBLANK | JOYPAD) == 0 {
                // Whether it is late is hard to predict, so this does not branch.
                let late = raised & STAT == 0 || self.stat_is_late();
                let s = &mut self.state.core;
                s.now += late as u64 * s.cycle as u64;
                if s.now >= s.next_event {
                    self.run_events();
                }
            }
            let s = &mut self.state.core;
            let pending = s.int_flag & s.int_enable != 0;
            let halted = s.cpu_state & (LOCKED | STOPPED) == 0;
            if halted && pending {
                // A halted CPU keeps reading the next opcode, so it has it now.
                s.cpu_state &= !HALTED;
                if s.cpu_state & COPY_ASLEEP != 0 {
                    // Waking up too late loses the copy.
                    s.cpu_state &= !COPY_ASLEEP;
                    if self.in_hblank() {
                        self.copy_blocks(1);
                    }
                }
                let op = self.read_bus::<true>(self.state.core.pc);
                self.state.core.pc = self.state.core.pc.wrapping_add(1);
                self.finish_step(op);
            } else if s.cpu_state & LOCKED == 0 && s.buttons != 0 {
                s.cpu_state &= !STOPPED;
            }
            return true;
        }
        if s.cpu_state & EI_DELAY != 0 {
            s.cpu_state = s.cpu_state & !EI_DELAY | AFTER_EI;
            let op = self.fetch();
            self.state.core.ime = 1;
            self.execute(op);
            return true;
        }
        if s.cpu_state & HALT_BUG != 0 {
            s.cpu_state &= !HALT_BUG;
            let pc = s.pc;
            let op = self.read(pc);
            self.execute(op);
            return true;
        }
        false
    }

    /// The four cycles after the discarded opcode read.
    #[inline(never)]
    fn interrupt(&mut self) {
        let pc = self.state.core.pc.wrapping_sub(1);
        self.state.core.ime = 0;
        self.idle_counting(self.state.core.sp);
        self.push_byte((pc >> 8) as u8);
        // The vector is chosen between the two pushes. If the first one
        // overwrote IE, the interrupt can vanish and execution lands at 0000.
        let s = &mut self.state.core;
        let pending = s.int_flag & s.int_enable;
        let vector = if pending == 0 {
            0
        } else {
            let bit = pending.trailing_zeros();
            s.int_flag &= !(1 << bit);
            0x40 + 8 * bit as u16
        };
        self.push_byte(pc as u8);
        self.idle();
        self.state.core.pc = vector;
    }

    // --- Operands ---

    #[inline(always)]
    fn fetch(&mut self) -> u8 {
        let pc = self.state.core.pc;
        self.state.core.pc = pc.wrapping_add(1);
        self.read(pc)
    }

    #[inline(always)]
    fn fetch16(&mut self) -> u16 {
        let low = self.fetch();
        u16::from_le_bytes([low, self.fetch()])
    }

    #[inline(always)]
    fn pair(&self, high: usize) -> u16 {
        let r = &self.state.core.r;
        u16::from_be_bytes([r[high & 6], r[high & 6 | 1]])
    }

    #[inline(always)]
    fn set_pair(&mut self, high: usize, value: u16) {
        let [h, l] = value.to_be_bytes();
        self.state.core.r[high & 6] = h;
        self.state.core.r[high & 6 | 1] = l;
    }

    /// The register pair in bits 4-5 of an opcode, where 3 means SP.
    #[inline(always)]
    fn pair_sp(&self, op: u8) -> u16 {
        match op >> 4 & 3 {
            3 => self.state.core.sp,
            pair => self.pair(2 * pair as usize),
        }
    }

    #[inline(always)]
    fn set_pair_sp(&mut self, op: u8, value: u16) {
        match op >> 4 & 3 {
            3 => self.state.core.sp = value,
            pair => self.set_pair(2 * pair as usize, value),
        }
    }

    /// The 8-bit operand in the low three bits of an opcode, where 6 is (HL).
    #[inline(always)]
    fn operand(&mut self, op: u8) -> u8 {
        match op as usize & 7 {
            6 => self.read(self.pair(HL)),
            index => self.state.core.r[index],
        }
    }

    #[inline(always)]
    fn set_operand(&mut self, op: u8, value: u8) {
        match op as usize & 7 {
            6 => self.write(self.pair(HL), value),
            index => self.state.core.r[index] = value,
        }
    }

    #[inline(always)]
    fn push_byte(&mut self, value: u8) {
        self.state.core.sp = self.state.core.sp.wrapping_sub(1);
        self.write(self.state.core.sp, value);
    }

    #[inline(always)]
    fn push(&mut self, value: u16) {
        self.idle_counting(self.state.core.sp);
        self.push_byte((value >> 8) as u8);
        self.push_byte(value as u8);
    }

    #[inline(always)]
    fn pop(&mut self) -> u16 {
        let sp = self.state.core.sp;
        let low = self.read_and_count(sp);
        let high = self.read(sp.wrapping_add(1));
        self.state.core.sp = sp.wrapping_add(2);
        u16::from_le_bytes([low, high])
    }

    /// The condition in bits 3-4 of an opcode: NZ, Z, NC, C.
    #[inline(always)]
    fn condition(&self, op: u8) -> bool {
        let bit = if op & 0x10 == 0 { Z } else { CY };
        (self.state.core.r[F] & bit != 0) == (op & 8 != 0)
    }

    #[inline(always)]
    fn carry(&self) -> u8 {
        self.state.core.r[F] >> 4 & 1
    }

    // --- Arithmetic ---

    #[inline(always)]
    fn add(&mut self, value: u8, carry: u8) {
        let a = self.state.core.r[A];
        let sum = a as u16 + value as u16 + carry as u16;
        let half = (a & 15) + (value & 15) + carry > 15;
        self.state.core.r[A] = sum as u8;
        self.state.core.r[F] = flag(sum as u8 == 0, Z) | flag(half, HC) | flag(sum > 0xFF, CY);
    }

    /// Sets the flags for a subtraction and returns its result.
    #[inline(always)]
    fn compare(&mut self, value: u8, carry: u8) -> u8 {
        let a = self.state.core.r[A];
        let result = a.wrapping_sub(value).wrapping_sub(carry);
        let half = (a & 15) < (value & 15) + carry;
        let borrow = (a as u16) < value as u16 + carry as u16;
        self.state.core.r[F] = flag(result == 0, Z) | N | flag(half, HC) | flag(borrow, CY);
        result
    }

    /// Stores the result of AND, XOR or OR.
    #[inline(always)]
    fn logic(&mut self, result: u8, half: u8) {
        self.state.core.r[A] = result;
        self.state.core.r[F] = flag(result == 0, Z) | half;
    }

    fn daa(&mut self) {
        let r = &mut self.state.core.r;
        let (a, f) = (r[A], r[F]);
        let mut fix = 0;
        let mut carry = f & CY;
        if f & HC != 0 || (f & N == 0 && a & 15 > 9) {
            fix |= 0x06;
        }
        if f & CY != 0 || (f & N == 0 && a > 0x99) {
            fix |= 0x60;
            carry = CY;
        }
        r[A] = if f & N == 0 {
            a.wrapping_add(fix)
        } else {
            a.wrapping_sub(fix)
        };
        r[F] = flag(r[A] == 0, Z) | f & N | carry;
    }

    /// SP plus a signed byte, used by ADD SP,e and LD HL,SP+e.
    #[inline(always)]
    fn sp_plus(&mut self) -> u16 {
        let offset = self.fetch();
        let sp = self.state.core.sp;
        let half = (sp & 15) + (offset as u16 & 15) > 15;
        let carry = (sp & 0xFF) + offset as u16 > 0xFF;
        self.state.core.r[F] = flag(half, HC) | flag(carry, CY);
        sp.wrapping_add(offset as i8 as u16)
    }

    /// The rotate and shift operations, numbered as in CB opcodes.
    #[inline(always)]
    fn shift(&mut self, op: u8, v: u8) -> u8 {
        let carry = self.carry();
        let (result, out) = match op >> 3 & 7 {
            0 => (v.rotate_left(1), v >> 7),
            1 => (v.rotate_right(1), v & 1),
            2 => (v << 1 | carry, v >> 7),
            3 => (v >> 1 | carry << 7, v & 1),
            4 => (v << 1, v >> 7),
            5 => (v >> 1 | v & 0x80, v & 1),
            6 => (v.rotate_left(4), 0),
            _ => (v >> 1, v & 1),
        };
        self.state.core.r[F] = flag(result == 0, Z) | flag(out != 0, CY);
        result
    }

    // --- Control flow ---

    #[inline(always)]
    fn jump_relative(&mut self, taken: bool) {
        let offset = self.fetch() as i8;
        if taken {
            self.idle();
            self.state.core.pc = self.state.core.pc.wrapping_add(offset as u16);
        }
    }

    #[inline(always)]
    fn jump(&mut self, taken: bool) {
        let target = self.fetch16();
        if taken {
            self.idle();
            self.state.core.pc = target;
        }
    }

    #[inline(always)]
    fn call(&mut self, taken: bool) {
        let target = self.fetch16();
        if taken {
            self.push(self.state.core.pc);
            self.state.core.pc = target;
        }
    }

    #[inline(always)]
    fn ret(&mut self) {
        self.state.core.pc = self.pop();
        self.idle();
    }

    fn halt(&mut self) {
        let s = &self.state.core;
        if s.int_flag & s.int_enable == 0 {
            // The next opcode is read before the CPU sleeps, and an interrupt can
            // still come in that cycle.
            self.state.core.cpu_state |= HALTED;
            self.idle();
            let s = &mut self.state.core;
            if s.int_flag & s.int_enable == 0 {
                // One in the cycle after that still wakes it a cycle late.
                self.idle();
                return;
            }
            s.cpu_state &= !HALTED;
            if s.cpu_state & COPY_ASLEEP != 0 {
                s.cpu_state ^= COPY_ASLEEP | COPY;
            }
            if s.ime != 0 {
                self.interrupt();
            } else {
                let op = self.read_bus::<true>(self.state.core.pc);
                self.execute(op);
            }
            return;
        }
        let s = &mut self.state.core;
        if s.ime != 0 && s.cpu_state & AFTER_EI == 0 {
            s.cpu_state |= HALTED;
        } else if s.ime != 0 {
            // EI then HALT with an interrupt waiting: the handler returns to
            // the HALT itself.
            s.pc = s.pc.wrapping_sub(1);
        } else {
            s.cpu_state |= HALT_BUG;
        }
    }

    // --- Decoding ---

    fn execute(&mut self, op: u8) {
        let y = (op >> 3 & 7) as usize;
        match op {
            0x00 => {}
            0x10 => {
                self.fetch();
                if self.state.core.speed_armed != 0 {
                    self.switch_speed();
                } else {
                    self.reset_divider();
                    self.state.core.cpu_state |= STOPPED;
                }
            }
            0x01 | 0x11 | 0x21 | 0x31 => {
                let value = self.fetch16();
                self.set_pair_sp(op, value);
            }
            0x02 | 0x12 => self.write(self.pair((op >> 3) as usize), self.state.core.r[A]),
            0x0A | 0x1A => {
                self.state.core.r[A] = self.read(self.pair((op >> 3) as usize));
            }
            0x22 | 0x32 => {
                let hl = self.pair(HL);
                self.set_pair(HL, hl.wrapping_add(if op == 0x22 { 1 } else { 0xFFFF }));
                self.write(hl, self.state.core.r[A]);
            }
            0x2A | 0x3A => {
                let hl = self.pair(HL);
                self.set_pair(HL, hl.wrapping_add(if op == 0x2A { 1 } else { 0xFFFF }));
                self.state.core.r[A] = self.read_and_count(hl);
            }
            0x03 | 0x13 | 0x23 | 0x33 => {
                self.idle_counting(self.pair_sp(op));
                self.set_pair_sp(op, self.pair_sp(op).wrapping_add(1));
            }
            0x0B | 0x1B | 0x2B | 0x3B => {
                self.idle_counting(self.pair_sp(op));
                self.set_pair_sp(op, self.pair_sp(op).wrapping_sub(1));
            }
            0x04 | 0x0C | 0x14 | 0x1C | 0x24 | 0x2C | 0x34 | 0x3C => {
                let value = self.operand(op >> 3).wrapping_add(1);
                self.state.core.r[F] =
                    flag(value == 0, Z) | flag(value & 15 == 0, HC) | self.state.core.r[F] & CY;
                self.set_operand(op >> 3, value);
            }
            0x05 | 0x0D | 0x15 | 0x1D | 0x25 | 0x2D | 0x35 | 0x3D => {
                let value = self.operand(op >> 3).wrapping_sub(1);
                self.state.core.r[F] = flag(value == 0, Z)
                    | N
                    | flag(value & 15 == 15, HC)
                    | self.state.core.r[F] & CY;
                self.set_operand(op >> 3, value);
            }
            0x06 | 0x0E | 0x16 | 0x1E | 0x26 | 0x2E | 0x36 | 0x3E => {
                let value = self.fetch();
                self.set_operand(op >> 3, value);
            }
            0x07 | 0x0F | 0x17 | 0x1F => {
                self.state.core.r[A] = self.shift(op, self.state.core.r[A]);
                self.state.core.r[F] &= CY;
            }
            0x08 => {
                let address = self.fetch16();
                let [low, high] = self.state.core.sp.to_le_bytes();
                self.write(address, low);
                self.write(address.wrapping_add(1), high);
            }
            0x09 | 0x19 | 0x29 | 0x39 => {
                self.idle();
                let (hl, value) = (self.pair(HL), self.pair_sp(op));
                let (sum, carry) = hl.overflowing_add(value);
                let half = (hl & 0xFFF) + (value & 0xFFF) > 0xFFF;
                self.state.core.r[F] = self.state.core.r[F] & Z | flag(half, HC) | flag(carry, CY);
                self.set_pair(HL, sum);
            }
            0x18 => self.jump_relative(true),
            0x20 | 0x28 | 0x30 | 0x38 => self.jump_relative(self.condition(op)),
            0x27 => self.daa(),
            0x2F => {
                self.state.core.r[A] = !self.state.core.r[A];
                self.state.core.r[F] |= N | HC;
            }
            0x37 => self.state.core.r[F] = self.state.core.r[F] & Z | CY,
            0x3F => self.state.core.r[F] = self.state.core.r[F] & (Z | CY) ^ CY,

            // LD B,B does nothing; test programs use it to say they are done.
            0x40 => self.breakpoint = true,
            0x76 => self.halt(),
            0x41..=0x75 | 0x77..=0x7F => {
                let value = self.operand(op);
                self.set_operand(op >> 3, value);
            }

            0x80..=0x87 | 0xC6 => {
                let value = self.alu_operand(op);
                self.add(value, 0);
            }
            0x88..=0x8F | 0xCE => {
                let value = self.alu_operand(op);
                self.add(value, self.carry());
            }
            0x90..=0x97 | 0xD6 => {
                let value = self.alu_operand(op);
                self.state.core.r[A] = self.compare(value, 0);
            }
            0x98..=0x9F | 0xDE => {
                let value = self.alu_operand(op);
                self.state.core.r[A] = self.compare(value, self.carry());
            }
            0xA0..=0xA7 | 0xE6 => {
                let value = self.alu_operand(op);
                self.logic(self.state.core.r[A] & value, HC);
            }
            0xA8..=0xAF | 0xEE => {
                let value = self.alu_operand(op);
                self.logic(self.state.core.r[A] ^ value, 0);
            }
            0xB0..=0xB7 | 0xF6 => {
                let value = self.alu_operand(op);
                self.logic(self.state.core.r[A] | value, 0);
            }
            0xB8..=0xBF | 0xFE => {
                let value = self.alu_operand(op);
                self.compare(value, 0);
            }

            0xC0 | 0xC8 | 0xD0 | 0xD8 => {
                self.idle();
                if self.condition(op) {
                    self.ret();
                }
            }
            0xC9 => self.ret(),
            0xD9 => {
                self.ret();
                self.state.core.ime = 1;
            }
            0xC1 | 0xD1 | 0xE1 => {
                let value = self.pop();
                self.set_pair_sp(op, value);
            }
            0xF1 => {
                let [a, f] = self.pop().to_be_bytes();
                self.state.core.r[A] = a;
                self.state.core.r[F] = f & 0xF0;
            }
            0xC5 | 0xD5 | 0xE5 => self.push(self.pair_sp(op)),
            0xF5 => {
                let r = &self.state.core.r;
                self.push(u16::from_be_bytes([r[A], r[F]]));
            }
            0xC3 => self.jump(true),
            0xC2 | 0xCA | 0xD2 | 0xDA => self.jump(self.condition(op)),
            0xE9 => self.state.core.pc = self.pair(HL),
            0xCD => self.call(true),
            0xC4 | 0xCC | 0xD4 | 0xDC => self.call(self.condition(op)),
            0xC7 | 0xCF | 0xD7 | 0xDF | 0xE7 | 0xEF | 0xF7 | 0xFF => {
                self.push(self.state.core.pc);
                self.state.core.pc = 8 * y as u16;
            }

            0xCB => self.execute_cb(),

            0xE0 => {
                let low = self.fetch();
                self.write(0xFF00 | low as u16, self.state.core.r[A]);
            }
            0xF0 => {
                let low = self.fetch();
                self.state.core.r[A] = self.read(0xFF00 | low as u16);
            }
            0xE2 => self.write(0xFF00 | self.state.core.r[C] as u16, self.state.core.r[A]),
            0xF2 => {
                self.state.core.r[A] = self.read(0xFF00 | self.state.core.r[C] as u16);
            }
            0xEA => {
                let address = self.fetch16();
                self.write(address, self.state.core.r[A]);
            }
            0xFA => {
                let address = self.fetch16();
                self.state.core.r[A] = self.read(address);
            }
            0xE8 => {
                let sum = self.sp_plus();
                self.idle();
                self.idle();
                self.state.core.sp = sum;
            }
            0xF8 => {
                let sum = self.sp_plus();
                self.idle();
                self.set_pair(HL, sum);
            }
            0xF9 => {
                self.idle();
                self.state.core.sp = self.pair(HL);
            }
            0xF3 => {
                self.state.core.ime = 0;
                self.state.core.cpu_state &= !EI_DELAY;
            }
            0xFB => {
                if self.state.core.ime == 0 {
                    self.state.core.cpu_state |= EI_DELAY;
                }
            }
            0xD3 | 0xDB | 0xDD | 0xE3 | 0xE4 | 0xEB | 0xEC | 0xED | 0xF4 | 0xFC | 0xFD => {
                self.state.core.cpu_state |= LOCKED;
            }
        }
    }

    /// The operand of an arithmetic opcode: a register, (HL) or a constant.
    #[inline(always)]
    fn alu_operand(&mut self, op: u8) -> u8 {
        if op >= 0xC0 {
            self.fetch()
        } else {
            self.operand(op)
        }
    }

    fn execute_cb(&mut self) {
        let op = self.fetch();
        let bit = 1u8 << (op >> 3 & 7);
        let value = self.operand(op);
        let result = match op >> 6 {
            0 => self.shift(op, value),
            1 => {
                self.state.core.r[F] = self.state.core.r[F] & CY | HC | flag(value & bit == 0, Z);
                return;
            }
            2 => value & !bit,
            _ => value | bit,
        };
        self.set_operand(op, result);
    }

    /// A, F, B, C, D, E, H, L.
    pub fn registers(&self) -> [u8; 8] {
        let r = &self.state.core.r;
        [r[A], r[F], r[B], r[C], r[2], r[3], r[H], r[L]]
    }
}
