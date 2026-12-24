//! The sprite memory bug of the original Game Boy.
//!
//! While the screen searches sprite memory at the start of a line, it reads one row
//! of eight bytes (two sprites) per machine cycle. If the CPU then puts an address
//! in 0xFE00..=0xFEFF on its bus, even by only counting a register pair up or down,
//! the row being read is mixed with the row before it. Pan Docs describes the
//! patterns; blargg's `oam_bug` programs check them.

use crate::Machine;

/// Rows of four 16-bit words, which are stored with the low byte first. The mixing
/// works on each bit alone, so the order of the bytes does not matter.
const ROW: usize = 8;
const ROWS: usize = 20;

/// Whether an address can cause the bug.
#[inline(always)]
pub fn touches_oam(address: u16) -> bool {
    address >> 8 == 0xFE
}

impl Machine {
    /// The row the screen is reading, unless it is the first, which stays intact.
    fn row_in_danger(&self) -> Option<usize> {
        let s = &self.state.core;
        let dot = self.dot()?;
        let row = dot as usize / 4;
        let searching = s.short_line == 0 && (1..ROWS).contains(&row);
        (searching && s.model == 0 && s.dma_active == 0).then_some(row)
    }

    fn word(&self, row: usize, word: usize) -> u16 {
        let at = ROW * row + 2 * word;
        u16::from_le_bytes([self.state.core.oam[at], self.state.core.oam[at + 1]])
    }

    fn set_first_word(&mut self, row: usize, value: u16) {
        self.state.core.oam[ROW * row..][..2].copy_from_slice(&value.to_le_bytes());
        self.sprite_lines = None;
    }

    /// The CPU writes to this memory or counts a register pair that points there.
    #[cold]
    pub(crate) fn oam_bug_write(&mut self) {
        let Some(row) = self.row_in_danger() else {
            return;
        };
        let [a, b, c] = [
            self.word(row, 0),
            self.word(row - 1, 0),
            self.word(row - 1, 2),
        ];
        self.set_first_word(row, ((a ^ c) & (b ^ c)) ^ c);
        self.copy_rest_of_row(row);
    }

    /// The CPU reads from this memory.
    #[cold]
    pub(crate) fn oam_bug_read(&mut self) {
        let Some(row) = self.row_in_danger() else {
            return;
        };
        let [a, b, c] = [
            self.word(row, 0),
            self.word(row - 1, 0),
            self.word(row - 1, 2),
        ];
        self.set_first_word(row, b | (a & c));
        self.copy_rest_of_row(row);
    }

    /// The CPU reads from it and counts the address in the same cycle.
    #[cold]
    pub(crate) fn oam_bug_read_and_count(&mut self) {
        let Some(row) = self.row_in_danger() else {
            return;
        };
        if (4..ROWS - 1).contains(&row) {
            let [a, b, c] = [row - 2, row - 1, row].map(|row| self.word(row, 0));
            let d = self.word(row - 1, 2);
            self.set_first_word(row - 1, (b & (a | c | d)) | (a & c & d));
            let before = ROW * (row - 1)..ROW * row;
            self.state.core.oam.copy_within(before.clone(), ROW * row);
            self.state.core.oam.copy_within(before, ROW * (row - 2));
        }
        self.oam_bug_read();
    }

    fn copy_rest_of_row(&mut self, row: usize) {
        let rest = ROW * (row - 1) + 2..ROW * row;
        self.state.core.oam.copy_within(rest, ROW * row + 2);
    }
}
