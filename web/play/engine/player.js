/* One running game: it plays, goes back in time, and is saved.

   `frame` is where the machine is, `newest` the end of the history. They differ after a
   rewind or a jump on the timeline, until the game goes on from there.

   Rewinding goes to an older state, plays its frames again with the recorded keys, and
   shows them last one first. The last seconds are kept ready, so that it begins at once.

   What the game saves is written on its own, and waits for nothing else: not for packing,
   and not for the worker of the history, which may be gone. What it has only half saved is
   not stored, see `saves.js`. */

import {BUTTONS, PLAYER} from "./core.js";
import {partnerOf, Partner} from "./partner.js";
import {Pilot} from "./pilot.js";
import {same, sameButClock, sameInBoth, sameToTheEnd, SaveMemory} from "./saves.js";
import {addMoment, deleteMoment, momentsOf, read, update, write} from "./store.js";
import {SYSTEMS} from "./systems.js";
import {reason} from "./words.js";

const PICTURE = 1, SOUND = 2;
const AHEAD = 10;            // seconds that must be left behind before a moment is made of them
const AUTOMATIC = 20;        // such moments at most
const SLOW = 4000;           // milliseconds until somebody is told that a save is not stored yet
const LONG = 2000;           // milliseconds that the machine may run ahead unseen
const LARGE = 2 << 20;       // bytes of a state that takes a while to be written
const BEFORE = "The point you came from", LEFT = "The place you left";   // what may be no moment
const NO_HISTORY = 5000;     // milliseconds before a new history is tried again
const THUMB_EVERY = 5, THUMB_WIDTH = 120;
const FASTER = [[0, 1], [2, 2], [4, 4], [7, 8]];   // of rewinding: seconds held, frames at once
/* `spacing` is the number of frames between two states, `recent` the seconds that are kept
   ready, `keep` the seconds between two copies of the place where the game is, `hurry` the
   milliseconds between two of them while the game saves, and `quiet` those after which a save
   is complete. The state of a DS has 6 MB, that of a
   PlayStation 4, and that of Jump 'n Bump, which is its whole memory, 3.3. Those of the
   engine of Doom have one at most, and 60 frames take it 50 milliseconds.
   Rewinding it faster would need a processor that hardly anybody has. */
const HOW = {
  GB: {spacing: 15, recent: 2, keep: 2, hurry: 100, quiet: 500, speeds: FASTER},
  GBA: {spacing: 15, recent: 2, keep: 2, hurry: 100, quiet: 1500, speeds: FASTER},
  DS: {spacing: 30, recent: 1, keep: 10, hurry: 2000, quiet: 1500,
    speeds: [[0, 1]]},
  PSX: {spacing: 30, recent: 1, keep: 10, hurry: 2000, quiet: 1500, speeds: [[0, 1], [2, 2]]},
  JNB: {spacing: 15, recent: 2, keep: 5, hurry: 2000, quiet: 1500, speeds: FASTER},
};

const FIRST = (1 << PLAYER) - 1;   // the bits of the first player
const EMPTY = 30;            // frames in which a machine that was switched on fills its memory
const HOLD = 5;              // frames that a button is held to get through a menu
const WHO = ["nobody", "friend", "ai", "both"];

const whole = value => Number.isFinite(value) ? Math.trunc(value) : null;
const bitsOf = names => Array.isArray(names)
  ? BUTTONS.reduce((sum, name, bit) => sum | names.includes(name) << bit, 0) : 0;
const seconds = () => Math.floor(Date.now() / 1000);
const isPlain = pixels => pixels.every(dot => dot === pixels[0]);
const turnedRound = sound => {   // left and right stay
  const pairs = new Int32Array(sound.buffer, 0, sound.length >> 1).slice().reverse();
  return new Int16Array(pairs.buffer);
};

export class Player {
  /* `send(message, moved)` tells the page something, `helper(what, values, moved)` asks the
     worker of `history.js`, and `limits` has the minutes and bytes of the history. `unsaved`
     is what the game has saved the last time, if it could not be stored. */
  constructor({game, core, send, helper, limits, unsaved = null}) {
    Object.assign(this, {game, core, send, helper, limits, unsaved, how: HOW[game.system] ?? HOW.GBA,
      inbox: [], wake: null, over: false, held: 0, touch: -1, paused: false, rewinding: false,
      speed: 1, soundOn: true, rows: [], firstRow: 0, frame: 0, ran: 0, newest: 0, oldest: 0,
      lastState: 0, bytes: 0, free: [], recent: [], thumbs: [], moments: new Map(), played: 0,
      nextLook: 0, nextKeep: 0, nextHurry: 0, hurrying: false, hurried: null, keeping: false, kept: -1, keeps: 0, savedAt: -1, told: null,
      toldAt: 0, unseen: 0, warned: false, complainedAt: -Infinity, deadline: 0, looking: false,
      saving: Promise.resolve(), last: Promise.resolve(), handedOut: unsaved, alarmed: false,
      lost: false, nextHistory: 0, lostAt: -Infinity, pilot: null, mind: null, goal: null,
      left: null, thumbed: "", lastMoment: 0, beforeAI: null,
      second: "nobody", partners: [], invited: 0, waits: null, script: null, born: null, begun: 0});
    this.back = new Rewind(this);
    // Nobody hears a tick of 1 ms, and a timer often comes later than asked.
    this.quick = new MessageChannel();
  }
  get fps() { return this.core.fps; }
  /* The game's own time. It stands still during a pause, and never goes back. */
  get time() { return 1000 * this.ran / this.fps; }

  /* ---- beginning and end ---- */

  async begin() {
    const {id, system: which} = this.game, alike = ["GB", "GBA", "DS"].includes(which)
      ? sameButClock : SYSTEMS[which].core === "genesis" ? sameToTheEnd
        : which === "NGP" ? same : sameInBoth;
    this.saves = await SaveMemory.open(id, this.how.quiet, this.unsaved, alike);
    this.core.start(this.saves.data, seconds());
    this.hasMemory = this.core.battery().length > 0;
    this.#beginHistory();
    for (const {n, ...moment} of await momentsOf(this.game.id)) this.moments.set(n, moment);
    const resumed = await this.#resume();
    this.firstRow = this.newest = this.lastState = this.oldest = this.frame;
    if (!resumed) this.born = this.frame;
    this.pixels = this.newestPixels = this.#peek();
    const memory = this.core.battery();
    // Places from before have a save of a Neo Geo Pocket game that was never stored on its own.
    const only = resumed && which === "NGP" && !this.saves.data && memory.length > 0;
    if (resumed?.busy || only) this.saves.goesOn(memory, this.time);
    else {
      this.saves.wentBack(memory);
      if (resumed) this.#compareSaves(memory);
    }
    this.#remember(true);
    const {width, height, fps, buttons} = this.core, {title, system} = this.game;
    this.send({type: "ready", title, system, width, height, fps, buttons,
      plain: system === "SV" || system === "GB" && !(this.core.rom?.[0x143] & 0x80),
      ai: !!this.core.rom, resumed: !!resumed,
      // Whether there is a second controller, and somebody who has learned this game.
      players: Math.min(SYSTEMS[system].players ?? 1, this.game.players ?? 2), partner: this.game.partner ?? null,
      id: this.game.slug ?? this.game.id});
    this.#show(this.pixels);
    this.#tellMoments();
    this.#thumb();
    this.#writeAbout().catch(error => console.warn(error));   // it comes again with the place
    for (const [n, {raw}] of this.moments) if (raw) this.#packMoment(n);
  }
  /* Returns the place where the game was left, if it goes on there. */
  async #resume() {
    const {id} = this.game, place = await read("places", id);
    if (!place) return null;
    // The page was gone before the save was stored, but the machine still holds it.
    const ahead = place.save > this.saves.number;
    if (this.unsaved || place.save < this.saves.number) {
      // The save is newer: it was imported, or the browser broke down in between.
      const kept = await this.#keepPlace(place);
      this.frame = place.frame + 1;
      this.say("The save is newer than the place where you stopped, so the game starts from it."
        + (kept ? " That place is kept as a moment." : ""));
      return null;
    }
    try {
      this.core.load(place.raw ? place.data : await this.helper("unpack", {data: place.data}));
    } catch (error) {
      console.warn(error);
      // The next place takes its room, and perhaps a later version can open it.
      const kept = await this.#keepPlace(place);
      this.say("The place where you stopped cannot be opened: it is damaged, or it belongs to "
        + "another version of the emulator. The game starts from its save."
        + (kept ? " That place is kept as a moment." : ""));
      return null;
    }
    this.frame = place.frame;
    return {busy: place.busy || ahead};
  }
  /* A place that the game does not go on from, as a moment. Returns whether that worked. */
  async #keepPlace({frame, when, data, raw = false}) {
    const {id} = this.game, n = this.#number();
    try {
      const about = await read("games", id);
      await this.#keepMoment(n, {frame, when, picture: about?.cover ?? "", auto: true, raw}, data);
      return true;
    } catch (error) {
      console.warn(error);
      return false;
    }
  }

  /* Saves everything. */
  async finish() {
    this.over = true;
    await this.#stopRewinding();
    if (this.frame < this.newest) await this.#dropLater();
    await this.#saveNow();
    await this.last;
  }
  /* There may be hardly any time left, so the place is not packed. */
  async #saveNow() {
    if (this.pilot) return;   // the visitor's own place is stored already
    const {frame, pixels, saves, time} = this;
    if (this.savedAt === frame && !saves.due) return;
    const memory = this.core.battery(), state = this.#state(), data = state.slice();
    this.free.push(state.buffer);
    const place = {frame, when: new Date().toISOString(), data, raw: true};
    const chip = this.core.chip();
    const look = more => this.#save(() => saves.look(memory, time, {chip, ...more}));
    this.keeps++;   // one that is still being packed is too late
    [this.kept, this.nextKeep] = [frame, performance.now() + 1000 * this.how.keep];
    // Whether a save is complete takes long to find out for a DS game. So there the machine is
    // written first, which can go on saving.
    const large = data.length > LARGE;
    const sure = !large && saves.mayBeBusy(memory) && this.#hasSaved();
    if (await look({place, sure})) this.savedAt = frame;
    if (large && saves.busy && this.#hasSaved()) await look({place, sure: true});
    const cover = this.#cover(pixels);
    this.#tryTo(async () => this.#writeAbout(await cover));
  }
  /* Whether the game has finished writing: then nothing changes if it runs on a little. The
     machine is put back after that. */
  #hasSaved() {
    const {core} = this, before = core.battery(), chip = core.chip(), state = this.#state();
    const clock = seconds(), begun = performance.now();
    const frames = Math.ceil(this.how.quiet / 1000 * this.fps);
    let quiet = true;
    for (let frame = 1; quiet && frame <= frames; frame++) {
      core.run({held: 0, touch: -1, clock}, false);
      quiet = core.chip() === chip;
      if (quiet && (frame % 10 === 0 || frame === frames))
        quiet = same(core.battery(), before) && performance.now() - begun < LONG;
    }
    core.load(state);
    this.free.push(state.buffer);
    return quiet;
  }

  /* ---- the loop ---- */

  hear(message) {
    this.inbox.push(message);
    this.wake?.();
  }
  /* Until something is to do. Messages come in only while this waits. */
  #sleep(time) {
    // What came during the work before this has woken nobody.
    if (this.over || this.inbox.length) return null;
    return new Promise(done => {
      let timer = 0;
      const end = () => {
        clearTimeout(timer);
        // This may come late, when a message has ended this sleep and the next has begun.
        if (this.wake === end) this.wake = null;
        done();
      };
      this.wake = end;
      if (time === null) return;
      if (time > 0) timer = setTimeout(end, time);
      else {
        this.quick.port1.onmessage = end;
        this.quick.port2.postMessage(0);
      }
    });
  }

  async run() {
    this.deadline = performance.now();
    while (!this.over) {
      await this.#readInbox();
      if (this.over) return;
      if (this.lost && performance.now() >= this.nextHistory) await this.#newHistory();
      if (this.paused && !this.rewinding) {
        this.#status();
        await this.#sleep(this.told?.waiting ? 200 : null);
        this.deadline = performance.now();
        continue;
      }
      const left = this.deadline - performance.now();
      if (left > 0) {
        await this.#sleep(left);
        continue;
      }
      if (left < -100) this.deadline -= left;   // too far behind to catch up
      this.deadline += 1000 / this.fps;
      if (this.rewinding) {
        await this.back.tick();
        if (this.goal !== null && (this.back.shown <= this.goal || this.back.idle)) {
          this.goal = null;
          await this.#stopRewinding();
        }
      }
      else await this.#tick();
      this.#status();
      await this.#sleep(0);
    }
  }

  async #tick() {
    if (this.frame < this.newest) await this.#dropLater();
    const {held, touch, speed, core} = this, clock = seconds();
    let mistake = 0;
    for (let left = speed; left > 0 && !mistake; left--) {
      const row = {held: this.pilot ? this.#ask(clock) : this.#together(held), touch, clock};
      core.run(row, left === 1);
      this.rows.push(row);
      this.frame++;
      if (this.pilot && left === 1) mistake = this.pilot.see(core);
    }
    this.newest = this.frame;
    this.ran += speed;
    this.played += speed;
    this.pixels = this.newestPixels = core.picture();
    if (speed === 1) {
      const sound = core.sound();
      if (this.soundOn) this.#sound(sound);
      this.recent.push({frame: this.frame, pixels: this.pixels, sound});
      if (this.recent.length > this.how.recent * this.fps) this.recent.shift();
    }
    this.#show(this.pixels);
    if (this.frame - this.lastState >= this.how.spacing) this.#remember();
    const at = performance.now();
    // The memory of a DS game is large, so it is only looked at now and then.
    if (this.game.system !== "DS" || at >= this.nextLook) this.#hurry(at);
    if (at >= this.nextLook) {
      this.nextLook = at + 250;
      if (!this.looking) this.#lookAtSave();
      if (core.off()) {
        this.paused = true;
        this.say("The game has switched itself off. Restart it, or go back in time.");
      }
    }
    if (at >= this.nextKeep) this.#keep();
    if (this.pilot) {
      if (mistake) await this.#takeBack(mistake);
      else do this.pilot.think(); while (performance.now() < this.deadline - 4);
    }
    if (!this.thumbs.length || this.frame - this.thumbs.at(-1) >= THUMB_EVERY * this.fps)
      this.#thumb();
  }

  /* ---- the second player ---- */

  /* `who` it is: nobody, a friend at this computer, or an AI that has learned this game at some
     `level`. With "both" it also plays for the first one, until somebody presses a button.
     Its buttons are kept with the player's own, so time runs backwards for all of them. */
  async #invite({who, level}) {
    if (!WHO.includes(who)) return;
    const turn = ++this.invited;
    let found = null;
    if (who === "ai" || who === "both")
      try {
        if (!this.game.partner) throw new Error("it has not learned this game");
        found = await partnerOf(this.game.slug, whole(level));
      } catch (error) {
        console.warn(error);
        return this.say(`The AI could not be loaded: ${reason(error, "it did not arrive")}.`);
      }
    if (turn !== this.invited) return;   // somebody has chosen again in the meantime
    this.held &= FIRST;
    const sides = {ai: [1], both: [0, 1]}[who] ?? [];
    this.partners = sides.map(side => new Partner({...found, side,
      bit: name => BUTTONS.indexOf(name) + side * PLAYER}));
    this.second = found ? `${who} ${whole(level)}` : who;
    this.waits = null;
    this.#prepareScript();
    this.core.plug(who === "nobody" ? 1 : 2);
    this.mind?.plug(this.core.plugged);
  }
  /* An AI does not know the menus. So for two of them the file of the game says which buttons lead
     to the first round after switching on: [frame, button]. They may be loaded a little late. Who
     comes much later, or has pressed a button, goes through the menus as always. */
  #prepareScript() {
    const [first] = this.partners, watch = first?.about.watch, since = this.frame - this.born;
    const fresh = this.born !== null && watch && since < watch[0][0] + 5 * this.fps;
    this.script = this.partners.length > 1 && fresh ? watch : null;
    if (fresh) this.begun = Math.max(this.born, this.frame - watch[0][0]);
  }
  /* Or the file has rules for the first of two AIs, which hold at any time. */
  #findsItsWay() {
    return !!this.script || this.partners.length > 1
      && this.partners[0].about.menu.some(({side}) => side === 0);
  }
  #scripted() {
    const now = this.frame - this.begun;
    if (!this.script || now > this.script.at(-1)[0] + HOLD) this.script = null;
    const step = this.script?.find(([at]) => now >= at && now < at + HOLD);
    return step ? 1 << BUTTONS.indexOf(step[1]) : 0;
  }
  #together(held) {
    if (!this.partners.length) return held;
    // Just after switching on the memory is empty, which can look like anything.
    if (this.born !== null && this.frame - this.born < EMPTY) {
      this.waits = this.#findsItsWay() ? "soon" : true;
      return held;
    }
    const ram = this.core.ram(), two = this.partners.at(-1);
    let first = held;
    if (this.partners.length > 1) {
      const [one] = this.partners;
      first = one.next(ram) | this.#scripted() | (one.plays(ram) ? 0 : held);
    }
    const both = first | two.next(ram, first);
    this.waits = !two.plays(ram) && (this.#findsItsWay() ? "soon" : true);
    return both;
  }
  /* Somebody takes the first controller from the AI that has played with itself. In a menu they
     only help it. */
  #takeOver() {
    this.script = null;
    if (this.partners.length < 2 || !this.partners[0].plays(this.core.ram())) return;
    this.partners.shift();
    this.second = this.second.replace("both", "ai");
    this.say("You play now. The AI goes on as the second player.");
  }

  /* ---- the AI ---- */

  /* It plays from here on until somebody presses a button. What it does is never stored: who
     leaves meanwhile finds the game as it was before. */
  async #letItPlay(on) {
    if (on === !!this.pilot) return;
    await this.#stopRewinding();
    this.goal = null;
    if (!on) {
      this.pilot = null;
      const memory = this.core.battery();
      this.saves.wentBack(memory);
      this.nextKeep = 0;
      this.warned = !this.saves.holds(memory);
      return this.say("You play now, from here."
        + (this.moments.has(this.beforeAI) ? " Where you were before is under Moments." : "")
        + (this.warned ? " What the AI has saved in the game is not kept, until you save again." : ""));
    }
    this.mind ??= this.core.twin(seconds());
    if (!this.mind) return this.say("The AI cannot play this game.");
    await this.#leaveNewest();
    if (this.frame < this.newest) await this.#dropLater();
    await this.#saveNow();
    // Of what the AI does nothing is stored, so it would never be finished.
    if (this.saves.busy && !this.saves.endless)
      return this.say("The game is saving just now. Let the AI play when it has finished.");
    this.beforeAI = null;
    this.#saveMoment(true, LEFT).then(n => { this.beforeAI = n; });
    this.paused = false;
    this.pilot = new Pilot({names: Object.keys(this.core.buttons), bits: BUTTONS, fps: this.fps,
      seed: Date.now() | 0});
    this.say(this.game.partner ? "This AI looks for its own way. The one that has learned this game is "
      + "under Second player. Press any button to take over."
      : "The AI plays. It has never seen this game. Press any button to take over.");
  }
  #ask(clock) {
    const {pilot, mind} = this;
    if (!pilot.ready) {
      const state = this.#state();
      pilot.begin(mind, state.slice(), clock);
      this.free.push(state.buffer);
    }
    return pilot.next();
  }
  async #takeBack(seconds) {
    this.goal = Math.max(this.oldest, this.frame - Math.round(seconds * this.fps));
    if (this.goal < this.frame) await this.#startRewinding();
    else this.goal = null;
  }

  /* ---- pictures and sound ---- */

  #sound(samples) {
    if (!samples.length) return;
    const data = new ArrayBuffer(8 + samples.byteLength), view = new DataView(data);
    view.setUint8(0, SOUND);
    view.setUint32(4, this.core.rate, true);
    new Int16Array(data, 8).set(samples);
    this.send(data, [data]);
  }
  soundBack(samples) { if (this.soundOn) this.#sound(turnedRound(samples)); }
  #show(pixels, frame = this.frame) {
    // A page that is busy gets fewer pictures. A pause ends with one that is seen.
    if (this.unseen > 3 && !this.paused) return;
    this.unseen++;
    const {width, height} = this.core, data = new ArrayBuffer(12 + pixels.byteLength);
    const view = new DataView(data);
    view.setUint8(0, PICTURE);
    view.setUint8(1, this.rewinding ? 1 : 0);
    view.setUint16(2, width, true);
    view.setUint16(4, height, true);
    view.setUint32(8, frame, true);
    new Uint32Array(data, 12).set(pixels);
    this.send(data, [data]);
  }
  showBack(pixels, frame) { this.#show(pixels, frame); }
  /* A picture of the machine as it is, which stays the same. `first`: the first one with
     something on it, as a game shows nothing just after it was switched on. */
  #peek(first = false) {
    const {core} = this, state = this.#state(), clock = seconds(), begun = performance.now();
    let picture = null;
    do {
      core.run({held: 0, touch: -1, clock});
      picture = core.picture();
    } while (first && isPlain(picture) && !core.off()
      && performance.now() - begun < LONG);
    core.load(state);
    this.free.push(state.buffer);
    return picture;
  }
  #state() { return this.core.state(this.free.pop()); }

  /* ---- history ---- */

  /* What fails here is told by `lost`, and the loop then begins a new history. */
  #beginHistory() {
    const {minutes, bytes} = this.limits;
    this.helper("begin", {mostBytes: bytes, mostFrames: Math.round(60 * minutes * this.fps)})
      .catch(() => { this.lost = true; });
  }
  /* The history is gone. Everything it was needed for begins again from here. */
  async #newHistory() {
    const {back} = this, at = performance.now();
    this.nextHistory = at + NO_HISTORY;
    if (this.rewinding) {
      this.rewinding = false;
      await back.stop();
    }
    const {moved} = back;
    if (moved) {   // the machine is somewhere before the picture that is shown
      while (this.at < back.shown && this.rows[this.at - this.firstRow])
        this.replayFrame(this.at++, true);
      this.frame = this.at;
      back.moved = false;
      this.pixels = this.#peek();
    }
    const {frame} = this;
    Object.assign(this, {lost: false, newest: frame, oldest: frame, firstRow: frame, rows: [],
      recent: [], thumbs: [], bytes: 0, newestPixels: this.pixels});
    if (at - this.lostAt > 60_000)
      this.say("The way back was lost and begins again here. The game and its saves are not "
        + "touched.");
    this.lostAt = at;
    this.#beginHistory();
    this.#remember(true);
    if (moved) await this.#arrived();
    this.#show(this.pixels);
    this.#thumb();
  }
  /* How to play up to a frame again, or null if the history is gone. */
  async #reach(frame) {
    try {
      return await this.helper("reach", {frame});
    } catch (error) {
      console.warn(error);
      this.lost = true;
      return null;
    }
  }

  /* Add the machine as it is now. */
  #remember(jump = false) {
    if (this.lost) return void (this.lastState = this.frame);
    const state = this.#state(), {buffer, length} = state;
    this.lastState = this.frame;
    this.#changed(this.helper("add", {frame: this.frame, buffer, length, jump}, [buffer]));
  }
  /* The history has got longer or shorter. */
  async #changed(answer) {
    const {bytes, oldest, free} = await answer.catch(() => ({}));
    if (bytes === undefined) return void (this.lost = true);
    if (free && this.free.length < 3) this.free.push(free);
    [this.bytes, this.oldest] = [bytes, Math.max(oldest, this.oldest)];
    const drop = this.oldest - this.firstRow;
    if (drop > 3600) {   // not at every frame: this moves the whole list
      this.rows.splice(0, drop);
      this.firstRow += drop;
    }
    while (this.thumbs.length > 1 && this.thumbs[0] < this.oldest) this.thumbs.shift();
  }

  /* The game goes on from an older frame: forget what came after it. */
  async #dropLater() {
    if (await this.#keepNewest(this.frame, this.over)) this.say(`${BEFORE} is kept as a moment.`);
    this.left = null;
    if (this.lost) return this.#newHistory();
    this.#changed(this.helper("cut", {frame: this.frame}));
    this.rows.length = this.frame - this.firstRow;
    this.thumbs = this.thumbs.filter(frame => frame <= this.frame);
    this.newest = this.frame;
    this.#remember();
  }

  replay({state, frame}) {
    this.core.load(state);
    this.at = frame;
  }
  /* From one frame to the next, as it was played. */
  replayFrame(frame, draw) { this.core.run(this.rows[frame - this.firstRow], draw); }

  /* Put the machine at a frame of the history. */
  async #goTo(wanted) {
    const start = await this.#reach(wanted);
    if (!start) return this.#newHistory();
    this.back.moved = false;
    this.replay(start);
    for (let frame = start.frame; frame < start.last; frame++)
      this.replayFrame(frame, frame === start.last - 1);
    this.frame = start.last;
    this.pixels = start.frame < start.last ? this.core.picture() : this.#peek();
    await this.#arrived();
  }
  /* The machine is now somewhere else, and so is the memory of its cartridge. */
  async #arrived() {
    // The place that is stored may still go on with a save that no longer counts.
    Object.assign(this, {recent: [], savedAt: -1, hurried: null, nextKeep: 0});
    const memory = this.core.battery();
    await this.#save(() => this.saves.wentBack(memory));
    this.#compareSaves(memory);
    this.deadline = performance.now();
  }
  #compareSaves(memory) {
    if (this.pilot || this.saves.holds(memory)) this.warned = false;
    else if (!this.warned) {
      this.warned = true;
      this.say("You are now before your last save in the game. That save is still kept, until you "
        + "save in the game again.");
    }
  }
  /* Before going back: the newest point must be a state, too, and what the game has saved
     must be written. That point is also kept at hand, as there may be no time to ask for it. */
  async #leaveNewest() {
    if (this.frame !== this.newest) return;
    if (this.lastState !== this.frame) this.#remember();
    const state = this.#state();
    this.left = {frame: this.frame, state: state.slice(), kept: null};
    this.free.push(state.buffer);
    await this.#saveWhole();
  }

  async #startRewinding() {
    if (this.rewinding) return;
    await this.#leaveNewest();
    this.rewinding = true;
    this.back.start();
  }
  async #stopRewinding() {
    if (!this.rewinding) return;
    this.rewinding = false;
    const ready = await this.back.stop();
    if (this.back.shown !== this.frame || this.back.moved) {
      await this.#goTo(this.back.shown);
      if (this.rows.length) this.recent = ready;   // so that going back again begins at once, too
    }
    this.#show(this.pixels);
  }

  /* ---- saving ---- */

  /* The memory of the cartridge, one version after the other. A failure is told once, until it
     works again, and the page gets what was not written, so that the player can have it as a
     file. Returns whether nothing went wrong. */
  #save(work) {
    const failed = why => {
      const {due} = this.saves;
      if (!due) return;
      if (!this.alarmed)
        this.send({type: "note", stay: true, save: true, text: `Your save in the game is not `
          + `stored yet: ${why}. It is tried again and again. To be safe, export it as a file.`});
      if (this.handedOut !== due) this.send({type: "unsaved", data: due});
      [this.handedOut, this.alarmed] = [due, true];
    };
    return this.saving = this.saving.then(async () => {
      const timer = setTimeout(() => failed("this browser does not answer"), SLOW);
      try {
        await work();
        if (this.saves.due || !this.handedOut) return true;
        [this.handedOut, this.alarmed] = [null, false];
        this.send({type: "unsaved", data: null});
        this.say("Your save in the game is stored now.");
        return true;
      } catch (error) {
        console.warn(error);
        failed(reason(error, "the browser could not do it"));
        return false;
      } finally {
        clearTimeout(timer);
      }
    });
  }
  /* Everything else, one thing after the other. A failure is told but ends nothing. */
  #tryTo(work) {
    this.last = this.last.then(work).catch(error => {
      console.warn(error);
      if (performance.now() - this.complainedAt < 20_000) return;
      this.complainedAt = performance.now();
      this.say(`Something could not be saved: ${reason(error, "the browser could not do it")}. It `
        + "is tried again.");
    });
    return this.last;
  }
  async #lookAtSave(sure = false) {
    if (this.pilot) return;   // only people save
    const memory = this.core.battery(), chip = this.core.chip(), {time} = this;
    if (!memory.length) return;
    this.looking = true;
    await this.#save(async () => {
      if (!await this.saves.look(memory, time, {sure, chip})) return;
      this.nextKeep = 0;   // the place belongs to a save
      this.warned = false;
    });
    this.looking = false;
  }
  /* Before the machine becomes another one: a save that is complete is stored, although it
     has not been quiet for long. */
  async #saveWhole() {
    await this.#lookAtSave();
    if (this.saves.busy && this.#hasSaved()) await this.#lookAtSave(true);
  }
  /* Keep the place where the game is, for when the page is closed. */
  async #keep() {
    if (this.pilot || this.keeping || (this.kept === this.frame && this.nextKeep)) return;
    [this.keeping, this.kept] = [true, this.frame];
    this.nextKeep = performance.now() + 1000 * this.how.keep;
    const {frame, pixels} = this, state = this.#state(), turn = ++this.keeps;
    // It belongs to what was saved up to now, and not to what is saved while it is packed.
    const save = this.saving.then(() => ({save: this.saves.number, busy: this.saves.busy}));
    const packed = this.helper("pack", {data: state}, [state.buffer]);
    const cover = this.#cover(pixels);
    await this.#tryTo(async () => {
      const place = {frame, ...await save, when: new Date().toISOString(), data: await packed};
      if (turn === this.keeps) await write("places", this.game.id, place);
      await this.#writeAbout(await cover);
    });
    this.keeping = false;
  }
  /* The page may be gone at any time, and does not always get to say so. So while the game
     saves, the machine is stored at once, as it holds what is saved up to now. */
  #hurry(at) {
    if (this.pilot || this.hurrying || at < this.nextHurry || this.saves.endless) return;
    const memory = this.core.battery();
    if (!this.saves.mayBeBusy(memory) || same(memory, this.hurried)) return;
    [this.hurrying, this.hurried, this.nextHurry] = [true, memory, at + this.how.hurry];
    const {frame} = this, state = this.#state(), data = state.slice();
    this.free.push(state.buffer);
    this.keeps++;   // one that is still being packed is older
    this.saving.then(() => write("places", this.game.id, {frame, save: this.saves.number,
      busy: true, when: new Date().toISOString(), data, raw: true}))
      .catch(error => {
        console.warn(error);   // it is told if the save cannot be stored either
        this.hurried = null;
      })
      .then(() => { this.hurrying = false; });
  }
  /* The picture that the game is remembered by. One with nothing on it does not take the place of
     another. */
  #cover(pixels) {
    const {width, height} = this.core;
    return isPlain(pixels) ? null : this.helper("picture", {pixels, width, height});
  }
  #writeAbout(cover) {
    const {id, about} = this.game, played = this.played / this.fps;
    this.played = 0;
    // Whether there is a memory that lasts. A DS or Neo Geo Pocket game only shows it when it saves.
    const saves = ["DS", "NGP"].includes(this.game.system) || this.hasMemory;
    return update("games", id, old => ({...old, ...about, saves, cover: cover ?? old?.cover ?? null,
      last_played: new Date().toISOString(), seconds_played: (old?.seconds_played ?? 0) + played}));
  }

  /* ---- moments ---- */

  #number() { return this.lastMoment = 1 + Math.max(this.lastMoment, ...this.moments.keys()); }
  /* `raw`: the state is not packed. */
  async #keepMoment(n, about, data) {
    await addMoment(this.game.id, {n, ...about}, data);
    this.moments.set(n, about);
    const automatic = [...this.moments].filter(([, {auto}]) => auto).map(([n]) => n);
    for (const n of automatic.slice(0, -AUTOMATIC)) await this.#deleteMoment(n);
  }
  /* Returns its number when it is stored, or null. If not, that is told, with `what` it was. With
     `hurry` the page may soon be gone: then it is stored at once as it is, with a small picture
     that is there already, and packed after that. */
  #makeMoment({state, frame, pixels, auto, what = "This moment", hurry = false}) {
    const {width, height} = this.core, n = this.#number();
    const about = {frame, when: new Date().toISOString(), auto};
    const early = hurry ? this.#keepMoment(n, {...about, picture: this.thumbed, raw: true}, state)
      .then(() => this.#tellMoments(), error => console.warn(error)) : null;
    const data = this.helper("pack", {data: state}, hurry ? [] : [state.buffer]);
    const picture = this.helper("picture", {pixels, width, height});
    return this.last = this.last.then(async () => {
      await early;
      const stored = this.moments.has(n);
      try {
        const [small, png] = [await data, await picture];
        if (stored && !this.moments.has(n)) return null;   // somebody has deleted it by now
        await this.#keepMoment(n, {...about, picture: png}, small);
        this.#tellMoments();
      } catch (error) {
        console.warn(error);
        if (stored) return n;
        this.say(`${what} could not be kept: ${reason(error, "the browser could not do it")}.`);
        return null;
      }
      return n;
    });
  }
  #saveMoment(auto = false, what = undefined) {
    return this.#makeMoment({state: this.#state(), frame: this.frame, pixels: this.pixels, auto, what});
  }
  /* The end of the history, for somebody who is at `frame`, far before it, and leaves or plays on
     from there. Once for each. Returns whether it is stored. */
  async #keepNewest(frame, hurry) {
    const {left, newest} = this;
    if (this.pilot || left?.frame !== newest || (newest - frame) / this.fps <= AHEAD) return false;
    left.kept ??= this.#makeMoment({state: left.state, frame: newest, pixels: this.newestPixels,
      auto: true, what: BEFORE, hurry});
    const n = await left.kept;
    if (n === null) left.kept = null;
    return this.moments.has(n);
  }
  /* The page was gone before this one was packed. */
  #packMoment(n) {
    return this.#tryTo(async () => {
      const {raw, ...about} = this.moments.get(n) ?? {};
      if (!raw) return;
      const data = await this.helper("pack", {data: await read("states", [this.game.id, n])});
      if (this.moments.has(n)) await this.#keepMoment(n, about, data);
    });
  }
  async #loadMoment(n) {
    await this.last;   // one that was made just now is still on its way
    try {
      const data = await read("states", [this.game.id, n]);
      const state = this.moments.get(n).raw ? data : await this.helper("unpack", {data});
      await this.#jump();
      this.core.load(state);
    } catch (error) {
      console.warn(error);
      return this.say("This moment cannot be opened: it is damaged, or it belongs to another version "
        + "of the emulator.");
    }
    await this.#landed();
  }
  async #deleteMoment(n) {
    await deleteMoment(this.game.id, n);
    this.moments.delete(n);
    this.#tellMoments();
  }
  #tellMoments() {
    const list = [...this.moments].sort(([a], [b]) => a - b)
      .map(([n, {frame, when, picture, auto}]) => ({n, frame, when, picture, auto}));
    this.send({type: "moments", list});
  }

  /* Before the machine becomes one that did not grow from the last frame. */
  async #jump() {
    await this.#leaveNewest();
    if (this.frame < this.newest) await this.#dropLater();
  }
  async #landed(switchedOn = false) {
    this.rows.push(null);   // nobody plays this one
    this.newest = ++this.frame;
    this.pixels = this.newestPixels = this.#peek(switchedOn && this.paused);
    await this.#arrived();
    this.#remember(true);
    this.#show(this.pixels);
    this.#thumb();
  }
  /* The power button. It starts from the last complete save, also if that could not be
     stored. `chosen` is one from the list that it starts from instead. */
  async #restart(chosen = null) {
    await this.#jump();
    this.#saveMoment(true, LEFT);
    if (chosen && !await this.#save(() => this.saves.restore(chosen))) return;
    this.core.start(this.saves.data, seconds());
    await this.#landed(true);
    this.born = this.frame;
    this.#prepareScript();
  }

  /* ---- telling the page ---- */

  say(text) { this.send({type: "note", text}); }
  #thumb() {
    const {frame, pixels} = this, {width, height} = this.core;
    this.thumbs.push(frame);
    this.helper("picture", {pixels, width, height, wide: THUMB_WIDTH})
      .then(png => {
        this.thumbed = png;
        this.send({type: "thumb", frame, png});
      }, error => console.warn(error));
  }
  #status() {
    const {paused, rewinding, speed, soundOn: sound, oldest, newest} = this;
    const frame = rewinding ? this.back.shown : this.frame;
    const ai = !!this.pilot, {second, waits} = this;
    const message = {paused, rewinding, speed, sound, ai, second, waits, frame, oldest, newest};
    const at = performance.now(), {told} = this;
    if (told && Object.keys(message).every(key => message[key] === told[key]))
      return void (told.waiting = false);
    const what = ["paused", "rewinding", "speed", "sound", "ai", "second", "waits"];
    if (told && at - this.toldAt < 200 && what.every(key => message[key] === told[key]))
      return void (told.waiting = true);   // soon: the page does not need all of them
    [this.told, this.toldAt] = [message, at];
    this.send({type: "status", ...message, history_bytes: this.bytes + 100 * this.rows.length});
  }

  /* ---- what the page asks for ---- */

  async #readInbox() {
    while (this.inbox.length) {
      const message = this.inbox.shift();
      // Only the last of many while the timeline is dragged.
      if (message.type === "seek" && this.inbox[0]?.type === "seek") continue;
      await this.#answer(message);
    }
  }
  async #answer({type, ...message}) {
    if (["seek", "restart", "restore"].includes(type)) await this.#letItPlay(false);
    const on = message.on === true;
    if (type === "keys") {
      const friend = this.second === "friend" ? bitsOf(message.friend) : 0;
      this.held = bitsOf(message.held) | friend << PLAYER;
      if (!this.held) return;
      if (!this.partners.length) this.born = null;   // the way through the menus is another one now
      this.#takeOver();
      await this.#letItPlay(false);
    } else if (type === "touch") {
      const x = whole(message.x), y = whole(message.y);
      const no = this.game.system !== "DS" || x === null || y === null;
      this.touch = no ? -1 : Math.min(Math.max(y, 0), 191) << 8 | Math.min(Math.max(x, 0), 255);
    } else if (type === "ai") await this.#letItPlay(on);
    // The game does not wait until the AI is loaded.
    else if (type === "second") this.#invite(message);
    else if (type === "rewind") await (on ? this.#startRewinding() : this.#stopRewinding());
    else if (type === "pause") {
      if (on && !this.paused) this.#keep();
      this.paused = on;
    } else if (type === "speed" && [1, 2, 4].includes(message.value)) {
      this.speed = message.value;
      this.recent = [];
    } else if (type === "sound") this.soundOn = on;
    else if (type === "seek" && whole(message.frame) !== null) {
      await this.#stopRewinding();
      await this.#leaveNewest();
      this.paused = true;
      await this.#goTo(Math.min(Math.max(whole(message.frame), this.oldest), this.newest));
      this.#show(this.pixels);
    } else if (type === "moment") {
      if (message.do === "load") await this.#letItPlay(false);
      await this.#stopRewinding();
      const n = whole(message.n);
      if (message.do === "save")
        this.#saveMoment().then(n => { if (n !== null) this.say("Moment kept."); });
      else if (message.do === "load" && this.moments.has(n)) await this.#loadMoment(n);
      else if (message.do === "delete" && this.moments.has(n))
        await this.#tryTo(() => this.#deleteMoment(n));
    } else if (type === "restart") {
      await this.#stopRewinding();
      await this.#restart();
    } else if (type === "restore") {
      const chosen = this.saves.find(whole(message.n), message.when);
      await this.#stopRewinding();
      if (chosen) await this.#restart(chosen);
      else this.say("This save is no longer in the list. Open Moments again to see the newest ones.");
    } else if (type === "hide") {
      // Nothing is waited for that needs the worker of the history, unless the place needs it.
      if (this.rewinding) this.#keepNewest(this.back.shown, true);
      await this.#stopRewinding();
      const saved = this.#saveNow();
      this.#keepNewest(this.frame, true);
      await saved;
    }
  }
}

/* The frames to show while rewinding. They are played again a little ahead. */
class Rewind {
  constructor(player) {
    // The end of `ready` is shown next. `moved`: the machine is no longer where it was left.
    Object.assign(this, {player, ready: [], shown: 0, moved: false, job: null, from: null,
      made: [], cost: 4});
  }

  /* Nothing is left to show: this is the oldest frame there is. */
  get idle() { return !this.ready.length && !this.job && !this.from; }

  start() {
    const {player} = this;
    Object.assign(this, {shown: player.frame, moved: false, ready: [], from: null, made: [],
      begun: performance.now()});
    let wanted = player.frame - 1;
    const first = player.recent.findLastIndex(({frame}) => frame === wanted);
    if (first >= 0) {
      let at = first;
      while (at >= 0 && player.recent[at].frame === wanted) [at, wanted] = [at - 1, wanted - 1];
      this.ready = player.recent.slice(at + 1, first + 1);
    }
    this.#ask(wanted + 1);
  }
  /* For how to play the frames before this one. */
  #ask(frame) {
    const job = this.job = {done: false};
    const done = start => {
      job.done = true;
      return start;
    };
    job.answer = this.player.helper("before", {frame}).then(done, () => {
      this.player.lost = true;
      return done(null);
    });
  }
  /* Returns what is still ready: the frames just before the one shown. */
  async stop() {
    await this.job?.answer;
    this.job = this.from = null;
    return this.ready;
  }

  async tick() {
    const {player} = this, held = (performance.now() - this.begun) / 1000;
    const speed = Math.max(...player.how.speeds.map(([after, speed]) => held >= after ? speed : 0));
    let one = null;
    for (let i = 0; i < speed; i++) {
      while (!this.ready.length && await this.#work());
      if (!this.ready.length) break;   // this is the oldest frame there is
      one = this.ready.pop();
    }
    if (one) {
      [this.shown, player.pixels] = [one.frame, one.pixels];
      player.showBack(one.pixels, one.frame);
      if (speed === 1) player.soundBack(one.sound);
    }
    while (this.ready.length < Math.max(45, 12 * speed) && await this.#work(player.deadline - 2));
  }
  /* Load a state or play one frame again. False if there is nothing to do, or no time for
     it. */
  async #work(until = Infinity) {
    const {player} = this;
    if (!this.from) {
      if (!this.job || (until !== Infinity && !this.job.done)) return false;
      this.from = await this.job.answer;
      if (!this.from) {
        this.job = null;
        return false;
      }
      this.moved = true;
      player.replay(this.from);
      this.#ask(this.from.frame + 1);
      return true;
    }
    const begun = performance.now();
    if (begun + this.cost > until) return false;
    player.replayFrame(player.at++, true);
    this.made.push({frame: player.at, pixels: player.core.picture(), sound: player.core.sound()});
    if (player.at === this.from.last) {
      this.ready.unshift(...this.made);
      [this.made, this.from] = [[], null];
    }
    this.cost = Math.max(0.9 * this.cost, performance.now() - begun);
    return true;
  }
}
