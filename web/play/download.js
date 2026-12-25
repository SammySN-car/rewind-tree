/* Gets a free game's file, shows how far it is, and stops when somebody leaves. Then the
   engine plays it like any other file. This is a channel, see `link.js`. */

import {inspect, open} from "./engine/client.js";

const GAMES = new URL("games/", import.meta.url);

export function playFree(game) {
  const stop = new AbortController();
  let inner = null;
  const channel = {
    send(message) { inner?.send(message); },
    close() {
      stop.abort();
      return inner?.close();
    },
  };
  const tell = message => { if (!stop.signal.aborted) channel.onmessage?.(message); };
  (async () => {
    const file = await download(game, stop.signal, tell);
    // The first game also brings the emulator.
    tell({type: "progress", text: "Starting the emulator", part: null});
    const found = await inspect(file, null, message => tell({type: "progress", ...message}),
      {signal: stop.signal});
    if (stop.signal.aborted) return;
    if (!found.ok) throw new Error(found.problem);
    if (found.id !== game.id) throw new Error("The game was damaged on its way here. Try again.");
    const opened = open({file, patch: null});   // an object, or a promise of one
    opened.onmessage = tell;
    inner = await opened;
    inner.onmessage = tell;
    if (stop.signal.aborted) inner.close();
  })().catch(error => tell({type: "error", text: error.message}));
  return channel;
}

async function download({file, bytes}, signal, tell) {
  const progress = part => tell({type: "progress", text: "Loading the game", part});
  progress(0);
  try {
    // Asks whether the file has changed, but does not load it twice.
    const answer = await fetch(new URL(file, GAMES), {signal, cache: "no-cache"});
    if (!answer.ok) throw new Error(answer.status);
    const parts = [], reader = answer.body.getReader();
    for (let got = 0; ;) {
      const {done, value} = await reader.read();
      if (done) return new File(parts, file.split("/").at(-1));
      parts.push(value);
      progress(Math.min(1, (got += value.length) / bytes));
    }
  } catch (error) {
    console.warn(error);
    throw new Error("The game could not be loaded. Look at your connection, then try again.");
  }
}
