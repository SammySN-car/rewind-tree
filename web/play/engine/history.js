/* The last minutes of a game: machine states, and which keys were pressed is known
   elsewhere. This runs in a worker of its own, so that the game goes on at an even pace.

   A state is kept as its difference from the one before, in pages of 256 bytes. That
   works the same way forwards and backwards, so only the newest state is kept whole.
   Work is done in the order it was asked for. States travel as whole buffers that are
   handed over and given back, and are zero after the end of the state. */

import {CHORES, through} from "./pictures.js";
import {reason} from "./words.js";

const PAGE = 256;
const pages = length => Math.ceil(length / PAGE);
const words = buffer => new Uint32Array(buffer);
const packed = data => through(new CompressionStream("deflate-raw"), data);
const unpacked = data => through(new DecompressionStream("deflate-raw"), data);

/* A buffer with room for so many pages, with the same content. */
function fit(buffer, count) {
  if (buffer.byteLength >= count * PAGE) return buffer;
  const larger = new ArrayBuffer(Math.ceil(count * PAGE / 65536) * 65536);
  new Uint8Array(larger).set(new Uint8Array(buffer));
  return larger;
}

async function difference(before, after, count) {
  const [a, b] = [words(before), words(after)], unlike = [], step = PAGE / 4;
  for (let page = 0, at = 0; page < count; page++, at += step) {
    let i = 0;
    while (i < step && a[at + i] === b[at + i]) i++;
    if (i < step) unlike.push(page);
  }
  const mixed = new Uint32Array(unlike.length * step);
  unlike.forEach((page, index) => {
    for (let i = 0; i < step; i++)
      mixed[index * step + i] = a[page * step + i] ^ b[page * step + i];
  });
  return {pages: Uint32Array.from(unlike), changes: await packed(mixed)};
}
/* Turn a state into the one after it, or that one back into the first. */
async function apply(buffer, {pages, changes}) {
  const state = words(buffer), mixed = words((await unpacked(changes)).buffer), step = PAGE / 4;
  pages.forEach((page, index) => {
    for (let i = 0; i < step; i++) state[page * step + i] ^= mixed[index * step + i];
  });
}
const sizeOf = ({pages, changes}) => pages.byteLength + changes.byteLength;
const NOTHING = {pages: new Uint32Array(), changes: null};

export class History {
  constructor(mostBytes, mostFrames) {
    Object.assign(this, {mostBytes, mostFrames, entries: [], bytes: 0, newest: null, here: null,
      at: -1});   // `here` is the state of entry number `at`
  }
  get oldest() { return this.entries[0].frame; }

  /* An entry has a frame, the length of its state, whether it is a `jump`, which means that
     it did not grow from the one before, and the difference from that one. */
  async add(frame, buffer, length, jump) {
    const last = this.entries.at(-1);
    let free = buffer;
    if (!last) this.entries.push({frame, length, jump: true, ...NOTHING});
    else if (last.frame < frame) {
      const count = Math.max(pages(length), pages(last.length));
      free = this.newest = fit(this.newest, count);
      buffer = fit(buffer, count);
      const changed = await difference(this.newest, buffer, count);
      this.entries.push({frame, length, jump, ...changed});
      this.bytes += sizeOf(changed);
    }
    if (last?.frame !== frame) this.newest = buffer;
    while (this.entries.length > 2 && (this.bytes > this.mostBytes
      || frame - this.entries[1].frame >= this.mostFrames)) this.#dropOldest();
    const {bytes, oldest} = this;
    return {bytes, oldest, free: free === this.newest ? null : free};
  }
  #dropOldest() {
    this.entries.shift();
    const [first] = this.entries;   // nothing comes before it now
    this.bytes -= sizeOf(first);
    Object.assign(first, NOTHING, {jump: true});
    this.at--;
  }

  /* Forget everything after a frame. */
  async cut(frame) {
    const keep = Math.max(1, this.#before(frame) + 1);
    if (keep < this.entries.length) {
      await this.#go(keep - 1);
      [this.newest, this.here, this.at] = [this.here, null, -1];
      for (const entry of this.entries.splice(keep)) this.bytes -= sizeOf(entry);
    }
    return {bytes: this.bytes, oldest: this.oldest};
  }

  /* The last entry up to a frame. */
  #before(frame) {
    let [low, high] = [0, this.entries.length];
    while (low < high) {
      const middle = low + high >> 1;
      if (this.entries[middle].frame <= frame) low = middle + 1;
      else high = middle;
    }
    return low - 1;
  }
  /* Bring `here` to an entry, from there or from the newest. */
  async #go(index) {
    const end = this.entries.length - 1;
    const count = this.entries.reduce((most, {length}) => Math.max(most, pages(length)), 0);
    if (this.at < 0 || end - index < Math.abs(this.at - index)) {
      this.here = fit(this.here ?? new ArrayBuffer(0), Math.max(count, this.newest.byteLength / PAGE));
      new Uint8Array(this.here).fill(0).set(new Uint8Array(this.newest));
      this.at = end;
    }
    this.here = fit(this.here, count);
    while (this.at > index) await apply(this.here, this.entries[this.at--]);
    while (this.at < index) await apply(this.here, this.entries[++this.at]);
  }
  async #start(index, last) {
    await this.#go(index);
    const {frame, length} = this.entries[index];
    return {frame, last, state: new Uint8Array(this.here.slice(0, length))};
  }

  /* How to play the frames before this one again: a state, its frame and the last frame to
     play up to. Null at the oldest. */
  async before(frame) {
    for (let last = frame - 1; last > this.oldest; last--) {
      const start = this.#plan(last);
      if (start !== null) return this.#start(start, last);
    }
    return null;
  }
  /* The same to get to one frame. If that is a jump, the state itself is all there is. */
  reach(frame) {
    frame = Math.max(frame, this.oldest);
    return this.#start(this.#plan(frame) ?? this.#before(frame), frame);
  }
  #plan(last) {
    let index = this.#before(last);
    if (this.entries[index].frame === last && !this.entries[index].jump) index--;
    return this.entries[index].frame < last ? index : null;
  }
}

/* ---- the worker ---- */

let history = null;
const DO = {
  begin: ({mostBytes, mostFrames}) => { history = new History(mostBytes, mostFrames); },
  add: ({frame, buffer, length, jump}) => history.add(frame, buffer, length, jump),
  cut: ({frame}) => history.cut(frame),
  before: ({frame}) => history.before(frame),
  reach: ({frame}) => history.reach(frame),
  ...CHORES,
};
let last = Promise.resolve();
if (globalThis.WorkerGlobalScope) {
  onmessage = ({data}) => {
    if (data === "ping") return postMessage("pong");   // also while something is going on
    last = last.then(async () => {
      try {
        const value = await DO[data.what](data);
        const moved = [value?.free, value?.state?.buffer, value?.buffer]
          .filter(buffer => buffer instanceof ArrayBuffer);
        postMessage({id: data.id, value}, moved);
      } catch (error) {
        postMessage({id: data.id, error: reason(error, "the browser could not do it")});
      }
    });
  };
}
