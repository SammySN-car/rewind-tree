/* Win 4 Fighter, a small fighting game: https://github.com/ChuuniMage/wasm4-fg. What the numbers
   mean is in its main.odin, and where they are was found in the running game.

   One round is a round of the game: it ends with no health left, out of the ring, or after 15
   seconds, when whoever has more health wins. It often begins in the middle. */

const READY = 0x7ee8, BEGUN = [0x7eec, 90], COUNTS = [0x7ef0, 96], HOW = [0x4e98, 3], WON = 0x7eea;
const PEOPLE = [0x79c0, 0x7a00], X = 4, STANCE = 12, STATE = 16, LEFT_OVER = 22, MOVE = 28;
const HEALTH = 0x4e93, TIME = 0x4ea0, FULL = 8, LONG = 15, ENDS = [29, 117];
export const HOW_LONG = 20;   // seconds
export const BLIND = true;    // it never looks at its own picture

/* What is written to `ram` is lost, as that is a copy here. But a state begins with the memory. */
function change({core}, how) {
  const state = core.state().slice();
  how(new DataView(state.buffer, state.byteOffset, 65536));
  core.load(state);
}
const running = ram => ram[BEGUN[0]] === BEGUN[1] && ram[COUNTS[0]] === COUNTS[1] && ram[HOW[0]] === HOW[1];

let game = null;   // the state at the beginning of a round
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!game) {
    idle(30);
    machine.press(["a"], ["a"], 2, 0);
    if (!machine.ram[READY] || !machine.ram[READY + 1]) return null;
    for (let i = 0; i < 300 && !running(machine.ram); i++) idle(1);
    game = core.state().slice();
  }
  core.load(game);
  if (random() < 0.75) change(machine, memory => {
    // Anywhere in the ring, not too near to each other, and some time after the beginning.
    const apart = 17 + random() * 45 | 0, [low, high] = ENDS;
    const x = low + 4 + (random() * (high - low - 8 - apart) | 0);
    memory.setInt32(PEOPLE[0] + X, x, true);
    memory.setInt32(PEOPLE[1] + X, x + apart, true);
    memory.setFloat64(TIME, LONG * (1 - random() * 0.8), true);
    if (random() < 0.7) for (const side of [0, 1]) memory.setInt8(HEALTH + side, 1 + random() * FULL | 0);
  });
  // Somebody was here before, who knew what to do, or did not.
  const names = [[], ["left"], ["right"], ["down"], ["a"], ["down", "a"], ["b"], ["down", "b"], ["a", "b"]];
  const able = [random() < 0.7, random() < 0.7];
  for (let i = random() * 20 | 0; i > 0 && running(machine.ram); i--) {
    const [first, second] = [0, 1].map(side => able[side] ? teach(machine.ram, side)
      : names[random() * names.length | 0]);
    machine.press(first, second, 2 + (random() * 3 | 0), 0);
  }
  return running(machine.ram);
}

export const score = ram => ({over: !running(ram), won: [ram[WON], ram[WON + 1]],
  health: [ram[HEALTH], ram[HEALTH + 1]]});

/* Winning the round counts, and a hit a little. In a draw both win one, which is worth nothing. */
export function judge(before, now) {
  const [mine, theirs] = [0, 1].map(side => Math.sign(Math.max(0, now.won[side] - before.won[side]))
    + 0.05 * Math.max(0, before.health[1 - side] - now.health[1 - side]));
  return {reward: [mine - theirs, theirs - mine], over: now.over};
}
export const about = ({won, health}) => [...won, ...health];

/* A player who knows which move is good against which, for the first lessons. */
const IDLE = 0, BLOCKS = 1, STUNNED = 2, STARTS = 3, ACTIVE = 4, RESTS = 5, HURT = 7, GRABS = 8, HOLDS = 9;
const THROW = 0, CROUCHES = [1, 3];
export function teach(ram, side) {
  const [me, other] = [side, 1 - side].map(who => ({x: ram[PEOPLE[who] + X], does: ram[PEOPLE[who] + STATE],
    stance: ram[PEOPLE[who] + STANCE], left: ram[PEOPLE[who] + LEFT_OVER], move: ram[PEOPLE[who] + MOVE]}));
  const far = Math.abs(other.x - me.x), [ahead, back] = side ? ["left", "right"] : ["right", "left"];
  const low = CROUCHES.includes(other.stance), room = side ? ENDS[1] - me.x : me.x - ENDS[0];
  // Always the same would be easy to see through: the clock of the game decides.
  const luck = (ram[TIME + 5] * 7 + ram[TIME + 4] + 5 * side) % 16;
  if (other.does === GRABS || other.does === HOLDS) return far < 26 ? ["b"] : [];
  if (other.does === STARTS || other.does === ACTIVE) return far < 34 ? ["a"] : [];
  if (other.does === RESTS || other.does === HURT) {
    if (far <= 26 && other.left > 10) return low ? [ahead, "b"] : ["b"];
    if (far <= 30 && other.left > 13) return [ahead, "b"];
  }
  if (far > 27) return [ahead];
  if (other.does === BLOCKS && !low) return far <= 21 ? ["a", "b"] : [ahead];
  if (low) return [ahead, "b"];
  if (luck < 6) return ["b"];
  if (luck < 9) return [ahead, "b"];
  if (luck < 12 && far <= 21) return ["a", "b"];
  if (luck < 14 || room < 12) return ["a"];
  return [back];
}
