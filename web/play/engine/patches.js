/* Fan-made versions of games: patch files for the visitor's own copy. IPS, UPS, BPS and
   VCDIFF (xdelta) are read here.

   A patch comes from somebody else, so nothing in it is believed: every offset is
   checked, and the result may not be larger than a real cartridge. The original is only
   read, and stays in its file, as a game and its patched copy may be too much for the
   memory of a phone. */

import {Xz} from "./lzma.js";
import {adler32, crc32} from "./sums.js";

export const LARGEST = {GB: 16 << 20, GBA: 64 << 20, DS: 512 << 20};   // bytes of a result
const LARGEST_PATCH = 512 << 20;
const MOST_WORK = 2 ** 30;   // bytes that an IPS patch may write, which has 24 bits for a place

/* This patch cannot be used. The message is for the player. */
export class BadPatch extends Error {}
const damaged = text => new BadPatch(`This patch is damaged: ${text}.`);
const TOO_EARLY = "it ends too early", FROM_NOWHERE = "it copies from nowhere";
const PAST_END = "it reads past the end of the original", TOO_MUCH = "it makes more than it says";

/* The original. `read` returns a part of the file at once. A few parts are kept, as
   patches mostly copy small pieces that lie side by side. */
const PART = 1 << 20, PARTS = 16;
export class Source {
  #parts = new Map();
  constructor(size, read) { Object.assign(this, {size, read}); }

  copy(at, length, target, to) {
    while (length > 0) {
      const number = Math.floor(at / PART), from = at % PART;
      const part = this.#part(number), count = Math.min(length, part.length - from);
      if (count < 1) throw new Error("the file has become shorter");
      target.set(from || count < part.length ? part.subarray(from, from + count) : part, to);
      [at, to, length] = [at + count, to + count, length - count];
    }
  }
  #part(number) {
    let part = this.#parts.get(number);
    if (part && number === this.last) return part;
    this.#parts.delete(number);
    part ??= this.read(number * PART, Math.min(PART, this.size - number * PART));
    this.#parts.set(this.last = number, part);
    if (this.#parts.size > PARTS) this.#parts.delete(this.#parts.keys().next().value);
    return part;
  }
  crc() {
    let sum = 0;
    for (let at = 0; at < this.size; at += PART)
      sum = crc32(this.read(at, Math.min(PART, this.size - at)), sum);
    return sum;
  }
}

/* Bytes one after the other. */
class Reader {
  constructor(data, at = 0, end = data.length) { Object.assign(this, {data, at, end}); }
  get left() { return this.end - this.at; }
  byte() {
    if (this.at >= this.end) throw damaged(TOO_EARLY);
    return this.data[this.at++];
  }
  take(count) {
    if (count > this.left) throw damaged(TOO_EARLY);
    return this.data.subarray(this.at, this.at += count);
  }
  big(count) {   // a number of so many bytes, the highest first
    return this.take(count).reduce((sum, byte) => sum * 256 + byte, 0);
  }
  /* As in UPS and BPS: seven bits at a time, the lowest first. */
  beat() {
    let value = 0;
    for (let place = 1; place < 2 ** 49; value += place) {
      const byte = this.byte();
      value += (byte & 127) * place;
      if (byte & 128) return value;
      place *= 128;
    }
    throw damaged("a number is too long");
  }
  /* As in VCDIFF: seven bits at a time, the highest first. */
  number() {
    let value = 0;
    while (value < 2 ** 45) {
      const byte = this.byte();
      value = value * 128 + (byte & 127);
      if (!(byte & 128)) return value;
    }
    throw damaged("a number is too long");
  }
}

const MARKS = {IPS: [80, 65, 84, 67, 72], UPS: [85, 80, 83, 49], BPS: [66, 80, 83, 49],
  VCDIFF: [0xD6, 0xC3, 0xC4]};

/* The patched game. `room` gives the memory for it, when its size is known. `warning` is
   what the format could not check. */
export function applyPatch(patch, source, room, most) {
  if (patch.length > LARGEST_PATCH) throw new BadPatch("This patch is far too large.");
  const kind = Object.keys(MARKS).find(kind => MARKS[kind].every((byte, at) => patch[at] === byte));
  if (!kind)
    throw new BadPatch("This patch is damaged, or it is no IPS, UPS, BPS or xdelta file.");
  const roomFor = size => {
    if (size > most)
      throw new BadPatch(`This patch makes a game of more than ${most >> 20} MB, which cannot be `
        + "right.");
    return room(size);
  };
  return {IPS: ips, UPS: ups, BPS: bps, VCDIFF: vcdiff}[kind](patch, source, roomFor);
}

const UNCHECKED = kind => `A patch of this kind (${kind}) does not say which game it is for. If `
  + "the game does not start or looks wrong, the patch needs another version of it.";

/* ---- IPS: pieces to be put at an offset ---- */

function ips(patch, source, room) {
  const read = new Reader(patch, 5), pieces = [];
  let size = source.size, work = 0;
  for (;;) {
    const place = read.big(3);
    // The end mark could also be an offset, if more follows.
    if (place === 0x454F46 && (read.left === 0 || read.left === 3)) break;
    let count = read.big(2), at = -1, value = 0;
    if (count) {
      at = read.at;
      read.take(count);
    } else [count, value] = [read.big(2), read.byte()];
    pieces.push({place, count, at, value});
    size = Math.max(size, place + count);
    if ((work += count) > MOST_WORK)
      throw damaged("it writes the same places again and again");
  }
  const end = read.left ? Math.min(size, read.big(3)) : size;
  let data = room(size);
  source.copy(0, source.size, data, 0);
  for (const {place, count, at, value} of pieces) {
    if (at < 0) data.fill(value, place, place + count);
    else data.set(patch.subarray(at, at + count), place);
  }
  if (end < size) {   // seldom, and only for small games
    const kept = data.slice(0, end);
    data = room(end);
    data.set(kept);
  }
  return {data, warning: UNCHECKED("IPS")};
}

/* ---- UPS and BPS know the checksums of the original, the result and themselves ---- */

const hex = sum => sum.toString(16).toUpperCase().padStart(8, "0");
const word = (bytes, at) => new DataView(bytes.buffer, bytes.byteOffset).getUint32(at, true);

/* Compares the original and returns the checksum that the result must have. */
function check(patch, source, size) {
  const end = patch.length - 12, crc = word(patch, end), found = source.crc();
  if (size !== source.size || crc !== found)
    throw new BadPatch("This patch needs another version of the game: it expects CRC32 "
      + `${hex(crc)} (${size.toLocaleString("en")} bytes), yours is ${hex(found)} `
      + `(${source.size.toLocaleString("en")} bytes).`);
  return word(patch, end + 4);
}
function whole(patch) {
  const end = patch.length - 4;
  if (end < 14 || crc32(patch.subarray(0, end)) !== word(patch, end))
    throw damaged("its checksum is wrong. Get it again");
  return new Reader(patch, 4, end - 8);
}
function finish(data, crc) {
  if (crc32(data) !== crc) throw damaged("the patched game is not what it should be");
  return {data, warning: null};
}

/* Where the games differ, both are mixed with exclusive or. */
function ups(patch, source, room) {
  const read = whole(patch), size = read.beat(), target = read.beat();
  const crc = check(patch, source, size), data = room(target);
  source.copy(0, Math.min(size, target), data, 0);
  for (let at = 0; read.left; at++) {
    at += read.beat();
    // A longer original goes on after the end of the result.
    for (let byte; (byte = read.byte()); at++) if (at < target) data[at] ^= byte;
  }
  return finish(data, crc);
}

/* The result from its beginning to its end, copied from three places. */
function bps(patch, source, room) {
  const read = whole(patch), size = read.beat(), target = read.beat();
  const crc = check(patch, source, size), data = room(target);
  read.take(read.beat());   // notes of its maker
  let at = 0, fromSource = 0, fromResult = 0;
  while (read.left) {
    const action = read.beat(), what = action % 4, count = Math.floor(action / 4) + 1;
    if (at + count > target) throw damaged(TOO_MUCH);
    if (what === 1) data.set(read.take(count), at);
    else if (what === 0) {
      if (at + count > size) throw damaged(PAST_END);
      source.copy(at, count, data, at);
    } else {
      const jump = read.beat(), by = (jump % 2 ? -1 : 1) * Math.floor(jump / 2);
      if (what === 2) {
        fromSource += by;
        if (fromSource < 0 || fromSource + count > size) throw damaged(PAST_END);
        source.copy(fromSource, count, data, at);
        fromSource += count;
      } else {
        fromResult += by;
        if (fromResult < 0 || fromResult >= at) throw damaged(FROM_NOWHERE);
        repeat(data, fromResult, count, at);
        fromResult += count;
      }
    }
    at += count;
  }
  return finish(data, crc);
}

/* Copy from the result itself, also what is only being written by this copy. */
function repeat(data, from, count, to) {
  if (from + count <= to) data.copyWithin(to, from, from + count);
  else for (let i = 0; i < count; i++) data[to + i] = data[from + i];
}

/* ---- VCDIFF, RFC 3284 ---- */

const [ADD, RUN, COPY] = [1, 2, 3], NEAR = 4, SAME = 3;
const COMPRESSORS = {1: "DJW", 2: "LZMA", 16: "FGK"};

/* What each of the 256 codes means: one or two of [what, size, mode]. Size 0 stands for
   one that is given separately. Section 5.6. */
const CODES = [[[RUN, 0, 0]]];
for (let size = 0; size < 18; size++) CODES.push([[ADD, size, 0]]);
for (let mode = 0; mode < 9; mode++)
  for (let size = 3; size < 19; size++) CODES.push([[COPY, size === 3 ? 0 : size, mode]]);
for (let mode = 0; mode < 9; mode++)
  for (let add = 1; add < 5; add++)
    for (let copy = 4; copy < (mode < 6 ? 7 : 5); copy++)
      CODES.push([[ADD, add, 0], [COPY, copy, mode]]);
for (let mode = 0; mode < 9; mode++) CODES.push([[COPY, 4, mode], [ADD, 1, 0]]);

function vcdiff(patch, source, room) {
  const windows = allWindows(patch), size = windows.reduce((sum, {target}) => sum + target, 0);
  const data = room(size), sections = {};
  let at = 0, checked = true;
  for (const window of windows) {
    // It copies from a piece of the original, or of the result so far.
    if (window.base + window.length > (window.flags & 1 ? source.size : at))
      throw new BadPatch("This patch needs another version of the game: it reads past the end of "
        + "yours.");
    const parts = ["data", "codes", "places"].map((name, bit) => {
      if (!(window.packed >> bit & 1)) return new Reader(window[name]);
      sections[name] ??= new Section(window.compressor);
      return sections[name].read(window[name]);
    });
    instructions(...parts, window, source, data, at);
    if (window.adler === null) checked = false;
    else if (adler32(data.subarray(at, at + window.target)) !== window.adler)
      throw new BadPatch("This patch needs another version of the game, or it is damaged: a "
        + "checksum in it does not fit yours.");
    at += window.target;
  }
  return {data, warning: checked ? null : UNCHECKED("xdelta without checksums")};
}

/* What a file says about its windows. Nothing in them is read yet. */
function allWindows(patch) {
  const read = new Reader(patch, 3), windows = [];
  if (read.byte()) throw new BadPatch("This patch has a version of VCDIFF that is not known.");
  const file = read.byte(), compressor = file & 1 ? read.byte() : null;
  if (file & 2)
    throw new BadPatch("This patch has its own table of codes, which is not supported.");
  if (file & 4) read.take(read.number());
  while (read.left) {
    const flags = read.byte(), window = {flags, compressor, length: 0, base: 0, adler: null};
    if (flags & 3) [window.length, window.base] = [read.number(), read.number()];
    const size = read.number(), end = read.at + size;
    window.target = read.number();
    window.packed = read.byte();
    const sizes = [read.number(), read.number(), read.number()];
    if (flags & 4) window.adler = read.big(4);
    if (read.at + sizes[0] + sizes[1] + sizes[2] !== end)
      throw damaged("the sizes in it do not fit together");
    [window.data, window.codes, window.places] = sizes.map(size => read.take(size));
    windows.push(window);
  }
  return windows;
}

/* One of the three streams of a file. LZMA goes on from window to window. */
class Section {
  constructor(compressor) {
    if (compressor !== 2)
      throw new BadPatch(`This patch is compressed with ${COMPRESSORS[compressor]
        ?? `number ${compressor}`}, which this player cannot read. Ask its maker for one without `
        + "secondary compression, made with `xdelta3 -S none`.");
    this.stream = new Xz();
  }
  read(packed) {
    const read = new Reader(packed), size = read.number();
    if (size > LARGEST_PATCH) throw damaged("a part of it is too large");
    try {
      return new Reader(this.stream.read(packed.subarray(read.at), size));
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
      throw damaged(`a part of it cannot be unpacked (${error.message})`);
    }
  }
}

function instructions(add, codes, places, window, source, data, start) {
  const {target, length, base, flags} = window, near = [0, 0, 0, 0];
  const same = new Float64Array(SAME * 256);
  let made = 0, turn = 0;
  while (codes.left) {
    for (const [what, given, mode] of CODES[codes.byte()]) {
      const size = given || codes.number(), to = start + made;
      if (made + size > target) throw damaged(TOO_MUCH);
      made += size;
      if (what === ADD) {
        data.set(add.take(size), to);
        continue;
      }
      if (what === RUN) {
        data.fill(add.byte(), to, to + size);
        continue;
      }
      const here = length + made - size;
      let at;
      if (mode === 0) at = places.number();
      else if (mode === 1) at = here - places.number();
      else if (mode < 2 + NEAR) at = near[mode - 2] + places.number();
      else at = same[(mode - 2 - NEAR) * 256 + places.byte()];
      if (at < 0 || at >= here) throw damaged(FROM_NOWHERE);
      near[turn] = same[at % (SAME * 256)] = at;
      turn = (turn + 1) % NEAR;
      // The place is in the piece of the original, then in what this window has made.
      const first = Math.max(0, Math.min(size, length - at));
      if (first && flags & 1) source.copy(base + at, first, data, to);
      else if (first) data.copyWithin(to, base + at, base + at + first);
      if (size > first) repeat(data, start + at + first - length, size - first, to + first);
    }
  }
  if (made !== target) throw damaged("it makes less than it says");
}
