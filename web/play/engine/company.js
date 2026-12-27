/* Those who play along with a visitor: an AI as the second player, or one for each side, which
   somebody only watches. This finds the way through the menus, and knows when a game for two AIs
   has come to its end. The AI itself is in `partner.js`. */

import {BUTTONS, PLAYER} from "./core.js";
import {fits, Partner} from "./partner.js";

const EMPTY = 30;   // frames in which a machine that was switched on fills its memory
const HOLD = 5;     // frames that a button is held to get through a menu
const LATE = 5;     // seconds after which it is too late for the first of the buttons
// Two AIs begin anew after so many seconds without a round: at the title of the game, in which
// nobody has pressed anything, and all in all.
const TITLE = 2, STILL = 15, LOST = 45;

export class Company {
  /* `sides` are those of the AIs: 0 for the first player and 1 for the second. */
  constructor({about, network, sides, fps, random}) {
    this.partners = sides.map(side => new Partner({about, network, side, random,
      bit: name => BUTTONS.indexOf(name) + side * PLAYER}));
    // Two that are equally sure can take for ever, so one of them is less so: `looser`.
    if (this.alone) this.partners[1].most = about.looser ?? Infinity;
    // `still` and `lost` count the frames without a button and without a round, and `round` those
    // of a round. `helped`: somebody has pressed a button since the last round.
    Object.assign(this, {about, fps, script: null, still: 0, lost: 0, round: 0, title: false, helped: false,
      waits: null});
  }
  /* Whether nobody plays, and somebody only watches. */
  get alone() { return this.partners.length > 1; }

  /* The machine is at `frame`, and was switched on at `born`, or null if that is not known or
     somebody has gone another way since. An AI does not know the menus. So for two of them the
     file of the game says which buttons lead to the first round after switching on: [frame,
     button]. They may be loaded a little late. Who comes much later goes through the menus as
     always. */
  arrived({frame, born}) {
    const {watch} = this.about, since = frame - born;
    [this.still, this.lost, this.round, this.title] = [0, 0, 0, false];
    this.script = this.alone && born !== null && watch && since < watch[0][0] + LATE * this.fps
      ? watch : null;
    if (this.script) this.begun = Math.max(born, frame - watch[0][0]);
    // Just after switching on the memory is empty, which can look like anything.
    this.ready = born === null ? 0 : born + EMPTY;
    if (born === frame) this.helped = false;
  }
  /* Or the file has rules for the first of two AIs, which hold at any time. */
  get #findsItsWay() {
    return this.alone && !!(this.about.watch || this.about.menu.some(({side}) => side === 0));
  }
  #scripted(frame) {
    const now = frame - this.begun;
    if (!this.script || now > this.script.at(-1)[0] + HOLD) this.script = null;
    const step = this.script?.find(([at]) => now >= at && now < at + HOLD);
    return step ? 1 << BUTTONS.indexOf(step[1]) : 0;
  }

  /* The buttons of both players for the next frame. `held` are those of the visitor. */
  next(ram, held, frame) {
    // Somebody who has pressed a button is on their own way through the menu.
    const menu = this.#findsItsWay && !this.helped ? "soon" : true;
    if (frame < this.ready) {
      this.waits = menu;
      return held;
    }
    const [one] = this.partners, two = this.partners.at(-1), first = this.alone
      ? one.next(ram) | this.#scripted(frame) | (one.plays(ram) ? 0 : held) : held;
    const both = first | two.next(ram, first), on = two.plays(ram), {about} = this;
    // In a game for one the AI cannot join.
    this.waits = !on && (about.alone && fits(ram, about.alone) ? "alone" : menu);
    this.helped = !on && (this.helped || !!held);
    this.round = on ? this.round + 1 : 0;
    this.lost = on || this.script ? 0 : this.lost + 1;
    this.still = this.lost && !both ? this.still + 1 : 0;
    this.title = this.still > TITLE * this.fps && !!about.title && fits(ram, about.title);
    return both;
  }
  /* Two AIs have come to the end of the game, or are lost in its menus, or nobody wins a round for
     `long` seconds, in a game where two that defend well can go on for ever. Somebody who has pressed
     a button there may have begun a game of their own, which nobody may end. */
  get stuck() {
    return this.#findsItsWay && !this.helped
      && (this.round > (this.about.long ?? Infinity) * this.fps || this.title
        || this.still > STILL * this.fps || this.lost > LOST * this.fps);
  }

  /* Somebody has pressed a button. Returns whether they take the first controller from the AI
     that has played with itself. In a menu they only help it. */
  takeOver(ram) {
    this.script = null;
    if (!this.alone || !this.partners[0].plays(ram)) return false;
    this.partners.shift();
    this.partners[0].most = Infinity;
    return true;
  }
}
