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
