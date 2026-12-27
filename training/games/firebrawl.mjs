/* Firebrawl, a duel with fireballs: https://github.com/jerellsworth/FIREBRAWL. What the numbers
   mean is in its main.c. Its things lie anywhere in the memory, in another place in each round, and
   the address of the whole game is on the stack. This machine keeps its numbers of 16 bits from low
   to high for us, and swaps the bytes of each pair.

   One round is a round of the game: three hits decide it. It often begins in the middle. The game
   goes on by one step in two frames. */

const GAME = 0xfdc2, PLAYERS = [2, 6], STATE = 104, RUNS = 0, CLOCK = 0x5b4;
const THING = 4, SHOT = 8, HEALTH = 18, MAY_SHOOT = 15, MAY_JUMP = 14, JUMPS = 17;
const LEFT = 10, RIGHT = 280, GROUND = 160, LIVES = 3;
export const HOW_LONG = 60;   // seconds

const short = (ram, at) => ram[at] | ram[at + 1] << 8;
const signed = (ram, at) => short(ram, at) << 16 >> 16;
const put = (ram, at, value) => { ram[at] = value & 255; ram[at + 1] = value >> 8 & 255; };
const playerAt = (ram, side) => short(ram, short(ram, GAME) + PLAYERS[side]);
const running = ram => ram[short(ram, GAME) + STATE] === RUNS;

let rounds = null;   // the states at the beginning of some rounds of a game for two
export function begin(machine, random) {
  const {core} = machine;
  const idle = frames => { for (let i = 0; i < frames; i++) machine.run(0, 0); };
  if (!rounds) {
    idle(240);
    machine.press([], ["start"], 5, 0);
    rounds = [];
    for (let frame = 0; frame < 4000 && rounds.length < 4; frame++) {
      machine.press([], [], 0, 1);
      if (frame < 200 || !running(machine.ram)) continue;
      rounds.push(core.state().slice());
      // The next one is somewhere else in the memory.
      for (const side of [0, 1]) machine.ram[playerAt(machine.ram, side) + HEALTH] = 1;
      for (let i = 0; i < 400 && running(machine.ram); i++) machine.press(["b"], [], 1, 0);
    }
  }
  if (rounds.length < 4) return null;
  core.load(rounds[random() * rounds.length | 0]);
  const {ram} = machine;
  if (random() < 0.8) {
    for (const side of [0, 1]) {
      const player = playerAt(ram, side);
      put(ram, short(ram, player + THING) + 6, LEFT + random() * (RIGHT - LEFT) | 0);
      if (random() < 0.6) ram[player + HEALTH] = 1 + (random() * LIVES | 0);
      if (random() < 0.5) ram[player + MAY_SHOOT] = random() * 30 | 0;
    }
  }
  idle(random() * 4 | 0);   // the game may look at the buttons in any frame
  // Somebody was here before, who knew what to do, or did not.
  const names = [[], ["left"], ["right"], ["a"], ["left", "a"], ["right", "a"], ["b"], ["up", "b"], ["down", "b"]];
  const able = [random() < 0.7, random() < 0.7];
  for (let i = random() < 0.6 ? random() * 30 | 0 : 0; i > 0 && running(machine.ram); i--) {
    const [first, second] = [0, 1].map(side => able[side] ? teach(machine.ram, side)
      : names[random() * names.length | 0]);
    machine.press(first, second, 4, 0);
  }
  return running(machine.ram);
}

export const score = ram => ({over: !running(ram),
  health: [0, 1].map(side => Math.min(LIVES, ram[playerAt(ram, side) + HEALTH] || 0))});

/* A hit is worth something, and the last one much more. */
export function judge(before, now) {
  const [mine, theirs] = [0, 1].map(side => {
    const lost = Math.max(0, before.health[side] - now.health[side]);
    return 0.2 * lost + (lost && !now.health[side] ? 1 : 0);
  });
  return {reward: [theirs - mine, mine - theirs], over: now.over};
}
export const about = ({health, over}) => [...health, over ? 1 : 0, 0];

/* A player who thinks ahead, for the first lessons. What the game would do in the next steps is
   reckoned here for a few things that could be done. A shot is worth it when most of what the
   other one could do does not help them, which is so from near. */
const TOUCH = 128, AHEAD = 16, SHOTS = [[0, []], [-9, ["up"]], [10, ["down"]]];
const WAYS = [[0, false], [-4, false], [4, false], [0, true], [-4, true], [4, true]];
const near = (a, b) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2 <= TOUCH;

function look(ram, side) {
  const player = playerAt(ram, side), thing = short(ram, player + THING), shot = short(ram, player + SHOT);
  const at = (from, i) => signed(ram, from + i);
  return {x: at(thing, 6), y: at(thing, 8), dx: at(thing, 10), dy: at(thing, 12), ddy: at(thing, 16),
    jumps: ram[player + JUMPS], wait: ram[player + MAY_JUMP], load: ram[player + MAY_SHOOT],
    shot: shot && {x: at(shot, 6), y: at(shot, 8), dx: at(shot, 10), dy: at(shot, 12), left: at(shot, 20)}};
}
function press(one, dx, jumps) {
  if (one.y >= GROUND) one.dx = 0;
  if (one.dy >= 0 && dx) one.dx = dx;
  if (jumps && !one.wait && one.jumps <= 1) Object.assign(one, {dy: 0, ddy: -5, wait: 10, jumps: one.jumps + 1});
}
function move(one) {
  if (one.wait) one.wait--;
  if (one.ddy < 4) one.ddy++;
  if (one.y > GROUND) Object.assign(one, {y: GROUND, dy: 0, jumps: 0});
  one.x = Math.min(RIGHT, Math.max(LEFT, one.x));
  one.dy += one.ddy;
  one.x += one.dx;
  one.y += one.dy;
}
/* After how many steps the shot meets somebody who goes this way after `late` steps, or none. */
function meets(shot, one, [dx, jumps], late = 0, before = 0) {
  const [ball, who] = [{...shot}, {...one}];
  for (let i = 0; i < AHEAD + late && ball.left > 0; i++) {
    press(who, i < late ? before : dx, i >= late && jumps);
    if (near(ball, who)) return i;
    move(who);
    ball.x += ball.dx;
    ball.y += ball.dy;
    ball.left--;
  }
  return Infinity;
}
export function teach(ram, side) {
  if (!running(ram)) return [];
  const [me, other] = [side, 1 - side].map(who => look(ram, who)), far = Math.abs(other.x - me.x);
  const to = other.x > me.x || other.x === me.x && side ? 1 : -1;
  const names = ([dx, jumps], more = []) => [...dx ? [dx < 0 ? "left" : "right"] : [], ...more, ...jumps ? ["a"] : []];
  const danger = way => other.shot ? meets(other.shot, me, way) : Infinity;
  const helps = shot => WAYS.filter(way => meets(shot, other, way, 3, other.dx) === Infinity).length;
  // Nearer when they may shoot before the other one, and away when it is the other way round. If
  // both may at once, they go first by turns, or neither would ever win.
  const sooner = other.load - me.load, bold = Math.abs(sooner) > 3 ? sooner > 0
    : !((short(ram, CLOCK) >> 6) + side & 1);
  if (!me.load) {
    let best = null;
    for (const [dy, more] of SHOTS) {
      const left = helps({x: me.x, y: me.y, dx: 10 * to, dy, left: 30});
      if (!best || left < best.left) best = {left, more};
    }
    const soon = danger([0, false]);
    if (best.left <= (bold ? 2 : 1) && soon > 1) return [...best.more, "b"];
    // Two fireballs put each other out.
    if (soon < 5 && !other.shot.dy && Math.abs(me.y - other.shot.y) < 8) return ["b"];
  }
  const wanted = bold ? (far > 30 ? to : 0) : far < 140 && sooner < 0 ? -to : 0;
  const ways = [[4 * wanted, false], ...WAYS].map(way => ({way, when: danger(way)}));
  return names(ways.reduce((best, one) => one.when > best.when ? one : best).way);
}
