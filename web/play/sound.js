/* Sound from the player program, played by `speaker.js` with a small steady reserve. */

const READY = 0.06;   // seconds kept ready
/* What has not happened yet when the sound is closed is refused. That harms nobody. */
const quietly = promise => { promise?.catch(() => {}); };

export class Sound {
  /* Browsers allow sound only after a click or a key; `asleep` is called when that is
     still missing, and again with false when it is there. */
  constructor(asleep) {
    Object.assign(this, {asleep, on: true, volume: 0.7, rate: 0, fresh: true});
    const wake = () => {
      if (this.context?.state === "suspended" && !this.resting) quietly(this.context.resume());
    };
    for (const type of ["pointerdown", "keydown"]) addEventListener(type, wake, true);
  }

  set(on, volume) {
    [this.on, this.volume] = [on, volume];
    this.#level();
  }
  #level() {
    const {gain, context} = this;
    gain?.gain.setTargetAtTime(this.on ? this.volume ** 2 : 0, context.currentTime, 0.015);
  }

  /* One message: 8 bytes of head, then left and right in turn. */
  take(data) {
    const rate = new DataView(data).getUint32(4, true);
    if (rate !== this.rate) this.#start(rate);
    if (!this.speaker || !this.on || this.context.state !== "running") return;
    this.speaker.port.postMessage({samples: new Int16Array(data, 8), fresh: this.fresh});
    this.fresh = false;
  }
  async #start(rate) {
    this.stop();
    this.rate = rate;
    const context = this.context = new AudioContext({sampleRate: rate});
    context.onstatechange = () => {
      if (context === this.context) this.asleep(context.state === "suspended" && !this.resting);
    };
    try {
      await context.audioWorklet.addModule(new URL("speaker.js", import.meta.url));
    } catch {
      return;   // the browser has no sound for this page
    }
    if (context !== this.context) return;
    this.speaker = new AudioWorkletNode(context, "speaker", {numberOfInputs: 0,
      outputChannelCount: [2], processorOptions: {ready: Math.round(READY * rate)}});
    this.gain = new GainNode(context, {gain: 0});
    this.speaker.connect(this.gain).connect(context.destination);
    this.#level();
    this.asleep(context.state === "suspended");
  }

  /* What comes next does not go on from what was heard last. */
  cut() { this.fresh = true; }
  rest(on) {
    this.resting = on;
    quietly(on ? this.context?.suspend() : this.context?.resume());
    this.cut();
  }
  stop() {
    quietly(this.context?.close());
    this.context = this.speaker = this.gain = null;
    this.rate = 0;
    this.cut();
  }
}
