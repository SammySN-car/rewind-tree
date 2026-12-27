/* Gets a free game's file, shows how far it is, and stops when somebody leaves. Then the
   engine plays it like any other file. This is a channel, see `link.js`. */

import {inspect, open} from "./engine/client.js";
import {load} from "./engine/load.js";
import {reason} from "./engine/words.js";
import {unpacked} from "./engine/zip.js";

const GAMES = new URL("games/", import.meta.url);

/* `online` as in `open` of the engine. */
export function playFree(game, online = null) {
  const stop = new AbortController();
  let inner = null;
  const channel = {
    send(message) { inner?.send(message); },
    close() {
      stop.abort();
      if (!inner) online?.close();
      return inner?.close();
    },
  };
  const tell = message => { if (!stop.signal.aborted) channel.onmessage?.(message); };
  (async () => {
    const file = await download(game, stop.signal, tell);
    // The first game also brings the emulator.
    tell({type: "progress", text: "Starting the emulator", part: null});
    const found = await inspect(file, null, message => tell({type: "progress", ...message}),
      {signal: stop.signal, online: !!online});
    if (stop.signal.aborted) return;
    if (!found.ok) throw new Error(found.problem);
    if (found.id !== game.id) throw new Error("The game was damaged on its way here. Try again.");
    const opened = open({file, patch: null}, online);   // an object, or a promise of one
    opened.onmessage = tell;
    inner = await opened;
    inner.onmessage = tell;
    if (stop.signal.aborted) inner.close();
  })().catch(error => {
    online?.close();
    console.warn(error);
    tell({type: "error", text: `${reason(error, "This game could not be opened. Try it again")}.`});
  });
  return channel;
}

async function download({file, bytes}, signal, tell) {
  const progress = part => tell({type: "progress", text: "Loading the game", part});
  progress(0);
  const get = cache => load(new URL(file, GAMES), {signal, cache,
    progress: got => progress(Math.min(1, got / bytes))});
  try {
    // Asks whether the file has changed, but does not load it twice. Without a connection the one
    // that this browser still has will do: its checksum tells whether it is the right one.
    const parts = await get("no-cache").catch(error => {
      if (signal.aborted) throw error;
      console.info(`Is it still here? ${error.message}`);
      return get("force-cache");
    });
    return await unpacked(new File(parts, file.split("/").at(-1)));
  } catch (error) {
    console.warn(error);
    throw new Error("The game could not be loaded. Look at your connection, then try again.");
  }
}
