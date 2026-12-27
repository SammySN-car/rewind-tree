/* Playing with a friend over the internet: what both are told, and the two texts that they send
   each other. `meeting.js` makes the connection. The page of the player opens the game. */

import {inspect} from "./engine/client.js";
import {SYSTEMS} from "./engine/systems.js";
import {failed, reason} from "./engine/words.js";
import {unzip} from "./engine/zip.js";
import {BadCode, Meeting, readCode} from "./meeting.js";
import {openDialog} from "./view.js";

const $ = id => document.getElementById(id);
const dialog = $("far");
const PARTS = ["far-ask", "far-send", "far-end"];
const PATCH = /\.(ips|ups|bps|xdelta|vcdiff)$/i;
const TABS = "rewind-tree.answers", ANSWERED = 1500;   // milliseconds
const FAILED = "No connection came about. Your friend's page may have been closed, or one of your "
  + "networks does not let two browsers reach each other directly. Many mobile networks do not, "
  + "nor do those of companies and schools. It often helps if both use a Wi-Fi at home.";

const STILL = "No connection yet. The page of your friend has to be on their screen: a phone puts "
  + "pages to sleep that nobody sees. So ask your friend to go back to it, without loading it "
  + "again. This page goes on trying for five minutes.";

let meeting = null, turn = 0, seen = 0, act = () => {}, answer = () => {}, again = () => {};

function show(part, title) {
  seen = turn;
  for (const one of PARTS) $(one).hidden = one !== part;
  $("far-title").textContent = title;
  if (!dialog.open) openDialog(dialog);
  dialog.scrollTop = 0;   // what is shared is read first, and the buttons are at the end
}
function drop() {
  turn++;
  meeting?.close();
  meeting = null;
  answer = () => {};
}
/* The browser tells it a little later. Then something else may have begun already. */
dialog.addEventListener("close", () => { if (!dialog.open && seen === turn) drop(); });
for (const button of dialog.querySelectorAll("[data-far=close]"))
  button.addEventListener("click", () => dialog.close());
$("far-go").addEventListener("click", () => act());
$("far-again").addEventListener("click", () => again());

function end(text, title = "That did not work", more = null) {
  drop();
  again = more ?? (() => dialog.close());
  $("far-again").hidden = !more;
  $("far-end-words").textContent = text;
  show("far-end", title);
}
/* The first page of both. */
function askFirst({title, about, own = "", button, go}) {
  $("far-game").textContent = about;
  $("far-own").textContent = own;
  $("far-go").textContent = button;
  $("far-go").disabled = false;
  $("far-ask-says").hidden = true;
  act = go;
  show("far-ask", title);
}
function problem(text) {
  $("far-ask-says").textContent = text;
  $("far-ask-says").hidden = !text;
}
/* `play` opens the game with the connection. This is the end of the dialog. */
function meet(play, more) {
  const mine = seen = ++turn;
  const now = meeting = new Meeting(state => {
    if (now !== meeting || mine !== turn) return;
    if (state === "slow") return void ($("far-says").textContent = STILL);
    if (state === "connected") {
      meeting = null;   // it belongs to the game now
      dialog.close();
      play(now.online);
    } else end(FAILED, "No connection", more);
  });
  return now;
}
function toSend(kind, code, words, title) {
  const link = `${location.origin}${location.pathname}#${kind}/${code}`;
  $("far-code").value = link;
  $("far-copy").textContent = kind === "join" ? "Copy the link" : "Copy the answer";
  $("far-copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(link);
      $("far-copy").textContent = "Copied";
    } catch {   // then by hand
      $("far-code").focus();
      $("far-code").select();
      $("far-says").textContent = "This browser does not let the page copy. Copy the marked text.";
    }
  };
  const share = {text: words, url: link};
  $("far-share").hidden = !navigator.canShare?.(share);
  $("far-share").onclick = () => navigator.share(share).catch(() => {});
  $("far-send-title").textContent = title;
}
$("far-code").addEventListener("focus", () => $("far-code").select());

/* ---- the first player ---- */

/* `game` has {id, title, own}, and `play(online)` starts it with the friend. */
export function invite(game, play) {
  drop();
  const more = () => invite(game, play);
  askFirst({title: "Play with a friend over the internet", about: `The game: ${game.title}`,
    own: (game.own ? "Your friend needs the same file of this game. It is never sent: the pages only "
        + "compare whether both are the same. The invitation has the game's name and its "
        + "checksum in it, which can tell what game it is." : ""),
    button: "Make an invitation", async go() {
      $("far-go").disabled = true;
      const now = meet(play, more), mine = turn;
      try {
        const code = await now.invite(game.own ? {sum: game.id, title: game.title} : {free: game.id});
        if (mine !== turn) return;
        toSend("join", code, `Play ${game.title} with me:`, "1. Send this link to your friend");
        $("far-send-words").textContent = "In any messenger. Keep this page open meanwhile.";
        $("far-says").textContent = now.near ? "Your browser could not find out its address in the "
          + "internet. So this works only if your friend is in the same network as you." : "";
        $("far-back").hidden = false;
        $("far-answer").value = "";
        $("far-answer").disabled = false;
        answer = text => take(now, text);
        show("far-send", "Invite your friend");
        $("far-copy").focus();
      } catch (error) {
        if (mine === turn) end(failed("This browser could not make an invitation", error),
          undefined, more);
      }
    }});
}
/* Returns whether that was the answer. */
async function take(now, text) {
  const mine = turn;
  try {
    const found = readCode(text, "answer");
    await now.accept(found);
  } catch (error) {
    if (mine === turn) $("far-says").textContent = error instanceof BadCode ? error.message
      : failed("This answer does not work", error);
    return false;
  }
  if (mine !== turn) return true;
  answer = () => {};
  $("far-answer").disabled = true;
  $("far-says").textContent = "Connecting to your friend…";
  return true;
}
$("far-answer").addEventListener("input", () => {
  if ($("far-answer").value.trim()) answer($("far-answer").value);
  else $("far-says").textContent = "";
});

/* An answer that somebody has opened in the very tab that waits. Returns whether one does. */
export function arrived(code) {
  if (!meeting || !dialog.open) return false;
  if (meeting.first) answer(code);
  else $("far-says").textContent = "This is your own answer. Send it to your friend.";
  return true;
}
/* Mostly an answer that is a link opens a tab of its own. That one hands it to the tab that waits. */
const tabs = new BroadcastChannel(TABS);
tabs.addEventListener("message", async ({data}) => {
  if (typeof data?.answer !== "string" || $("far-send").hidden || !dialog.open) return;
  if (await answer(data.answer)) tabs.postMessage({taken: data.answer});
});
export function answered(code) {
  drop();
  const mine = turn;
  const taken = ({data}) => {
    if (data?.taken !== code || mine !== turn) return;
    clearTimeout(timer);
    tabs.removeEventListener("message", taken);
    end("The answer has arrived. Go back to the tab with your game. You can close this one.",
      "Your friend is there");
  };
  const timer = setTimeout(() => {
    tabs.removeEventListener("message", taken);
    if (mine !== turn) return;
    toSend("answer", code, "", "The answer of your friend");
    $("far-send-words").textContent = "No other tab of this browser waits for it. Copy it, go to "
      + "the page where you made the invitation, and paste it there.";
    $("far-back").hidden = true;
    $("far-share").hidden = true;
    $("far-says").textContent = "";
    show("far-send", "This is an answer");
  }, ANSWERED);
  tabs.addEventListener("message", taken);
  tabs.postMessage({answer: code});
}

/* ---- the second player ---- */

/* `find` gives the game with an id, if this page has it, with `ready` if its file is here.
   `play(game, online)` starts it, and `game.files` are those that were chosen just now. */
export function joined(code, find, play) {
  drop();
  let found;
  try {
    found = readCode(code, "join");
  } catch (error) {
    return end(error.message, "This invitation does not work");
  }
  const {about} = found, wanted = about.free ?? about.sum;
  const game = find(wanted) ?? (about.sum ? {id: wanted, title: about.title, own: true} : null);
  if (!game) return end("This page does not know the game. Reload the page, then open the "
    + "invitation again.", "This invitation does not work");
  // Whoever has invited may call a game what they like. The name that is known here counts.
  const title = game.title || "a game", here = game.ready || !game.own;
  const needs = "It is no free game of this page, so you need the same file as your friend. It "
    + "stays on your device.";
  askFirst({title: "A friend invites you to play", about: `The game: ${title}`,
    own: here ? (game.words ?? []).join(" ") : needs,
    button: here ? "Join" : "Choose the file and join",
    go: here ? () => join(found, play, game) : () => choose(found, play, game)});
}
function choose(found, play, game) {
  const input = $("far-file"), mine = turn;
  input.value = "";
  input.onchange = async () => {
    const chosen = [...input.files], patch = chosen.find(({name}) => PATCH.test(name)) ?? null;
    let file = chosen.find(one => one !== patch);
    if (!file || mine !== turn) return;
    $("far-go").disabled = true;
    problem("");
    try {
      if (/\.zip$/i.test(file.name)) {
        const endings = Object.values(SYSTEMS).flatMap(({endings}) => endings);
        file = await unzip(file, name => endings.includes(name.split(".").at(-1).toLowerCase()))
          ?? file;
      }
      const {ok, id, problem: why} = await inspect(file, patch, () => {}, {online: true});
      if (mine !== turn) return;
      if (!ok) throw new Error(why);
      if (id !== game.id) throw new Error("This is not the same file as that of your friend. Both "
        + "need exactly the same one. If yours has a patch, choose both files together.");
      return join(found, play, {...game, files: {file, patch}});
    } catch (error) {
      if (mine !== turn) return;
      console.warn(error);
      problem(`${reason(error, "This file could not be read. Choose it again")}.`);
      $("far-go").disabled = false;
    }
  };
  input.click();
}
async function join(found, play, game) {
  $("far-go").disabled = true;
  const now = meet(online => play(game, online), null), mine = turn;
  try {
    const code = await now.join(found);
    if (mine !== turn) return;
    toSend("answer", code, "", "Send this answer back to your friend");
    $("far-send-words").textContent = "The two of you are connected as soon as your friend has "
      + "opened or pasted it. Then the game starts here by itself.";
    $("far-back").hidden = true;
    $("far-says").textContent = "Then come back to this page and keep it on the screen. It waits for "
      + "your friend."
      + (now.near ? " Your browser could not find out its address in the internet, so this works "
        + "only if both of you are in the same network." : "");
    show("far-send", "One more step");
    $("far-copy").focus();
  } catch (error) {
    if (mine === turn) end(failed("This browser could not make an answer", error));
  }
}
