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

/* A player who knows what is good against what, for the first lessons. The table has two moves for
   each situation, as numbers of MOVES, and the clock of the game decides between them, or it would
   be easy to see through. It was found by trying: a move was changed here and there, and kept if
   more rounds were won against players of several kinds. Always the same punch wins against most
   rules that somebody thinks of, but not against this. */
const MOVES = [[], ["back"], ["ahead"], ["down"], ["a"], ["down", "a"], ["b"], ["ahead", "b"], ["down", "b"], ["a", "b"]];
const TABLE = {
  // For each of the three punches: long before it lands, near and far, and later, near and far.
  strikes: "22 08 88 66 22 77 42 30 00 66 44 30",
  // Near and far.
  grabs: "88 22",
  // Helpless for long, for some time, and for a moment: standing and low, each at three distances.
  helpless: "33 22 36 88 55 61 03 00 44 76 11 07 28 00 11 87 77 55",
  // Guards, and has just stopped a punch: standing and low, each at three distances.
  guards: "99 22 22 77 72 22 66 65 71 99 11 44",
  // Anything else: standing and low, each at four distances.
  free: "69 67 22 27 77 77 27 22",
};
const PAIRS = Object.fromEntries(Object.entries(TABLE).map(([name, text]) => [name, text.split(" ")]));
const GUARDS = 1, STOPPED = 2, STARTS = 3, STRIKES = 4, RESTS = 5, HURT = 7, GRABS = 8, HOLDS = 9, BREAKS = 10, THROWS = 11;
const LANDS = [0, 15, 21, 22];   // how long a punch still goes on when it lands
const step = (value, ...ends) => ends.filter(end => value > end).length;

function situation({does, move, left, stance}, far) {
  const low = stance === 1 || stance === 3 ? 1 : 0;
  if ((does === STARTS || does === STRIKES) && LANDS[move])
    return ["strikes", 4 * (move - 1) + (left - LANDS[move] > 6 ? 0 : 2) + step(far, 24)];
  if (does === GRABS || does === HOLDS) return ["grabs", step(far, 24)];
  if ([RESTS, HURT, BREAKS, THROWS].includes(does))
    return ["helpless", 6 * (2 - step(left, 8, 13)) + 3 * low + step(far, 22, 28)];
  if (does === GUARDS || does === STOPPED)
    return ["guards", (does === STOPPED ? 6 : 0) + 3 * low + step(far, 21, 28)];
  return ["free", 4 * low + step(far, 21, 25, 31)];
}
export function teach(ram, side) {
  const at = PEOPLE[1 - side], far = Math.abs(ram[PEOPLE[0] + X] - ram[PEOPLE[1] + X]);
  const [kind, which] = situation({does: ram[at + STATE], move: ram[at + MOVE], left: ram[at + LEFT_OVER],
    stance: ram[at + STANCE]}, far);
  const luck = 7 * ram[TIME + 5] + ram[TIME + 4] + side & 1;
  const turn = {ahead: side ? "left" : "right", back: side ? "right" : "left"};
  return MOVES[PAIRS[kind][which][luck]].map(name => turn[name] ?? name);
}
