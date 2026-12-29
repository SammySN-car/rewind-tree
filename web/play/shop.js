/* What this page says about the free games beyond their list: the shelves they stand on. */

import {SYSTEMS} from "./engine/systems.js";

/* The PlayStation 2 is none of the engine: `ps2/` has everything for it. */
export const CONSOLES = Object.fromEntries(Object.entries(SYSTEMS).flatMap(([system, about]) =>
  system === "PSX" ? [[system, about], ["PS2", {name: "PlayStation 2", short: "PS2"}]]
    : [[system, about]]));

export const KINDS = {
  story: "Stories and adventures", action: "Action", puzzle: "Puzzles and planning",
  racing: "Racing", sport: "Sport", board: "Board and card games", music: "Music",
  more: "More games",
};
export const about = game => ({kind: "more", ...game});

/* The games of each kind that has any, in the order above, after those with a trained AI and
   those for two. */
export function shelves(games) {
  return [{kind: "ai", title: "AI teammates and opponents",
    games: games.filter(game => game.partner)},
    {kind: "together", title: "For two", games: games.filter(game => game.players > 1)},
    ...Object.entries(KINDS).map(([kind, title]) =>
      ({kind, title, games: games.filter(game => about(game).kind === kind)}))]
    .filter(shelf => shelf.games.length);
}

/* ---- looking for a game ---- */

/* What people call the consoles, besides the names that this page has for them. */
const CALLED = {
  GB: "gameboy, gbc, gameboy color, game boy color, game boy colour", GBA: "gameboy advance",
  DS: "nds", NES: "famicom", SNES: "super nes, super famicom, super nintendo entertainment system",
  MD: "md, megadrive, genesis, sega genesis, sega mega drive, sega",
  SMS: "sms, sega master system, sega", GG: "gg, sega game gear, sega", SG: "sg, sg 1000, sega",
  PSX: "psx, ps1, psone, sony playstation", PS2: "playstation2, sony playstation 2", PCE: "pce, turbografx, turbografx 16, tg16",
  A26: "atari, 2600, vcs", A78: "atari, 7800", LYNX: "atari, lynx",
  NGP: "ngp, ngpc, neogeo pocket, neo geo pocket color", WS: "ws, wsc", VB: "vb",
  SV: "supervision", W4: "wasm, wasm4", DOOM: "doom",
};
/* Only letters and digits, without accents, and a space between two words. */
const plain = text => text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase()
  .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
/* ArduChess is also a game of chess. */
const apart = text => `${text} ${text.replace(/(\p{Ll})(\p{Lu}\p{Ll})/gu, "$1 $2")}`;
const names = Object.entries(CONSOLES).flatMap(([system, {name, short}]) =>
  [...new Set([name, short, ...(CALLED[system] ?? "").split(",")].map(plain))].filter(Boolean)
    .map(text => ({system, text})));
const LONGEST = Math.max(...names.map(({text}) => text.split(" ").length));

/* The consoles that are named among the words, and the words without them. The longest name
   counts: a Game Boy Advance is no Game Boy. */
function consolesIn(words) {
  const systems = new Set(), rest = [];
  for (let at = 0; at < words.length;) {
    let count = Math.min(LONGEST, words.length - at), found = [];
    for (; count > 0 && !found.length; count--)
      found = names.filter(({text}) => text === words.slice(at, at + count).join(" "));
    for (const {system} of found) systems.add(system);
    if (!found.length) rest.push(words[at]);
    at += found.length ? count + 1 : 1;
  }
  return {systems, rest};
}
/* The games that somebody looks for: for a console that is named, for two players or with an AI
   if they say so, and with all other words, or how they begin, in the title, the author, the description, the
   kind, the console, or in `also`. Those with the words in their title come first. */
export function search(games, text, system, two) {
  const pair = /\b(2|two) players?\b/, all = plain(text);
  two ||= pair.test(all);
  const {systems, rest} = consolesIn(all.replace(pair, "").split(" ").filter(Boolean));
  const wanted = rest.filter(word => word !== "ai"), ai = wanted.length < rest.length;
  const has = (text, word) => ` ${text}`.includes(` ${word}`);
  const found = games.filter(game => {
    if (system && game.system !== system || two && !(game.players > 1)) return false;
    if (ai && !game.partner || systems.size && !systems.has(game.system)) return false;
    const {credit = {}} = game, {name, short} = CONSOLES[game.system] ?? {};
    const all = plain([apart(game.title), credit.author, credit.line, KINDS[about(game).kind], game.short,
      game.also, game.partner?.as.replace("both", "teammate opponent"), name, short].filter(Boolean).join(" | "));
    return wanted.every(word => has(all, word));
  });
  const inTitle = game => Number(wanted.every(word => has(plain(apart(game.title)), word)));
  return found.sort((a, b) => inTitle(b) - inTitle(a));
}
