/* Pickleball: 1985 Edition, doubles with somebody against two of the game's own players:
   https://github.com/mercurious/nes-pickleball
   Its RAM_MAP.md says where everything is, and all of it was then found in the running game.

   One round is one rally, from the moment the ball is dropped for the serve until it is dead. It
   may also begin in the middle of a rally. */

import {DEAD, DROPS, FLIES, HARD, LAST, LINES, LOB, MIDDLE, NEAR, FAR, NET, OUT, RALLY, SOFT, act, fly, isNear, lead, newBall,
  newPlayer, readBall, readPlayer} from "./pickleball-rules.mjs";

const STATE = 0x3b, SINCE = 0x3c, HITTER = 0x29, SHOTS = 0x28, HUMAN = 0x444, ACTIVE = 0x440, AFTER = 0x45c;
const TEAMS = 0x43c, MODE = 0x480, LEVEL = 0x481, POINTS = 0x483, TEAM = 0x487, SERVES = 0x488, SERVER = 0x489;
const LETS = 0x48f, WHY = 0x490, WINNER = 0x491, CALL = 0x7fa, READY = 2, TOGETHER = 2, LET = 3;
export const HOW_LONG = 60;   // seconds

const ACTIONS = [[], ["left"], ["right"], ["up"], ["down"], ["left", "up"], ["left", "down"], ["right", "up"],
  ["right", "down"]].flatMap(way => [way, [...way, "a"], [...way, "b"]]);

let game = null;   // the state at the beginning of a match
export function begin(machine, random) {
  const {core} = machine, from = (low, high) => low + random() * (high - low) | 0;
  if (!game) {
    for (let i = 0; i < 100; i++) machine.run(0, 0);
    for (let i = 0; i < TOGETHER; i++) machine.press(["right"], []);
    machine.press(["start"], [], 4, 30);
    if (machine.ram[MODE] !== TOGETHER || machine.ram[HUMAN] !== 1) return null;
    game = core.state().slice();
  }
  core.load(game);
  const {ram} = machine, level = from(1, 6), team = from(0, 2);
  ram[LEVEL] = ram[TEAMS] = ram[TEAMS + 1] = level;
  ram[POINTS] = from(0, 10);
  ram[POINTS + 1] = from(0, 10);
  ram[TEAM] = team;
  ram[SERVES] = from(1, 3);
  ram[SERVER] = 2 * team + from(0, 2);
  ram[LETS] = random() < 0.8 ? 1 : 0;
  ram[STATE] = 0;   // the next rally
  for (let i = 0; i < 8 && ram[STATE] !== DROPS; i++) {
    machine.run(0, 0);
    ram[CALL] = READY;   // nobody has to hear the score
  }
  if (ram[STATE] !== DROPS) return false;
  // Somebody was here before, who knew what to do, or did not.
  const able = [random() < 0.8, random() < 0.8];
  for (let i = random() < 0.6 ? random() * 60 | 0 : 0; i > 0; i--) {
    const [first, second] = [0, 1].map(side => able[side] || ram[STATE] === DROPS ? teach(ram, side)
      : ACTIONS[from(0, ACTIONS.length)]);
    machine.press(first, second, 4, 0);
  }
  return ram[STATE] >= DROPS && ram[STATE] <= RALLY;
}

/* After a volley nobody may run into the kitchen for a moment, even if the ball is dead already. */
export const score = ram => ({
  over: ram[STATE] > DEAD || ram[STATE] < DROPS || ram[STATE] === DEAD && (ram[SINCE] > 12 || ram[WHY] === LET
    || !ram[AFTER] && !ram[AFTER + 1] && !ram[AFTER + 2] && !ram[AFTER + 3]),
  dead: ram[STATE] === DEAD, let: ram[WHY] === LET, winner: ram[WINNER], shots: ram[SHOTS],
  hitter: ram[HITTER] < 4 && ram[STATE] !== DROPS ? ram[HITTER] >> 1 : -1});

/* A rally is worth 1 to the whole team. Until then it is worth a little to have hit the ball last;
   when the others hit it back, that is lost again. */
const HIT = 0.1;
const hopes = ({hitter}) => hitter < 0 ? 0 : hitter ? -HIT : HIT;
export function judge(before, now) {
  const reward = !now.over ? hopes(now) - hopes(before) : !now.dead || now.let ? 0 : now.winner ? -1 : 1;
  return {over: now.over, reward: [reward, reward]};
}
/* Whether they won, whether they lost, and how many shots there were. */
export const about = ({dead, let: again, winner, shots}) =>
  [dead && !again && !winner ? 1 : 0, dead && !again && winner ? 1 : 0, shots];

/* A player who follows rules, for the first lessons. Whoever is nearer to where the ball will be goes
   there, and tries in the head what comes out of each shot: best is one that nobody can reach. The
   other one covers their half, near the kitchen as soon as that is allowed. */
const DOT = 256, LONG = 100;
const ball = newBall(), shot = newBall(), one = newPlayer(), tries = newPlayer(), mate = newPlayer();
const rivals = [newPlayer(), newPlayer()];
const REACT = [16, 16, 12, 8, 4, 2], AHEAD = 14, ASIDE = 18;
let quick = 0;   // after how many frames the others start
/* How good it is to have hit the ball like this, from -1 to 1. */
function worth(team) {
  if (shot.state === DEAD) return shot.loser === team ? -1 : 1;
  let late = 40;
  for (let t = 1; t < LONG; t++) {
    fly(shot);
    if (shot.state === DEAD) return shot.loser === team ? -1 : late > 0 ? 0.6 + late / 100 : late / 40;
    if (shot.z >= 26 * DOT || shot.y >= NET * DOT !== (team === 1) || shot.shots === 2 && !shot.bounces) continue;
    for (const i of [0, 1]) {
      const {x, y, speed} = rivals[i];
      const across = Math.abs(shot.x - x) / DOT - ASIDE, along = Math.abs(shot.y - y) / DOT - AHEAD;
      late = Math.min(late, Math.max(0, across, along) * DOT / speed + quick - t);
    }
  }
  return late / 40;
}
/* Where to meet the ball: the first place that somebody reaches in time. */
const place = {t: 0, x: 0, y: 0, need: 0};
function meets(who, found) {
  const near = isNear(who.slot), s = near ? 1 : -1, kitchen = LINES[near ? 0 : 1];
  Object.assign(shot, ball);
  let best = 999;
  found.t = -1;
  for (let t = 1; t < LONG && shot.state !== DEAD; t++) {
    fly(shot);
    if (shot.state === DEAD) break;
    const y = shot.y / DOT, x = shot.x / DOT;
    if (shot.z >= 20 * DOT || y >= NET !== near || shot.shots < 3 && !shot.bounces) continue;
    let ty = y + 5 * s;
    if (!shot.bounces && (ty - kitchen) * s < 3) ty = kitchen + 3 * s;
    if ((ty - y) * s > 12) continue;
    const dx = Math.max(0, Math.abs(who.x / DOT - x) - 10), dy = Math.abs(who.y / DOT - ty);
    const need = Math.max(dx, dy) * DOT / who.speed + 3 - t;
    if (need >= best) continue;
    best = need;
    Object.assign(found, {t, x, y: ty, need});
    if (need <= 0) break;
  }
  return found;
}
const KINDS = [HARD, SOFT, LOB];
const WAYS = [[0, 0], [-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [-1, 1], [1, -1], [1, 1]];
const found = {...place}, theirs = {...place};
export function teach(ram, side) {
  const slot = side, team = 0, near = true, s = 1;
  readBall(ram, ball);
  readPlayer(ram, slot, one);
  if (ball.state === DROPS) {
    // The higher the ball is hit, the farther it goes. A button only counts when it was up before.
    return ram[SERVER] === slot && ball.z < 21 * DOT && ball.z > 3 * DOT ? ["a"] : [];
  }
  quick = REACT[ram[LEVEL]] ?? 8;
  for (const i of [0, 1]) readPlayer(ram, 2 + i, rivals[i]);
  readPlayer(ram, 1 - slot, mate);
  const comes = ball.state !== DEAD && ball.hitter >> 1 !== team;
  // A ball that will be out is left alone.
  let lets = false;
  if (comes && !ball.bounces) {
    Object.assign(shot, ball);
    while (shot.state !== DEAD && !shot.bounces) fly(shot);
    lets = shot.state === DEAD;
  }
  const mine = comes && !lets && meets(one, found).t > 0
    && (!(meets(mate, theirs).t > 0) || found.need < theirs.need || found.need === theirs.need && found.t <= theirs.t);
  let x = MIDDLE, y = near ? NEAR + 2 : FAR - 2;
  if (mine) {
    if (found.t < 16 && one.swings <= LAST) {
      let most = -2, does = null;
      // Who swings already can only choose where to go meanwhile.
      const swings = one.swings > 0;
      for (let wait = 0; wait < (swings ? 1 : 3); wait++) for (const [dx, dy] of WAYS) for (const kind of swings ? [-1] : KINDS) {
        Object.assign(shot, ball);
        Object.assign(tries, one);
        // Down and B is a lob, so the way belongs to the shot.
        if (kind === LOB ? dy !== 1 : kind === SOFT && dy === 1) continue;
        for (let t = 0; t < 4 * wait + 10 && shot.hitter === ball.hitter && shot.state !== DEAD; t++) {
          act(tries, dx, dy, t === 4 * wait ? kind : -1, shot);
          if (shot.state !== DEAD) fly(shot);
        }
        if (shot.hitter === ball.hitter && shot.state !== DEAD) continue;
        if (shot.hitter === ball.hitter && shot.loser !== team) continue;
        const good = worth(team) - 0.01 * wait;
        if (good > most) [most, does] = [good, [dx, dy, wait ? -1 : kind]];
      }
      if (does && most > -0.95) return names(...does);
    }
    [x, y] = [found.x + (one.x / DOT < found.x ? -8 : 8), found.y];
  } else {
    if (!(ram[TEAM] === team && ball.shots < 3)) y = LINES[near ? 0 : 1] + 4 * s;
    x = MIDDLE + (one.x < mate.x || one.x === mate.x && side === 0 ? -36 : 36);
  }
  const dx = x - one.x / DOT, dy = y - one.y / DOT;
  return names(Math.abs(dx) > 3 ? Math.sign(dx) : 0, Math.abs(dy) > 3 ? Math.sign(dy) : 0, -1);
}
const names = (dx, dy, kind) => [...dx ? [dx < 0 ? "left" : "right"] : [], ...dy ? [dy < 0 ? "up" : "down"] : [],
  ...kind < 0 ? [] : [kind === HARD ? "a" : "b"]];
