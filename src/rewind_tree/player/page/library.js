/* The list of games on this computer. */

const $ = id => document.getElementById(id);
const make = (tag, props = {}, ...children) => {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children);
  return element;
};

export function howLong(seconds) {
  if (seconds < 60) return "less than a minute";
  const minutes = Math.round(seconds / 60), hours = Math.floor(minutes / 60);
  if (!hours) return `${minutes} min`;
  return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
}
const relative = new Intl.RelativeTimeFormat("en", {numeric: "auto"});
export function whenWas(iso) {
  const then = new Date(iso), day = date => new Date(date).setHours(0, 0, 0, 0);
  const days = Math.round((day(then) - day(Date.now())) / 86_400_000);
  if (Number.isNaN(days)) return "";
  if (days > -14) return relative.format(Math.min(0, days), "day");
  return then.toLocaleDateString("en-GB", {day: "numeric", month: "long", year: "numeric"});
}

/* The last picture, or the first letter of a game that nobody has opened yet. */
function picture(game) {
  const frame = make("span", {className: `picture ${game.system.toLowerCase()}`,
    ariaHidden: "true"});
  const letter = () => {
    frame.classList.add("letter");
    frame.replaceChildren(game.icon ? make("img", {src: game.icon, alt: ""})
      : (game.title.replace(/^(the|a) /i, "")[0] ?? "?").toUpperCase());
  };
  if (!game.cover) letter();
  else {
    const address = `${game.cover}?${encodeURIComponent(game.last_played ?? "")}`;
    frame.append(make("img", {src: address, alt: "", onerror: letter}));
  }
  return frame;
}

/* A patched game names the one that it was made from. */
const basedOn = (game, tag) => game.base
  ? [make(tag, {className: "based", textContent: `Based on ${game.base}`})] : [];

function lastPlayed(game) {
  const box = $("last");
  box.hidden = !game;
  if (!game) return box.replaceChildren();
  const go = make("a", {className: "button now", href: `#play/${game.id}`});
  go.innerHTML = '<svg class="i" aria-hidden="true"><use href="#i-play"/></svg>Continue';
  go.setAttribute("aria-label", `Continue ${game.title}`);
  box.replaceChildren(picture(game), make("div", {},
    make("h2", {textContent: game.title}), ...basedOn(game, "p"),
    make("p", {textContent: `${game.system}. Played ${whenWas(game.last_played)}, `
      + `${howLong(game.seconds_played)} in all.`}), go));
}

function item(game) {
  const played = game.last_played
    ? `${howLong(game.seconds_played)}, ${whenWas(game.last_played)}` : "not played yet";
  return make("li", {}, make("a", {href: `#play/${game.id}`}, picture(game),
    make("b", {textContent: game.title}),
    make("span", {className: "facts"}, `${game.system}, ${played}`,
      ...basedOn(game, "span"))));
}

const KINDS = {All: () => true, GB: game => game.system === "GB",
  GBA: game => game.system === "GBA", DS: game => game.system === "DS",
  Patched: game => !!game.patch};
const MANY = 9;   // games, from which on they can be searched and filtered
let games = [], kind = "All";
function showKinds() {
  const some = Object.keys(KINDS).filter(name => games.some(KINDS[name])
    && (name === "All" || !games.every(KINDS[name])));
  if (!some.includes(kind)) kind = "All";
  $("filters").hidden = games.length < MANY;
  $("kinds").hidden = some.length < 2;
  $("kinds").replaceChildren(...some.map(name => {
    const button = make("button", {className: "button", textContent: name});
    button.ariaPressed = String(name === kind);
    button.addEventListener("click", () => {
      kind = name;
      for (const one of $("kinds").children) one.ariaPressed = String(one === button);
      show();
    });
    return button;
  }));
}
function show() {
  const wanted = $("find").value.trim().toLowerCase(), all = !wanted && kind === "All";
  const fits = game => KINDS[kind](game)
    && `${game.title} ${game.base ?? ""}`.toLowerCase().includes(wanted);
  const good = games.filter(game => game.playable), last = all
    ? good.find(game => game.last_played) : null;
  const rest = good.filter(game => game !== last && fits(game));
  lastPlayed(last);
  $("heading").textContent = last ? "Your other games" : "Your games";
  $("shelf").replaceChildren(...rest.map(item));
  document.querySelector(".shelf-top").hidden = !games.length || (!!last && good.length === 1);
  $("library-says").textContent = !all && !rest.length ? "No game fits." : "";
  $("broken").hidden = !all || good.length === games.length;
  $("broken-list").replaceChildren(...games.filter(game => !game.playable).map(game =>
    make("li", {}, make("b", {textContent: game.title}),
      make("span", {textContent: game.problem ?? "Nobody knows why."}),
      make("span", {className: "facts"}, game.patch ?? game.file,
        ...basedOn(game, "span")))));
}

/* One answer can get lost on the way, so it asks up to three times. */
async function ask(more = 2) {
  try {
    const answer = await fetch("/api/games");
    if (!answer.ok) throw new Error(answer.status);
    return await answer.json();
  } catch (error) {
    if (!more) throw error;
    await new Promise(done => setTimeout(done, 400));
    return ask(more - 1);
  }
}

let asked = 0;
export async function load() {
  const now = ++asked;
  try {
    const {games: found, folder} = await ask();
    if (now !== asked) return;   // somebody has asked again since
    const time = game => Date.parse(game.last_played) || 0;
    games = found.sort((a, b) => time(b) - time(a) || a.title.localeCompare(b.title));
    $("folder").textContent = folder;
    $("patches").textContent = folder + (folder.includes("\\") ? "\\" : "/") + "patches";
    $("nothing").hidden = games.length > 0;
    $("adding").hidden = false;
    showKinds();
    show();
  } catch {
    if (now !== asked) return;
    $("adding").hidden = true;
    $("library-says").textContent = "The player program does not answer. Start it again on "
      + "this computer, then reload this page.";
  }
}
$("find").addEventListener("input", show);
$("look-again").addEventListener("click", load);
