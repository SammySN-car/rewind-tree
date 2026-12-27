/* The rules of the second part of Miss Input once more, for the example player and for the charts in
   web/play/partners/miss-input.json: https://github.com/kapi21/miss-input-1-2-md, player.c,
   collision.c, enemy.c, game.c and room.c there. The caves are read from the game itself. Compared
   with the running game over all 25 of them.

   Everything across is in steps of 4 dots, with `part` for the dots between; down it is in dots. */

import {readFileSync} from "node:fs";

const rom = readFileSync(new URL("../../web/play/games/miss-input/game.bin", import.meta.url));
export const LEVELS = 25, WIDE = 20, HIGH = 23;
const signed = byte => byte << 24 >> 24;
const list = at => level => signed(rom[at + rom[0x47f44 + level]]);
const many = (at, count) => (level, i) => signed(rom[at + rom[0x47f44 + level] * count + i]);
const SPAWN_X = list(0x2345d), SPAWN_Y = list(0x23444), DOOR_X = list(0x4873f), DOOR_Y = list(0x48726),
  CHECK_X = list(0x4870d), CHECK_Y = list(0x486f4), STAR_X = list(0x486db), STAR_Y = list(0x486c2);
const ORBS = list(0x48770), ORB = [0x485fa, 0x48532, 0x4846a].map(at => many(at, 8));
const TURNS = list(0x48451), TURN = [0x48389, 0x482c1, 0x481f9, 0x48131].map(at => many(at, 8));
const FOES = list(0x480ed), FOE = [0x48089, 0x48025, 0x47f5d, 0x47fc1].map(at => many(at, 4));
const TILES = 0x2354e;
// What stands in a tile, and the higher number counts where somebody touches two.
export const [FREE, DOWN, UP, SPIKES, WALL] = [0, 1, 2, 3, 4];
const kindOf = tile => tile === 0 || tile >= 81 || tile < 6 ? FREE : tile < 39 ? WALL : tile < 47 ? SPIKES
  : tile < 48 ? DOWN : tile < 49 ? UP : FREE;
const GOES = {80: [1, 0, 0], 81: [2, 0, 0], 82: [0, 1, 0], 83: [0, 2, 2], 84: [-1, 0, 2], 85: [-2, 0, 2],
  86: [0, -1, 0], 87: [0, -2, 0], 88: [-1, 0, 2], 89: [1, 0, 0], 90: [-1, 0, 2], 91: [1, 0, 0]};
export const [TURTLE, SAW, ROCK] = [1, 2, 3];

export const caves = Array.from({length: LEVELS}, (_, level) => {
  const from = TILES + rom[0x47f44 + level] * WIDE * HIGH;
  const tiles = Uint8Array.from({length: WIDE * HIGH}, (_, i) => kindOf(rom[from + i]));
  const place = (x, y, dx, dy) => x < 0 ? null : {x: 4 * x + dx, y: 8 * y + 16 + dy};
  return {level, tiles, spawn: place(SPAWN_X(level), SPAWN_Y(level), 0, 0),
    door: place(DOOR_X(level), DOOR_Y(level), 1, -3), check: place(CHECK_X(level), CHECK_Y(level), 0, -4),
    star: place(STAR_X(level), STAR_Y(level), 1, -5),
    orbs: Array.from({length: ORBS(level)}, (_, i) => place(ORB[0](level, i), ORB[1](level, i), ORB[2](level, i) ? 2 : 0, 0)),
    turns: Array.from({length: TURNS(level)}, (_, i) =>
      ({...place(TURN[0](level, i), TURN[1](level, i), TURN[2](level, i) ? 2 : 0, 0), up: !!TURN[3](level, i)})),
    foes: Array.from({length: FOES(level)}, (_, i) => {
      const [vx, vy, more] = GOES[FOE[3](level, i)] ?? [0, 0, 0], kind = FOE[2](level, i);
      const at = place(FOE[0](level, i), FOE[1](level, i), more, 0);
      return {...at, home: at, vx, vy, kind, part: 0, bits: kind === SAW ? 128 : 130, jump: 14, off: 0};
    })};
});

const at = ({tiles}, x, y) => {
  const column = x / 4 | 0, line = (y / 8 | 0) - 2;
  if (column < 0 || column >= WIDE || line >= HIGH) return WALL;
  return tiles[(line < 0 ? 0 : line) * WIDE + column];
};
const JUMP = [-3, -3, -3, -2, -2, -2, -2, -1, -1, -1, -1, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3];
const W = 2, H = 9, STANDS = 14, HANGS = 15;
// The bits of a player: may leap in the air, was pushed off a wall, on a wall, stands, looks right, upside down.
export const [TWICE, PUSHED, HUGS, GROUND, RIGHT, TURNED] = [1, 2, 8, 16, 32, 64];
export const [GO_LEFT, GO_RIGHT, LEAP] = [1, 2, 4];

const touch = (a, b, w, h, aw = W, ah = H) =>
  a.x <= b.x + w && b.x <= a.x + aw && a.y < b.y + h && b.y < a.y + ah;
// The game looks only at two corners that are opposite each other.
const across = (cave, one, vx) => vx > 0
  ? Math.max(at(cave, one.x, one.y), at(cave, one.x + W - (one.part === 0 ? 1 : 0), one.y + H - 1))
  : Math.max(at(cave, one.x - 1, one.y), at(cave, one.x + W - 1, one.y + H - 1));
const along = (cave, one, vy) => vy > 0
  ? Math.max(at(cave, one.x, one.y), at(cave, one.x + W - 1, one.y + H))
  : Math.max(at(cave, one.x, one.y - 1), at(cave, one.x + W - 1, one.y + H - 1));
const ground = (cave, one) => {
  const y = one.bits & TURNED ? one.y - 1 : one.y + H;
  return at(cave, one.x, y) === WALL || at(cave, one.x + W - 1, y) === WALL;
};
function move(one, vx) {
  const all = 4 * one.x + one.part + vx;
  one.x = all >> 2;
  one.part = all & 3;
}
const turn = one => { one.jump = one.jump < 11 ? STANDS : one.jump >= STANDS ? 0 : one.jump; };
function flip(one, kind, down) {
  if (down) one.bits &= ~GROUND;
  if (kind === DOWN && one.bits & TURNED || kind === UP && !(one.bits & TURNED)) {
    one.bits ^= TURNED;
    turn(one);
  }
}
function land(one, vy) {
  const line = vy > 0 ? ((one.y + H) / 8 | 0) - 2 : ((one.y - 1) / 8 | 0) - 2;
  one.y = vy > 0 ? (line + 2) * 8 - H : (line + 3) * 8;
  one.vy = 0;
  if (one.bits & TURNED ? vy < 0 : vy > 0) {
    one.bits |= GROUND;
    one.jump = STANDS;
    one.wall = 0;
  }
}

/* One frame of one player, who holds `pad`. */
export function step(cave, one, pad) {
  const held = !!(pad & LEAP), edge = held && !one.held;
  one.held = held;
  if (one.dead) return;
  let stands = (one.bits & TURNED ? one.vy <= 0 : one.vy >= 0) && ground(cave, one);
  one.bits &= ~(GROUND | HUGS);
  let d = (pad & GO_RIGHT ? 1 : 0) - (pad & GO_LEFT ? 1 : 0), forced = false;
  if (one.force !== 0 && one.wall === 0) {
    let on = true;
    if (stands) {
      if (one.bits & PUSHED) one.bits &= ~PUSHED;
      else on = false;
    }
    if (on && one.force > 0 && (one.force >= 125 || d === 0)) {
      one.force--;
      d = 1;
      one.bits |= RIGHT;
      forced = true;
    } else if (on && one.force < 0 && (one.force < -125 || d === 0)) {
      one.force++;
      d = -1;
      one.bits &= ~RIGHT;
      forced = true;
    }
  }
  if (!forced) {
    one.force = 0;
    if (d < 0) {
      if (one.wall > 0 && --one.wall !== 0) d = 0;
      else one.bits &= ~RIGHT;
    } else if (d > 0) {
      if (one.wall < 0 && ++one.wall !== 0) d = 0;
      else one.bits |= RIGHT;
    }
  }
  one.vx = 2 * d;
  const wall = one.wall;
  let hold = false, done = false;
  if (held) {
    if (stands) {
      if (!edge) hold = true;
      else {
        one.jump = 0;
        stands = false;
        done = true;
      }
    } else if (wall !== 0) {
      if (!edge) hold = true;
      else {
        one.bits |= PUSHED;
        one.jump = one.wall = 0;
        one.force = wall > 0 ? -128 : 127;
        one.vx = wall > 0 ? -2 : 2;
        done = true;
      }
    } else if (!edge) hold = true;
    else if (one.bits & TWICE) {
      one.bits &= ~TWICE;
      one.force = one.jump = 0;
      done = true;
    }
  }
  if (!done) {
    if (one.jump >= 2 && one.jump < 8 && !hold) one.jump = 8;
    if (wall !== 0 && !stands) {
      const way = wall > 0 ? 1 : -1;
      one.x += way;
      const kind = across(cave, one, way);
      one.x -= way;
      if (kind !== WALL) one.wall = 0;
      else if (one.jump >= HANGS) one.jump = STANDS;
    }
  }
  if (stands) {
    one.vy = 0;
    one.jump = STANDS;
  } else {
    if (one.jump > 22) one.jump = 22;
    one.vy = JUMP[one.jump++];
  }
  if (one.bits & TURNED) one.vy = -one.vy;
  if (one.vx !== 0) {
    const {vx} = one;
    move(one, vx);
    const kind = across(cave, one, vx);
    if (kind === SPIKES) one.dead = 1;
    else if (kind === WALL) {
      const lead = vx > 0 ? one.x + W - (one.part === 0 ? 1 : 0) : one.x - 1, column = lead / 4 | 0;
      one.x = vx > 0 ? Math.max(0, 4 * column - W) : 4 * (column + 1);
      one.part = 0;
      one.wall = 8 * vx;
      one.bits |= HUGS;
    } else if (kind !== FREE) flip(one, kind, false);
  }
  one.bits &= ~TWICE;
  if (one.dead) return;
  if (one.vy !== 0) {
    one.y += one.vy;
    const kind = along(cave, one, one.vy);
    if (kind === SPIKES) one.dead = 1;
    else if (kind === WALL) {
      land(one, one.vy);
      one.wall = 0;
      stands = !!(one.bits & GROUND);
    } else if (kind !== FREE) {
      flip(one, kind, true);
      stands = false;
    }
  }
  if (!one.dead && ground(cave, one)) {
    const turned = !!(one.bits & TURNED);
    if (turned ? one.vy <= 0 : one.vy >= 0) {
      land(one, turned ? -1 : 1);
      stands = true;
    }
  }
  if (stands) {
    one.bits |= GROUND;
    one.wall = 0;
  }
  one.x = Math.max(0, Math.min(80 - W, one.x));
  if (one.y < 0) one.y = 0;
  if (one.y > 200) one.dead = 1;
}
/* What the things in the cave do to a player after that. */
export function things(cave, one) {
  for (const orb of cave.orbs) if (touch(one, orb, 4, 10)) one.bits |= TWICE;
  for (const {x, y, up} of cave.turns)
    if (touch(one, {x, y}, 2, 8) && up !== !!(one.bits & TURNED)) {
      one.bits ^= TURNED;
      turn(one);
    }
}
export const atDoor = ({door}, {x, y}) => x < door.x + 3 && door.x < x + W + 1 && y < door.y + 11 && door.y < y + H;
export const atStar = ({star}, one) => !!star && touch(one, star, 2, 13);
export const atCheck = ({check}, one) => !!check && touch(one, check, 3, 12);
export const hits = (foe, one) => !foe.off && foe.x <= one.x + W && one.x <= foe.x + 2 && foe.y < one.y + H && one.y < foe.y + 8;

/* One frame of an enemy, before it can hit somebody. */
export function walk(cave, foe) {
  if (foe.off) {
    foe.off--;
    foe.idle = true;
    return;
  }
  foe.idle = false;
  if (foe.kind === TURTLE && foe.bits & 12) foe.vx = -foe.vx;
  const bumped = foe.kind === SAW ? foe.bits & 24 : foe.kind === ROCK ? foe.bits & 8 : 0;
  if (bumped) {
    foe.off = foe.kind === SAW ? 20 : 25;
    foe.x = foe.home.x;
    foe.y = foe.home.y;
  }
  if (foe.bits & 2) {
    foe.vy = JUMP[Math.min(foe.jump, 22)];
    foe.jump = Math.min(foe.jump, 22) + 1;
  }
  const {x, part, vx, vy} = foe;
  if (vx !== 0) {
    move(foe, vx);
    foe.bits &= ~8;
    const side = vx > 0 ? foe.x + 2 - (foe.part === 0 ? 1 : 0) : foe.x;
    if (Math.max(at(cave, side, foe.y), at(cave, side, foe.y + 7)) >= SPIKES) {
      const column = side / 4 | 0;
      foe.x = vx > 0 ? Math.max(0, 4 * column - 2) : 4 * (column + 1);
      foe.part = 0;
      foe.bits |= 8;
    }
  }
  if (vy !== 0) {
    foe.y += vy;
    foe.bits &= ~4;
    const y = vy >= 0 ? foe.y + 7 : foe.y, right = foe.x + 2 - (foe.part === 0 ? 1 : 0);
    const [one, two] = [at(cave, foe.x, y), at(cave, right, y)];
    if (one !== two) foe.bits |= 4;
    foe.bits &= ~16;
    if (Math.max(one, two) >= SPIKES) {
      const line = (y / 8 | 0) - 2;
      foe.y = vy > 0 ? (line + 2) * 8 - 8 : (line + 3) * 8;
      foe.bits |= 16;
      foe.jump = STANDS;
    }
  }
  if (foe.kind === TURTLE && foe.bits & 4) [foe.x, foe.part] = [x, part];
  if (foe.off) foe.off--;
}
