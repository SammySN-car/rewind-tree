/* One running game in one of the emulators of `../cores/`. They all have the functions of
   `../cores/dingbat/src/lib.rs`; `../cores/libretro/shim.c` gives them to the others. */

import {cartFor} from "./cart.js";
import {chipFor, flashOf, isFlash, withFlash} from "./flash.js";
import {SYSTEMS} from "./systems.js";

export const BUTTONS = ["a", "b", "x", "y", "l", "r", "start", "select", "up", "down", "left",
  "right", "l2", "r2"];
export const PLAYER = BUTTONS.length;   // the bits of each player

const TWICE = 64 << 20;
const KEPT = 0x5045454B;   // the end of a state with the memory of the cartridge behind it

/* The emulator has stopped for good, or refuses the game. */
export class CoreError extends Error {}

/* What a game learns of the time outside: seconds, and those between here and UTC. */
const zoneAt = seconds => -60 * new Date(1000 * seconds).getTimezoneOffset();

/* The C library asks for files, a console and so on. It gets nothing, and is told so. */
function nothing(module) {
  const all = {}, NOT_HERE = 52, NO_SUCH_FILE = -44;
  for (const {module: from, name, kind} of WebAssembly.Module.imports(module))
    if (kind === "function") (all[from] ??= {})[name] = () => {
      if (/exit|abort|throw/.test(name)) throw new WebAssembly.RuntimeError("it has stopped");
      return name.startsWith("__syscall") ? NO_SUCH_FILE : NOT_HERE;
    };
  return all;
}

export class Core {
  blind = false;   // whether nothing has to be drawn, see `cart.js`
  constructor(module, system) {
    Object.assign(this, {module, system});
    this.#make();
    const {number, width, height, fps, rate, buttons, main = "a"} = SYSTEMS[system];
    Object.assign(this, {number, width, height, fps, rate, buttons, main});
  }

  #make() {
    const imports = {...nothing(this.module), cart: cartFor(() => this.wasm, () => this.blind)};
    this.wasm = new WebAssembly.Instance(this.module, imports).exports;
    this.wasm._initialize?.();
    if (this.plugged) this.plug(this.plugged);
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
  room(size) {
    const whole = this.#savesInGame ? chipFor(size) : size;
    this.place = this.#call("rom_room", whole) >>> 0;
    this.size = whole;
    this.#view(this.place + size, whole - size).fill(255);
    return this.game = this.#view(this.place, size);
  }
  get #savesInGame() { return this.system === "NGP"; }

  /* Switch on, with a save file if there is one. */
  start(save, clock) {
    // The game's bytes for a `twin`. Some games are too large to be there twice.
    if (this.game && this.system !== "DS" && this.game.length <= TWICE) this.rom = this.game.slice();
    // An emulator without states of its own is new each time: then nothing is left of before.
    else if (this.wasm.mark) {
      this.#make();
      this.room(this.rom.length).set(this.rom);
    }
    this.game = null;
    const flash = this.#savesInGame && isFlash(save) ? save : null;
    const length = this.#savesInGame ? 0 : save?.length ?? 0;
    if (length) this.#view(this.#call("room", length) >>> 0, length).set(save);
    if (!this.#call("start", this.number, length, clock, this.#zone(clock)))
      throw new CoreError(this.#why());
    if (flash) this.#load(withFlash(this.state(), flash));
    const {width, height, fps, rate} = this.wasm;
    if (width) Object.assign(this, {width: width(), height: height(), fps: fps(),
      rate: Math.round(rate())});
  }

  /* Two players who are far from each other have the time of day of neither. */
  #zone(clock) { return this.abroad ? 0 : zoneAt(clock); }

  /* How many play. Some games ask whether there is a second controller. */
  plug(players) { this.wasm.players?.(this.plugged = players); }

  /* Another machine with the same game, for trying things out, or null. */
  twin(clock) {
    if (!this.rom) return null;
    const twin = new Core(this.module, this.system);
    twin.room(this.rom.length).set(this.rom);
    twin.plug(this.plugged ?? 1);
    twin.start(null, clock);
    twin.rom = null;
    return twin;
  }

  /* A new machine with the same game, which was just switched on, or goes on from `state`. An
     emulator may know more than its states tell. Of that nothing is left here, so everybody who
     does this with the same state has the same machine. */
  again(clock, state = null) {
    const next = new Core(this.module, this.system), {rom, place, size, abroad, plugged} = this;
    next.room(size).set(rom ?? this.#view(place, size));
    next.abroad = abroad;
    next.plug(plugged ?? 1);
    next.start(null, clock);
    if (state) next.load(state);
    return next;
  }

  /* One frame. `held` has a bit for each of BUTTONS, and from the bit PLAYER on those of a
     second player. `touch` is y * 256 + x or -1. */
  run({held, touch, clock}, draw = true) {
    if (clock !== this.clock) [this.clock, this.zone] = [clock, this.#zone(clock)];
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
     end there are only zeros. An emulator without states of its own is copied as a whole, see
     `../cores/libretro/shim.c`. That of the Mega Drive leaves out the memory of the cartridge, so
     it is put behind the rest, with its length. */
  state(target) {
    const {wasm} = this, memory = this.#leavesOut ? this.#memory() : null;
    const own = wasm.mark ? wasm.used() : this.#call("state");
    const state = wasm.mark ? this.#view(0, own) : this.#out(own);
    const length = own + (memory ? memory.length + 8 : 0);
    if (!(target?.byteLength >= length)) target = new ArrayBuffer(length + 65536 & ~65535);
    new Uint8Array(target, length).fill(0);
    const copy = new Uint8Array(target, 0, length);
    copy.set(state);
    if (memory) {
      copy.set(memory, own);
      const end = new DataView(target, length - 8);
      end.setUint32(0, memory.length, true);
      end.setUint32(4, KEPT, true);
    }
    if (wasm.mark) {   // what the next frame makes anew
      const picture = wasm.picture() >>> 0;
      copy.fill(0, wasm.stack(), wasm.stack_end())
        .fill(0, picture, picture + 4 * this.width * this.height);
    }
    return copy;
  }
  /* If this throws, nothing has changed. */
  load(state) {
    if (this.wasm.mark) return this.#become(state);
    let memory = null;
    if (this.#leavesOut && state.length > 8) {
      const end = new DataView(state.buffer, state.byteOffset + state.length - 8);
      const from = state.length - 8 - end.getUint32(0, true);
      // An older one has no such end, and then the cartridge stays as it is.
      if (end.getUint32(4, true) === KEPT && from >= 0)
        [memory, state] = [state.subarray(from, -8), state.subarray(0, from)];
    }
    this.#load(state);
    if (!memory) return;
    const now = this.#memory();
    if (now.length === memory.length && now.every((byte, i) => byte === memory[i])) return;
    // Only a machine that is switched on takes another one.
    const {clock = 0} = this;
    if (memory.length) this.#view(this.#call("room", memory.length) >>> 0, memory.length).set(memory);
    if (!this.#call("start", this.number, memory.length, clock, this.#zone(clock)))
      throw new CoreError(this.#why());
    this.#load(state);
  }
  #load(state) {
    this.#view(this.#call("room", state.length) >>> 0, state.length).set(state);
    if (!this.#call("load", state.length)) throw new CoreError(this.#why());
  }
  get #leavesOut() { return SYSTEMS[this.system].core === "genesis"; }
  /* That memory without its end, where nothing was ever written and all is 255. Until the first
     picture the emulator hands that out, too. */
  #memory() {
    const memory = this.battery();
    let {length} = memory;
    while (length && memory[length - 1] === 255) length--;
    return memory.subarray(0, length);
  }
  #become(state) {
    const {mark, mark_len, used, memory} = this.wasm, at = mark(), before = used();
    if (!this.#view(at, mark_len()).every((byte, i) => byte === state[at + i]))
      throw new CoreError("it belongs to another version of this emulator");
    const missing = state.length - memory.buffer.byteLength;
    if (missing > 0) memory.grow(Math.ceil(missing / 65536));
    this.#view(0, state.length).set(state);
    // The emulator may count on zeros in what it has not used yet.
    if (before > state.length) this.#view(state.length, before - state.length).fill(0);
  }
  /* The memory of the console itself, not a copy, or null. It is gone when more is needed. */
  ram() {
    const length = this.wasm.ram_len?.() ?? 0;
    return length ? this.#view(this.wasm.ram() >>> 0, length) : null;
  }
  battery() {
    if (this.#savesInGame) return flashOf(this.#out(this.#call("state")));
    return this.#out(this.#call("battery")).slice();
  }
  /* Changes while a DS game uses the chip of its save memory, also if that stays the same. */
  chip() { return this.wasm.chip(); }
  off() { return !!this.wasm.off(); }
}
