/* Mega KharBal Deluxe, football with cars that fly, two against two:
   https://github.com/Jan-Sikusi/mega-kharbal-deluxe
   The addresses are those of its engine.mjs, which keeps everything in words from 0xFF8000 on, and
   were then found in the running game. This machine keeps such words from low to high for us.

   One round goes on until somebody scores. It begins with a kickoff, or in the middle of the game
   with everybody anywhere. Mostly both people are in one team against two of the game's own
   drivers, who are easy, medium or hard. In some rounds they are in different teams, as the visitor
   may choose that too. */

import {BALL, BOOST, CARS, DOWN, DRAG, JUMP, LEFT, RIGHT, TANK, UP, bounce, newBall, newCar, readBall, readCar,
  roll, step, word} from "./mega-kharbal-deluxe-rules.mjs";

const DELAY = 0x804c, HUMAN = 0x804e;
const TITLE = 0x8090, PAIRS = 0x8094, SIDES = [0x8098, 0x809a, 0x809c, 0x809e];
const FINISHED = 0x8d2a, SECONDS = 0x8d26, LEVEL = 0x8c34, COUNT = 0x8c38, SEED = 0x8d38, THINK = 0x8c40;
const GOALS = [0x8010, 0x8030];   // of those who defend the left and the right goal
// In a car: places, then speeds in quarters of a dot, and so on.
const FUEL = 12, HEAD = 18, ANGLE = 20, VX = 0x200, VY = 0x202, MIDDLE = [160, 112], FAR = 868;
export const HOW_LONG = 60;   // seconds
const APART = 0.12;    // of the rounds, in which the two people play against each other

const put = (ram, at, value) => { ram[at] = value & 255; ram[at + 1] = value >> 8 & 255; };

const ACTIONS = [[], ["left"], ["right"], ["up"], ["down"], ["left", "up"], ["left", "down"], ["right", "up"],
  ["right", "down"]]
  .flatMap(way => [way, [...way, "b"], [...way, "y"]]);

let game = null;   // the state at the beginning of a match
export function begin(machine, random) {
  const {core} = machine, from = (low, high) => low + random() * (high - low) | 0;
  if (!game) {
    for (let i = 0; i < 240; i++) machine.run(0, 0);
    machine.press(["start"], []);
    machine.press(["right"], []);
    machine.press(["start"], []);
    machine.press(["right"], []);
    machine.press(["start"], [], 4, 40);
    if (word(machine.ram, TITLE) || !word(machine.ram, HUMAN) || !word(machine.ram, PAIRS)) return null;
    game = core.state().slice();
  }
  core.load(game);
  const {ram} = machine, versus = random() < APART, left = from(0, 2);
  put(ram, SIDES[0], left);
  put(ram, SIDES[1], versus ? 1 - left : left);
  put(ram, PAIRS, versus && random() < 0.4 ? 0 : 1);
  put(ram, LEVEL, from(0, 3));
  put(ram, DRAG, random() < 0.8 ? 2 : from(0, 4));
  put(ram, SEED, from(0, 65536));
  put(ram, SECONDS, 300);
  // As after a goal, but at once.
  put(ram, DELAY, 1);
  machine.run(0, 0);
  if (random() < 0.3) put(ram, COUNT, from(31, 36));
  else {
    put(ram, COUNT, 0);
    for (const car of CARS) {
      const [head, angle] = [[8, 0], [10, 4], [2, 8], [6, 12], [4, 16], [5, 20], [1, 24], [9, 28]][from(0, 8)];
      const values = {[0]: from(-600, 920), [2]: from(-190, 410), [FUEL]: from(0, TANK + 1), [HEAD]: head, [ANGLE]: angle,
        [VX]: from(-16, 17), [VY]: from(-16, 17)};
      for (const [at, value] of Object.entries(values)) put(ram, car + +at, value);
    }
    const flies = random() < 0.4;
    for (const [i, value] of [from(-560, 880), from(-180, 400), flies ? from(0, 200) : 0,
      from(-24, 25), from(-20, 21), flies ? from(-20, 30) : 0].entries()) put(ram, BALL + 2 * i, value);
    for (const i of [1, 2, 3]) put(ram, THINK + 8 * i, from(0, 8));
  }
  machine.run(0, 0);
  // Somebody was here before, who knew what to do, or did not.
  const able = [random() < 0.7, random() < 0.7];
  for (let i = random() < 0.6 ? random() * 24 | 0 : 0; i > 0 && !word(ram, DELAY); i--) {
    const [first, second] = [0, 1].map(side => able[side] ? teach(ram, side) : ACTIONS[from(0, ACTIONS.length)]);
    machine.press(first, second, 4, 0);
  }
  return !word(ram, DELAY) && !word(ram, FINISHED);
}

export function score(ram) {
  const at = CARS.slice(0, 2).map(car => [word(ram, car), word(ram, car + 2)]);
  return {goals: GOALS.map(at => word(ram, at)), teams: SIDES.slice(0, 2).map(at => word(ram, at)),
    ball: [word(ram, BALL), word(ram, BALL + 2)], at, over: !!word(ram, FINISHED) || !!word(ram, TITLE)};
}

/* A goal is worth 1 to the whole team. On the way there it is worth a little to have the ball
   further ahead, and to have somebody near it; what is gained by that is lost on the way back. */
const AHEAD = 0.3, NEAR = 0.1;
const hopes = ({ball: [x, y], at, teams}) => [0, 1].map(side => {
  const team = at.filter((_, one) => teams[one] === teams[side]);
  const near = Math.min(...team.map(([cx, cy]) => Math.hypot(cx - x, cy - y)));
  return AHEAD * (teams[side] ? -1 : 1) * (x - MIDDLE[0]) / FAR - NEAR * Math.min(1, near / 800);
});
export function judge(before, now) {
  const goals = now.goals.map((all, i) => all - before.goals[i]), scored = goals[0] !== 0 || goals[1] !== 0;
  const [was, is] = [hopes(before), hopes(now)];
  const reward = [0, 1].map(side => scored ? Math.sign(goals[now.teams[side]] - goals[1 - now.teams[side]])
    : now.over ? 0 : is[side] - was[side]);
  return {reward, over: scored || now.over};
}
/* The goals of each one's team, those against the first one, and whether they were together. */
export const about = ({goals, teams}) =>
  [goals[teams[0]], goals[teams[1]], goals[1 - teams[0]], teams[0] === teams[1] ? 1 : 0];


/* A driver who follows rules, for the first lessons. All places are turned so that the own goal is on
   the left, and are counted from the middle. Whoever can be behind the ball first goes there, and near
   it tries some ways to hit it in the head, with the rules of the game. The other one waits between
   the ball and their own goal. */
const LONG = 30, WAY = Array.from({length: LONG + 1}, () => [0, 0, 0]);
const ball = newBall(), car = newCar(), other = newCar(), shot = newBall(), tries = newCar();
function ballsWay(from) {
  Object.assign(shot, from);
  for (let i = 0; i <= LONG; i++) {
    [WAY[i][0], WAY[i][1], WAY[i][2]] = [shot.x, shot.y, shot.z];
    for (let k = 0; k < 4; k++) {
      roll(shot);
      bounce(shot);
    }
  }
}
/* About how many frames a car needs to get to a place. It has eight directions. */
const FAST = 26, SLOW = 16;
function needs({x, y, vx, vy, fuel}, tx, ty) {
  const dx = tx - x, dy = ty - y, ax = Math.abs(dx), ay = Math.abs(dy);
  const far = Math.max(ax, ay) + 0.45 * Math.min(ax, ay);
  const quick = Math.min(far, fuel * FAST / 4), wrong = far > 1 ? 1 - (dx * vx + dy * vy) / (far * SLOW) : 0;
  return quick / (FAST / 4) + (far - quick) / (SLOW / 4) + 6 * Math.max(0, wrong);
}
/* When a car can be behind the ball, and where. */
const goalAt = y => Math.max(-70, Math.min(70, 0.5 * y));
function meets(one, turned) {
  const found = {need: 999, x: 0, y: 0};
  for (let i = 0; i <= LONG; i++) {
    const [bx, by, bz] = WAY[i], x = turned * (bx - 160), y = by - 112;
    if (bz > 34 && i < LONG) continue;
    const slope = (goalAt(y) - y) / Math.max(120, FAR - x);
    found.x = x - 22;
    found.y = y - Math.max(-10, Math.min(10, 26 * slope));
    found.need = needs(one, 160 + turned * found.x, 112 + found.y) + (turned * (one.x - 160) < x - 12 ? 0 : 24);
    if (found.need <= 4 * i) break;
  }
  return found;
}

/* Which buttons lead a car to a place, as the bits of the game. */
function towards(one, tx, ty, room = 3) {
  const x = one.x + one.vx / 4, y = one.y + one.vy / 2;
  return (x < tx - room ? RIGHT : x > tx + room ? LEFT : 0) | (y < ty - room ? DOWN : y > ty + room ? UP : 0);
}
/* What a try is worth: how far the ball is ahead at the end, and all the more a goal. */
const FRAMES = 40, AFTER = 70;
function worth(turned, rivals, side, boost, jump) {
  Object.assign(shot, ball);
  Object.assign(tries, car);
  let pad = 0, first = 0, goal = 0, t = 0;
  for (; t < FRAMES && !shot.hit && !goal; t++) {
    if (t % 4 === 0) {
      const steps = t / 4;
      pad = towards(tries, shot.x - turned * 4, shot.y - side, 2) | (boost ? BOOST : 0);
      if (tries.z) pad = pad & ~15 | tries.held;
      if (jump >= 0 && (steps === jump || steps === jump + 2)) pad = pad & ~BOOST | JUMP;
      if (!t) first = pad;
    }
    goal = step(tries, shot, pad);
  }
  if (!shot.hit) return null;
  // Then it goes on alone, until somebody of the others is in its way.
  const hit = t;
  let stopped = 0;
  for (; t < hit + AFTER && !goal && !stopped; t++) {
    roll(shot);
    goal = bounce(shot);
    if (shot.z < 16) for (const one of rivals) {
      if (Math.abs(one.x + one.vx * t / 8 - shot.x) < 24 && Math.abs(one.y + one.vy * t / 8 - shot.y) < 21) stopped = 1;
    }
  }
  const ahead = turned * (shot.x - 160) / FAR;
  return {first, value: goal ? turned * goal * 3 - t / 200
    : ahead - 0.3 * Math.max(0, ahead) * Math.abs(shot.y - 112) / 320 - 0.2 * stopped - hit / 200};
}
const AIMS = [-12, -6, 0, 6, 12], JUMPS = [-1, 0, 1, 2, 3, 5];
const people = [newCar(), newCar()];
const NAMES = [[LEFT, "left"], [RIGHT, "right"], [UP, "up"], [DOWN, "down"], [JUMP, "y"], [BOOST, "b"]];
const names = pad => NAMES.filter(([bit]) => pad & bit).map(([, name]) => name);

export function teach(ram, side) {
  const team = word(ram, SIDES[side]), turned = team ? -1 : 1;
  readCar(ram, side, car);
  readCar(ram, 1 - side, other);
  readBall(ram, ball);
  ballsWay(ball);
  const mine = meets(car, turned);
  let first = true;
  if (word(ram, SIDES[1 - side]) === team) {
    const still = Math.abs(other.vx) + Math.abs(other.vy) < 2;
    const theirs = meets(other, turned).need + (still ? 60 : 0);
    first = mine.need < theirs || mine.need === theirs && side === 0;
  }
  const x = turned * (car.x - 160), y = car.y - 112, bx = turned * (ball.x - 160), by = ball.y - 112;
  const near = Math.abs(bx - x) < 220 && Math.abs(by - y) < 160;
  if (near && (first || Math.abs(bx - x) < 90) && !car.surface) {
    const rivals = [];
    for (const which of word(ram, PAIRS) ? [0, 1, 2, 3] : [0, 1]) {
      if (word(ram, SIDES[which]) === team) continue;
      rivals.push(readCar(ram, which, people[rivals.length]));
    }
    let best = null;
    for (const aim of AIMS) for (const boost of car.fuel ? [1, 0] : [0]) for (const jump of car.z ? [-1, 0] : JUMPS) {
      const one = worth(turned, rivals, aim, boost, jump);
      if (one && (!best || one.value > best.value)) best = one;
    }
    if (best && best.value > bx / FAR + 0.05) return names(best.first);
  }
  let to = [mine.x, mine.y], fast = true;
  if (!first) [to, fast] = [[Math.max(-820, Math.min(bx - 260, 200)), 0.4 * by], x > bx];
  else if (x > bx - 12) {
    // Round the ball, not through it: that would be the wrong way.
    const round = Math.abs(y - by) < 50 && x - bx < 90;
    to = [Math.max(-850, Math.min(mine.x, bx) - 40), round ? by + (by > 0 ? -46 : 46) : mine.y];
  }
  const pad = towards(car, 160 + turned * to[0], 112 + to[1]);
  return names(fast && pad && !car.z && Math.abs(to[0] - x) + Math.abs(to[1] - y) > 70 ? pad | BOOST : pad);
}
