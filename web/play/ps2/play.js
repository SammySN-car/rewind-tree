/* PlayStation 2 games on the page of all games. They have another emulator, which needs more of
   the browser, and so a view of their own. `front.js` gets this when it needs it. */

import {load} from "../engine/load.js";
import {get, put} from "./keep.js";
import {BUILD, Machine} from "./machine.js";
import {Pads, label} from "./pads.js";
import {toHelper} from "./shelf.js";

const SITE = new URL("../", import.meta.url).href;
const $ = id => document.getElementById(`p2-${id}`);
const make = (tag, more = {}, ...inside) => {
  const element = Object.assign(document.createElement(tag), more);
  element.append(...inside);
  return element;
};
const pause = time => new Promise(done => setTimeout(done, time));

/* ---- the view ---- */

const play = make("main", {id: "p2-play", hidden: true});
play.innerHTML = `
  <header class="p2-bar">
    <a class="button" id="p2-back" href="#">Back</a>
    <h1 id="p2-title"></h1>
    <span id="p2-rate" role="img" aria-label="Speed" title="Speed. 100 % is a real console."></span>
    <span class="p2-gap"></span>
    <button class="button" id="p2-pause" aria-pressed="false" disabled>Pause</button>
    <button class="button" id="p2-save" disabled>Save</button>
    <button class="button" id="p2-load" disabled>Load</button>
    <select class="field-of" id="p2-speed" aria-label="Speed"><option value="50">Half speed</option>
      <option value="100" selected>Normal speed</option><option value="200">Double speed</option></select>
    <label class="p2-sound">Sound <input type="range" id="p2-volume" min="0" max="100" value="80"></label>
    <button class="button" id="p2-full">Full screen</button>
  </header>
  <div class="p2-stage">
    <canvas id="outputCanvas" width="640" height="480" tabindex="0" aria-label="The game"></canvas>
    <div id="p2-message" role="status" hidden><p id="p2-message-text"></p>
      <progress id="p2-message-bar" max="1" value="0" hidden></progress>
      <button class="button now" id="p2-message-again" hidden></button></div>
  </div>
  <div id="p2-pads">
    <div class="p2-side p2-left">
      <div class="p2-shoulders"><button class="button" data-hold="l2">L2</button><button
        class="button" data-hold="l1">L1</button></div>
      <div class="p2-cross"><button class="button" data-hold="up" aria-label="Up">↑</button><button
        class="button" data-hold="left" aria-label="Left">←</button><button class="button"
        data-hold="right" aria-label="Right">→</button><button class="button" data-hold="down"
        aria-label="Down">↓</button></div>
      <div class="p2-stick" data-stick="l"><span></span></div>
      <button class="button p2-middle" data-hold="select">Select</button>
    </div>
    <div class="p2-side p2-right">
      <div class="p2-shoulders"><button class="button" data-hold="r1">R1</button><button
        class="button" data-hold="r2">R2</button></div>
      <div class="p2-faces"><button class="button" data-hold="triangle" aria-label="Triangle">△</button><button
        class="button" data-hold="square" aria-label="Square">□</button><button class="button"
        data-hold="circle" aria-label="Circle">○</button><button class="button" data-hold="cross"
        aria-label="Cross">✕</button></div>
      <div class="p2-stick" data-stick="r"><span></span></div>
      <button class="button p2-middle" data-hold="start">Start</button>
    </div>
  </div>
  <div class="p2-help">
    <p id="p2-told" role="status"></p>
    <p id="p2-too-slow" hidden>This device is too slow for this game. Close other programs, and plug a
      laptop in.</p>
    <ul id="p2-keys" aria-label="Controls"></ul>
    <p id="p2-mouse-help"></p>
  </div>`;
const style = make("link", {rel: "stylesheet", href: new URL("ps2.css", import.meta.url).href});
const styled = new Promise(done => { style.onload = style.onerror = done; });
document.head.append(style);
document.body.append(play);

/* ---- what the emulator needs of the browser ---- */

/* Returns true once this page may use shared memory. It has to be loaded again for that, once in
   this browser; then `own`, {id, file}, waits in the helper. */
async function ready(own) {
  if (globalThis.crossOriginIsolated) return true;
  const tried = "rewind-tree.ps2.again";
  let again = 0;
  try { again = Number(sessionStorage.getItem(tried)); } catch { again = 2; }
  if (!navigator.serviceWorker || again >= 2) return false;
  const {active, installing, waiting} = await navigator.serviceWorker.register(`${SITE}sw.js`, {scope: SITE});
  await Promise.race([navigator.serviceWorker.ready, pause(8000)]);
  for (let left = 40; left && !navigator.serviceWorker.controller; left--) await pause(50);
  if (own) await toHelper(navigator.serviceWorker.controller ?? active ?? installing ?? waiting,
    {hold: own});
  sessionStorage.setItem(tried, again + 1);
  location.reload();
  return new Promise(() => {});
}

/* ---- playing ---- */

const pads = new Pads((pad, number, value) => machine?.button(pad, number, value));
const canvas = document.getElementById("outputCanvas");
const focus = () => canvas.focus({preventScroll: true});
let machine = null, chosen = null;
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
  const parts = await load(new URL(`games/${game.file}`, import.meta.url), {signal,
    progress: got => says("Loading the game", Math.min(1, got / game.bytes))});
  let file = new Blob(parts);
  if (game.file.endsWith(".gz")) {
    says("Unpacking the game", null);
    file = await new Response(file.stream().pipeThrough(new DecompressionStream("gzip"))).blob();
  }
  if (file.size !== game.size) throw new Error("the game was damaged on its way here");
  return new File([file], game.file.split("/").at(-1).replace(/\.gz$/, ""));
}

/* `game` is one of the list, or the visitor's own with its `own` file. There is one machine for
   each time the page is loaded: whoever goes on to something else loads it again. */
export async function open(game) {
  const stop = starting = new AbortController();
  chosen = game;
  pads.space = game.space ?? "cross";
  await styled;
  document.title = game.title;
  play.hidden = false;
  $("title").textContent = game.title;
  scrollTo(0, 0);
  controls();
  try {
    if (!make("canvas").getContext("webgl2"))
      throw new Error("this browser has no 3D graphics (WebGL 2) for the page. Turn on graphics or "
        + "hardware acceleration in its settings, or try another browser");
    if (!await ready(game.own && {id: game.id, file: game.own})) throw new Error("this browser does not let a page use what the emulator needs");
    const file = game.own || await download(game, stop.signal);
    says("Starting the machine", null);
    const cards = await get("cards", game.id).catch(() => null);
    pads.useMouse(game.mouse);
    machine = await Machine.start(file, {cards: cards ?? [], ended});
    volume();
    globalThis.ps2 = {machine, pads};   // for tests, and for the curious
    says(null);
    focus();
    navigator.wakeLock?.request("screen").catch(() => {});
    const moment = await get("moments", game.id).catch(() => null);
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

const leave = () => { location.hash = ""; };
/* `front.js` calls this when the address is another one, before it loads the page again. */
export async function close() {
  starting?.abort();
  await Promise.all([keepCards(true), keepTime()]);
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
  if (tick.seconds === 3 || tick.seconds % 15 === 0) keepTime();
}
tick.seconds = 0;

/* When and how long a free game was played, for "Continue" on the front page. */
let counted = 0;
async function keepTime() {
  if (!machine || chosen.own) return;
  const seconds = tick.seconds - counted;
  counted = tick.seconds;
  try {
    const before = await get("played", chosen.id);
    await put("played", chosen.id,
      {last: new Date().toISOString(), seconds: (before?.seconds ?? 0) + seconds});
  } catch (error) {
    console.warn(error);
  }
}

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
    await put("cards", chosen.id, cards.map(({name, data}) => ({name, data})));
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
  await put("moments", chosen.id, saved);
  navigator.storage?.persist?.();
  offer(saved);
  return "Saved. “Load” brings you back here, also tomorrow.";
}));
$("load").addEventListener("click", () => moment(async () => {
  const {state} = await get("moments", chosen.id);
  if (!await machine.load(state)) throw new Error("the machine could not be loaded");
  return "You are back at your saved moment.";
}));
$("pause").addEventListener("click", () => { hold(!stopped); focus(); });
const PLACE = "rewind-tree.ps2.volume";
function volume() {
  const now = Number($("volume").value);
  machine?.volume(now);
  $("volume").style.setProperty("--part", now / 100);
}
$("volume").addEventListener("input", () => {
  volume();
  try { localStorage.setItem(PLACE, $("volume").value); } catch { /* until the page is closed */ }
});
try { $("volume").value = localStorage.getItem(PLACE) ?? 80; } catch { /* as it is */ }
volume();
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
      : [...keys && part === pads.space ? [name("Space")] : [], name(label(part, keys))];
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
pads.usesKeys = !matchMedia("(pointer: coarse)").matches;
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
  if (away) { keepCards(true); keepTime(); }
  if (stopped) return;
  if (away) machine.pause(); else machine.resume();
  second = null;
});
addEventListener("pagehide", () => keepCards(true));
