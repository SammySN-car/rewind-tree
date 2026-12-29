/* What the page of all games has to know about those for PlayStation 2: which there are, and which
   file is one. To play them it needs `play.js`, too. */

import {all, forgetAll} from "./keep.js";

/* The free games, as `engine/client.js` tells of the others. */
export async function games() {
  const [{games}, played] = await Promise.all([
    fetch(new URL("games.json", import.meta.url), {cache: "no-cache"}).then(answer => answer.json()),
    all("played").catch(() => new Map())]);
  const at = path => new URL(`games/${path}`, import.meta.url).href;
  return games.map(({cover, credit, ...game}) => ({...game, own: false, playable: true,
    needs_file: false, problem: null, cover: at(cover),
    credit: {...credit, licence_url: at(credit.licence_url)},
    last_played: played.get(game.id)?.last ?? null,
    seconds_played: played.get(game.id)?.seconds ?? 0}));
}
export {forgetAll as forget};
export {idOf} from "./keep.js";

/* Whether a file is for this console. An .iso and a .chd can also be for the first PlayStation. */
export async function isOne(file) {
  const ending = file.name.split(".").at(-1).toLowerCase();
  const bytes = async (from, size) => new DataView(await file.slice(from, from + size).arrayBuffer());
  const words = view => String.fromCharCode(...new Uint8Array(view.buffer));
  if (["elf", "cso", "isz"].includes(ending)) return true;
  if (ending === "iso") {
    // The first file that the console reads names the program to start: BOOT, or here BOOT2.
    const start = await bytes(16 * 2048, 2048);
    if (start.byteLength < 2048 || words(start).slice(1, 6) !== "CD001") return false;
    const list = await bytes(start.getUint32(158, true) * 2048, Math.min(start.getUint32(166, true), 1 << 16));
    const at = words(list).indexOf("SYSTEM.CNF") - 33;
    if (at < 0) return false;
    return /BOOT2/i.test(words(await bytes(list.getUint32(at + 2, true) * 2048, 2048)));
  }
  if (ending === "chd") {
    // It says itself whether it was made from a DVD, which only this one had.
    const head = await bytes(0, 64);
    if (head.byteLength < 64 || words(head).slice(0, 8) !== "MComprHD" || head.getUint32(12) !== 5) return false;
    return words(await bytes(Number(head.getBigUint64(48)), 4)) === "DVD ";
  }
  return false;
}

/* `sw.js`, which makes the page fit for it, can also hold a file for a moment. */
export const toHelper = async (helper, message) => {
  const {port1, port2} = new MessageChannel();
  const answer = new Promise(done => { port1.onmessage = ({data}) => done(data); });
  helper.postMessage(message, [port2]);
  return Promise.race([answer, new Promise(done => setTimeout(done, 3000, null))]);
};
/* The visitor's own file, if the page was loaded again for it. */
export async function handed(id) {
  const helper = navigator.serviceWorker?.controller;
  return helper ? toHelper(helper, {give: id}) : null;
}
