/* Unpacks what `xz` has packed, for the patches that use it inside. Only what xdelta
   makes: one block without a filter. The data comes in pieces, and each ends where a
   chunk of LZMA2 ends. Anything wrong is a RangeError. */

const wrong = text => new RangeError(text);
const LARGEST_WINDOW = 64 << 20;

/* Probabilities of 11 bits, one for each node of a tree with `size` leaves. */
const tree = size => new Uint16Array(size).fill(1024);

export class Xz {
  #data; #at = 0;
  #window = null; #to = 0; #full = 0;      // the last output goes round in it
  #range = 0; #code = 0;
  #state = 0; #back = [0, 0, 0, 0];        // the four last distances
  #done = false;

  /* The next `size` bytes, which are all that is in `data`. */
  read(data, size) {
    [this.#data, this.#at] = [data, 0];
    const out = new Uint8Array(size);
    let made = 0;
    if (!this.#window && size) this.#begin();
    while (made < size) {
      const kind = this.#byte();
      if (!kind) throw wrong("it ends too early");
      const packed = kind >= 128, long = packed ? (kind & 31) << 16 : 0;
      const count = long + this.#two() + 1;
      if (made + count > size) throw wrong("it is longer than it says");
      if (packed) this.#chunk(kind >> 5 & 3, this.#two() + 1, count);
      else {
        if (kind > 2) throw wrong("a chunk of an unknown kind");
        if (kind === 1) this.#full = 0;
        for (let i = 0; i < count; i++) this.#put(this.#byte());
      }
      this.#copyLast(out, made, count);
      made += count;
    }
    return out;
  }

  #byte() {
    if (this.#at >= this.#data.length) throw wrong("it ends too early");
    return this.#data[this.#at++];
  }
  #two() { return this.#byte() << 8 | this.#byte(); }

  #begin() {
    const head = [0xFD, 0x37, 0x7A, 0x58, 0x5A, 0];
    if (!head.every(byte => byte === this.#byte())) throw wrong("it is no xz");
    this.#at += 6;
    const start = this.#at, end = start + 4 * (this.#byte() + 1), flags = this.#byte();
    for (let sizes = (flags >> 6 & 1) + (flags >> 7); sizes; sizes--) while (this.#byte() > 127);
    const [filter, length, bits] = [this.#byte(), this.#byte(), this.#byte()];
    if (flags & 3 || filter !== 0x21 || length !== 1) throw wrong("it uses an unknown filter");
    const size = (2 | bits & 1) * 2 ** ((bits >> 1) + 11);
    if (size > LARGEST_WINDOW) throw wrong("it needs too much memory");
    this.#window = new Uint8Array(size);
    this.#at = end;
  }

  #put(byte) {
    this.#window[this.#to++] = byte;
    if (this.#to === this.#window.length) this.#to = 0;
    this.#full++;
  }
  /* A chunk has 2 MB at most, but the window can be smaller. */
  #copyLast(out, at, count) {
    const window = this.#window, size = window.length;
    if (count > size) throw wrong("a chunk is larger than the window");
    const from = (this.#to - count + size) % size, first = Math.min(count, size - from);
    out.set(window.subarray(from, from + first), at);
    out.set(window.subarray(0, count - first), at + first);
  }

  #reset() {
    this.#state = 0;
    this.#back = [0, 0, 0, 0];
    Object.assign(this, {
      isMatch: tree(12 * 16), isBack: tree(12), isBack0: tree(12), isBack1: tree(12),
      isBack2: tree(12), isLong0: tree(12 * 16), literals: tree(0x300 << this.lc + this.lp),
      slots: Array.from({length: 4}, () => tree(64)), distances: tree(128), aligned: tree(16),
      lengths: [0, 1].map(() => ({choice: tree(2), low: tree(16 * 8), middle: tree(16 * 8),
        high: tree(256)})),
    });
  }

  #chunk(reset, packed, count) {
    if (reset === 3) this.#full = 0;
    if (reset >= 2) {
      const how = this.#byte();
      if (how >= 225) throw wrong("a chunk of an unknown kind");
      const rest = Math.floor(how / 9);
      Object.assign(this, {lc: how % 9, lp: rest % 5, pb: Math.floor(rest / 5)});
      if (this.lc + this.lp > 4) throw wrong("a chunk of an unknown kind");
    }
    if (reset) this.#reset();
    if (!this.literals) throw wrong("it begins in the middle");
    const end = this.#at + packed;
    if (this.#byte()) throw wrong("a chunk is damaged");
    [this.#range, this.#code] = [0xFFFFFFFF, 0];
    for (let i = 0; i < 4; i++) this.#code = (this.#code << 8 | this.#byte()) >>> 0;
    for (const until = this.#full + count; this.#full < until;) this.#step(until);
    if (this.#range < 2 ** 24) this.#shift();
    if (this.#at !== end || this.#code) throw wrong("a chunk is damaged");
  }

  #shift() {
    this.#range = this.#range << 8 >>> 0;
    this.#code = (this.#code << 8 | this.#byte()) >>> 0;
  }
  #bit(odds, at) {
    if (this.#range < 2 ** 24) this.#shift();
    const odd = odds[at], bound = (this.#range >>> 11) * odd;
    if (this.#code < bound) {
      this.#range = bound;
      odds[at] += 2048 - odd >> 5;
      return 0;
    }
    this.#range -= bound;
    this.#code -= bound;
    odds[at] -= odd >> 5;
    return 1;
  }
  #bits(odds, count, from = 0) {
    let node = 1;
    for (let i = 0; i < count; i++) node = node << 1 | this.#bit(odds, from + node);
    return node - (1 << count);
  }
  /* The lowest bit first. */
  #bitsUp(odds, count, from = 0) {
    let node = 1, value = 0;
    for (let i = 0; i < count; i++) {
      const bit = this.#bit(odds, from + node);
      node = node << 1 | bit;
      value |= bit << i;
    }
    return value;
  }
  #plain(count) {
    let value = 0;
    for (let i = 0; i < count; i++) {
      if (this.#range < 2 ** 24) this.#shift();
      this.#range >>>= 1;
      const bit = this.#code >= this.#range;
      if (bit) this.#code -= this.#range;
      value = value * 2 + bit;
    }
    return value;
  }

  #before(distance) {
    if (distance >= this.#full || distance >= this.#window.length)
      throw wrong("it copies from nowhere");
    const at = this.#to - distance - 1;
    return this.#window[at < 0 ? at + this.#window.length : at];
  }

  /* One byte, or a copy of earlier ones. */
  #step(until) {
    const place = this.#full & (1 << this.pb) - 1, state = this.#state, back = this.#back;
    if (!this.#bit(this.isMatch, state * 16 + place)) return this.#literal();
    let length;
    if (!this.#bit(this.isBack, state)) {
      length = this.#length(this.lengths[0], place);
      back.pop();
      back.unshift(this.#distance(length));
      this.#state = state < 7 ? 7 : 10;
    } else {
      let which = 0;
      if (!this.#bit(this.isBack0, state)) {
        if (!this.#bit(this.isLong0, state * 16 + place)) {
          this.#state = state < 7 ? 9 : 11;
          return this.#put(this.#before(back[0]));
        }
      } else which = !this.#bit(this.isBack1, state) ? 1 : 2 + this.#bit(this.isBack2, state);
      back.unshift(...back.splice(which, 1));
      length = this.#length(this.lengths[1], place);
      this.#state = state < 7 ? 8 : 11;
    }
    if (this.#full + length > until) throw wrong("a chunk is damaged");
    while (length--) this.#put(this.#before(back[0]));
  }
  #literal() {
    const before = this.#full ? this.#before(0) : 0, state = this.#state;
    const place = (this.#full & (1 << this.lp) - 1) << this.lc | before >> 8 - this.lc;
    const from = 0x300 * place;
    let node = 1;
    if (state >= 7) {
      // After a copy: how the byte differs from the one that would have come next in it.
      let match = this.#before(this.#back[0]);
      while (node < 256) {
        const wanted = match >> 7 & 1;
        const bit = this.#bit(this.literals, from + (1 + wanted << 8) + node);
        match <<= 1;
        node = node << 1 | bit;
        if (bit !== wanted) break;
      }
    }
    while (node < 256) node = node << 1 | this.#bit(this.literals, from + node);
    this.#put(node & 255);
    this.#state = state < 4 ? 0 : state < 10 ? state - 3 : state - 6;
  }
  #length({choice, low, middle, high}, place) {
    if (!this.#bit(choice, 0)) return 2 + this.#bits(low, 3, place * 8);
    if (!this.#bit(choice, 1)) return 10 + this.#bits(middle, 3, place * 8);
    return 18 + this.#bits(high, 8);
  }
  #distance(length) {
    const slot = this.#bits(this.slots[Math.min(length, 5) - 2], 6);
    if (slot < 4) return slot;
    const count = (slot >> 1) - 1, start = (2 | slot & 1) * 2 ** count;
    if (slot < 14) return start + this.#bitsUp(this.distances, count, start - slot);
    return start + this.#plain(count - 4) * 16 + this.#bitsUp(this.aligned, 4);
  }
}
