/* Runs in the browser's sound thread and plays what `sound.js` sends. Pictures and
   sound have different clocks and pictures come unevenly, so it keeps a little sound
   ready. Every cut is bent into a smooth curve, because a jump is heard as a click. */

const READY = 2400;          // samples kept ready: 50 ms, or three frames
const ROOM = 1 << 15;
const FADE = 0.9963;         // left of a jump after each sample, as in the Game Boy

class Speaker extends AudioWorkletProcessor {
  constructor({processorOptions}) {
    super();
    this.wanted = processorOptions?.ready ?? READY;
    this.sides = [new Float32Array(ROOM), new Float32Array(ROOM)];
    this.written = this.read = 0;   // how many samples; they go round in `sides`
    this.playing = false;
    this.usual = this.wanted;       // samples ready, on average
    this.last = [0, 0];
    this.bend = [0, 0];
    this.port.onmessage = ({data}) => this.take(data);
  }

  /* Left and right in turn. `fresh` means they do not go on from the last ones. */
  take({samples, fresh}) {
    if (fresh) {
      this.read = this.written;
      this.playing = false;
      this.jump = true;
    }
    for (let i = 0; i < samples.length; i++)
      this.sides[i % 2][(this.written + (i >> 1)) % ROOM] = samples[i] / 32768;
    this.written += samples.length / 2;
    if (this.written - this.read > 4 * this.wanted) {
      this.read = this.written - this.wanted;
      this.jump = true;
    }
  }

  process(_, [out]) {
    const ready = this.written - this.read;
    if (!this.playing && ready >= this.wanted) {
      this.playing = this.jump = true;
      this.usual = ready;
    }
    // Clocks drift apart: go 0.3% faster or slower, which nobody hears.
    this.usual += (ready - this.usual) * 0.002;
    const off = this.usual / this.wanted - 1;
    const speed = Math.abs(off) < 0.3 ? 1 : 1 + 0.003 * Math.sign(off);
    for (let i = 0; i < out[0].length; i++) {
      const at = Math.floor(this.read), part = this.read - at;
      if (this.playing && at + 1 >= this.written) {
        this.playing = false;
        this.jump = true;
      }
      for (let side = 0; side < 2; side++) {
        const all = this.sides[side], here = all[at % ROOM];
        const value = this.playing ? here + (all[(at + 1) % ROOM] - here) * part : 0;
        if (this.jump) this.bend[side] = this.last[side] - value;
        out[side][i] = this.last[side] = value + this.bend[side];
        this.bend[side] *= FADE;
      }
      this.jump = false;
      if (this.playing) this.read += speed;
    }
    return true;
  }
}
registerProcessor("speaker", Speaker);
