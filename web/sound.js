/* Sound, which is off until somebody asks for it. The samples come from the emulator
   and are played by `speaker.js`. */

export const RATE = 48_000;  // samples per second; the browser converts them if needed
export const VOLUME = 1;     // the core already leaves room in its samples

export class Sound {
  on = false;

  /* Whether there is any use in making samples now. */
  get heard() { return this.on && !!this.speaker && this.context.state === "running"; }

  /* Browsers only allow the first call after a click or a key. */
  async toggle() {
    this.on = !this.on;
    try {
      if (this.on) await (this.starting ??= this.#start());
    } catch (error) {
      this.on = false;
      this.starting = null;
      throw error;
    }
    this.#wake();
  }
  async #start() {
    const context = this.context = new AudioContext({sampleRate: RATE});
    context.resume();
    // Missing where the page came neither by HTTPS nor from this computer.
    if (!context.audioWorklet) throw new Error("the browser does not allow it here");
    await context.audioWorklet.addModule(new URL("speaker.js", import.meta.url));
    this.speaker = new AudioWorkletNode(context, "speaker",
      {numberOfInputs: 0, outputChannelCount: [2]});
    this.speaker.connect(new GainNode(context, {gain: VOLUME})).connect(context.destination);
    document.addEventListener("visibilitychange", () => this.#wake());
  }
  /* Let the sound device sleep while there is nothing to hear. */
  #wake() {
    if (!this.speaker) return;
    const wanted = () => this.on && !document.hidden;
    if (wanted()) return this.context.resume();
    this.play(new Int16Array(0), true);
    setTimeout(() => wanted() || this.context.suspend(), 100);  // time to fade out
  }

  /* `fresh` tells that these samples do not go on from the last ones. */
  play(samples, fresh) { this.speaker.port.postMessage({samples, fresh}); }
}

/* Turn the sound of some frames round and play it in the time of `frames` frames. The
   parts come last frame first, but each still runs forwards. */
export function turnRound(parts, frames) {
  const speed = Math.max(1, parts.length / frames);
  const back = new Int16Array(parts.reduce((sum, part) => sum + part.length, 0));
  let n = 0;
  for (const part of parts)
    for (let i = part.length - 2; i >= 0; i -= 2, n += 2) back.set(part.subarray(i, i + 2), n);
  const out = new Int16Array(2 * Math.floor(n / 2 / speed));
  for (let i = 0; i < out.length; i++) {
    // The average, or fast sound would hiss. It is quieter too, as it is shriller.
    const side = i % 2, from = Math.floor((i >> 1) * speed);
    const to = Math.floor(((i >> 1) + 1) * speed);
    let sum = 0;
    for (let k = from; k < to; k++) sum += back[2 * k + side];
    out[i] = sum / (to - from) / Math.sqrt(speed);
  }
  return out;
}
