/* Air Hockey, one against one: https://github.com/BThacker/nes_air_hockey_public
   Where things are was found by watching the memory while playing.

   One round goes on until somebody scores. The puck and both players begin anywhere. */

const X = 0x3f6, Y = 0x3f9, PUCK_X = 0x3f8, PUCK_Y = 0x3fb, GOALS = [0x76e, 0x76d];
const SPEED_X = [0x3fc, 0x3fd, 0x3fe], SPEED_Y = [0x730, 0x731, 0x732, 0x733, 0x734, 0x735];
const MIDDLE = 120, LONG = 0.004;

let game = null;   // the state at the beginning of a game for two
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!game) {
    idle(60);
    machine.press(["down"], [], 5, 35);
    for (let i = 0; i < 3; i++) machine.press(["start"], [], 5, 95);
    machine.press(["start"], [], 5, 220);
    if (machine.ram[PUCK_Y] < 30) return null;
    game = core.state().slice();
  }
  core.load(game);
  idle(random() * 20 | 0);
  const {ram} = machine, from = (low, high) => low + random() * (high - low) | 0;
  if (random() < 0.8) {
    ram[X] = from(76, 180);
    ram[X + 1] = from(76, 180);
    ram[Y] = from(135, 210);
    ram[Y + 1] = from(30, 105);
    ram[PUCK_X] = from(80, 176);
    ram[PUCK_Y] = from(40, 200);
  }
  for (const goals of GOALS) ram[goals] = random() * 3 | 0;
  for (const at of [...SPEED_X, ...SPEED_Y]) ram[at] = 0;
  return true;
}

export const score = ram => ({goals: GOALS.map(at => ram[at]), y: ram[PUCK_Y]});
/* The first player is below. Whoever lets the puck lie in their half pays a little for it. */
export function judge(before, now) {
  const [mine, theirs] = [0, 1].map(side => Math.max(0, now.goals[side] - before.goals[side]));
  const worth = mine - theirs + (now.y > MIDDLE ? -LONG : LONG);
  return {reward: [worth, -worth], over: mine + theirs > 0};
}
export const about = ({goals, y}) => [...goals, y > MIDDLE ? 1 : 0, 0];

/* Somebody who plays by rules, for the first lessons: go behind the puck, then run through it. */
export function teach(ram, side) {
  const turn = y => side ? 2 * MIDDLE - y : y;   // everybody defends below
  const x = ram[X + side], y = turn(ram[Y + side]), px = ram[PUCK_X], py = turn(ram[PUCK_Y]);
  let to = [128 + (px - 128) / 3, 195], fast = false;
  if (py > MIDDLE + 4) {
    if (y > py + 6) [to, fast] = [[px, py], true];
    else to = [px + (px > 128 ? -16 : 16), py + 16];
  }
  const names = [];
  if (x < to[0] - 1) names.push("right");
  if (x > to[0] + 1) names.push("left");
  if (y < to[1] - 1) names.push(side ? "up" : "down");
  if (y > to[1] + 1) names.push(side ? "down" : "up");
  if (fast && names.length) names.push("b");
  return names;
}
