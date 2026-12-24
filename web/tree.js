/* The tree of moves: one square per move, one lane per attempt. Time runs to the right.
   The longest attempt from each point goes straight on; the others hang below it. Long
   attempts are cut into rows that read like lines of text. */

const EDGE = 20, ROW_GAP = 16;

export class TreeView {
  /* The canvas lies under `scroller`, whose only child gives it something to scroll.
     `pick` is called with a node when somebody chooses it. */
  constructor(scroller, canvas, pick) {
    const spacer = scroller.firstElementChild;
    Object.assign(this, {scroller, canvas, pick, spacer});
    const coarse = matchMedia("(pointer: coarse)").matches;
    [this.dx, this.dy] = coarse ? [24, 26] : [18, 20];
    this.dirty = true;
    this.nodes = [];
    const redraw = () => { this.dirty = true; };
    scroller.addEventListener("scroll", redraw, {passive: true});
    new ResizeObserver(redraw).observe(scroller);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
    // Without this a click would move the arrow keys from the game to the tree.
    spacer.addEventListener("mousedown", event => event.preventDefault());
    spacer.addEventListener("click", event => {
      const node = this.at(event);
      if (node) pick(node, "click");
    });
    spacer.addEventListener("mousemove", event => {
      spacer.style.cursor = this.at(event) ? "pointer" : "";
    });
    scroller.addEventListener("keydown", event => this.key(event));
  }

  show(root, current) {
    this.root = root;
    this.current = current;
    this.dirty = this.moved = true;
  }

  key(event) {
    if (!this.root || event.ctrlKey || event.metaKey || event.altKey) return;
    const now = this.current, row = this.nodes.filter(n => n.depth === now.depth);
    row.sort((a, b) => a.lane - b.lane);
    const to = {
      ArrowLeft: now.parent, ArrowRight: now.main,
      ArrowUp: row[row.indexOf(now) - 1], ArrowDown: row[row.indexOf(now) + 1],
      Home: this.root, End: this.nodes.at(-1),
    };
    if (!(event.key in to)) return;
    event.preventDefault();
    if (to[event.key]) this.pick(to[event.key], "key");
  }

  at(event) {
    const box = this.spacer.getBoundingClientRect(), near = 0.7 * this.dy;
    const x = event.clientX - box.left, y = event.clientY - box.top;
    let best = null, least = near * near;
    for (const node of this.nodes) {
      const d = (this.x(node) - x) ** 2 + (this.y(node) - y) ** 2;
      if (d < least) [best, least] = [node, d];
    }
    return best;
  }

  x(node) { return EDGE + this.dx * (node.depth % this.perRow); }
  /* Where `lane` is in the row that has this depth. */
  y(node, lane = node.lane) {
    const row = this.rows[Math.floor(node.depth / this.perRow)];
    return row.top + this.dy * row.lanes.indexOf(lane);
  }

  layout(width) {
    // Parents come before their children in this list.
    const nodes = this.nodes = [this.root];
    for (let i = 0; i < nodes.length; i++) nodes.push(...nodes[i].kids);
    for (let i = nodes.length - 1; i >= 0; i--) {
      const node = nodes[i];
      node.reach = node.depth;
      node.main = null;
      for (const kid of node.kids)
        if (kid.reach >= node.reach) [node.reach, node.main] = [kid.reach, kid];
    }
    // `used[d]` is the lowest row taken at depth d. A branch goes below everything
    // between its fork and its end, and later forks first, so no lines cross.
    const used = [], waiting = [{head: this.root, fork: 0}];
    while (waiting.length) {
      const {head, fork} = waiting.pop();
      let lane = 0;
      for (let d = fork; d <= head.reach; d++) lane = Math.max(lane, (used[d] ?? -1) + 1);
      for (let d = fork; d <= head.reach; d++) used[d] = lane;
      for (let node = head; node; node = node.main) {
        node.lane = lane;
        const side = node.kids.filter(kid => kid !== node.main);
        side.sort((a, b) => b.reach - a.reach);
        for (const kid of side) waiting.push({head: kid, fork: node.depth});
      }
    }
    // Each row only gets the lanes that are used in it.
    this.perRow = Math.max(4, Math.floor((width - 2 * EDGE) / this.dx) + 1);
    const lanes = Array.from({length: Math.floor(this.root.reach / this.perRow) + 1},
      () => new Set());
    for (const node of nodes)
      for (const d of node.parent ? [node.depth - 1, node.depth] : [node.depth])
        lanes[Math.floor(d / this.perRow)].add(node.lane);
    let top = EDGE;
    this.rows = lanes.map(set => {
      const row = {top, lanes: [...set].sort((a, b) => a - b)};
      top += this.dy * set.size + ROW_GAP;
      return row;
    });
    this.height = top - ROW_GAP - this.dy + EDGE;
  }

  /* Call once per screen refresh; it only works when something changed. */
  draw() {
    if (!this.dirty || !this.root) return;
    this.dirty = false;
    const {scroller, canvas, dx, dy} = this;
    const width = scroller.clientWidth, height = scroller.clientHeight;
    if (this.moved || width !== this.width) {
      this.layout(width);
      this.spacer.style.height = `${this.height}px`;
      if (this.moved) {  // keep "you are here" in sight
        const y = this.y(this.current), margin = 1.5 * dy, from = scroller.scrollTop;
        if (y < from + margin) scroller.scrollTop = y - margin;
        else if (y > from + height - margin) scroller.scrollTop = y - height + margin;
      }
      [this.moved, this.width] = [false, width];
    }
    const scale = devicePixelRatio;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const style = getComputedStyle(canvas);
    const [ink, faint, paper, here, back] = ["--ink", "--faint", "--raised", "--now",
      "--back"]
      .map(name => style.getPropertyValue(name));
    const c = canvas.getContext("2d");
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.translate(0, -scroller.scrollTop);
    const route = new Set();
    for (let node = this.current; node; node = node.parent) route.add(node);
    const top = scroller.scrollTop - 2 * dy, bottom = top + height + 4 * dy;
    const seen = this.nodes.filter(node => this.y(node) > top && this.y(node) < bottom);
    for (const bold of [false, true]) {
      c.beginPath();
      for (const node of this.nodes) {
        const {parent} = node;
        if (!parent || route.has(node) !== bold) continue;
        const y = this.y(parent, node.lane), newRow = node.depth % this.perRow === 0;
        if (y < top && this.y(node) < top || this.y(parent) > bottom) continue;
        c.moveTo(this.x(parent), this.y(parent));
        c.lineTo(this.x(parent), y);
        c.lineTo(newRow ? width : this.x(node), y);
        if (newRow) c.moveTo(0, this.y(node));
        c.lineTo(this.x(node), this.y(node));
      }
      c.strokeStyle = bold ? ink : faint;
      c.lineWidth = bold ? 3 : 1.5;
      c.stroke();
    }
    // What a rewind has undone so far, from where it began to "you are here".
    if (this.undone) {
      c.beginPath();
      for (let node = this.undone; node?.parent && node !== this.current; node = node.parent) {
        const y = this.y(node.parent, node.lane), newRow = node.depth % this.perRow === 0;
        c.moveTo(this.x(node.parent), this.y(node.parent));
        c.lineTo(this.x(node.parent), y);
        c.lineTo(newRow ? width : this.x(node), y);
        if (newRow) c.moveTo(0, this.y(node));
        c.lineTo(this.x(node), this.y(node));
      }
      c.strokeStyle = back;
      c.lineWidth = 3;
      c.stroke();
    }
    for (const node of seen)
      mark(c, this.x(node), this.y(node), node.kind, route.has(node), {ink, faint, paper});
    const x = this.x(this.current), y = this.y(this.current), {kind} = this.current;
    c.beginPath();
    c.roundRect(x - 9, y - 9, 18, 18, 6);
    c.fillStyle = here;
    c.strokeStyle = ink;
    c.lineWidth = 2;
    c.fill();
    c.stroke();
    if (kind !== "moved") mark(c, x, y, kind, true, {ink: "#17201e", faint, paper: here});
  }
}

/* The same signs as in the search viewer: start, move, fall and exit. */
export function mark(c, x, y, kind, onRoute, {ink, faint, paper}) {
  c.save();
  c.translate(x, y);
  c.lineCap = "round";
  c.lineJoin = "round";
  const tile = half => {
    c.beginPath();
    c.roundRect(-half, -half, 2 * half, 2 * half, half / 2);
    c.fill();
  };
  c.strokeStyle = c.fillStyle = ink;
  if (kind === "fell") {
    c.fillStyle = paper;
    tile(6);
    c.lineWidth = 3;
    c.beginPath();
    c.moveTo(-4, -4); c.lineTo(4, 4); c.moveTo(4, -4); c.lineTo(-4, 4);
    c.stroke();
  } else if (kind === "won") {
    c.fillStyle = paper;
    tile(7);
    c.lineWidth = 4;
    c.beginPath();
    c.moveTo(-4, 6); c.lineTo(-4, -1); c.arc(0, -1, 4, Math.PI, 0); c.lineTo(4, 6);
    c.stroke();
  } else if (kind === "start") {
    tile(7);
    c.fillStyle = paper;
    c.beginPath();
    c.arc(0, 0, 3.5, 0, 7);
    c.fill();
  } else {
    c.fillStyle = onRoute ? ink : paper;
    c.strokeStyle = onRoute ? ink : faint;
    c.lineWidth = 1.5;
    tile(4.5);
    c.stroke();
  }
  c.restore();
}
