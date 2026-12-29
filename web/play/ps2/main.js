/* The page: the games, and the machine once one of them was chosen. */

import {load} from "../engine/load.js";
import {get, idOf, put} from "./keep.js";
import {BUILD, Machine} from "./machine.js";
import {Pads, label} from "./pads.js";

const $ = id => document.getElementById(id);
const make = (tag, more = {}, ...inside) => {
  const element = Object.assign(document.createElement(tag), more);
  element.append(...inside);
  return element;
};
const pause = time => new Promise(done => setTimeout(done, time));
const TYPES = /\.(iso|elf|chd|cso|isz)$/i;

/* ---- what the emulator needs of the browser ---- */

/* Returns true once this page may use shared memory. It has to be loaded again for that. */
async function ready() {
  if (globalThis.crossOriginIsolated) return true;
  const tried = "rewind-tree.ps2.again";
  let again = 0;
  try { again = Number(sessionStorage.getItem(tried)); } catch { again = 2; }
  if (!navigator.serviceWorker || again >= 2) return false;
  await navigator.serviceWorker.register("sw.js", {scope: "./"});
  await Promise.race([navigator.serviceWorker.ready, pause(8000)]);
  for (let left = 40; left && !navigator.serviceWorker.controller; left--) await pause(50);
  sessionStorage.setItem(tried, again + 1);
  location.reload();
  return new Promise(() => {});
}

/* ---- the list ---- */

let games = [], machine = null, chosen = null;

function shelf() {
  $("games").replaceChildren(...games.map(game => {
    const {credit} = game, link = (text, href) => make("a", {textContent: text, href});
    const button = make("button", {className: "game", type: "button"},
      make("img", {src: `games/${game.id}/cover.webp`, alt: "", width: 640, height: 480}),
      make("b", {textContent: game.title}));
    button.addEventListener("click", () => begin(game));
    return make("li", {}, button, make("p", {textContent: game.about}),
      make("p", {className: "credit"}, `${credit.author}. `,
        link(credit.licence, `games/${game.id}/LICENCE.txt`), ". ", link("Source", credit.source),
        `. ${size(game.bytes)}`));
  }));
}
const size = bytes => bytes < 1e6 ? `${Math.ceil(bytes / 1e3)} kB` : `${Math.round(bytes / 1e6)} MB`;

/* ---- playing ---- */

const pads = new Pads((pad, number, value) => machine?.button(pad, number, value));
const canvas = $("outputCanvas"), play = $("play");
const focus = () => canvas.focus({preventScroll: true});
let stopped = false, away = false, starting = null;

function says(text, part = undefined, button = "") {
  $("message").hidden = !text;
  $("message-text").textContent = text ?? "";
  $("message-bar").hidden = part === undefined;
  if (part === null) $("message-bar").removeAttribute("value");
  else if (part !== undefined) $("message-bar").value = part;
  $("message-again").hidden = !button;
  $("message-again").textContent = button;
}

async function download(game, signal) {
  says("Loading the game", 0);
  const parts = await load(new URL(`games/${game.id}/${game.file}`, import.meta.url), {signal,
    progress: got => says("Loading the game", Math.min(1, got / game.bytes))});
  let file = new Blob(parts);
  if (game.file.endsWith(".gz")) {
    says("Unpacking the game", null);
    file = await new Response(file.stream().pipeThrough(new DecompressionStream("gzip"))).blob();
  }
  if (file.size !== game.size) throw new Error("the game was damaged on its way here");
  return new File([file], game.file.replace(/\.gz$/, ""));
}

/* `game` is one of the list, or has the visitor's own `own` file. */
async function begin(game) {
  if (starting || machine) return;
  const stop = starting = new AbortController();
  chosen = game;
  document.title = `${game.title}: PlayStation 2`;
  if (!game.own) history.replaceState(null, "", `#play/${game.id}`);
  $("front").hidden = true;
  play.hidden = false;
  $("title").textContent = game.title;
  $("back").focus();
  scrollTo(0, 0);
  controls();
  try {
    if (!await ready()) throw new Error("this browser does not let a page use what the emulator needs");
    const file = game.own ?? await download(game, stop.signal);
    says("Starting the machine", null);
    game.key ??= game.own ? await idOf(file) : game.id;
    const cards = await get("cards", game.key).catch(() => null);
    pads.useMouse(game.mouse);
    machine = await Machine.start(file, {cards: cards ?? [], ended});
    machine.volume(Number($("volume").value));
    globalThis.ps2 = {machine, pads};   // for tests, and for the curious
    says(null);
    focus();
    navigator.wakeLock?.request("screen").catch(() => {});
    const moment = await get("moments", game.key).catch(() => null);
    offer(moment);
    for (const id of ["pause", "save"]) $(id).disabled = false;
    requestAnimationFrame(tick);
  } catch (error) {
    if (stop.signal.aborted) return;
    console.warn(error);
    ended.said = true;
    says(`This did not work: ${error.message}.`, undefined, "Back to the games");
    $("message-again").onclick = leave;
  }
}

function ended() {
  if (ended.said) return;
  ended.said = true;
  keepCards(true);
  $("too-slow").hidden = true;
  $("rate").textContent = "";
  if (document.pointerLockElement) document.exitPointerLock();
  for (const id of ["pause", "save", "load"]) $(id).disabled = true;
  says("The game has ended, or the emulator does not know how to go on.", undefined,
    chosen.own ? "Back to the games" : "Start it again");
  $("message-again").onclick = () => chosen.own ? leave() : location.reload();
  $("message-again").focus();
}

/* A machine leaves nothing behind only when the page is loaded again. */
async function leave() {
  starting?.abort();
  await keepCards(true);
  history.replaceState(null, "", location.pathname);
  location.reload();
}

/* ---- once per picture, and once a second ---- */

let second = null;
const slow = [];
function tick(now) {
  requestAnimationFrame(tick);
  if (ended.said) return;
  pads.update();
  if (second === null) second = {now, time: machine.time, idle: machine.idle};
  if (now - second.now < 1000 || stopped || away) return;
  const real = now - second.now, {time, idle} = machine;
  const speed = Math.round((time - second.time) / real * 100);
  // A program that gives the console back stops everything, without a word.
  tick.still = time === second.time ? (tick.still ?? 0) + 1 : 0;
  if (tick.still > 5) { ended(); return; }
  const [[at, name] = []] = chosen.presses ?? [];
  if (at && time >= at) {
    chosen.presses = chosen.presses.slice(1);
    pads.tap(name, 200);
  }
  // How it was in the last seconds. It is always slow at first, while its code is translated.
  if (time > 8000) slow.push(speed);
  if (slow.length > 6) slow.shift();
  const wanted = Number($("speed").value);
  const mean = slow.reduce((sum, value) => sum + value, 0) / slow.length;
  $("rate").textContent = `${Math.min(speed, wanted)} %`;
  $("rate").dataset.busy = Math.round(100 - (idle - second.idle) / real * 100);
  $("rate").classList.toggle("slow", slow.length > 5 && Math.max(mean, speed) < 0.85 * wanted);
  $("too-slow").hidden = !(slow.length > 5 && mean < 0.7 * wanted && time > 20_000);
  second = {now, time, idle};
  if (++tick.seconds % 3 === 0) keepCards();
}
tick.seconds = 0;

let kept = "", seen = "";
async function keepCards(now = false) {
  if (!machine) return;
  try {
    const cards = machine.cards();
    const signature = JSON.stringify(cards.map(({name, size, changed}) => [name, size, changed]));
    // Not while the game still writes.
    const quiet = signature === seen;
    seen = signature;
    if (signature === kept || !(quiet || now) || !cards.length) return;
    await put("cards", chosen.key, cards.map(({name, data}) => ({name, data})));
    kept = signature;
    navigator.storage?.persist?.();
  } catch (error) {
    console.warn(error);
    if (!keepCards.told) tell("This browser keeps nothing, so saves are gone when you leave.");
    keepCards.told = true;
  }
}

/* ---- the bar ---- */

let telling = 0;
function tell(text) {
  $("told").textContent = text;
  clearTimeout(telling);
  telling = setTimeout(() => { $("told").textContent = ""; }, 5000);
}
function offer(moment) {
  const fits = moment?.build === BUILD;
  $("load").disabled = !fits;
  $("load").title = fits ? `Go back to ${new Date(moment.at).toLocaleString([], {dateStyle: "short", timeStyle: "short"})}` : "";
}
function hold(on) {
  stopped = on;
  if (on) machine.pause(); else machine.resume();
  second = null;
  $("pause").setAttribute("aria-pressed", on);
  $("pause").textContent = on ? "Go on" : "Pause";
  says(on ? "Paused" : null);
}
async function moment(work) {
  if (!machine || moment.busy) return;
  moment.busy = true;
  machine.pause();
  try {
    await pause(60);   // until it stands still
    tell(await work());
  } catch (error) {
    console.warn(error);
    tell("This did not work. The game goes on as it was.");
  }
  if (!stopped) machine.resume();
  second = null;
  moment.busy = false;
  focus();
}
$("save").addEventListener("click", () => moment(async () => {
  const state = await machine.save();
  if (!state) throw new Error("the machine could not be saved");
  const saved = {build: BUILD, at: Date.now(), state};
  await put("moments", chosen.key, saved);
  navigator.storage?.persist?.();
  offer(saved);
  return "Saved. “Load” brings you back here, also tomorrow.";
}));
$("load").addEventListener("click", () => moment(async () => {
  const {state} = await get("moments", chosen.key);
  if (!await machine.load(state)) throw new Error("the machine could not be loaded");
  return "You are back at your saved moment.";
}));
$("pause").addEventListener("click", () => { hold(!stopped); focus(); });
$("back").addEventListener("click", leave);
$("volume").addEventListener("input", () => {
  machine?.volume(Number($("volume").value));
  try { localStorage.setItem("rewind-tree.ps2.volume", $("volume").value); } catch { /* until then */ }
});
try { $("volume").value = localStorage.getItem("rewind-tree.ps2.volume") ?? 80; } catch { /* as it is */ }
$("speed").addEventListener("change", () => {
  machine?.speed(Number($("speed").value));
  slow.length = 0;
  focus();
});
$("full").hidden = !document.fullscreenEnabled;
$("full").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else play.requestFullscreen({navigationUI: "hide"}).then(
    () => screen.orientation?.lock?.("landscape").catch(() => {}), () => {});
  focus();
});

/* Which keys to press, in the words of what the visitor plays with. */
function controls() {
  const keys = pads.usesKeys, name = text => make(keys ? "kbd" : "b", {textContent: text});
  const sticks = {ls: keys ? ["ly-", "lx-", "ly+", "lx+"] : null, rs: keys ? ["ry-", "rx-", "ry+", "rx+"] : null};
  const one = part => part === "pad" ? keys ? [name("↑"), name("↓"), name("←"), name("→")] : [name("Pad")]
    : part === "ls" || part === "rs" ? sticks[part]?.map(way => name(label(way, true)))
      ?? [name(part === "ls" ? "Left stick" : "Right stick")]
      : [name(label(part, keys))];
  const lines = chosen.keys ?? [[["pad"], "directions"], [["ls"], "left stick"], [["rs"], "right stick"],
    ...["cross", "circle", "square", "triangle", "l1", "r1", "l2", "r2", "l3", "r3", "start", "select"]
      .map(part => [[part], label(part, false)])];
  $("keys").replaceChildren(...lines.map(([parts, does]) =>
    make("li", {}, ...parts.flatMap(one).flatMap(key => [key, " "]), does)));
  $("mouse-help").hidden = !chosen.mouse;
  $("mouse-help").textContent = keys && matchMedia("(hover: hover)").matches
    ? "Or click the picture and use your mouse. Esc gives it back."
    : chosen.mouse === "pointer" ? "Or move your finger over the picture, and tap to click."
      : "Move your finger over the picture to look around.";
  controls.keys = keys;
}
setInterval(() => { if (!play.hidden && controls.keys !== pads.usesKeys) controls(); }, 500);

/* ---- keys, mouse and fingers ---- */

const typing = target => target.closest?.("input, select, dialog");
addEventListener("keydown", event => {
  if (!machine || event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
  // A button of the page that has the focus is pressed with these.
  if (event.target.closest?.("button, a") && ["Enter", "Space"].includes(event.code)) return;
  if (!pads.key(event.code, true)) return;
  pads.usesKeys = true;
  event.preventDefault();
});
addEventListener("keyup", event => pads.key(event.code, false));

/* From dots of the screen to those the way of the mouse counts in */
const scaled = (x, y) => {
  const by = chosen.mouse === "pointer" ? 320 / canvas.clientWidth : 1;
  pads.moved(x * by, y * by);
};
/* A click catches the mouse, so that it can move on for ever. Where a browser does not allow
   that, the game gets what the mouse does over the picture. */
let loose = false;
const caught = () => loose || document.pointerLockElement === canvas;
canvas.addEventListener("mousedown", event => {
  if (!pads.mouse) return;
  event.preventDefault();
  focus();
  if (!caught()) {
    try {
      canvas.requestPointerLock()?.catch?.(error => { loose = error.name !== "SecurityError"; });
    } catch { loose = true; }
    return;
  }
  const name = {0: pads.mouse.left, 2: pads.mouse.right}[event.button];
  if (name) pads.mouse.held.add(name);
});
addEventListener("mouseup", () => pads.mouse?.held.clear());
document.addEventListener("pointerlockchange", () => pads.mouse?.held.clear());
canvas.addEventListener("mousemove", event => { if (caught()) scaled(event.movementX, event.movementY); });
canvas.addEventListener("contextmenu", event => event.preventDefault());
let finger = null;
canvas.addEventListener("pointerdown", event => {
  if (event.pointerType === "mouse" || !pads.mouse || finger) return;
  finger = {id: event.pointerId, x: event.clientX, y: event.clientY, far: 0, at: event.timeStamp};
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", event => {
  if (finger?.id !== event.pointerId) return;
  const x = event.clientX - finger.x, y = event.clientY - finger.y;
  Object.assign(finger, {x: event.clientX, y: event.clientY, far: finger.far + Math.hypot(x, y)});
  scaled(x * 1.6, y * 1.6);
});
for (const type of ["pointerup", "pointercancel"]) canvas.addEventListener(type, event => {
  if (finger?.id !== event.pointerId) return;
  if (type === "pointerup" && finger.far < 10 && event.timeStamp - finger.at < 400)
    pads.tap(pads.mouse.left);
  finger = null;
});
pads.screen($("pads"));

document.addEventListener("visibilitychange", () => {
  if (!machine || ended.said) return;
  away = document.hidden;
  if (away) keepCards(true);
  if (stopped) return;
  if (away) machine.pause(); else machine.resume();
  second = null;
});
addEventListener("pagehide", () => keepCards(true));

/* ---- a file of one's own ---- */

function own(file) {
  if (!file) return;
  if (!TYPES.test(file.name)) {
    $("own-says").textContent = /\.(zip|7z|rar)$/i.test(file.name)
      ? "Unpack that first, and choose the .iso or .elf file in it."
      : "This plays .iso, .chd, .cso and .elf files of PlayStation 2 games.";
    return;
  }
  $("own-says").textContent = "";
  begin({own: file, title: file.name.replace(TYPES, "")});
}
$("own").addEventListener("click", () => $("file").click());
$("file").addEventListener("change", () => { own($("file").files[0]); $("file").value = ""; });
addEventListener("dragover", event => event.preventDefault());
addEventListener("drop", event => {
  event.preventDefault();
  if (!machine && !starting) own(event.dataTransfer.files[0]);
});

/* ---- begin ---- */

(async () => {
  const works = await ready().catch(() => false);
  document.body.dataset.ready = works;
  pads.usesKeys = !matchMedia("(pointer: coarse)").matches;
  if (!works) $("lacks").hidden = false;
  games = (await (await fetch("games.json", {cache: "no-cache"})).json()).games;
  shelf();
  $("front-says").textContent = "";
  const wanted = games.find(({id}) => location.hash === `#play/${id}`);
  if (wanted && works) {
    // Without a press of the visitor a browser lets no page make a sound.
    if (navigator.userActivation?.hasBeenActive !== false) begin(wanted);
    else {
      const card = [...$("games").children][games.indexOf(wanted)].querySelector("button");
      card.scrollIntoView({block: "center"});
      card.focus();
    }
  }
})();
