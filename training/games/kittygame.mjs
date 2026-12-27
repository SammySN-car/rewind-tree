/* Kitty Game, where two cats look for lost kittens in a house that is another one each time:
   https://github.com/CanyonTurtle/kittygame. The addresses follow from game_state.rs and
   entities.rs there at version 1.3.0, and were then found in the running game.

   One round is one level, any of the first 25, and often the cats are somewhere in it already. The
   picture follows the first player, so it does not matter to them how far the other one goes. */

import {waysIn} from "../../web/play/engine/rooms.js";

const CHANCE = 0x60d0, MODE = 0x620c, PLAYS = 5, CLEAR = 2, LEVEL = 0x63d4, TIME = 0x63c4, SCORE = 0x63dc, LEVELS = 25;
const CATS = [0x6104, 0x6140], FLIES = 0x2c, STATE = 0x24, LOOKS = 0x2b;
const ROOMS = {at: 0x6218, count: 0x6220, step: 28, tile: 5}, MIDDLE = [6, 5];
const KITTENS = {at: 0x63a4, count: 0x63ac, step: 48, found: 0x29, middle: [4, 3]};
export const HOW_LONG = 60;   // seconds
export const BLIND = true;    // it never looks at its own picture

const word = (ram, at) => ram[at] | ram[at + 1] << 8 | ram[at + 2] << 16 | ram[at + 3] << 24;
/* What is written to `ram` is lost, as that is a copy here. But a state begins with the memory. */
function change({core}, how) {
  const state = core.state().slice();
  how(new DataView(state.buffer, state.byteOffset, 65536));
  core.load(state);
}

let menu = null;   // the state in the menu, where the clock is chosen already
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!menu) {
    idle(200);
    machine.press(["a"], [], 5, 60);
    machine.press(["right"], [], 5, 20);
    menu = core.state().slice();
  }
  core.load(menu);
  const level = 1 + (random() ** 1.5 * LEVELS | 0);
  change(machine, memory => {
    // What the house will be follows from an odd number of 16 bytes.
    for (let i = 0; i < 16; i++) memory.setUint8(CHANCE + i, random() * 256 | (i ? 0 : 1));
    memory.setUint32(LEVEL, level, true);
    memory.setUint32(TIME, 60 * (10 + (random() * 60 | 0)), true);
  });
  machine.press(["a"], [], 5, 60);
  if (level === 1) machine.press(["a"], [], 5, 20);   // somebody explains the game
  machine.press([], ["a"], 5, 5);
  const {ram} = machine;
  if (ram[MODE] !== PLAYS || ram[CATS[1] + FLIES] === 2 || word(ram, LEVEL) !== level) return null;
  const count = word(ram, KITTENS.count), rooms = word(ram, ROOMS.count);
  change(machine, memory => {
    const kittens = memory.getUint32(KITTENS.at, true), house = memory.getUint32(ROOMS.at, true);
    // Some have been found, but not all.
    for (let i = random() < 0.4 ? random() * count | 0 : 0; i > 0; i--) {
      const at = kittens + KITTENS.step * i;
      memory.setUint8(at + KITTENS.found, 1);
      memory.setUint8(at + KITTENS.found + 1, random() * 2 | 0);
    }
    for (const cat of CATS) if (random() < 0.6) {
      const room = house + ROOMS.step * (random() * rooms | 0);
      for (const [i, wide] of [[0, 20], [1, 24]]) {
        const start = memory.getInt32(room + 12 + 4 * i, true), size = memory.getUint32(room + wide, true);
        memory.setFloat32(cat + 4 * i, ROOMS.tile * (start + 1) + 3 + random() * (ROOMS.tile * (size - 2) - 20) | 0, true);
      }
    }
    if (random() < 0.05) memory.setUint8(CATS[random() * 2 | 0] + FLIES, 1);
  });
  idle(2 + (random() * 8 | 0));
  return machine.ram[MODE] === PLAYS;
}

const ways = ram => waysIn(ram, ROOMS, KITTENS, CATS, MIDDLE);
export const score = ram => {
  const all = ways(ram), over = ram[MODE] !== PLAYS;
  return {over, clear: ram[MODE] === CLEAR, score: word(ram, SCORE), left: all?.left ?? 0,
    level: word(ram, LEVEL), far: all?.far ?? 0};
};

/* Both win and lose together. They are drawn to two different kittens. What they get for coming
   nearer they lose again when they go away, so there is nothing to win by walking around. */
export function judge(before, now) {
  const found = Math.max(0, before.left - now.left);
  const worth = found + 0.1 * Math.max(0, now.score - before.score - found) - 0.004 + (now.clear ? 1 : 0)
    + (now.over || found ? 0 : 0.002 * (before.far - now.far));
  return {reward: [worth, worth], over: now.over};
}
export const about = ({left, clear, level}) => [clear ? 1 : 0, clear ? 1 : 0, left, level];

/* A cat that goes where the way leads, for the first lessons. A leap is up to 90 dots high, and
   higher up it goes along a wall: who leaps against it may leap again from there. */
const SITS = 0, HUGS = 3, HANGS = 4, LEAP = 70, SPEEDS = 8;
export function teach(ram, side) {
  const all = ways(ram), way = all?.ways[side];
  if (!way) return [];
  const {house, people} = all, [x, y] = people[side], [dx, dy] = [way.x - x, way.y - y];
  const cat = CATS[side], does = ram[cat + STATE], {tile} = ROOMS;
  const wall = (right, up) => {   // how many tiles it is to a wall, at the height of so many above
    for (let i = 1; i < 60; i++) if (house.wall(Math.floor(x / tile) + (right ? i : -i), Math.floor(y / tile) - up)) return i;
    return 60;
  };
  const speed = new DataView(ram.buffer, ram.byteOffset).getFloat32(cat + SPEEDS, true);
  const toward = dx < 0 ? "left" : "right";
  if (does === HUGS && dy > 0) return [ram[cat + LOOKS] ? "left" : "right"];
  if (dy > 8) {   // down
    if (does === HANGS) return [];
    return Math.abs(dx) > 2 ? [toward] : [];
  }
  if (does === HANGS) return [toward, "a"];   // along the ceiling
  let floor = 0;   // how far down it is
  while (floor < 30 && !house.wall(Math.floor(x / tile), Math.floor(y / tile) + floor + 1)) floor++;
  if (dy < -8 && (floor * tile - dy > LEAP || does === HUGS)) {
    const up = Math.min(8, -dy / tile - 1 | 0), [left, right] = [wall(false, up), wall(true, up)];
    const costs = [left + dx / 40 + 4 * speed, right - dx / 40 - 4 * speed];   // it does not turn easily
    if (Math.min(left, right) < 60) return [costs[0] < costs[1] ? "left" : "right", "a"];
  }
  const names = Math.abs(dx) > 5 ? [toward] : [];
  if (dy < -8 || names.length && Math.abs(speed) < 0.5 && does !== SITS) names.push("a");
  return names;
}
