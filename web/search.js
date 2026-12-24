/* The rewind rules of src/rewind_tree/search.py. Every rule picks its moves at random,
   so only the rewinding differs. The random numbers are Python's too, which makes a
   search here the same, move for move, as `rewind-tree tree` with that seed. */

import {ACTIONS, addNode} from "./game.js";

export const UNDO = {"undo": 1, "undo-2": 2, "undo-4": 4, "undo-8": 8};
export const RULES = ["undo", "undo-2", "undo-4", "undo-8", "restart", "archive",
  "archive-progress", "none"];
const EXPLORE_MOVES = 100;  // moves tried after each archive rewind

/* Python's random.Random(seed) for a whole seed below 2**32: a Mersenne Twister. */
export class PythonRandom {
  constructor(seed) {
    const s = this.state = new Uint32Array(624);
    const mix = (i, by) => Math.imul(s[i - 1] ^ (s[i - 1] >>> 30), by);
    s[0] = 19650218;
    for (let i = 1; i < 624; i++) s[i] = mix(i, 1812433253) + i;
    let i = 1;
    const next = () => { if (++i === 624) { s[0] = s[623]; i = 1; } };
    for (let k = 0; k < 624; k++, next()) s[i] = (s[i] ^ mix(i, 1664525)) + seed;
    for (let k = 0; k < 623; k++, next()) s[i] = (s[i] ^ mix(i, 1566083941)) - i;
    s[0] = 0x80000000;
    this.used = 624;
  }
  word() {
    const s = this.state;
    if (this.used === 624) {
      for (let i = 0; i < 624; i++) {
        const y = (s[i] & 0x80000000) | (s[(i + 1) % 624] & 0x7fffffff);
        s[i] = s[(i + 397) % 624] ^ (y >>> 1) ^ (y & 1 ? 0x9908b0df : 0);
      }
      this.used = 0;
    }
    let y = s[this.used++];
    y ^= y >>> 11;
    y ^= (y << 7) & 0x9d2c5680;
    y ^= (y << 15) & 0xefc60000;
    return (y ^ (y >>> 18)) >>> 0;
  }
  random() {
    const high = this.word() >>> 5, low = this.word() >>> 6;
    return (high * 67108864 + low) / 9007199254740992;
  }
  /* randrange(n) */
  below(n) {
    const shift = Math.clz32(n);
    for (;;) {
      const value = this.word() >>> shift;
      if (value < n) return value;
    }
  }
  /* choices(items, weights)[0] */
  choose(items, weights) {
    let total = 0;
    const sums = weights.map(weight => total += weight);
    const point = this.random() * total;
    const i = sums.findIndex(sum => point < sum);
    return items[i < 0 ? items.length - 1 : i];
  }
}

export function newRun(root) {
  return {nodes: [root], moves: 0, falls: 0, rewinds: 0, best: 0, spent: 0, won: false};
}

/* Play until the floor is cleared or `budget` frames are spent, writing to `run`.
   It yields either the buttons for the next frame, or a node to go back to. */
export function* search(game, run, rule, seed, budget) {
  const rng = new PythonRandom(seed), root = run.nodes[0];
  const flawless = rule !== "none", archiving = rule.startsWith("archive");
  const cell = node => `${node.x} ${node.y} ${node.score}`;
  const entry = node => ({node, seen: 0});
  const archive = new Map(archiving ? [[cell(root), entry(root)]] : []);
  const trail = [root];  // for undo: every node from the start to here
  let here = root, pending = [], explored = 0;

  while (run.spent < budget) {
    const action = rng.below(ACTIONS.length);
    const step = yield* game.step(action, flawless);
    run.spent += step.frames;
    run.moves++;
    explored++;
    pending.push(action);

    let back = null;
    if (step.kind !== "blocked") {
      here = addNode(game, here, step.kind, {inputs: pending, spent: run.spent});
      run.nodes.push(here);
      pending = [];
      if (step.kind !== "fell" || rule === "none") run.best = Math.max(run.best, step.score);
      if (step.kind === "won") {
        run.won = true;
        return;
      }
      if (step.kind === "fell") {
        run.falls++;
        if (rule === "restart") back = root;
        else if (rule in UNDO) {
          // The fall itself is not on the trail and is the first move back.
          trail.length = Math.max(1, Math.min(trail.length, trail.length + 1 - UNDO[rule]));
          back = trail.at(-1);
        }
      } else if (rule in UNDO) trail.push(here);
      else if (archiving) {
        const known = archive.get(cell(here)) ?? entry(here);
        archive.set(cell(here), known);
        if (here.time < known.node.time) known.node = here;
        known.seen++;
      }
    }
    if (archiving && (step.kind === "fell" || explored >= EXPLORE_MOVES)) {
      const entries = [...archive.values()];
      const top = Math.max(...entries.map(({node}) => node.score));
      const favour = node => rule === "archive-progress" ? 2 ** (node.score - top) : 1;
      const chosen = rng.choose(entries, entries.map(({node, seen}) =>
        (seen + 1) ** -0.5 * favour(node)));
      chosen.seen++;
      back = chosen.node;
    }
    if (back) {
      yield back;
      here = back;
      pending = [];
      explored = 0;
      run.rewinds++;
    }
  }
}
