/* Keys, gamepads, fingers and the mouse, as the two pads of the machine. */

import {keyName} from "../input.js";

/* The machine's numbers. A stick has two, for across and down, and goes from 0 to 255. */
export const N = {lx: 0, ly: 1, rx: 2, ry: 3, up: 4, down: 5, left: 6, right: 7, select: 8,
  start: 9, square: 10, triangle: 11, circle: 12, cross: 13, l1: 14, l2: 15, l3: 16, r1: 17,
  r2: 18, r3: 19};
const MIDDLE = 127, COUNT = 20;
const rest = () => Array.from({length: COUNT}, (_, n) => n < 4 ? MIDDLE : 0);

/* `lx-` is the left stick to the left. */
const KEYS = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
  KeyZ: "cross", KeyX: "circle", KeyC: "square", KeyV: "triangle",
  KeyW: "ly-", KeyS: "ly+", KeyA: "lx-", KeyD: "lx+",
  KeyI: "ry-", KeyK: "ry+", KeyJ: "rx-", KeyL: "rx+",
  KeyQ: "l1", KeyE: "r1", ShiftLeft: "l2", KeyR: "r2", KeyF: "l3", KeyG: "r3",
  Enter: "start", Backspace: "select"};
/* Space is one more key for what a game needs most, see `space`. */
const PAD = ["cross", "circle", "square", "triangle", "l1", "r1", "l2", "r2", "select", "start",
  "l3", "r3", "up", "down", "left", "right"];

/* Games of this machine know no mouse, so it moves a stick, by as much as the hand moved. A
   game looks at the stick every `period` milliseconds. `most` is how far it goes then with the
   stick at its end: a pointer in dots of the game, a view in dots of the screen. `goes` tells
   what part of that it is for a stick at a `value` up to 127, and `value` the other way round.
   A wish may be `late` by that many periods. `gentle` is for real sticks. */
const WAYS = {
  // ScummVM as `source/scummvm.py` changes it: a dot for every 5 away from the middle
  pointer: {stick: "l", left: "cross", right: "circle", period: 34, late: 14, gentle: 0.35,
    most: {x: 25, y: 25}, goes: value => Math.floor(value / 5) / 25,
    value: part => Math.max(1, Math.round(part * 25)) * 5 + 1},
  // Quake: nothing for the first quarter, then by the square
  look: {stick: "r", left: "r2", right: "l2", period: 17, late: 7, gentle: 1,
    most: {x: 34, y: 18.7}, goes: value => ((value / 127 - 0.25) / 0.73) ** 2,
    value: part => 127 * (0.25 + 0.73 * Math.sqrt(part))},
};

const SIGNS = {cross: "✕", circle: "○", square: "□", triangle: "△"};
const codeOf = name => Object.keys(KEYS).find(code => KEYS[code] === name);
/* What to press: "Z", or the sign on a gamepad or the screen. */
export const label = (name, keys) => keys ? keyName(codeOf(name))
  : SIGNS[name] ?? (name.length === 2 ? name.toUpperCase() : name[0].toUpperCase() + name.slice(1));

export class Pads {
  constructor(send) {
    Object.assign(this, {send, sent: [rest(), rest()], keys: new Set(), touch: new Set(),
      sticks: {}, mouse: null, space: "cross", taps: new Map(), usesKeys: true, connected: 0});
    addEventListener("blur", () => this.letGo());
    document.addEventListener("visibilitychange", () => document.hidden && this.letGo());
  }
  letGo() {
    this.keys.clear();
    this.touch.clear();
    this.taps.clear();
    this.sticks = {};
    if (this.mouse) Object.assign(this.mouse, {x: 0, y: 0, held: new Set(), at: {}});
    this.marks?.();
  }
  key(code, down) {
    if (!(code in KEYS) && code !== "Space") return false;
    if (down) this.keys.add(code); else this.keys.delete(code);
    return true;
  }
  /* For a moment, as the page or a finger on the picture does it. */
  tap(name, time = 120) { this.taps.set(name, performance.now() + time); }

  /* `way` says what the mouse, or a finger on the picture, does in this game: see WAYS. */
  useMouse(way) {
    this.mouse = WAYS[way] ? {...WAYS[way], x: 0, y: 0, held: new Set(), at: {}, until: 0} : null;
  }
  moved(x, y) {
    const {mouse} = this;
    if (!mouse) return;
    for (const [axis, by] of [["x", x], ["y", y]]) {
      // It should not go on for long after the hand has stopped.
      const most = mouse.most[axis] * mouse.late;
      mouse[axis] = Math.max(-most, Math.min(most, mouse[axis] + by));
    }
  }

  /* Once per screen refresh. */
  update() {
    const pads = [rest(), rest()], [mine] = pads;
    const hold = (pad, name) => {
      const [, stick, way] = name.match(/^([lr][xy])([-+])$/) ?? [];
      if (stick) pad[N[stick]] = Math.max(0, Math.min(255, pad[N[stick]] + (way === "+" ? 128 : -127)));
      else pad[N[name]] = 1;
    };
    for (const code of this.keys) hold(mine, KEYS[code] ?? this.space);
    for (const name of this.touch) hold(mine, name);
    for (const [name, until] of this.taps)
      if (performance.now() < until) hold(mine, name); else this.taps.delete(name);
    for (const [stick, [x, y]] of Object.entries(this.sticks)) {
      mine[N[`${stick}x`]] = Math.round(MIDDLE + x * MIDDLE);
      mine[N[`${stick}y`]] = Math.round(MIDDLE + y * MIDDLE);
    }
    const all = [...navigator.getGamepads?.() ?? []].filter(pad => pad?.connected);
    this.connected = all.length;
    if (document.hasFocus()) all.slice(0, 2).forEach((from, i) => {
      PAD.forEach((name, n) => {
        const button = from.buttons[n];
        if (button?.pressed || button?.value > 0.4) hold(pads[i], name);
      });
      ["lx", "ly", "rx", "ry"].forEach((name, n) => {
        const value = from.axes[n] ?? 0;
        if (Math.abs(value) > 0.12) pads[i][N[name]] = Math.round(MIDDLE + value * MIDDLE);
      });
      if (i === 0 && (from.buttons.some(button => button.pressed))) this.usesKeys = false;
    });
    if (this.mouse) this.#point(mine, performance.now());
    pads.forEach((pad, i) => pad.forEach((value, n) => {
      if (value !== this.sent[i][n]) this.send(i, n, this.sent[i][n] = value);
    }));
  }
  #point(pad, now) {
    const {mouse} = this, axes = ["x", "y"], number = axis => N[mouse.stick + axis];
    for (const name of mouse.held) pad[N[name]] = 1;
    if (axes.some(axis => pad[number(axis)] !== MIDDLE)) {   // somebody uses the real one
      for (const axis of axes)
        pad[number(axis)] = Math.round(MIDDLE + (pad[number(axis)] - MIDDLE) * mouse.gentle);
      return;
    }
    if (now >= mouse.until) {
      mouse.until = now + mouse.period;
      for (const axis of axes) {
        const left = Math.abs(mouse[axis]), way = Math.sign(mouse[axis]), most = mouse.most[axis];
        if (left < 0.5) { mouse.at[axis] = 0; continue; }
        const value = mouse.value(Math.min(1, left / most));
        mouse[axis] -= way * Math.min(left, mouse.goes(value) * most);
        mouse.at[axis] = way * value;
      }
    }
    for (const axis of axes) pad[number(axis)] = Math.round(MIDDLE + (mouse.at[axis] ?? 0));
  }

  /* The buttons under `box`. A finger may slide from one to the next, and over the left pad
     and the round stick in any direction. */
  screen(box) {
    const buttons = [...box.querySelectorAll("[data-hold]")], hands = new Map();
    const turn = (element, {clientX, clientY}) => {
      const place = element.getBoundingClientRect(), half = place.width / 2;
      const x = (clientX - place.x - half) / half, y = (clientY - place.y - half) / half;
      const far = Math.max(1, Math.hypot(x, y));
      return [x / far, y / far];
    };
    this.marks = () => {
      this.touch = new Set([...hands.values()].flatMap(hand => hand.names));
      for (const button of buttons) button.classList.toggle("on", this.touch.has(button.dataset.hold));
    };
    const feel = (hand, event) => {
      if (hand.cross) {
        const [x, y] = turn(hand.cross, event), names = [];
        if (Math.hypot(x, y) > 0.22) {
          if (Math.abs(x) > 0.42 * Math.abs(y)) names.push(x < 0 ? "left" : "right");
          if (Math.abs(y) > 0.42 * Math.abs(x)) names.push(y < 0 ? "up" : "down");
        }
        hand.names = names;
      } else if (hand.stick) {
        const [x, y] = turn(hand.stick, event), {dataset, firstElementChild: knob} = hand.stick;
        this.sticks[dataset.stick] = [x, y];
        knob.style.translate = `${x * 34}% ${y * 34}%`;
      } else {
        const near = 6;
        hand.names = buttons.filter(button => {
          const place = button.getBoundingClientRect();
          return place.width && !button.closest(".p2-cross")
            && event.clientX > place.left - near && event.clientX < place.right + near
            && event.clientY > place.top - near && event.clientY < place.bottom + near;
        }).slice(0, 1).map(button => button.dataset.hold);
      }
      this.marks();
    };
    const gone = event => {
      const hand = hands.get(event.pointerId);
      if (!hands.delete(event.pointerId)) return;
      if (hand.stick) {
        delete this.sticks[hand.stick.dataset.stick];
        hand.stick.firstElementChild.style.translate = "";
      }
      this.marks();
    };
    box.addEventListener("pointerdown", event => {
      const part = name => event.target.closest?.(name);
      const hand = {cross: part(".p2-cross"), stick: part("[data-stick]"), names: []};
      if (event.button || !(hand.cross || hand.stick || part("[data-hold]"))) return;
      event.preventDefault();
      this.usesKeys = false;
      box.setPointerCapture(event.pointerId);
      hands.set(event.pointerId, hand);
      feel(hand, event);
    });
    box.addEventListener("pointermove", event => {
      if (hands.has(event.pointerId)) feel(hands.get(event.pointerId), event);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"])
      box.addEventListener(type, gone);
    box.addEventListener("contextmenu", event => event.preventDefault());
    const letGo = this.letGo;
    this.letGo = () => { hands.clear(); letGo.call(this); };
  }
}
