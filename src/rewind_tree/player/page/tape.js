/* The strip of small pictures under the game. It runs under a fixed mark, like a tape
   under its head: to the left while the game plays, to the right while time runs
   backwards. What lies right of the mark has been undone. */

const SLOT = 5;          // seconds that a small picture stands for
const HEAD = 0.72;       // where the mark is, as a part of the width
const EDGE = 5;          // pixels that the mark sticks out above and below
const calm = matchMedia("(prefers-reduced-motion: reduce)");

export class Tape {
  /* `seek` is called with a frame when somebody asks for that moment. */
  constructor(canvas, seek, leave) {
    Object.assign(this, {canvas, seek, thumbs: [], moments: [], fps: 60, aspect: 1.5,
      crop: 1, asked: null, frame: 0, oldest: 0, newest: 0, shown: 0, drag: null,
      gliding: false, dirty: true});
    const redraw = () => { this.dirty = true; };
    new ResizeObserver(redraw).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
    canvas.addEventListener("pointerdown", event => this.#grab(event));
    canvas.addEventListener("pointermove", event => this.#pull(event));
    for (const type of ["pointerup", "pointercancel"])
      canvas.addEventListener(type, event => this.#drop(event));
    canvas.addEventListener("wheel", event => {
      event.preventDefault();
      const by = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
      const lines = event.deltaMode ? 30 * by : by;
      this.go(this.wanted() + lines / this.perFrame, false);
    }, {passive: false});
    canvas.addEventListener("keydown", event => {
      const step = {ArrowLeft: -5, ArrowRight: 5, ArrowDown: -5, ArrowUp: 5,
        PageDown: -30, PageUp: 30}[event.key];
      if (event.ctrlKey || event.altKey || event.metaKey) return;
      if (step) this.go(this.wanted() + step * this.fps);
      else if (event.key === "Home") this.go(this.oldest);
      else if (event.key === "End") this.go(this.newest);
      else if (event.key === "Enter" || event.key === "Escape") leave();
      else return;
      event.preventDefault();
      event.stopPropagation();
    });
  }

  open(fps, width, height, two) {
    Object.assign(this, {fps, thumbs: [], moments: [], crop: two ? 0.5 : 1,
      aspect: width / (two ? height / 2 : height), asked: null, dirty: true,
      frame: 0, oldest: 0, newest: 0, shown: 0});
  }
  add(frame, png) {
    const image = new Image(), {thumbs} = this;
    image.onload = () => { this.dirty = true; };
    image.src = png;
    let at = thumbs.length;
    while (at && thumbs[at - 1].frame > frame) at--;
    const known = thumbs[at - 1]?.frame === frame;
    thumbs.splice(known ? at - 1 : at, +known, {frame, image});
  }
  /* What there is. Pictures of a dropped or forgotten part go too. */
  range(oldest, newest) {
    if (oldest === this.oldest && newest === this.newest) return;
    Object.assign(this, {oldest, newest, dirty: true});
    const {thumbs} = this;
    while (thumbs.length && thumbs.at(-1).frame > newest) thumbs.pop();
    while (thumbs.length > 1 && thumbs[1].frame <= oldest) thumbs.shift();
  }
  /* Where the game is now. */
  at(frame) {
    if (this.asked !== null && performance.now() < this.askedUntil && frame !== this.asked)
      return;
    this.asked = null;
    if (frame !== this.frame) [this.frame, this.dirty] = [frame, true];
  }

  wanted() { return this.asked ?? this.frame; }
  go(frame, glide = true) {
    if (!this.newest) return;   // nothing is known yet
    frame = Math.round(Math.max(this.oldest, Math.min(this.newest, frame)));
    this.gliding = glide && !calm.matches;
    this.frame = this.asked = frame;
    this.askedUntil = performance.now() + 1000;
    this.dirty = true;
    this.seek(frame);
  }
  get perFrame() { return (this.slot || 80) / SLOT / this.fps; }

  #grab(event) {
    if (event.button) return;
    event.preventDefault();   // the keys stay with the game
    this.canvas.setPointerCapture(event.pointerId);
    this.drag = {id: event.pointerId, x: event.clientX, from: this.wanted(), moved: false};
  }
  #pull({pointerId, clientX}) {
    const {drag} = this;
    if (drag?.id !== pointerId) return;
    const by = clientX - drag.x;
    if (!drag.moved && Math.abs(by) < 4) return;
    drag.moved = true;
    this.go(drag.from - by / this.perFrame, false);
  }
  #drop({pointerId, type, clientX}) {
    const {drag} = this;
    if (drag?.id !== pointerId) return;
    this.drag = null;
    if (drag.moved || type === "pointercancel") return;
    const box = this.canvas.getBoundingClientRect();
    this.go(this.wanted() + (clientX - box.x - box.width * HEAD) / this.perFrame);
  }

  /* Call this once per screen refresh; it only works when something changed. */
  draw() {
    if (this.shown !== this.frame) {
      const by = this.frame - this.shown;
      this.shown = this.gliding && Math.abs(by) > 2 ? this.shown + by * 0.22 : this.frame;
      if (this.shown === this.frame) this.gliding = false;
      this.dirty = true;
    }
    if (!this.dirty) return;
    this.dirty = false;
    const {canvas, thumbs, shown} = this, dots = devicePixelRatio;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width) return;
    if (canvas.width !== Math.round(width * dots)) canvas.width = Math.round(width * dots);
    if (canvas.height !== Math.round(height * dots)) canvas.height = Math.round(height * dots);
    const c = canvas.getContext("2d"), style = getComputedStyle(canvas);
    const [track, back, now, edge, pin] = ["--track", "--undone", "--now", "--on-now", "color"]
      .map(name => style.getPropertyValue(name));
    const high = height - 2 * EDGE, head = Math.round(width * HEAD);
    this.slot = high * this.aspect;
    const x = frame => head + (frame - shown) * this.perFrame;
    c.setTransform(dots, 0, 0, dots, 0, 0);
    c.clearRect(0, 0, width, height);
    c.save();
    c.beginPath();
    c.roundRect(0, EDGE, width, high, 10);
    c.clip();
    c.fillStyle = track;
    c.fillRect(0, EDGE, width, high);
    c.imageSmoothingQuality = "high";
    const begin = Math.max(0, x(this.oldest)), end = Math.min(width, x(this.newest));
    c.save();
    c.beginPath();
    c.rect(begin, EDGE, Math.max(0, end - begin), high);
    c.clip();
    for (const [i, {frame, image}] of thumbs.entries()) {
      const left = x(frame), next = i + 1 < thumbs.length ? x(thumbs[i + 1].frame) : Infinity;
      const wide = Math.min(this.slot, next - left);
      if (left > width || left + wide < 0 || !image.complete || !image.naturalWidth) continue;
      c.drawImage(image, 0, 0, image.naturalWidth * wide / this.slot,
        image.naturalHeight * this.crop, left, EDGE, wide, high);
      c.fillStyle = track;
      c.fillRect(left - 1, EDGE, 2, high);
    }
    c.fillStyle = back;
    if (end > head) c.fillRect(head, EDGE, end - head, high);
    c.restore();
    for (const frame of this.moments) {
      const at = x(frame);
      if (frame < this.oldest || frame > this.newest || at < -8 || at > width + 8) continue;
      c.fillStyle = pin;
      c.strokeStyle = track;
      c.lineWidth = 1.5;
      c.beginPath();
      c.moveTo(at - 5, EDGE); c.lineTo(at + 5, EDGE); c.lineTo(at + 5, EDGE + 15);
      c.lineTo(at, EDGE + 11); c.lineTo(at - 5, EDGE + 15); c.closePath();
      c.fill();
      c.stroke();
    }
    c.restore();
    c.fillStyle = edge;
    c.beginPath();
    c.roundRect(head - 4, 0, 8, height, 4);
    c.fill();
    c.fillStyle = now;
    c.beginPath();
    c.roundRect(head - 2.5, 1.5, 5, height - 3, 2.5);
    c.fill();
  }
}
