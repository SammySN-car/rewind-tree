/* The worker of `history.js`, as the player asks it. Such a worker can hang, or be ended by
   the browser without a word. So while an answer is due it is asked whether it is there, and
   after some silence a new one takes its place. That one knows nothing of the history: its
   questions then fail, and the player begins a new one. All other work is done here instead. */

import {CHORES} from "./pictures.js";

const TICK = 500;                    // milliseconds between two questions
const PATIENT = 8, HURRIED = 3;      // how many may stay without an answer
const PAUSE = 10_000;                // milliseconds between two starts, if one was not enough

export class Helper {
  /* `hurried`: somebody waits for the end of the game. */
  hurried = false;
  #worker = null;
  #waiting = new Map();
  #number = 0;
  #silent = 0;
  #timer = null;
  #notBefore = 0;
  #starts = 0;

  ask(what, values, moved = []) {
    if (!this.#worker && !this.#start()) return this.#without(what, values);
    return new Promise((done, failed) => {
      const id = ++this.#number;
      // What can be done here has to stay here, so nothing of it is handed over.
      this.#waiting.set(id, {what, values, done, failed});
      this.#worker.postMessage({id, what, ...values}, CHORES[what] ? [] : moved);
      this.#timer ??= setInterval(() => this.#look(), TICK);
    });
  }

  #start() {
    const at = performance.now();
    if (at < this.#notBefore) return false;
    this.#notBefore = this.#starts++ ? at + PAUSE : at;
    this.#silent = 0;
    const worker = this.#worker = new Worker(new URL("history.js", import.meta.url),
      {type: "module"});
    worker.onmessage = ({data}) => {
      if (worker !== this.#worker) return;
      this.#silent = 0;
      if (data === "pong") return;
      const {done, failed} = this.#waiting.get(data.id);
      this.#waiting.delete(data.id);
      if (data.error === undefined) done(data.value);
      else failed(new Error(data.error));
    };
    worker.onerror = event => {
      event.preventDefault();
      if (worker === this.#worker) this.#replace();
    };
    return true;
  }
  #look() {
    if (!this.#waiting.size) {
      clearInterval(this.#timer);
      this.#timer = null;
      this.#silent = 0;
    } else if (++this.#silent > (this.hurried ? HURRIED : PATIENT)) this.#replace();
    else this.#worker?.postMessage("ping");
  }
  #replace() {
    console.warn("The worker of the history has stopped.");
    this.#worker.terminate();
    this.#worker = null;
    const left = [...this.#waiting.values()];
    this.#waiting.clear();
    for (const {what, values, done, failed} of left) this.#without(what, values).then(done, failed);
  }
  async #without(what, values) {
    if (!CHORES[what]) throw new Error("the history has stopped");
    return CHORES[what](values);
  }
}
