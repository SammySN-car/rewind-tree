/* The AI that plays any game. It knows nothing about the game: it sees only pictures.

   A picture that it has not seen before is progress. While one step is played, it tries ways to
   go on from the end of that step, on a second machine that nobody sees, and takes the way that
   shows the most new pictures. If nothing new comes for a while, or the game is back at its
   beginning, that was a mistake: it goes back in time, further with each failure, and plays on
   from there in another way. It is the rule "undo" of the puzzle page, with a longer memory.

   `Player` runs the game and goes back; this only says which buttons and how far. */

const COLUMNS = 12, ROWS = 10, SHADES = 5;   // of the small picture that is remembered
const STEP = 0.5;       // seconds that are decided at once
const AHEAD = 1.2;      // seconds that a way is tried
const PATIENCE = 5, LONGEST = 25;   // seconds without anything new: at first, and after failures
const FIRST_BACK = 3, LAST_BACK = 60;   // seconds
const INTRO = 4;        // seconds whose pictures are the beginning of the game
const LOADING = 3;      // pictures, such as a black one and a sign
const LOOK = 6;         // frames between two looks at the picture

/* Numbers from a seed, so that a run can be repeated. */
function dice(seed) {
  return () => {
    seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
  };
}

/* A small grey picture as one text: two that look nearly the same are the same. */
export function glance(pixels, width, height) {
  let out = "";
  for (let row = 0; row < ROWS; row++)
    for (let column = 0; column < COLUMNS; column++) {
      let sum = 0, dots = 0;
      const right = (column + 1) * width / COLUMNS | 0, end = (row + 1) * height / ROWS | 0;
      for (let y = row * height / ROWS | 0; y < end; y += 2)
        for (let x = column * width / COLUMNS | 0; x < right; x += 2, dots++) {
          const dot = pixels[y * width + x];
          sum += (dot & 255) + 2 * (dot >> 8 & 255) + (dot >> 16 & 255);
        }
      out += String.fromCharCode(97 + Math.min(SHADES - 1, sum / dots / 1021 * SHADES | 0));
    }
  return out;
}

export class Pilot {
  /* `names` are the buttons of this console, `bits` the number of each in `held`. */
  constructor({names, bits, fps, seed = 1}) {
    const crossed = ["right", "left", "down", "up"];
    const face = names.filter(name => !["start", "select"].includes(name));
    Object.assign(this, {fps, random: dice(seed), seen: new Map(), first: new Set(), good: 0, home: 0,
      frames: 0, plan: [], best: null,
      most: -Infinity, last: null, thought: null, back: FIRST_BACK, fresh: 0, news: 0, fails: 0, rewinds: 0, tries: 0, found: 0,
      bit: name => name ? 1 << bits.indexOf(name) : 0, crossed, face,
      start: names.includes("start") ? "start" : face[0], habit: "right"});
  }

  #pick(list) { return list[this.random() * list.length | 0]; }
  /* A way: the buttons for each frame. Players hold a direction for long and tap the rest. */
  #way(length) {
    if (this.idle && this.random() < 0.35) return this.#knock(length);
    const way = [];
    while (way.length < length) {
      const chance = this.random();
      const to = chance < 0.4 ? this.habit : chance < 0.85 ? this.#pick(this.crossed) : null;
      const hold = this.random() < 0.65 ? this.#pick(this.face) : null;
      const lasts = Math.round(this.fps * (0.1 + 0.5 * this.random()));
      const pressed = Math.round(this.fps * (0.05 + 0.35 * this.random()));
      for (let i = 0; i < lasts && way.length < length; i++)
        way.push(this.bit(to) | (i < pressed ? this.bit(hold) : 0));
    }
    return way;
  }
  /* Most games begin after Start or a button, and some ask more than once. */
  #knock(length) {
    const button = this.bit(this.random() < 0.6 ? this.start : this.#pick(this.face));
    return Array.from({length}, (_, i) => i % 24 < 5 ? button : 0);
  }

  /* What a picture is worth: the less often it was seen, the more. */
  #worth(look) { return this.first.has(look) ? -1 : 1 / (1 + (this.seen.get(look) ?? 0)) ** 2; }

  /* Begin a step: what was found becomes the plan, and the search for the one after it
     starts from `state`, the machine as it is now. `mind` is the second machine. */
  begin(mind, state, clock) {
    const step = Math.round(STEP * this.fps), dull = this.idle && this.random() < 0.4;
    // Where thinking has led to nothing, chance may.
    const best = dull || !this.best ? this.#way(2 * step) : this.best;
    this.plan = best.slice(0, step);
    this.last = !dull && this.most > 1 ? [...best.slice(step), ...this.#way(step)] : null;
    for (const name of this.crossed)
      if (best.filter(held => held & this.bit(name)).length > best.length / 2) this.habit = name;
    [this.best, this.most] = [null, -Infinity];
    this.thought = this.#thinking(mind, state, [...this.plan], clock);
  }
  /* Think a little: about one frame of the second machine. */
  think() { this.thought?.next(); }
  *#thinking(mind, state, plan, clock) {
    const ahead = Math.round(AHEAD * this.fps);
    mind.load(state);
    for (const held of plan) {
      mind.run({held, touch: -1, clock}, false);
      yield;
    }
    const from = mind.state(this.room);
    this.room = from.buffer;
    for (let turn = 0; turn < 24; turn++) {
      const way = turn === 0 && this.last ? this.last
        : this.idle && turn % 3 === 1 ? this.#knock(ahead) : this.#way(ahead);
      const here = new Set();
      let worth = 0.001 * this.random();
      if (turn) mind.load(from);
      for (const [i, held] of way.entries()) {
        const draw = i % LOOK === LOOK - 1;
        mind.run({held, touch: -1, clock}, draw);
        if (draw) {
          const look = glance(mind.picture(), mind.width, mind.height);
          // The end counts more: a way that ends badly is a bad one.
          if (!here.has(look)) worth += this.#worth(look) * (0.5 + i / way.length);
          here.add(look);
        }
        yield;
      }
      this.tries++;
      if (worth > this.most) [this.best, this.most] = [way, worth];
    }
  }
  /* Nothing new for a while, also counting what was taken back. */
  get idle() { return this.frames - this.news > this.fps * 2; }
  get ready() { return this.plan.length > 0; }
  next() {
    this.frames++;
    return this.plan.shift() ?? 0;
  }

  /* After a frame that was drawn. Returns how many seconds to go back, or 0. */
  see(core) {
    if (this.frames % LOOK) return 0;
    const look = glance(core.picture(), core.width, core.height);
    const times = this.seen.get(look) ?? 0, {fps, frames} = this;
    this.seen.set(look, times + 1);
    if (!times) {
      this.found++;
      this.fresh = this.news = frames;
      if (frames < INTRO * fps) this.first.add(look);
      if (++this.good >= 3) this.fails = 0;
      if (this.good >= 10) this.back = FIRST_BACK;
      return 0;
    }
    const again = this.first.has(look) && frames > 3 * INTRO * fps
      && ++this.home > 3 * fps / LOOK;
    if (!this.first.has(look)) this.home = 0;
    // A game that has shown next to nothing is still loading: going back would start that again.
    if (this.found <= LOADING) return 0;
    if (!again && frames - this.fresh < Math.min(LONGEST, PATIENCE * 1.5 ** this.fails) * fps) return 0;
    const back = this.back;
    this.back = Math.min(LAST_BACK, back * 1.6);
    Object.assign(this, {good: 0, home: 0, fresh: frames, plan: [], last: null,
      best: null, most: -Infinity, thought: null});
    this.habit = this.#pick(this.crossed);
    this.rewinds++;
    this.fails++;
    return back;
  }
}
