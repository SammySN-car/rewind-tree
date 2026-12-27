/* Totally Not Sumo, where each player steers two wrestlers with the same buttons and pushes the
   other pair out of the arena: https://github.com/Andre-LA/totally-not-sumo. The addresses follow
   from its main.nelua and were then found in the running game.

   One round goes on until both wrestlers of a pair are out. The arena looks the same when it is
   turned around, but the two sides are not equal. A blow hits only the first wrestler in its
   reach, from the first to the fourth, and one upwards or downwards reaches the wrestler who
   strikes too, and does nothing to them. So the second player can push the others up and down,
   and the first player only to the left and to the right. */

const GAME = 21140, PAUSE = GAME + 15, FRAMES = GAME + 8, POINTS = GAME + 12, PEOPLE = GAME + 20, EACH = 36;
const REACH = 6, X = 18, Y = 20, LOOK = 22, ROW = 24, SINCE = 28, DOES = 32, TURNED = 33, STRIKES = 2;
const [LEFT, RIGHT, TOP, BOTTOM] = [5, 139, -3, 131];   // who is further than this is out
const HURRY = 0.0007, MIDDLE = 0.0004, WAITS = 0.001, WIN = 0.6, OUT = 0.4;
export const HOW_LONG = 60;   // seconds
export const BLIND = true;    // it never looks at its own picture

const short = (ram, at) => (ram[at] | ram[at + 1] << 8) << 16 >> 16;
const isOut = (x, y) => x < LEFT || x > RIGHT || y < TOP || y > BOTTOM;
/* What is written to `ram` is lost, as that is a copy here. But a state begins with the memory. */
function change({core}, how) {
  const state = core.state().slice();
  how(new DataView(state.buffer, state.byteOffset, 65536));
  core.load(state);
}

/* The rules of the game once more, so that the example player can think ahead. */
const WALLS = [[16, 16, 32, 8], [16, 24, 8, 16], [48, 16, 8, 64], [76, 40, 8, 8], [76, 76, 8, 8],
  [76, 112, 8, 8], [48, 96, 8, 8], [104, 56, 8, 8], [112, 136, 32, 8], [136, 120, 8, 16], [104, 80, 8, 64]];
const WAYS = {right: [1, 0, 16, 4, 15, 11], left: [-1, 0, -15, 4, 15, 11], up: [0, -1, -1, -6, 11, 15],
  down: [0, 1, 6, 12, 11, 15]};
const FACES = {right: [0, 0], left: [0, 1], up: [4, 0], down: [2, 0]};
/* Whoever stands in a wall is pushed out of it, to the side where they are less deep in it. As that
   depends only on the place, it is worked out once for each. */
const [FROM, SPAN] = [-24, 192], places = new Int16Array(2 * SPAN * SPAN);
for (let i = 0; i < SPAN * SPAN; i++) {
  let [px, py] = [i % SPAN + FROM + 4, (i / SPAN | 0) + FROM + 12];   // their feet, 8 times 8 dots
  for (const [x, y, w, h] of WALLS) {
    if (x + w < px || x > px + 8 || y > py + 8 || y + h < py) continue;
    const wide = Math.min(x + w, px + 8) - Math.max(x, px), high = Math.min(y + h, py + 8) - Math.max(y, py);
    const [right, below] = [x + (w >> 1) <= px + 4, y + (h >> 1) <= py + 4];
    if (wide >= high) py = below ? y + h : y - 8;
    if (wide <= high) px = right ? x + w : x - 8;
  }
  places.set([px - 4, py - 12], 2 * i);
}
export function pushed(one) {
  const at = 2 * ((one.y - FROM) * SPAN + one.x - FROM), x = places[at];
  if (x === undefined) return;   // far outside
  one.y = places[at + 1];
  one.x = x;
}
/* Which wrestler a blow of `one` would hit, or -1. */
export function hits(all, one) {
  const x = one.x + one.reach[0] - 2, y = one.y + one.reach[1] - 4;
  return all.findIndex(({x: a, y: b}) => a <= x + one.reach[2] && a + 12 >= x && b <= y + one.reach[3] && b + 12 >= y);
}
function push(all, from, to) {
  const [one, other] = [all[from], all[to]], dx = other.x - one.x, dy = other.y - one.y;
  if (Math.abs(dx) > Math.abs(dy)) other.x += 8 * Math.sign(dx);
  else other.y += 8 * Math.sign(dy);
}
/* One frame in which both wrestlers of `side` do the same, and the others nothing. */
export function step(all, side, names) {
  for (const i of [2 * side, 2 * side + 1]) {
    const one = all[i];
    if (isOut(one.x, one.y) || one.does === STRIKES) continue;
    if (names[0] === "a") {
      const to = hits(all, one);
      if (to >= 0) push(all, i, to);
      continue;
    }
    if (i % 2 === 0) {   // the first of a pair stands still when the second one is near
      const other = all[i + 1];
      if (!isOut(other.x, other.y) && Math.abs(one.x - other.x) <= 16 && Math.abs(one.y - other.y) <= 16) continue;
    }
    for (const name of ["right", "left", "up", "down"]) if (names.includes(name)) {
      one.x += WAYS[name][0];
      one.y += WAYS[name][1];
      one.reach = WAYS[name].slice(2);
    }
  }
  for (const one of all) pushed(one);
}

export const read = ram => [0, 1, 2, 3].map(i => {
  const at = PEOPLE + EACH * i;
  return {x: short(ram, at + X), y: short(ram, at + Y), does: ram[at + DOES],
    reach: [short(ram, at + REACH), short(ram, at + REACH + 2), ram[at + REACH + 4], ram[at + REACH + 5]]};
});

export function begin(machine, random) {
  if (!begin.first) {
    for (let i = 0; i < 10; i++) machine.run(0, 0);
    begin.first = machine.core.state().slice();
  }
  machine.core.load(begin.first);
  if (random() < 0.25) {   // from the start
    for (let i = random() * 40 | 0; i > 0; i--) machine.run(0, 0);
    return true;
  }
  // The two of a pair begin 72 dots apart, and only walls and blows change that.
  const from = (low, high) => low + (random() * (high - low + 1) | 0);
  const people = [];
  for (let side = 0; side < 2; side++) {
    const first = {x: from(LEFT, RIGHT), y: from(TOP, BOTTOM)};
    const second = random() < 0.4 ? {x: first.x + from(-12, 12), y: first.y + (random() < 0.5 ? 72 : -72) + from(-12, 12)}
      : {x: from(LEFT, RIGHT), y: from(TOP, BOTTOM)};
    if (random() < 0.15) Object.assign(random() < 0.5 ? first : second, {x: LEFT - 1, y: from(TOP, BOTTOM)});
    people.push(first, second);
  }
  for (const one of people) if (!isOut(one.x, one.y)) pushed(one);
  change(machine, memory => {
    memory.setUint32(FRAMES, 100 + (random() * 420 | 0), true);
    for (const [i, {x, y}] of people.entries()) {
      const at = PEOPLE + EACH * i, name = ["right", "left", "up", "down"][random() * 4 | 0];
      memory.setInt16(at + X, x, true);
      memory.setInt16(at + Y, y, true);
      const [, , a, b, w, h] = WAYS[name], [row, turned] = FACES[name];
      memory.setInt16(at + REACH, a, true);
      memory.setInt16(at + REACH + 2, b, true);
      memory.setUint8(at + REACH + 4, w);
      memory.setUint8(at + REACH + 5, h);
      memory.setInt16(at + LOOK, random() * 6 | 0, true);
      memory.setInt16(at + ROW, row, true);
      memory.setUint8(at + TURNED, turned);
    }
  });
  machine.run(0, 0);
  const now = score(machine.ram);
  return !now.over && now.left[0] > 0 && now.left[1] > 0;
}

export const score = ram => {
  const people = read(ram), stands = people.map(({x, y}) => !isOut(x, y));
  // How far those who are still there are from the middle, from 0 to about 1.
  const far = [0, 1].map(side => {
    const mine = people.filter((_, i) => i >> 1 === side && stands[i]);
    return mine.reduce((sum, {x, y}) => sum + Math.max(Math.abs(x - 72), Math.abs(y - 64)) / 67, 0) / (mine.length || 1);
  });
  return {over: ram[PAUSE] !== 0, points: [ram[POINTS], ram[POINTS + 1]], far,
    left: [0, 1].map(side => stands[2 * side] + stands[2 * side + 1])};
};
/* In a corner of the walls nobody can be pushed out. So that it does not pay to stay there, whoever
   has fewer wrestlers left or is further from the middle pays a little for it. */
export function judge(before, now) {
  const won = now.over ? [0, 1].map(side => +(now.points[side] !== before.points[side])) : [0, 0];
  const lost = side => Math.max(0, before.left[side] - now.left[side]);
  const worth = OUT * (lost(1) - lost(0)) + WIN * (won[0] - won[1])
    + (now.over ? 0 : HURRY * (now.left[0] - now.left[1]) + MIDDLE * (now.far[1] - now.far[0]));
  // Time costs both of them something, so that nobody only waits.
  return {reward: [worth - WAITS, -worth - WAITS], over: now.over};
}
export const about = ({over, left}) => [over && left[0] > 0 ? 1 : 0, over && left[1] > 0 ? 1 : 0, ...left];

/* How many blows it takes until somebody of each side is out, from each place and in the easiest
   direction. The first player can push nobody up or down. */
const DEEP = 16, WIDE = RIGHT - LEFT + 1, HIGH = BOTTOM - TOP + 1;
const ASIDE = [[8, 0], [-8, 0]], blows = [[...ASIDE, [0, 8], [0, -8]], ASIDE].map(ways => {
  const all = new Uint8Array(WIDE * HIGH);
  for (let i = 0; i < WIDE; i++) for (let j = 0; j < HIGH; j++)
    all[i * HIGH + j] = Math.min(...ways.map(([dx, dy]) => {
      const one = {x: LEFT + i, y: TOP + j};
      for (let count = 0; count < DEEP; count++) {
        if (isOut(one.x, one.y)) return count;
        one.x += dx;
        one.y += dy;
        pushed(one);
      }
      return DEEP;
    }));
  return all;
});
export const danger = ({x, y}, side) => isOut(x, y) ? 2.5 : 1 / (0.5 + blows[side][(x - LEFT) * HIGH + y - TOP]);

/* The ways through the arena to a place, in steps of 4 dots: how far it is from everywhere. There
   are 16 nets of such steps, and somebody at `x`, `y` stays on theirs until they meet a wall. */
const TILE = 4, ACROSS = 34, NEVER = 255, STEPS = [];
for (const dy of [-1, 0, 1]) for (const dx of [-1, 0, 1]) if (dx || dy)
  STEPS.push([dx, dy, [dy < 0 ? "up" : dy ? "down" : "", dx < 0 ? "left" : dx ? "right" : ""].filter(Boolean)]);
const netOf = ({x, y}) => (y - TOP & 3) * TILE + (x - LEFT & 3);
const cellOf = ({x, y}) => (y - TOP >> 2) * ACROSS + (x - LEFT >> 2);
const free = Array.from({length: TILE * TILE}, (_, net) => Uint8Array.from({length: ACROSS * ACROSS}, (_, i) => {
  const x = LEFT + net % TILE + i % ACROSS * TILE, y = TOP + (net >> 2) + (i / ACROSS | 0) * TILE, one = {x, y};
  pushed(one);
  return !isOut(x, y) && one.x === x && one.y === y ? 1 : 0;
}));
const known = new Map();
function waysTo(net, place) {
 const key = net * ACROSS * ACROSS + place;
  let ways = known.get(key);
  if (ways) return ways;
  known.set(key, ways = new Uint8Array(ACROSS * ACROSS).fill(NEVER));
  ways[place] = 0;
  const all = [place];
  for (const at of all) for (const [dx, dy] of STEPS) {
    const x = at % ACROSS + dx, y = (at / ACROSS | 0) + dy, next = y * ACROSS + x;
    if (x < 0 || y < 0 || x >= ACROSS || y >= ACROSS || ways[next] !== NEVER) continue;
    if (!free[net][next]) continue;
    ways[next] = ways[at] + 1;
    all.push(next);
  }
  return ways;
}

/* Somebody who thinks two thirds of a second ahead, for the first lessons: which way to go, and
   when to strike there, so that the others are nearer to the edge and their own pair is not. */
const AHEAD = 10, TRIED = 60, plans = new Map();
export function teach(ram, side) {
  const now = read(ram), mine = [2 * side, 2 * side + 1], theirs = [2 - 2 * side, 3 - 2 * side];
  const there = i => !isOut(now[i].x, now[i].y);
  if (!mine.some(i => there(i) && now[i].does !== STRIKES)) return [];
  const worth = all => all.reduce((sum, one, i) => sum + (i >> 1 === side ? -1.1 : 1) * danger(one, i >> 1), 0);
  const copy = all => all.map(one => ({...one}));
  const strike = all => {
    const next = copy(all);
    step(next, side, ["a"]);
    return worth(next) - worth(all);
  };
  const safe = all => mine.every(i => !there(i) || !isOut(all[i].x, all[i].y));
  let best = {gain: strike(now), names: ["a"]};
  if (best.gain > 0.3) return best.names;
  const ends = [];
  for (const [,, names] of STEPS) {
    const all = copy(now), goes = mine.some(i => there(i) && now[i].reach[0] === WAYS[names[0]][2]);
    for (let i = 1; i <= AHEAD; i++) {
      for (let frame = 0; frame < 4; frame++) step(all, side, names);
      if (!safe(all)) break;
      if (i === 1) ends.push([names, copy(all)]);
      // Whoever goes there already changes their mind only for something better.
      const gain = strike(all) * 0.93 ** i * (goes ? 1.05 : 1);
      if (gain > best.gain) best = {gain, names};
    }
  }
  if (best.gain > 0.004) return best.names;
  // Nobody is near: go where somebody can be pushed out from, and on the way not to the edge.
  // For two seconds it is one of the two, then the other, or a pair could dance with another for ever.
  const goals = [], turn = theirs[ram[FRAMES] >> 7], after = there(turn) ? turn : theirs.find(there);
  if (after !== undefined) for (const name of side ? ["right", "left", "up", "down"] : ["right", "left"]) {
    const [dx, dy] = WAYS[name], other = now[after], hit = {x: other.x + 8 * dx, y: other.y + 8 * dy};
    const spot = [12, 8, 4].map(far => ({x: other.x - far * dx, y: other.y - far * dy}))
      .find(one => !isOut(one.x, one.y) && free[netOf(one)][cellOf(one)]);
    if (!spot) continue;
    pushed(hit);
    const gain = danger(hit, 1 - side) - danger(other, 1 - side);
    if (gain > 0) goals.push([cellOf(spot), gain]);
  }
  const near = all => goals.reduce((most, [cell, gain]) => mine.reduce((most, i) => there(i)
    ? Math.max(most, gain * 0.97 ** waysTo(netOf(all[i]), cell)[cellOf(all[i])]) : most, most), 0)
    - 0.05 * mine.reduce((sum, i) => sum + Math.max(0, danger(all[i], side) - 0.4), 0);
  let [names, most] = [null, near(now) + 1e-6];
  // Whoever knows nothing better goes anywhere for a while, as that may open a way.
  const anywhere = () => ends.length ? ends[(ram[FRAMES] >> 5) * 5 % ends.length][0] : [];
  const keyOf = all => `${side},${after},${all.map(({x, y}) => `${x},${y}`)}`, key = keyOf(now), way = plans.get(key);
  if (way) return way.length ? way : anywhere();
  for (const [other, all] of ends) {
    const value = near(all);
    if (value > most) [names, most] = [other, value];
  }
  if (names) return names;
  if (!goals.length) return anywhere();
  // As both do the same, walls are in the way: try what else leads there, and remember it.
  if (plans.size > 20000) plans.clear();
  const seen = new Set(), all = [{all: now, names: null}];
  let found = null;
  for (let i = 0; i < all.length && i < TRIED && !found; i++) for (const [,, names] of STEPS) {
    const next = copy(all[i].all);
    for (let frame = 0; frame < 4; frame++) step(next, side, names);
    const place = mine.reduce((sum, i) => (sum * SPAN + next[i].x - FROM) * SPAN + next[i].y - FROM, 0);
    if (seen.has(place) || !safe(next)) continue;
    seen.add(place);
    all.push({all: next, names, from: all[i]});
    if (near(next) > most || strike(next) > 0.004) {
      found = all.at(-1);
      break;
    }
  }
  if (!found) plans.set(key, []);
  for (; found?.from; found = found.from)
    plans.set(keyOf(found.from.all), names = found.names);
  return names ?? anywhere();
}
