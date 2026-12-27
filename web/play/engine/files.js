/* Reading a game's file: what it is, whether it is whole, and its bytes. The file comes from
   anybody, so nothing in it is believed. */

import {png} from "./pictures.js";
import {applyPatch, LARGEST, Source} from "./patches.js";
import {Sha256} from "./sums.js";
import {ENDINGS, SYSTEMS} from "./systems.js";

const SMALL = 64 << 10;   // bytes: a file called .bin of this size is from an Atari 2600
const PART = 4 << 20;
const HEAD = 0x200, BANNER = 0x840, ENGLISH = 1;

/* The file is not what it should be. The message is for the player. */
export class BadFile extends Error {}

const bytesOf = async part => new Uint8Array(await part.arrayBuffer());
const viewOf = bytes => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);

/* `4781 - Some Game (U)(Group).nds` is Some Game. */
export function cleanName(file) {
  const stem = file.replace(/\.[^.]*$/, "");
  const name = stem.replace(/\([^)]*\)|\[[^\]]*\]/g, " ").replace(/^\s*\d{3,5}\s*-\s*/, "")
    .replaceAll("_", " ").trim().replace(/\s+/g, " ");
  if (name && name === name.toLowerCase())
    return name.replace(/(^|\s)\p{L}/gu, letter => letter.toUpperCase());
  return name || stem;
}

function crc16(bytes) {
  let sum = 0xFFFF;
  for (const byte of bytes) {
    sum ^= byte;
    for (let bit = 0; bit < 8; bit++) sum = sum >> 1 ^ (sum & 1 ? 0xA001 : 0);
  }
  return sum;
}
const IS = {
  GB: head => head.length >= 0x150
    && (head.subarray(0x134, 0x14D).reduce((sum, byte) => sum - byte - 1, 0) & 255) === head[0x14D],
  GBA: head => head.length >= 0xC0 && head[0xB2] === 0x96,
  DS: head => head.length >= HEAD
    && crc16(head.subarray(0, 0x15E)) === viewOf(head).getUint16(0x15E, true),
};
const shows = (system, head) => (IS[system] ?? SYSTEMS[system].is ?? (() => true))(head);
const fits = (system, head) => shows(system, head) || !!SYSTEMS[system].maybe?.(head);
/* How long the file has to be at least, as it says itself. The other consoles' files say nothing, or
   something that is often wrong. */
const LENGTH = {
  GB: head => head[0x148] <= 8 ? 0x8000 << head[0x148] : 0,
  DS: head => viewOf(head).getUint32(0x80, true),
  /* The program in parts of 16 KB, the pictures in parts of 8. A later kind of header has more
     digits, or a power of two and what to multiply it with. */
  NES(head) {
    const later = (head[7] & 12) === 8;
    const part = (count, more, size) => !later ? count * size : more < 15 ? (more << 8 | count) * size
      : 2 ** (count >> 2) * (2 * (count & 3) + 1);
    return 16 + (head[6] & 4 ? 512 : 0) + part(head[4], head[9] & 15, 16 << 10)
      + part(head[5], head[9] >> 4, 8 << 10);
  },
  /* Its list of contents is at the end. */
  DOOM: head => head.length < 12 ? 12 : viewOf(head).getUint32(8, true) + 16 * viewOf(head).getUint32(4, true),
};
/* The marks that no other file has by chance. That of a GBA game is only one byte. */
const isSurely = (system, head) => shows(system, head) && (system !== "GB"
  || [0xCE, 0xED, 0x66, 0x66].every((byte, at) => head[0x104 + at] === byte));

/* The kind of game: what the beginning of the file shows, or what its name says. */
export async function systemOf(file) {
  const head = await bytesOf(file.slice(0, HEAD));
  const ending = file.name?.split(".").at(-1).toLowerCase(), named = ENDINGS[ending];
  const marked = system => !!(IS[system] || SYSTEMS[system].is);
  const shown = Object.keys(SYSTEMS).filter(system => !SYSTEMS[system].ending && marked(system));
  // Of some consoles only the name of a file tells. Then a sure mark of another one counts more.
  if (named && fits(named, head)) return marked(named) ? named
    : shown.find(system => system !== "GBA" && isSurely(system, head)) ?? named;
  // The mark of a GBA game is a single byte, so that one comes last.
  const system = [...shown.filter(system => system !== "GBA"), "GBA"].find(system =>
    shows(system, head));
  return system ?? named ?? (ending === "bin" && file.size <= SMALL ? "A26" : null);
}
/* Why this cannot be a whole game, or null. */
function problemOf(system, head, size) {
  const {name, most} = SYSTEMS[system];
  if (!size || !fits(system, head)) return `This file is damaged, or it is no ${name} game.`;
  if (size > most) return `This file is too large for a ${name} game.`;
  if (size < (LENGTH[system]?.(head) ?? 0)) return "This file is damaged: its end is missing.";
  return null;
}

/* A WAD that begins with PWAD mostly has only levels, and needs the game that it was made for. A few
   have everything that a game needs, such as REKKR. Returns why this is not one of them, or null. */
const NEEDS = ["PLAYPAL", "COLORMAP", "PNAMES", "TEXTURE1", "TITLEPIC", "STBAR", "S_START", "DSPISTOL"];
function missingIn(system, game) {
  const text = (at, length) => String.fromCharCode(...game.subarray(at, at + length)).split("\0")[0];
  if (system !== "DOOM" || text(0, 4) !== "PWAD") return null;
  const count = viewOf(game).getUint32(4, true), list = viewOf(game).getUint32(8, true);
  const names = new Set(Array.from({length: count}, (_, i) => text(list + 16 * i + 8, 8).toUpperCase()));
  if (NEEDS.every(name => names.has(name)) && (names.has("E1M1") || names.has("MAP01"))) return null;
  return "This .wad only adds to a game (PWAD). Here only a whole one can be played.";
}

/* The title and the picture in a DS game, where there are any. */
async function bannerOf(game) {
  const at = viewOf(game).getUint32(0x68, true);
  if (!at || at + BANNER > game.length) return {};
  const banner = game.slice(at, at + BANNER), text = 0x240 + 0x100 * ENGLISH;
  const lines = new TextDecoder("utf-16le").decode(banner.subarray(text, text + 0x100))
    .split("\0")[0].split("\n").map(line => line.trim());
  if (lines.length > 1) lines.pop();   // the maker
  const colours = [], dots = new Uint32Array(32 * 32);
  for (let i = 0; i < 16; i++) {
    const colour = viewOf(banner).getUint16(0x220 + 2 * i, true);
    const [red, green, blue] = [0, 5, 10].map(shift => (colour >> shift & 31) * 255 / 31 | 0);
    colours.push(i ? 0xFF000000 | blue << 16 | green << 8 | red : 0);
  }
  for (let i = 0; i < dots.length; i++) {   // tiles of 8 by 8, two dots in a byte
    const x = i % 8 + 8 * (i >> 6 & 3), y = (i >> 3 & 7) + 8 * (i >> 8);
    dots[32 * y + x] = colours[banner[0x20 + (i >> 1)] >> 4 * (i & 1) & 15];
  }
  return {title: lines.filter(Boolean).join(" "), icon: await png(dots, 32, 32)};
}

/* Puts the game into `core`, or the game that the patch makes of it, and returns what it is.
   The file is read in parts, so that a DS game is in the memory only once. */
export async function readGame({file, patch, system, core, progress}) {
  const size = file.size, sum = new Sha256(), tell = (text, part) => progress({text, part});
  const early = problemOf(system, await bytesOf(file.slice(0, HEAD)), size);
  if (early) throw new BadFile(early);
  let game, warning = null;
  if (patch) {
    tell("Applying the patch", null);
    const reader = new FileReaderSync();
    const source = new Source(size, (at, length) => {
      tell("Applying the patch", null);   // the only sign of life meanwhile
      return new Uint8Array(reader.readAsArrayBuffer(file.slice(at, at + length)));
    });
    const room = size => core.room(size);
    ({data: game, warning} = applyPatch(await bytesOf(patch), source, room, LARGEST[system] ?? SYSTEMS[system].most));
    const problem = problemOf(system, game, game.length) ?? missingIn(system, game);
    if (problem) throw new BadFile(`The patched game cannot be played. ${problem} ${warning ?? ""}`);
    for (let at = 0; at < game.length; at += PART) {
      tell("Checking the game", at / game.length);
      sum.add(game.subarray(at, at + PART));
    }
  } else {
    game = core.room(size);
    for (let at = 0; at < size; at += PART) {
      tell("Reading the game", at / size);
      const part = await bytesOf(file.slice(at, at + PART));
      game.set(part, at);
      sum.add(part);
    }
    const problem = missingIn(system, game);
    if (problem) throw new BadFile(problem);
  }
  const {title, icon = null} = system === "DS" ? await bannerOf(game) : {};
  const name = cleanName((patch ?? file).name ?? "");
  return {id: sum.hex(), title: (!patch && title) || name || SYSTEMS[system].name, icon, warning};
}
