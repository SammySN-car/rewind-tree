/* While time runs backwards, the pictures that are undone leave the screen to the right,
   where the future is. How far each one is away is how long ago it was undone, in the
   game's own time, so a faster rewind also moves them faster. */

const PER_SECOND = 95;   // pixels that one second of the game is wide
const APART = 38;        // pixels between two pictures
const FADE = 260;        // milliseconds for the last ones to go

export class Wake {
  /* `canvas` covers the field behind the screen; `screen` is what the pictures leave. */
  constructor(canvas, screen) {
    Object.assign(this, {canvas, screen, left: [], spare: [], going: false, ended: 0});
    this.calm = matchMedia("(prefers-reduced-motion: reduce)");
  }

  /* Call this after each picture shown in a rewind, with the game's time in seconds.
     `picture` is a canvas, or a function that makes one. */
  add(picture, time) {
    if (this.calm.matches) return;
    if (!this.going) this.clear();
    this.going = true;
    this.time = time;
    const last = this.left.at(-1);
    if (last && (last.time - time) * PER_SECOND < APART) return;
    if (typeof picture === "function") picture = picture();
    const copy = this.spare.pop() ?? document.createElement("canvas");
    if (copy.width !== picture.width) copy.width = picture.width;
    if (copy.height !== picture.height) copy.height = picture.height;
    copy.getContext("2d").drawImage(picture, 0, 0);
    this.left.push({copy, time});
  }
  end(now = performance.now()) {
    if (this.going) [this.going, this.ended] = [false, now];
  }
  clear() {
    this.spare.push(...this.left.splice(0).map(({copy}) => copy));
  }

  /* Call this once per screen refresh; it only works when there is something to show. */
  draw(now) {
    if (!this.left.length) return;
    const {canvas} = this, c = canvas.getContext("2d");
    const field = canvas.getBoundingClientRect(), box = this.screen.getBoundingClientRect();
    const width = Math.round(field.width), height = Math.round(field.height);
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    c.clearRect(0, 0, width, height);
    c.imageSmoothingEnabled = false;
    const x = box.x - field.x, y = box.y - field.y;
    const room = Math.max(60, Math.min(300, width - x - box.width + 20));
    const gone = this.going ? 0 : (now - this.ended) / FADE;
    const far = ghost => (ghost.time - this.time) * PER_SECOND + 60 * gone;
    while (this.left.length && far(this.left[0]) > room)
      this.spare.push(this.left.shift().copy);
    if (gone >= 1) return this.clear();
    // Only what the screen does not hide anyway: most of each picture is behind it.
    c.save();
    c.beginPath();
    c.rect(x + box.width - 8, 0, width, height);
    c.clip();
    for (const ghost of this.left) {
      const away = far(ghost), size = 1 - away / 1100;
      c.globalAlpha = Math.max(0, 0.75 * (1 - away / room) * (1 - gone));
      const w = box.width * size, h = box.height * size;
      c.drawImage(ghost.copy, x + box.width - w + away, y + (box.height - h) / 2, w, h);
    }
    c.restore();
  }
}
