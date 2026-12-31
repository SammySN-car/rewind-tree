/* The front of the public player: the free games, the visitor's own, and what this
   browser keeps. The games themselves run behind `engine/client.js`. */

import * as engine from "./engine/client.js";
import {playFree} from "./download.js";
import {forgetSettings} from "./settings.js";
import * as ps2 from "./ps2/shelf.js";
import {CONSOLES, about, search, shelves} from "./shop.js";
import {closeGame, note, openGame} from "./view.js";
import {ENDINGS} from "./engine/systems.js";
import {failed, reason} from "./engine/words.js";
import {unzip} from "./engine/zip.js";

/* Whoever needs the newest version of the page gets all of its files again, see `renew` in
   engine/load.js. With the pictures of the games there are more than a browser remembers. */
performance.setResourceTimingBufferSize?.(1000);

const $ = id => document.getElementById(id);
const make = (tag, props = {}, ...children) => {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children);
  return element;
};
const endings = [...Object.keys(ENDINGS), "bin", "elf", "cso", "isz"];
const GAME = new RegExp(`\\.(${endings.join("|")})$`, "i"), PATCH = /\.(ips|ups|bps|xdelta|vcdiff)$/i;
const nameOf = system => CONSOLES[system]?.short ?? system;
const phone = matchMedia("(pointer: coarse)");
const LARGE = 4 << 20, VERY_LARGE = 10 << 20;   // bytes: say so, and ask first
const agreed = new Set();  // games that somebody wants in spite of what was said
const files = new Map();   // the files of this visit, by the id of their game
const openButton = $("open");   // it moves between the first view and "Continue"
let games = [];

const size = bytes => {
  if (bytes < 1024) return "less than 1 KB";
  const units = [[2 ** 30, "GB"], [2 ** 20, "MB"], [1024, "KB"]];
  const [unit, name] = units.find(([unit]) => bytes >= unit) ?? units[2];
  const value = bytes / unit;
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${name}`;
};
const howLong = seconds => {
  const minutes = Math.round((seconds ?? 0) / 60), hours = Math.floor(minutes / 60);
  if (!minutes) return "less than a minute";
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
};

/* ---- the lists ---- */

/* Small screens have the shape of one of these; the others were made for a television. */
const SHAPES = {GB: "gb", GBA: "gba", DS: "ds", GG: "gb", NGP: "gb", SV: "gb",
  LYNX: "gba", WS: "gba", VB: "gba", PM: "gba", W4: "gb even", ARDU: "gba flat"};
/* The last picture or the game's own one, or its first letter. */
function picture(game) {
  const frame = make("span", {className: `picture ${SHAPES[game.system] ?? "ds tv"}`,
    ariaHidden: "true"});
  const letter = () => {
    frame.classList.add("letter");
    frame.replaceChildren(game.icon ? make("img", {src: game.icon, alt: ""})
      : (game.title.replace(/^(the|a) /i, "")[0] ?? "?").toUpperCase());
  };
  if (!game.cover) letter();
  else frame.append(make("img", {loading: "lazy", decoding: "async",
    src: game.cover, alt: "", onerror: letter}));
  return frame;
}
const PARTNERS = {teammate: "teammate", opponent: "opponent", both: "teammate or opponent"};
const address = game => `#play/${encodeURIComponent(game.id)}`;
const missing = game => game.needs_file && !files.has(game.id);
function manage(game) {
  const button = make("button", {className: "link", textContent: "Manage",
    ariaLabel: `Manage ${game.title}`});
  button.addEventListener("click", () => openManaging(game));
  return button;
}
function item(game) {
  const played = game.last_played ? `played for ${howLong(game.seconds_played)}` : "";
  const large = !game.own && game.bytes >= LARGE && size(game.bytes);
  const facts = [["DS", "PS2"].includes(game.system) ? `${game.system} (beta)` : nameOf(game.system),
    game.partner ? `AI ${PARTNERS[game.partner.as]}` : game.players > 1 && "2 players", large,
    about(game).short, played, game.playable && missing(game) && "choose the file again to go on",
    !game.playable && (game.problem ?? "cannot be played here")].filter(Boolean).join(", ");
  const item = make("li", {}, make(game.playable ? "a" : "div",
    game.playable ? {href: address(game)} : {}, picture(game),
    make("b", {textContent: game.title}), make("span", {className: "facts"}, facts)));
  const {credit} = game;
  if (credit) {
    const licence = make(credit.licence_url ? "a" : "span", {textContent: credit.licence});
    if (credit.licence_url) licence.href = credit.licence_url;
    const author = make(credit.source_url ? "a" : "span", {textContent: credit.author});
    if (credit.source_url) author.href = credit.source_url;
    const line = make("p", {textContent: credit.line ?? ""});
    if (credit.more_url)
      line.append(" ", make("a", {href: credit.more_url, textContent: credit.more ?? "More"}));
    if (about(game).hint) line.append(` ${about(game).hint}`);
    item.append(line,
      make("p", {className: "credit"}, "By ", author, ". Licence: ", licence, "."));
  }
  if (game.own || game.last_played && game.system !== "PS2") item.append(manage(game));
  return item;
}
function showLast(game) {
  $("last").hidden = !game;
  $("hero").hidden = !!game;
  $("open-place").append(openButton);
  if (!game) {
    $("last").replaceChildren();
    return;
  }
  const go = make("a", {className: "button now", href: address(game)});
  go.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-play"/></svg>Continue';
  go.setAttribute("aria-label", `Continue ${game.title}`);
  const again = missing(game)
    ? [make("p", {className: "again", textContent: "You will be asked for its file again."})] : [];
  $("last").replaceChildren(picture(game), make("div", {},
    make("h2", {textContent: game.title, tabIndex: -1}),
    make("p", {textContent: `${nameOf(game.system)}, played for ${howLong(game.seconds_played)}.`}),
    ...again, make("div", {className: "row"}, go, openButton),
    $("invite").content.cloneNode(true)));
}
/* The first heading that is there: of the page, or of the game that was played last. Who comes back
   from a game with the keyboard goes on from it. */
const TOP = "#heading, #last h2";
const focusTop = () => $("front").querySelector($("hero").hidden ? "#last h2" : "#heading")
  ?.focus({preventScroll: true});
function show() {
  const time = game => Date.parse(game.last_played) || 0;
  const [last] = games.filter(game => game.last_played && game.playable)
    .sort((a, b) => time(b) - time(a));
  showLast(last);
  const mine = games.filter(game => game.own).sort((a, b) => time(b) - time(a));
  $("mine-part").hidden = !mine.length;
  $("mine").replaceChildren(...mine.map(item));
  showFree();
}

/* ---- the shelves of free games ---- */

const FEW = 8;             // games of a shelf that are shown at first
const opened = new Set();  // shelves that show all of theirs
function showFree() {
  const free = games.filter(game => !game.own), many = free.length > FEW;
  $("how-many").textContent = free.length;
  $("finder").hidden = !many;
  const systems = [...new Set(free.map(game => game.system))];
  const menu = $("of-console"), chosen = menu.value;
  menu.replaceChildren(make("option", {value: "", textContent: "All consoles"}),
    ...Object.keys(CONSOLES).filter(system => systems.includes(system)).map(system =>
      make("option", {value: system, textContent: CONSOLES[system].name})));
  menu.value = systems.includes(chosen) ? chosen : "";
  const words = $("find").value.trim(), two = $("for-two").checked;
  if (many && (words || menu.value || two)) {
    const found = search(free, words, menu.value, two), count = found.length;
    $("kinds").hidden = true;
    $("free-list").replaceChildren(make("section", {},
      make("h3", {role: "status", textContent: count ? `${count} game${count > 1 ? "s" : ""}`
        : "No game fits. Try fewer words, or open your own file."}),
      make("ul", {className: "shelf"}, ...found.map(item))));
    return;
  }
  const kinds = shelves(free);
  $("free-list").replaceChildren(...kinds.map(({kind, title, games}) => {
    const heading = make("h3", {id: `kind-${kind}`, textContent: title, tabIndex: -1});
    const all = opened.has(kind) || games.length <= FEW + 1;
    const list = make("ul", {className: "shelf"}, ...games.slice(0, all ? undefined : FEW).map(item));
    const more = make("button", {className: "button more", type: "button",
      textContent: `Show all ${games.length}`, ariaLabel: `Show all ${games.length}: ${title}`});
    more.addEventListener("click", () => {
      opened.add(kind);
      list.append(...games.slice(FEW).map(item));
      more.remove();
      list.children[FEW].querySelector("a")?.focus();
    });
    return make("section", {}, ...kinds.length > 1 ? [heading] : [], list, ...all ? [] : [more]);
  }));
  $("kinds").hidden = kinds.length < 2;
  $("kinds").replaceChildren(...kinds.map(({kind, title}) =>
    make("a", {href: `#kind-${kind}`, textContent: title})));
}
$("finder").addEventListener("submit", event => event.preventDefault());
$("finder").addEventListener("input", showFree);
/* All games. Without those for PlayStation 2, the others are still there. */
async function everyGame() {
  const [all, more] = await Promise.all([engine.games(), ps2.games().catch(error => {
    console.warn(error);
    return [];
  })]);
  return [...all, ...more];
}
async function load() {
  $("front-says").classList.remove("waiting");
  try {
    const found = await everyGame(), same = JSON.stringify(found) === JSON.stringify(games);
    games = found;
    $("front-says").textContent = "";
    if (same) return showRoom();
    const at = document.activeElement, place = at?.closest("#front a")?.getAttribute("href");
    const top = !!at?.matches(TOP);
    show();
    if (top) focusTop();
    if (place) document.querySelector(`#front a[href="${CSS.escape(place)}"]`)
      ?.focus({preventScroll: true});
  } catch (error) {
    console.warn(error);
    $("front-says").textContent = "The list of games could not be loaded. Look at your connection, "
      + "then reload the page.";
  }
  showRoom();
}
async function showRoom() {
  let room = null;
  try { room = await engine.storage(); } catch { /* then without numbers */ }
  const used = games.some(game => game.own || game.last_played);
  $("room").textContent = room?.used !== undefined && room.available
    ? `Used now: ${size(room.used)}. Room left: about ${size(room.available)}.` : "";
  $("empty").hidden = !used;
}
async function showLacks() {
  const lacks = [await engine.support()].flat().filter(Boolean).join(" ");
  $("lacks").hidden = !lacks;
  $("lacks").textContent = lacks;
}

/* ---- opening a file ---- */

const PATIENCE = 10_000;   // milliseconds without news, before the page says something
const opening = {file: null, patch: null, expect: null, found: null, turn: 0, stop: null};
function choose(input, act) {
  // Phones do not know these endings and would not let such files be chosen.
  const element = $(input), endings = element.dataset.endings;
  if (phone.matches) element.removeAttribute("accept");
  else if (endings) element.accept = endings;
  element.value = "";
  element.onchange = () => { if (element.files.length) act([...element.files]); };
  element.click();
}
$("game-file").dataset.endings = [...endings, "zip"].map(ending => `.${ending}`).join();
$("game-file").multiple = true;
$("patch-file").dataset.endings = ".ips,.ups,.bps,.xdelta,.vcdiff";

async function openFiles(chosen) {
  opening.others = 0;
  const zip = chosen.find(({name}) => /\.zip$/i.test(name));
  if (zip && !chosen.some(file => GAME.test(file.name))) {
    try {
      const inside = [];   // a Mac adds names that begin with "._"
      await unzip(zip, name => void (GAME.test(name) && !name.startsWith("._") && inside.push(name)));
      const game = await unzip(zip, name => name === inside[0]);
      opening.others = game && inside.length - 1;
      if (game) chosen = [...chosen, game];
      else opening.empty = true;
    } catch (error) {
      opening.empty = reason(error, "this .zip file is damaged");
    }
  }
  const patch = chosen.find(file => PATCH.test(file.name));
  const file = chosen.find(file => GAME.test(file.name));
  if (file) [opening.file, opening.patch] = [file, patch ?? null];
  else if (patch) opening.patch = patch;
  if (!$("opening").open) {
    $("keep-file").checked = false;
    $("opening").showModal();
  }
  if (!file && !patch) {
    const {empty} = opening, packed = chosen.some(({name}) => /\.(7z|rar)$/i.test(name));
    opening.empty = null;
    if (typeof empty === "string") return showOpening(`It could not be opened: ${empty}.`);
    return showOpening(empty ? "There is no game in this .zip file that can be played here."
      : packed ? "This is a packed file. Unpack it first, then choose the game inside."
      : "This file is not a game that can be played here. Its name tells: a game ends in .gb, "
      + ".gba, .nds, .nes, .sfc, .md and so on.");
  }
  if (!opening.file) return showOpening("Now choose the original game that this patch is for.");
  look();
}
/* What is known before the file has been read. */
function showOpening(text) {
  opening.turn++;   // an answer about the file before is no longer wanted
  opening.stop?.abort();
  opening.stop = null;
  clearTimeout(opening.timer);
  opening.found = null;
  $("opening-title").textContent = opening.expect ? opening.expect.title : "Open a game";
  $("opening-says").textContent = text;
  $("opening-bar").hidden = true;
  $("choose-row").hidden = false;
  $("opening-more").hidden = !opening.file;
  $("opening-warning").hidden = true;
  $("opening-play").disabled = true;
}
async function look() {
  const {file, patch, expect} = opening;
  showOpening(`Reading ${file.name}, ${size(file.size)}…`);
  const turn = opening.turn;
  $("choose-row").hidden = true;
  showPatch();
  const wait = () => {
    clearTimeout(opening.timer);
    opening.timer = setTimeout(() => {
      $("opening-says").textContent = `${file.name} takes longer than usual. You can go on `
        + "waiting, or cancel and try it again.";
    }, PATIENCE);
  };
  wait();
  const {signal} = opening.stop = new AbortController();
  const bar = ({part}) => {
    if (turn !== opening.turn) return;
    if (part !== $("opening-bar").value) wait();
    $("opening-bar").hidden = part === null || part === undefined;
    if (!$("opening-bar").hidden) $("opening-bar").value = part;
  };
  let found;
  try {
    found = await ps2.isOne(file) ? {ok: true, system: "PS2", id: await ps2.idOf(file),
      title: file.name.replace(/\.\w+$/, "")} : await engine.inspect(file, patch, bar, {signal});
  } catch (error) {
    console.warn(error);
    found = {ok: false, problem: "The file could not be read. It may have been moved or deleted. "
      + "Choose it again."};
  }
  if (turn !== opening.turn) return;
  clearTimeout(opening.timer);
  opening.found = found.ok ? found : null;
  $("opening-bar").hidden = true;
  $("choose-row").hidden = found.ok;
  $("opening-title").textContent = found.title ?? expect?.title ?? file.name;
  $("opening-says").textContent = found.ok ? `${nameOf(found.system)} game, ${size(file.size)}.`
    : found.problem ?? "This file is not a game that can be played here.";
  const words = [found.warning], {others} = opening;
  if (others) words.push(`There ${others > 1 ? `are ${others} more games` : "is one more game"} in this `
    + ".zip file. To play another one, unpack it and choose that file.");
  if (found.ok && expect && expect.id !== found.id)
    words.unshift(`This is not the same file as for ${expect.title}, so it does not go on with `
      + "those saves. It is a game of its own.");
  if (found.ok && found.system === "DS")
    words.push(phone.matches ? "DS games are a beta. On most phones they run too slowly."
      : "DS games are a beta and need a computer with a good processor.");
  if (found.ok && found.system === "PS2")
    words.push(phone.matches ? "PlayStation 2 games are a beta. Most phones are too slow for them."
      : "PlayStation 2 games are a beta. Large ones run too slowly on many computers, and some do "
        + "not start. What you save stays in this browser, but not the file.",
      patch && "A patch cannot be used for them.");
  if (found.ok && found.system === "PSX")
    words.push("PlayStation games are a beta: a few do not start yet.");
  const warning = words.filter(Boolean).join(" ");
  $("opening-warning").hidden = !warning;
  $("opening-warning").textContent = warning;
  const free = found.ok && games.some(game => game.id === found.id && !game.own);
  if (free) $("opening-says").textContent += " It is one of the free games of this page.";
  if (found.system === "PS2") $("patch-name").parentElement.hidden = !patch;
  $("keep-line").hidden = !found.ok || free || found.system === "PS2";
  $("keep-text").textContent =
    `Keep the file in this browser (${size(file.size + (patch?.size ?? 0))}).`;
  $("opening-play").disabled = !found.ok;
  if (found.ok) $("opening-play").focus();
}
function showPatch() {
  $("patch-name").parentElement.hidden = false;
  const {patch} = opening;
  $("patch-name").textContent = patch ? `With the patch ${patch.name}.` : "Is there a patch for it?";
  $("add-patch").textContent = patch ? "Take it away" : "Add the patch file";
}
function ask(expect = null) {
  Object.assign(opening, {file: null, patch: null, expect});
  if (!expect) return choose("game-file", openFiles);
  $("keep-file").checked = false;
  showOpening("This browser did not keep the game's file. Choose it again, and you go on where "
    + "you stopped.");
  $("opening").showModal();
}
for (const button of [openButton, $("open-too")]) button.addEventListener("click", () => ask());
$("choose").addEventListener("click", () => choose("game-file", openFiles));
$("add-patch").addEventListener("click", () => {
  if (!opening.patch) return choose("patch-file", openFiles);
  opening.patch = null;
  look();
});
$("opening-cancel").addEventListener("click", () => $("opening").close());
$("opening").addEventListener("close", () => {
  if ($("opening").open) return;   // this comes late: it may be open again
  opening.turn++;
  clearTimeout(opening.timer);
  opening.stop?.abort();
});
$("opening-play").addEventListener("click", () => {
  const {file, patch, found} = opening;
  if (!found) return;
  opening.stop = null;   // the engine goes on with what it has read
  files.set(found.id, {file, patch, keep: $("keep-file").checked, system: found.system,
    title: found.title});
  $("opening").close();
  location.hash = `#play/${encodeURIComponent(found.id)}`;
});

/* Files that are dropped anywhere on the front page. */
let over = 0;
const carries = event => !$("front").hidden && event.dataTransfer?.types.includes("Files");
addEventListener("dragenter", event => {
  if (!carries(event)) return;
  event.preventDefault();
  over++;
  $("drop").hidden = false;
});
addEventListener("dragleave", event => {
  if (carries(event) && --over <= 0) endDrag();
});
addEventListener("dragover", event => { if (carries(event)) event.preventDefault(); });
addEventListener("drop", event => {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();   // never leave the page for a file
  endDrag();
  if ($("front").hidden || $("managing").open) return;
  if (!$("opening").open) Object.assign(opening, {file: null, patch: null, expect: null});
  openFiles([...event.dataTransfer.files]);
});
function endDrag() {
  over = 0;
  $("drop").hidden = true;
}

/* ---- one game's data ---- */

let managed = null;
function sayManaging(text) { $("managing-says").textContent = text; }
function openManaging(game) {
  managed = game;
  $("managing-title").textContent = game.title;
  sayManaging("");
  $("file-part").hidden = !game.own;
  $("keep-now").checked = !!game.kept;
  $("keep-now").disabled = !game.kept && missing(game);
  $("keep-now-text").textContent = $("keep-now").disabled
    ? "Keep it in this browser (choose the file and play once first)."
    : `Keep it in this browser${game.bytes ? ` (${size(game.bytes)})` : ""}.`;
  sure($("forget"), false);
  showOlder(game);
  $("managing").showModal();
}
$("managing-done").addEventListener("click", () => $("managing").close());
$("managing").addEventListener("close", load);

/* Gives a save as a file, the last one or an older one, and says how that went. */
async function exportSave({id, title}, n = 0, when = undefined) {
  try {
    const save = await engine.exportSave(id, n, when);
    const list = await Promise.resolve(engine.saves?.(id)).catch(() => []) ?? [];
    const unfinished = list.find(one => when ? one.when === when : one.n === n)?.unfinished;
    if (!save) return "The game has not saved anything yet.";
    const link = make("a", {href: URL.createObjectURL(save),
      download: `${title.replace(/[^\p{L}\p{N} -]/gu, "").trim() || "game"}${unfinished
        ? " (unfinished)" : ""}.sav`});
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    return unfinished ? "The save was exported, but the game had not finished writing it. "
      + "It may not work." : "The save was exported.";
  } catch (error) {
    return failed("The save could not be exported", error);
  }
}
$("export").addEventListener("click", async () => sayManaging(await exportSave(managed)));
/* The engine keeps the saves before the last one, for somebody who has saved by mistake. */
async function showOlder(game) {
  $("older").hidden = true;
  $("older").open = false;
  const older = (await engine.saves?.(game.id).catch(() => []) ?? []).filter(({n}) => n > 0);
  if (managed !== game || !older.length) return;
  $("older").hidden = false;
  $("older-list").replaceChildren(...older.map(({n, when, unfinished}) => {
    const date = when ? new Date(when).toLocaleString("en-GB", {dateStyle: "medium",
      timeStyle: "short"}) : "not stored yet";
    const time = unfinished ? `${date}, unfinished` : date;
    const button = make("button", {className: "link", textContent: "Export",
      ariaLabel: `Export the save of ${time}`});
    button.addEventListener("click", async () => sayManaging(await exportSave(game, n, when)));
    return make("li", {}, time, button);
  }));
}
$("import").addEventListener("click", () => choose("save-file", async ([file]) => {
  try {
    await engine.importSave(managed.id, file);
    sayManaging("The save was imported. The game starts again with it.");
  } catch (error) {
    sayManaging(failed("The save could not be imported", error));
  }
}));
$("keep-now").addEventListener("change", async () => {
  const on = $("keep-now").checked;
  try {
    await engine.remember(managed.id, on);
    sayManaging(on ? "The file is kept in this browser."
      : "The file was deleted from this browser. Your saves are still here.");
  } catch (error) {
    $("keep-now").checked = !on;
    sayManaging(failed("That did not work", error));
  }
});
/* Buttons that delete ask once more, in their own place. */
function sure(button, on) {
  button.dataset.first ??= button.textContent;
  button.classList.toggle("now", on);
  button.textContent = on ? "Really delete? Press again" : button.dataset.first;
}
for (const [id, act] of [
  ["forget", async () => {
    await engine.forget(managed.id);
    files.delete(managed.id);
    $("managing").close();
  }],
  ["empty", async () => {
    for (const game of games)
      if (game.system !== "PS2" && (game.own || game.last_played)) await engine.forget(game.id);
    await ps2.forget();
    files.clear();
    forgetSettings();
    await load();
    $("front-says").textContent = "Everything was deleted from this browser.";
  }],
]) {
  const button = $(id);
  button.addEventListener("click", async () => {
    const now = button.classList.contains("now");
    sure(button, !now);
    if (!now) return;
    try {
      await act();
    } catch (error) {
      if (id === "forget") sayManaging(failed("That did not work", error));
      else $("room").textContent = failed("That did not work", error);
    }
  });
  button.addEventListener("blur", () => sure(button, false));
}

/* ---- what somebody should know before a game starts ---- */

function warnings(game) {
  if (!game || game.own || game.last_played || agreed.has(game.id)) return [];
  const words = [about(game).warning];
  if (game.system === "DS" && phone.matches)
    words.push("DS games are a beta. On most phones they run too slowly.");
  if (game.system === "PS2" && phone.matches)
    words.push("PlayStation 2 games are a beta. Most phones are too slow for them.");
  if (game.bytes >= VERY_LARGE)
    words.push(`It is a download of ${size(game.bytes)}.`);
  return words.filter(Boolean);
}
function warn(game, words) {
  $("before-title").textContent = game.title;
  $("before-words").replaceChildren(...words.map(textContent => make("p", {textContent})));
  $("before-play").onclick = () => {
    agreed.add(game.id);
    $("before").close();
    location.hash = address(game);
  };
  $("before").showModal();
}
$("before-cancel").addEventListener("click", () => $("before").close());

/* ---- between the front and a game ---- */

const MESSAGES = {
  connecting: ["Getting the game ready…", "", ""],
  closed: ["The game is open in another tab", "Only one tab at a time can play a game, so that "
    + "no save is lost.", "Play here"],
};
/* A channel that tells on the front page what could not be saved when it was closed. */
function told(id, channel, online) {
  const close = channel.close.bind(channel);
  // The engine goes on with that save, and tells again if it cannot be stored.
  // But if two play online, that save is left alone.
  if ($("trouble").dataset.id === id && !online) $("trouble").hidden = true;
  channel.close = async () => {
    const text = await close();
    if (!text) return;
    // A game that was opened for the first time is not in the list of before.
    const list = await engine.games().catch(() => games);
    const game = list.find(game => game.id === id) ?? {id, title: "Your game"};
    $("trouble").querySelector("p").textContent = `${game.title}: ${text}`;
    $("trouble-save").onclick = async () => {
      $("trouble").querySelector("p").textContent = await exportSave(game);
    };
    $("trouble").dataset.id = id;
    $("trouble").hidden = false;
  };
  return channel;
}
$("trouble-close").addEventListener("click", () => { $("trouble").hidden = true; });

/* A game over the internet has other words, and begins only once: whoever goes on after it plays
   alone. */
const NO_LONGER = ["You no longer play together", "", "Play it alone"];
const FAR = {error: NO_LONGER, unstarted: NO_LONGER};
let together = null;       // {id, online} of the one that comes next
function playTogether(id, online) {
  together = {id, online};
  if (chosenGame() === id) route();
  else location.hash = `#play/${encodeURIComponent(id)}`;
}
/* Most visitors never need what belongs to it. */
let friend = null;
async function withFriend(act) {
  try {
    friend ??= await import("./friend.js");
  } catch (error) {
    console.warn(error);
    friend = null;
    const text = "This could not be loaded. Look at your connection, then reload the page.";
    return $("front").hidden ? note(text) : void ($("front-says").textContent = text);
  }
  act(friend);
}
/* What the address says besides a game. It is used once, and does not stay there. */
const CALL = /^#(join|answer)\/(.*)$/;
function called() {
  const [, kind, code] = location.hash.match(CALL) ?? [];
  if (!kind) return;
  history.replaceState(null, "", location.pathname);
  withFriend(({answered, joined}) => {
    if (chosenGame()) return;   // somebody went on in the meantime
    if (kind === "answer") answered(code);
    else join(joined, code);
  });
}
function join(joined, code) {
  joined(code, id => {
    const game = games.find(game => game.id === id);
    return game && {...game, ready: !game.own || !missing(game), words: warnings(game)};
  }, ({id, files: chosen}, online) => {
    if (chosen) files.set(id, chosen);
    playTogether(id, online);
  });
}

/* A PlayStation 2 stays until the page is loaded again. So that is done as soon as the address is
   no longer that of its game. */
let large = null;   // {id, close} of what was opened there
async function playLarge(id, game) {
  here = location.hash;
  large = {id, close: () => {}};
  // It loads the page again the first time, and need not ask once more.
  try { sessionStorage.setItem(AGREED, id); } catch { /* then it does */ }
  $("front").hidden = true;
  try {
    const {open, close} = await import("./ps2/play.js");
    large.close = close;
    if (id === chosenGame()) await open(game);
  } catch (error) {
    console.warn(error);
    $("front").hidden = false;
    $("front-says").textContent = "This game could not be loaded. Look at your connection, then "
      + "reload the page.";
  }
}
async function endLarge() {
  await large.close();
  try { sessionStorage.setItem(SCROLLED, scrolled); } catch { /* then it begins at the top */ }
  location.reload();
}
const SCROLLED = "rewind-tree.scrolled", AGREED = "rewind-tree.agreed";

let scrolled = 0, here = "";   // here: the address of what is shown
function chosenGame() {
  const name = location.hash.match(/^#play\/(.+)$/)?.[1] ?? "";
  try { return decodeURIComponent(name); } catch { return ""; }
}
async function route() {
  if (large) return chosenGame() === large.id ? undefined : endLarge();
  // An answer for the game that waits or runs in this very tab must not end it.
  const [, kind, code] = location.hash.match(CALL) ?? [];
  if (kind === "answer" && (friend?.arrived(code) || $("play").classList.contains("far") && here))
    return history.replaceState(null, "", location.pathname + here);
  here = chosenGame() ? location.hash : "";
  const id = chosenGame(), far = together?.id === id ? together.online : null;
  if (together && !far) together.online.close();
  together = null;
  if (!id) {
    const was = closeGame();
    $("front").hidden = false;
    document.title = "Play and rewind";
    if (!games.length) await load();
    $("far").close();
    called();
    if (!was) return;
    scrollTo(0, scrolled);
    focusTop();
    await load();
    setTimeout(() => $("front").hidden || $("managing").open || load(), 1200);
    return;
  }
  let chosen = files.get(id);
  if (!games.length) await load();
  if (!chosen && id.startsWith("ps2-")) {   // the page was loaded again for it, see `sw.js`
    const file = await ps2.handed(id);
    if (file) chosen = {file, system: "PS2", title: file.name.replace(/\.\w+$/, "")};
  }
  if (id !== chosenGame()) return;   // somebody went on in the meantime
  const game = games.find(game => game.id === id);
  const words = chosen || far ? [] : warnings(game);
  if (words.length || (!chosen && (!game || game.needs_file))) {
    history.replaceState(null, "", location.pathname);
    route();
    if (words.length) warn(game, words);
    else if (game) ask(game);
    else $("unknown").hidden = !games.length;
    return;
  }
  $("unknown").hidden = true;
  scrolled = scrollY;
  for (const dialog of document.querySelectorAll("#front ~ dialog[open]")) dialog.close();
  if (chosen?.system === "PS2" || game?.system === "PS2")
    return playLarge(id, chosen ? {id, title: chosen.title, own: chosen.file} : game);
  $("front").hidden = true;
  let online = far;
  const messages = far ? {...MESSAGES, ...FAR} : MESSAGES;
  const connect = () => {
    const once = online;
    online = null;
    if (!once) messages.error = messages.unstarted = undefined;   // from now on alone
    const channel = chosen || game.own ? engine.open(chosen ?? id, once) : playFree(game, once);
    return channel instanceof Promise ? channel.then(it => told(id, it, once))
      : told(id, channel, once);
  };
  const {title} = game ?? {}, own = !game || game.own;
  openGame({connect, messages, does: game?.does,
    far: "RTCPeerConnection" in window ? () => withFriend(({invite}) => {
      if (chosenGame() === id) invite({id, title: title ?? document.title, own},
        online => playTogether(id, online));
    }) : null,
    saves: () => engine.saves(id),
    exportSave: () => exportSave(games.find(game => game.id === id) ?? {id, title: document.title}),
    async ready() {
      if (!chosen?.keep) return;
      chosen.keep = false;
      try {
        await engine.remember(id, true);
        navigator.storage?.persist?.();
      } catch (error) {
        note(failed("The game's file could not be kept", error));
      }
    }});
}

addEventListener("hashchange", route);
$("front").hidden = location.hash.startsWith("#play/");
await load();
try { agreed.add(sessionStorage.getItem(AGREED)); } catch { /* then it asks */ }
route();
try {
  const before = sessionStorage.getItem(SCROLLED);
  sessionStorage.removeItem(SCROLLED);
  if (before && !chosenGame()) scrollTo(0, Number(before));
} catch { /* it begins at the top */ }
showLacks();
if (!navigator.connection?.saveData)
  import("./demo.js").then(demo => demo.startDemo()).catch(() => { $("demo").hidden = true; });
else $("demo").hidden = true;
