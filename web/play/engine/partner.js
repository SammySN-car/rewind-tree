/* The AI that plays along with somebody: beside them or against them, as another player of the
   same console. It was trained for one game (see `../../../training/`), and is a small network that
   gets a few numbers from the console's memory and says which buttons to hold next.

   `about` is `../partners/<game>.json`: where those numbers are, what they mean, and which buttons
   there are to choose from. The training uses this file too, so both see the same.

   A field says where it is for each player, as `at: [mine, theirs]`. Its kinds:
     number  bytes from low to high, `signed`, minus `minus`, divided by `by`. With `real: 4` or
             `real: 8` it is a floating-point number of so many bytes, also in the kinds below
     one     which of `of` values it has; two addresses with `of: [a, b]` make a pair
     bits    each bit by itself
     apart   the distance to the same field of the other player, near and far
     free    how far it is to the next wall on the left, on the right, above and below, and whether
             there is one here. The places are those of x and y in dots, and `map` says where the
             tiles are, how `wide` a row of them is, and how a `wall` looks: [bits, their value]
     around  the tiles around a player: `left`, `right`, `up` and `down` so many from the one in
             the middle. For each there is a number for each of the `marks`, [bits, their value].
             Here `map` also says how `high` it is, and it goes on at the other side. `middle` is
             where in the player's picture the middle is, and `tile` how many dots a tile has.
             With `large` the places are those of numbers of 16 bits, `signed`
     same    whether it is the same number as that of the other
     rooms   for a game with a house of `rooms` (see rooms.js): the way to one of the things that are
             `wanted`, so that the other player can go for another one, how far the walls are, and
             as in `around` the tiles around the player, who is at `at`
     cave    for a game whose levels are not in its memory. Then the file has a drawing of each: the
             number of the level is at `level`, and `tiles` has a letter for each tile, line by line.
             What is told is which of the `kinds` of letters, walls first, the tiles around are. `at` is
             [x, y, bits] of a player, x and y of 16 bits, in numbers of which a tile has `tile`,
             and `middle` is added. For each of the `ways` there is how long it still is, how much longer or
             shorter from the places nearby, and where the way leads. `far` has a letter for each
             tile, from "#" for 0 on in steps of `unit`, or a space where there is no way, and
             perhaps a second drawing for a player with one of the bits `turned`. A way is left out
             while the byte at `gone` plus the level is not 0. With `swapped` the bytes of each pair
             have changed places, as in the memory of the Mega Drive
     way     a direction, as a number of which `round` make a full turn: how far it leads across and
             down. If it is turned around, only the first changes its sign
     there   always 1, to tell whether there is somebody on a seat, see below
   Fields with `both: address` are the same for everybody. What is `own` is not told about the other.
   With `from` it is the distance to one thing that is always there, at `both`, or where `to` leads.
   With two ways in `to` each player has another such thing, such as the shot of the other one.

   Of some things there are `many`, such as missiles: `count` of them, `step` addresses apart. One
   is there if the byte at `there` is not `gone`, or if the byte at `below` says that there are
   more. Their fields have `both`, or `at` if each player
   has some, and one more kind:
     from    the distance from a player, who is at `at`, to the thing, which is at `both`
   And `same` compares what the player has `at` with what the thing has as `both`.

   In newer games such things may be anywhere in the memory, and a `table` has their addresses:
   a hash table as programs in Rust have it. At `table` are the number of its
   places minus one and the address of a mark for each, which is below 128 for one that is taken.
   Before the marks, from the last to the first, are 8 bytes each: a key and the address. Then
   `both` counts from that address, and `count` is how many are seen at most.

   Other games keep a plain list of such addresses, for all kinds of things together: `list` says
   where it begins (`at`), how many `places` it has and how far apart they are (`step`). Those that
   fit all of `is` are seen, each [place in the thing, value], as in `plays` below. An address has
   16 bits here, from low to high, and 0 stands for nothing.

   A field `through` such addresses counts from where they lead: [100, 6] is the address that is 6
   behind the address that is at 100. There is one way for both, or one for each player.

   In some games more than two take part, in teams. There `seats` says at which places (`team`) it
   is told who is in which one, the two players first, and `there` when each of them is there and
   can be seen, as in `plays`; until then their seat is empty. A field with a `seat` has an address
   `at` for each of all these. Seat 0 is the player, 1 the first other one in their team, and the
   next ones are the others, in the order of the game. With `kind: "apart"` it is how far it is from the player to the one on that seat, and
   with "from" how far it is from the one on that seat to the thing at `both`.

   A place in `plays` and `menu` is an address, or [mine, theirs], or {"through": [100, 6], "at": 3}
   for what is 3 behind where such a way leads. If it leads nowhere, that does not fit. */

import {PLAYER} from "./core.js";
import {waysIn} from "./rooms.js";

const FAR = 8;   // no number is larger than this

/* The bits of the buttons of each action. In some games the second player sees everything from the
   other side: `mirror` says which buttons change places for them, and numbers of fields with
   `mirror` change their sign, so that both play as if they were the first. Where that is not always the
   second player, `turn` says for whom it is so, by places and values as in `plays`. */
export function buttonsOf({actions, mirror = {}}, turned, bit) {
  const other = name => turned ? mirror[name] ?? name : name;
  return actions.map(names => names.reduce((sum, name) => sum | 1 << bit(other(name)), 0));
}
/* Whether this player sees everything from the other side now, as 0 or 1. */
export const turnedIn = (ram, {turn}, side) => turn ? +fits(ram, turn, side) : side;

/* A function that writes a field into `out` from `to` on, and how many numbers it needs. */
let floats = new DataView(new ArrayBuffer(8));
function reader(field) {
  const {kind = "number", by = 1, minus = 0, signed = false, real = 0, of} = field;
  const value = (ram, places) => {
    if (real) {
      if (floats.buffer !== ram.buffer) floats = new DataView(ram.buffer);
      const at = ram.byteOffset + places[0];
      return real === 8 ? floats.getFloat64(at, true) : floats.getFloat32(at, true);
    }
    let sum = 0;
    for (let i = places.length - 1; i >= 0; i--) sum = sum * 256 + ram[places[i]];
    const top = 256 ** places.length;
    return signed && sum >= top / 2 ? sum - top : sum;
  };
  // What is not a number counts as 0, or the network could decide nothing at all.
  const cut = number => number > FAR ? FAR : number < -FAR ? -FAR : number || 0;
  if (kind === "number")
    return [1, (ram, mine, _, out, to) => { out[to] = cut((value(ram, mine) - minus) / by); }];
  if (kind === "apart" || kind === "from")
    return [2, (ram, mine, theirs, out, to) => {
      const apart = value(ram, theirs) - value(ram, mine) - minus;
      out[to] = cut(apart / by);
      out[to + 1] = cut(8 * apart / by);
    }];
  if (kind === "there") return [1, (ram, mine, theirs, out, to) => { out[to] = 1; }];
  if (kind === "way")
    return [2, (ram, mine, _, out, to) => {
      const angle = 2 * Math.PI * value(ram, mine) / field.round;
      out[to] = Math.cos(angle);
      out[to + 1] = Math.sin(angle);
    }];
  if (kind === "same")
    return [1, (ram, mine, theirs, out, to) => {
      out[to] = value(ram, mine) === value(ram, theirs) ? 1 : 0;
    }];
  if (kind === "bits")
    return [8, (ram, [place], _, out, to) => {
      for (let bit = 0; bit < 8; bit++) out[to + bit] = ram[place] >> bit & 1;
    }];
  if (kind === "free") {
    const {at: start, wide, wall: [bits, value]} = field.map;
    return [5, (ram, [across, down], _, out, to) => {
      const here = start + (ram[down] >> 3) * wide + (ram[across] >> 3);
      const wall = place => (ram[place] & bits) === value;
      for (const [i, step] of [-1, 1, -wide, wide].entries()) {
        let far = 0;
        while (far < wide && !wall(here + step * (far + 1))) far++;
        out[to + i] = far / by;
      }
      out[to + 4] = wall(here) ? 1 : 0;
    }];
  }
  if (kind === "around") {
    const {left, right, up, down, marks, middle: [mx, my], tile, large} = field;
    const dots = (ram, at) => large ? ram[at] | ram[at + 1] << 24 >> 16 : ram[at];
    const {at: start, wide, high} = field.map, across = left + right + 1;
    return [across * (up + down + 1) * marks.length + 2, (ram, [x, y], _, out, to) => {
      const [px, py] = [dots(ram, x) + mx, dots(ram, y) + my];
      const column = Math.floor(px / tile), line = Math.floor(py / tile);
      for (let row = -up; row <= down; row++) {
        if (line + row < 0 || line + row >= high) continue;
        for (let one = -left; one <= right; one++) {
          const place = start + (line + row) * wide + (column + one + wide) % wide;
          const which = to + ((row + up) * across + one + left) * marks.length;
          for (const [i, [bits, value]] of marks.entries())
            if ((ram[place] & bits) === value) out[which + i] = 1;
        }
      }
      // And where in the middle one.
      const last = to + across * (up + down + 1) * marks.length;
      out[last] = px / tile - column;
      out[last + 1] = py / tile - line;
    }];
  }
  if (kind === "rooms") {
    const {rooms, wanted, middle, left, right, up, down} = field, {tile} = rooms, across = left + right + 1;
    const rays = [[-1, 0], [1, 0], [0, -1], [0, 1]], LONG = 32, first = 8 + rays.length;
    return [first + across * (up + down + 1), (ram, [mine], [theirs], out, to) => {
      const all = waysIn(ram, rooms, wanted, [mine, theirs], middle);
      if (!all) return;
      const {house, people: [[x, y]], ways: [way]} = all;
      if (way) {
        const [dx, dy] = [way.x - x, way.y - y];
        out.set([1, cut(dx / by), cut(8 * dx / by), cut(dy / by), cut(8 * dy / by),
          cut(way.far / (8 * by)), way.near ? 1 : 0, all.left / 8], to);
      }
      const column = Math.floor(x / tile), line = Math.floor(y / tile);
      for (const [i, [h, v]] of rays.entries()) {
        let far = 0;
        while (far < LONG && !house.wall(column + h * (far + 1), line + v * (far + 1))) far++;
        out[to + 8 + i] = far / 16;
      }
      for (let row = -up; row <= down; row++)
        for (let one = -left; one <= right; one++)
          out[to + first + (row + up) * across + one + left] = house.wall(column + one, line + row);
    }];
  }
  if (kind === "cave") {
    const {level, wide, high, tile: [tw, th], middle: [mx, my], left, right, up, down, kinds, tiles, ways,
      unit, turned = 0, swapped, near = 2, steps = [3, 8]} = field;
    const across = left + right + 1, first = across * (up + down + 1) * kinds.length + 2;
    const span = 2 * near + 1, each = 2 + span * span + 2 * steps.length, size = wide * high;
    const place = (ram, at) => ram[at] | ram[at + 1] << 24 >> 16;
    return [first + each * ways.length, (ram, [x, y, bits], _, out, to) => {
      const which = ram[level], cave = tiles[which];
      const [px, py] = [(place(ram, x) + mx) / tw, (place(ram, y) + my) / th];
      const column = Math.floor(px), line = Math.floor(py);
      if (!cave || column < 0 || line < 0 || column >= wide || line >= high) return;
      for (let row = -up; row <= down; row++) for (let one = -left; one <= right; one++) {
        if (line + row < 0 || line + row >= high || column + one < 0 || column + one >= wide) continue;
        const kind = kinds.indexOf(cave[(line + row) * wide + column + one]);
        if (kind >= 0) out[to + ((row + up) * across + one + left) * kinds.length + kind] = 1;
      }
      out[to + first - 2] = px - column;
      out[to + first - 1] = py - line;
      for (const [i, {far, gone}] of ways.entries()) {
        const chart = far[which], from = ram[bits] & turned && chart?.length > size ? size : 0;
        const long = (c, l) => {
          if (c < 0 || l < 0 || c >= wide || l >= high) return -1;
          const letter = chart.charCodeAt(from + l * wide + c) - 35;
          return letter < 0 ? -1 : letter - (letter > 57);   // "\\" is not used
        };
        const here = long(column, line), at = to + first + i * each;
        if (gone !== undefined && ram[swapped ? gone + which ^ 1 : gone + which] || !chart || here < 0) continue;
        out[at] = 1;
        out[at + 1] = cut(here * unit / by);
        for (let row = -near; row <= near; row++) for (let one = -near; one <= near; one++) {
          const there = long(column + one, line + row);
          out[at + 2 + (row + near) * span + one + near] = there < 0 ? 1 : cut((there - here) * unit / 16);
        }
        // Along the shortest way, from tile to tile.
        let [c, l, now] = [column, line, here];
        for (let step = 1, k = 0; k < steps.length; step++) {
          let best = null;
          for (let row = -2; row <= 2; row++) for (let one = -2; one <= 2; one++) {
            // Not through a wall that is one tile thick.
            if (kinds.indexOf(cave[(l + (row / 2 | 0)) * wide + c + (one / 2 | 0)]) === 0) continue;
            const there = long(c + one, l + row);
            if (there >= 0 && there < (best?.there ?? now)) best = {there, c: c + one, l: l + row};
          }
          if (best) [c, l, now] = [best.c, best.l, best.there];
          if (step < steps[k]) continue;
          out[at + 2 + span * span + 2 * k] = (c - column) / 8;
          out[at + 3 + span * span + 2 * k++] = (l - line) / 8;
        }
      }
    }];
  }
  if (kind === "one") {
    const many = [of].flat(), size = many.reduce((all, one) => all * one, 1);
    return [size, (ram, places, _, out, to) => {
      let which = 0;
      for (const [i, count] of many.entries())
        which = which * count + Math.min(ram[places[i]], count - 1);
      out[to + which] = 1;
    }];
  }
  throw new Error(`no such kind of field: ${kind}`);
}
const TWO = ["apart", "from", "same", "rooms"];   // these look at two places
const listed = places => [places].flat();
const moved = (places, by) => listed(places).map(place => place + by);

/* Whether all these places in the memory, from `from` on, have their values: see `Partner`. */
export const fits = (ram, places, side = 0, from = 0) => places.every(([place, value, so = true]) => {
  const way = place.through ? follow(ram, place.through) : from;
  if (place.through && !way) return false;
  const here = ram[way + (place.through ? place.at : Array.isArray(place) ? place[side] : place)];
  if (so === "as" || so === "unlike") return (here === ram[value]) === (so === "as");
  return so === "<" ? here < value : (here === value) === so;
});

/* Where a way through addresses leads, or 0. */
const short = (ram, at) => ram[at] + 256 * ram[at + 1];
function follow(ram, way) {
  let at = 0;
  for (const by of way) if (!(at = short(ram, at + by))) return 0;
  return at;
}
/* The addresses in a list of those things that fit, and at most so many. */
export function listedIn(ram, {at, step, places}, is, most = Infinity) {
  const found = [];
  for (let i = 0; i < places && found.length < most; i++) {
    const one = short(ram, at + i * step);
    if (one && fits(ram, is, 0, one)) found.push(one);
  }
  return found;
}

/* The addresses of the first `most` things in a hash table. */
export function placesIn(ram, table, most = Infinity) {
  const word = at => ram[at] + 256 * ram[at + 1] + 65536 * ram[at + 2] + 16777216 * ram[at + 3];
  const mask = word(table), marks = word(table + 4), found = [];
  if (!marks || mask >= 65536 || marks + mask >= ram.length) return found;
  for (let i = 0; i <= mask && found.length < most; i++)
    if (ram[marks + i] < 128) found.push(word(marks - 8 * (i + 1) + 4));
  return found.filter(at => at < ram.length - 64);
}

/* Who is on which seat for the player `side`, as numbers of the game: themselves, the first other one
   of their team, and the other team. Nobody is -1. */
function seatsOf(ram, {team, there = []}, side, seats) {
  seats.fill(-1);
  seats[0] = side;
  let mates = 0, next = 2;
  for (const [who, place] of team.entries()) {
    if (who === side) continue;
    const seat = ram[place] !== ram[team[side]] ? next++ : mates++ ? 0 : 1;
    if (seat && fits(ram, there[who] ?? [], side)) seats[seat] = who;
  }
}

/* What one player sees: `flat` numbers, and then those of the things of which there are many. */
export class Sight {
  constructor({fields, actions, many = [], turn, seats}) {
    Object.assign(this, {turn, seats, sits: Array(1 + (seats?.team.length ?? 0)).fill(-1)});
    this.parts = [];
    this.things = [];
    this.tables = [];
    let size = 0;
    const add = (field, turned, places, list = this.parts) => {
      const [length, read] = reader(field), {through} = field;
      const ways = through && (Array.isArray(through[0]) ? through : [through, through]);
      list.push({read, places, turned, ways, to: size,
        length: !field.mirror ? 0 : field.kind === "way" ? 1 : length});
      size += length;
    };
    for (const field of fields) {
      if (field.seat !== undefined) {
        add(field, false, field.at?.map(listed));
        Object.assign(this.parts.at(-1), {seat: field.seat, target: field.both && listed(field.both),
          two: field.kind === "apart"});
        continue;
      }
      if (field.kind === "from") {
        // One thing that is always there: how far it is from this player, and from the other.
        const {both, to = [], ...rest} = field, places = field.at.map(listed);
        for (const turned of field.own ? [false] : [false, true]) {
          add(rest, turned, places);
          Object.assign(this.parts.at(-1), {thing: listed(both), leads: Array.isArray(to[0]) ? to : [to, to]});
        }
        continue;
      }
      if (field.both !== undefined) {
        add(field, false, [listed(field.both), listed(field.both)]);
        continue;
      }
      const places = field.at.map(listed);
      add(field, false, places);
      if (!TWO.includes(field.kind) && !field.own) add(field, true, places);
    }
    // And what it did last, as it takes a moment until that shows.
    this.before = size;
    this.flat = size += actions.length;
    this.groups = many.map(({count, step = 1, there, gone = 0, below, table, list, is, fields}) => {
      const from = size, owned = Array.isArray(there), things = [];
      const spread = table !== undefined || list !== undefined;   // anywhere in the memory
      if (spread) [step, there] = [0, 0];
      for (const turned of owned ? [false, true] : [false])
        for (let i = 0; i < count; i++) {
          const thing = {to: size, gone, below, number: i, turned, parts: [],
            there: (owned ? there : [there, there]).map(place => place + i * step)};
          size += 2;   // whether it is there, and whether it is the player's own
          for (const field of fields) {
            const against = field.kind === "from" || field.kind === "same";
            const at = field.at?.map(places => against ? listed(places)
              : moved(places, i * step));
            if (!against)
              add(field, turned, at ?? Array(2).fill(moved(field.both, i * step)), thing.parts);
            else for (const other of field.own ? [false] : [false, true]) {
              const thing_ = field.of ? field.of.map(places => moved(places, i * step))
                : Array(2).fill(moved(field.both, i * step));
              add(field, other, at, thing.parts);
              Object.assign(thing.parts.at(-1), {against: thing_, owner: turned});
            }
          }
          things.push(thing);
        }
      if (!spread) this.things.push(...things);
      else {
        for (const {parts} of things)
          for (const part of parts) {
            const places = part.against ?? part.places;
            part.from = [...places[0]];
            places.fill(part.now = [...places[0]]);   // changes with each thing
          }
        this.tables.push({things, places: list ? ram => listedIn(ram, list, is, count)
          : ram => placesIn(ram, table, count)});
      }
      const all = count * (owned ? 2 : 1);
      return {count: all, width: (size - from) / all};
    });
    this.size = size;
  }
  /* `side` is 0 for the first player and 1 for the second. */
  look(ram, side, last, out) {
    out.fill(0);
    const other = turnedIn(ram, this, side);
    if (this.seats) seatsOf(ram, this.seats, side, this.sits);
    const mirror = ({to, length}) => {
      if (other) for (let i = to; i < to + length; i++) out[i] = -out[i];
    };
    // The places of a player's field, or null if there is nothing where it leads to.
    const led = ({places, ways}, who) => {
      if (!ways) return places[who];
      const from = follow(ram, ways[who]);
      return from && places[who].map(place => from + place);
    };
    for (const part of this.parts) {
      const {read, turned, to, thing, seat} = part;
      if (seat !== undefined) {
        const who = this.sits[seat];
        if (who < 0) continue;
        read(ram, part.places?.[part.two ? side : who], part.target ?? part.places?.[who], out, to);
        mirror(part);
        continue;
      }
      const me = turned ? 1 - side : side, way = part.leads?.[me];
      const mine = led(part, me);
      let theirs = part.places[1 - me];
      if (thing) {
        const from = way.length ? follow(ram, way) : 0;
        theirs = from || !way.length ? thing.map(place => from + place) : null;
      } else if (part.ways) theirs = led(part, 1 - me) || mine;
      if (!mine || !theirs) continue;
      read(ram, mine, theirs, out, to);
      mirror(part);
    }
    out[this.before + last] = 1;
    const tell = ({to, turned, parts}, owner) => {
      out[to] = 1;
      out[to + 1] = turned ? 0 : 1;
      for (const part of parts) {
        const me = part.turned ? 1 - side : side;
        const mine = led(part, me);
        if (!mine) continue;
        part.read(ram, mine, part.against?.[owner], out, part.to);
        mirror(part);
      }
    };
    for (const thing of this.things) {
      const {there, gone, below, number, turned} = thing, owner = turned ? 1 - side : side;
      if (below === undefined ? ram[there[owner]] !== gone : number < ram[below]) tell(thing, owner);
    }
    for (const {places, things} of this.tables)
      for (const [i, at] of places(ram).entries()) {
        for (const {now, from} of things[i].parts)
          for (let k = 0; k < now.length; k++) now[k] = from[k] + at;
        tell(things[i], side);
      }
    return out;
  }
}

/* Numbers of 16 bits, from the file of a network. */
const half = bits => {
  const sign = bits & 0x8000 ? -1 : 1, power = bits >> 10 & 31, rest = bits & 1023;
  return sign * (power ? 2 ** (power - 15) * (1 + rest / 1024) : 2 ** -14 * rest / 1024);
};

/* Layers that are all connected, with nothing below zero between them. Of many things each one
   goes through the same `each` layers, and the largest numbers of all of them go on: then it does
   not matter how many there are and in which order. */
export class Network {
  constructor(sight, {layers, each = [64, 64], actions}, data) {
    const numbers = Float32Array.from(new Uint16Array(data), half);
    let at = 0;
    const make = sizes => sizes.slice(1).map((to, i) => {
      const from = sizes[i];
      return {from, to, weights: numbers.subarray(at, at += from * to),
        bias: numbers.subarray(at, at += to), out: new Float32Array(to)};
    });
    this.flat = sight.flat;
    this.groups = sight.groups.map(({count, width}) => ({count, width, layers: make([width, ...each])}));
    const wide = this.groups.length * each.at(-1);
    this.together = new Float32Array(sight.flat + wide);
    this.layers = make([sight.flat + wide, ...layers, actions.length]);
    if (at !== numbers.length) throw new Error("this is another network");
  }
  #through(layers, input, last) {
    for (const [i, {from, to, weights, bias, out}] of layers.entries()) {
      out.set(bias);
      // Most of what is seen is zero.
      for (let a = 0; a < from; a++) {
        const value = input[a];
        if (!value) continue;
        const row = a * to;
        for (let b = 0; b < to; b++) out[b] += value * weights[row + b];
      }
      if (last || i < layers.length - 1) for (let b = 0; b < to; b++) if (out[b] < 0) out[b] = 0;
      input = out;
    }
    return input;
  }
  /* How much it is for each action. */
  run(input) {
    const {together} = this;
    together.fill(0);
    together.set(input.subarray(0, this.flat));
    let at = this.flat, to = this.flat;
    for (const {count, width, layers} of this.groups) {
      const size = layers.at(-1).to;
      for (let i = 0; i < count; i++, at += width) {
        if (!input[at]) continue;
        const out = this.#through(layers, input.subarray(at, at + width), true);
        for (let b = 0; b < size; b++) if (out[b] > together[to + b]) together[to + b] = out[b];
      }
      to += size;
    }
    return this.#through(this.layers, together, false);
  }
}

/* The one who plays. It decides after every `skip` frames, as in its training, and holds its
   buttons until then. In the menus it follows the first of the rules `menu` whose places in the
   memory have these values, and otherwise it waits for the others. A rule with a `side` is only for
   the first player (0) or the second one (1), and it waits `after` times at first, so that
   somebody can read who has won. It plays while the `plays` have their values, and
   with `false` behind such a value it must be another one, and with "<" a smaller one. With "as"
   or "unlike" the value is a place, too, that must hold the same or something else. Where
   several buttons belong together, `press` has a list of them. */
export class Partner {
  /* `side` is 0 for the first player and 1 for the second, `bit` the number of a button. */
  constructor({about, network, side, bit, random = Math.random}) {
    const bits = names => names.reduce((sum, name) => sum | 1 << bit(name), 0);
    const others = names => names.reduce((sum, name) =>
      sum | 1 << bit(name) + (side ? -PLAYER : PLAYER), 0);
    Object.assign(this, {about, network, side, bits, others, random, sight: new Sight(about),
      buttons: [0, 1].map(turned => buttonsOf(about, turned, bit)), last: 0, held: 0, left: 0, rest: 0,
      most: Infinity,
      heard: 0,             // what the other one has pressed since the last round
      rule: null,            // the one of the menu that holds now
      lies: null, idle: 0});   // where the thing to fetch is, and the decisions since it moved
    this.view = new Float32Array(this.sight.size);
  }
  /* Whether a round is on, so that the network decides and not the rules for the menu. */
  plays(ram) { return fits(ram, this.about.plays, this.side); }
  /* The buttons for the next frame. `other` is what the other player holds: with `waits` a rule
     for the menu applies only after they have pressed one of those buttons themselves. */
  next(ram, other = 0) {
    this.heard |= other;
    if (this.left-- > 0) return this.held;
    const {about, side} = this, is = places => fits(ram, places, side);
    if (this.plays(ram)) {
      [this.heard, this.rule] = [0, null];
      this.left = about.skip - 1;
      const way = this.#fetch(ram);
      this.last = way >= 0 ? way
        : this.#choose(this.network.run(this.sight.look(ram, side, this.last, this.view)));
      return this.held = this.buttons[turnedIn(ram, about, side)][this.last];
    }
    [this.last, this.held, this.left, this.lies] = [0, 0, 3, null];
    // A button is let go before the next one, and nobody hurries through a menu.
    if (this.rest-- > 0) return 0;
    const rule = about.menu.find(rule => (rule.side ?? side) === side && is(rule.when)
      && (!rule.waits || this.heard & this.others(rule.waits)));
    const fresh = rule !== this.rule;
    this.rule = rule;
    if (!rule) return 0;
    if (fresh && rule.after) return (this.rest = rule.after, 0);
    this.rest = rule.rest ?? 5;
    return this.held = this.bits([rule.press[this.random() * rule.press.length | 0]].flat());
  }
  /* A network can have learned to wait for a puck that lies still where both could get it, and then
     nobody ever fetches it. `fetch` in the file of a game says where that is (`at`, across and
     down), where the players are (`me`), after how many frames one has waited long enough, and
     from where to where, down, each of them gets it (`within`). Returns the action that leads
     straight to it, or -1. */
  #fetch(ram) {
    const {fetch, actions, mirror, skip} = this.about;
    if (!fetch) return -1;
    const lies = fetch.at.map(place => ram[place]), [low, high] = fetch.within[this.side];
    this.idle = this.lies && lies.every((at, i) => at === this.lies[i]) ? this.idle + 1 : 0;
    this.lies = lies;
    if (this.idle * skip < fetch.after || lies[1] < low || lies[1] > high) return -1;
    const [across, down] = fetch.me.map((places, i) => lies[i] - ram[places[this.side]]);
    // The actions are for somebody who sees everything from the first player's side.
    const turned = turnedIn(ram, this.about, this.side);
    const names = [across && (across < 0 ? "left" : "right"), down && (down < 0 ? "up" : "down")]
      .filter(Boolean).map(name => turned && mirror?.[name] || name);
    return actions.findIndex(action => action.length === names.length
      && action.every(name => names.includes(name)));
  }
  /* By chance, but what is worth more comes more often, all the more if it is `sure`. The list
     `sure` of a game has a number for each level, and `most` is the largest for this one. */
  #choose(worth) {
    const best = Math.max(...worth), sure = Math.min(this.most, this.network.sure ?? 1);
    const chances = Array.from(worth, one => Math.exp(sure * (one - best)));
    let left = this.random() * chances.reduce((sum, one) => sum + one, 0);
    const which = chances.findIndex(chance => (left -= chance) < 0);
    return Math.max(0, which);
  }
}

const PARTNERS = new URL("../partners/", import.meta.url), LEVELS = 3;
/* What is needed for the partner of a game, `level` from 1 to 3. */
export async function partnerOf(id, level) {
  const get = async name => {
    const answer = await fetch(new URL(name, PARTNERS));
    if (!answer.ok) throw new Error(`there is no ${name}`);
    return answer;
  };
  if (!(level >= 1 && level <= LEVELS)) throw new Error("there is no such level");
  const [about, data] = await Promise.all([get(`${id}.json`).then(one => one.json()),
    get(`${id}-${level}.bin`).then(one => one.arrayBuffer())]);
  const network = new Network(new Sight(about), about, data);
  return {about, network: Object.assign(network, {sure: about.sure?.[level - 1] ?? 1})};
}
