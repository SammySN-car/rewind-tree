/* The emulator works with several threads that share their memory. A browser allows this only
   to a page whose files come with these two headers, which GitHub Pages does not send. So this
   adds them to everything this folder's page gets. It keeps nothing and changes nothing else. */

addEventListener("install", () => skipWaiting());
addEventListener("activate", event => event.waitUntil(clients.claim()));
addEventListener("fetch", event => {
  const {request} = event;
  if (request.cache === "only-if-cached" && request.mode !== "same-origin") return;
  event.respondWith(fetch(request).then(answer => {
    if (!answer.status) return answer;   // from elsewhere, and closed
    const headers = new Headers(answer.headers);
    headers.set("Cross-Origin-Opener-Policy", "same-origin");
    headers.set("Cross-Origin-Embedder-Policy", "require-corp");
    headers.set("Cross-Origin-Resource-Policy", "same-origin");
    const {status, statusText} = answer, none = [204, 205, 304].includes(status);
    return new Response(none ? null : answer.body, {status, statusText, headers});
  }));
});
