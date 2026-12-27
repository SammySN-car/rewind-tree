/* What the player has chosen. It is kept in this browser. */

const PLACE = "rewind-tree.player";
const BUTTONS = ["a", "b", "x", "y", "l", "r", "start", "select", "l2", "r2"];
export const FIRST_KEYS = {
  up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight",
  a: "KeyX", b: "KeyZ", x: "KeyS", y: "KeyA", l: "KeyQ", r: "KeyW",
  start: "Enter", select: "Backspace",
  rewind: "KeyR", fast: "Space", pause: "KeyP", keep: "KeyM", full: "KeyF",
};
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
  seen: []};   // the consoles whose keys were shown
try {
  const kept = JSON.parse(localStorage.getItem(PLACE)) ?? {};
  Object.assign(settings, kept, {keys: {...FIRST_KEYS, ...kept.keys},
    own: {...kept.own}, friend: {...kept.friend}, seconds: {...kept.seconds},
    seen: [...kept.seen ?? []]});
} catch { /* a private window, or somebody else's text: the first settings do */ }

export function forgetSettings() {
  Object.assign(settings, FIRST, {keys: {...FIRST_KEYS}, own: {}, friend: {}, seconds: {},
    seen: []});
  try { localStorage.removeItem(PLACE); } catch { /* nothing was kept */ }
}
/* The keys for one console. Its buttons can have their own; the rest is the same for all. */
export function keysOf(system) {
  const own = {...OTHERS[system], ...settings.own[system]}, keys = {...settings.keys, ...own};
  // A key can have one meaning only. Then a button of the console takes one that is free.
  const taken = new Set(Object.keys(keys).filter(name => !(name in own)).map(name => keys[name]));
  const free = [...Object.values(FIRST_KEYS), "KeyD", "KeyE", "KeyC", "KeyV", "KeyG", "KeyH",
    "KeyJ", "KeyK", "KeyL"];
  for (const name of Object.keys(own)) {
    if (taken.has(keys[name]))
      keys[name] = free.find(code => !Object.values(keys).includes(code));
    taken.add(keys[name]);
  }
  return keys;
}
/* The keys of a second player, who never gets one that the first has. */
export function friendKeysOf(system) {
  const keys = {...SECOND_KEYS, ...settings.friend}, taken = new Set(Object.values(keysOf(system)));
  const free = [...Object.values(SECOND_KEYS), "KeyV", "KeyC", "KeyE", "KeyD", "Digit4", "Digit5",
    "Digit6", "Digit9", "Digit0", "Comma", "Period", "Slash", "Semicolon", "Quote", "Minus"];
  for (const name of Object.keys(keys))
    if (taken.has(keys[name]))
      keys[name] = free.find(code => !taken.has(code) && !Object.values(keys).includes(code));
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
