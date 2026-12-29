/* The emulator Play! as a PlayStation 2 for the page: starts a program or disc, and saves. */

const DATA = "/home/web_user/.local/share/Play Data Files/vfs";
const CARDS = ["mc0", "mc1"];
const MOMENT = "/work/moment";
/* Moments of another build do not fit. Change this with Play.wasm. */
export const BUILD = 1;

/* The emulator asks for pieces of the disc here. */
class Disc {
  constructor(machine) { Object.assign(this, {machine, file: null, done: false, failed: null}); }
  read(to, from, size) {
    this.done = false;
    this.file.slice(from, from + size).arrayBuffer().then(piece => {
      this.machine.HEAPU8.set(new Uint8Array(piece), to);
      this.done = true;
    }, error => this.failed?.(error));
  }
  getFileSize() { return this.file.size; }
  isDone() { return this.done; }
}

const pause = time => new Promise(done => setTimeout(done, time));

export class Machine {
  /* `cards` are the files that `cards()` gave. `ended` is called if it stops by itself. */
  static async start(file, {cards = [], ended}) {
    const at = name => new URL(`core/${name}`, import.meta.url).href;
    const [{default: Play}, driver] = await Promise.all([import("./core/Play.js"),
      fetch(at("LIBSD")).then(answer => {
        if (!answer.ok) throw new Error(`the answer was ${answer.status}`);
        return answer.arrayBuffer();
      })]);
    const own = new Machine();
    let failed = null;
    const stop = error => {
      if (own.over) return;
      own.over = true;
      console.warn("The machine stopped:", error);
      failed?.(new Error("the emulator could not start"));
      ended?.();
    };
    const emulator = await Promise.race([new Promise((_, no) => { failed = no; }),
      Play({locateFile: at, mainScriptUrlOrBlob: at("Play.js"), onAbort: stop,
        print: text => console.debug(text), printErr: text => console.debug(text)})]);
    // A thread that fails says so as an error of the page.
    addEventListener("error", ({message, filename, error}) => {
      if (/core\/Play|worker|WebAssembly|RuntimeError/i.test(`${filename} ${message} ${error?.name}`))
        stop(message);
    });
    own.emulator = emulator;
    const {FS} = emulator, disc = new Disc(emulator);
    disc.failed = stop;
    emulator.discImageDevice = disc;
    FS.mkdirTree("/work");
    emulator.ccall("initVm", "", [], []);
    // The machine's own sound driver would be Sony's. This one is free, and does the same.
    for (const folder of ["rom0", ...CARDS]) FS.mkdirTree(`${DATA}/${folder}`);
    FS.writeFile(`${DATA}/rom0/LIBSD`, new Uint8Array(driver));
    for (const {name, data} of cards) {
      FS.mkdirTree(`${DATA}/${name.slice(0, name.lastIndexOf("/"))}`);
      if (data) FS.writeFile(`${DATA}/${name}`, data);
    }
    if (/\.elf$/i.test(file.name)) {
      FS.writeFile("/work/program.elf", new Uint8Array(await file.arrayBuffer()));
      emulator.bootElf("/work/program.elf");
    } else {
      disc.file = file;
      // It goes by the ending to tell what kind of disc this is.
      emulator.bootDiscImage(`disc${file.name.match(/\.\w+$/)?.[0].toLowerCase() ?? ".iso"}`);
    }
    return own;
  }

  pause() { this.emulator.pause(); }
  resume() { this.emulator.resume(); }
  speed(percent) { this.emulator.setSpeed(percent); }
  volume(percent) { this.emulator.setVolume(percent); }
  button(pad, number, value) { this.emulator.setButton(pad, number, value); }
  /* What went by in the machine, and what of the real time it did not need, in milliseconds */
  get time() { return this.emulator.getMachineTime(); }
  get idle() { return this.emulator.getIdleTime(); }

  /* Everything on both memory cards, folders without data. */
  cards() {
    const {FS} = this.emulator, found = [];
    const look = folder => {
      for (const name of FS.readdir(`${DATA}/${folder}`)) {
        if (name === "." || name === "..") continue;
        const path = `${folder}/${name}`, {mode, size, mtime} = FS.stat(`${DATA}/${path}`);
        if (FS.isDir(mode)) {
          found.push({name: `${path}/`});
          look(path);
        } else {
          found.push({name: path, size, changed: +mtime,
            get data() { return FS.readFile(`${DATA}/${path}`); }});
        }
      }
    };
    CARDS.forEach(look);
    return found;
  }

  async #done() {
    for (let left = 1000; left; left--) {
      const result = this.emulator.stateResult();
      if (result >= 0) return result === 1;
      await pause(20);
    }
    return false;
  }
  async save() {
    this.emulator.saveState(MOMENT);
    return await this.#done() ? this.emulator.FS.readFile(MOMENT) : null;
  }
  async load(state) {
    this.emulator.FS.writeFile(MOMENT, state);
    this.emulator.loadState(MOMENT);
    return this.#done();
  }
}
