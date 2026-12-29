/* What this browser keeps of PlayStation 2 games: the two memory cards of each game, and one
   moment of it, the whole machine. A game goes by its id, an own file by its checksum. */

const NAME = "rewind-tree.ps2";
let opened = null;
const database = () => opened ??= new Promise((done, failed) => {
  const asked = indexedDB.open(NAME, 1);
  asked.onupgradeneeded = () => {
    for (const store of ["cards", "moments"]) asked.result.createObjectStore(store);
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

/* The same file has the same id tomorrow. The first two million bytes and the size will do:
   on a disc they hold its name, its list of files and the start of its program. */
export async function idOf(file) {
  const head = await file.slice(0, 2 << 20).arrayBuffer();
  const sum = new Uint8Array(await crypto.subtle.digest("SHA-256", head));
  return `${[...sum.subarray(0, 12)].map(byte => byte.toString(16).padStart(2, "0")).join("")}-${file.size}`;
}
