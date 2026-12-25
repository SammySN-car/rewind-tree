/* The page of the local player: the library, or the game that the address names. */

import {load} from "./library.js";
import {connect} from "./socket.js";
import {closeGame, openGame} from "./view.js";

const $ = id => document.getElementById(id);
const chosen = () => location.hash.match(/^#play\/(.+)$/)?.[1];

/* The game's own saves; an older player program has no such list. */
async function savesOf(id) {
  const answer = await fetch(`/api/games/${id}/saves`);
  return answer.ok ? answer.json() : [];
}

function route() {
  const id = chosen();
  $("library").hidden = !!id;
  if (id) return openGame({connect: () => connect(id), again: true, saves: () => savesOf(id)});
  const was = closeGame();
  document.title = "Your games";
  load();
  if (!was) return;
  $("heading").focus();
  setTimeout(() => chosen() || load(), 1200);   // by then the last picture has been kept
}
addEventListener("hashchange", route);
route();
