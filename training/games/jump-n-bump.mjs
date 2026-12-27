/* Jump 'n Bump, where rabbits jump on each other's heads: what `core.ram()` has is written in
   `../../web/play/cores/libretro/jumpnbump.patch`. */

const PART = 726, ROUND = 2, RABBIT = 88, IN = 12, OUT = 16, BUMPED = 24, X = 42, Y = 46;
export const HOW_LONG = 60;   // seconds
export const APART = true;    // a state is the whole memory of the emulator

let game = null;   // the state at the beginning of a round for two
export function begin(machine, random) {
  const {core} = machine;
  if (!game) {
    const both = i => ["right", ...(i % 24 < 12 ? ["b"] : [])];
    for (let i = 0; i < 900 && machine.ram[PART] !== ROUND; i++) machine.press(both(i), both(i), 1, 0);
    if (machine.ram[PART] !== ROUND || !machine.ram[IN] || !machine.ram[RABBIT + IN]) return null;
    game = core.state().slice();
  }
  core.load(game);
  const names = ["left", "right", "b"], one = () => names.filter(() => random() < 0.4);
  for (let i = random() * 60 | 0; i >= 0; i--) machine.press(one(), one(), 2 + random() * 20 | 0, 0);
  return true;
}

const word = (ram, at) => ram[at] | ram[at + 1] << 8 | ram[at + 2] << 16 | ram[at + 3] << 24;
const dots = (ram, at) => ram[at] | ram[at + 1] << 24 >> 16;
/* In tiles, how far each is from a place above the other one. */
const far = ram => {
  if (ram[OUT] || ram[RABBIT + OUT]) return null;
  const [x, y] = [X, Y].map(at => [dots(ram, at), dots(ram, RABBIT + at)]);
  return [0, 1].map(side => Math.hypot(x[side] - x[1 - side], y[side] - y[1 - side] + 40) / 16);
};
export const score = ram => ({far: far(ram),
  bumps: [word(ram, BUMPED + 4), word(ram, RABBIT + BUMPED)]});

export function judge(before, now) {
  const [mine, theirs] = [0, 1].map(side => now.bumps[side] - before.bumps[side]);
  const worth = mine - theirs;
  const near = [0, 1].map(side => before.far && now.far && !mine && !theirs
    ? 0.01 * (before.far[side] - now.far[side]) : 0);
  return {reward: [worth + near[0], -worth + near[1]], over: false};
}
export const about = ({bumps}) => [...bumps, 0, 0];
