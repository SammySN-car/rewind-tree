/* One game that two people play over the internet, each on a device of their own.

   Both devices run the same emulator, and only the buttons travel. A frame is played when the
   buttons of both are there for it, so both machines do exactly the same. What somebody presses
   counts a few frames later, on both sides: that is the time in which it travels. Each side
   measures how early the other's buttons come and says so, and then the other waits a little
   longer, or not so long.

   It always begins with a machine that was just switched on, without a save. So neither the
   game, nor a save, nor a state of the machine is ever sent, and nothing is stored: the places
   and saves of both players stay as they are.

   Every two seconds both compare a checksum of the whole machine, and keep a copy of it. The
   copies serve for going back in time together, and for getting in step again, should the two
   ever differ. Some emulators know more than their states tell. So whoever goes back takes a
   new machine for it, and both are alike again whatever was before.

   The first player decides when both go back, so there is only one opinion about it. */

import {BUTTONS, PLAYER} from "./core.js";
import {ask, back, bye, check, hello, MOST, pause, press, read, start, VERSION, WHY} from "./wire.js";

const PICTURE = 1, SOUND = 2;
const EVERY = 120;                 // frames between two copies of the machine
const COPIES = [4, 12], ROOM = 40 << 20;   // how many of them, and bytes for all
const AGO = 3;                     // seconds that going back takes at least
const DELAY = 3, DELAYS = [1, 15]; // frames until a button counts: at first, and the limits
const RING = 256;                  // frames of buttons that are remembered
const AGAIN = 25, SIGN = 500;      // milliseconds between two messages while waiting, or resting
const LONG = 1000, SELDOM = 250;   // from this wait on they are fewer: nobody may be listening
const BEHIND = 3;                  // frames that are made up for after a wait
const LATE = 400, WEAK = 2000;     // milliseconds until a wait is told, and silence is
const SILENT = 25_000;             // milliseconds of silence that end the game
const OFTEN = 1000;                // milliseconds between two times of going back
const BACKS = 6, WHILE = 5000;     // more of them in this time are no honest ones
const SHORT = 0.01;                // milliseconds: the shortest rest with a clock
const ENOUGH = 30;                 // messages that are taken between two frames
const WRONG = 20;                  // messages that are none, until that is enough
const REPAIRS = 3, MINUTE = 60_000;

const bitsOf = names => Array.isArray(names)
  ? BUTTONS.reduce((sum, name, bit) => sum | names.includes(name) << bit, 0) : 0;
const alike = (one, two) => one.every((byte, i) => byte === two[i]);
function sumOf(state) {
  const words = new Uint32Array(state.buffer, 0, Math.ceil(state.length / 4));   // zeros follow
  let sum = 7;
  for (let i = 0; i < words.length; i++) sum = Math.imul(sum ^ words[i], 16777619);
  return sum >>> 0;
}
/* The buttons of one player, by frame. `next` is the first one that is not known yet. */
class Row {
  constructor(next) { Object.assign(this, {next, bits: new Uint16Array(RING)}); }
  add(bits) { this.bits[this.next++ % RING] = bits; }
  at(frame) { return this.bits[frame % RING]; }
}

export class Together {
  /* `port` leads to the other player: it gets {sure, data}, and gives that or the word "gone".
     `first` tells which player this is, `sum` is the checksum of the emulator, and `renew` gets
     the newest files of this page and says whether it could. */
  constructor({game, core, send, port, first, sum, renew}) {
    Object.assign(this, {game, core, send, port, first, sum, renew, last: null, over: false, begun: false, wake: null,
      quick: new MessageChannel(), unseen: 0, held: 0, tapped: 0, paused: false, resting: false,
      soundOn: true, met: false, turn: 0, copies: [], early: new Map(), wrong: 0, repairs: [], backs: [], agreed: true,
      delay: DELAY, calm: 4000, heardAt: performance.now(), wentAt: -Infinity, heard: 0,
      told: null, toldAt: 0});
    port.onmessage = ({data}) => {
      this.heard++;
      if (this.over) return;
      if (data === "gone") this.#end("The connection to your friend was lost.");
      else this.#take(data);
      this.wake?.();
    };
  }
  get step() { return 1000 / this.core.fps; }

  /* ---- the loop ---- */

  /* Until something is to do. Every message ends it, too. */
  #sleep(time) {
    if (this.over) return null;
    return new Promise(done => {
      let timer = 0;
      const end = () => {
        clearTimeout(timer);
        if (this.wake === end) this.wake = null;
        done();
      };
      this.wake = end;
      if (time > 0) timer = setTimeout(end, time);
      else {
        this.quick.port1.onmessage = end;
        this.quick.port2.postMessage(0);
      }
    });
  }

  async run() {
    this.#say(hello({game: this.#bytes(this.game.id), core: this.sum}));
    this.send({type: "progress", part: null,
      text: "You are connected. Waiting until your friend has the game, too."});
    while (!this.over && !this.begun) await this.#sleep(1000);
    while (!this.over) {
      const at = performance.now();
      this.#look(at);
      if (this.over) return;
      if (this.paused) {
        if (at >= this.nextWord) this.#press(at, SIGN);
        await this.#sleep(SIGN / 2);
        this.deadline = performance.now();
        continue;
      }
      const left = this.deadline - at;
      if (left > 0) {
        await this.#sleep(left);
        continue;
      }
      if (left < -BEHIND * this.step) this.deadline = at - BEHIND * this.step;
      if (this.said !== this.frame) this.#choose(at);
      if (this.frame >= this.theirs.next) {
        this.since ??= at;
        if (at >= this.nextWord) this.#press(at, at - this.since < LONG ? AGAIN : SELDOM);
        await this.#sleep(AGAIN / 2);
        continue;
      }
      this.#tick(at);
      await this.#listen();
    }
  }
  /* A browser may hand over only one message at each rest, and none if the rest is too short.
     On a slow device more of them come than there are frames. So all that wait are taken before
     the next one, and at least one rest is a real one. */
  async #listen() {
    const count = () => this.heard - this.unseen;   // of the page, too
    await this.#sleep(SHORT);
    for (let left = ENOUGH, before = NaN; left && before !== count() && !this.over; left--) {
      before = count();
      await this.#sleep(0);
    }
  }
  #bytes(text) { return Uint8Array.from(text.match(/../g), pair => parseInt(pair, 16)); }

  /* Both do this with the same numbers, after the first one has said so. */
  #begin(clock) {
    this.clock = clock;
    this.core.abroad = true;   // or the two would not be in the same time zone
    this.core.plug(2);
    this.core.start(null, clock);
    this.begun = true;
    this.#from(0);
    const {width, height, fps, buttons, main} = this.core, {title, system} = this.game;
    this.send({type: "ready", online: this.first ? 1 : 2, title, system, width, height, fps, buttons,
      main,
      plain: false, ai: false, resumed: false, players: 1, partner: null,
      id: this.game.slug ?? this.game.id});
    this.send({type: "moments", list: []});
  }
  /* The game goes on from this frame, and nobody has pressed anything for it. */
  #from(frame) {
    const at = performance.now();
    Object.assign(this, {frame, mine: new Row(frame), theirs: new Row(frame), known: frame,
      since: null, said: -1, deadline: at, nextWord: at, lead: 0, theirLead: 0, low: Infinity,
      lowBefore: Infinity, nextLow: at + 1000, room: 0, nextDelay: at + 1500, calmSince: at});
    this.early.clear();
  }

  /* What is held now counts for the first frame that the other side knows nothing of yet. It is
     sent before this side waits for the other. */
  #choose(at) {
    const {frame, mine, delay} = this;
    while (mine.next <= frame + delay) {
      mine.add(this.held | this.tapped);
      this.tapped = 0;
    }
    this.said = frame;
    this.#press(at, AGAIN);
  }
  #tick(at) {
    const {core, frame, mine, theirs} = this;
    this.#measure(at);
    const pair = [mine.at(frame), theirs.at(frame)], [one, two] = this.first ? pair : pair.reverse();
    core.run({held: one | two << PLAYER, touch: -1, clock: this.clock + Math.floor(frame / core.fps)});
    this.frame++;
    // Who is ahead goes a little slower, so both are at the same frame at the same time.
    const ahead = this.#ahead();
    this.deadline += this.step * (1 + (ahead > 0.3 ? Math.min(0.04, 0.02 * ahead) : 0));
    this.#show();
    if (this.soundOn) this.#sound();
    if (this.frame % EVERY === 0) this.#keep();
  }

  /* ---- in time ---- */

  /* How far this side is ahead: the way takes as long there as back, so it falls out. */
  #ahead() { return (this.lead - this.theirLead) / 2; }
  /* How early the buttons of the other one came, if both were at the same frame. If one of them
     has a slow device, they are not, and then it is no matter of the way. */
  #measure(at) {
    const waited = this.since === null ? 0 : at - this.since, ahead = this.#ahead();
    this.since = null;
    const early = waited > this.step / 4 ? -Math.ceil(waited / this.step)
      : this.theirs.next - 1 - this.frame;
    if (Math.abs(ahead) > 1) this.low = this.lowBefore = Infinity;
    else if (waited < LATE) this.low = Math.min(this.low, Math.floor(early + ahead + 0.25));
    if (at < this.nextLow) return;
    [this.lowBefore, this.low, this.nextLow] = [this.low, Infinity, at + 1000];
  }
  /* What is pressed here counts later if it came too late there, and sooner if it has come too
     early for a while. */
  #adapt(at) {
    if (this.room < 2) this.calmSince = at;
    if (at < this.nextDelay) return;
    const [least, most] = DELAYS, {delay} = this;
    if (this.room < 0) {
      this.delay = Math.min(most, delay + Math.min(4, -this.room));
      this.calm = Math.min(60_000, 2 * this.calm);
    } else if (at - this.calmSince > this.calm) this.delay = Math.max(least, delay - 1);
    if (this.delay === delay) return;
    [this.nextDelay, this.calmSince] = [at + 2500, at];
  }

  /* ---- what comes from the other side ---- */

  #say(data, sure = true) { this.port.postMessage({sure, data}, [data]); }
  /* All buttons that the other side does not have for sure, so a lost message harms nobody. */
  #press(at, wait) {
    this.nextWord = at + wait;
    const {turn, known, mine, theirs, frame, lead} = this, held = [];
    for (let i = known; i < mine.next && held.length < MOST; i++) held.push(mine.at(i));
    const room = Math.min(this.low, this.lowBefore);
    this.#say(press({turn, first: known, need: theirs.next, now: frame, lead,
      room: room === Infinity ? 1 : room, held}), false);
  }

  #take({sure, data}) {
    const message = read(data, sure);
    if (!message) return this.#refuse();
    this.heardAt = performance.now();
    const {type} = message;
    if (type === "bye") return this.#end("Your friend has left the game.");
    if (type === "hello") return this.#meet(message);
    // Buttons may overtake the first message, which is sent again if it got lost.
    if (!this.met) return type === "press" ? undefined : this.#refuse();
    // Only the first player decides, and only the second one asks.
    if (type === "start" && !this.first && !this.begun) return this.#begin(message.clock);
    if (!this.begun) return;
    if (type === "press") this.#hearButtons(message);
    else if (type === "pause") this.resting = message.on;
    else if (type === "check" && this.first) this.#compare(message);
    else if (type === "ask" && this.first) this.#goBack(message.why);
    else if (type === "back" && !this.first) this.#follow(message);
    else this.#refuse();
  }
  #refuse() { if (++this.wrong > WRONG) this.#end(NONSENSE); }
  #meet({version, game, core}) {
    if (this.met) return this.#refuse();
    if (version !== VERSION || !alike(core, this.sum)) return this.#old();
    if (!alike(game, this.#bytes(this.game.id)))
      return this.#end("The two of you have different files of this game. Both need exactly the "
        + "same one.");
    this.met = true;
    if (!this.first) return;
    const clock = Math.floor(Date.now() / 1000);
    this.#say(start(clock));
    this.#begin(clock);
  }
  #hearButtons({turn, first, need, now, lead, room, held}) {
    if (turn !== this.turn) return;   // from before both went back
    this.agreed = true;
    const {mine, theirs} = this, end = first + held.length;
    // Nobody gets further ahead than the buttons of the other one allow.
    if (need > mine.next || first > theirs.next || end > mine.next + MOST || now > mine.next)
      return this.#refuse();
    this.known = Math.max(this.known, need);
    for (let i = theirs.next; i < end; i++) theirs.add(held[i - first]);
    const at = performance.now(), here = this.frame - Math.max(0, this.deadline - at) / this.step;
    this.lead += (Math.max(-16, Math.min(16, here - now)) - this.lead) / 24;
    this.theirLead = lead;
    this.room = room;
    this.#adapt(at);
  }

  /* ---- the same on both sides, and back in time ---- */

  #keep() {
    const {frame, turn} = this, state = this.core.state(this.spare), sum = sumOf(state);
    this.spare = null;
    const most = Math.max(COPIES[0], Math.min(COPIES[1], Math.floor(ROOM / state.length)));
    this.copies.push({frame, state, sum, agreed: false});
    if (this.copies.length > most) this.spare = this.copies.shift().state.buffer;
    if (!this.first) return this.#say(check({turn, frame, sum}));
    const theirs = this.early.get(frame);
    this.early.delete(frame);
    if (theirs !== undefined) this.#compare({turn, frame, sum: theirs});
  }
  #compare({turn, frame, sum}) {
    if (turn !== this.turn) return;
    if (frame > this.frame) {
      if (frame % EVERY || this.early.size > 8) this.#refuse();
      else this.early.set(frame, sum);
      return;
    }
    const copy = this.copies.find(copy => copy.frame === frame);
    if (!copy) return;
    if (copy.sum === sum) return void (copy.agreed = true);
    const at = performance.now();
    this.repairs = this.repairs.filter(time => at - time < MINUTE);
    if (this.repairs.push(at) > REPAIRS)
      return this.#end("The game does not run in the same way on your two devices, so you cannot "
        + "play it together like this.");
    console.warn(`The two machines differ at frame ${frame}.`);
    this.#order(this.copies.findLast(({agreed}) => agreed)?.frame ?? 0, WHY.repair);
  }
  /* Somebody has asked for it, on this side or the other. */
  #goBack(why) {
    const at = performance.now();
    // Not before the other side has done it the last time, or they would pile up on a bad way.
    if (at - this.wentAt < OFTEN || !this.agreed) return;
    this.wentAt = at;
    // The oldest copy may already be gone on the other side.
    const kept = this.copies.length < COPIES[0] ? this.copies : this.copies.slice(1);
    const copy = why === WHY.restart ? null : kept.findLast(({frame, agreed}) =>
      agreed && frame <= this.frame - AGO * this.core.fps);
    this.#order(copy?.frame ?? 0, why);
  }
  #order(frame, why) {
    this.#say(back({turn: this.turn + 1 & 255, frame, why}));
    this.#go({turn: this.turn + 1 & 255, frame, why});
  }
  #follow(message) {
    const {turn, frame} = message, at = performance.now();
    this.backs = this.backs.filter(time => at - time < WHILE);
    if (this.backs.push(at) > BACKS || turn !== (this.turn + 1 & 255)
      || frame && !this.copies.some(copy => copy.frame === frame)) return this.#end(NONSENSE);
    this.#go(message);
  }
  #go({turn, frame, why}) {
    const ago = Math.round((this.frame - frame) / this.core.fps);
    this.copies = this.copies.filter(copy => copy.frame <= frame);
    const copy = this.copies.at(-1);
    if (copy) copy.agreed = true;
    this.core = this.core.again(this.clock, copy?.state);
    this.turn = turn;
    this.agreed = false;
    this.#from(frame);
    this.send({type: "note", text: why === WHY.repair ? "The two games were no longer the same, so "
      + "both went back to where they were." : !frame ? "The game starts again for both of you."
      : `Both of you are ${ago} seconds back.`});
  }

  /* ---- what the page gets and asks for ---- */

  #end(text) {
    if (this.over) return;
    this.#say(bye());
    this.over = true;
    this.send({type: "error", text});
  }
  /* After an update of the site a browser may use its old files for ten minutes more, also if
     the page is loaded again. */
  #old() {
    this.#say(bye());
    this.over = true;
    this.send({type: "progress", part: null, text: "Getting the newest version of this page"});
    this.last = this.renew().then(done => this.send({type: "error", text: "Your two pages were not "
      + "of the same version. " + (done ? "This one has got the newest now. Both reload the page, "
        + "then invite again." : "Both reload the page in ten minutes, then invite again.")}));
  }
  /* What the page shows meanwhile, and whether there is still somebody. */
  #look(at) {
    const silent = at - this.heardAt;
    // Whoever has paused may have put the phone away. The connection itself tells its end.
    if (silent > SILENT && !this.resting)
      return this.#end("Nothing came from your friend any more.");
    const waiting = this.resting ? "paused" : silent > WEAK ? "weak"
      : !this.paused && this.since !== null && at - this.since > LATE ? "slow" : null;
    const {paused, soundOn: sound, frame} = this, delay = Math.round(this.delay * this.step);
    const message = {paused, sound, waiting, delay};
    const same = this.told && Object.keys(message).every(key => message[key] === this.told[key]);
    if (same && at - this.toldAt < 1000) return;
    [this.told, this.toldAt] = [message, at];
    this.send({type: "status", ...message, frame, oldest: frame, newest: frame, rewinding: false,
      speed: 1, ai: false, second: "online"});
  }
  #show() {
    if (this.unseen > 3) return;
    this.unseen++;
    const pixels = this.core.picture(), data = new ArrayBuffer(12 + pixels.byteLength);
    const view = new DataView(data);
    view.setUint8(0, PICTURE);
    view.setUint16(2, this.core.width, true);
    view.setUint16(4, this.core.height, true);
    view.setUint32(8, this.frame, true);
    new Uint32Array(data, 12).set(pixels);
    this.send(data, [data]);
  }
  #sound() {
    const samples = this.core.sound();
    if (!samples.length) return;
    const data = new ArrayBuffer(8 + samples.byteLength), view = new DataView(data);
    view.setUint8(0, SOUND);
    view.setUint32(4, this.core.rate, true);
    new Int16Array(data, 8).set(samples);
    this.send(data, [data]);
  }

  hear({type, ...message}) {
    const on = message.on === true;
    if (type === "keys") {
      this.held = bitsOf(message.held);
      this.tapped |= this.held;
    } else if (type === "sound") this.soundOn = on;
    else if (type === "pause" && this.begun && on !== this.paused) {
      this.paused = on;
      this.since = null;
      this.#say(pause(on));
    } else if (type === "together" || type === "restart") {
      const why = type === "restart" ? WHY.restart : WHY.asked;
      if (this.begun) this.first ? this.#goBack(why) : this.#say(ask(why));
    }
    this.wake?.();
  }
  leave() {
    if (this.over) return;
    this.#say(bye());
    this.over = true;
    this.wake?.();
  }
}
const NONSENSE = "Something came from your friend's side that does not belong to this game, so the "
  + "connection was ended.";
