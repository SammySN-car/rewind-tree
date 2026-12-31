/* The player: the game that is open, what its engine says about it, and everything that
   can be done to it. Two pages share this: one whose engine is a program on the same
   computer, and one whose engine runs in the browser. */

import {dress} from "./console.js";
import {Input, keyName} from "./input.js";
import {Link} from "./link.js";
import {Screen} from "./screen.js";
import {changeFriendKey, changeKey, FIRST_KEYS, firstKeys, friendKeysOf, keep, keysOf, settings,
  uses} from "./settings.js";
import {Sound} from "./sound.js";
import {DIALOGS, ICONS, PLAY} from "./stage.js";
import {Tape} from "./tape.js";
import {Wake} from "./wake.js";

const $ = id => document.getElementById(id);
const say = text => { $("live").textContent = text; };
const write = (element, text) => {
  if (element.textContent !== text) element.textContent = text;
};
const clock = seconds => {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

document.body.insertAdjacentHTML("afterbegin", ICONS);
$("play").innerHTML = PLAY;
$("live").insertAdjacentHTML("beforebegin", DIALOGS);

const coarse = matchMedia("(pointer: coarse)");
let link = null;          // the connection of the game that is open
let live = false;         // it answers
let fps = 60, system = "GBA", buttons = {};
const BEGINNING = {paused: false, speed: 1, frame: 0, oldest: 0, newest: 0};
let state = {...BEGINNING};
let back = 0;             // since when time runs backwards, or 0
let pausedFor = new Set();  // reasons of the page to pause: a dialog, a hidden tab
let toldUndone = false;
let startTimer = 0;

const sound = new Sound(asleep => {
  $("sound").classList.toggle("asleep", asleep);
  const hint = `${coarse.matches ? "Tap" : "Click"} anywhere to hear the game.`;
  const now = $("note").hidden ? "" : $("note").textContent;
  // It comes just after "You go on where you stopped", which must be read, too.
  if (asleep && live && !now.includes(hint)) note(`${now} ${hint}`.trim(), hint);
});
const screen = new Screen($("screens"), $("upper"), $("lower"), $("stage"));
const wake = new Wake($("wake"), $("screens"));
const tape = new Tape($("tape"), seek, () => $("screens").focus());
const input = new Input((held, friend) =>
  tell({type: "keys", held, ...input.together && {friend}}), act);
input.screen($("pads"), $("cross"));
input.hold($("rewind"), "rewind", true);
screen.onTouch(at => tell({type: "touch", x: at?.x ?? null, ...at && {y: at.y}}));

function tell(message) { if (live) link.send(message); }

/* ---- opening and closing ---- */

let words = () => [], save = null, listSaves = null, meetFriend = null, does = {};
/* `connect` returns a channel to an engine, or a promise of one, see `link.js`. With
   `again` a cut channel is opened again. `messages` replaces some of MESSAGES below, and
   `ready` is called whenever the game has started. `exportSave` gives the visitor the save
   as a file, and returns what to say about it. `saves` returns the game's own saves, the
   newest first, as {n, when, unfinished}, or a promise of them. `far` invites a friend over the
   internet, on a page that can do that. `does` tells what the buttons do in this game, as in
   {a: "jump"}, and with `main` which one Space presses, if it is not the console's usual one.
   Where that is two at once, `both` tells what they do. */
export function openGame({connect, again = false, messages = {}, ready: whenReady, exportSave,
  saves, far: invitation = null, does: actions = {}}) {
  link?.leave();
  started = false;
  words = name => messages[name] ?? MESSAGES[name];
  $("play").hidden = false;
  delete $("play").dataset.system;   // until the game is there, its screen stays empty
  document.title = "Starting…";
  write($("title"), "");
  forget();
  [state, told] = [{...BEGINNING}, null];   // the game before may have been left in a pause
  $("message").hidden = $("alarm").hidden = true;
  [save, listSaves, meetFriend, does] = [exportSave, saves, invitation, actions];
  showFar(0);
  link = new Link(connect, again, {picture: data => screen.take(data),
    sound: data => sound.take(data), state: showState,
    ready(message) { ready(message); whenReady?.(message); }, status, thumb, moments,
    note: hear, progress});
  $("screens").focus({preventScroll: true});
}
/* Returns whether there was a game. */
export function closeGame() {
  const was = !!link;
  link?.leave();
  link = null;
  forget();
  sound.stop();
  if (document.fullscreenElement) document.exitFullscreen();
  for (const dialog of document.querySelectorAll("#settings, #restarting")) dialog.close();
  $("play").hidden = $("alarm").hidden = true;
  return was;
}
/* Nothing of the last connection may go on. */
function forget() {
  clearTimeout(startTimer);
  startTimer = 0;
  live = false;   // first, as whoever still holds a key would let go of it in a game that is gone
  input.letGo();
  screen.letGo();
  $("rewind").classList.remove("on");
  back = 0;
  pausedFor.clear();
  showDirection();
  $("note").hidden = true;
  teachKeys(false);
  $("moments").hidden = true;
  $("show-moments").ariaExpanded = "false";
  stayAwake();
}

/* ---- what the server says ---- */

let started = false;     // the game that is open has run, so an error has stopped it
function ready(message) {
  live = started = true;
  ({fps, system} = message);
  buttons = message.buttons ?? BUTTONS[system];
  input.system = system;
  input.main = mainOf(message.main);
  uses(system, Object.keys(buttons));
  showFar(message.online ?? 0);
  meet(message);
  $("ai").hidden = !message.ai;
  showButtons();
  teachKeys(!coarse.matches && !settings.seen.includes(taughtAs()));
  const {width, height, title} = message;
  screen.open(width, height, system, message.plain);
  tape.open(fps, width, height, system === "DS");
  moments.shown = null;
  write($("title"), title);
  document.title = title;
  $("play").dataset.system = system;
  $("screens-of").hidden = system !== "DS";
  sound.cut();
  tell({type: "sound", on: settings.sound});
  if (document.hidden) pauseFor("hidden", true);
  if (message.resumed) note("You go on where you stopped. You can rewind as far as this point.");
  $("alarm").hidden ||= !$("alarm-restore").hidden;   // an offer of the time before
  offered = message.unfinished;
  sameNews = !!offered;
  if (offered) offer(offered);
}
let offered = null;     // when the save was made that the game was at as the player stopped
let sameNews = false;   // the engine's next note says the same as the offer
async function offer(when) {
  const from = link, list = await Promise.resolve(listSaves?.()).catch(() => null);
  if (from !== link || offered !== when || !$("alarm").hidden) return;
  const first = list?.length && list.every(({n}) => n === UNFINISHED);
  alarm({restore: true, text: "The player was stopped last time while the game was saving, or "
    + `right after it (${whenText(when)}). That save may be only half done, so you go on from `
    + "before it. You can try it: " + (first ? "if it does not work, the game starts without a "
      + "save, as there is none from before."
      : "the save from before stays in Moments, under Older saves.")});
}
function hear(message) {
  if (message.stay) return alarm(message);
  // The engine could write the save after all, so the alarm about it is over.
  if (/save .* is stored now/.test(message.text) && $("alarm-restore").hidden) closeAlarm();
  if (!sameNews) note(message.text);
  sameNews = false;
}
function status(message) {
  state = message;
  // One that was sent before the engine heard of a pause does not count for that.
  if (told && performance.now() - told.at < 300) state.paused = told.on;
  tape.range(message.oldest, message.newest);
  if (!tape.frame || (message.paused && !screen.waiting.length)) tape.at(message.frame);
  showStatus();
}
function thumb({frame, png}) {
  tape.add(frame, png);
  tape.dirty = true;
}
let noteTimer = 0;
export function note(text, news = text) {
  write($("note"), text);
  $("note").hidden = false;
  say(news);
  clearTimeout(noteTimer);
  const time = Math.min(8000, Math.max(3500, 70 * text.length));   // to read it
  noteTimer = setTimeout(() => { $("note").hidden = true; }, time);
}

/* Something went wrong that somebody must know, such as a save that could not be written. */
function alarm({text, save: offer, restore = false}) {
  write($("alarm").querySelector("p"), text);
  $("alarm-save").hidden = !offer || !save;
  $("alarm-restore").hidden = !restore;
  $("alarm").hidden = false;
}
function closeAlarm() {
  const focused = $("alarm").contains(document.activeElement);
  $("alarm").hidden = true;
  if (focused) $("screens").focus();
}
$("alarm-close").addEventListener("click", closeAlarm);
const UNFINISHED = 4;   // the number of the save that was not known to be whole
$("alarm-restore").addEventListener("click", () => {
  tell({type: "restore", n: UNFINISHED});
  sound.cut();
  closeAlarm();
});
for (const id of ["alarm-save", "save-now"])
  $(id).addEventListener("click", async () => note(await save()));

/* The big message over the picture, for everything that stops the game. */
const MESSAGES = {
  connecting: ["Starting the game…", "", ""],
  lost: ["The connection was cut", "Trying to get it back…", ""],
  gone: ["The player program has stopped",
    "Your game was saved. Start the program again on this computer, then go on here.",
    "Try again"],
  closed: ["The game is open somewhere else", "", "Play here"],
  ended: ["The game was closed", "", "Open it again"],
  error: ["The game had to stop", "", "Try again"],
  unstarted: ["The game could not start", "", "Try again"],
};
function showState(name, text = "", offer = false) {
  // The same message comes when another window took the game, and when it was just closed.
  if (name === "closed" && /player was closed/i.test(text)) [name, text] = ["gone", ""];
  else if (name === "closed" && text && !/another|elsewhere/i.test(text)) name = "ended";
  if (name === "error" && !started) name = "unstarted";
  clearTimeout(startTimer);
  startTimer = 0;
  if (name !== "live" && live) {
    const {frame} = state;
    forget();
    state.frame = frame;
  }
  const show = () => {
    $("message").hidden = name === "live";
    $("play").classList.toggle("stopped", name !== "live");
    if (name === "live") return;
    const [title, usual, again] = words(name);
    $("message").querySelector("h2").textContent = title;
    $("message").querySelector("p").textContent = text || usual;
    $("message").querySelector(".row").hidden = !again;
    $("progress").hidden = true;
    $("again").hidden = false;
    $("save-now").hidden = !offer || !save;
    $("again").textContent = again;
    write($("back"), "Back to your games");
    if (again) $("again").focus();
  };
  // Most games start at once; a message for a moment would only flicker.
  if (name === "connecting") {
    $("message").hidden = true;
    latest = null;
    startTimer = setTimeout(() => {
      startTimer = 0;
      if (latest) showProgress();
      else show();
    }, 500);
  } else show();
}
/* What happens before a game is ready, if that takes a while. */
let latest = null;
function progress(message) {
  if (live) return;
  latest = message;
  if (!startTimer) showProgress();
}
function showProgress() {
  const {text, part} = latest;
  $("message").hidden = false;
  $("play").classList.add("stopped");
  write($("message").querySelector("h2"), words("connecting")[0]);
  write($("message").querySelector("p"), text ?? "");
  $("message").querySelector(".row").hidden = false;
  $("again").hidden = $("save-now").hidden = true;
  write($("back"), "Cancel");
  const bar = $("progress");
  bar.hidden = part === null || part === undefined;
  if (!bar.hidden) bar.value = part;
}
$("again").addEventListener("click", () => {
  link.again();
  $("screens").focus();
});

/* ---- time ---- */

let asked = null, pending = null, askTimer = 0;
/* While a hand moves, only ask for a new moment when the last one is there. */
function seek(frame) {
  pending = frame;
  if (asked === null) ask();
}
function ask() {
  clearTimeout(askTimer);
  if ((asked = pending) === null) return;
  pending = null;
  told = null;
  pausedFor.clear();        // it stays there until somebody plays on
  tell({type: "seek", frame: asked});
  sound.cut();
  askTimer = setTimeout(ask, 250);
}

function act(name, on) {
  if (far && !/^(pause|full)$/.test(name)) {
    if (on && live) note("In a game over the internet, only both of you can go back, with the button below.");
    return;
  }
  if (name === "rewind") {
    if (!live) return;
    $("rewind").classList.toggle("on", on);
    back = on ? performance.now() : 0;
    if (on) pausedFor.clear();
    told = null;
    tell({type: "rewind", on});
    sound.cut();
    showDirection();
    if (!on) say(`You are ${clock((state.newest - screen.frame) / fps)} back. Play on.`);
  } else if (name === "fast") {
    if (on) act.usual = state.speed;
    speed(on ? 4 : act.usual ?? 1);
  } else if (!on) return;
  else if (name === "pause") pause();
  else if (name === "keep") keepMoment();
  else if (name === "full") fullScreen();
}
function pause() {
  if (!live) return;
  pausedFor.clear();
  const on = !state.paused;
  setPaused(on);
  sound.cut();
  if (on) input.letGo();
}
let told = null;   // what was said last about a pause, and when
function setPaused(on) {
  tell({type: "pause", on});
  told = {on, at: performance.now()};
  state.paused = on;
  showStatus();
}
/* The page itself pauses, and plays on when the last reason is gone, but only if the game
   was running before. */
function pauseFor(reason, on) {
  if (on) {
    if (!live || (state.paused && !pausedFor.size)) return;
    pausedFor.add(reason);
    setPaused(true);
  } else if (pausedFor.delete(reason) && !pausedFor.size) {
    setPaused(false);
    sound.cut();
  }
}
function speed(value) {
  tell({type: "speed", value});
  state.speed = value;
  if (system === "DS" && value > 1) note(`Up to ${value}×, as fast as this device can play it.`);
  sound.cut();
  showStatus();
}
/* The engine says when it is kept. */
const keepMoment = () => tell({type: "moment", do: "save"});

/* The whole field turns while time runs backwards. */
function showDirection() {
  const on = back > 0;
  if ($("badge").hidden !== on) return;
  $("badge").hidden = !on;
  $("play").classList.toggle("back", on);
  tape.dirty = true;
  if (on) $("paused").hidden = true;
  else wake.end();
}

const barDone = $("bar-done"), barAt = $("bar-at");
function showTime() {
  const {oldest, newest} = tape, at = tape.wanted();
  const all = Math.max(1, newest - oldest), ago = (newest - at) / fps;
  const part = Math.max(0, Math.min(1, (at - oldest) / all));
  barDone.style.transform = `scaleX(${part})`;
  barAt.style.left = `${100 * part}%`;
  write($("reach"), clock(all / fps));
  write($("ago"), ago < 1 ? "now" : `${clock(ago)} back`);
  const {canvas} = tape;
  canvas.ariaValueMax = Math.round(all / fps);
  canvas.ariaValueNow = Math.round((at - oldest) / fps);
  canvas.ariaValueText = ago < 1 ? "now" : `${clock(ago)} ago`;
}
function showStatus() {
  const {paused, speed} = state, ago = (tape.newest - tape.wanted()) / fps;
  const button = $("pause");
  button.classList.toggle("now", paused);
  button.querySelector("use").setAttribute("href", paused ? "#i-play" : "#i-pause");
  write(button.querySelector("span"), paused ? "Play" : "Pause");
  $("ai").ariaPressed = String(!!state.ai);
  $("ai").classList.toggle("now", !!state.ai);
  write($("ai").querySelector("span"), state.ai ? "Stop the AI" : "Let the AI play");
  showSecond();
  showHint();
  const why = WAITING[state.waiting];
  $("paused").hidden = !(paused || why) || back > 0;
  write($("paused").querySelector("span"), !paused ? why ?? ""
    : ago < 1 ? "Paused" : `${clock(ago)} back`);
  if (far) write($("far-line"), `You are player ${far}.${state.delay
    ? ` Buttons count after ${state.delay} ms.` : ""}`);
  $("play").classList.toggle("undone", paused && ago >= 1);
  if (paused && ago >= 1 && !toldUndone) {
    toldUndone = true;
    note("Play on from here, and what is blue in the strip is dropped.");
  }
  for (const one of document.querySelectorAll("[data-speed]"))
    one.ariaPressed = String(Number(one.dataset.speed) === speed);
  stayAwake();
}
/* The display stays on while a game runs, as nobody may touch it for a while. */
let lock = null;
async function stayAwake() {
  const wanted = () => live && !state.paused && !document.hidden;
  if (wanted() && !lock && navigator.wakeLock) {
    lock = "asked";
    try {
      const got = await navigator.wakeLock.request("screen");
      got.addEventListener("release", () => { lock = null; });
      lock = got;
      if (!wanted()) got.release();
    } catch {   // a low battery, for example: then the display may go off
      setTimeout(() => { lock = null; }, 30_000);
      return;
    }
  }
  if (!wanted() && lock?.release) lock.release();
}

/* The thin bar is the whole history. */
{
  const bar = $("bar");
  let id = null;
  const go = ({clientX}) => {
    const box = bar.getBoundingClientRect();
    const part = Math.max(0, Math.min(1, (clientX - box.x) / box.width));
    tape.go(tape.oldest + part * (tape.newest - tape.oldest), false);
  };
  bar.addEventListener("pointerdown", event => {
    if (event.button) return;
    event.preventDefault();
    bar.setPointerCapture(id = event.pointerId);
    go(event);
  });
  bar.addEventListener("pointermove", event => event.pointerId === id && go(event));
  for (const type of ["pointerup", "pointercancel"])
    bar.addEventListener(type, () => { id = null; });
}

/* ---- saved moments ---- */

function moments({list}) {
  tape.moments = list.map(({frame}) => frame);
  tape.dirty = true;
  write($("show-moments").querySelector("span"),
    list.length ? `Moments (${list.length})` : "Moments");
  $("no-moments").hidden = list.length > 0;
  // A list that is the same stays as it is, with the place and question somebody is at.
  const now = JSON.stringify(list);
  if (now === moments.shown) return;
  moments.shown = now;
  const focused = document.activeElement?.closest?.("#moment-list");
  $("moment-list").replaceChildren(...list.toSorted((a, b) => b.n - a.n).map(row));
  if (focused) ($("moment-list").querySelector("button") ?? $("hide-moments")).focus();
}
function row({n, when, picture, auto}) {
  const item = document.createElement("li");
  item.innerHTML = `<button class="go"><img alt="" loading="lazy"><span></span></button>
    <button class="button bare">Delete</button>`;
  const [go, drop] = item.querySelectorAll("button"), text = whenText(when);
  go.querySelector("img").src = picture;
  go.querySelector("span").textContent = auto ? `${text}, by itself` : text;
  go.setAttribute("aria-label", `Go to the moment of ${text}`);
  drop.setAttribute("aria-label", `Delete the moment of ${text}`);
  go.addEventListener("click", () => {
    tell({type: "moment", do: "load", n});
    sound.cut();
    showMoments(false);
  });
  drop.addEventListener("click", () => {
    if (sure(drop, "Really?")) tell({type: "moment", do: "delete", n});
  });
  return item;
}
/* The game's own saves from before the last one, for somebody who has saved by mistake. */
async function showSaves() {
  $("older-saves").hidden = true;
  $("older-saves").open = false;
  const from = link, all = await Promise.resolve(listSaves?.()).catch(() => null) ?? [];
  const list = all.filter(({n}) => n > 0);   // 0 is the one that the game starts from
  if (from !== link || !list.length) return;
  $("older-saves").hidden = false;
  const times = list.map(({when}) => when && whenText(when));
  $("save-list").replaceChildren(...list.map(({n, when, unfinished}) => {
    const item = document.createElement("li"), name = document.createElement("span");
    const back = Object.assign(document.createElement("button"),
      {className: "button bare", textContent: "Go back to it"});
    // Seconds only where two were made in the same minute.
    const twice = when && times.filter(time => time === whenText(when)).length > 1;
    const time = when ? whenText(when, twice) : "not stored yet";
    name.textContent = unfinished ? `${time}. Unfinished: the game was still saving.` : time;
    back.setAttribute("aria-label", `Go back to the save of ${name.textContent}`);
    back.addEventListener("click", () => {
      if (!sure(back, "Really?")) return;
      tell({type: "restore", n, when});   // the numbers change when the game saves meanwhile
      sound.cut();
      showMoments(false);
    });
    item.append(name, back);
    return item;
  }));
}
/* Buttons that cannot be undone ask in their own place. True the second time. */
function sure(button, question) {
  if (button.classList.contains("sure")) return true;
  const {textContent, ariaLabel} = button;
  button.classList.add("sure");
  button.textContent = question;
  button.ariaLabel = `${question} ${ariaLabel}`;
  setTimeout(() => {
    button.classList.remove("sure");
    Object.assign(button, {textContent, ariaLabel});
  }, 4000);
  return false;
}
function whenText(when, seconds = false) {
  const date = new Date(when), today = date.toDateString() === new Date().toDateString();
  const time = date.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit",
    ...seconds && {second: "2-digit"}});
  return today ? `Today, ${time}`
    : `${date.toLocaleDateString("en-GB", {day: "numeric", month: "short"})}, ${time}`;
}
function showMoments(on) {
  if (on) showSaves();
  $("moments").hidden = !on;
  $("show-moments").ariaExpanded = String(on);
  if (on) $("hide-moments").focus();
  else $("screens").focus();
}
$("show-moments").addEventListener("click", event => {
  showMoments($("moments").hidden);
  // The game goes on beside the list, so with a mouse the keys stay with it.
  if (event.detail) $("screens").focus({preventScroll: true});
});
$("hide-moments").addEventListener("click", () => showMoments(false));
$("moments").addEventListener("keydown", event => {
  if (event.key === "Escape") showMoments(false);
});

/* ---- sound, full screen, restart ---- */

function showSound() {
  $("sound").ariaPressed = String(settings.sound);
  $("sound").querySelector("use").setAttribute("href", settings.sound ? "#i-sound" : "#i-mute");
  $("volume").value = settings.volume;
  $("volume").style.setProperty("--part", settings.sound ? settings.volume / 100 : 0);
  sound.set(settings.sound, settings.volume / 100);
}
$("sound").addEventListener("click", () => {
  keep({sound: !settings.sound, volume: settings.volume || 50});
  tell({type: "sound", on: settings.sound});
  sound.cut();
  showSound();
});
$("volume").addEventListener("input", () => {
  const volume = Number($("volume").value), on = volume > 0;
  if (on !== settings.sound) tell({type: "sound", on});
  keep({volume, sound: on});
  showSound();
});

function fullScreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen?.().catch(() =>
    note("The browser does not allow full screen here."));
}
$("full").addEventListener("click", fullScreen);
$("full").hidden = !document.fullscreenEnabled;   // an iPhone has none
document.addEventListener("fullscreenchange", () => {
  const on = !!document.fullscreenElement;
  $("play").classList.toggle("full", on);
  $("full").ariaPressed = String(on);
  stir();
});
/* In full screen the bars leave when nobody uses them. */
let stirTimer = 0;
function stir() {
  $("play").classList.remove("idle");
  clearTimeout(stirTimer);
  stirTimer = setTimeout(() => $("play").classList.add("idle"), 2500);
}
$("play").addEventListener("pointermove", stir);
$("play").addEventListener("focusin", stir);

export function openDialog(dialog) {
  input.letGo();
  pauseFor("dialog", true);
  dialog.showModal();
}
for (const dialog of document.querySelectorAll("dialog"))
  dialog.addEventListener("close", () => {
    pauseFor("dialog", false);
    $("screens").focus();
  });
function askRestart() {
  if (!live) return;
  $("restarting").returnValue = "";
  write($("restarting-words"), far ? "It starts again from its beginning, for both of you."
    : "It starts again as if you had switched it off and on. What you saved inside the game "
      + "stays, and this point is kept as a moment.");
  openDialog($("restarting"));
}
$("restart").addEventListener("click", askRestart);
$("restart-too").addEventListener("click", () => {
  $("settings").addEventListener("close", askRestart, {once: true});
  $("settings").close();
});
$("restarting").addEventListener("close", () => {
  if ($("restarting").returnValue === "restart") tell({type: "restart"});
});

/* ---- the second player ---- */

/* What the engine tells: whether there can be one, and whether an AI has learned this game. */
let game = {players: 1, partner: null, id: ""};
const AS = {teammate: "It is on your side.", opponent: "It plays against you.",
  both: "It plays with you or against you, as you choose in the game."};
const NAMES = {friend: "With a friend", ai: "With the AI", both: "AI and AI"};
function meet({players = 1, partner = null, id = ""}) {
  game = {players, partner, id};
  $("second").hidden = players < 2;
  input.together = false;
  if (players < 2) return;
  const [who, level] = settings.seconds[id]?.split(" ") ?? [];
  if (who && (partner || who === "friend")) invite(who, level);
  // It is the reason why many come to such a game, so it asks once.
  else if (partner && !who) askSecond();
}
function invite(who, level) {
  input.letGo();
  input.together = who === "friend";
  hideHint();
  if (/ai|both/.test(who) && game.partner?.how) hint = {who};
  tell({type: "second", who, level: Number(level)});
}
function askSecond() {
  $("with-far").hidden = !meetFriend;
  const [who = "nobody", level = 2] = (settings.seconds[game.id] ?? (game.partner ? "ai 2" : ""))
    .split(" ").filter(Boolean);
  $("with-ai").hidden = $("with-both").hidden = !game.partner;
  write($("ai-how"), `It learned this game by playing it. ${AS[game.partner?.as] ?? ""}`);
  const keys = friendKeysOf(system), name = one => keyName(keys[one]);
  const main = [...keyNames()].filter(([one]) => /^([abxylr]|[lr]2|start|select)$/.test(one));
  const alone = !matchMedia("(any-pointer: fine)").matches;   // a phone, or a tablet without a mouse
  const where = alone ? "Needs a keyboard or a gamepad. The keys are"
    : "With a gamepad, or on the same keyboard:";
  write($("friend-how"), `${where} ${["up", "left", "down", "right"].map(name).join(" ")} to move, `
    + `${main.map(([one, text]) => says(name(one), text)).join(", ")}.`);
  $("my-keys").hidden = coarse.matches;
  const [[[move]], ...mine] = myKeys();
  write($("my-keys"), `Your own keys are ${move.replace("Arrows", "the arrows")} to move, ${
    mine.map(([keys, text]) => says(keys.join(" or "), text)).join(", ")}.`);
  for (const one of $("seconds").querySelectorAll("[name=who]")) one.checked = one.value === who;
  $("level").value = level;
  showLevel();
  $("seconds").returnValue = "";
  openDialog($("seconds"));
}
const chosenWho = () => $("seconds").querySelector("[name=who]:checked")?.value ?? "nobody";
function showLevel() { $("level-of").hidden = !/ai|both/.test(chosenWho()); }
$("second").addEventListener("click", () => live && askSecond());
$("seconds").addEventListener("change", showLevel);
$("seconds").addEventListener("close", () => {
  if ($("seconds").returnValue !== "play") {
    if (!settings.seconds[game.id]) remember("nobody");
    return;
  }
  const who = chosenWho(), level = $("level").value;
  if (who === "far") return meetFriend();
  remember(/ai|both/.test(who) ? `${who} ${level}` : who);
  invite(who, level);
});
/* A game over the internet: which player this is, or 0. */
let far = 0;
const WAITING = {paused: "Your friend has paused", slow: "Waiting for your friend",
  weak: "The connection is weak"};
function showFar(player) {
  far = player;
  $("play").classList.toggle("far", far > 0);
  if (far) note(far === 1 ? "Your friend is here. If the game asks, choose two players in its menu."
    : "You have the second controller. The keys are your usual ones.");
}
$("both-back").addEventListener("click", () => {
  tell({type: "together"});
  sound.cut();
  $("screens").focus({preventScroll: true});
});
$("seconds-cancel").addEventListener("click", () => $("seconds").close(""));
/* What to choose in the menu of the game is told until the first round, however long that takes.
   It comes back once whenever the AI has nothing to do for a while after that, and at once in a
   game that it cannot join. */
let hint = null;
function showHint() {
  const [who] = (state.second ?? "").split(" "), {waits = null} = state, now = performance.now();
  if (!hint || waits === null) return;
  if (who !== hint.who) {
    if (hint.reason === undefined) return;   // the engine has not got it yet
    clearHint();                             // somebody has taken over from an AI
    Object.assign(hint, {who, began: true});
  }
  if (waits !== hint.reason) Object.assign(hint, {reason: waits, since: now});
  if (!waits) {
    hint.began ||= now - hint.since > 1000;
    if (now - hint.shown > 3500) clearHint();
    return;
  }
  const alone = waits === "alone", stays = !hint.began && !alone;
  if (!stays && (hint.told === hint.since || waits === "soon"
    || now - hint.since < (alone ? 1000 : 15000))) return;
  const text = waits === "soon" ? "The AI goes through the menu by itself. Just watch."
    : alone ? `This is a game for one, so the AI cannot join. ${game.partner.how}` : game.partner.how;
  // Another note is read first.
  if (!$("note").hidden && (!hint.text || $("note").textContent !== hint.text || hint.text === text)) return;
  note(text, text === hint.text ? "" : text);
  if (stays) clearTimeout(noteTimer);
  Object.assign(hint, {text, shown: now, told: hint.since});
}
function clearHint() {
  if (hint?.text && $("note").textContent === hint.text) $("note").hidden = true;
}
function hideHint() {
  clearHint();
  hint = null;
}
function remember(second) { keep({seconds: {...settings.seconds, [game.id]: second}}); }
function showSecond() {
  const [who] = (state.second ?? "nobody").split(" ");
  write($("second").querySelector("span"), state.waits === "alone" ? "The AI cannot join"
    : NAMES[who] ?? "Second player");
  $("second").classList.toggle("together", who in NAMES);
}

/* ---- settings ---- */

const KEY_NAMES = [["up", "Up"], ["down", "Down"], ["left", "Left"], ["right", "Right"],
  ["a", "A"], ["b", "B"], ["x", "X"], ["y", "Y"], ["l", "L"], ["r", "R"], ["l2", "L2"], ["r2", "R2"],
  ["main", ""], ["start", "Start"], ["select", "Select"], ["rewind", "Rewind (hold)"],
  ["fast", "Fast (hold)"], ["pause", "Pause"], ["keep", "Keep moment"],
  ["full", "Full screen"]];
/* What the console calls its buttons, where the engine does not say. */
const PLAIN = {a: "A", b: "B", start: "Start", select: "Select"};
const BUTTONS = {GB: PLAIN, GBA: {...PLAIN, l: "L", r: "R"},
  DS: {...PLAIN, x: "X", y: "Y", l: "L", r: "R"}};
/* The keys that mean something in this game, by the names that its console has for them. */
const keyNames = () => KEY_NAMES.map(([name, text]) => name === "main" ? [name, `Also ${what(input.main)}`]
  : /^([abxylr]|[lr]2|start|select)$/.test(name) ? [name, buttons[name] && what([name])]
    : [name, Object.values(buttons).includes(text) ? `${text} (this page)` : text])
  .filter(([, text]) => text);
/* The buttons that Space presses. */
function mainOf(usual) {
  const there = names => names?.split(" ").filter(name => buttons[name] || name === "up") ?? [];
  return [does.main, usual, "a", "b"].map(there).find(names => names.length) ?? [];
}
/* What the console calls these buttons, and what they do here: "jump (A)". */
function what(names) {
  const called = names.map(name => buttons[name] ?? "Up").join(" + ");
  const doing = names.length > 1 ? does.both : does[names[0]];
  return doing ? `${doing} (${called})` : called;
}
const says = (keys, text) => keys === text ? keys : /\)$/.test(text) ? `${keys} ${text}` : `${keys} = ${text}`;
function showButtons() {
  for (const button of $("pads").querySelectorAll("[data-hold]")) {
    const name = button.dataset.hold;
    if (!/^([abxylr]|[lr]2|start|select)$/.test(name)) continue;
    button.hidden = !buttons[name];
    button.textContent = buttons[name] ?? "";
  }
  dress($("play"), $("pads"), system, buttons);
  write($("made"), $("play").dataset.made);
  write($("own-keys"), `The keys for the console's buttons are only for ${
    $("play").dataset.made} games. The others are the same everywhere.`);
}

/* How to play, by the names that the console has: [keys, what they do]. */
function myKeys() {
  const keys = keysOf(system), name = one => keyName(keys[one]);
  const ways = ["up", "left", "down", "right"], main = Object.fromEntries(keyNames());
  const move = ways.every(one => keys[one] === FIRST_KEYS[one]) ? "Arrows" : ways.map(name).join(" ");
  const alone = input.main.length === 1 ? input.main[0] : null;
  const lines = ["a", "b", "start", "select", "x", "y", "l", "r", "l2", "r2"]
    .filter(one => main[one] && one !== alone);
  // First what matters most: the key to jump, and then those that are known to do something.
  lines.sort((one, two) => (two in does) - (one in does));
  return [[[move], "move"],
    ...input.main.length ? [[["main", ...alone ? [alone] : []].map(name), what(input.main)]] : [],
    ...lines.map(one => [[name(one)], main[one]])];
}
/* Whoever plays a game for the first time sees that for a while, over the strip of what has been,
   where there is nothing yet, and whoever presses a key that does nothing sees it again. A time in
   which a dialog is open does not count. */
const LONG_ENOUGH = 14_000, AGAIN = 6000;   // milliseconds
const taughtAs = () => game.id || system;
let teaching = 0, taught = 0;
function teachKeys(on, time = LONG_ENOUGH) {
  teaching = on ? Math.max(teaching, time) : 0;
  $("my-keys-now").hidden = !on;
  if (!on) return;
  $("my-keys-now").replaceChildren(...myKeys().flatMap(([keys, text]) => {
    const one = document.createElement("span");
    for (const key of keys) {
      const cap = document.createElement("kbd");
      cap.textContent = key;
      one.append(cap, " ");
    }
    if (text === "move") one.append(text);
    else if (keys.join() !== text) one.append(says("", text).trim());
    return [one, " "];
  }));
}
function teach(now) {
  const time = Math.min(100, now - taught);
  taught = now;
  if (!teaching || !live || !playing()) return;
  if ((teaching -= time) > 0) return;
  teachKeys(false);
  if (!settings.seen.includes(taughtAs())) keep({seen: [...settings.seen, taughtAs()]});
}
/* Where the buttons are on a gamepad, which has other letters on them, or none. */
function padHelp() {
  const places = [["b", "lower"], ["a", "right"], ["y", "left"], ["x", "upper"]]
    .filter(([name]) => buttons[name]).map(([name, place]) => `the ${place} one is ${buttons[name]}`);
  const last = places.pop();
  return "A gamepad works as soon as you press one of its buttons. "
    + (last ? `Of the four at its right, ${places.length ? `${places.join(", ")} and ` : ""}${last}. ` : "")
    + (system === "PSX" ? "Press its left stick to rewind, and its right stick to play fast."
      : "Its left trigger rewinds, its right trigger plays fast.");
}
let choosing = null;   // the name of a button, with a "2" before it for the second player
function showKeys() {
  write($("rewind-key"), keyName(keysOf(system).rewind));
  write($("pad-help"), padHelp());
  if (teaching) teachKeys(true, teaching);
  $("friend-keys").hidden = !input.together;
  showKeyList($("key-list"), keyNames(), keysOf(system));
  const theirs = Object.entries(friendKeysOf(system)).map(([name, code]) => [`2${name}`, code]);
  showKeyList($("friend-list"), keyNames().filter(([name]) => `2${name}` in
    Object.fromEntries(theirs)).map(([name, text]) => [`2${name}`, text]),
  Object.fromEntries(theirs));
}
const capital = text => text[0].toUpperCase() + text.slice(1);
function showKeyList(list, names, keys) {
  list.replaceChildren(...names
    .map(([name, text]) => {
      const line = document.createElement("div"), button = document.createElement("button");
      const label = document.createElement("span");
      label.textContent = text = capital(text);
      button.className = "button";
      button.dataset.key = name;
      button.textContent = name === choosing ? "Press a key" : keyName(keys[name]);
      button.ariaLabel = `${text}: ${button.textContent}`;
      button.classList.toggle("now", name === choosing);
      button.addEventListener("click", () => {
        choosing = choosing === name ? null : name;
        showKeys();
        list.querySelector(`[data-key="${name}"]`).focus();
      });
      line.append(label, button);
      return line;
    }));
}
function choose(code) {
  // They change places, so none is without a key.
  const chosen = choosing, friends = chosen[0] === "2", name = friends ? chosen.slice(1) : chosen;
  const other = (friends ? changeFriendKey : changeKey)(system, name, code);
  if (other === "first")
    return write($("key-help"), `${keyName(code)} is a key of the first player. Press another.`);
  const keys = (friends ? friendKeysOf : keysOf)(system);
  choosing = null;
  showKeys();
  $("settings").querySelector(`[data-key="${chosen}"]`)?.focus();
  const title = one => capital(keyNames().find(([key]) => key === one)[1]);
  write($("key-help"), other ? `${title(other)} is now on ${keyName(keys[other])}.`
    : "Choose one, then press the new key.");
}
$("settings").addEventListener("keydown", event => {
  if (!choosing) return;
  event.preventDefault();
  event.stopPropagation();
  if (event.key === "Escape") {
    choosing = null;
    showKeys();
  } else if (/^(Meta|OS|Tab|F\d|Control|Alt)/.test(event.code))
    // With them the browser closes the page, or goes to another one.
    write($("key-help"), `${keyName(event.code)} belongs to the browser. Press another key.`);
  else if (event.code) choose(event.code);
}, true);
$("show-settings").addEventListener("click", () => {
  choosing = null;
  document.querySelector(".for-ds").hidden = system !== "DS";
  showKeys();
  openDialog($("settings"));
});
$("first-keys").addEventListener("click", () => {
  firstKeys(system);
  choosing = null;
  showKeys();
});
function showSettings() {
  for (const menu of document.querySelectorAll("[data-setting]"))
    menu.value = settings[menu.dataset.setting];
  $("pads").hidden = settings.buttons === "off"
    || (settings.buttons === "auto" && !coarse.matches);
  $("play").classList.toggle("with-pads", !$("pads").hidden);
  screen.fit();
}
for (const menu of document.querySelectorAll("[data-setting]"))
  menu.addEventListener("change", () => {
    keep({[menu.dataset.setting]: menu.value});
    showSettings();
  });
coarse.addEventListener("change", showSettings);
$("feel").hidden = !navigator.vibrate || !coarse.matches;

/* ---- keys and clicks ---- */

const playing = () => !$("play").hidden && !document.querySelector("dialog[open]");
addEventListener("keydown", event => {
  if (!playing() || event.ctrlKey || event.metaKey || event.altKey) return;
  const {target, code} = event;
  if (target.closest?.("input, select, #moments, #message")) return;
  if (/^(Enter|Space)$/.test(code) && target.closest?.("button, a")) {
    // After a click with the mouse it is meant for the game, and not for that button again.
    if (clicked !== target) return;
    $("screens").focus({preventScroll: true});
  }
  if (event.repeat ? input.nameOf(code) : input.key(event, true)) event.preventDefault();
  else if (/^(Key|Digit)/.test(code) && !event.repeat && live) teachKeys(true, AGAIN);
});
let clicked = null;   // the button that has the focus since a click on it
addEventListener("focusout", () => { clicked = null; });
$("play").addEventListener("click", event => {
  if (event.detail) clicked = event.target.closest("button, a");
});
addEventListener("keyup", event => input.key(event, false));
/* After a click the keys belong to the game again. Who uses the keyboard to get to a
   button stays there. */
$("play").addEventListener("click", event => {
  if (event.detail && event.target.closest(".top button:not([aria-controls]), .deck button")
      && playing()) $("screens").focus({preventScroll: true});
});
/* The same after the volume was moved with a mouse, or the arrows would go on moving it. */
$("volume").addEventListener("pointerup", () =>
  setTimeout(() => playing() && $("screens").focus({preventScroll: true})));
$("play").addEventListener("change", event => {
  if (event.target.matches(".top select")) $("screens").focus({preventScroll: true});
});
$("pause").addEventListener("click", pause);
$("keep").addEventListener("click", keepMoment);
$("ai").addEventListener("click", () => {
  if (!state.ai) told = null;   // it also ends a pause
  tell({type: "ai", on: !state.ai});
  $("screens").focus({preventScroll: true});
});
for (const button of document.querySelectorAll("[data-speed]"))
  button.addEventListener("click", () => speed(Number(button.dataset.speed)));
document.addEventListener("visibilitychange", () => {
  if (!link) return;
  if (document.hidden) screen.letGo();
  pauseFor("hidden", document.hidden);
  sound.rest(document.hidden);
});
addEventListener("blur", () => screen.letGo());

/* ---- once per screen refresh ---- */

function tick(now) {
  requestAnimationFrame(tick);
  if (!link) return;
  if (playing()) input.pads();
  teach(now);
  if (screen.draw(now, fps)) {
    tape.at(screen.frame);
    if (asked === screen.frame) {
      asked = null;
      if (pending !== null) ask();
      else clearTimeout(askTimer);
    }
    if (back && screen.back) wake.add(() => screen.whole(), screen.frame / fps);
  }
  if (back)
    $("badge").style.setProperty("--pull", Math.min(1, (now - back) / 4000).toFixed(2));
  wake.draw(now);
  if (tape.dirty || tape.gliding) showTime();
  tape.draw();
}

showSound();
showKeys();
showSettings();
requestAnimationFrame(tick);
