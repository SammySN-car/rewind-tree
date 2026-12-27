/* The direct connection between two browsers, and the two short texts that make it: the first
   player sends an invitation, the second one sends an answer back. They go by any messenger, as
   there is no server here that could carry them.

   A text holds only what is needed: where the browser can be reached, the fingerprint of its key
   (so nobody in between can take part), and which game it is. Every part of it is checked, and
   the description that the browser wants is written here, never taken from the other side. */

import {bye, LARGEST} from "./engine/wire.js";

/* The one server that is asked, and only after somebody has chosen to play over the internet:
   it tells a browser under which address others see it. Without one, two players only find each
   other in the same network. It gets nothing about the game or the other player.
   https://developers.cloudflare.com/realtime/turn/faq/ */
export const STUN = "stun:stun.cloudflare.com:3478";

const FORMAT = 1, KINDS = {join: 1, answer: 2};
const GATHER = 5000;       // milliseconds to find out the own addresses
const RENEW = 4000;        // milliseconds between two times of telling the browser where to look
const SLOW = 15_000;       // milliseconds until the first player is told what may be wrong
const PATIENCE = 300_000;  // and until this is given up. A phone may have put the other page to sleep
const MANY = 200;          // messages in a second, more than a game ever sends
const SAVED = 5000;        // and how many at once, as they pile up while a page stands still
const PLACES = 8, NAME = 60;
const HOST = 0, SEEN = 1;  // an address of the device itself, and the one that others see

/* ---- the texts ---- */

/* A text that is no invitation, or not a whole one. The message is for the player. */
export class BadCode extends Error {}

const text = new TextEncoder(), words = new TextDecoder("utf-8", {fatal: true});
const LETTERS = /^[A-Za-z0-9+/]+$/;   // of the names and passwords that a browser invents
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.local$/i;

function sumOf(bytes) {
  let sum = 0xFFFF;
  for (const byte of bytes) {
    sum ^= byte << 8;
    for (let bit = 0; bit < 8; bit++) sum = (sum & 0x8000 ? sum << 1 ^ 0x1021 : sum << 1) & 0xFFFF;
  }
  return sum;
}
const hex = bytes => Array.from(bytes, byte => byte.toString(16).padStart(2, "0"));
const fromHex = digits => digits.match(/../g).map(pair => parseInt(pair, 16));

/* An address as bytes: 4 of an old one, 16 of a new one, or 16 of a name that hides it. */
function bytesOf(address) {
  if (UUID.test(address)) return [2, fromHex(address.slice(0, 36).replaceAll("-", ""))];
  if (/^\d+(\.\d+){3}$/.test(address)) {
    const four = address.split(".").map(Number);
    return four.every(part => part < 256) ? [0, four] : null;
  }
  if (!/^[0-9a-f:]+$/i.test(address) || !address.includes(":")) return null;
  const [left, right] = address.split("::").map(part => part ? part.split(":") : []);
  const gap = right ? 8 - left.length - right.length : 0;
  const parts = [...left, ...Array(Math.max(0, gap)).fill("0"), ...right ?? []];
  if (parts.length !== 8 || parts.some(part => !/^[0-9a-f]{1,4}$/i.test(part))) return null;
  return [1, parts.flatMap(part => fromHex(part.padStart(4, "0")))];
}
function addressOf(kind, bytes) {
  const digits = hex(bytes);
  if (kind === 0) return bytes.join(".");
  if (kind === 1) return Array.from({length: 8}, (_, i) => digits[2 * i] + digits[2 * i + 1]).join(":");
  return `${[[0, 4], [4, 6], [6, 8], [8, 10], [10, 16]].map(([from, to]) =>
    digits.slice(from, to).join("")).join("-")}.local`;
}

/* What the browser says about itself, as far as it matters. */
function partsOf(sdp) {
  const line = name => sdp.match(new RegExp(`^a=${name}:(.+?)\\s*$`, "m"))?.[1] ?? "";
  const print = line("fingerprint").match(/^sha-256 ([0-9A-F:]{95})$/i)?.[1];
  if (!print || line("mid") !== "0") throw new Error("this browser connects in an unknown way");
  const places = [];
  for (const [, protocol, address, port, type] of
    sdp.matchAll(/^a=candidate:\S+ 1 (\S+) \d+ (\S+) (\d+) typ (\S+)/gm)) {
    const seen = {host: HOST, srflx: SEEN}[type], bytes = bytesOf(address);
    if (protocol.toLowerCase() === "udp" && seen !== undefined && bytes)
      places.push({seen, kind: bytes[0], bytes: bytes[1], port: Number(port)});
  }
  places.sort((a, b) => b.seen - a.seen);
  return {name: line("ice-ufrag"), password: line("ice-pwd"),
    print: fromHex(print.replaceAll(":", "")), places: places.slice(0, PLACES)};
}
/* The description for the browser, with nothing in it that was not checked. */
function sdpOf({name, password, print}, setup) {
  return ["v=0", "o=- 1 2 IN IP4 127.0.0.1", "s=-", "t=0 0", "a=group:BUNDLE 0",
    "m=application 9 UDP/DTLS/SCTP webrtc-datachannel", "c=IN IP4 0.0.0.0",
    `a=ice-ufrag:${name}`, `a=ice-pwd:${password}`, "a=ice-options:trickle",
    `a=fingerprint:sha-256 ${hex(print).join(":").toUpperCase()}`, `a=setup:${setup}`, "a=mid:0",
    "a=sctp-port:5000", "a=max-message-size:262144", ""].join("\r\n");
}
const candidateOf = ({seen, kind, bytes, port}, i, name) => ({sdpMid: "0", sdpMLineIndex: 0,
  candidate: `candidate:${name} 1 udp ${(seen ? 1677729535 : 2122260223) - 256 * i} `
    + `${addressOf(kind, bytes)} ${port} typ ${seen ? "srflx raddr 0.0.0.0 rport 0" : "host"}`});

/* `about` is {free: id} for a game of this site, or {sum, title} for a file. `tag` tells which
   invitation an answer belongs to. */
function pack(kind, {name, password, print, places}, tag, about = null) {
  const short = value => [text.encode(value).length, ...text.encode(value)];
  const bytes = [FORMAT, KINDS[kind], ...tag, ...print, ...short(name), ...short(password),
    places.length, ...places.flatMap(({seen, kind, bytes, port}) =>
      [seen << 4 | kind, ...bytes, port >> 8, port & 255])];
  if (about?.free) bytes.push(0, ...short(about.free));
  else if (about) bytes.push(1, ...fromHex(about.sum), ...short([...about.title].slice(0, NAME).join("")));
  const sum = sumOf(bytes);
  return btoa(String.fromCharCode(...bytes, sum >> 8, sum & 255)).replaceAll("+", "-")
    .replaceAll("/", "_").replace(/=+$/, "");
}
function unpack(code) {
  let all;
  try {
    all = Uint8Array.from(atob(code.replaceAll("-", "+").replaceAll("_", "/")),
      letter => letter.charCodeAt(0));
  } catch { return null; }
  if (all.length < 50 || sumOf(all.subarray(0, -2)) !== (all.at(-2) << 8 | all.at(-1))) return null;
  if (all[0] !== FORMAT) throw new BadCode("Your two pages are not of the same version. Both reload "
    + "the page, then begin again. If that does not help, wait ten minutes and do it once more.");
  let at = 1;
  const end = all.length - 2, take = count => {
    if (at + count > end) throw new Error("too short");
    return [...all.subarray(at, at += count)];
  };
  const byte = () => take(1)[0], short = () => words.decode(Uint8Array.from(take(byte())));
  try {
    const kind = Object.keys(KINDS).find(name => KINDS[name] === all[at]);
    at++;
    const tag = take(4), print = take(32), name = short(), password = short(), places = [];
    if (!kind || !LETTERS.test(name) || !LETTERS.test(password) || name.length < 4
      || password.length < 22) throw new Error("no names");
    for (let left = byte(); left--;) {
      const first = byte(), seen = first >> 4, kind = first & 15;
      if (seen > 1 || kind > 2 || places.length === PLACES) throw new Error("no address");
      const bytes = take(kind ? 16 : 4), [high, low] = take(2);
      places.push({seen, kind, bytes, port: high << 8 | low});
      if (!places.at(-1).port) throw new Error("no port");
    }
    let about = null;
    if (kind === "join") {
      if (byte()) about = {sum: hex(take(32)).join(""), title: short().replace(/\p{C}/gu, "")};
      else about = {free: short()};
      if (about.free !== undefined && !/^[a-z0-9-]{1,60}$/.test(about.free)
        || about.title?.length > 2 * NAME) throw new Error("no game");
    }
    if (at !== end) throw new Error("too long");
    return {kind, tag, about, side: {name, password, print, places}};
  } catch (error) {
    console.warn(error);
    return null;
  }
}
/* Finds what is wanted, a "join" or an "answer", in whatever somebody has pasted: the whole
   message, the link, or only its end. */
export function readCode(pasted, wanted) {
  const found = [pasted, pasted.replace(/\s+/g, "")].flatMap(all =>
    [...all.matchAll(/[\w-]{60,1200}/g)]).map(([code]) => unpack(code)).find(Boolean);
  if (!found) throw new BadCode(wanted === "join" ? "This invitation is not whole. Ask your friend "
    + "to send it again." : "This is not a whole answer. Copy all of what your friend has sent.");
  if (found.kind !== wanted) throw new BadCode(wanted === "join"
    ? "This is an answer, and not an invitation." : "This is the invitation itself. Send it to your "
      + "friend, who then gets an answer for you.");
  return found;
}

/* ---- the connection ---- */

export class Meeting {
  /* `on` is called once with "connected", "failed" or "gone", and before that perhaps with "slow". */
  constructor(on) {
    Object.assign(this, {on, state: "new", first: true, port: null});
    this.browser = new RTCPeerConnection({iceServers: STUN ? [{urls: STUN}] : []});
    const {port1, port2} = new MessageChannel();
    [this.inside, this.port] = [port1, port2];
    // Both sides make the same two, so none has to be announced.
    this.quick = this.browser.createDataChannel("quick", {negotiated: true, id: 0, ordered: false,
      maxRetransmits: 0});
    this.sure = this.browser.createDataChannel("sure", {negotiated: true, id: 1});
    let budget = SAVED, before = performance.now();
    for (const way of [this.quick, this.sure]) {
      way.binaryType = "arraybuffer";
      way.onopen = () => this.quick.readyState === "open" && this.sure.readyState === "open"
        && this.#become("connected");
      way.onclose = () => this.#become("gone");
      way.onmessage = ({data}) => {
        const now = performance.now();
        budget = Math.min(SAVED, budget + (now - before) / 1000 * MANY) - 1;
        before = now;
        if (budget < 0) return this.close();
        const fits = data instanceof ArrayBuffer && data.byteLength <= LARGEST;
        this.inside.postMessage({sure: way === this.sure, data: fits ? data : null});
      };
    }
    this.browser.onconnectionstatechange = () => {
      const {connectionState: state} = this.browser;
      // Before there was a connection this may still change, see `#look`.
      if (state === "closed" || state === "failed" && this.state === "connected")
        this.#become("gone");
    };
    this.inside.onmessage = ({data: {sure, data}}) => {
      const way = sure ? this.sure : this.quick;
      // Old buttons are of no use: better none than late ones.
      if (way.readyState === "open" && (sure || way.bufferedAmount < 4096)) way.send(data);
    };
    this.leave = () => this.#sayBye();
    addEventListener("pagehide", this.leave);
  }
  #become(state) {
    if (this.state === "gone" || this.state === "closed" || this.state === state) return;
    this.state = state;
    if (state === "gone") this.inside.postMessage("gone");
    if (state !== "new") this.#rest();
    this.on(state);
  }

  #rest() {
    clearInterval(this.renewing);
    clearTimeout(this.telling);
    clearTimeout(this.waiting);
  }

  async #own() {
    const {browser} = this;
    await browser.setLocalDescription();
    if (browser.iceGatheringState !== "complete")
      await new Promise(done => {
        const timer = setTimeout(done, GATHER);
        browser.addEventListener("icegatheringstatechange", () => {
          if (browser.iceGatheringState !== "complete") return;
          clearTimeout(timer);
          done();
        });
      });
    const parts = partsOf(browser.localDescription.sdp);
    if (!parts.places.length) throw new Error("this browser does not say where it can be reached");
    /* Only in the same network, perhaps, as the server did not answer. */
    this.near = !parts.places.some(({seen}) => seen);
    return parts;
  }
  /* A browser gives up after half a minute, but an answer may take many on its way. Until then
     both have to call each other, or their routers let nobody in. So it is told the same again,
     each time by a new name, as it would not listen otherwise. */
  #look({places}) {
    let name = 0;
    const look = () => {
      for (const [i, place] of places.entries())
        this.browser.addIceCandidate(candidateOf(place, i, ++name)).catch(() => {});
    };
    look();
    this.renewing = setInterval(look, RENEW);
  }

  /* The first player: makes an invitation to a game, and gets the answer to it. */
  async invite(about) {
    const parts = await this.#own();
    this.tag = parts.print.slice(0, 4);
    return pack("join", parts, this.tag, about);
  }
  async accept({side, tag}) {
    if (tag.some((byte, i) => byte !== this.tag[i]))
      throw new BadCode("This answer belongs to another invitation. Send your friend the new link, "
        + "or begin again.");
    await this.browser.setRemoteDescription({type: "answer", sdp: sdpOf(side, "active")});
    this.#look(side);
    this.telling = setTimeout(() => this.on("slow"), SLOW);
    this.waiting = setTimeout(() => this.#become("failed"), PATIENCE);
  }
  /* The second player: takes the invitation and makes the answer. */
  async join({side, tag}) {
    this.first = false;
    await this.browser.setRemoteDescription({type: "offer", sdp: sdpOf(side, "actpass")});
    const code = pack("answer", await this.#own(), tag);
    this.#look(side);
    return code;
  }

  /* For the engine, which then speaks with the other side through `port`. */
  get online() {
    const {port, first} = this;
    return {port, first, close: () => this.close()};
  }
  #sayBye() { if (this.sure.readyState === "open") this.sure.send(bye()); }
  close() {
    if (this.state === "closed") return;
    this.#sayBye();
    this.#become("gone");
    this.state = "closed";
    this.#rest();
    removeEventListener("pagehide", this.leave);
    setTimeout(() => this.browser.close(), 500);   // the last word needs a moment
  }
}
