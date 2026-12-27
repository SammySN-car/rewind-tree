/* A WASM-4 game is WebAssembly itself, so the browser runs it, and not an emulator. It gets
   64 KB of memory and the functions of its console, which are in `../cores/wasm4.wasm`, and
   nothing else. That one has a copy of the memory, so it only knows what is copied here.

   A part of a game's state may be in variables outside of its memory, which only the game
   itself can reach. So they are given names before it starts, as the console's own page does. */

const MARK = "\0variable ";   // no game has a name like this
const SECTION = {imports: 2, globals: 6, exports: 7};
const KIND = {function: 0, table: 1, memory: 2, global: 3};
const COUNTS = 5;            // bytes that are enough for any count
const SEEN = 160 + 160 * 160 / 4;   // what the console and the game share, picture and all

class Reader {
  constructor(bytes, at = 0) { Object.assign(this, {bytes, at}); }
  byte() {
    if (this.at >= this.bytes.length) throw new Error("this game is damaged: its end is missing");
    return this.bytes[this.at++];
  }
  count() {
    let value = 0, shift = 0, byte;
    do {
      if (shift >= 7 * COUNTS) throw new Error("this game is damaged");
      byte = this.byte();
      value += (byte & 127) * 2 ** shift;
      shift += 7;
    } while (byte & 128);
    return value;
  }
  skip(count) { this.at += count; }
  name() { this.skip(this.count()); }
  limits() {
    const flags = this.byte();
    this.count();
    if (flags & 1) this.count();
  }
  /* An expression that gives a variable its first value. */
  value() {
    for (;;) {
      const code = this.byte();
      if (code === 0x0B) return;
      if (code === 0x41 || code === 0x42 || code === 0x23) while (this.byte() & 128);
      else if (code === 0x43) this.skip(4);
      else if (code === 0x44) this.skip(8);
      else throw new Error("this game uses something that is not known here");
    }
  }
}
const count = value => {
  const bytes = [];
  do bytes.push(value & 127 | (value > 127 ? 128 : 0)); while (value >>>= 7);
  return bytes;
};
const section = (id, body) => [id, ...count(body.length), ...body];

/* The same game, but its changeable variables have names. */
export function prepared(bytes) {
  const file = new Reader(bytes, 8), parts = [], names = [];
  let imported = 0, exported = [0, []];
  while (file.at < bytes.length) {
    const start = file.at, id = file.byte(), size = file.count(), from = file.at;
    const end = from + size, read = new Reader(bytes.subarray(0, end), from);
    if (end > bytes.length) throw new Error("this game is damaged: its end is missing");
    if (id === SECTION.imports) {
      for (let left = read.count(); left--;) {
        read.name();
        read.name();
        const kind = read.byte();
        if (kind === KIND.function) read.count();
        else if (kind === KIND.table) read.byte(), read.limits();
        else if (kind === KIND.memory) read.limits();
        else if (kind === KIND.global) read.skip(2), imported++;
        else throw new Error("this game uses something that is not known here");
      }
    } else if (id === SECTION.globals) {
      for (let left = read.count(), i = imported; left--; i++) {
        read.byte();
        if (read.byte()) names.push(i);
        read.value();
      }
    } else if (id === SECTION.exports) {
      exported = [read.count(), bytes.subarray(read.at, end)];
    }
    if (id !== SECTION.exports) parts.push([id, bytes.subarray(start, end)]);
    file.at = end;
  }
  const more = names.flatMap(i => {
    const name = [...new TextEncoder().encode(MARK + i)];
    return [...count(name.length), ...name, KIND.global, ...count(i)];
  });
  const list = section(SECTION.exports, [...count(exported[0] + names.length), ...exported[1],
    ...more]);
  // Before the first part that has to come after it. Parts called 0 may be anywhere.
  const place = parts.findIndex(([id]) => id > SECTION.exports);
  parts.splice(place < 0 ? parts.length : place, 0, [SECTION.exports, list]);
  const all = new Uint8Array(parts.reduce((sum, [, part]) => sum + part.length, 8));
  all.set(bytes.subarray(0, 8));
  parts.reduce((at, [, part]) => (all.set(part, at), at + part.length), 8);
  return all;
}

/* What `../cores/wasm4.wasm` asks of the page. `core` returns what that one exports. While `blind`
   returns true nothing is drawn, which is faster, but not for games that look at their picture. */
export function cartFor(core, blind = () => false) {
  let game = {}, variables = [], memory, own, shown, copy, copyShown;
  /* The copy is somewhere else when the memory of the console has grown. */
  const look = () => {
    if (copy?.length) return;
    copy = new Uint8Array(core().memory.buffer, core().cart_memory() >>> 0, 1 << 16);
    copyShown = copy.subarray(0, SEEN);
  };
  const at = place => new DataView(core().memory.buffer, place >>> 0);

  /* Both see the same from `start` to `end`, whatever nonsense a game asks for. */
  const give = (start, end) => {
    if (!(start >= 0 && end <= own.length && start <= end)) [start, end] = [0, own.length];
    if (end - start < 64) for (let i = start; i < end; i++) copy[i] = own[i];
    else copy.set(own.subarray(start, end), start);
  };
  /* A function that draws, with what it reads besides the picture. */
  const draws = (name, reads) => (...values) => {
    if (blind()) return;
    look();
    copyShown.set(shown);
    reads?.(...values);
    core()[`cart_${name}`](...values);
    shown.set(copyShown);
  };
  const sprite = (from, x, y, width, height, left, top, line, flags) => {
    const dots = flags & 1 ? 4 : 8;   // in a byte
    give((from >>> 0) + Math.floor((top * line + left) / dots),
      (from >>> 0) + Math.ceil(((top + height - 1) * line + left + width) / dots));
  };
  const words = (from, length) => give(from >>> 0, (from >>> 0) + length);
  const ignore = () => {};   // messages for the maker of a game
  const functions = {
    blit: draws("blit", (from, x, y, width, height, flags) =>
      sprite(from, x, y, width, height, 0, 0, width, flags)),
    blitSub: draws("blitSub", sprite),
    line: draws("line"), hline: draws("hline"), vline: draws("vline"),
    oval: draws("oval"), rect: draws("rect"),
    text: draws("text", from => give(from >>> 0, own.indexOf(0, from >>> 0) + 1)),
    textUtf8: draws("textUtf8", words), textUtf16: draws("textUtf16", words),
    tone: (...values) => core().cart_tone(...values),
    diskr(to, size) {
      look();
      const length = core().cart_diskr(to, size);
      own.set(copy.subarray(to >>> 0, (to >>> 0) + length), to >>> 0);
      return length;
    },
    diskw(from, size) {
      look();
      words(from, size);
      return core().cart_diskw(from, size);
    },
    trace: ignore, traceUtf8: ignore, traceUtf16: ignore, tracef: ignore,
  };
  return {
    load(place, length) {
      const bytes = new Uint8Array(core().memory.buffer, place >>> 0, length).slice();
      const module = new WebAssembly.Module(prepared(bytes));
      memory = new WebAssembly.Memory({initial: 1, maximum: 1});
      own = new Uint8Array(memory.buffer);
      shown = own.subarray(0, SEEN);
      look();
      own.set(copy);
      game = new WebAssembly.Instance(module, {env: {...functions, memory}}).exports;
      variables = Object.keys(game).filter(name => name.startsWith(MARK))
        .map(name => game[name]);
      game._start?.();
      game._initialize?.();
      look();
      copy.set(own);
      return variables.length;
    },
    start() {
      game.start?.();
      look();
      copy.set(own);
    },
    update() {   // the console has the buttons, and has cleared the picture
      look();
      shown.set(copyShown);
      game.update?.();
      look();
      copy.set(own);
    },
    // Whole numbers of 64 bits are of another type in JavaScript than all others.
    save(place) {
      const to = at(place);
      variables.forEach(({value}, i) => typeof value === "bigint"
        ? to.setBigInt64(8 * i, value, true) : to.setFloat64(8 * i, value, true));
    },
    restore(place) {
      look();
      own.set(copy);
      const from = at(place);
      variables.forEach((variable, i) => {
        variable.value = typeof variable.value === "bigint"
          ? from.getBigInt64(8 * i, true) : from.getFloat64(8 * i, true);
      });
    },
  };
}
