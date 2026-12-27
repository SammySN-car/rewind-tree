/* The second part of Miss Input, where two people climb through 25 small caves:
   https://github.com/kapi21/miss-input-1-2-md. The addresses follow from its game.h and player.h and
   were then found in the running game. This machine keeps its numbers of 16 bits from low to high
   for us, and swaps the bytes of each pair.

   It is for a team: a cave is over when both are at the door, whoever lights the checkpoint brings
   back the other one, and somebody at the door ends the wait for one who dies too often. One round is
   one cave, and often both are somewhere in it already. */

import {Chart, GROUND, PADS, SKIP, GO_LEFT, GO_RIGHT, LEAP, TURNED, WIDE, HIGH, atStar, caves, frame, hits, inside,
  least, tileOf, walk} from "./miss-input-rules.mjs";

const GAME = 0x66f4, STATE = GAME + 3, LEVEL = GAME + 22, OVER = GAME + 27, WAITS = GAME + 28, TRIES = GAME + 61;
const CHECK = GAME + 72, STARS = GAME + 75, FOES = GAME + 256, MANY = GAME + 360, BOTH = GAME + 377;
const PEOPLE = [GAME + 4, GAME + 382], FLAGS = [GAME + 25, GAME + 399], DEATHS = [GAME + 33, GAME + 405];
const [PLAYS, DONE, AGAIN] = [1, 3, 4], [BACK, DEAD, GONE, INSIDE] = [4, 8, 16, 96], LOST = 150;
export const HOW_LONG = 30;   // seconds

const byte = (ram, at) => ram[at ^ 1], small = (ram, at) => ram[at ^ 1] << 24 >> 24;
const short = (ram, at) => (ram[at] | ram[at + 1] << 8) << 16 >> 16;
const put = (ram, at, value) => { ram[at ^ 1] = value; };
const long = (ram, at, value) => { ram[at] = value & 255; ram[at + 1] = value >> 8 & 255; };

export const read = (ram, side) => {
  const at = PEOPLE[side];
  return {x: short(ram, at), y: short(ram, at + 2), vx: small(ram, at + 6), vy: small(ram, at + 7), part: byte(ram, at + 8),
    bits: byte(ram, at + 9), jump: byte(ram, at + 10), wall: small(ram, at + 11), force: small(ram, at + 12),
    dead: byte(ram, at + 13), held: !!byte(ram, at + 15)};
};
function write(ram, side, one) {
  const at = PEOPLE[side];
  long(ram, at, one.x);
  long(ram, at + 2, one.y);
  for (const [i, value] of [one.vx, one.vy, one.part, one.bits, one.jump, one.wall, one.force, 0, 0, +one.held].entries())
    put(ram, at + 6 + i, value);
}
const foe = (ram, cave, i) => {
  const at = FOES + 26 * i;
  return {x: short(ram, at), y: short(ram, at + 2), home: cave.foes[i].home, vx: small(ram, at + 10), vy: small(ram, at + 11),
    part: byte(ram, at + 12), bits: byte(ram, at + 13), jump: byte(ram, at + 14), kind: byte(ram, at + 15), off: byte(ram, at + 16)};
};

/* The ways to the door and to the star of a cave, worked out when they are needed. */
const known = [];
function waysOf(level) {
  if (known[level]) return known[level];
  const cave = caves[level], ways = {};
  for (const [name, there] of [["door", inside], ["star", atStar]]) if (name === "door" || cave.star) {
    const chart = new Chart(cave, there);
    ways[name] = {chart, there, least: least(chart)};
    if (name === "star") chart.states = null;
  }
  return known[level] = ways;
}
/* How many decisions it is at least from there. */
function far(way, one) {
  const from = way.chart.from(one);
  if (from !== null) return from;
  if (one.y < 16 || one.y > 8 * HIGH + 11 || one.x < 0 || one.x >= 4 * WIDE) return Infinity;
  return way.least[tileOf(one) + (one.bits & TURNED ? WIDE * HIGH : 0)] + 2;
}

const HARD = [8, 9, 13, 15, 15, 15, 17, 18, 18, 18, 19, 20, 22, 24, 24, 24];   // these need more practice
let game = null;   // the state at the beginning of a game for two
const starts = [];
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!game) {
    idle(600);
    machine.press(["right"], [], 4, 30);
    machine.press(["start"], [], 4, 40);
    machine.press(["start"], [], 4, 160);
    machine.press(["down"], [], 4, 20);
    machine.press(["start"], [], 4, 60);
    if (byte(machine.ram, STATE) !== PLAYS || byte(machine.ram, BOTH) !== 1) return null;
    game = core.state().slice();
  }
  const level = random() < 0.45 ? HARD[random() * HARD.length | 0] : random() * caves.length | 0;
  const cave = caves[level];
  if (!starts[level]) {
    core.load(game);
    const {ram} = machine;
    put(ram, level ? LEVEL : CHECK, level ? level - 1 : 0);
    put(ram, STATE, level ? DONE : AGAIN);
    put(ram, WAITS, 1);
    idle(3);
    for (let i = 0; i < 60 && byte(machine.ram, STATE) !== PLAYS; i++) idle(1);
    if (byte(machine.ram, STATE) !== PLAYS || byte(machine.ram, LEVEL) !== level) return null;
    starts[level] = core.state().slice();
  }
  core.load(starts[level]);
  idle(random() * (cave.foes.length ? 240 : 20) | 0);
  const {ram} = machine;
  if (byte(ram, STATE) !== PLAYS) return null;
  if (random() < 0.4) put(ram, STARS + level, 1);
  if (random() < 0.65) {
    const {chart} = waysOf(level).door, foes = cave.foes.map((_, i) => foe(ram, cave, i));
    if (cave.check && random() < 0.8) {   // somebody has lit the checkpoint
      long(ram, CHECK - 4, cave.check.x);
      long(ram, CHECK - 2, cave.check.y);
      put(ram, CHECK, level);
      put(ram, CHECK + 1, 0);
      put(ram, CHECK + 2, 1);
      put(ram, TRIES, 4);
    }
    const waits = random() < 0.12 ? random() * 2 | 0 : -1;   // one is at the door already
    for (const side of [0, 1]) if (random() < 0.8 || side === waits) for (let tries = 0; tries < 50; tries++) {
      const i = random() * chart.count | 0, one = chart.state(i);
      if (side !== waits ? chart.far[i] > LOST : chart.far[i] > 1) {
        if (side === waits) tries--;
        continue;
      }
      if (one.y < 16 || foes.some(foe => Math.abs(foe.x - one.x) < 8 && Math.abs(foe.y - one.y) < 24)) continue;
      write(ram, side, one);
      put(ram, FLAGS[side], 0);
      put(ram, FLAGS[side] + 1, 255);
      break;
    }
  }
  idle(1);
  return byte(ram, STATE) === PLAYS;
}

const tens = value => 10 * (value >> 4) + (value & 15);
export const score = ram => {
  const state = byte(ram, STATE), level = Math.min(byte(ram, LEVEL), caves.length - 1), plays = state === PLAYS;
  const flags = FLAGS.map(at => byte(ram, at));
  const way = plays ? [0, 1].map(side => flags[side] & INSIDE ? 0 : flags[side] & GONE ? LOST
    : Math.min(LOST, far(waysOf(level).door, read(ram, side)))) : [0, 0];
  return {over: !plays, done: state === DONE || state === 2, level, way, star: !!byte(ram, STARS + level),
    inside: flags.map(one => plays && !!(one & INSIDE)), deaths: DEATHS.map(at => tens(byte(ram, at)))};
};

/* Both win and lose together: for each who comes to the door, for the star, and for coming nearer,
   which they lose again when they go away or die. */
export function judge(before, now) {
  const deaths = [0, 1].reduce((sum, side) => sum + (now.deaths[side] - before.deaths[side] + 100) % 100, 0);
  let worth = -0.15 * deaths - 0.002;
  if (now.over) worth += now.done ? 0.5 : -0.5;
  else {
    if (now.star && !before.star) worth += 0.5;
    for (const side of [0, 1]) {
      if (now.inside[side] && !before.inside[side]) worth += 1;
      worth += 0.01 * (before.way[side] - now.way[side]);
    }
  }
  return {reward: [worth, worth], over: now.over};
}
export const about = ({done, inside, star, deaths}) => [done ? 2 : inside[0] + inside[1], done ? 1 : 0, star ? 1 : 0, deaths[0] + deaths[1]];

/* Somebody who knows the shortest way and looks a few moments ahead for enemies, for the first
   lessons. The one who is nearer to the star takes it, unless there is no way back from there. */
const NAMES = new Map([[0, []], [GO_LEFT, ["left"]], [GO_RIGHT, ["right"]], [LEAP, ["a"]], [GO_LEFT | LEAP, ["left", "a"]],
  [GO_RIGHT | LEAP, ["right", "a"]]]);
const DEEP = 14, WIDTH = 12, plans = new Map(), lure = [];   // whether the door can be reached from the star of a cave
function worthIt(level) {
  if (lure[level] !== undefined) return lure[level];
  const {door, star} = waysOf(level), cave = caves[level];
  return lure[level] = !!star && door.least.some((from, at) => from < Infinity && star.least[at] <= 1
    && at % WIDE === (cave.star.x + 1 >> 2));
}
export function teach(ram, side) {
  const level = byte(ram, LEVEL), cave = caves[level];
  if (byte(ram, STATE) !== PLAYS || !cave || byte(ram, FLAGS[side]) & (BACK | DEAD | GONE | INSIDE)) return [];
  const {door, star} = waysOf(level), me = read(ram, side), other = read(ram, 1 - side);
  let way = door;
  if (star && !byte(ram, STARS + level) && worthIt(level)) {
    const [mine, theirs] = [far(star, me), far(star, other)];
    // Nobody waits for somebody who does nothing.
    const still = other.vx === 0 && other.bits & GROUND || byte(ram, FLAGS[1 - side]) & (GONE | INSIDE);
    if (mine < LOST && (mine < theirs || mine === theirs && side || still)) way = star;
  }
  const count = byte(ram, MANY), foes = cave.foes.slice(0, count).map((_, i) => foe(ram, cave, i)), near = [];
  let some = false;
  // One decision: how long it took to get there, 0 if it goes on, or null if they are dead.
  const go = (one, pad, depth) => {
    for (let took = 1; took <= SKIP; took++) {
      frame(cave, one, pad);
      if (one.dead || some && near[depth * SKIP + took - 1]?.some(foe => hits(foe, one))) return null;
      if (way.there(cave, one)) return took / SKIP;
      if (one.inside) return null;
    }
    return 0;
  };
  const rank = (one, depth) => depth + 1 + far(way, one);
  for (let i = 0; i < (foes.length ? DEEP * SKIP : 0); i++) {
    for (const one of foes) walk(cave, one);
    near.push(foes.filter(one => !one.idle && Math.abs(one.x - me.x) < 20 && Math.abs(one.y - me.y) < 90).map(one => ({...one})));
    some ||= near[i].length > 0;
  }
  // Every way for `long` decisions, but at most the `wide` best ones go on.
  const search = (from, long, wide) => {
    let all = [{one: from, first: null}], best = {cost: Infinity, first: null};
    for (let depth = 0; depth < long && all.length; depth++) {
      const next = [];
      for (const {one, first} of all) for (const pad of PADS) {
        const other = {...one}, took = go(other, pad, depth), by = first ?? pad;
        if (took === null) continue;
        const cost = took ? depth + took : rank(other, depth);
        if (took) {
          if (cost < best.cost) best = {cost, first: by};
        } else if (cost < Infinity) next.push({one: other, first: by, cost});
      }
      next.sort((a, b) => a.cost - b.cost);
      // Many that are nearly the same would leave no place for others.
      const seen = new Set();
      all = next.filter(({one}) => {
        const key = way.chart.key(one);
        return !seen.has(key) && seen.add(key);
      }).slice(0, wide);
    }
    return all[0]?.cost < best.cost ? all[0] : best;
  };
  // Without enemies it is always the same from the same place.
  const calm = one => {
    const {x, y, vy, part, bits, jump, wall, force, held} = one;
    const key = `${level} ${way === star} ${x} ${y} ${vy} ${part} ${bits} ${jump} ${wall} ${force} ${held}`;
    let pad = plans.get(key);
    if (pad === undefined) {
      const were = some;
      some = false;
      pad = search(one, 2, WIDTH).first ?? 0;
      some = were;
      if (plans.size > 100000) plans.clear();
      plans.set(key, pad);
    }
    return pad;
  };
  const first = calm(me);
  if (!some) return NAMES.get(first);
  // If nobody is in that way for a second it is good, and otherwise another one is needed.
  const one = {...me};
  for (let depth = 0, pad = first; depth < DEEP; depth++, pad = calm(one)) {
    const took = go(one, pad, depth);
    if (took) break;
    if (took === null) return NAMES.get(search(me, DEEP, WIDTH).first ?? 0);
  }
  return NAMES.get(first);
}
