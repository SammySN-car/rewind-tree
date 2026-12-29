/* What this browser keeps of PlayStation 2 games, in a database of their own: the two memory cards
   of each game, one moment of it, the whole machine, and when and how long it was played. A game
   goes by its id, an own file by its checksum. */

const NAME = "rewind-tree.ps2", STORES = ["cards", "moments", "played"];
const RENAMED = {quake: "libre-quake", sky: "beneath-a-steel-sky",
  queen: "flight-of-the-amazon-queen", duck: "speedy-duck-3d"};
let opened = null;
const database = () => opened ??= new Promise((done, failed) => {
  const asked = indexedDB.open(NAME, 2);
  asked.onupgradeneeded = ({oldVersion}) => {
    for (const store of STORES)
      if (!asked.result.objectStoreNames.contains(store)) asked.result.createObjectStore(store);
    if (oldVersion !== 1) return;
    // For its first hour this was a page of its own, with shorter names.
    for (const store of ["cards", "moments"])
      asked.transaction.objectStore(store).openCursor().onsuccess = ({target: {result: at}}) => {
        if (!at) return;
        if (at.key in RENAMED) at.source.put(at.value, RENAMED[at.key]);
        at.continue();
      };
  };
  asked.onsuccess = () => {
    asked.result.onversionchange = () => { asked.result.close(); opened = null; };
    done(asked.result);
  };
  asked.onerror = () => failed(asked.error);
}).catch(error => { opened = null; throw error; });

async function ask(store, mode, does) {
  const change = (await database()).transaction(store, mode);
  const asked = does(change.objectStore(store));
  return new Promise((done, failed) => {
    change.oncomplete = () => done(asked.result);
    change.onabort = change.onerror = () => failed(change.error ?? asked.error);
  });
}
export const get = (store, key) => ask(store, "readonly", place => place.get(key));
export const put = (store, key, value) =>
  ask(store, "readwrite", place => place.put(value, key));

/* Who never played one has no such database, and only looking for it should not make one. */
const none = async () => opened === null && !!indexedDB.databases
  && !(await indexedDB.databases()).some(({name}) => name === NAME);

/* Everything of a store, by id. */
export async function all(store) {
  if (await none()) return new Map();
  const keys = await ask(store, "readonly", place => place.getAllKeys());
  const values = await ask(store, "readonly", place => place.getAll());
  return new Map(keys.map((key, i) => [key, values[i]]));
}
export async function forgetAll() {
  if (await none()) return;
  for (const store of STORES) await ask(store, "readwrite", place => place.clear());
}

/* The same file has the same id tomorrow. The first two million bytes and the size will do:
   on a disc they hold its name, its list of files and the start of its program. */
export async function idOf(file) {
  const head = await file.slice(0, 2 << 20).arrayBuffer();
  const sum = new Uint8Array(await crypto.subtle.digest("SHA-256", head));
  return `ps2-${[...sum.subarray(0, 12)].map(byte => byte.toString(16).padStart(2, "0")).join("")}-${file.size}`;
}
