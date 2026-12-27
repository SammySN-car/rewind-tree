/* disk-0 MADNESS, where two people swallow discs of their own colour, which they can change, and
   share their hearts: https://github.com/maxcurzi/disk-0-madness. The addresses were found in the
   running game with the help of its source.

   One round is a part of a game: it begins after some time of play, with few or many hearts. */

const HEARTS = 0xe8fc, SCORE = 0xea90, FACTOR = 0xea94, IN = [0xe8c0, 0xe908];
export const HOW_LONG = 60;   // seconds

let game = null;   // the state when both have just come in
export function begin(machine, random) {
  const {core} = machine;
  if (!game) {
    machine.press([], [], 0, 60);
    machine.press(["a"], [], 5, 30);
    machine.press(["a"], [], 5, 10);
    machine.press([], ["a"], 5, 10);
    if (IN.some(at => machine.ram[at] !== 1) || machine.ram[HEARTS] !== 6) return null;
    game = core.state().slice();
  }
  core.load(game);
  // Where the discs come from depends on the time, and later there are more of them.
  const names = ["left", "right", "up", "down", "a"], one = () => [names[random() * 5 | 0]];
  for (let i = random() ** 2 * 400 | 0; i > 0; i--) {
    machine.ram[HEARTS] = 99;
    machine.press(one(), one(), 4 + random() * 16 | 0, 0);
  }
  machine.ram[HEARTS] = 1 + (random() * 6 | 0);
  return true;
}

const number = (ram, at) => ram[at] + 256 * ram[at + 1] + 65536 * ram[at + 2];
export const score = ram => ({hearts: ram[HEARTS], factor: number(ram, FACTOR), score: number(ram, SCORE)});

/* Both win and lose together: a disc is worth something, a heart more. */
export function judge(before, now) {
  const over = now.hearts === 0;
  const worth = 0.15 * Math.max(0, now.factor - before.factor)
    - Math.max(0, before.hearts - now.hearts) - (over ? 1 : 0);
  return {reward: [worth, worth], over};
}
export const about = ({hearts, factor, score}) => [hearts, hearts, factor, score / 1000];
