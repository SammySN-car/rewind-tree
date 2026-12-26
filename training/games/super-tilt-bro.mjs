/* Super Tilt Bro., a fight on platforms: https://github.com/sgadrat/super-tilt-bro
   The addresses are from `game/mem_labels.asm` in its source at version 2.6. */

const SCREEN = 0xd4, INGAME = 0, FIGHTERS = 6, CHOOSE_PLACE = 5;
const READY = 0x47, FIGHTER = 0x542, PLACE = 0x541, DAMAGE = 0x48, LIVES = 0x54, WINNER = 0x5db;
export const HOW_LONG = 90;   // seconds

let menu = null;   // the state in which both choose their fighters
/* Goes to the start of a round with two people, with any fighters and place. With `own`, from 1
   to 3, the game's own AI of that level plays the second one. */
export function begin(machine, random, own = 0) {
  const {core} = machine;
  const wait = (done, ...press) => {
    for (let i = 0; i < 60 && !done(); i++) machine.press(...press);
    return done();
  };
  const on = screen => () => machine.ram[SCREEN] === screen;
  if (!menu) {
    for (let i = 0; i < 100; i++) machine.run(0, 0);
    if (!wait(on(FIGHTERS), ["start"], [])) return null;
    machine.press([], [], 1, 30);
    machine.press([], ["right"]);   // now there are two
    menu = core.state().slice();
  }
  core.load(menu);
  for (const side of [0, 1])
    for (let i = random() * 5 | 0; i > 0; i--)
      machine.press(side ? [] : ["right"], side ? ["right"] : []);
  for (const side of [0, 1])
    if (!wait(() => machine.ram[SCREEN] !== FIGHTERS || machine.ram[READY + side],
      side ? [] : ["a"], side ? ["a"] : [])) return null;
  for (let i = 0; i < 90 && machine.ram[SCREEN] !== CHOOSE_PLACE; i++) machine.run(0, 0);
  if (machine.ram[SCREEN] !== CHOOSE_PLACE) return null;
  machine.ram[0xda] = own;
  machine.press([], [], 1, 20);
  for (let i = random() * 6 | 0; i > 0; i--) machine.press(["right"], []);
  if (!wait(on(INGAME), ["a"], [])) return null;
  for (let i = 60 + random() * 60; i > 0; i--) machine.run(0, 0);
  return on(INGAME)();
}

export const score = ram => ({fighting: ram[SCREEN] === INGAME,
  damage: [ram[DAMAGE], ram[DAMAGE + 1]], lives: [ram[LIVES], ram[LIVES + 1]],
  fighters: [ram[0xe0], ram[0xe1]], place: ram[0xdb]});

/* What it was worth for both, and whether the round is over. */
export function judge(before, now) {
  const worth = [0, 0];
  const lost = [0, 1].map(side => now.fighting && now.lives[side] <= 4
    ? Math.max(0, before.lives[side] - now.lives[side]) : 0);
  for (const side of [0, 1]) {
    const hurt = lost[side] ? 0 : Math.max(0, now.damage[side] - before.damage[side]);
    const bad = lost[side] + 0.006 * Math.min(hurt, 40);
    worth[side] -= bad;
    worth[1 - side] += bad;
  }
  const over = !now.fighting || now.lives.some(lives => lives === 0 || lives > 4);
  return {reward: worth, over};
}
/* Four numbers that tell how a round went. */
export const about = ({lives, damage}) => [...lives.map(one => one > 4 ? 0 : one), ...damage];
