/* Keys, gamepads and on-screen buttons. Each of them holds its own set of names, so that
   letting go of one never lets go of another. */

import {friendKeysOf, keysOf, settings} from "./settings.js";

const PAD = {0: "b", 1: "a", 2: "y", 3: "x", 4: "l", 5: "r", 6: "rewind", 7: "fast",
  8: "select", 9: "start", 12: "up", 13: "down", 14: "left", 15: "right"};
const GAME = new Set(["up", "down", "left", "right", "a", "b", "x", "y", "l", "r",
  "start", "select", "l2", "r2"]);
/* A PlayStation's pad has more buttons for the game. Then its two sticks do the rest. */
const LARGE_PAD = {...PAD, 6: "l2", 7: "r2", 10: "rewind", 11: "fast"};

export class Input {
  /* `main` has the buttons that the key of that name holds. `send` gets the lists of held buttons of the game when they change, the player's and those
     of a friend, who plays if `together` is set; `act` gets the other names, such as
     "rewind", and whether they are pressed. */
  constructor(send, act) {
    Object.assign(this, {send, act, sources: {key: new Set(), pad: new Set(),
      touch: new Set()}, friend: {key: new Set(), pad: new Set()}, together: false,
      held: new Set(), theirs: "", hands: new Map(), system: "", main: []});
    addEventListener("blur", () => this.letGo());
    document.addEventListener("visibilitychange", () => document.hidden && this.letGo());
  }

  update() {
    const now = new Set();
    for (const source of Object.values(this.sources))
      for (const name of source)
        for (const one of name === "main" ? this.main : [name]) now.add(one);
    const before = this.held, changed = [...now].filter(name => !before.has(name))
      .concat([...before].filter(name => !now.has(name)));
    this.held = now;
    const theirs = [...new Set([...this.friend.key, ...this.friend.pad])];
    if (changed.some(name => GAME.has(name)) || theirs.join() !== this.theirs)
      this.send([...now].filter(name => GAME.has(name)), theirs);
    this.theirs = theirs.join();
    for (const name of changed) if (!GAME.has(name)) this.act(name, now.has(name));
  }
  letGo() {
    for (const source of [this.sources, this.friend].flatMap(Object.values)) source.clear();
    this.hands.clear();
    this.marks?.();
    this.update();
  }

  nameOf(code) {
    const keys = keysOf(this.system);
    return Object.keys(keys).find(name => keys[name] === code);
  }
  /* Returns whether the key means something here. */
  key(event, down) {
    let name = this.nameOf(event.code), held = this.sources.key;
    if (!name && this.together) {
      const keys = friendKeysOf(this.system);
      [name, held] = [Object.keys(keys).find(name => keys[name] === event.code), this.friend.key];
    }
    if (!name) return false;
    if (down) held.add(name);
    else held.delete(name);
    this.update();
    return true;
  }

  /* Call this once per screen refresh. A friend gets the second gamepad, or the only one,
     as the keys are left for the player then. */
  pads() {
    const {pad: mine} = this.sources, {pad: theirs} = this.friend;
    const before = [...mine, "|", ...theirs].join();
    mine.clear();
    theirs.clear();
    const all = [...navigator.getGamepads?.() ?? []].filter(pad => pad?.connected);
    if (document.hasFocus())
      for (const [n, pad] of all.entries()) {
        const friends = this.together && (n > 0 || all.length === 1);
        const held = {add: name => (friends && GAME.has(name) ? theirs : mine).add(name)};
        for (const [i, name] of Object.entries(this.system === "PSX" ? LARGE_PAD : PAD)) {
          const button = pad.buttons[i];
          if (button?.pressed || button?.value > 0.4) held.add(name);
        }
        const [x = 0, y = 0] = pad.axes;
        if (x < -0.5) held.add("left");
        if (x > 0.5) held.add("right");
        if (y < -0.5) held.add("up");
        if (y > 0.5) held.add("down");
      }
    if ([...mine, "|", ...theirs].join() !== before) this.update();
  }

  /* Buttons under `box`. A finger may slide from one to the next, and on the cross
     between two for a diagonal. */
  screen(box, cross) {
    const buttons = [...box.querySelectorAll("[data-hold]")];
    const under = ({clientX: x, clientY: y}) => {
      for (const button of buttons) {
        const place = button.getBoundingClientRect(), near = 6;
        if (place.width && x > place.left - near && x < place.right + near
            && y > place.top - near && y < place.bottom + near) return [button.dataset.hold];
      }
      return [];
    };
    const direction = ({clientX, clientY}) => {
      const place = cross.getBoundingClientRect();
      const x = clientX - place.x - place.width / 2, y = clientY - place.y - place.height / 2;
      if (Math.hypot(x, y) < place.width * 0.11) return [];
      const names = [];
      if (Math.abs(x) > 0.42 * Math.abs(y)) names.push(x < 0 ? "left" : "right");
      if (Math.abs(y) > 0.42 * Math.abs(x)) names.push(y < 0 ? "up" : "down");
      return names;
    };
    this.marks = () => {
      const names = new Set([...this.hands.values()].flatMap(hand => hand.names));
      if (settings.vibrate === "on" && [...names].some(name => !this.sources.touch.has(name)))
        navigator.vibrate?.(8);
      this.sources.touch = names;
      for (const button of buttons) button.classList.toggle("on", names.has(button.dataset.hold));
      this.update();
    };
    const feel = event => {
      const hand = this.hands.get(event.pointerId);
      hand.names = hand.cross ? direction(event) : under(event);
      this.marks();
    };
    box.addEventListener("pointerdown", event => {
      const onCross = cross.contains(event.target);
      if (event.button || !(onCross || under(event).length)) return;
      event.preventDefault();
      box.setPointerCapture(event.pointerId);
      this.hands.set(event.pointerId, {cross: onCross, names: []});
      feel(event);
    });
    box.addEventListener("pointermove", event => {
      if (this.hands.has(event.pointerId)) feel(event);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
      box.addEventListener(type, event => {
        if (this.hands.delete(event.pointerId)) this.marks();
      });
    box.addEventListener("contextmenu", event => event.preventDefault());
    for (const button of buttons) this.hold(button, button.dataset.hold);
  }

  /* A button of the page that works while it is held with Enter or Space, and with
     `pointer` also with a mouse or finger. */
  hold(button, name, pointer = false) {
    const mark = on => {
      if (on) this.hands.set(button, {names: [name]});
      else if (!this.hands.delete(button)) return;
      this.marks();
    };
    const pressed = on => { button.classList.toggle("on", on); mark(on); };
    button.addEventListener("keydown", event => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      if (!event.repeat) pressed(true);
    });
    button.addEventListener("keyup", event => {
      if (event.key === "Enter" || event.key === " ") pressed(false);
    });
    button.addEventListener("blur", () => pressed(false));
    if (!pointer) return;
    button.addEventListener("pointerdown", event => {
      if (event.button) return;
      event.preventDefault();
      button.setPointerCapture(event.pointerId);
      pressed(true);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
      button.addEventListener(type, () => pressed(false));
    button.addEventListener("contextmenu", event => event.preventDefault());
  }
}

/* What is printed on the key, where the browser tells. */
let printed = null;
navigator.keyboard?.getLayoutMap?.().then(map => { printed = map; }, () => {});
const NAMES = {ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→",
  Backspace: "Backspace", Enter: "Enter", Space: "Space", ShiftLeft: "Left Shift",
  ShiftRight: "Right Shift", ControlLeft: "Left Ctrl", ControlRight: "Right Ctrl"};
export function keyName(code) {
  if (!code) return "none";
  return NAMES[code] ?? printed?.get(code)?.toUpperCase()
    ?? code.replace(/^(Key|Digit)/, "").replace(/([a-z])([A-Z0-9])/g, "$1 $2");
}
