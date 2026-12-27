/* Two engines in one page, for test_together.py: `Two` connects them by a way that is slow,
   uneven and loses messages. It runs as the body of a function. */
const {open} = await import("/web/play/engine/client.js");
const wire = window.wire = await import("/web/play/engine/wire.js");
const {unpacked} = await import("/web/play/engine/zip.js");
const {games} = await (await fetch("/web/play/games/games.json")).json();
window.sleep = time => new Promise(done => setTimeout(done, time));
window.until = async (test, seconds = 20) => {
  const end = performance.now() + 1000 * seconds;
  while (!await test()) {
    if (performance.now() > end) throw new Error(`never true: ${test}`);
    await sleep(5);
  }
};
window.fileOf = async (id, name = null) => {
  const {file} = games.find(game => game.id === id);
  const bytes = await (await fetch(new URL(file, new URL("/web/play/games/", location)))).blob();
  return unpacked(new File([bytes], name ?? file.split("/").at(-1)));
};
/* Always the same numbers. */
window.dice = seed => () => {
  seed = seed + 0x6D2B79F5 | 0;
  let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
  t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
  return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
};
/* The way from one port to the other: `delay` and up to `jitter` more milliseconds, some lost,
   some twice. What is `sure` arrives, and in order. `change` may put something else in. */
window.Way = class {
  constructor(from, to, {delay = 0, jitter = 0, loss = 0, twice = 0, seed = 1, change} = {}) {
    Object.assign(this, {to, count: 0, bytes: 0, cut: false, queue: []});
    const roll = dice(seed);
    let last = 0;
    from.onmessage = ({data: {sure, data}}) => {
      if (this.cut) return;
      this.count++;
      this.bytes += data.byteLength;
      for (const one of change?.(data, sure) ?? [data]) {
        const wait = delay + jitter * roll();
        if (!sure) {
          if (roll() < loss) continue;
          this.give(wait, sure, one.slice(0));
          if (roll() < twice) this.give(wait + jitter * roll(), sure, one.slice(0));
          continue;
        }
        // Timers alone would not keep the order.
        this.queue.push(one);
        last = Math.max(last, performance.now() + wait);
        setTimeout(() => {
          const next = this.queue.shift();
          if (!this.cut) this.to.postMessage({sure, data: next});
        }, last - performance.now());
      }
    };
  }
  give(wait, sure, data) { setTimeout(() => this.cut || this.to.postMessage({sure, data}), wait); }
};
window.Side = class {
  sums = new Map(); pictures = []; notes = []; status = {}; delays = new Set(); sounds = 0;
  constructor(file, port, first) {
    this.closed = false;
    this.channel = open({file, patch: null}, {port, first, close: () => { this.closed = true; }});
    this.channel.onmessage = message => {
      if (message instanceof ArrayBuffer) {
        if (new Uint8Array(message)[0] === 2) return void this.sounds++;
        this.pictures.push([new DataView(message).getUint32(8, true), performance.now(),
          new Uint32Array(message, 12).reduce((sum, one) => Math.imul(sum ^ one, 16777619), 7)]);
      } else if (message.type === "sum") {
        this.sums.set(`${message.turn} ${message.frame}`, message.sum);
        this.all = message.all;
      }
      else if (message.type === "note") this.notes.push(message.text);
      else {
        this[message.type] = message;
        if (message.type === "status") this.delays.add(message.delay);
      }
    };
  }
  send(type, values) { this.channel.send({type, ...values}); }
  get frame() { return this.pictures.at(-1)?.[0] ?? 0; }
};
/* Two sides, who press at random until `play` is over. */
window.Two = class {
  constructor(file, there = {}, back = there, other = file) {
    const [one, two] = [new MessageChannel(), new MessageChannel()];
    this.a = new Side(file, one.port1, true);
    this.b = new Side(other, two.port1, false);
    this.ways = [new Way(one.port2, two.port2, {...there, seed: 3}),
      new Way(two.port2, one.port2, {...back, seed: 4})];
  }
  async started() {
    await until(() => this.a.error || this.b.error || this.a.ready && this.b.ready, 40);
    if (this.a.error || this.b.error) throw new Error((this.a.error ?? this.b.error).text);
    return this;
  }
  press(seed) {
    const names = ["a", "b", "x", "y", "up", "down", "left", "right", "start", "l", "r"];
    const hands = [this.a, this.b].map((side, n) => {
      const roll = dice(seed + n);
      return setInterval(() => side.send("keys", {held: names.filter(name =>
        roll() < (name === "start" ? 0.05 : 0.25))}), 90 + 20 * n);
    });
    return () => hands.forEach(clearInterval);
  }
  /* Until both have come so far. Returns how it went. */
  async play(frames, seconds = 45) {
    const rest = this.press(11), {a, b} = this, begun = performance.now(), from = a.frame;
    await until(() => a.error || b.error || Math.min(a.frame, b.frame) >= from + frames, seconds);
    rest();
    const took = (performance.now() - begun) / 1000;
    return {...this.compare(), took, speed: (a.frame - from) / took / a.ready.fps,
      errors: [a.error?.text, b.error?.text], notes: [...a.notes, ...b.notes],
      delays: [a.status.delay, b.status.delay]};
  }
  compare() {
    const {a, b} = this, both = [...a.sums.keys()].filter(key => b.sums.has(key));
    const seen = new Map(a.pictures.map(([frame, , sum]) => [frame, sum]));
    const alike = b.pictures.filter(([frame]) => seen.has(frame));
    const gaps = side => {
      const times = side.pictures.map(([, at]) => at).slice(120);
      const all = times.slice(1).map((at, i) => at - times[i]).sort((x, y) => x - y);
      return [0.5, 0.95, 0.99, 1].map(part => Math.round(all[Math.min(all.length - 1,
        Math.floor(part * all.length))]));
    };
    return {sums: both.length, looks: new Set(seen.values()).size,
      different: both.filter(key => a.sums.get(key) !== b.sums.get(key)).length,
      pictures: alike.length, unlike: alike.filter(([frame, , sum]) => seen.get(frame) !== sum).length,
      gaps: [gaps(a), gaps(b)], bytes: this.ways.map(({bytes}) => bytes)};
  }
  async close() { await Promise.all([this.a.channel.close(), this.b.channel.close()]); }
};
return true;
