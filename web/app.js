/* The page: input, pacing, and what is said about the game. */

import {BUTTON, FLOORS, FRAMES_PER_SECOND, Game, SCREEN, Timeline, addNode, firstNode}
  from "./game.js";
import {newRun, search} from "./search.js";
import {RATE, Sound, turnRound} from "./sound.js";
import {TreeView, mark} from "./tree.js";
import {Wake} from "./wake.js";

const $ = id => document.getElementById(id);
const BUDGET = [60_000, 60_000, 60_000, 100_000, 150_000, 150_000];  // frames, by floor
const REST = 90;           // frames without input before time stands still
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const several = (n, one) => `${n.toLocaleString("en")} ${one}${n === 1 ? "" : "s"}`;
const duration = frames => {
  const s = frames / FRAMES_PER_SECOND;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.floor(s % 60)} s`;
};

let wasm, rom;
let game, root, node;      // the floor, its tree, and the last move before this moment
let count;                 // moves, falls, rewinds and best score of everything played,
                           // and whether some of it was `own` play, not the AI's
const kept = [];           // the visitor's games on other floors, the last one last
let mode = "still";        // still, playing, rewinding, watching or going-back
let ai = null;             // the AI's search: {run, play, at, over}
let backwards = null;      // the AI's rewind while it is shown: {to, times}
let idle = 0, ready = 0, inHole = false;
let asked = false;         // a direction was just pressed
let shown = null, last = 0, due = 0, speedUp = 0;
let reversible;            // sound made for the rewind under way, see `soundSince`
const held = new Set();    // names from BUTTON, and "rewind"
let jumpNext = false;      // Jump was tapped: the next direction jumps

const sound = new Sound();
const view = new TreeView($("tree"), $("branches"), (chosen, how) => {
  jump(chosen);
  if (how === "click") $("screen").focus({preventScroll: true});
});
const wake = new Wake($("wake"), $("screen"));

/* ---- words ---- */

const SHADES = ["dark", "striped", "checkered", "white"];
const touch = matchMedia("(pointer: coarse)").matches;
const PRESS = touch ? "Tap" : "Press";
const aiPlays = () => `The AI is playing. ${$("pad").offsetParent
  ? `${PRESS} an arrow` : "Pause it"} to take over.`;

const place = ({x, y}) => `column ${x + 1}, row ${y + 1}`;
function describe(n) {
  const score = `Score ${n.score} of ${game.maxScore}.`;
  if (n.kind === "start") return `The start of the floor. ${score}`;
  if (n.kind === "won") return `Move ${n.depth}: floor cleared.`;
  if (n.kind === "fell") return `Move ${n.depth}: fell through a trap door.`;
  return `Move ${n.depth}: ${place(n)}. ${score}`;
}
/* `aloud` also tells screen readers. The AI's moves would only flood them. */
function say(text, aloud = true) {
  write("status", text);
  if (aloud) $("live").textContent = text;
}
function write(id, text) {
  text = String(text);
  if ($(id).textContent !== text) $(id).textContent = text;
}
function showCounts() {
  write("moves", count.moves.toLocaleString("en"));
  write("falls", count.falls);
  write("rewinds", count.rewinds);
  write("best", `${count.best} of ${game.maxScore}`);
}
function showSize() {
  const {frames, bytes} = Timeline.size([...view.nodes, game.timeline.here()]);
  write("played", duration(frames));
  write("memory", `${Math.round(bytes / 1024).toLocaleString("en")} KB`);
}
/* Mark the shade Libbet is on. While the AI plays this would only flicker. */
function showShades() {
  const now = watching() || node.kind === "won" ? -1 : game.shade(node.x, node.y);
  for (const [i, tile] of [...$("shades").querySelectorAll("i")].entries()) {
    tile.classList.toggle("here", i === now);
    tile.classList.toggle("small", now >= 0 && i !== now && i !== now + 1);
  }
}
const watching = () => mode === "watching" || mode === "going-back";
function showButtons() {
  write("watch", watching() ? "Pause the AI"
    : ai && !ai.over ? "Let the AI go on" : "Watch the AI");
  $("watch-too").disabled = watching();
  document.querySelector(".app").classList.toggle("watching", watching());
  $("mine").hidden = !kept.length;
  showShades();
}

/* ---- the picture ---- */

const paint = $("screen").getContext("2d");
const image = paint.createImageData(...SCREEN);
const pixels = new Uint32Array(image.data.buffer);
const GREYS = [0xFFFFFFFF, 0xFFAAAAAA, 0xFF555555, 0xFF000000];
function showPicture() {
  const {picture} = game.timeline;
  if (picture === shown) return;
  shown = picture;
  for (let i = 0; i < pixels.length; i++) pixels[i] = GREYS[picture[i]];
  paint.putImageData(image, 0, 0);
}
/* Time running backwards, whoever does it, turns the field blue. */
function showDirection(now) {
  const back = mode === "rewinding" || mode === "going-back", {timeline} = game;
  if ($("badge").hidden === back) {
    $("badge").hidden = !back;
    $("game").classList.toggle("back", back);
    view.undone = back ? node : null;
    if (!back) wake.end(now);
  }
  if (back) {
    wake.add($("screen"), timeline.time / FRAMES_PER_SECOND);
    $("badge").style.setProperty("--pull", Math.min(1, speedUp / 300).toFixed(2));
  }
  wake.draw(now);
}
/* The largest picture that fits and makes every pixel of the game equally large, unless
   that would leave much of the room empty. */
function fit() {
  const box = document.querySelector(".screen"), style = getComputedStyle(box);
  const room = box.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  const whole = Math.floor(room * devicePixelRatio / SCREEN[0]) * SCREEN[0] / devicePixelRatio;
  if (whole > 0.79 * room) box.style.setProperty("--fit", `${whole}px`);
  else box.style.removeProperty("--fit");
}
new ResizeObserver(fit).observe(document.querySelector(".screen"));

/* ---- floors and moments ---- */

const typedSeed = () =>
  Math.max(0, Math.min(999, Math.trunc(Number($("seed").value)) || 0));
function newFloor(made) {
  const floor = Number($("floor").value), seed = typedSeed(), keeps = keep();
  $("seed").value = seed;
  game = made ?? new Game(wasm, rom, floor, seed);
  root = node = firstNode(game);
  count = {moves: 0, falls: 0, rewinds: 0, best: 0, own: false, floor, seed};
  ai = null;
  settle();
  mode = "still";
  view.show(root, root);
  say(`A ${FLOORS[floor]} floor. ${keeps ? "Your last game is kept. " : ""}`
    + `${PRESS} an arrow to roll, or watch the AI.`);
  showButtons();
}

/* Put the present game aside if the visitor has played in it. */
function keep(where = "push") {
  if (!game) return false;
  pauseAI();
  if (count.own) kept[where]({game, root, node, count, ai});
  return count.own;
}
/* Each click goes one game back, and after the first one to the last again. */
function backToMine() {
  keep("unshift");
  ({game, root, node, count, ai} = kept.pop());
  $("floor").value = count.floor;
  $("seed").value = count.seed;
  jump(node);
}

/* Trap doors are what rewinding is for, but many layouts have none, and in others
   nobody can open the exit without a fall. Skip those, where there is a choice: this
   reads the game's map, but tells nobody where the trap doors are. */
function otherLayout() {
  const floor = Number($("floor").value), before = typedSeed();
  let made, seed;
  for (let i = 0; i < 200 && !(made?.trapsCanBeAvoided); i++) {
    do seed = Math.floor(Math.random() * 1000); while (seed === before);
    made = new Game(wasm, rom, floor, seed);
    if (floor === 0) break;  // 2x2 never has any
  }
  $("seed").value = seed;
  newFloor(made);
}

/* Forget half-finished moves: this is where the next one starts from. */
function settle() {
  idle = ready = 0;
  inHole = false;
  backwards = null;
  speedUp = 0;
}

function pauseAI() {
  if (!watching()) return;
  // A rewind being shown is finished first, so that the search continues from there.
  if (backwards) {
    game.timeline.goTo(node = backwards.to);
    backwards = null;
    view.show(root, node);
  }
  ai.at = {...game.timeline.here(), node};
  mode = "still";
  say("The AI is waiting. Play on from here, or let it go on.");
  showButtons();
}

function jump(chosen) {
  pauseAI();
  settle();
  mode = "still";
  node = chosen;
  game.timeline.goTo(chosen);
  view.show(root, node);
  say(describe(chosen) + (chosen.kind === "won" ? "" : " Play on from here if you like."));
  showButtons();
}

/* ---- playing ---- */

function buttons() {
  let bits = 0;
  for (const name of held) bits |= BUTTON[name] ?? 0;
  if (jumpNext && bits & 15) bits |= BUTTON.a;
  return bits;
}

/* Play one frame, and let it be heard if it is `aloud` and sound is on. */
function runFrame(buttons, draw, aloud) {
  const {timeline} = game, rate = aloud && sound.heard ? RATE : 0;
  const fresh = timeline.machine.rate !== rate;
  timeline.play(buttons, draw, rate);
  if (rate) sound.play(timeline.machine.samples(), fresh);
}

/* Play one frame and add a square to the tree when Libbet has come to rest. */
function playFrame(draw) {
  const bits = buttons();
  if (asked && bits & 15 && game.still) explain(bits);
  runFrame(bits, draw, true);
  idle = bits ? 0 : idle + 1;
  if (game.left) {
    grow("won");
    mode = "still";
    redraw();
    say(`Floor cleared in ${several(node.depth, "move")}, with `
      + `${several(count.falls, "fall")} and ${several(count.rewinds, "rewind")} on the way.`);
    return;
  }
  const {x, y} = game.look();
  const elsewhere = x !== node.x || y !== node.y;
  inHole ||= elsewhere && game.onHole;
  ready = game.still ? ready + 1 : 0;
  if (ready >= 2 && (elsewhere || inHole)) {
    grow(inHole ? "fell" : "moved");
    say(inHole ? `You fell through a trap door. Hold Rewind${touch ? "" : " (R)"} to take it`
      + " back, or play on." : describe(node));
    inHole = false;
  } else if (ready >= 2 && idle > REST) mode = "still";
}
/* Say why nothing happens, once for each press. */
function explain(bits) {
  asked = false;
  const {x, y} = game.look();
  const way = Object.keys(BUTTON).find(name => BUTTON[name] === (bits & 15));
  if (!way || x !== node.x || y !== node.y) return;
  const {from, to, door, allowed} = game.ahead(way, bits & BUTTON.a ? 2 : 1);
  if (allowed) return;
  if (to < 0) say(door ? "The exit is still closed. It opens at 90%." : "No tile there.");
  else say(`From a ${SHADES[from]} tile you can go to ${SHADES[from]} or `
    + `${SHADES[(from + 1) % 4]} ones. That one is ${SHADES[to]}.`);
}
/* The last frame may have been played without drawing it. */
function redraw() { game.timeline.goTo(game.timeline.here()); }

function grow(kind) {
  node = addNode(game, node, kind);
  count.own = true;
  asked = false;
  count.moves++;
  count.falls += kind === "fell";
  count.best = Math.max(count.best, node.score);
  view.show(root, node);
}

/* ---- running time backwards ---- */

function goBackTo(time) {
  game.timeline.goTo({stretch: game.timeline.stretch, time});
  const before = node;
  while (node.time > time) node = node.parent;
  if (node !== before) view.show(root, node);
}
/* It starts at normal speed and gets up to eight times faster, to cross minutes. */
function rewindBy(frames) {
  const {timeline} = game, fresh = speedUp === 0;
  speedUp += frames;
  const by = Math.round(frames * Math.min(8, 1 + speedUp / 90));
  const to = Math.max(0, timeline.time - by);
  if (sound.heard)
    sound.play(turnRound(timeline.soundSince(to, RATE, reversible), frames), fresh);
  goBackTo(to);
  if (game.timeline.time === 0) say("The start of the floor.", false);
}
function startRewind() {
  pauseAI();
  if (mode === "rewinding") return;
  if (game.timeline.time === 0) return say(describe(root));
  settle();
  mode = "rewinding";
  reversible = new Map();
  count.rewinds++;
  say("Rewinding. Let go to play on from that moment.", false);
  showButtons();
}
function stopRewind() {
  if (mode !== "rewinding") return;
  settle();
  // In the middle of a move there is nothing to decide: it would only end as before.
  const {x, y} = game.look();
  if (!game.still || x !== node.x || y !== node.y) game.timeline.goTo(node);
  mode = "playing";
  say(`${describe(node)} Now try something else.`);
}

/* ---- the AI ---- */

function watch() {
  if (watching()) pauseAI();
  else {
    const keeps = count.own && (!ai || ai.over);
    if (ai && !ai.over) {  // go on from where it was
      node = ai.at.node;
      game.timeline.goTo(ai.at);
    } else {
      newFloor();
      const run = newRun(root), floor = Number($("floor").value);
      const rule = $("rule").value, seed = Number($("seed").value);
      ai = {run, over: false, play: search(game, run, rule, seed, BUDGET[floor])};
    }
    settle();
    mode = "watching";
    view.show(root, node);
    showButtons();
    say(aiPlays() + (keeps ? " Your own game is kept." : ""));
    // On phones the buttons make room for the tree.
    if ($("pad").offsetParent) $("screen").scrollIntoView({block: "nearest"});
    else $("game").scrollIntoView();
  }
}

/* Let the AI play one frame. Returns whether it goes on playing right away. */
function watchFrame(draw, aloud) {
  const {run} = ai, before = {falls: run.falls, moves: run.moves, best: run.best};
  const {value, done} = ai.play.next();
  count.falls += run.falls - before.falls;
  count.moves += run.moves - before.moves;
  count.best = Math.max(count.best, run.best);
  const newest = run.nodes.at(-1);
  if (newest !== node && newest.time === game.timeline.time
      && newest.stretch === game.timeline.stretch) view.show(root, node = newest);
  if (done) return finish();
  if (typeof value === "number") {
    runFrame(value, draw, aloud);
    return true;
  }
  count.rewinds++;
  goBack(value);
  return mode === "watching";
}

/* Show a rewind of the AI: back to where both routes part, then to the moment. */
function goBack(to) {
  const speed = Number($("speed").value), from = game.timeline.time;
  const steps = calm.matches || !speed ? 0 : {1: 40, 4: 20, 16: 5}[speed];
  const mine = new Set();
  for (let n = node; n; n = n.parent) mine.add(n);
  let fork = to;
  while (!mine.has(fork)) fork = fork.parent;
  const times = [];
  for (let i = 1; i < steps; i++)
    times.push(Math.round(from + (fork.time - from) * i / steps));
  backwards = {to, times};
  mode = "going-back";
  if (node.kind === "fell") say("Fell. The AI rewinds.", false);
  else say("The AI goes to another saved moment.", false);
  if (!times.length) goBackFrame();
}
function goBackFrame() {
  const {to, times} = backwards;
  if (times.length) return goBackTo(times.shift());
  backwards = null;
  node = to;
  game.timeline.goTo(to);
  view.show(root, node);
  mode = "watching";
  say(aiPlays(), false);
}

function finish() {
  const {run} = ai;
  ai.over = true;
  mode = "still";
  redraw();
  say(`${run.won ? "The AI cleared the floor" : "The AI ran out of time"} after `
    + `${several(run.moves, "random move")}, ${several(run.falls, "fall")} and `
    + `${several(run.rewinds, "rewind")} (${duration(run.spent)} of play).`);
  showButtons();
  return false;
}

/* ---- the clock ---- */

function tick(now) {
  requestAnimationFrame(tick);
  due += Math.min(now - last, 100) * FRAMES_PER_SECOND / 1000;
  last = now;
  const frames = Math.floor(due);
  due -= frames;
  if (mode === "rewinding" && frames) rewindBy(frames);
  else if (mode === "going-back") goBackFrame();
  else if (mode === "playing")
    for (let i = 1; i <= frames && mode === "playing"; i++) playFrame(i === frames);
  else if (mode === "watching") {
    const speed = Number($("speed").value);
    if (speed) {
      for (let i = 1, n = frames * speed; i <= n && watchFrame(i === n, speed === 1); i++);
    } else {
      const end = performance.now() + 12;
      while (performance.now() < end && watchFrame(false));
      if (mode === "watching") watchFrame(true);
    }
  }
  showPicture();
  showDirection(now);
  showCounts();
  const {moved} = view;
  view.draw();
  if (moved) {
    showSize();
    showShades();
    $("empty").hidden = root.kids.length > 0;
  }
}

/* ---- keys, fingers and forms ---- */

function press(name) {
  if (held.has(name)) return;
  held.add(name);
  if (name === "rewind") return startRewind();
  if (name === "a") jumpNext = false;
  if (mode === "rewinding") return;
  if (name === "a" && mode !== "playing") return showJump();
  if (node.kind === "won") {
    say("This floor is cleared. Rewind, pick a square in the tree, or choose another layout.");
    return;
  }
  pauseAI();
  if (mode === "still") settle();
  mode = "playing";
  asked ||= name !== "a";
  showJump();
  showButtons();
}
function release(name) {
  if (!held.delete(name)) return;
  if (name === "rewind") stopRewind();
  else if (name !== "a") jumpNext = false;
  showJump();
}
function releaseAll() {
  for (const name of [...held]) release(name);
}
function showJump() {
  document.querySelector("[data-hold=a]")
    .setAttribute("aria-pressed", jumpNext || held.has("a"));
}

const KEYS = {
  ArrowRight: "right", ArrowLeft: "left", ArrowUp: "up", ArrowDown: "down",
  KeyD: "right", KeyA: "left", KeyW: "up", KeyS: "down",
  KeyX: "a", Space: "a", KeyR: "rewind", Backspace: "rewind",
};
/* Arrows and Space also scroll the page. They do that when there is something to scroll
   and the game is out of sight, or the last click was outside the parts that play it. */
let clickedAway = false;
function scrollsPage({code, target}) {
  if (!/^(Arrow|Space)/.test(code) || target.closest?.(".game, .ai")) return false;
  const {top, bottom} = $("screen").getBoundingClientRect(), half = (bottom - top) / 2;
  const hidden = bottom < half || top > innerHeight - half;
  return document.documentElement.scrollHeight > innerHeight && (hidden || clickedAway);
}
/* After a mouse or finger has chosen something, the keys belong to the game again. Who
   uses the keyboard stays where they are. */
let byPointer = false;
addEventListener("pointerdown", ({target}) => {
  byPointer = true;
  clickedAway = !target.closest?.(".game, .ai, .stage");
}, true);
addEventListener("keydown", () => { byPointer = false; }, true);
function toGame() {
  if (byPointer) $("screen").focus({preventScroll: true});
}

addEventListener("keydown", event => {
  const name = KEYS[event.code], {target} = event;
  if (!name || !game || event.ctrlKey || event.metaKey || event.altKey) return;
  if (scrollsPage(event)) return;
  if (event.defaultPrevented || target.closest?.("select, input")) return;
  if (event.code === "Space" && target.closest?.("button, a")) return;
  event.preventDefault();
  press(name);
});
addEventListener("keyup", event => {
  if (KEYS[event.code]) release(KEYS[event.code]);
});
addEventListener("blur", releaseAll);
$("tree").addEventListener("keydown", event => {
  if (event.key !== "Enter" && event.key !== "Escape") return;
  event.preventDefault();
  $("screen").focus({preventScroll: true});
});

for (const button of document.querySelectorAll("[data-hold]")) {
  const name = button.dataset.hold;
  let since = 0, alone = false, pressed = false;
  const down = () => {
    pressed = true;
    [since, alone] = [performance.now(), !jumpNext];
    press(name);
    button.classList.add("on");
  };
  const up = () => {
    button.classList.remove("on");
    if (!pressed) return;
    pressed = false;
    const used = [...held].some(other => other !== "a" && other !== "rewind");
    release(name);
    // A short tap on Jump waits for the direction; a second tap takes it back.
    if (name === "a") jumpNext = alone && !used && performance.now() - since < 400;
    showJump();
  };
  button.addEventListener("pointerdown", event => {
    if (event.button) return;
    button.setPointerCapture(event.pointerId);
    down();
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
    button.addEventListener(type, up);
  button.addEventListener("contextmenu", event => event.preventDefault());
  button.addEventListener("keydown", event => {
    if (!event.repeat && (event.key === "Enter" || event.key === " ")) down();
  });
  button.addEventListener("keyup", event => {
    if (event.key === "Enter" || event.key === " ") up();
  });
  button.addEventListener("blur", up);
}

$("ai").addEventListener("submit", event => {
  event.preventDefault();
  watch();
  // Otherwise the arrow that takes over would change the number that was typed.
  if (document.activeElement === $("seed")) $("screen").focus({preventScroll: true});
  toGame();
});
async function switchSound() {
  try {
    await sound.toggle();
    say(sound.on ? "Sound is on. The AI is only heard at speed 1×." : "Sound is off.");
  } catch (error) {
    say(`Sound does not work here (${error.message}).`);
  }
  write("sound", `Sound: ${sound.on ? "on" : "off"}`);
}
function newRule() {
  // Another rule is another search, so do not go on with the old one.
  const stopped = watching();
  pauseAI();
  if (ai) ai.over = true;
  if (stopped) say("The AI has stopped. Watch it again to see the new rule.");
  showButtons();
}
for (const [id, type, act] of [
  ["restart", "click", () => jump(root)], ["sound", "click", switchSound],
  ["other", "click", otherLayout], ["mine", "click", backToMine],
  ["floor", "change", () => newFloor()], ["seed", "change", () => newFloor()],
  ["rule", "change", newRule], ["speed", "change", () => {}],
]) $(id).addEventListener(type, () => {
  act();
  toGame();
});

/* ---- start ---- */

FLOORS.forEach((name, i) => $("floor").add(new Option(name, i, i === 2, i === 2)));
function legend() {
  const style = getComputedStyle(document.documentElement);
  const colours = Object.fromEntries(["ink", "faint", "paper"]
    .map(name => [name, style.getPropertyValue(name === "paper" ? "--raised" : `--${name}`)]));
  for (const item of document.querySelectorAll("[data-mark]")) {
    const old = item.querySelector("canvas"), canvas = document.createElement("canvas");
    canvas.width = canvas.height = 40;
    canvas.ariaHidden = "true";
    const c = canvas.getContext("2d");
    c.scale(2, 2);
    mark(c, 10, 10, item.dataset.mark, item.className === "route", colours);
    old ? old.replaceWith(canvas) : item.prepend(canvas);
  }
}
legend();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", legend);

async function bytes(path) {
  const answer = await fetch(new URL(path, import.meta.url));
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return new Uint8Array(await answer.arrayBuffer());
}
try {
  let code;
  [code, rom] = await Promise.all(
    [bytes("rewind_gb.wasm"), bytes("../roms/libbet/libbet.gb")]);
  wasm = await WebAssembly.compile(code);
  newFloor();
  for (const control of document.querySelectorAll("button, select, input"))
    control.disabled = false;
  requestAnimationFrame(now => { last = now; tick(now); });
} catch (error) {
  say(`The game could not be loaded (${error.message}).`);
}
