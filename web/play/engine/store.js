/* What this browser keeps of the games, in one database. A game goes by the SHA-256 of
   its file.

   games    what is known of a game: title, last picture, how long it was played
   files    the game's file, and the patch for it, if the visitor wants them kept
   saves    the memory of the cartridge, with three older versions
   places   the machine where the game was left
   moments  number, time and picture of the places the visitor has kept, by [game, n]
   states   the machines that belong to them */

const NAME = "rewind-tree.play", VERSION = 1;
export const STORES = ["games", "files", "saves", "places", "moments", "states"];

/* If somebody leaves this page while Chrome makes the database for it, that is never finished, and
   nobody gets an answer about it until the browser is closed. As nothing can be in it, another
   one takes its place, and stays the one that is used. */
const OTHER = `${NAME}.2`;
const SOON = 2500, LATE = 10_000;   // milliseconds
const within = (time, promise) => new Promise((done, failed) => {
  setTimeout(() => failed(new DOMException("no answer", "TimeoutError")), time);
  promise.then(done, failed);
});
/* The names of those that are there, or null where the browser does not tell. */
const names = () => within(SOON, indexedDB.databases())
  .then(all => all.map(({name}) => name)).catch(() => null);

let opened = null;
function database() {
  opened ??= (async () => {
    const there = globalThis.indexedDB?.databases ? await names() : null;
    if (there?.includes(OTHER)) return within(LATE, openAs(OTHER));
    const first = openAs(NAME);
    try {
      return await within(there && !there.includes(NAME) ? SOON : LATE, first);
    } catch (error) {
      if (error.name !== "TimeoutError") throw error;
      first.then(base => base.close(), () => {});   // too late
      const now = there && await names();
      if (!now || now.includes(NAME)) throw error;
      console.warn("The database does not answer. Another one is used.");
      return within(LATE, openAs(OTHER));
    }
  })().catch(error => {
    if (isDenied(error) || error?.name === "TimeoutError") {
      silent = error.name === "TimeoutError";
      return passing = new Passing();
    }
    opened = null;
    throw explained(error);
  });
  return opened;
}
function openAs(name) {
  return new Promise((done, failed) => {
    const asked = indexedDB.open(name, VERSION);
    asked.onupgradeneeded = () => {
      // There may be some already, from an earlier version.
      for (const store of STORES)
        if (!asked.result.objectStoreNames.contains(store)) asked.result.createObjectStore(store);
    };
    asked.onsuccess = () => {
      const base = asked.result;
      // Somebody deletes the data of this site, or a later version of the page is open.
      base.onclose = base.onversionchange = () => {
        base.close();
        opened = null;
      };
      done(base);
    };
    asked.onerror = () => failed(asked.error);
  });
}
/* The words are for the visitor. What the browser says is the cause, for the console. */
function explained(error) {
  const text = error?.name === "QuotaExceededError"
    ? "there is no room left for this site on this device"
    : isDenied(error) ? "this browser keeps nothing for this page, as in a private window"
      : "the browser could not do it";
  return new Error(text, {cause: error});
}

/* ---- where nothing may be kept ---- */

/* Somebody has blocked the data of this site. Chrome has no name of its own for that. */
const isDenied = error => ["InvalidStateError", "SecurityError"].includes(error?.name)
  || error?.name === "UnknownError" && /denied/i.test(error.message);

/* Then this takes the place of the database, for as long as this page or worker lives. A running
   game finds its places and moments there. But a save or a file is refused, so that nobody
   believes it is safe, and the player gets the save as a file. */
let passing = null, silent = false;   // `silent`: it is there, but does not answer
class Passing {
  #stores = new Map(STORES.map(name => [name, new Map()]));
  transaction(names, mode) {
    const change = {error: null, commit() {}, objectStore: name => this.#store(name, change)};
    setTimeout(() => change.error ? change.onabort() : change.oncomplete());
    return change;
  }
  #store(name, change) {
    const all = this.#stores.get(name), text = key => JSON.stringify(key);
    const answer = result => {
      const asked = Object.create(IDBRequest.prototype, {result: {value: result},
        onsuccess: {value: null, writable: true}});
      queueMicrotask(() => asked.onsuccess?.());
      return asked;
    };
    return {
      transaction: change,
      get: key => answer(all.get(text(key))?.value),
      getAll: range => answer([...all.values()].filter(({key}) => !range || range.includes(key))
        .map(({value}) => value)),
      put(value, key) {
        if (["saves", "files"].includes(name)) change.error = new DOMException("", "SecurityError");
        else all.set(text(key), {key, value});
      },
      delete(wanted) {
        for (const [at, {key}] of all)
          if (wanted instanceof IDBKeyRange ? wanted.includes(key) : at === text(wanted))
            all.delete(at);
      },
    };
  }
}
/* What somebody should know then, or an empty text. */
export async function keepsNothing() {
  await database().catch(() => {});
  if (silent) return "The storage of this browser does not answer. You can play, but nothing is kept. "
    + "Close the browser completely and open it again, then your saves are back.";
  return passing ? "You can play, but this browser stores nothing for this page: what you save is "
    + "gone when you close it." : "";
}

/* A page that is being closed does not wait. What was handed over like this is still written. */
const handOver = one => one.transaction.commit?.();

/* All or nothing of what `act` does with the stores. Returns what it returns, or the
   result of the request that it returns, when everything is safely written. */
async function change(names, mode, act, options) {
  const asked = database(), begin = base => base.transaction(names, mode, options);
  let change;
  try {
    change = begin(await asked);
  } catch (error) {
    // The browser has cut the connection, and not every one says so. A new one may work.
    if (error.name !== "InvalidStateError") throw error;
    if (opened === asked) opened = null;
    change = begin(await database());
  }
  return new Promise((done, failed) => {
    let result;
    change.oncomplete = () => done(result instanceof IDBRequest ? result.result : result);
    change.onabort = () => failed(explained(change.error));
    result = act(...names.map(name => change.objectStore(name)));
  });
}

export const read = (store, key) => change([store], "readonly", one => one.get(key));
export const readAll = (store, range) => change([store], "readonly", one => one.getAll(range));
/* `strict` waits until it is on the disk, and not only on its way there. */
export const write = (store, key, value, strict = false) =>
  change([store], "readwrite", one => {
    one.put(value, key);
    handOver(one);
  },
    {durability: strict ? "strict" : "relaxed"});
/* Several at once, all or none: `values` has one for each of the stores. */
export const writeAll = (stores, key, values) =>
  change(stores, "readwrite", (...open) => {
    open.forEach((one, index) => one.put(values[index], key));
    handOver(open[0]);
  },
    {durability: "strict"});
/* Change what is there: `act` gets the old value, or undefined, and returns the new one. */
export const update = (store, key, act) => change([store], "readwrite", one => {
  const asked = one.get(key);
  asked.onsuccess = () => one.put(act(asked.result), key);
});

/* What is known of a game and what it has saved, under the name of its newer file. `join` makes one
   save of two. */
export const carryOver = (from, to, join) =>
  change(["games", "saves"], "readwrite", (games, saves) => {
    const played = (now, old) => ({...old, ...now, id: to,
      seconds_played: (now?.seconds_played ?? 0) + (old.seconds_played ?? 0)});
    for (const [store, act] of [[games, played], [saves, join]]) {
      const before = store.get(from);
      before.onsuccess = () => {
        if (!before.result) return;
        const now = store.get(to);
        now.onsuccess = () => {
          store.put(act(now.result, before.result), to);
          store.delete(from);
        };
      };
    }
  });

/* Moments and their states. */
const allOf = game => IDBKeyRange.bound([game], [game, []]);
export const momentsOf = game => readAll("moments", allOf(game));
export const addMoment = (game, about, state) =>
  change(["moments", "states"], "readwrite", (moments, states) => {
    moments.put(about, [game, about.n]);
    states.put(state, [game, about.n]);
    handOver(moments);
  });
export const deleteMoment = (game, n) =>
  change(["moments", "states"], "readwrite", (moments, states) => {
    moments.delete([game, n]);
    states.delete([game, n]);
  });

/* Everything about a game, or only its file. */
export const forget = (game, names = STORES) => change(names, "readwrite", (...stores) => {
  stores.forEach((store, index) => {
    store.delete(["moments", "states"].includes(names[index]) ? allOf(game) : game);
  });
});

/* ---- only one page at a time plays a game or changes its data ---- */

const lockOf = game => `${NAME}/${game}`;
const calls = () => new BroadcastChannel(NAME);

/* Does `work` while no other page has the game. One that has it is asked to save and let
   go. If it does not answer, it is gone or hangs, and the game is taken from it. */
export async function alone(game, work) {
  if (await keepsNothing()) return work();   // nor are there locks, and no other page can harm
  const voice = calls(), late = new AbortController();
  const timer = setTimeout(() => late.abort(), 5000);
  const name = lockOf(game), begin = () => {
    clearTimeout(timer);
    voice.close();
    return work();
  };
  const ask = () => voice.postMessage(game);
  const again = setInterval(ask, 500);
  ask();
  try {
    return await navigator.locks.request(name, {signal: late.signal}, () => {
      clearInterval(again);
      return begin();
    });
  } catch (error) {
    if (error !== late.signal.reason) throw error;
    return navigator.locks.request(name, {steal: true}, begin);
  } finally {
    clearInterval(again);
    clearTimeout(timer);
  }
}
/* Calls `act` when another page wants this game. Returns what ends that. */
export function whenWanted(game, act) {
  if (passing) return () => {};
  const voice = calls();
  voice.onmessage = ({data}) => { if (data === game) act(); };
  return () => voice.close();
}
