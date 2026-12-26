/* Gets a file from this site. A connection may fall asleep half way without an error, so if
   nothing comes for a while, the file is asked for again. */

const SILENT = 8000;   // milliseconds
const TRIES = 3;

/* Returns its parts. `progress` hears how many bytes came, and the answer they belong to. */
export async function load(address, {signal, cache, progress = () => {}} = {}) {
  for (let left = TRIES - 1; ; left--) {
    const stop = new AbortController(), quit = () => stop.abort(signal.reason);
    let timer = 0;
    const wait = () => {
      clearTimeout(timer);
      timer = setTimeout(() => stop.abort(new Error("nothing came any more")), SILENT);
    };
    signal?.throwIfAborted();
    signal?.addEventListener("abort", quit);
    try {
      wait();
      const answer = await fetch(address, {signal: stop.signal, ...cache && {cache}});
      if (!answer.ok) throw new Error(`the answer was ${answer.status}`);
      const parts = [], reader = answer.body.getReader();
      for (let got = 0; ;) {
        const {done, value} = await reader.read();
        if (done) return parts;
        wait();
        parts.push(value);
        progress(got += value.length, answer);
      }
    } catch (error) {
      if (signal?.aborted || !left) throw error;
      console.info(`Asking again for ${address}: ${error.message}`);
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", quit);
    }
  }
}
