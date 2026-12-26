/* Super Uwol!, where two people collect coins, together or against each other:
   https://github.com/mojontwins/SuperUwol_NES. The addresses follow from globals_zp.h and
   globals_bss.h there, and were then found in the running game.

   One round is one screen of the pyramid, any of them, in either of the two ways to play. */

const RUNS = 11, YES = 252, MODE = 0x492, TOGETHER = 2, RESULT = 0x496, SCREEN = 0x499, SCREENS = 55;
const LIVES = 0x4ea, LEFT = 198, COINS = 105, NAKED = [79, 98], OUT = [81, 100], WON = 2;

const menus = {};   // for each way to play, the state before its first screen
export function begin(machine, random) {
  const {core} = machine, mode = random() < 0.5 ? 2 : 3;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!menus.start) {
    idle(200);
    machine.press(["start"], [], 5, 175);
    machine.press(["start"], [], 5, 55);
    menus.start = core.state().slice();
  }
  if (!menus[mode]) {
    core.load(menus.start);
    for (let i = 1; i < mode; i++) machine.press(["down"], [], 4, 16);
    machine.press(["start"], [], 5, 200);
    if (machine.ram[MODE] !== mode) return null;
    menus[mode] = core.state().slice();
  }
  core.load(menus[mode]);
  idle(random() * 30 | 0);
  const {ram} = machine;
  ram[SCREEN] = random() * SCREENS | 0;
  ram[RESULT] = 0;
  if (mode === TOGETHER) for (const side of [0, 1]) ram[LIVES + side] = 1 + (random() * 5 | 0);
  machine.press(["start"], [], 5, 60);
  for (let i = 0; i < 200 && machine.ram[RUNS] !== YES; i++) idle(1);
  idle(20 + (random() * 10 | 0));
  if (random() < 0.4) {
    const names = ["left", "right", "a", "a"], one = () => [names[random() * 4 | 0]];
    for (let i = random() * 12 | 0; i > 0; i--) machine.press(one(), one(), 6 + random() * 12 | 0, 0);
  }
  return machine.ram[RUNS] === YES && machine.ram[LEFT] > 0 && !machine.ram[RESULT];
}

export const score = ram => ({mode: ram[MODE], result: ram[RESULT], left: ram[LEFT],
  coins: [ram[COINS], ram[COINS + 1]], naked: NAKED.map(at => ram[at] ? 1 : 0),
  out: OUT.map(at => ram[at])});

export function judge(before, now) {
  const over = now.result !== 0;
  const lost = [0, 1].map(side => 0.4 * (before.naked[side] - now.naked[side])
    - Math.max(0, now.out[side] - before.out[side]));
  if (now.mode === TOGETHER) {
    const worth = 0.1 * Math.max(0, before.left - now.left) + lost[0] + lost[1] - 0.002
      + (over && now.result >= WON ? 1 : 0);
    return {reward: [worth, worth], over};
  }
  const [mine, theirs] = [0, 1].map(side => now.coins[side] - before.coins[side]);
  const end = over ? Math.sign(now.coins[0] - now.coins[1]) : 0;
  const worth = 0.2 * (mine - theirs) + 0.5 * (lost[0] - lost[1]) + end;
  return {reward: [worth, -worth], over};
}
export const about = ({mode, coins, left, result}) => mode === TOGETHER
  ? [0, 0, left, result >= WON ? 1 : 0] : [...coins, left, 0];
