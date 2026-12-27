/* Somebody plays, saves, goes back, leaves and comes again, at random, and the browser fails now
   and then: tests/test_play_engine.py runs this with Node. The clock, the database and the
   emulator are invented here, so that a minute takes a few milliseconds. What is tested is
   `player.js` with `saves.js`, `store.js` and `history.js`.

   node tests/play_fuzz.mjs [first seed] [how many] prints what went wrong, and nothing else. */

const ENGINE = new URL("../web/play/engine/", import.meta.url);

/* ---- the clock ---- */

const world = {now: 0, timers: [], count: 0, busy: 0, life: 0, full: false};
const START = 1.75e12, RealDate = Date;
Object.defineProperty(performance, "now", {value: () => world.now});
globalThis.Date = class extends RealDate {
  constructor(...what) { super(...what.length ? what : [START + world.now]); }
  static now() { return START + world.now; }
};
globalThis.setTimeout = (act, time = 0) => {
  const timer = {at: world.now + Math.max(0, time), n: ++world.count, act, life: world.life};
  world.timers.push(timer);
  return timer;
};
globalThis.clearTimeout = timer => { world.timers = world.timers.filter(one => one !== timer); };
globalThis.MessageChannel = class {
  port1 = {};
  port2 = {postMessage: data => setTimeout(() => this.port1.onmessage?.({data}), 0.05)};
};
/* What goes on by itself, such as the database, needs no time. */
async function settle() {
  do for (let i = 0; i < 3; i++) await new Promise(setImmediate);
  while (world.busy);
}
async function pass(time) {
  const end = world.now + time;
  for (;;) {
    await settle();
    // Of a page that is gone nothing goes on.
    world.timers = world.timers.filter(({life}) => life === world.life);
    const [next] = world.timers.sort((a, b) => a.at - b.at || a.n - b.n);
    if (!next || next.at > end) break;
    world.timers.shift();
    world.now = Math.max(world.now, next.at);
    next.act();
  }
  world.now = end;
}

/* ---- the database: all or nothing of a change, and at times there is no room ---- */

let disk = {};
const within = (key, range) => String(key[0]) === String(range[0]);
globalThis.IDBRequest = class {};
globalThis.IDBKeyRange = {bound: low => ({range: low})};
class Change {
  #work = [];
  #stores = {};
  #life = world.life;
  #writes = false;
  constructor() { this.#soon(); }
  objectStore(name) {
    const rows = this.#stores[name] ??= new Map(disk[name]), ask = act => {
      const asked = Object.assign(new IDBRequest(), {transaction: this});
      this.#work.push([asked, act]);
      return asked;
    };
    const change = act => ask(() => {
      this.#writes = true;
      act();
    });
    return {transaction: this,
      get: key => ask(() => structuredClone(rows.get(JSON.stringify(key)))),
      getAll: ({range}) => ask(() => [...rows].filter(([key]) => within(JSON.parse(key), range))
        .map(([, value]) => structuredClone(value))),
      put: (value, key) => {
        const copy = structuredClone(value);
        return change(() => rows.set(JSON.stringify(key), copy));
      },
      delete: key => change(() => rows.delete(JSON.stringify(key)))};
  }
  #soon() {
    world.busy++;
    setImmediate(() => {
      world.busy--;
      if (this.#life === world.life) this.#step();
    });
  }
  #step() {
    if (this.#work.length) {
      const [asked, act] = this.#work.shift();
      asked.result = act();
      asked.onsuccess?.();
      return this.#soon();
    }
    if (this.#writes && world.full) {
      this.error = new DOMException("", "QuotaExceededError");
      return this.onabort();
    }
    Object.assign(disk, this.#stores);
    this.oncomplete();
  }
}
globalThis.indexedDB = {open() {
  const asked = {result: {transaction: () => new Change()}};
  setImmediate(() => asked.onsuccess());
  return asked;
}};
const kept = (store, key = "game") => disk[store]?.get(JSON.stringify(key));

/* ---- the emulator ---- */

const {Player} = await import(new URL("player.js", ENGINE));
const {History} = await import(new URL("history.js", ENGINE));
const {CHORES} = await import(new URL("pictures.js", ENGINE));
CHORES.picture = async () => "data:,";

const SIZE = 1024, WORDS = SIZE / 4, PART = 32, EVERY = 4, SAVING = EVERY * WORDS / PART;
const mix = (a, b) => {
  a = Math.imul(a ^ b, 0x9E3779B1);
  a = Math.imul(a ^ a >>> 15, 0x85EBCA6B);
  return (a ^ a >>> 13) >>> 0;
};
/* Each frame depends on all before it. A press of A saves, which takes half a second: a number, and
   what follows from it. [sum, saves until this frame, number, was A held, last whole save, ...] */
class Machine {
  width = 2; height = 1; fps = 60; rate = 32768; buttons = {a: "A"}; rom = null;
  start(save) {
    this.all = new Uint32Array(8 + WORDS);
    this.memory = new Uint8Array(this.all.buffer, 32);
    this.memory.fill(255);
    if (save) this.memory.set(save);
    this.all[0] = mix(this.all[8], 77);
  }
  run({held, touch, clock}) {
    const {all} = this;
    all[0] = mix(mix(mix(all[0], held), touch), clock);
    if (all[1]) {
      const done = SAVING - all[1]--;
      if (done % EVERY === 0) for (let i = 0, at = done / EVERY * PART; i < PART; i++, at++)
        all[8 + at] = at ? mix(all[2], at) : all[2];
      if (!all[1]) all[4] = all[2];
    } else if (held & 1 && !all[3]) [all[1], all[2]] = [SAVING, all[0]];
    all[3] = held & 1;
  }
  picture() { return Uint32Array.of(this.all[0], 1); }
  sound() { return new Int16Array(2); }
  state(room) {
    const length = this.all.byteLength;
    const copy = new Uint8Array(room?.byteLength >= length ? room : new ArrayBuffer(65536));
    copy.fill(0).set(new Uint8Array(this.all.buffer));
    return copy.subarray(0, length);
  }
  load(state) { new Uint8Array(this.all.buffer).set(state); }
  battery() { return this.memory.slice(); }
  plug() {}
  chip() { return 0; }
  off() { return false; }
}
/* The number of a save, or "half", or null if there is none. */
function numberOf(data) {
  if (!data || data.every(byte => byte === 255)) return null;
  const [first, ...rest] = new Uint32Array(data.slice().buffer);
  return rest.every((word, at) => word === mix(first, at + 1)) ? first : "half";
}

/* `dropped` is called with the frame from which the game goes on another way. */
function helper(dropped) {
  let history = null, last = Promise.resolve();
  const act = {begin: ({mostBytes, mostFrames}) => { history = new History(mostBytes, mostFrames); },
    add: ({frame, buffer, length, jump}) => history.add(frame, buffer, length, jump),
    cut: ({frame}) => {
      dropped(frame);
      return history.cut(frame);
    },
    before: ({frame}) => history.before(frame),
    reach: ({frame}) => history.reach(frame), ...CHORES};
  return (what, values, transfer = []) => {
    const copy = structuredClone(values, {transfer: CHORES[what] ? [] : transfer});
    const {life} = world;
    world.busy++;
    const answer = last.then(() => act[what](copy));
    last = answer.catch(() => {}).then(() => { world.busy--; });
    return answer.then(value => life === world.life ? value : new Promise(() => {}));
  };
}

/* ---- somebody plays ---- */

async function play(seed) {
  let state = mix(seed, 1);
  const random = count => (state = mix(state, 5)) % count, pick = list => list[random(list.length)];
  Object.assign(world, {now: 0, timers: [], life: world.life + 1, full: false});
  disk = {};
  let player, core, over, seen, unsaved = null, wasFull = false;
  const done = [], must = (right, what) => {
    if (!right) throw new Error(`${what}, after ${done.slice(-12).join(", ")}`);
  };
  const open = async () => {
    core = new Machine();
    seen = new Map();
    const id = "game", game = {id, system: "GB", title: id, about: {id}};
    const send = message => { if (message instanceof ArrayBuffer) player.unseen = 0; };
    const dropped = frame => {
      for (const at of seen.keys()) if (at > frame) seen.delete(at);
    };
    player = new Player({game, core, send, helper: helper(dropped), unsaved,
      limits: {minutes: pick([0.3, 10]), bytes: 1 << 24}});
    const {life} = world;
    over = player.begin().then(() => player.run()).then(() => player.finish())
      .catch(error => { if (life === world.life) player.failed = error; });
    await pass(1);
  };
  const tell = async (type, more = {}, time = 0) => {
    done.push(`${type} ${JSON.stringify(more)} ${time}`);
    player.hear({type, ...more});
    await pass(time);
  };
  const press = async time => {
    await tell("keys", {held: ["a"]}, 40);
    await tell("keys", {held: []}, time);
  };
  const check = () => {
    must(!player.failed, player.failed?.stack);
    const save = kept("saves"), {frame, rewinding} = player;
    for (const {data, complete} of save ? [save, ...save.older] : [])
      must(!complete || numberOf(data) !== "half", "half a save is stored as a whole one");
    must(player.rows.length === player.newest - player.firstRow, "the rows do not fit the frames");
    if (rewinding || player.back.moved) return;
    // Frame by frame the pictures say where the machine was.
    for (const one of player.recent) seen.set(one.frame, one.pixels[0]);
    must(frame === player.newest || !seen.has(frame) || core.all[0] === seen.get(frame),
      `another machine at frame ${frame}`);
  };
  const jump = async (type, more) => {   // after that the frames are new ones
    await tell(type, more, 10);
    seen.clear();
  };
  const actions = [
    [20, () => pass(pick([5, 40, 300, 1500, 3000]))],
    [12, () => press(pick([0, 40, 300, 1500]))],
    [12, async () => {
      await tell("rewind", {on: true}, pick([10, 300, 2500]));
      await tell("rewind", {on: false});
    }],
    [6, () => tell("pause", {on: !random(2)}, 100)],
    [8, async () => {
      seen.delete(player.frame);
      const frame = player.oldest + random(player.newest - player.oldest + 1);
      await tell("seek", {frame});
    }],
    [4, () => tell("moment", {do: "save"}, pick([0, 100]))],
    [3, () => player.moments.size
      && jump("moment", {do: "load", n: pick([...player.moments.keys()])})],
    [3, () => jump("restart")],
    [3, () => jump("restore", {n: random(4)})],
    [3, () => tell("speed", {value: pick([1, 2, 4])}, 300)],
    [4, async () => {   // the page is hidden, at times long before the newest point
      if (random(2) && !player.rewinding) await tell("seek", {frame: player.oldest});
      const {newest, frame} = player;
      await tell("hide");
      if (newest - frame > 610 && !world.full && !wasFull)
        must([...disk.moments.values()].some(one => one.frame === newest), "the newest is gone");
    }],
    [5, async () => {   // it is closed, and opened again
      done.push("close");
      player.over = true;
      player.wake?.();
      await pass(20);
      await over;
      unsaved = player.saves.due;
      must(!unsaved || world.full || wasFull, "left with a save that is not stored");
      const {frame} = player, [sum] = core.all;
      await open();
      if (!world.full && !wasFull) must(player.frame > frame + 3 || player.frame >= frame
        && (player.frame > frame || core.all[0] === sum), "came back somewhere else");
    }],
    [4, async () => {   // or gone at once
      done.push("gone");
      await pass(random(30));
      const listed = () => {
        const save = kept("saves");
        return (save ? [save, ...save.older] : []).map(({data}) => numberOf(data));
      };
      const before = listed(), {busy} = player.saves, number = numberOf(core.battery());
      const made = busy && number !== null && number !== "half" && number === core.all[4];
      world.life++;
      await settle();
      unsaved = null;
      await open();
      must(before[0] === listed()[0], "the save has changed");
      if (!made || world.full || wasFull) return;
      await tell("pause", {on: false}, 3000);
      must(listed().includes(number) || player.saves.busy, "a save is gone");
    }],
    [2, () => {
      world.full = !world.full;
      wasFull = true;
      done.push(`full: ${world.full}`);
    }],
  ];
  const all = actions.reduce((sum, [part]) => sum + part, 0);
  await open();
  for (let step = 0; step < 60; step++) {
    let at = random(all);
    await actions.find(([part]) => (at -= part) < 0)[1]();
    check();
  }
  world.full = false;
  await tell("rewind", {on: false});
  await tell("speed", {value: 1});
  await tell("pause", {on: false}, 8000);
  await press(3000);
  check();
  const number = numberOf(core.battery());
  must(number !== "half" && number === numberOf(kept("saves")?.data), "the last save is missing");
}

console.warn = () => {};
process.on("unhandledRejection", error => console.log(`nobody waited for: ${error.stack}`));
const [first = 1, count = 100] = process.argv.slice(2).map(Number);
for (let seed = first; seed < first + count; seed++)
  await play(seed).catch(({message}) => console.log(`seed ${seed}: ${message}`));
process.exit(0);
