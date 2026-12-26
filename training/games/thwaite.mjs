/* Thwaite, where two people defend a town together: https://github.com/pinobatch/thwaite-nes
   The addresses follow from the order of the variables in its source at version 0.04.

   One round is one hour of a night, any of them, and with some houses gone already. */

const STATE = 0x3c, ACTIVE = 2, REWARD = 3, PLAYERS = 0x3d, HOUSES = 0x3cc, COUNT = 12;
const DAY = 0x3db, HOUR = 0x3dc, AMMO = 0x3e4, SILOS = [2, 9];
// The missiles that fall, how far down they are and on which house; it is hit at 200.
const DOWN = 0x414, TARGET = 0x4b4, MANY = 16, LOW = 188;
export const HOW_LONG = 100;   // seconds

let menu = null;   // the state just before a new game for two begins
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!menu) {
    idle(200);
    machine.press(["start"], [], 5, 95);
    machine.press(["down"], [], 5, 35);
    machine.press(["a"], [], 5, 160);   // now somebody explains the game
    if (machine.ram[PLAYERS] !== 2) return null;
    menu = core.state().slice();
  }
  core.load(menu);
  const {ram} = machine, day = random() * 7 | 0, hour = random() * 5 | 0;
  ram[DAY] = day;
  ram[HOUR] = hour;
  if (random() < 0.5)
    for (let i = random() * 6 | 0; i > 0; i--) ram[HOUSES + (random() * COUNT | 0)] = 0;
  // One of the two needs something to shoot from, and mostly both have it.
  if (random() < 0.8) for (const silo of SILOS) ram[HOUSES + silo] = 1;
  else ram[HOUSES + SILOS[random() * 2 | 0]] = 1;
  ram[AMMO] = ram[AMMO + 1] = 0;
  for (let i = 0; i < 60; i++) {
    machine.press(["a"], [], 3, 4 + (random() * 4 | 0));
    if (machine.ram[STATE] === ACTIVE && machine.ram[AMMO] + machine.ram[AMMO + 1] > 14) {
      idle(random() * 30 | 0);
      return machine.ram[DAY] === day;
    }
  }
  return null;
}

export const score = ram => ({state: ram[STATE],
  down: ram.slice(DOWN, DOWN + MANY), target: ram.slice(TARGET, TARGET + MANY),
  ammo: [ram[AMMO], ram[AMMO + 1]],
  houses: Array.from(ram.subarray(HOUSES, HOUSES + COUNT), house => house ? 1 : 0)});

/* Both win and lose together. */
export function judge(before, now) {
  let worth = 0;
  for (const [i, house] of before.houses.entries())
    if (house && !now.houses[i]) worth -= SILOS.includes(i) ? 1.5 : 1;
  // One that is gone before it was low has been shot down.
  for (const [i, down] of before.down.entries())
    if (down && down < LOW && (!now.down[i] || now.down[i] < down))
      worth += before.houses[before.target[i]] ? 0.15 : 0.02;
  // Fireworks are for missiles.
  for (const side of [0, 1]) if (now.ammo[side] < before.ammo[side]) worth -= 0.01;
  return {reward: [worth, worth], over: now.state !== ACTIVE};
}
const left = houses => houses.reduce((sum, house) => sum + house, 0);
export const about = ({houses, ammo, state}) =>
  [left(houses), left(houses), ammo[0] + ammo[1], state === REWARD ? 1 : 0];

/* Somebody who plays by rules, for the first lessons: which buttons they would hold now. They look
   for the missile that hits first and that nobody has dealt with, and shoot at where it will be.
   A firework flies 4 dots a frame and then burns for 27 frames, 12 dots around it. */
const MARK_X = 0x4de, MARK_Y = 0x4e2, SPEED = 0x4e4, KEYS = 0x34, FIRED = 0x80;
const MISSILES = {x: 0x3e8, y: 0x410, dx: [0x438, 0x44c], dy: [0x460, 0x474], type: 0x49c,
  target: 0x4b0, time: 0x4c4, aim: 0x4d8}, BALLOON = 2, OWN = 4, ALL = 20;
const BURNING = {x: 0x4ee, y: 0x4f6, time: 0x4fe}, LONG = 27, SILO_X = [64, 192], SILO_Y = 176;
const HIT = 200, SIDEWAYS = {left: 8, right: 248};
export function teach(ram, side) {
  const speed = (high, low) => ((ram[high] << 8 | ram[low]) << 16 >> 16) / 256;
  const x = ram[MARK_X + side], y = ram[MARK_Y + side];
  const across = speed(SPEED + 2 + side, SPEED + side);
  const down = speed(SPEED + 6 + side, SPEED + 4 + side);
  const fires = [];   // where, and from when to when
  for (let i = 0; i < OWN; i++) if (ram[MISSILES.y + i]) {
    const from = ram[MISSILES.time + i];
    fires.push([ram[MISSILES.target + i], ram[MISSILES.aim + i], from, from + LONG]);
  }
  for (let i = 0; i < 8; i++) if (ram[BURNING.time + i] < LONG)
    fires.push([ram[BURNING.x + i], ram[BURNING.y + i], 0, LONG - ram[BURNING.time + i]]);
  let best = null;
  for (let i = OWN; i < ALL; i++) {
    if (!ram[MISSILES.y + i]) continue;
    const balloon = ram[MISSILES.type + i] === BALLOON;
    if (!balloon && !ram[HOUSES + ram[MISSILES.target + i]]) continue;
    const from = [ram[MISSILES.x + i], ram[MISSILES.y + i] + (balloon ? 5 : 0)];
    const by = [speed(...[MISSILES.dx[0] + i, MISSILES.dx[1] + i]),
      speed(...[MISSILES.dy[0] + i, MISSILES.dy[1] + i])];
    const at = t => [from[0] + by[0] * t, from[1] + by[1] * t];
    const caught = fires.some(([fx, fy, start, end]) => {
      for (let t = start + 2; t < end; t += 2) {
        const [mx, my] = at(t);
        if (Math.hypot(mx - fx, my - fy) < 10) return true;
      }
      return false;
    });
    if (caught) continue;
    const left = balloon ? 60 : (HIT - from[1]) / Math.max(by[1], 0.01);
    let when = 8, move = 0, aim;
    for (let again = 0; again < 4; again++) {
      aim = at(when);
      const far = Math.max(Math.abs(aim[0] - x), Math.abs(aim[1] - y));
      move = far < 3 ? 0 : far < 85 ? Math.sqrt(2 * far / 0.157) * 0.8 : 26 + (far - 52) / 4;
      when = move + Math.hypot(aim[0] - SILO_X[side], aim[1] - SILO_Y) / 4 + 8;
    }
    if (aim[0] < SIDEWAYS.left - 4 || aim[0] > SIDEWAYS.right + 2 || aim[1] < 14) continue;
    if (aim[1] > 186 && when > left) continue;   // too late
    const [falls] = at(left);
    const others = Math.abs(falls - SILO_X[side]) > Math.abs(falls - SILO_X[1 - side]);
    const worth = left + 1.5 * move + (others ? 70 : 0);
    if (!best || worth < best.worth) best = {worth, aim};
  }
  const [to, height] = best ? [best.aim[0], Math.min(best.aim[1], SILO_Y)] : [SILO_X[side], 110];
  const names = [];
  const steer = (far, fast, less, more) => {
    const rest = far - fast * Math.abs(fast) / 1.25 - 4 * fast;   // it takes a while to stop
    if (Math.abs(rest) > 4) names.push(rest < 0 ? less : more);
  };
  steer(to - x, across, "left", "right");
  steer(height - y, down, "up", "down");
  const near = Math.hypot(to - x - 3 * across, height - y - 3 * down) < 7;
  // The button has to come up before the next shot.
  if (best && near && ram[AMMO + side] && !(ram[KEYS + side] & FIRED)) names.push("a");
  return names;
}
