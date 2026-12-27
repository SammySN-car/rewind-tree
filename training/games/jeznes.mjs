/* JezNES, where two people build walls between bouncing balls: https://github.com/boingoing/jeznes
   The addresses follow from its zeropage.h at version 0.4.0.

   One round is one level, any of the first ten, and often some walls are there already. */

const STATE = 0xbd, PLAYING = 1, LEVEL_UP = 2, SHOW = 6, BUSY = [PLAYING, 5, SHOW];
const PLAYERS = 0xc1, LEVEL = 0xbe, BALLS = 0xbf, LIVES = 0xc2, SHARE = 0xc3, CLEARED = 0xc4;
const TILES = 560, ENOUGH = 76;
// A wall that begins right beside another one can make this version hang, counting without end.
const hangs = ({cleared}) => cleared > TILES + 60;
/* A wall along the very edge makes this version close the whole field at once, with the balls
   inside, because it has not yet looked where they are. That is no way to play with somebody, so
   it counts as a loss. A single ball that touches a wall in the moment it is done may be walled
   in too, but that happens to everybody. */
const BALL = 0x4b, FIELD = 0x2e0;   // the field begins with the second line of the picture
const wall = (ram, x, y) => (ram[FIELD + 32 * (y >> 3) + (x >> 3)] & 3) === 1;
// A ball is 8 dots wide. Beside a wall it may touch it, but it is never wholly inside.
const covered = ram => ram[STATE] === 5 ? 0 : Array.from({length: ram[BALLS]}, (_, i) => BALL + 5 * i)
  .filter(at => [0, 7].every(x => [0, 7].every(y => wall(ram, ram[at] + x, ram[at + 1] + y)))).length;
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
  return BUSY.includes(ram[STATE]) && ram[SHARE] < ENOUGH - 15 && !hangs(score(ram));
}

const LIFE = 1;   // a whole field is worth 20
export const score = ram => ({state: ram[STATE], lives: ram[LIVES], share: ram[SHARE],
  level: ram[LEVEL], inside: covered(ram) / ram[BALLS], cleared: ram[CLEARED] + 256 * ram[CLEARED + 1]});

/* Both win and lose together. The trick must cost more than to lose all lives honestly, or
   giving up at once would be the best there is. */
export function judge(before, now) {
  now.tricked = now.share - before.share > 40 && now.inside > 0.5;
  const over = now.tricked || !BUSY.includes(now.state) || hangs(now);
  if (over) {
    const worth = now.state === LEVEL_UP && !now.tricked ? 8 : now.tricked ? -12 - LIFE * now.lives : -4;
    return {reward: [worth, worth], over};
  }
  const worth = 0.2 * Math.max(0, now.share - before.share)
    - LIFE * Math.max(0, before.lives - now.lives);
  return {reward: [worth, worth], over};
}
export const about = ({state, lives, share, tricked}) => {
  const done = state === LEVEL_UP && !tricked ? 1 : 0;
  return [done, done, tricked ? 0 : share, lives];
};

/* A player who looks ahead. A wall grows by a tile in 17 frames to both sides, a ball flies by one
   dot in a frame and a ship by two. Of all walls that no ball will hit before they are done it
   takes the one that closes most in the shortest time. */
const SHIPS = [61, 68], TURNED = [65, 72], LINES = [180, 188], AHEAD = 440, STEP = 17, WIDE = 32, HIGH = 22;
const flown = Array.from({length: 20}, () => new Uint8Array(2 * AHEAD));
const seen = new Uint8Array(WIDE * HIGH), queue = new Uint16Array(WIDE * HIGH);
export function teach(ram, side) {
  // Outside is a wall: the fault of the game can take away all of them.
  const free = (column, row) => column >= 0 && column < WIDE && row >= 0 && row < HIGH
    && (ram[FIELD + WIDE * row + column] & 3) !== 1;
  const balls = Math.min(20, ram[BALLS]);
  for (let ball = 0; ball < balls; ball++) {
    const at = BALL + 5 * ball, way = flown[ball];
    let x = ram[at], y = ram[at + 1], right = !(ram[at + 2] & 1), down = !(ram[at + 2] & 2);
    for (let i = 0; i < AHEAD; i++) {
      const nx = x + (right ? 1 : -1), ny = y + (down ? 1 : -1);
      if (free(nx + (right ? 8 : 0) >> 3, y >> 3)) x = nx; else right = !right;
      if (free(x >> 3, ny + (down ? 8 : 0) >> 3)) y = ny; else down = !down;
      way[2 * i] = x + 4 >> 3;
      way[2 * i + 1] = y + 4 >> 3;
    }
  }
  const [x, y] = [ram[SHIPS[side]], ram[SHIPS[side] + 1]], turned = ram[TURNED[side]] & 1;
  const busy = ram[LINES[side]] & 2;
  // The largest area that is still open.
  seen.fill(0);
  let area = null;
  for (let ball = 0; ball < balls; ball++) {
    const start = flown[ball][1] * WIDE + flown[ball][0];
    if (seen[start] || !free(start % WIDE, start / WIDE | 0)) continue;
    const box = {size: 0, left: WIDE, right: 0, top: HIGH, bottom: 0, start};
    let first = 0, last = 0;
    queue[last++] = start;
    seen[start] = 1;
    while (first < last) {
      const here = queue[first++], column = here % WIDE, row = here / WIDE | 0;
      box.size++;
      box.left = Math.min(box.left, column);
      box.right = Math.max(box.right, column);
      box.top = Math.min(box.top, row);
      box.bottom = Math.max(box.bottom, row);
      for (const next of [here - 1, here + 1, here - WIDE, here + WIDE])
        if (!seen[next] && free(next % WIDE, next / WIDE | 0)) {
          seen[next] = 1;
          queue[last++] = next;
        }
    }
    if (!area || box.size > area.size) area = box;
  }
  if (!area) return [];
  let best = null;
  for (const upright of [0, 1]) {
    const [low, high] = upright ? [area.left, area.right] : [area.top, area.bottom];
    const middle = upright ? area.top + area.bottom >> 1 : area.left + area.right >> 1;
    const open = (line, i) => upright ? free(line, i) : free(i, line);
    for (let line = low + 2; line <= high - 2; line++) {
      if (!open(line, middle)) continue;
      let from = middle, to = middle + 1;
      while (open(line, from - 1)) from--;
      while (open(line, to)) to++;
      if (to - from < 4) continue;
      // The wall begins in the tile under the ship and in the next one.
      const begin = from + to - 1 >> 1, column = upright ? line : begin, row = upright ? begin : line;
      const [gx, gy] = [8 * column + (upright ? 0 : 4), 8 * row + (upright ? 4 : 0)];
      const go = Math.max(Math.abs(gx - x), Math.abs(gy - y)) / 2 + (upright === turned ? 0 : 6);
      const done = STEP * (Math.max(begin - from, to - 1 - begin) + 1);
      if (go + done + 45 >= AHEAD) continue;
      for (const wait of [0, 40]) {
        const now = Math.ceil(go) + wait;
        let less = 0, more = 0, hit = false;
        for (let ball = 0; ball < balls && !hit; ball++) {
          const way = flown[ball], across = upright ? 0 : 1;
          for (let i = Math.max(0, now - 4); i < now + done + 4; i++) {
            const away = way[2 * i + across] - line;
            if (away < -1 || away > 1) continue;
            const along = way[2 * i + 1 - across];
            if (along < from - 1 || along > to) continue;
            if (Math.abs(along - begin) <= (i - now) / STEP + 2) {
              hit = true;
              break;
            }
          }
          const end = way[2 * (now + done) + across];
          if (end < line) less++; else more++;
        }
        if (hit) continue;
        const closed = (to - from) * ((less ? 0 : line - low) + (more ? 0 : high - line) + 1);
        const worth = closed / (now + done + 30) * (upright === side ? 1.3 : 1);
        if (!best || worth > best.worth) best = {worth, gx, gy, upright, wait};
      }
    }
  }
  if (!best) return [];
  if (best.upright !== turned) return ram[55 + side] & 64 ? [] : ["b"];
  const names = [], [dx, dy] = [best.gx - x, best.gy - y];
  if (Math.abs(dx) > 3) names.push(dx < 0 ? "left" : "right");
  if (Math.abs(dy) > 3) names.push(dy < 0 ? "up" : "down");
  if (!names.length && !busy && !best.wait && !(ram[55 + side] & 128)) names.push("a");
  return names;
}
