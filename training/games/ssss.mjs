/* Seesaw Space Security Squad, where two people push a cannon along a tilting beam, below the
   aliens that it shall shoot: https://github.com/jerellsworth/ssss. The addresses follow from its
   encounter.h, bg.h and physics.h, and were then found in the running game. This machine keeps
   its numbers of 16 bits from low to high for us, and swaps the bytes of each pair.

   One round is a part of a game: it begins in any wave, after some time of play. */

const GAME = 0x6c5a, STATE = GAME + 2, RUNS = 0, PLAYERS = GAME + 37, WAVE = GAME + 52, LIVES = GAME + 55;
const SCORE = GAME + 56, ALIENS = GAME + 65, CANNON = GAME + 70, FORCE = GAME + 72;
const BEAM = GAME + 0x4c + 34, FLY = GAME + 0x4c + 76, SPEED = GAME + 0x4c + 86, WAVES = 8;
const LIST = 0x668, PLACES = 80, KIND = 60, DOES = 97, ALIEN = 3, HORSE = 100;
export const HOW_LONG = 90;   // seconds

const short = (ram, at) => ram[at] | ram[at + 1] << 8;
const signed = (ram, at) => short(ram, at) << 16 >> 16;
const put = (ram, at, value) => { ram[at] = value & 255; ram[at + 1] = value >> 8 & 255; };

let game = null;   // the state at the beginning of a game for two
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!game) {
    idle(240);
    machine.press(["right"], [], 4, 26);
    machine.press(["down"], [], 4, 26);
    machine.press(["down"], [], 4, 26);
    machine.press(["start"], [], 4, 60);
    if (machine.ram[PLAYERS] !== 2 || machine.ram[STATE] !== RUNS) return null;
    game = core.state().slice();
  }
  core.load(game);
  idle(random() * 30 | 0);
  // From wave to wave the aliens push harder, and every fourth wave they fly twice as fast.
  const {ram} = machine, wave = 1 + (random() ** 2 * WAVES | 0), fast = 2 ** (wave >> 2);
  ram[WAVE] = wave;
  put(ram, FORCE, 160 * 1.1 ** wave | 0);
  put(ram, SPEED, fast);
  put(ram, SPEED - 6, Math.sign(signed(ram, SPEED - 6)) * fast);
  // Somebody was here before, who knew what to do, or did not.
  const names = [["left"], ["right"], ["a"], ["left", "a"], ["right", "a"], []];
  const able = [random() < 0.7, random() < 0.7];
  for (let i = random() < 0.75 ? random() * 260 | 0 : 0; i > 0; i--) {
    const [first, second] = [0, 1].map(side => able[side] && random() < 0.9 ? teach(machine.ram, side)
      : names[random() * names.length | 0]);
    machine.press(first, second, 4, 0);
    machine.ram[LIVES] = 3;
  }
  machine.ram[LIVES] = 1 + (random() * 3 | 0);
  return machine.ram[STATE] === RUNS && short(machine.ram, CANNON) > 0;
}

const things = ram => {
  const all = [];
  for (let i = 0; i < PLACES; i++) {
    const at = short(ram, LIST + 4 * i);
    if (at) all.push(at);
  }
  return all;
};

export const score = ram => ({over: ram[STATE] !== RUNS, lives: ram[LIVES], score: short(ram, SCORE),
  wave: ram[WAVE], left: ram[ALIENS]});

export function judge(before, now) {
  const more = now.score - before.score, horses = Math.floor(more / HORSE);
  const worth = 0.1 * (more - HORSE * horses) + 0.3 * horses
    - Math.max(0, before.lives - now.lives);
  return {reward: [worth, worth], over: now.over};
}
export const about = ({lives, score, wave}) =>
  [lives, lives, score, wave];

/* A player who keeps the cannon in the middle, for the first lessons. It slides down the beam all
   the faster the more that is tilted, so somebody has to push from below. Aliens that have landed
   push outwards, and fly away when somebody jumps down beside them. All in dots, and what pushes
   the cannon in the numbers of the game. */
const MIDDLE = 160, PUSH = 7, REACH = 44, HEAR = 10;
const PEOPLE = [GAME + 6, GAME + 10], LANDED = 2;
export function teach(ram, side) {
  const cannon = short(ram, CANNON);
  const [me, other] = [side, 1 - side].map(who => short(ram, short(ram, PEOPLE[who]) + 6));
  if (!me || !other || !cannon) return [];
  const middle = at => signed(ram, at + 26) / 64;
  const [x, theirs, its] = [me, other, cannon].map(middle);
  const slope = (short(ram, BEAM) - 512) / 32, stands = !ram[me + DOES];
  const wanted = 4 * Math.max(-1.2, Math.min(1.2, (MIDDLE - its) / 8)) - slope;
  const right = wanted > 0, good = at => (at < its) === right, needed = Math.abs(wanted) > 3;
  const go = (to, more = []) => Math.abs(to - x) < 2 ? more : [to < x ? "left" : "right", ...more];
  // Nobody has to leave the cannon alone for an alien when it is about to fall.
  const mine = needed && good(x) && (!good(theirs) || side === (right ? 0 : 1));
  if (!mine || Math.abs(wanted) < 5) {
    let near = null;
    for (const at of things(ram)) {
      if (ram[at + KIND] !== ALIEN || ram[at + DOES] !== LANDED) continue;
      const far = Math.abs(middle(at) - x);
      if (far < 120 && (far <= Math.abs(middle(at) - theirs) || mine) && (!near || far < near.far)) near = {far, at};
    }
    if (near) return go(middle(near.at), stands && near.far < REACH && near.far > HEAR / 2 ? ["a"] : []);
  }
  if (!needed) return go(its + (side ? 16 : -16));
  if (good(x)) {
    const hard = Math.abs(wanted) > PUSH && ram[me + 125] && !ram[me + 122];
    return [right ? "right" : "left", ...hard ? ["b"] : []];
  }
  // The other one is where somebody has to push, or it is up to the one whose side it is,
  // unless that one does nothing.
  const waits = signed(ram, other + 34) === 0;
  if (good(theirs) || side !== (right ? 0 : 1) && !waits) return go(its + (right ? 20 : -20));
  return [right ? "left" : "right", ...stands && Math.abs(x - its) < 30 ? ["a"] : []];
}
