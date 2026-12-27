/* The engine as the page sees it: the list of games, opening one, and what is kept of them.
   The games run in workers, see `worker.js`. */

import {isFlash} from "./flash.js";
import {load} from "./load.js";
import {alone, carryOver, forget as forgetIn, keepsNothing, read, readAll, write}
  from "./store.js";
import {unpacked} from "./zip.js";
import {findIn, joined, nextSave, restored, versions} from "./saves.js";
import {SYSTEMS} from "./systems.js";
import {reason} from "./words.js";

const GAMES = new URL("../games/", import.meta.url);
const QUIET = 3000, ANSWERS = 5;      // milliseconds between two questions, and how many may
                                      // stay without an answer
const PREPARED = 30_000;              // milliseconds without a sign while a file is read
const visit = new Map();              // the files of this visit, by game
const running = new Map();            // the channels of games that run, by game
const unsaved = new Map();            // saves that could not be stored, by game
const closing = new Set();            // games that are being saved
let prepared = null;                  // a worker that has read a file and waits

/* ---- the list ---- */

let theList = null;
function wholeList() {
  theList ??= (async () => {
    const answer = await fetch(new URL("games.json", GAMES));
    if (!answer.ok) throw new Error(`the list of games is missing (${answer.status})`);
    return await answer.json();
  })().catch(error => {
    theList = null;
    throw error;
  });
  return theList;
}
/* The free games. Their files are only loaded when somebody plays them. */
const freeGames = async () => (await wholeList()).games;
/* A game of the list has got a newer file, and `before` has the SHA-256 of the older ones. What it
   has saved goes over to the new one. The places and moments cannot, as they belong to the very
   program that made them. */
async function takeOver({sha256, before = []}) {
  for (const old of before)
    if (!visit.has(old) && await read("games", old))
      await alone(old, () => alone(sha256, () => carryOver(old, sha256, joined)));
}
/* A free game has a short name of its own in addresses; what is kept goes by its content. */
async function contentOf(id) {
  const list = await freeGames().catch(() => []);
  return list.find(game => game.id === id)?.sha256 ?? id;
}

export async function games() {
  const {games: list, removed = []} = await wholeList();
  await Promise.all(closing);
  const known = new Map(), kept = new Set();
  try {
    for (const game of list) if (game.before) await takeOver(game);
    for (const game of await readAll("games")) known.set(game.id, game);
    for (const {id} of await readAll("files")) kept.add(id);
  } catch (error) {
    console.warn(error);   // nothing can be kept here, but one can play
  }
  const played = game => ({playable: true, problem: null, last_played: game?.last_played ?? null,
    seconds_played: Math.round(game?.seconds_played ?? 0)});
  const at = path => new URL(path, GAMES).href;
  const entries = list.map(({sha256, before, file, cover, credit, ...game}) => {
    const about = known.get(sha256);
    known.delete(sha256);
    return {...game, file, own: false, needs_file: false, icon: null, patch: null, base: null,
      ...played(about), cover: about?.cover ?? at(cover),
      credit: {...credit, licence_url: at(credit.licence_url)}};
  });
  for (const {id, cover, ...game} of known.values()) {
    const needsFile = !kept.has(id) && !visit.has(id);
    entries.push({...game, id, cover, own: true, kept: kept.has(id), ...played(game),
      needs_file: needsFile, ...needsFile && removed.includes(id) && {playable: false,
        problem: "no longer offered here, but you can export your save"}});
  }
  return entries;
}

/* ---- opening ---- */

function newWorker(file, patch, online) {
  const worker = new Worker(new URL("worker.js", import.meta.url), {type: "module"});
  worker.postMessage({do: "prepare", file, patch, online});
  return worker;
}
/* An error with words is one while the program runs. Without words, its files did not arrive,
   or the browser does not understand them. */
function whyNoWorker({message}) {
  console.warn(message ?? "The worker could not be loaded.");
  return message ? "This browser cannot run the games here. Try a newer browser."
    : "The emulator could not be loaded. Check your connection and try again. "
      + "If that does not help, try a newer browser.";
}

/* Files get lost on a bad connection. So a worker that did not arrive is begun once more
   before anybody is told, and `renew` gets the new one. */
function listen(worker, {file, patch, online, hear, fail, renew}) {
  worker.onmessage = hear;
  worker.onerror = event => {
    if (event.message || worker.isSecond) return fail(whyNoWorker(event));
    worker.terminate();
    const next = newWorker(file, patch, online);
    next.isSecond = true;
    renew(next);
    listen(next, {file, patch, online, hear, fail, renew});
  };
}

/* Looks at a file without starting it. The worker stays for a minute, as the game is usually
   opened next and need not be read again. `signal` ends all that at once. `online`: it will be
   opened to be played with somebody far away. */
export function inspect(file, patch = null, onProgress = () => {},
  {signal, online = false} = {}) {
  letGo();
  return new Promise(done => {
    const no = problem => done({ok: false, problem, warning: null});
    if (signal?.aborted) return no("It was stopped.");
    const worker = newWorker(file, patch, online);
    const mine = prepared = {worker, file, patch, online, found: null};
    const renew = next => { mine.worker = next; };
    const fail = problem => {
      no(problem);
      if (prepared === mine) letGo();
    };
    mine.cancel = () => no("Another file was chosen.");
    mine.alive = whileSilent(() => fail(STUCK));
    signal?.addEventListener("abort", () => fail("It was stopped."), {once: true});
    const hear = async ({data: {type, ...message}}) => {
      mine.alive();
      if (type === "progress") return onProgress(message);
      mine.alive.end();
      mine.found = message;
      mine.cancel = () => {};
      if (message.ok) mine.timer = setTimeout(() => prepared === mine && letGo(), 60_000);
      else if (prepared === mine) letGo();
      const id = message.ok ? await shortId(message.id) : undefined;
      done({...message, id});
    };
    listen(worker, {file, patch, online, hear, fail, renew});
  });
}
/* Calls `act` if there was no sign for too long. Returns what gives a sign. */
function whileSilent(act) {
  let quiet = 0;
  const step = 1000, timer = setInterval(() => {
    // A page in the background may be put to sleep, and its workers with it.
    quiet = document.hidden ? 0 : quiet + step;
    if (quiet < PREPARED) return;
    clearInterval(timer);
    act();
  }, step);
  const alive = () => { quiet = 0; };
  alive.end = () => clearInterval(timer);
  return alive;
}
const STUCK = "This file could not be read in a reasonable time, so it was stopped. It may be "
  + "damaged, or this device is too slow for it.";

async function shortId(content) {
  const list = await freeGames().catch(() => []);
  return list.find(({sha256}) => sha256 === content)?.id ?? content;
}
function letGo() {
  if (!prepared) return;
  const {timer, alive, worker, cancel} = prepared;
  prepared = null;
  clearTimeout(timer);
  alive.end();
  worker.terminate();
  cancel();
}

/* Starts a game: one from the list by its id, or one from files. Everything that happens
   comes through `onmessage`, also if it cannot be opened. With `online` it is played together
   with somebody far away: {port, first, close}, see `together.js` and `../meeting.js`. */
export function open(what, online = null) {
  const channel = new Channel();
  channel.online = online;
  channel.begin(what).catch(error => {
    console.warn(error);
    channel.fail(reason(error, "This game could not be opened. Try it again").replace(/$/, "."));
  });
  return channel;
}

class Channel {
  onmessage = () => {};
  #worker = null;
  #over = false;
  #ended = null;
  #unanswered = 0;

  send(message) {
    if (this.#over || !this.content) return;
    this.#worker?.postMessage(message);
  }
  #tell(message) { if (!this.#over) this.onmessage(message); }
  fail(text) {
    this.#tell({type: "error", text, save: unsaved.has(this.content)});
    this.#stop();
  }

  async begin(what) {
    this.#tell({type: "progress", text: "Getting the game", part: null});
    const known = typeof what === "string" ? (await freeGames().catch(() => []))
      .find(({id}) => id === what) : null;
    if (known?.before) await takeOver(known).catch(error => console.warn(error));
    const {file, patch = null} = known ? {file: await this.#fetch(known)}
      : typeof what === "string" ? await fileOf(what) : what;
    if (this.#over) return;
    const found = await this.#prepare(file, patch);
    if (this.#over || !found) return;
    if (!found.ok) return this.fail(found.problem);
    if (known && found.id !== known.sha256)
      return this.fail("The game was damaged on its way here. Try again.");
    const listed = (await freeGames().catch(() => [])).find(({sha256}) => sha256 === found.id);
    const {id, system, icon} = found, title = listed?.title ?? found.title;
    if (!listed) visit.set(id, {file, patch});
    // The name of its folder is also that of what an AI has learned about it.
    const slug = listed?.id ?? null, partner = listed?.partner ?? null;
    // Of a game that somebody has brought nobody knows for how many it is.
    const players = listed ? listed.players ?? 1 : null;
    const about = {id, system, title, icon, bytes: file.size + (patch?.size ?? 0),
      file: file.name ?? null, patch: patch?.name ?? null, base: null};
    await Promise.all(closing);   // the same game may only just have been left
    if (this.#over) return;
    this.content = id;
    const game = {id, system, title, about, slug, partner, players}, {online} = this;
    if (online) {   // it begins anew and leaves nothing behind
      const {port, first} = online;
      const files = performance.getEntriesByType("resource").map(({name}) => name);
      return this.#worker.postMessage({do: "play", game, online: {port, first, files}}, [port]);
    }
    running.set(id, this);
    this.#worker.postMessage({do: "play", game, limits: limits(system),
      unsaved: unsaved.get(id)});
  }
  async #fetch({file, sha256}) {
    const parts = await load(new URL(`${file}?${sha256.slice(0, 8)}`, GAMES))
      .catch(error => {
        throw new Error(`The game could not be loaded: ${reason(error, "it did not arrive")}.`);
      });
    // Its name tells which console it is for: not every game says so itself.
    return unpacked(new File(parts, file.split("/").at(-1)));
  }

  #prepare(file, patch) {
    return new Promise((done, failed) => {
      const online = !!this.online;
      const ready = prepared?.file === file && prepared.patch === patch && prepared.online === online
        ? prepared : null;
      if (ready) {
        clearTimeout(ready.timer);
        ready.alive.end();
        prepared = null;
      } else letGo();
      const worker = this.#worker = ready?.worker ?? newWorker(file, patch, online);
      this.alive = whileSilent(() => this.fail(STUCK));
      const hear = ({data}) => {
        this.alive();
        if (data.type === "prepared") done(data);
        else this.#hear(data);
      };
      listen(worker, {file, patch, online, hear, fail: problem => this.fail(problem),
        renew: next => { this.#worker = next; }});
      if (ready?.found) done(ready.found);
      this.dropped = () => done(null);
    }).then(found => {
      this.alive.end();
      if (found?.ok) this.#watch();
      return found;
    });
  }

  #hear(data) {
    this.#unanswered = 0;
    if (data.type === "pong") return;
    if (data.type === "end") return this.#stop();
    if (data.type === "unsaved") {
      if (data.data) unsaved.set(this.content, data.data);
      else unsaved.delete(this.content);
      return;
    }
    if (data instanceof ArrayBuffer && new Uint8Array(data, 0, 1)[0] === 1)
      this.#worker?.postMessage({do: "seen"});
    this.#tell(data);
    if (data.type !== "error" && data.type !== "closed") return;
    this.#over = true;
    this.#leave();
  }
  /* A damaged game may keep the emulator busy for ever. */
  #watch() {
    this.timer = setInterval(() => {
      if (document.hidden) return void (this.#unanswered = 0);
      if (this.#unanswered++ < ANSWERS) return this.#worker.postMessage({do: "ping"});
      this.fail("The game no longer answers, so it was stopped. What it had saved is still there.");
    }, QUIET);
    // The browser may end the page at any time after this.
    this.hide = () => { if (document.hidden) this.send({type: "hide"}); };
    this.leave = () => this.send({type: "hide"});
    document.addEventListener("visibilitychange", this.hide);
    addEventListener("pagehide", this.leave);
  }
  #stop() {
    this.#over = true;
    this.online?.close();
    this.#leave();
    clearInterval(this.timer);
    this.alive?.end();
    document.removeEventListener("visibilitychange", this.hide);
    removeEventListener("pagehide", this.leave);
    this.#worker?.terminate();
    this.#worker = null;
    this.dropped?.();
    this.#ended?.();
  }

  #leave() { if (running.get(this.content) === this) running.delete(this.content); }

  /* Everything is saved first. That goes on after this returns. The promise tells what
     could not be saved, or gives null. */
  async close() {
    if (this.#over) return null;
    this.#over = true;
    this.#leave();
    if (!this.content || !this.#worker) {
      this.#stop();
      return null;
    }
    const ended = new Promise(done => { this.#ended = done; });
    closing.add(ended);
    ended.then(() => closing.delete(ended));
    let late = false;
    const timer = setTimeout(() => {
      late = true;
      this.#stop();
    }, 8000);
    this.#worker.postMessage({do: "close"});
    await ended;
    clearTimeout(timer);
    if (this.online) return null;
    if (unsaved.has(this.content))
      return "Your last save in the game could not be stored. Export it as a file before you leave.";
    return late ? "The game did not answer when it was closed. The last seconds may be lost." : null;
  }
}

/* How long the history may get. Its states differ little: a minute takes 1 to 10 MB. */
function limits(system) {
  const memory = Math.min(8,
    navigator.deviceMemory ?? (matchMedia("(pointer: coarse)").matches ? 3 : 8));
  const minutes = memory >= 8 ? 10 : memory >= 4 ? 5 : 2;
  return {minutes: ["DS", "PSX"].includes(system) ? minutes / 2 : minutes, bytes: memory * 24 << 20};
}

async function fileOf(id) {
  const {file, patch} = visit.get(id) ?? await read("files", id) ?? {};
  if (!file) throw new Error("This browser did not keep the game's file. Choose it again.");
  return {file, patch};
}

/* ---- what is kept ---- */

export async function remember(id, on) {
  const game = await contentOf(id);
  if (!on) {
    const files = await read("files", game);
    if (files) visit.set(game, files);   // it is still there in this visit
    return forgetIn(game, ["files"]);
  }
  const files = visit.get(game);
  if (!files) throw new Error("the file has to be opened first");
  await write("files", game, {id: game, ...files}, true);
}
export async function forget(id) {
  const game = await contentOf(id);
  visit.delete(game);
  await Promise.all(closing);
  await alone(game, () => forgetIn(game));
  unsaved.delete(game);
  // The places and moments of its older files, see `takeOver`.
  const {before = []} = (await freeGames().catch(() => [])).find(({sha256}) => sha256 === game) ?? {};
  for (const old of before) await alone(old, () => forgetIn(old));
}

/* All that is kept of what a game has saved: [{n, when, unfinished}]. The first is what the
   game starts with, then come older ones. One that could not be stored has the time null.
   `unfinished`: the game never stopped writing. */
async function savesOf(id) {
  await Promise.all(closing);
  const game = await contentOf(id), due = unsaved.get(game);
  const stored = await read("saves", game).catch(error => {
    if (!due) throw error;
  });
  return versions(stored, due);
}
export async function saves(id) {
  return (await savesOf(id)).map(({when, complete}, n) => ({n, when, unfinished: !complete}));
}
/* A place may be ahead of its save, if the page was gone too early. A save that is put in
   from outside has to be newer than that. */
async function newerThanPlace(game, save) {
  const place = await read("places", game);
  return {...save, number: Math.max(save.number, (place?.save ?? 0) + 1)};
}
/* The game goes on from one of that list, and the present save becomes an older one. A game
   that runs here is started again, as with the message `restore`. `when` is the time of that save
   in the list, as the numbers change with each new one. */
export async function restoreSave(id, n, when) {
  const game = await contentOf(id), all = await savesOf(id), chosen = findIn(all, n, when);
  if (!chosen) throw new Error("this save is no longer there");
  if (chosen === all[0]) return;
  const channel = running.get(game);
  if (channel) return channel.send({type: "restore", n, when: chosen.when});
  await alone(game, async () => write("saves", game, await newerThanPlace(game,
    restored(await read("saves", game), unsaved.get(game), chosen)), true));
  unsaved.delete(game);
}
/* The save as other emulators have it in a file, or null if there is none. `n` and `when` are
   from the list of `saves`. */
export async function exportSave(id, n = 0, when = undefined) {
  const data = findIn(await savesOf(id), n, when)?.data;
  if (!data && when) throw new Error("it is no longer in the list");
  return data ? new Blob([data], {type: "application/octet-stream"}) : null;
}

const LARGEST = {GB: 128 << 10, GBA: 128 << 10, DS: 8 << 20, MD: 64 << 10};
/* Why a file cannot be the save of a game that has the save `old`, or null. */
function notFor({system, saves}, data, old) {
  if (saves === false && !old) return "this game keeps no save of its own";
  const wrong = "this file has not the size of a save for this game";
  if (old?.length === data.length && data.length && system !== "NGP") return null;
  if (system === "NGP")
    return isFlash(data) ? null : "this file is no save of a Neo Geo Pocket game (.ngf)";
  // Of a Mega Drive game the end is left out where nothing was written, so any length is right.
  if (SYSTEMS[system]?.core === "genesis")
    return data.length && data.length <= LARGEST.MD ? null : wrong;
  // The others have a round size. Some emulators add a clock or a few words.
  const round = ({length}) => length < 256 ? 0 : 2 ** Math.floor(Math.log2(length));
  const size = round(data), has = old && round(old) || size;
  if (!size || data.length - size > 8192 || size > (LARGEST[system] ?? LARGEST.DS)) return wrong;
  return size === has ? null
    : `this save has ${size >> 10} KB, but those of this game have ${has >> 10} KB`;
}
/* The game starts from it the next time. The place where it was left becomes a moment, and
   the save before stays as an older version, also one that could not be stored yet. */
export async function importSave(id, file) {
  const game = await contentOf(id), data = new Uint8Array(await file.slice(0, 16 << 20)
    .arrayBuffer());
  await Promise.all(closing);
  await alone(game, async () => {
    const about = await read("games", game) ?? {}, due = unsaved.get(game);
    const stored = await read("saves", game), old = due ? nextSave(stored, due) : stored;
    const problem = notFor(about, data, old?.data);
    if (problem) throw new Error(problem);
    await write("saves", game, await newerThanPlace(game, nextSave(old, data)), true);
    unsaved.delete(game);
  });
}

export async function storage() {
  const {usage, quota} = await navigator.storage.estimate();
  return {used: usage, available: Math.max(0, quota - usage)};
}

/* What the browser lacks, in words, or an empty text. */
export async function support() {
  const lacks = [];
  const needs = {"WebAssembly": "WebAssembly", "Worker": "workers", "CompressionStream":
    "compression", "indexedDB": "a database", "AudioWorkletNode": "sound"};
  for (const [name, words] of Object.entries(needs))
    if (!(name in globalThis)) lacks.push(words);
  if (!navigator.locks) lacks.push("locks");
  if (lacks.length)
    return `This browser lacks something that the games need (${lacks.join(", ")}). Try a newer one.`;
  const lost = await keepsNothing();
  if (lost) return lost;
  try {
    await read("games", "");
  } catch (error) {
    console.warn(error);
    return `You can play only when there is a place for saves, but ${reason(error)}.`;
  }
  return "";
}
