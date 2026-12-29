/* The game's picture: how large, where, and touching the lower one. */

import {LOOKS, overlay} from "./console.js";
import {settings} from "./settings.js";

const GAP = 8;       // pixels between two screens
const HALF = 192;    // lines of each of two screens

/* Where to put the screens in `room`, for one `scale`, in pixels. */
const LAYOUTS = {
  one: ([w, h], s) => [[0, 0, w * s, h * s]],
  stacked: (_, s) => [[0, 0, 256 * s, HALF * s], [0, HALF * s + GAP, 256 * s, HALF * s]],
  side: (_, s) => [[0, 0, 256 * s, HALF * s], [256 * s + GAP, 0, 256 * s, HALF * s]],
  top: (_, s) => [[0, 0, 512 * s, 384 * s], [512 * s + GAP, HALF * s, 256 * s, HALF * s]],
  lower: (_, s) => [[0, 0, 256 * s, HALF * s], [256 * s + GAP, 0, 512 * s, 384 * s]],
  topTall: (_, s) => [[0, 0, 512 * s, 384 * s],
    [128 * s, 384 * s + GAP, 256 * s, HALF * s]],
  lowerTall: (_, s) => [[128 * s, 0, 256 * s, HALF * s],
    [0, HALF * s + GAP, 512 * s, 384 * s]],
};
const CHOICES = {auto: ["stacked", "side"], stacked: ["stacked"], side: ["side"],
  top: ["top", "topTall"], lower: ["lower", "lowerTall"]};

const extent = rects => [Math.max(...rects.map(([x, , w]) => x + w)),
  Math.max(...rects.map(([, y, , h]) => y + h))];

/* The best scale: a whole number of the display's own pixels for each of the game's,
   except where that would waste much of the room. */
function scaleFor(layout, size, [width, height], always) {
  const at1 = extent(LAYOUTS[layout](size, 1)), at0 = extent(LAYOUTS[layout](size, 0));
  const most = Math.min((width - at0[0]) / (at1[0] - at0[0]),
    (height - at0[1]) / (at1[1] - at0[1]));
  if (settings.size === "fill") return Math.max(0.2, most);
  const dots = devicePixelRatio, whole = Math.floor(most * dots) / dots;
  const least = always || settings.size === "whole" ? 0 : (dots < 2 ? 0.85 : 0.94) * most;
  return whole > 0 && whole >= least ? whole : Math.max(0.2, most);
}

export class Screen {
  constructor(box, upper, lower, stage) {
    Object.assign(this, {box, upper, lower, stage, waiting: [], came: [], painted: 0, skipped: 0,
      due: 0, drawnAt: 0, behind: 0, refresh: 16, least: Infinity, counted: 0, sooner: 0,
      frame: 0, back: false, size: [240, 160], rects: [], small: []});
    new ResizeObserver(() => this.fit()).observe(stage);
  }

  /* `plain` tells that the game has no colours of its own. */
  open(width, height, system, plain) {
    this.two = system === "DS";
    this.size = [width, height];
    // Some pictures are twice as fine, and then twice as wide, too.
    this.wide = (LOOKS[system]?.line ?? width) * (LOOKS[system]?.line && height > 300 ? 2 : 1);
    this.always = LOOKS[system]?.whole;
    this.over = overlay(system, plain);
    this.small = [this.two ? HALF : height, HALF].map(height =>
      Object.assign(document.createElement("canvas"), {width, height}));
    this.lower.hidden = !this.two;
    [this.waiting, this.came] = [[], []];
    this.fit();
  }

  fit() {
    const {stage, box} = this, style = getComputedStyle(stage);
    const room = [stage.clientWidth - parseFloat(style.paddingLeft)
      - parseFloat(style.paddingRight), stage.clientHeight
      - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)];
    if (room[0] <= 0 || room[1] <= 0 || !this.small.length) return;
    const size = settings.shape === "square" ? this.size : [this.wide, this.size[1]];
    let best = null;
    for (const layout of this.two ? CHOICES[settings.layout] : ["one"]) {
      const scale = scaleFor(layout, size, room, this.always);
      if (!best || scale > best.scale + 0.01) best = {layout, scale};
    }
    this.rects = LAYOUTS[best.layout](size, best.scale);
    const [w, h] = extent(this.rects);
    const dot = value => Math.round(value * devicePixelRatio) / devicePixelRatio;
    box.style.width = `${w}px`;
    box.style.height = `${h}px`;
    // On a whole dot of the display, or the picture would be blurred.
    box.style.left = `${dot(parseFloat(style.paddingLeft) + (room[0] - w) / 2)}px`;
    box.style.top = `${dot(parseFloat(style.paddingTop) + (room[1] - h) / 2)}px`;
    for (const [i, [x, y, width, height]] of this.rects.entries()) {
      const canvas = [this.upper, this.lower][i], small = this.small[i];
      canvas.style.cssText = `left:${x}px;top:${y}px;width:${width}px;height:${height}px`;
      // Pixels are made larger by a whole number first. What is then still missing or too
      // much is smoothed by the browser, so all look equally large at any size.
      const times = (shown, dots) =>
        dots * Math.min(Math.max(8, Math.floor(2048 / dots)), Math.ceil(shown * devicePixelRatio / dots - 0.01));
      canvas.width = times(width, small.width);
      canvas.height = times(height, small.height);
    }
    this.show();
  }
  show() {
    for (const [i, {width, height}] of this.rects.map((_, i) => [i, this.small[i]])) {
      const canvas = [this.upper, this.lower][i], c = canvas.getContext("2d", {alpha: false});
      c.imageSmoothingEnabled = false;
      c.drawImage(this.small[i], 0, 0, width, height, 0, 0, canvas.width, canvas.height);
      if (settings.look === "console") this.over(c, this.small[i]);
    }
  }

  /* Pictures come unevenly. One or two wait their turn, so that each is seen. */
  take(data) {
    this.waiting.push(data);
    this.came.push(performance.now());
    while (this.waiting.length > 3) {
      this.waiting.shift();
      this.came.shift();
      this.skipped++;
    }
  }
  /* Whether it is time for the next picture. A display may refresh much more often than the
     game: at 144 Hz each picture stays for two or three times. If each were shown as soon as it
     is there, some would stay for one and some for four, and what moves would jerk. So they have
     their own even clock. Who comes late moves it on, and when all come early for a while it goes
     back little by little, so that nobody waits longer than needed. */
  #isTime(now, fps) {
    const step = 1000 / fps, gone = now - this.drawnAt;
    this.drawnAt = now;
    if (gone > 0 && gone < 50) this.refresh += (gone - this.refresh) * 0.05;
    if (this.waiting.length < 3) this.behind = 0;
    else if (++this.behind > 20) {   // a reserve that never shrinks
      this.waiting.shift();
      this.came.shift();
      this.skipped++;
      this.behind = 0;
    }
    if (!this.waiting.length) return false;
    if (this.waiting.length < 3 && now < this.due - this.refresh / 2) return false;
    const early = Math.max(0, now - this.came[0]);
    this.least = Math.min(this.least, early);
    if (++this.counted >= fps) {
      this.sooner = Math.max(0, this.least - 3) / fps;
      [this.least, this.counted] = [Infinity, 0];
    }
    // After a wait it begins anew from here.
    const from = Math.abs(now - this.due) > step ? now
      : Math.max(this.due, now - this.refresh / 2) - this.sooner;
    this.due = from + step;
    return true;
  }
  /* Call this once per screen refresh, `now`, for a game with so many pictures a second. Returns
     whether there was a new picture. */
  draw(now, fps) {
    if (!this.#isTime(now, fps)) return false;
    const data = this.waiting.shift();
    this.came.shift();
    const head = new DataView(data), width = head.getUint16(2, true);
    const height = head.getUint16(4, true);
    this.back = !!(head.getUint8(1) & 1);
    this.frame = head.getUint32(8, true);
    const image = new ImageData(
      new Uint8ClampedArray(data, 12, 4 * width * height), width, height);
    for (const i of this.rects.keys())
      this.small[i].getContext("2d").putImageData(image, 0, -HALF * i);
    this.show();
    this.painted++;
    return true;
  }

  /* Everything that is shown now, as one picture. */
  whole() {
    if (!this.two) return this.small[0];
    const all = this.all ??= document.createElement("canvas"), [w, h] = extent(this.rects);
    const small = Math.min(1, 512 / w), c = all.getContext("2d");
    all.width = Math.round(w * small);
    all.height = Math.round(h * small);
    c.imageSmoothingEnabled = false;
    for (const [i, rect] of this.rects.entries())
      c.drawImage(this.small[i], ...rect.map(value => value * small));
    return all;
  }

  /* `send` gets the touched place, or null. A tap lasts a few frames, so that no game
     can miss it. */
  onTouch(send) {
    const {lower} = this;
    let pointer = null, since = 0, at = null, sent = null, timer = 0;
    const place = ({clientX, clientY}) => {
      const box = lower.getBoundingClientRect();
      const x = Math.floor((clientX - box.x) / box.width * 256);
      const y = Math.floor((clientY - box.y) / box.height * HALF);
      return {x: Math.max(0, Math.min(255, x)), y: Math.max(0, Math.min(HALF - 1, y))};
    };
    const tell = () => {
      timer = 0;
      if (pointer === null || at.x === sent?.x && at.y === sent.y) return;
      send(sent = at);
    };
    const lift = () => { pointer = sent = null; send(null); };
    lower.addEventListener("pointerdown", event => {
      if (event.button || pointer !== null) return;
      clearTimeout(this.lifting);
      lower.setPointerCapture(event.pointerId);
      [pointer, since, at] = [event.pointerId, performance.now(), place(event)];
      tell();
    });
    lower.addEventListener("pointermove", event => {
      if (event.pointerId !== pointer) return;
      at = place(event);
      timer ||= requestAnimationFrame(tell);
    });
    for (const type of ["pointerup", "pointercancel"])
      lower.addEventListener(type, event => {
        if (event.pointerId !== pointer) return;
        this.lifting = setTimeout(lift, Math.max(0, 70 - (performance.now() - since)));
      });
    this.letGo = () => {
      clearTimeout(this.lifting);
      if (pointer !== null) lift();
    };
  }
}
