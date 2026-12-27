/* JezNES, where two people build walls between bouncing balls: https://github.com/boingoing/jeznes
   The addresses follow from its zeropage.h at version 0.4.0.

   One round is one level, any of the first ten, and often some walls are there already. */

const STATE = 0xbd, PLAYING = 1, LEVEL_UP = 2, SHOW = 6, BUSY = [PLAYING, 5, SHOW];
const PLAYERS = 0xc1, LEVEL = 0xbe, BALLS = 0xbf, LIVES = 0xc2, SHARE = 0xc3, CLEARED = 0xc4;
const TILES = 560, ENOUGH = 76;
// A wall that begins right beside another one can make this version hang, counting without end.
const hangs = ({cleared}) => cleared > TILES + 60;
/* A wall along the very edge makes this version close the whole field, with the balls inside.
   That is no way to play with somebody, so it counts as a loss. */
const BALL = 0x4b, FIELD = 0x2e0;   // the field begins with the second line of the picture
const wall = (ram, x, y) => (ram[FIELD + 32 * (y >> 3) + (x >> 3)] & 3) === 1;
// A ball is 8 dots wide. Beside a wall it may touch it, but it is never wholly inside.
const covered = ram => ram[STATE] !== 5 && Array.from({length: ram[BALLS]}, (_, i) => BALL + 5 * i)
  .some(at => [0, 7].every(x => [0, 7].every(y => wall(ram, ram[at] + x, ram[at + 1] + y))));
export const HOW_LONG = 100;   // seconds

let game = null;   // the state at the beginning of a game for two
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!game) {
    idle(100);
    machine.press(["select"], [], 6, 34);
    machine.press(["start"], [], 6, 120);
    if (machine.ram[PLAYERS] !== 2 || machine.ram[STATE] !== PLAYING) return null;
    game = core.state().slice();
  }
  core.load(game);
  idle(random() * 40 | 0);
  // As if the level before the one that is wanted were done.
  const level = 1 + (random() * 10 | 0);
  if (level > 1) {
    const {ram} = machine;
    ram[LEVEL] = level - 1;
    ram[CLEARED] = 500 & 255;
    ram[CLEARED + 1] = 500 >> 8;
    ram[STATE] = SHOW;
    idle(90);
    if (machine.ram[STATE] !== LEVEL_UP) return null;
    for (let i = 0; i < 20 && machine.ram[STATE] !== PLAYING; i++) machine.press(["start"], [], 5, 40);
    if (machine.ram[LEVEL] !== level || machine.ram[BALLS] !== level + 1) return null;
  }
  if (random() < 0.6) {
    // Somebody was here before.
    const names = ["left", "right", "up", "down", "a", "a", "b"], one = () => [names[random() * 7 | 0]];
    for (let i = random() * 120 | 0; i > 0; i--) machine.press(one(), one(), 6 + random() * 14 | 0, 1);
  }
  const {ram} = machine;
  ram[LIVES] = 2 + (random() * 10 | 0);
  return BUSY.includes(ram[STATE]) && ram[SHARE] < ENOUGH - 15 && !hangs(score(ram)) && !covered(ram);
}

export const score = ram => ({state: ram[STATE], lives: ram[LIVES], share: ram[SHARE],
  level: ram[LEVEL], tricked: covered(ram), cleared: ram[CLEARED] + 256 * ram[CLEARED + 1]});

/* Both win and lose together. */
export function judge(before, now) {
  const over = now.tricked || !BUSY.includes(now.state) || hangs(now);
  if (over) {
    const worth = now.state === LEVEL_UP && !now.tricked ? 1.5 : -2;
    return {reward: [worth, worth], over};
  }
  const worth = 4 * Math.max(0, now.share - before.share) / 100
    - 0.6 * Math.max(0, before.lives - now.lives);
  return {reward: [worth, worth], over};
}
export const about = ({state, lives, share, tricked}) => {
  const done = state === LEVEL_UP && !tricked ? 1 : 0;
  return [done, done, tricked ? 0 : share, lives];
};
