/* The memory that a cartridge keeps while the power is off.

   A game may take half a minute to save, and half of a save is worthless. So only a memory
   that has been quiet for a while of the game's own time is a complete save. A DS game may
   write for many seconds what is there already, so there the chip has to rest, too. Until then
   nothing is stored but the machine itself, which goes on saving when it is opened again.
   Only the game makes a new save: rewinding, or loading a moment, never touches the one
   that is stored, and what it had not finished never counts.

   Some games never stop writing, as they use this memory for other things, too. After a
   minute of that it is stored without being complete, and never among the older versions. */

import {read, write, writeAll} from "./store.js";

const OLDER = 3, NEVER_ENDS = 60_000, OFTEN = 1400;   // versions, milliseconds
const NEVER_RESTS = 30_000;   // then the chip tells nothing, and the memory alone counts

export function same(a, b) {
  if (a?.length !== b?.length) return false;
  for (let at = 0; at < a?.length; at++) if (a[at] !== b[at]) return false;
  return true;
}
/* Some cartridges have a clock, which other emulators put behind the memory. It changes
   without a save. */
const memoryOf = data => data && data.subarray(0, data.length < 512 ? data.length
  : data.length & ~511);
export const sameButClock = (a, b) => same(memoryOf(a), memoryOf(b));
/* The emulator of the Mega Drive leaves out the end of a memory where nothing was ever written:
   there is only 255. So its memories have any length, and each byte counts. */
export function sameToTheEnd(a, b) {
  if (!a || !b) return a === b;
  const [short, long] = a.length < b.length ? [a, b] : [b, a];
  for (let at = 0; at < long.length; at++)
    if (long[at] !== (at < short.length ? short[at] : 255)) return false;
  return true;
}

/* Each byte that both have. The memories of all others keep their length, and only a file from
   another emulator can have more behind it. */
export function sameInBoth(a, b) {
  if (!a || !b) return a === b;
  const length = Math.min(a.length, b.length);
  return same(a.subarray(0, length), b.subarray(0, length));
}

/* `number` changes with each save, and tells which one a place belongs to. */
export function nextSave(old, data, complete = true) {
  const older = [...old?.older ?? []];
  if (old?.data && old.complete) older.unshift({data: old.data, when: old.when, complete: true});
  return {number: (old?.number ?? 0) + 1, data, when: new Date().toISOString(), complete,
    older: older.slice(0, OLDER)};
}
/* One from the list of `versions` takes the place of the present one, which becomes an older
   one. */
export function restored(stored, due, chosen) {
  const now = due ? nextSave(stored, due) : stored;
  const others = {...now, older: now.older.filter(({data}) => !same(data, chosen.data))};
  return {...nextSave(others, chosen.data), when: chosen.when};
}

/* The save of a game and that of its older file, which is only among the older versions. */
export const joined = (now, old) => now
  ? {...now, older: [...now.older, old, ...old.older].filter(({complete}) => complete)
    .map(({data, when}) => ({data, when, complete: true})).slice(0, OLDER)}
  : old;

export class SaveMemory {
  static async open(game, quiet, due, alike) {
    return new SaveMemory(game, await read("saves", game), quiet, due, alike);
  }
  /* `quiet`: how many milliseconds without a change make a save complete. `due` is what the
     game has saved and could not be stored yet. While the game writes,
     `first` is when that began, else null, `last` when the newest change came, and `used` when
     the chip was last seen at work. All
     times are those of the game: milliseconds in which it has run. `alike` tells whether two
     memories hold the same: one of the functions above. */
  constructor(game, stored, quiet, due = null, alike = sameButClock) {
    Object.assign(this, {game, stored, quiet, due, dueIsComplete: true, seen: null, first: null,
      last: 0, written: 0, now: 0, chip: 0, used: 0, alike});
  }
  /* What the game starts with. */
  get data() { return this.due ?? this.stored?.data ?? null; }
  get number() { return this.stored?.number ?? 0; }
  get busy() { return this.first !== null; }
  /* Whether the game has been writing for so long that this is no save. */
  get endless() { return this.busy && (this.stored?.complete === false
    || this.now - this.first >= NEVER_ENDS); }
  /* Whether a save may be under way. */
  mayBeBusy(memory) { return this.busy || (!!this.seen && !this.alike(memory, this.seen)); }

  /* Call this a few times a second while the game runs. If writing fails, it is tried again
     the next time. `place` is the machine that belongs to this memory. `sure`: somebody has
     found out that the game has finished. `chip` is what the core tells of the chip. True if
     there is a new save. */
  async look(memory, at, {place = null, sure = false, chip = 0} = {}) {
    this.#notice(memory, at, chip);
    const since = at - this.last, rests = Math.min(since, at - this.used) >= this.quiet;
    if (this.busy && (sure || rests || since >= Math.max(this.quiet, NEVER_RESTS))) {
      [this.due, this.dueIsComplete, this.first] = [this.seen, true, null];
    } else if (this.busy && !(this.due && this.dueIsComplete) && at - this.written >= OFTEN
      && this.endless) {
      [this.due, this.dueIsComplete, this.written] = [this.seen, false, at];
    }
    const {due, dueIsComplete, stored} = this;
    const known = !due || (this.alike(due, stored?.data) && (stored.complete || !dueIsComplete));
    return this.#write(known ? stored : nextSave(stored, due, dueIsComplete), place);
  }
  #notice(memory, at, chip) {
    this.now = at;
    if (chip !== this.chip) [this.chip, this.used] = [chip, at];
    this.seen ??= memory;
    if (this.alike(memory, this.seen)) return;
    // At first a game may only find out what kind of memory it has.
    const blank = !this.stored && [0, 255].some(value => memory.every(one => one === value));
    [this.seen, this.last] = [memory, at];
    if (!blank) this.first ??= at;
  }
  async #write(next, place) {
    const isNew = next !== this.stored;
    const {game, busy} = this, save = next?.number ?? 0;
    const done = () => { [this.stored, this.due] = [next, null]; };
    if (isNew && place) {
      // A place must never belong to a save that is not there. But there may be room for the save
      // alone, which is small.
      await writeAll(["saves", "places"], game, [next, {...place, save, busy}])
        .catch(async error => {
          await write("saves", game, next, true);
          done();
          throw error;
        });
    } else if (isNew) await write("saves", game, next, true);
    else if (place) await write("places", game, {...place, save, busy}, true);
    done();
    return isNew;
  }

  /* The machine now holds another memory, which is no new save. */
  wentBack(memory) { [this.seen, this.first] = [memory, null]; }
  /* The machine is one that was left before its save was known to be complete. */
  goesOn(memory, at) { [this.seen, this.first, this.last] = [memory, at, at]; }
  /* Whether the machine holds what is stored. */
  holds(memory) { return this.data === null || this.alike(memory, this.data); }

  /* Everything that can be restored, the newest first. */
  get all() { return versions(this.stored, this.due); }
  /* One of them by its number and, as another page or the game may have added one since the list
     was shown, by its time. */
  find(n, when) { return findIn(this.all, n, when); }
  async restore(chosen) {
    if (chosen.data !== this.data)
      await this.#write(restored(this.stored, this.due, chosen), null);
  }
}

/* The list that the page shows: what could not be stored yet, the save, and the older ones. */
export const findIn = (all, n, when) => when ? all.find(one => one.when === when) : all[n];
export const versions = (stored, due) => [...due ? [{data: due, when: null, complete: true}] : [],
  ...stored?.data ? [stored] : [], ...stored?.older ?? []];
