/* The connection to a game's engine, whatever carries it. When it is cut, it finds its
   way back by itself, but it never fights another window for the game.

   A channel has `send(message)` and `close()`, and calls `onmessage` with an object, or
   with an ArrayBuffer for pictures and sound, and `onclose` when it was cut. */

const WAITS = [300, 700, 1500, 3000, 5000];   // milliseconds before each new try

export class Link {
  /* `on` has a function for each kind of message, and `picture`, `sound` and `state`.
     The states are connecting, live, lost, gone, closed and error. */
  constructor(connect, retry, on) {
    Object.assign(this, {connect, retry, on, tries: 0, left: false});
    this.open();
  }

  async open() {
    clearTimeout(this.timer);
    const turn = this.turn = {};   // what comes from an older channel no longer counts
    const mine = () => turn === this.turn && !this.left;
    this.channel = null;
    this.over = false;
    if (!this.tries) this.on.state("connecting");
    let channel;
    try {
      const made = this.connect(progress => mine() && this.on.progress(progress));
      const hear = data => mine() && this.hear(data);
      const cut = () => mine() && this.cut();
      // Before anything is waited for, or the first messages would be missed.
      if (!(made instanceof Promise)) Object.assign(made, {onmessage: hear, onclose: cut});
      channel = await made;
      Object.assign(channel, {onmessage: hear, onclose: cut});
    } catch (error) {
      if (mine()) this.stop("error", error.message);
      return;
    }
    if (mine()) this.channel = channel;
    else channel.close();
  }

  hear(data) {
    if (data instanceof ArrayBuffer) {
      const kind = new DataView(data).getUint8(0);
      if (kind === 1) this.on.picture(data);
      else if (kind === 2) this.on.sound(data);
      return;
    }
    if (this.over) return;
    const {type} = data;
    if (type === "ready") {
      this.tries = 0;
      this.on.ready(data);
      this.on.state("live");
    } else if (type === "closed") this.stop(type, data.reason);
    else if (type === "error") this.stop(type, data.text, data.save);
    else this.on[type]?.(data);
  }
  /* `offer`: whether the save should be offered as a file. */
  stop(state, text, offer = false) {
    this.over = true;
    this.on.state(state, text, offer);
  }
  cut() {
    if (this.over) return;
    if (!this.retry) return this.stop("error", "");
    if (this.tries === WAITS.length) return this.on.state("gone");
    this.on.state("lost");
    this.timer = setTimeout(() => this.open(), WAITS[this.tries++]);
  }

  send(message) { this.channel?.send(message); }
  again() {
    this.tries = 0;
    this.channel?.close();   // first, as an engine may let only one play a game
    this.open();
  }
  leave() {
    this.left = true;
    clearTimeout(this.timer);
    this.channel?.close();
  }
}
