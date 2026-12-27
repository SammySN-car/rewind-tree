/* The worker that plays one game. `client.js` starts it, tells it which game, and passes
   everything else on between it and the page. */

import {Core, CoreError} from "./core.js";
import {BadFile, readGame, systemOf} from "./files.js";
import {load, renew} from "./load.js";
import {Helper} from "./helper.js";
import {BadPatch} from "./patches.js";
import {Player} from "./player.js";
import {alone, keepsNothing, whenWanted} from "./store.js";
import {Sha256} from "./sums.js";
import {SYSTEMS} from "./systems.js";
import {reason} from "./words.js";

const HOW_OFTEN = 100;   // milliseconds between two messages about progress

const send = (message, moved) => postMessage(message, moved);
let core = null, sum = null, player = null, helper = null, told = -Infinity, words = "";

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
  const why = reason(error);
  return why ? `This game could not be opened: ${why}.`
    : "This game could not be opened. Its file may be damaged.";
}

async function loaded(name) {
  const parts = await load(new URL(`../cores/${name}.wasm`, import.meta.url), {
    progress(got, {headers}) {
      // The length is known only if the file does not come packed.
      const size = headers.get("Content-Encoding") ? 0 : Number(headers.get("Content-Length"));
      progress({text: "Loading the emulator", part: size ? Math.min(1, got / size) : null});
    },
  }).catch(error => { 
    console.warn(error);
    throw new Error(`the emulator could not be loaded, ${reason(error, "it did not arrive")}`);
  });
  return new Blob(parts).arrayBuffer();
}

/* `online`: the game is for two far from each other, who need the same emulator. */
async function prepare({file, patch, online}) {
  try {
    const system = await systemOf(file);
    if (!system) throw new BadFile("This file is no game that can be played here.");
    const emulator = await loaded(SYSTEMS[system].core);
    if (online) sum = sumOf(emulator);
    core = new Core(await WebAssembly.compile(emulator), system);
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

function sumOf(data) {
  const sum = new Sha256();
  sum.add(new Uint8Array(data));
  return Uint8Array.from(sum.hex().match(/../g), pair => parseInt(pair, 16));
}
/* With somebody far away. Nothing is stored, so another tab may have the same game. `files` are
   those of the page. */
async function playTogether(game, {port, first, files}) {
  const {Together} = await import("./together.js");
  const own = performance.getEntriesByType("resource").map(({name}) => name);
  player = new Together({game, core, send, port, first, sum, renew: () => renew([...files, ...own])});
  await player.run();
  await player.last;
  send({type: "end"});
  close();
}

async function play({game, limits, unsaved, online}) {
  if (online) return playTogether(game, online);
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
      const lost = await keepsNothing();
      if (lost) player.say(lost);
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
        ? player?.ran ? "The emulator could not go on with this game."
          : "The emulator cannot open this game. Its file may be damaged, or of a kind that does not "
            + "work here."
        : reason(error) ? `The game had to stop: ${reason(error)}.`
          : "The game had to stop, as something went wrong here. Try it again.";
      send({type: "error", text: why, save: !!data});
      send({type: "end"});
      close();
    });
  } else if (data.do === "close") {
    if (!player) {
      send({type: "end"});
      return close();
    }
    if (helper) leave();
    else player.leave();
  } else if (data.do === "seen") {
    if (player) player.unseen--;
  } else if (data.do === "ping") send({type: "pong"});
  else player?.hear(data);
};
