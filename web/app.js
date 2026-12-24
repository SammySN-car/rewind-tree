/* The page: input, pacing, and what is said about the game. */

import {BUTTON, FLOORS, FRAMES_PER_SECOND, Game, SCREEN, Timeline, addNode, firstNode}
  from "./game.js";
import {newRun, search} from "./search.js";
import {RATE, Sound, turnRound} from "./sound.js";
import {TreeView, mark} from "./tree.js";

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
let count;                 // moves, falls, rewinds and best score of everything played
let mode = "still";        // still, playing, rewinding, watching or going-back
let ai = null;             // the AI's search: {run, play, at, over}
let backwards = null;      // the AI's rewind while it is shown: {to, times}
let idle = 0, ready = 0, inHole = false;
let shown = null, last = 0, due = 0, speedUp = 0;
let reversible;            // sound made for the rewind under way, see `soundSince`
const held = new Set();    // names from BUTTON, and "rewind"
let jumpNext = false;      // Jump was tapped: the next direction jumps

const sound = new Sound();
const view = new TreeView($("tree"), $("branches"), (chosen, how) => {
  jump(chosen);
  if (how === "click") $("screen").focus({preventScroll: true});
});

/* ---- words ---- */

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
  if ($("status").textContent !== text) $("status").textContent = text;
  if (aloud) $("live").textContent = text;
}
function showFacts() {
  const {frames, bytes} = Timeline.size([...view.nodes, game.timeline.here()]);
  $("moves").textContent = count.moves.toLocaleString("en");
  $("falls").textContent = count.falls;
  $("rewinds").textContent = count.rewinds;
  $("best").textContent = `${count.best} of ${game.maxScore}`;
  $("played").textContent = duration(frames);
  $("memory").textContent = `${Math.round(bytes / 1024).toLocaleString("en")} KB`;
}
function showButtons() {
  const watching = mode === "watching" || mode === "going-back";
  $("watch").textContent = watching ? "Pause the AI"
    : ai && !ai.over ? "Let the AI go on" : "Watch the AI";
}

/* ---- the picture ---- */

const paint = $("screen").getContext("2d");
const image = paint.createImageData(...SCREEN);
const pixels = new Uint32Array(image.data.buffer);
const SHADES = [0xFFFFFFFF, 0xFFAAAAAA, 0xFF555555, 0xFF000000];
function showPicture() {
  const {picture} = game.timeline;
  if (picture === shown) return;
  shown = picture;
  for (let i = 0; i < pixels.length; i++) pixels[i] = SHADES[picture[i]];
  paint.putImageData(image, 0, 0);
}

/* ---- floors and moments ---- */

function newFloor() {
  const seed = Math.max(0, Math.min(999, Math.trunc(Number($("seed").value)) || 0));
  $("seed").value = seed;
  game = new Game(wasm, rom, Number($("floor").value), seed);
  root = node = firstNode(game);
  count = {moves: 0, falls: 0, rewinds: 0, best: 0};
  ai = null;
  settle();
  mode = "still";
  view.show(root, root);
  say(`A ${FLOORS[$("floor").value]} floor. Press an arrow to roll, or watch the AI.`);
  showButtons();
}

/* Forget half-finished moves: this is where the next one starts from. */
function settle() {
  idle = ready = 0;
  inHole = false;
  backwards = null;
  speedUp = 0;
}

function pauseAI() {
  if (mode !== "watching" && mode !== "going-back") return;
  // A rewind being shown is finished first, so that the search continues from there.
  if (backwards) {
    game.timeline.goTo(node = backwards.to);
    backwards = null;
    view.show(root, node);
  }
  ai.at = {...game.timeline.here(), node};
  mode = "still";
}

function jump(chosen) {
  pauseAI();
  settle();
  mode = "still";
  node = chosen;
  game.timeline.goTo(chosen);
  view.show(root, node);
  say(`${describe(chosen)} ${chosen.kind === "won" ? "" : "Play on from here if you like."}`);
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
  runFrame(bits, draw, true);
  idle = bits ? 0 : idle + 1;
  if (game.left) {
    grow("won");
    mode = "still";
    say(`Floor cleared in ${several(node.depth, "move")}, with ${several(count.falls, "fall")}`
      + ` and ${several(count.rewinds, "rewind")} on the way.`);
    return;
  }
  const {x, y} = game.look();
  const elsewhere = x !== node.x || y !== node.y;
  inHole ||= elsewhere && game.onHole;
  ready = game.still ? ready + 1 : 0;
  if (ready >= 2 && (elsewhere || inHole)) {
    grow(inHole ? "fell" : "moved");
    say(inHole ? "You fell through a trap door. Hold Rewind (R) to take it back, or play on."
      : describe(node));
    inHole = false;
  } else if (ready >= 2 && idle > REST) mode = "still";
}
function grow(kind) {
  node = addNode(game, node, kind);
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
  if (mode === "rewinding" || game.timeline.time === 0) return;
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
  if (mode === "watching" || mode === "going-back") pauseAI();
  else {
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
  }
  if (mode === "watching") $("screen").scrollIntoView({block: "nearest"});
  say(mode === "watching" ? "The AI is playing. Press an arrow to take over."
    : "The AI is waiting. Play on from here, or let it go on.");
  view.show(root, node);
  showButtons();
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
  say("The AI is playing. Press an arrow to take over.", false);
}

function finish() {
  const {run} = ai;
  ai.over = true;
  mode = "still";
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
  $("badge").hidden = mode !== "rewinding" && mode !== "going-back";
  showPicture();
  if (view.moved) {
    view.draw();
    showFacts();
    $("empty").hidden = root.kids.length > 0;
  } else view.draw();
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
addEventListener("keydown", event => {
  const name = KEYS[event.code], {target} = event;
  if (!name || !game || event.ctrlKey || event.metaKey || event.altKey) return;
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
  let since = 0, alone = false;
  const down = () => {
    if (!game) return;
    [since, alone] = [performance.now(), !jumpNext];
    press(name);
    button.classList.add("on");
  };
  const up = () => {
    button.classList.remove("on");
    if (!held.has(name)) return;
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
  button.addEventListener("keyup", up);
  button.addEventListener("blur", up);
}

$("ai").addEventListener("submit", event => {
  event.preventDefault();
  watch();
});
$("restart").addEventListener("click", () => game && jump(root));
$("sound").addEventListener("click", async () => {
  try {
    await sound.toggle();
    say(sound.on ? "Sound is on. The AI is only heard at speed 1×." : "Sound is off.");
  } catch (error) {
    say(`Sound does not work here (${error.message}).`);
  }
  $("sound").textContent = `Sound: ${sound.on ? "on" : "off"}`;
});
$("floor").addEventListener("change", newFloor);
$("seed").addEventListener("change", newFloor);
$("rule").addEventListener("change", () => {
  // Another rule is another search, so do not go on with the old one.
  pauseAI();
  if (ai) ai.over = true;
  showButtons();
});
$("other").addEventListener("click", () => {
  $("seed").value = Math.floor(Math.random() * 1000);
  newFloor();
});

/* ---- start ---- */

FLOORS.forEach((name, i) => $("floor").add(new Option(name, i, i === 2, i === 2)));
function legend() {
  const style = getComputedStyle(document.documentElement);
  const colours = Object.fromEntries(["ink", "faint", "paper"]
    .map(name => [name, style.getPropertyValue(`--${name}`)]));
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
  $("watch").disabled = false;
  requestAnimationFrame(now => { last = now; tick(now); });
} catch (error) {
  say(`The game could not be loaded (${error.message}).`);
}
