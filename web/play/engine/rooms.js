/* A house of rooms, as Kitty Game keeps it in the memory, and the ways through it. The network is
   told the way to what is wanted, as somebody would who knows the house or has a good nose.

   `rooms` says where the address of the rooms is (`at`) and that of their number (`count`), how
   many addresses one takes (`step`) and how many dots a `tile` has. A room is: the address of its
   tiles, two numbers that do not matter, then its place across and down, its width and its height,
   in tiles and with 32 bits each. A tile has 4 bits, the first of two the lower ones, and 0 is air.
   Rooms do not overlap, and where two walls touch there is an opening. */

const MANY = 300;   // of so many houses the ways are kept
const PART = 8;     // tiles

const word = (ram, at) => ram[at] | ram[at + 1] << 8 | ram[at + 2] << 16 | ram[at + 3] << 24;
const centre = ({across, place, middle}) => across ? [place, middle] : [middle, place];
const between = (value, low, high) => low > high ? (low + high) / 2 : Math.max(low, Math.min(high, value));

export class House {
  constructor(ram, from, count, step, tile) {
    this.tile = tile;
    this.rooms = Array.from({length: count}, (_, i) => {
      const at = from + i * step, [x, y, wide, high] = [12, 16, 20, 24].map(more => word(ram, at + more));
      return {tiles: word(ram, at), x, y, wide, high, right: x + wide, bottom: y + high, doors: []};
    });
    const {rooms} = this;
    this.x = Math.min(...rooms.map(one => one.x));
    this.y = Math.min(...rooms.map(one => one.y));
    this.wide = Math.max(...rooms.map(one => one.right)) - this.x;
    this.high = Math.max(...rooms.map(one => one.bottom)) - this.y;
    this.walls = new Uint8Array(this.wide * this.high).fill(1);
    for (const {tiles, x, y, wide, high} of rooms)
      for (let i = 0; i < wide * high; i++) {
        const value = ram[tiles + (i >> 1)] >> (i & 1 ? 4 : 0) & 15;
        this.walls[(y - this.y + (i / wide | 0)) * this.wide + x - this.x + i % wide] = value ? 1 : 0;
      }
    // An opening is a line, `low` to `high`, at the same `place` across or down. A long one counts
    // as several, or the way through its middle would be a detour.
    this.doors = [];
    for (const [i, one] of rooms.entries())
      for (const [k, other] of rooms.entries()) {
        for (const across of [true, false]) {
          const [end, start, low, high] = across ? ["right", "x", "y", "bottom"] : ["bottom", "y", "x", "right"];
          if (one[end] !== other[start]) continue;
          const from = Math.max(one[low], other[low]) + 1, to = Math.min(one[high], other[high]) - 1;
          if (to - from < 1) continue;
          const parts = Math.ceil((to - from) / PART), [free, need] = [to - from, across ? 7 : 8];
          for (let part = 0; part < parts; part++) {
            const [low, high] = [part, part + 1].map(so => (from + so * free / parts) * tile);
            for (const room of [one, other]) room.doors.push(this.doors.length);
            // Somebody who goes through needs some room around.
            this.doors.push({across, place: one[end] * tile, middle: (low + high) / 2, rooms: [i, k],
              low: Math.max(low, from * tile + need), high: Math.min(high, to * tile - need)});
          }
        }
      }
    // How far it is from each to each other one.
    const n = this.doors.length;
    this.far = new Float32Array(n * n).fill(1e6);
    const {far} = this;
    for (const {doors} of rooms)
      for (const a of doors) for (const b of doors) {
        const [[ax, ay], [bx, by]] = [a, b].map(one => centre(this.doors[one]));
        far[a * n + b] = Math.min(far[a * n + b], Math.abs(ax - bx) + Math.abs(ay - by));
      }
    for (let k = 0; k < n; k++)
      for (let a = 0; a < n; a++) {
        const first = far[a * n + k];
        if (first < 1e6) for (let b = 0; b < n; b++)
          if (first + far[k * n + b] < far[a * n + b]) far[a * n + b] = first + far[k * n + b];
      }
  }
  wall(column, line) {
    const x = column - this.x, y = line - this.y;
    return x < 0 || y < 0 || x >= this.wide || y >= this.high ? 1 : this.walls[y * this.wide + x] ?? 1;
  }
  /* The room around this place, or else the nearest. */
  room(x, y) {
    let best = 0, least = Infinity;
    for (const [i, {x: left, y: top, right, bottom}] of this.rooms.entries()) {
      const {tile} = this;
      const away = Math.max(left * tile - x, 0, x - right * tile) + Math.max(top * tile - y, 0, y - bottom * tile);
      if (away < least) [best, least] = [i, away];
      if (!away) break;
    }
    return best;
  }
  /* The way from one place to another: how long it is, and where to go first. */
  way([x, y], [toX, toY]) {
    const here = this.room(x, y), there = this.room(toX, toY), n = this.doors.length;
    if (here === there) return {far: Math.abs(toX - x) + Math.abs(toY - y), x: toX, y: toY, near: true};
    let best = {far: 1e6, x: toX, y: toY, near: false};
    // It counts from the middle of each opening, or two rooms could send somebody to and fro.
    const to = (door, fromX, fromY) => {
      const [dx, dy] = centre(this.doors[door]);
      return Math.abs(dx - fromX) + Math.abs(dy - fromY);
    };
    const last = this.rooms[there].doors.map(door => [door, to(door, toX, toY)]);
    for (const first of this.rooms[here].doors) {
      const start = to(first, x, y);
      for (const [end, rest] of last) {
        const far = start + this.far[first * n + end] + rest;
        if (far >= best.far) continue;
        // Not only as far as the opening, but through it.
        const {across, place, low, high, rooms: [from]} = this.doors[first], on = place + (from === here ? 7 : -7);
        best = {far, near: false, x: across ? on : between(x, low, high), y: across ? between(y, low, high) : on};
      }
    }
    return best;
  }
}

const houses = new Map();
export function houseIn(ram, {at, count, step, tile}) {
  const from = word(ram, at), many = word(ram, count);
  if (!(many > 0 && many < 400 && from > 0 && from + many * step < ram.length)) return null;
  // While a house is being built, or if it is something else, the sizes make no sense.
  const LARGE = 2000, ends = [LARGE, LARGE, -LARGE, -LARGE];
  for (let i = 0; i < many; i++) {
    const [x, y, wide, high] = [12, 16, 20, 24].map(more => word(ram, from + i * step + more));
    if (!(Math.abs(x) < LARGE && Math.abs(y) < LARGE && wide > 0 && high > 0 && wide < 256 && high < 256)) return null;
    ends[0] = Math.min(ends[0], x);
    ends[1] = Math.min(ends[1], y);
    ends[2] = Math.max(ends[2], x + wide);
    ends[3] = Math.max(ends[3], y + high);
  }
  if ((ends[2] - ends[0]) * (ends[3] - ends[1]) > 500000) return null;
  let [one, two] = [many, 7];
  for (let i = 0; i < many; i++)
    for (let k = 12; k < 28; k += 4) {
      const value = word(ram, from + i * step + k);
      one = Math.imul(one ^ value, 0x01000193) ^ one >>> 13;
      two = Math.imul(two + value, 0x5bd1e995) ^ two >>> 15;
    }
  const name = `${one} ${two}`;
  let house = houses.get(name);
  if (!house) {
    if (houses.size >= MANY) houses.delete(houses.keys().next().value);
    houses.set(name, house = new House(ram, from, many, step, tile));
  }
  return house;
}

/* Which of the wanted things each of the two should go for, and the way there: two different ones,
   so that both ways together are as short as they can be. */
let floats = null;
export function waysIn(ram, rooms, {at, count, step, found, middle}, places, own) {
  const house = houseIn(ram, rooms);
  if (!house) return null;
  if (floats?.buffer !== ram.buffer) floats = new DataView(ram.buffer);
  const spot = (place, [mx, my]) => [0, 4].map((more, i) =>
    floats.getFloat32(ram.byteOffset + place + more, true) + (i ? my : mx));
  const people = places.map(place => spot(place, own)), from = word(ram, at), things = [];
  for (let i = 0; i < word(ram, count) && i < 40; i++)
    if (!ram[from + i * step + found]) things.push(spot(from + i * step, middle));
  const ways = people.map(one => things.map(thing => house.way(one, thing)));
  const which = [-1, -1];
  let far = Infinity;   // of both together, or of the nearer one if there is only one thing
  for (const [i, one] of ways[0].entries())
    for (const [k, other] of ways[1].entries()) {
      if (i === k && things.length > 1) continue;
      const both = i === k ? Math.min(one.far, other.far) : one.far + other.far;
      if (both < far) [far, which[0], which[1]] = [both, i, k];
    }
  return {house, people, left: things.length, far: things.length ? far : 0, ways: which.map((one, i) => ways[i][one] ?? null)};
}
