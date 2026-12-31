/* The consoles that can be played: which emulator, which files, which buttons.

   `core` is the file in `../cores/`, `number` what that emulator calls the console. A picture's
   size and speed are given here only for dingbat; the others tell them when a game starts.
   `is` looks at the beginning of a file. With `ending` that alone is not enough, as such files are also used for other things: its name has to fit, too.
   `most` is the largest file, and `players` how many can play at once here. `buttons` are the
   names on the console for the player's own ones, which stand where a, b, x and y are on a pad: right, below, above, left.
   `main` is the one that jumps in most games, if it is not a. */

const MB = 1 << 20;
const PLAIN = {a: "A", b: "B", start: "Start", select: "Select"};
const text = (head, at, words) => [...words].every((letter, i) =>
  head[at + i] === letter.charCodeAt(0));

/* Whether all these files are in the list that a `.dat` of Jump 'n Bump begins with. */
const lists = (head, names) => {
  const all = String.fromCharCode(...head).toLowerCase();
  return !head[1] && !head[2] && !head[3] && names.every(name => all.includes(name));
};

export const SYSTEMS = {
  GB: {name: "Game Boy", short: "GB", core: "dingbat", number: 1, endings: ["gb", "gbc"],
    most: 8 * MB, width: 160, height: 144, fps: 4194304 / 70224, rate: 32768, buttons: PLAIN},
  GBA: {name: "Game Boy Advance", short: "GBA", core: "dingbat", number: 2, endings: ["gba"],
    most: 32 * MB, width: 240, height: 160, fps: 16777216 / 280896, rate: 32768,
    buttons: {...PLAIN, l: "L", r: "R"}},
  DS: {name: "Nintendo DS", short: "DS", core: "dingbat", number: 3, endings: ["nds"],
    most: 512 * MB, width: 256, height: 384, fps: 33513982 / 560190, rate: 32728,
    buttons: {...PLAIN, x: "X", y: "Y", l: "L", r: "R"}},
  NES: {name: "Nintendo Entertainment System", players: 2, short: "NES", core: "fceumm", number: 0,
    endings: ["nes"], most: 4 * MB, is: head => text(head, 0, "NES\x1A"), buttons: PLAIN},
  SNES: {name: "Super Nintendo", players: 2, short: "SNES", core: "snes9x", number: 0,
    endings: ["sfc", "smc"], most: 12 * MB,
    main: "b", buttons: {...PLAIN, x: "X", y: "Y", l: "L", r: "R"}},
  MD: {name: "Mega Drive", players: 2, short: "Mega Drive", core: "genesis", number: 0,
    endings: ["md", "gen", "smd"], most: 16 * MB,
    is: head => text(head, 0x100, "SEGA") && !text(head, 0x100, "SEGA 32X"),
    buttons: {y: "A", b: "B", a: "C", l: "X", x: "Y", r: "Z", start: "Start", select: "Mode"}},
  SMS: {name: "Master System", players: 2, short: "Master System", core: "genesis", number: 1,
    endings: ["sms"], most: 4 * MB, buttons: {b: "1", a: "2", start: "Pause"}},
  GG: {name: "Game Gear", short: "Game Gear", core: "genesis", number: 2, endings: ["gg"],
    most: 4 * MB, buttons: {b: "1", a: "2", start: "Start"}},
  SG: {name: "SG-1000", players: 2, short: "SG-1000", core: "genesis", number: 3, endings: ["sg"],
    most: MB, buttons: {b: "1", a: "2", start: "Pause"}},
  PSX: {name: "PlayStation", players: 2, short: "PlayStation", core: "psx", number: 0,
    endings: ["exe", "ps-exe", "chd", "pbp", "iso", "img"], most: 800 * MB,
    is: head => text(head, 0, "PS-X EXE") || text(head, 0, "MComprHD")
      || text(head, 0, "\0PBP")
      || head.length > 12 && head.subarray(0, 12).every((byte, i) => byte === (i % 11 ? 255 : 0)),
    // Some discs begin with nothing, so here the name of the file has to tell.
    maybe: head => head.length > 12 && head.every(byte => !byte),
    main: "b", buttons: {b: "✕", a: "○", x: "△", y: "□", l: "L1", r: "R1", start: "Start",
      select: "Select", l2: "L2", r2: "R2"}},
  PCE: {name: "PC Engine", players: 2, short: "PC Engine", core: "pce", number: 0, endings: ["pce"],
    most: 4 * MB, buttons: {b: "II", a: "I", start: "Run", select: "Select"}},
  A26: {name: "Atari 2600", players: 2, short: "Atari 2600", core: "stella", number: 0,
    endings: ["a26"], most: MB / 2, main: "b", buttons: {b: "Fire", start: "Reset", select: "Select"}},
  A78: {name: "Atari 7800", players: 2, short: "Atari 7800", core: "prosystem", number: 0,
    endings: ["a78"], most: 2 * MB, is: head => text(head, 1, "ATARI7800"),
    main: "b", buttons: {b: "1", a: "2", x: "Reset", start: "Pause", select: "Select"}},
  LYNX: {name: "Atari Lynx", short: "Lynx", core: "handy", number: 0, endings: ["lnx"],
    most: 2 * MB, is: head => text(head, 0, "LYNX"),
    buttons: {a: "A", b: "B", l: "Opt 1", r: "Opt 2", start: "Pause"}},
  NGP: {name: "Neo Geo Pocket", short: "Neo Geo Pocket", core: "ngp", number: 0,
    endings: ["ngc", "ngp"], most: 4 * MB,
    is: head => text(head, 0, "COPYRIGHT BY SNK") || text(head, 0, " LICENSED BY SNK"),
    main: "b", buttons: {b: "A", a: "B", start: "Option"}},
  WS: {name: "WonderSwan", short: "WonderSwan", core: "wswan", number: 0,
    endings: ["wsc", "ws"], most: 16 * MB, buttons: {a: "A", b: "B", start: "Start"}},
  VB: {name: "Virtual Boy", short: "Virtual Boy", core: "vb", number: 0, endings: ["vb"],
    most: 16 * MB,
    buttons: {...PLAIN, l: "L", r: "R", x: "▲", y: "▼", l2: "◀", r2: "▶"}},
  PM: {name: "Pokémon mini", short: "Pokémon mini", core: "pokemini", number: 0,
    endings: ["min"], most: 2 * MB, buttons: {a: "A", b: "B", r: "C", l: "Shake"}},
  SV: {name: "Watara Supervision", short: "Supervision", core: "potator", number: 0,
    endings: ["sv"], most: MB, buttons: PLAIN},
  W4: {name: "WASM-4", players: 2, short: "WASM-4", core: "wasm4", number: 0,
    endings: ["wasm"], ending: true, most: MB, is: head => text(head, 0, "\0asm\x01\0\0\0"),
    buttons: {b: "Z", a: "X"}},
  ARDU: {name: "Arduboy", short: "Arduboy", core: "ardens", number: 0,
    endings: ["hex", "arduboy"], ending: true, most: 20 * MB,   // 16 of them for its flash chip
    is: head => text(head, 0, "PK\x03\x04")
      || /^\s*:[0-9a-f]{10}/i.test(String.fromCharCode(...head.subarray(0, 32))),
    buttons: {b: "A", a: "B"}},
  JNB: {name: "Jump 'n Bump", players: 2, short: "PC", core: "jumpnbump", number: 0,
    endings: ["dat"], most: 8 * MB,
    is: head => lists(head, ["menu.pcx", "level.pcx", "mask.pcx", "levelmap.txt", "rabbit.gob"]),
    main: "b", buttons: {b: "Jump", start: "Esc"}},
  // PWAD is mostly not a whole game: see `files.js`.
  DOOM: {name: "Doom engine", short: "PC", core: "prboom", number: 0, endings: ["wad"],
    most: 64 * MB,
    is: head => text(head, 0, "IWAD") || text(head, 0, "PWAD"),
    buttons: {b: "Shoot", a: "Use", y: "Run", x: "Gun", l: "Step left", r: "Step right",
      start: "Menu", select: "Map"}},
};

export const ENDINGS = Object.fromEntries(Object.entries(SYSTEMS).flatMap(([system, {endings}]) =>
  endings.map(ending => [ending, system])));
