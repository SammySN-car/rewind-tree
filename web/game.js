/* The emulator, the game "Libbet and the Magic Floor" on it, and a history that can
   go back to any frame. Nothing here touches the page. */

const [FLOOR_MAP, WIDTH, CURSOR_X, CURSOR_Y] = [0xC4A8, 0xC4E8, 0xC4EA, 0xC4EB];
const [MAX_SCORE, CUR_SCORE, CUR_FLOOR] = [0xC4EC, 0xC4ED, 0xC57F];
const [EXIT_X, EXIT_OPEN] = [0xC4EE, 0xC4EF];
const [ROLL_FRAME, NEW_FLOOR_CODE] = [0xC599, 0x156B];
const HOLE = 0x04, ON_EXIT = 0xFF, NO_TILE = 0xFF;
const READY = new Set([0, 10, 11, 21, 22, 33, 34]);  // Libbet stands still
const FALLING = f => f >= 23 && f < 33, FALL_FRAMES = 14, STEP_LIMIT = 400;

export const FLOORS = ["2x2", "2x7", "4x4", "6x4", "6x6", "8x6"];
export const BUTTON = {right: 1, left: 2, up: 4, down: 8, a: 16, b: 32, start: 128};
const STEPS = {right: [1, 0], left: [-1, 0], up: [0, -1], down: [0, 1]};
/* The eight moves, in the order Python's env.py has them. */
export const ACTIONS = [0, BUTTON.a].flatMap(jump =>
  [BUTTON.right, BUTTON.left, BUTTON.up, BUTTON.down].map(way => way | jump));
export const FRAMES_PER_SECOND = 4194304 / 70224;
export const SCREEN = [160, 144];

/* The Rust core. `wasm` is a compiled module, so many games can share it. */
class Machine {
  constructor(wasm, rom) {
    this.core = new WebAssembly.Instance(wasm, {}).exports;
    // Pages added here belong to this file. Rust asks for its own.
    const pages = bytes => this.core.memory.grow(Math.ceil(bytes / 65536)) * 65536;
    const at = pages(rom.length);
    new Uint8Array(this.core.memory.buffer).set(rom, at);
    this.handle = this.core.rgb_new(at, rom.length, 0, 0);
    if (!this.handle) throw new Error("the emulator cannot run this ROM");
    this.words = this.core.rgb_state_len(this.handle) / 4;
    this.stateAt = this.core.rgb_state(this.handle);
    this.incoming = pages(4 * this.words);
    this.pages = pages;
    this.rate = this.room = 0;
  }
  run(frames, held, draw) { this.core.rgb_run(this.handle, frames, held, draw); }
  peek(address) { return this.core.rgb_peek(this.handle, address); }
  /* The whole machine, in place: copy it to save it. */
  state() { return new Uint32Array(this.core.memory.buffer, this.stateAt, this.words); }
  load(state) {
    new Uint32Array(this.core.memory.buffer, this.incoming, this.words).set(state);
    if (!this.core.rgb_load(this.handle, this.incoming, 4 * this.words))
      throw new Error("the emulator refused a saved moment");
  }
  /* Make sound from now on, or none with a rate of 0. The game never notices. */
  listen(rate) {
    if (rate !== this.rate) this.core.rgb_set_sound(this.handle, this.rate = rate);
  }
  /* The sound since the last call: whole numbers, left and right in turn. */
  samples() {
    const count = this.core.rgb_samples(this.handle, 0, 0);
    if (count > this.room) {
      this.samplesAt = this.pages(2 * count);
      this.room = count;
    }
    if (count) this.core.rgb_samples(this.handle, this.samplesAt, count);
    return new Int16Array(this.core.memory.buffer, this.samplesAt, count).slice();
  }
  /* One byte per pixel, 0 (lightest) to 3. */
  screen() {
    const [w, h] = SCREEN, at = this.core.rgb_screen(this.handle);
    return new Uint8Array(this.core.memory.buffer, at, w * h).slice();
  }
}

/* Frames played one after another without a rewind between them. */
class Stretch {
  constructor(parent, start) {
    this.parent = parent;
    this.start = this.end = start;
    this.held = new Uint8Array(64);  // the buttons of each frame
    this.saves = new Map();          // time -> what differs from the first moment
  }
  push(held) {
    const n = this.end++ - this.start;
    if (n === this.held.length) {
      const longer = new Uint8Array(2 * n);
      longer.set(this.held);
      this.held = longer;
    }
    this.held[n] = held;
  }
}

/* Everything that was ever played, as branches. A moment is a stretch and a time in
   frames since the start of the floor. The emulator always repeats itself exactly, so
   the buttons are enough to get any frame back; the small saves twice a second only
   keep that quick. */
export const SAVE_EVERY = 30;
const saveBefore = time => Math.floor(time / SAVE_EVERY) * SAVE_EVERY;
const SOUND_BLOCK = 12;      // frames whose sound is made together when going back
export class Timeline {
  constructor(machine) {
    this.machine = machine;
    this.first = machine.state().slice();
    this.stretch = new Stretch(null, 0);
    this.time = 0;
    this.picture = this.firstPicture = machine.screen();
  }

  here() { return {stretch: this.stretch, time: this.time}; }

  /* Play a frame. With a `rate`, `machine.samples()` then has its sound. */
  play(held, draw = false, rate = 0) {
    if (this.time < this.stretch.end) this.stretch = new Stretch(this.stretch, this.time);
    this.machine.listen(rate);
    this.machine.run(1, held, draw);
    this.stretch.push(held);
    this.time++;
    if (this.time % SAVE_EVERY === 0) this.stretch.saves.set(this.time, this.#save());
    if (draw) this.picture = this.machine.screen();
  }

  /* Go to a moment, which may be earlier than its stretch, and draw it. */
  goTo({stretch, time}) {
    while (stretch.parent && time <= stretch.start) stretch = stretch.parent;
    this.stretch = stretch;
    this.time = time;
    this.machine.listen(0);
    // A picture needs the frame that leads to it, so start before this moment.
    const held = this.#load(Math.max(0, saveBefore(time - 1)));
    held.forEach((buttons, i) => this.machine.run(1, buttons, i === held.length - 1));
    this.picture = time ? this.machine.screen() : this.firstPicture;
  }

  /* The sound of each frame after `time` up to now, last frame first. `known` keeps
     what one rewind has made so far. This leaves the machine at another moment, so
     `goTo` must follow. */
  soundSince(time, rate, known) {
    const frames = [];
    for (let t = this.time; t > time; t--) {
      if (!known.has(t)) this.#hear(t, rate, known);
      frames.push(known.get(t));
    }
    return frames;
  }
  #hear(last, rate, known) {
    // The speaker needs two frames to settle, as it does not know what was before.
    const start = Math.max(0, last - SOUND_BLOCK), warm = Math.max(0, start - 2);
    const from = saveBefore(warm), held = this.#load(from);
    known.clear();
    this.machine.listen(0);
    for (let t = from + 1; t <= last; t++) {
      if (t > warm) this.machine.listen(rate);
      this.machine.run(1, held[t - from - 1], false);
      const sound = this.machine.samples();
      if (t > start) known.set(t, sound);
    }
  }

  /* Load the save at `from`, which lies before now, and return the buttons of the
     frames from there to now. */
  #load(from) {
    let {stretch} = this;
    const held = new Uint8Array(this.time - from);
    for (let t = this.time; t > from; t--) {
      while (t <= stretch.start) stretch = stretch.parent;
      held[t - from - 1] = stretch.held[t - stretch.start - 1];
    }
    while (stretch.parent && from <= stretch.start) stretch = stretch.parent;
    const state = this.first.slice();
    if (from) {
      const {at, value} = stretch.saves.get(from);
      for (let i = 0; i < at.length; i++) state[at[i]] = value[i];
    }
    this.machine.load(state);
    return held;
  }

  #save() {
    const now = this.machine.state(), first = this.first;
    let n = 0;
    for (let i = 0; i < now.length; i++) n += now[i] !== first[i];
    const at = new Uint16Array(n), value = new Uint32Array(n);
    for (let i = 0, k = 0; k < n; i++)
      if (now[i] !== first[i]) { at[k] = i; value[k++] = now[i]; }
    return {at, value};
  }

  /* Frames and bytes kept for everything that leads to these moments. */
  static size(moments) {
    const seen = new Set();
    let frames = 0, bytes = 0;
    for (let {stretch} of moments)
      for (; stretch && !seen.has(stretch); stretch = stretch.parent) {
        seen.add(stretch);
        frames += stretch.end - stretch.start;
        bytes += stretch.held.length;
        for (const {at, value} of stretch.saves.values())
          bytes += at.byteLength + value.byteLength;
      }
    return {frames, bytes};
  }
}

/* One floor, booted like RustLibbetEnv in Python: the same number is the same floor. */
export class Game {
  constructor(wasm, rom, floor, seed) {
    const m = this.machine = new Machine(wasm, rom);
    m.run(535 + seed, 0, false);
    m.run(3, BUTTON.start, false);
    if (!m.core.rgb_run_to(m.handle, NEW_FLOOR_CODE, 600))
      throw new Error("the game never started a floor");
    m.core.rgb_poke(m.handle, CUR_FLOOR, floor);
    while (!(m.peek(WIDTH) && m.peek(CUR_FLOOR) === floor)) m.run(1, 0, false);
    m.run(120, 0, true);  // fade-in
    this.timeline = new Timeline(m);
    this.maxScore = m.peek(MAX_SCORE);
  }

  look() {
    const m = this.machine;
    return {x: m.peek(CURSOR_X), y: m.peek(CURSOR_Y), score: m.peek(CUR_SCORE)};
  }
  get left() { return this.machine.peek(CURSOR_Y) === ON_EXIT; }
  get still() { return READY.has(this.machine.peek(ROLL_FRAME)); }
  get onHole() {
    const {x, y} = this.look(), tile = this.#tile(x, y);
    return tile !== NO_TILE && (tile & HOLE) !== 0;
  }

  /* The shade of a tile, 0 (dark) to 3 (white), or -1 where there is none. */
  shade(x, y) {
    const tile = this.#tile(x, y);
    return tile === NO_TILE ? -1 : tile & 3;
  }
  #tile(x, y) {
    if (x < 0 || y < 0 || x > 7 || y > 7) return NO_TILE;
    return this.machine.peek(FLOOR_MAP + 8 * y + x);
  }
  /* What is `length` tiles away, and whether Libbet can go there: only to her own
     shade or the next one, where dark follows white. */
  ahead(way, length) {
    const {x, y} = this.look(), [dx, dy] = STEPS[way];
    const to = this.shade(x + dx * length, y + dy * length), from = this.shade(x, y);
    const door = way === "up" && y < length && x === this.machine.peek(EXIT_X);
    const open = door && this.machine.peek(EXIT_OPEN) !== 0;
    return {from, to, door, allowed: open || to >= 0 && (to - from & 3) < 2};
  }

  /* Whether there are trap doors, but also enough tracks to open the exit without
     falling, counted as in env.py. The player cannot see this. */
  get trapsCanBeAvoided() {
    let traps = 0, tracks = 0;
    for (let i = 0; i < 64; i++) {
      const [x, y] = [i & 7, i >> 3], tile = this.#tile(x, y);
      if (tile === NO_TILE) continue;
      if (tile & HOLE) {
        traps++;
        continue;
      }
      for (const [dx, dy] of Object.values(STEPS))
        tracks += [1, 2].some(length => {
          const to = this.#tile(x + dx * length, y + dy * length);
          return to !== NO_TILE && !(to & HOLE) && (to - tile & 3) === 1;
        });
    }
    return traps > 0 && 10 * tracks >= 9 * this.maxScore;
  }

  /* One move, as in env.py. It yields the buttons to hold for each frame; whoever
     runs it must play that frame before asking for the next. */
  *step(action, flawless) {
    const before = this.look();
    yield ACTIONS[action];
    yield ACTIONS[action];
    const {x, y} = this.look();
    const moved = x !== before.x || y !== before.y;
    const onHole = moved && this.onHole;
    let frames = 2, ready = 0, falling = 0;
    const end = kind => ({...this.look(), frames, kind});
    while (ready < 2) {
      yield 0;
      if (++frames > STEP_LIMIT) throw new Error("the game never became ready");
      if (this.left) return end("won");
      if (onHole && flawless && FALLING(this.machine.peek(ROLL_FRAME))
          && ++falling === FALL_FRAMES) return end("fell");
      ready = this.still ? ready + 1 : 0;
    }
    return end(onHole ? "fell" : moved ? "moved" : "blocked");
  }
}

/* A move in the tree: where it led, and the moment to go back to. */
export function firstNode(game) {
  return {parent: null, kids: [], kind: "start", depth: 0, inputs: [], spent: 0,
    ...game.look(), ...game.timeline.here()};
}
export function addNode(game, parent, kind, extra = {}) {
  const node = {parent, kids: [], kind, depth: parent.depth + 1, inputs: [], spent: 0,
    ...extra, ...game.look(), ...game.timeline.here()};
  parent.kids.push(node);
  return node;
}
