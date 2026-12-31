/* What the player has chosen. It is kept in this browser. */

const PLACE = "rewind-tree.player";
const BUTTONS = ["a", "b", "x", "y", "l", "r", "start", "select", "l2", "r2", "main"];
/* `main` is one more key for the button that jumps, or does most in a game. */
export const FIRST_KEYS = {
  up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight",
  a: "KeyX", b: "KeyZ", x: "KeyS", y: "KeyA", l: "KeyQ", r: "KeyW",
  start: "Enter", select: "Backspace",
  rewind: "KeyR", fast: "KeyV", pause: "KeyP", keep: "KeyM", full: "KeyF", main: "Space",
};
const FREE = [...Object.values(FIRST_KEYS), "KeyD", "KeyE", "KeyC", "KeyG", "KeyH", "KeyJ",
  "KeyK", "KeyL", "KeyT", "KeyY", "KeyU", "KeyI", "KeyO", "KeyB", "KeyN"];
/* Where a console needs others: A, B and C beside each other, with X, Y and Z above. */
const OTHERS = {PSX: {l2: "Digit1", r2: "Digit2"},
  VB: {x: "KeyI", y: "KeyK", l2: "KeyJ", r2: "KeyL"},   // its pad on the right
  MD: {y: "KeyA", b: "KeyS", a: "KeyD", l: "KeyQ", x: "KeyW", r: "KeyE"}};
/* Those of a second player, in the middle of the same keyboard. */
const SECOND_KEYS = {up: "KeyI", down: "KeyK", left: "KeyJ", right: "KeyL", a: "KeyH", b: "KeyG",
  x: "KeyU", y: "KeyY", l: "KeyT", r: "KeyO", start: "KeyN", select: "KeyB",
  l2: "Digit7", r2: "Digit8"};
const FIRST = {
  sound: true, volume: 70, layout: "auto", size: "best", buttons: "auto", vibrate: "off",
  shape: "console", look: "clean",
};
export const settings = {...FIRST, keys: {...FIRST_KEYS}, own: {}, friend: {}, seconds: {},
  seen: []};   // the games whose keys were shown
try {
  const kept = JSON.parse(localStorage.getItem(PLACE)) ?? {};
  Object.assign(settings, kept, {keys: {...FIRST_KEYS, ...kept.keys},
    own: {...kept.own}, friend: {...kept.friend}, seconds: {...kept.seconds},
    seen: [...kept.seen ?? []]});
  // Space was for playing fast before it became `main`.
  if (kept.keys?.fast === "Space" && !kept.keys.main) {
    const chosen = [kept.keys, ...Object.values(settings.own)].flatMap(Object.values);
    settings.keys.fast = [FIRST_KEYS.fast, ...FREE].find(code => !chosen.includes(code));
  }
} catch { /* a private window, or somebody else's text: the first settings do */ }

export function forgetSettings() {
  Object.assign(settings, FIRST, {keys: {...FIRST_KEYS}, own: {}, friend: {}, seconds: {},
    seen: []});
  try { localStorage.removeItem(PLACE); } catch { /* nothing was kept */ }
}
/* Which of the buttons a console has, by its name. Without that all of them count. */
const has = {};
export function uses(system, names) { has[system] = new Set([...names, "main"]); }
const used = (system, name) => !BUTTONS.includes(name) || (has[system]?.has(name) ?? true);

/* The keys for one console. Its buttons can have their own; the rest is the same for all. */
export function keysOf(system) {
  const own = settings.own[system] ?? {};
  const all = {...settings.keys, ...OTHERS[system], ...own};
  // A key can have one meaning only. The first in this order keeps it, the others get a free one.
  const rank = name => !BUTTONS.includes(name) ? 0 : name in own ? 1 : name === "main" ? 3 : 2;
  const names = Object.keys(all).filter(name => used(system, name));
  const keys = Object.fromEntries(names.map(name => [name, all[name]])), taken = new Set();
  for (const name of [...names].sort((one, two) => rank(one) - rank(two))) {
    if (taken.has(keys[name]))
      keys[name] = FREE.find(code => !Object.values(keys).includes(code));
    taken.add(keys[name]);
  }
  return keys;
}
/* The keys of a second player, who never gets one that the first has. */
export function friendKeysOf(system) {
  const keys = Object.fromEntries(Object.entries({...SECOND_KEYS, ...settings.friend})
    .filter(([name]) => used(system, name)));
  const taken = new Set(Object.values(keysOf(system)));
  const free = [...Object.values(SECOND_KEYS), "KeyV", "KeyC", "KeyE", "KeyD", "Digit4", "Digit5",
    "Digit6", "Digit9", "Digit0", "Comma", "Period", "Slash", "Semicolon", "Quote", "Minus"];
  for (const name of Object.keys(keys)) {
    if (taken.has(keys[name]))
      keys[name] = free.find(code => !taken.has(code) && !Object.values(keys).includes(code));
    taken.add(keys[name]);
  }
  return keys;
}
/* The same for one of them. Returns "first" if that key is the first player's. */
export function changeFriendKey(system, name, code) {
  if (Object.values(keysOf(system)).includes(code)) return "first";
  const keys = friendKeysOf(system);
  const other = Object.keys(keys).find(one => keys[one] === code && one !== name);
  keep({friend: {...settings.friend, [name]: code, ...other && {[other]: keys[name]}}});
  return other;
}
/* Gives `name` another key. Returns who had it, and has the old one now, if anybody. */
export function changeKey(system, name, code) {
  const keys = keysOf(system), old = keys[name];
  const other = Object.keys(keys).find(one => keys[one] === code && one !== name);
  const changed = {[name]: code, ...other && {[other]: old}};
  const all = {...settings.keys}, own = {...settings.own[system]};
  for (const [one, key] of Object.entries(changed)) (BUTTONS.includes(one) ? own : all)[one] = key;
  keep({keys: all, own: {...settings.own, [system]: own}});
  return other;
}
export function firstKeys(system) {
  const {[system]: _, ...own} = settings.own;
  keep({keys: {...FIRST_KEYS}, own, friend: {}});
}
export function keep(changes) {
  Object.assign(settings, changes);
  try {
    localStorage.setItem(PLACE, JSON.stringify(settings));
  } catch { /* then they last until the page is closed */ }
}
