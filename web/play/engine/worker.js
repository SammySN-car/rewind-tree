/* The worker that plays one game. `client.js` starts it, tells it which game, and passes
   everything else on between it and the page. */

import {Core, CoreError} from "./core.js";
import {BadFile, readGame, systemOf} from "./files.js";
import {Helper} from "./helper.js";
import {BadPatch} from "./patches.js";
import {Player} from "./player.js";
import {alone, whenWanted} from "./store.js";
import {SYSTEMS} from "./systems.js";

const HOW_OFTEN = 100;   // milliseconds between two messages about progress

const send = (message, moved) => postMessage(message, moved);
let core = null, player = null, helper = null, told = -Infinity, words = "";

function progress(message) {
  const at = performance.now();
  if (at - told < HOW_OFTEN && (message.part || message.text === words)) return;
  [told, words] = [at, message.text];
  send({type: "progress", ...message});
}

/* What the player is told if the file cannot be played. */
function problemOf(error) {
  if (error instanceof BadFile || error instanceof BadPatch) return error.message;
  if (error instanceof RangeError || /memory/i.test(error.message))
    return "This device has not enough memory for this game. Close other tabs and try again.";
  if (error.name === "NotReadableError" || error.name === "NotFoundError")
    return "The file could not be read. It may have been moved or changed. Choose it again.";
  return `This game could not be opened: ${error.message}.`;
}

async function emulator(name) {
  const answer = await fetch(new URL(`../cores/${name}.wasm`, import.meta.url));
  if (!answer.ok) throw new Error(`the emulator could not be loaded (${answer.status})`);
  // The length is known only if the file does not come packed.
  const size = answer.headers.get("Content-Encoding") ? 0
    : Number(answer.headers.get("Content-Length"));
  const parts = [], reader = answer.body.getReader();
  for (let got = 0; ;) {
    const {done, value} = await reader.read();
    if (done) return WebAssembly.compile(await new Blob(parts).arrayBuffer());
    parts.push(value);
    got += value.length;
    progress({text: "Loading the emulator", part: size ? Math.min(1, got / size) : null});
  }
}
/* Once more, if it got lost on the way. */
const compiled = name => emulator(name).catch(() => emulator(name));

async function prepare({file, patch}) {
  try {
    const system = await systemOf(file);
    if (!system) throw new BadFile("This file is no game that can be played here.");
    core = new Core(await compiled(SYSTEMS[system].core), system);
    const game = await readGame({file, patch, system, core, progress});
    send({type: "prepared", ok: true, system, problem: null, ...game});
  } catch (error) {
    if (!(error instanceof BadFile || error instanceof BadPatch)) console.warn(error);
    send({type: "prepared", ok: false, problem: problemOf(error), warning: null});
  }
}

function leave() {
  helper.hurried = player.over = true;
  player.wake?.();
}

async function play({game, limits, unsaved}) {
  helper = new Helper();
  const ask = (...question) => helper.ask(...question);
  let closing = null;
  await alone(game.id, async () => {
    player = new Player({game, core, send, helper: ask, limits, unsaved});
    const letGo = whenWanted(game.id, () => {
      closing = "It was opened in another tab. Everything was saved here before.";
      leave();
    });
    try {
      await player.begin();
      await player.run();
      await player.finish();
    } finally {
      letGo();
    }
  });
  if (closing) send({type: "closed", reason: closing});
  send({type: "end"});
  close();
}

onmessage = ({data}) => {
  if (data.do === "prepare") prepare(data);
  else if (data.do === "play") {
    play(data).catch(error => {
      console.warn(error);
      // Another page has waited long enough, and this one may no longer write anything.
      if (error.name === "AbortError") send({type: "closed", reason: "It was opened elsewhere."});
      const data = player?.saves?.due ?? null;
      if (data) send({type: "unsaved", data});
      const why = error instanceof CoreError || error instanceof WebAssembly.RuntimeError
        ? `The emulator could not go on with this game (${error.message}).`
        : `The game had to stop: ${error.message}.`;
      send({type: "error", text: why, save: !!data});
      send({type: "end"});
      close();
    });
  } else if (data.do === "close") {
    if (!player) {
      send({type: "end"});
      return close();
    }
    leave();
  } else if (data.do === "seen") {
    if (player) player.unseen--;
  } else if (data.do === "ping") send({type: "pong"});
  else player?.hear(data);
};
