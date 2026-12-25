/* What the player has chosen. It is kept in this browser. */

const PLACE = "rewind-tree.player";
export const FIRST_KEYS = {
  up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight",
  a: "KeyX", b: "KeyZ", x: "KeyS", y: "KeyA", l: "KeyQ", r: "KeyW",
  start: "Enter", select: "Backspace",
  rewind: "KeyR", fast: "Space", pause: "KeyP", keep: "KeyM", full: "KeyF",
};
const FIRST = {
  sound: true, volume: 70, layout: "auto", size: "best", buttons: "auto", vibrate: "off",
};
export const settings = {...FIRST, keys: {...FIRST_KEYS}};
try {
  const kept = JSON.parse(localStorage.getItem(PLACE)) ?? {};
  Object.assign(settings, kept, {keys: {...FIRST_KEYS, ...kept.keys}});
} catch { /* a private window, or somebody else's text: the first settings do */ }

export function forgetSettings() {
  Object.assign(settings, FIRST, {keys: {...FIRST_KEYS}});
  try { localStorage.removeItem(PLACE); } catch { /* nothing was kept */ }
}
export function keep(changes) {
  Object.assign(settings, changes);
  try {
    localStorage.setItem(PLACE, JSON.stringify(settings));
  } catch { /* then they last until the page is closed */ }
}
