/* The PlayStation 2 here works with several threads that share their memory. A browser allows
   this only to a page whose files come with these two headers, which GitHub Pages does not send.
   So this adds them to what the page gets. It is asked for by `ps2/play.js` when somebody opens
   such a game, keeps no files, and changes nothing else. */

addEventListener("install", () => skipWaiting());
addEventListener("activate", event => event.waitUntil(clients.claim()));
addEventListener("fetch", event => {
  const {request} = event;
  if (request.cache === "only-if-cached" && request.mode !== "same-origin") return;
  event.respondWith(fetch(request).then(answer => {
    if (!answer.status) return answer;   // a page that has moved: the browser asks again
    const headers = new Headers(answer.headers);
    headers.set("Cross-Origin-Opener-Policy", "same-origin");
    headers.set("Cross-Origin-Embedder-Policy", "require-corp");
    headers.set("Cross-Origin-Resource-Policy", "same-origin");
    const {status, statusText} = answer, none = [204, 205, 304].includes(status);
    return new Response(none ? null : answer.body, {status, statusText, headers});
  }));
});

/* For the headers the page has to be loaded once more. The visitor's own file waits here in the
   meantime, as the page forgets what was chosen. This is only a note of where it is, no copy. */
let waiting = null;
addEventListener("message", event => {
  const {hold, give} = event.data, [port] = event.ports;
  if (hold) {
    waiting = hold;
    event.waitUntil(new Promise(done => setTimeout(done, 20_000)));
  }
  port.postMessage(give && waiting?.id === give ? waiting.file : null);
  if (give) waiting = null;
});
