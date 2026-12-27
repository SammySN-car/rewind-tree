/* Many rounds of one game at once, for `train.py`. One machine plays them all in turns, from the
   states where it left them: that is faster than many machines. It speaks through its standard input and
   output, in numbers without names:

   in    for each round: what each of the two players does, a byte each
   out   for each round and player: what they see (float32), then for each round and player the
         reward (float32), then for each round: 0 it goes on, 1 it is over, 2 it was cut short,
         and four numbers about the round (float32), then for each round and player what the
         game's teacher would do now, or -1 if there is none (float32)

   Before all that comes a line of 1024 letters, which says how large everything is. When a round is
   over the machine is put at the start of another one before it is seen. */

import {existsSync, readFileSync, writeSync, readSync} from "node:fs";
import {join} from "node:path";
import {Core, BUTTONS, PLAYER} from "../web/play/engine/core.js";
import {Sight, buttonsOf, turnedIn} from "../web/play/engine/partner.js";
import {SYSTEMS} from "../web/play/engine/systems.js";

const HERE = new URL("../web/play/", import.meta.url), CLOCK = 1.7e9;
export const bit = name => BUTTONS.indexOf(name);
export const bitsOf = names => names.reduce((sum, name) => sum | 1 << bit(name), 0);

/* The game with this name, and what there is to know about it. */
export async function gameOf(id) {
  const {games} = JSON.parse(readFileSync(new URL("games/games.json", HERE)));
  const {file, system} = games.find(game => game.id === id);
  const about = JSON.parse(readFileSync(new URL(`partners/${id}.json`, HERE)));
  const rules = await import(`./games/${id}.mjs`);
  // `CORES` is a folder with emulators that leave out the picture and the sound: see README.md.
  const name = `${SYSTEMS[system].core}.wasm`, own = join(process.env.CORES ?? "", name);
  const module = new WebAssembly.Module(
    readFileSync(process.env.CORES && existsSync(own) ? own : new URL(`cores/${name}`, HERE)));
  const rom = readFileSync(new URL(`games/${file}`, HERE));
  const make = () => {
    const core = new Core(module, system);
    core.room(rom.length).set(rom);
    core.start(null, CLOCK);
    // A game that never looks at its own picture is faster without one.
    return new Machine(core, !!rules.BLIND);
  };
  return {id, about, rules, make};
}

export class Machine {
  constructor(core, blind = false) { Object.assign(this, {core, blind}); }
  get ram() { return this.core.ram(); }
  run(first, second, draw = false) {
    this.core.blind = this.blind && !draw;
    this.core.run({held: first | second << PLAYER, touch: -1, clock: CLOCK}, draw);
  }
  /* The names of the buttons for each player, for some frames, and then nothing for some. */
  press(first, second, frames = 4, after = 8) {
    for (let i = 0; i < frames; i++) this.run(bitsOf(first), bitsOf(second));
    for (let i = 0; i < after; i++) this.run(0, 0);
  }
}

/* The same numbers for the same seed. */
export function dice(seed) {
  return () => {
    seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
  };
}

function readAll(buffer) {
  for (let at = 0; at < buffer.length;) {
    let got;
    try {
      got = readSync(0, buffer, at, buffer.length - at, null);
    } catch (error) {
      if (error.code === "EOF") return false;
      if (error.code !== "EAGAIN") throw error;
      continue;
    }
    if (!got) return false;
    at += got;
  }
  return true;
}
function writeAll(buffer) {
  for (let at = 0; at < buffer.length;)
    try {
      at += writeSync(1, buffer, at, buffer.length - at);
    } catch (error) { if (error.code !== "EAGAIN") throw error; }
}

async function main(id, count, seed, most) {
  const {about, rules, make} = await gameOf(id), sight = new Sight(about);
  const random = dice(+seed), skip = about.skip, held = [0, 1].map(turned => buttonsOf(about, turned, bit));
  const starts = [];   // states at the beginning of rounds
  const machine = make(), {core} = machine;
  const more = () => {
    if (!rules.begin(machine, random)) return;
    starts.push(core.state().slice());
  };
  for (let tries = 0; starts.length < 6 && tries < 40; tries++) more();
  if (!starts.length) throw new Error("no round has begun");
  // An emulator whose states are large has a machine for each round instead of a state.
  const all = Array.from({length: +count}, () => ({state: null, own: rules.APART && make()}));
  const fresh = one => {
    // New beginnings now and then, but not always, as they take time.
    if (starts.length < 200 && random() < 0.25) more();
    const {own = machine} = one;
    own.core.load(starts[random() * starts.length | 0]);
    Object.assign(one, {last: [0, 0], steps: 0, before: rules.score(own.ram)});
  };
  const size = sight.size, n = all.length;
  const seen = new Float32Array(2 * n * size), rewards = new Float32Array(2 * n),
    ends = new Float32Array(5 * n), taught = new Float32Array(2 * n).fill(-1);
  const view = new Float32Array(size);
  const out = [seen, rewards, ends, taught].map(part => Buffer.from(part.buffer));
  const look = (one, i) => {
    const {own = machine} = one;
    for (let side = 0; side < 2; side++) {
      seen.set(sight.look(own.ram, side, one.last[side], view), (2 * i + side) * size);
      if (rules.teach) {
        const now = held[turnedIn(own.ram, about, side)];
        taught[2 * i + side] = now.indexOf(bitsOf(rules.teach(own.ram, side)));
      }
    }
    if (!one.own) one.state = core.state(one.state?.buffer);
  };
  for (const [i, one] of all.entries()) {
    fresh(one);
    look(one, i);
  }
  const {each = [64, 64], layers} = about, {flat, groups} = sight;
  const shape = JSON.stringify({teacher: !!rules.teach, size, flat, groups, each, layers, actions: about.actions.length});
  writeAll(Buffer.from(`${shape.padEnd(1023)}\n`));
  writeAll(Buffer.concat(out));
  const actions = Buffer.alloc(2 * n);
  while (readAll(actions)) {
    for (const [i, one] of all.entries()) {
      const [first, second] = [actions[2 * i], actions[2 * i + 1]];
      const {own = machine} = one;
      if (!one.own) core.load(one.state);
      const [left, right] = [first, second].map((action, side) => held[turnedIn(own.ram, about, side)][action]);
      for (let frame = 0; frame < skip; frame++) own.run(left, right);
      one.last = [first, second];
      const now = rules.score(own.ram);
      const {reward, over} = rules.judge(one.before, now);
      rewards.set(reward, 2 * i);
      one.before = now;
      const late = ++one.steps >= +most;
      ends.fill(0, 5 * i, 5 * i + 5);
      if (over || late) {
        ends.set([over ? 1 : 2, ...rules.about(now)], 5 * i);
        fresh(one);
      }
      look(one, i);
    }
    writeAll(Buffer.concat(out));
  }
}

if (process.argv[1]?.endsWith("env.mjs")) await main(...process.argv.slice(2));
