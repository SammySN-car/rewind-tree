/* One running game in `../cores/dingbat.wasm`, see `../cores/dingbat/src/lib.rs`. */

export const BUTTONS = ["a", "b", "x", "y", "l", "r", "start", "select", "up", "down", "left",
  "right"];
export const SYSTEMS = {
  GB: {number: 1, width: 160, height: 144, fps: 4194304 / 70224, rate: 32768},
  GBA: {number: 2, width: 240, height: 160, fps: 16777216 / 280896, rate: 32768},
  DS: {number: 3, width: 256, height: 384, fps: 33513982 / 560190, rate: 32728},
};

/* The emulator has stopped for good, or refuses the game. */
export class CoreError extends Error {}

/* What a game learns of the time outside: seconds, and those between here and UTC. */
const zoneAt = seconds => -60 * new Date(1000 * seconds).getTimezoneOffset();

export class Core {
  constructor(module, system) {
    this.wasm = new WebAssembly.Instance(module, {}).exports;
    Object.assign(this, SYSTEMS[system]);
  }

  /* A part of the memory of the core. It is gone when that memory grows. */
  #view(at, length) { return new Uint8Array(this.wasm.memory.buffer, at, length); }
  #call(name, ...values) {
    try {
      return this.wasm[name](...values);
    } catch (error) {
      if (!(error instanceof WebAssembly.RuntimeError)) throw error;
      throw new CoreError(this.#why() || error.message);
    }
  }
  #why() { return new TextDecoder().decode(this.#view(this.wasm.error(), this.wasm.error_len())); }
  #out(length) { return this.#view(this.wasm.out(), length); }

  /* Where to write a game of this size, before `start`. */
  room(size) { return this.#view(this.#call("rom_room", size) >>> 0, size); }

  /* Switch on, with a save file if there is one. */
  start(save, clock) {
    const length = save?.length ?? 0;
    if (length) this.#view(this.#call("room", length) >>> 0, length).set(save);
    if (!this.#call("start", this.number, length, clock, zoneAt(clock)))
      throw new CoreError(this.#why());
  }

  /* One frame. `held` has a bit for each of BUTTONS, `touch` is y * 256 + x or -1. */
  run({held, touch, clock}, draw = true) {
    if (clock !== this.clock) [this.clock, this.zone] = [clock, zoneAt(clock)];
    this.#call("run", held, touch, clock, this.zone, draw);
  }
  picture() {
    const {width, height} = this;
    return new Uint32Array(this.wasm.memory.buffer, this.wasm.picture() >>> 0, width * height)
      .slice();
  }
  sound() {
    const {memory, sound, sound_len} = this.wasm;
    return new Int16Array(memory.buffer, sound() >>> 0, sound_len()).slice();
  }

  /* Copies the machine into `target`, or into a new buffer if that is too small. After its
     end there are only zeros. */
  state(target) {
    const length = this.#call("state"), state = this.#out(length);
    if (!(target?.byteLength >= length)) target = new ArrayBuffer(length + 65536 & ~65535);
    new Uint8Array(target, length).fill(0);
    const copy = new Uint8Array(target, 0, length);
    copy.set(state);
    return copy;
  }
  /* If this throws, nothing has changed. */
  load(state) {
    this.#view(this.#call("room", state.length) >>> 0, state.length).set(state);
    if (!this.#call("load")) throw new CoreError(this.#why());
  }
  battery() { return this.#out(this.#call("battery")).slice(); }
  /* Changes while a DS game uses the chip of its save memory, also if that stays the same. */
  chip() { return this.wasm.chip(); }
  off() { return !!this.wasm.off(); }
}
