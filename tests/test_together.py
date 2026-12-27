"""Two players of one game over the internet. First two engines in one page, with a way between
them that is slow, uneven and loses messages, as this file wants it. Then two browsers that find
each other as two people would, over WebRTC on this computer. No other server is asked: the
address of the one that tells a browser its own is taken out of the page here."""

from __future__ import annotations

import base64
import contextlib
import functools
import json
import re
import threading
import time
from pathlib import Path

import pytest
from test_player_page import push, text
from test_web import Page, Quiet, Server, tab

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "web" / "play"
RUN = "core.run({held: one | two << PLAYER"
STUN = '"stun:stun.cloudflare.com:3478"'
KEEP = "this.copies.push({frame, state, sum, agreed: false});"
# Whatever a page may ask for, nothing leaves this computer.
ALONE = "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1 , EXCLUDE *.local"


def changed(path: str) -> str | None:
    """Files that are served with a change: no server for addresses, and the engine tells its
    checksums, four times as often, and which buttons there were. If a game
    file is called slow, the second player has a device that needs 26 ms more for each frame."""
    if path == "/web/play/meeting.js":
        changes = {STUN: '""'}
    elif path == "/web/play/engine/together.js":
        changes = {
            KEEP: KEEP + 'this.send({type: "sum", turn, frame, sum, all: this.all});',
            RUN: "this.all |= one | two << PLAYER; this.wait?.(); " + RUN,
            "const EVERY = 120;": "const EVERY = 30;",
            "port.onmessage =": """if (!first && game.about.file.startsWith("slow"))
              this.wait = () => {
                const end = performance.now() + 26;
                while (performance.now() < end);
              };
            port.onmessage =""",
        }
    else:
        return None
    words = (ROOT / path[1:]).read_text("utf-8")
    for old, new in changes.items():
        assert words.count(old) == 1, old
        words = words.replace(old, new)
    return words


class Files(Quiet):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        words = "<!doctype html>" if path == "/empty" else changed(path)
        if words is None:
            return super().do_GET()
        data = words.encode()
        self.send_response(200)
        kind = "text/html" if path == "/empty" else "text/javascript"
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="module")
def site():
    server = Server(("127.0.0.1", 0), functools.partial(Files, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


# ---- two engines and a bad way between them ----------------------------------------

LIBRARY = """
const {open} = await import("/web/play/engine/client.js");
const wire = window.wire = await import("/web/play/engine/wire.js");
const {unpacked} = await import("/web/play/engine/zip.js");
const {games} = await (await fetch("/web/play/games/games.json")).json();
window.sleep = time => new Promise(done => setTimeout(done, time));
window.until = async (test, seconds = 20) => {
  const end = performance.now() + 1000 * seconds;
  while (!await test()) {
    if (performance.now() > end) throw new Error(`never true: ${test}`);
    await sleep(5);
  }
};
window.fileOf = async (id, name = null) => {
  const {file} = games.find(game => game.id === id);
  const bytes = await (await fetch(new URL(file, new URL("/web/play/games/", location)))).blob();
  return unpacked(new File([bytes], name ?? file.split("/").at(-1)));
};
/* Always the same numbers. */
window.dice = seed => () => {
  seed = seed + 0x6D2B79F5 | 0;
  let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
  t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
  return ((t ^ t >>> 14) >>> 0) / 2 ** 32;
};
/* The way from one port to the other: `delay` and up to `jitter` more milliseconds, some lost,
   some twice. What is `sure` arrives, and in order. `change` may put something else in. */
window.Way = class {
  constructor(from, to, {delay = 0, jitter = 0, loss = 0, twice = 0, seed = 1, change} = {}) {
    Object.assign(this, {to, count: 0, bytes: 0, cut: false, queue: []});
    const roll = dice(seed);
    let last = 0;
    from.onmessage = ({data: {sure, data}}) => {
      if (this.cut) return;
      this.count++;
      this.bytes += data.byteLength;
      for (const one of change?.(data, sure) ?? [data]) {
        const wait = delay + jitter * roll();
        if (!sure) {
          if (roll() < loss) continue;
          this.give(wait, sure, one.slice(0));
          if (roll() < twice) this.give(wait + jitter * roll(), sure, one.slice(0));
          continue;
        }
        // Timers alone would not keep the order.
        this.queue.push(one);
        last = Math.max(last, performance.now() + wait);
        setTimeout(() => {
          const next = this.queue.shift();
          if (!this.cut) this.to.postMessage({sure, data: next});
        }, last - performance.now());
      }
    };
  }
  give(wait, sure, data) { setTimeout(() => this.cut || this.to.postMessage({sure, data}), wait); }
};
window.Side = class {
  sums = new Map(); pictures = []; notes = []; status = {}; delays = new Set(); sounds = 0;
  constructor(file, port, first) {
    this.closed = false;
    this.channel = open({file, patch: null}, {port, first, close: () => { this.closed = true; }});
    this.channel.onmessage = message => {
      if (message instanceof ArrayBuffer) {
        if (new Uint8Array(message)[0] === 2) return void this.sounds++;
        this.pictures.push([new DataView(message).getUint32(8, true), performance.now(),
          new Uint32Array(message, 12).reduce((sum, one) => Math.imul(sum ^ one, 16777619), 7)]);
      } else if (message.type === "sum") {
        this.sums.set(`${message.turn} ${message.frame}`, message.sum);
        this.all = message.all;
      }
      else if (message.type === "note") this.notes.push(message.text);
      else {
        this[message.type] = message;
        if (message.type === "status") this.delays.add(message.delay);
      }
    };
  }
  send(type, values) { this.channel.send({type, ...values}); }
  get frame() { return this.pictures.at(-1)?.[0] ?? 0; }
};
/* Two sides, who press at random until `play` is over. */
window.Two = class {
  constructor(file, there = {}, back = there, other = file) {
    const [one, two] = [new MessageChannel(), new MessageChannel()];
    this.a = new Side(file, one.port1, true);
    this.b = new Side(other, two.port1, false);
    this.ways = [new Way(one.port2, two.port2, {...there, seed: 3}),
      new Way(two.port2, one.port2, {...back, seed: 4})];
  }
  async started() {
    await until(() => this.a.error || this.b.error || this.a.ready && this.b.ready, 40);
    if (this.a.error || this.b.error) throw new Error((this.a.error ?? this.b.error).text);
    return this;
  }
  press(seed) {
    const names = ["a", "b", "x", "y", "up", "down", "left", "right", "start", "l", "r"];
    const hands = [this.a, this.b].map((side, n) => {
      const roll = dice(seed + n);
      return setInterval(() => side.send("keys", {held: names.filter(name =>
        roll() < (name === "start" ? 0.05 : 0.25))}), 90 + 20 * n);
    });
    return () => hands.forEach(clearInterval);
  }
  /* Until both have come so far. Returns how it went. */
  async play(frames, seconds = 45) {
    const rest = this.press(11), {a, b} = this, begun = performance.now(), from = a.frame;
    await until(() => a.error || b.error || Math.min(a.frame, b.frame) >= from + frames, seconds);
    rest();
    const took = (performance.now() - begun) / 1000;
    return {...this.compare(), took, speed: (a.frame - from) / took / a.ready.fps,
      errors: [a.error?.text, b.error?.text], notes: [...a.notes, ...b.notes],
      delays: [a.status.delay, b.status.delay]};
  }
  compare() {
    const {a, b} = this, both = [...a.sums.keys()].filter(key => b.sums.has(key));
    const seen = new Map(a.pictures.map(([frame, , sum]) => [frame, sum]));
    const alike = b.pictures.filter(([frame]) => seen.has(frame));
    const gaps = side => {
      const times = side.pictures.map(([, at]) => at).slice(120);
      const all = times.slice(1).map((at, i) => at - times[i]).sort((x, y) => x - y);
      return [0.5, 0.95, 0.99, 1].map(part => Math.round(all[Math.min(all.length - 1,
        Math.floor(part * all.length))]));
    };
    return {sums: both.length, looks: new Set(seen.values()).size,
      different: both.filter(key => a.sums.get(key) !== b.sums.get(key)).length,
      pictures: alike.length, unlike: alike.filter(([frame, , sum]) => seen.get(frame) !== sum).length,
      gaps: [gaps(a), gaps(b)], bytes: this.ways.map(({bytes}) => bytes)};
  }
  async close() { await Promise.all([this.a.channel.close(), this.b.channel.close()]); }
};
return true;
"""


@pytest.fixture(scope="module")
def chrome(site, tmp_path_factory):
    with tab(tmp_path_factory.mktemp("chrome"), ALONE) as page:
        page("Page.navigate", url=f"{site}/empty")
        page.wait("location.pathname === '/empty' && document.readyState === 'complete'")
        page.js(LIBRARY)
        yield page
        assert page.problems == []


# How far away somebody may be, in milliseconds for one way.
NEAR = {"delay": 2, "jitter": 3}
FAR = {"delay": 45, "jitter": 25, "loss": 0.03, "twice": 0.02}
BAD = {"delay": 90, "jitter": 70, "loss": 0.08, "twice": 0.05}


def session(page: Page, game: str, way: dict, frames: int, more: str = "") -> dict:
    return page.js(f"""
      const file = await fileOf("{game}");
      const two = await new Two(file, {json.dumps(way)}).started();
      const result = await two.play({frames});
      {more}
      await two.close();
      return {{...result, closed: two.a.closed && two.b.closed}};
    """)


def alike(result: dict, frames: int) -> None:
    assert result["errors"] == [None, None] and result["notes"] == []
    assert result["different"] == result["unlike"] == 0
    assert result["sums"] >= frames // 30 - 1 and result["pictures"] > 0.9 * frames
    assert result["looks"] > 20  # so this is no comparison of black with black
    assert result["closed"]


@pytest.mark.parametrize(
    "game",
    # NES, Super Nintendo, Mega Drive, Master System, WASM-4 and a game for the PC; and one
    # for the Game Boy Advance, although no second player can do anything in it.
    ["super-tilt-bro", "world-dance-tour", "firebrawl", "knuckle-meridian"]
    + ["kittygame", "jump-n-bump", "blind-jump"],
)
def test_both_machines_stay_the_same(chrome, game):
    result = session(chrome, game, FAR, 1000)
    alike(result, 1000)
    assert result["speed"] > 0.93
    # Buttons, and hardly more: hardly 2 KB a second.
    assert max(result["bytes"]) < 60_000


def test_the_delay_is_as_long_as_the_way_and_not_longer(chrome):
    near = session(chrome, "kittygame", NEAR, 900)
    bad = session(chrome, "kittygame", BAD, 900)
    alike(near, 900)
    alike(bad, 900)
    assert max(near["delays"]) <= 70 < 130 <= min(bad["delays"]) <= 251
    assert near["speed"] > 0.97 and bad["speed"] > 0.8


def test_a_slow_device_slows_both_and_nothing_else(chrome):
    result = chrome.js(f"""
      const two = new Two(await fileOf("firebrawl"), {json.dumps(NEAR)}, undefined,
        await fileOf("firebrawl", "slow.md"));
      await two.started();
      const result = await two.play(700);
      await two.close();
      return {{...result, closed: two.a.closed && two.b.closed}};
    """)
    alike(result, 700)
    assert 0.35 < result["speed"] < 0.75
    # The way is as short as ever, so nobody waits longer for their own buttons.
    assert max(result["delays"]) <= 90


def test_a_pause_of_one_stops_both(chrome):
    result = chrome.js(f"""
      const two = await new Two(await fileOf("kittygame"), {json.dumps(FAR)}).started();
      const {{a, b}} = two, found = [];
      await two.play(200);
      for (const [who, other] of [[a, b], [b, a]]) {{
        who.send("pause", {{on: true}});
        await until(() => who.status.paused && other.status.waiting === "paused");
        await sleep(400);
        const at = [a.frame, b.frame];
        await sleep(1500);
        found.push(a.frame - at[0] + b.frame - at[1], Math.abs(a.frame - b.frame) < 20,
          other.status.paused);
        who.send("pause", {{on: false}});
        await until(() => !other.status.waiting);
        await two.play(200);
      }}
      const result = {{...two.compare(), found}};
      await two.close();
      return result;
    """)
    assert result["found"] == [0, True, False] * 2
    assert result["different"] == result["unlike"] == 0 < result["sums"]


def test_both_go_back_and_start_again(chrome):
    """Either may ask for it. What comes after is another way through time for both."""
    result = chrome.js(f"""
      const two = await new Two(await fileOf("mice-and-frogs"), {json.dumps(FAR)}).started();
      const {{a, b}} = two, found = [], turns = side => new Set([...side.sums.keys()]
        .map(key => key.split(" ")[0])).size;
      await two.play(500);
      for (const [who, what] of [[a, "together"], [b, "together"], [b, "restart"]]) {{
        const from = a.frame, count = [a.notes.length, b.notes.length];
        who.send(what);
        await until(() => a.notes.length > count[0] && b.notes.length > count[1]);
        await until(() => a.frame < from && b.frame < from);
        found.push([from - a.frame, a.notes.at(-1) === b.notes.at(-1), a.notes.at(-1)]);
        await two.play(400);
      }}
      const {{different, sums}} = two.compare();
      const result = {{found, different, sums, turns: [turns(a), turns(b)], error: a.error}};
      await two.close();
      return result;
    """)
    assert result["different"] == 0 < result["sums"] and result["turns"] == [4, 4]
    first, second, again = result["found"]
    for frames, same, words in (first, second):
        assert 170 < frames < 330 and same
        assert re.fullmatch(r"Both of you are [3-6] seconds back\.", words)
    assert again[1:] == [True, "The game starts again for both of you."]


def test_machines_that_differ_get_in_step_again(chrome):
    """One wrong checksum takes both back to where they were the same. If they differ again and
    again, that is said."""
    result = chrome.js(f"""
      let lies = 1;
      const change = (data, sure) => {{
        const message = wire.read(data, sure);
        if (message?.type !== "check" || message.frame < 90 || lies < 1) return [data];
        lies--;
        return [wire.check({{...message, sum: message.sum ^ 1}})];
      }};
      const file = await fileOf("miss-input");
      const two = await new Two(file, {json.dumps(FAR)}, {{...{json.dumps(FAR)}, change}})
        .started();
      const once = await two.play(600);
      lies = Infinity;
      await until(() => two.a.error && two.b.error, 40);
      const texts = [two.a.error.text, two.b.error.text];
      await two.close();
      return {{once, texts, closed: two.a.closed && two.b.closed}};
    """)
    once = result["once"]
    assert once["errors"] == [None, None] and once["different"] == 0
    assert len(once["notes"]) == 2 and "no longer the same" in once["notes"][0]
    assert "not run in the same way" in result["texts"][0]
    assert result["closed"]


def test_a_silent_or_lost_friend_is_told(chrome):
    result = chrome.js(f"""
      const start = async () =>
        await new Two(await fileOf("kittygame"), {json.dumps(NEAR)}).started();
      const said = [];
      let two = await start();
      await two.play(60);
      await two.b.channel.close();
      await until(() => two.a.error);
      said.push(two.a.error.text);
      two = await start();
      await two.play(60);
      for (const way of two.ways) way.cut = true;
      await until(() => two.a.status.waiting === "weak" && two.b.status.waiting === "weak");
      for (const way of two.ways) way.to.postMessage("gone");
      await until(() => two.a.error && two.b.error);
      said.push(two.a.error.text, two.b.error.text);
      return said;
    """)
    assert result == ["Your friend has left the game."] + [
        "The connection to your friend was lost."
    ] * 2


def test_only_the_same_game_is_played_together(chrome):
    result = chrome.js("""
      const said = [];
      for (const [one, other] of [["kittygame", "w4f"], ["kittygame", "coco"]]) {
        const two = new Two(await fileOf(one), {}, {}, await fileOf(other));
        await until(() => two.a.error && two.b.error);
        said.push(two.a.error.text, two.a.ready ?? null, two.b.ready ?? null);
      }
      return said;
    """)
    assert result[0].startswith("The two of you have different files of this game.")
    assert "not of the same version" in result[3]  # it is another emulator, too
    assert result[1:3] == result[4:] == [None, None]


def test_the_friend_can_only_press_the_second_controller(chrome):
    result = chrome.js(f"""
      const two = await new Two(await fileOf("kittygame"), {json.dumps(NEAR)}).started();
      const {{a, b}} = two;
      const all = ["a", "b", "x", "y", "l", "r", "start", "select", "up", "down", "left",
        "right", "l2", "r2"];
      // Also with names and numbers that there are not.
      b.send("keys", {{held: [...all, "rewind", 14, 1 << 20]}});
      const from = a.sums.size;
      await until(() => a.sums.size > from + 4);
      const pressed = a.all;
      await two.close();
      return pressed;
    """)
    assert result == 0x3FFF << 14


def test_nonsense_from_the_other_side_harms_nobody(chrome):
    """Every message with changed bytes, cut off, too long, twice or from the wrong player. A few
    are ignored, and many end the game."""
    result = chrome.js(f"""
      const roll = dice(99), result = {{}};
      const bend = data => {{
        const bytes = new Uint8Array(data.slice(0)), way = Math.floor(roll() * 4);
        if (way === 0) return bytes.slice(0, Math.floor(roll() * bytes.length)).buffer;
        if (way === 1) return new Uint8Array([...bytes, 1, 2, 3]).buffer;
        for (let n = 0; n < 4; n++)
          bytes[Math.floor(roll() * bytes.length)] = Math.floor(roll() * 256);
        return bytes.buffer;
      }};
      const max = 2 ** 30 - 1, turn = 0;
      const evil = [new ArrayBuffer(0), new ArrayBuffer(5000), wire.start(1.8e9),
        wire.back({{turn: 1, frame: 0, why: 1}}), wire.back({{turn: 9, frame: 120, why: 3}}),
        wire.hello({{game: new Uint8Array(32), core: new Uint8Array(32)}}),
        wire.check({{turn, frame: max, sum: 1}}), wire.check({{turn, frame: 7, sum: 1}})];
      const quick = [wire.press({{turn, first: max - 9, need: 0, now: 0, lead: 0, room: 0,
        held: [1, 2, 3]}}), wire.press({{turn, first: 0, need: max, now: max, lead: 127, room: -127,
        held: Array(64).fill(0x3FFF)}})];
      const file = await fileOf("kittygame");
      let two = null, left = 0, sent = 0;
      const change = (data, sure) => {{
        if (!two?.a.ready || left < 1 || roll() > 0.1) return [data];
        left--;
        sent++;
        const more = sure ? evil[sent % evil.length] : quick[sent % 2];
        return [sent % 3 ? bend(data) : more, data];
      }};
      two = new Two(file, {json.dumps(NEAR)}, {{...{json.dumps(NEAR)}, change}});
      await two.started();
      left = 15;
      const few = await two.play(500);
      result.few = [sent, few.errors, few.different, few.sums > 10, few.unlike];
      left = Infinity;
      await until(() => two.a.error && two.b.error);
      result.many = two.a.error.text;
      result.closed = two.a.closed;

      // The first player may do no harm to the second one either.
      result.other = [];
      for (const bad of [wire.back({{turn: 1, frame: 90 * 30, why: 1}}),
          wire.back({{turn: 7, frame: 0, why: 1}})]) {{
        let once = 1;
        const change = (data, sure) => sure || !two.b.ready || two.b.frame < 60 || !once-- ? [data]
          : (two.ways[0].give(5, true, bad), [data]);
        two = new Two(file, {{...{json.dumps(NEAR)}, change}}, {json.dumps(NEAR)});
        await two.started();
        await until(() => two.b.error);
        result.other.push(two.b.error.text);
        await two.close();
      }}
      return result;
    """)
    assert result["few"] == [15, [None, None], 0, True, 0]
    assert "does not belong to this game" in result["many"] and result["closed"]
    assert len(set(result["other"])) == 1
    assert "does not belong to this game" in result["other"][0]


def test_every_message_is_checked(chrome):
    result = chrome.js("""
      const roll = dice(5), whole = n => Math.floor(roll() * n), known = new Set();
      const game = new Uint8Array(32).fill(1), core = new Uint8Array(32).fill(2);
      const real = [wire.hello({game, core}), wire.start(1.8e9), wire.bye(), wire.pause(true),
        wire.press({turn: 3, first: 7, need: 9, now: 8, lead: -1.5, room: 2, held: [1, 0x3FFF]}),
        wire.check({turn: 1, frame: 120, sum: 2 ** 32 - 1}), wire.ask(2),
        wire.back({turn: 255, frame: 240, why: 3})];
      const back = real.map((data, i) => wire.read(data, i !== 4));
      const swapped = real.map((data, i) => wire.read(data, i === 4));
      let wrong = 0, read = 0;
      for (let n = 0; n < 60000; n++) {
        const data = n % 2 ? new Uint8Array(real[whole(real.length)].slice(0))
          : Uint8Array.from({length: whole(160)}, () => whole(256));
        for (let i = 0; i < 3 && data.length; i++) data[whole(data.length)] = whole(256);
        const message = wire.read(data.buffer, whole(2) === 1);
        if (!message) continue;
        read++;
        known.add(message.type);
        const {frame = 0, first = 0, need = 0, now = 0, held = [], why = 1, clock = 1.8e9} = message;
        if (Math.max(frame, first, need, now) >= 2 ** 30 || held.length > 64 || !(why > 0 && why < 4)
          || held.some(bits => bits > 0x3FFF) || clock < 1.5e9) wrong++;
      }
      const odd = ["text", null, undefined, 7, {}, new Uint8Array(4), new Blob(["x"])]
        .map(one => wire.read(one, true));
      return {back: back.map(({type}) => type), press: back[4], check: back[5],
        swapped, wrong, read, known: known.size, odd};
    """)
    assert result["back"] == "hello start bye pause press check ask back".split()
    press = {"turn": 3, "first": 7, "need": 9, "now": 8, "lead": -1.5, "room": 2}
    assert result["press"] == {"type": "press", **press, "held": [1, 0x3FFF]}
    assert result["check"]["sum"] == 2**32 - 1
    assert result["swapped"] == [None] * 8 and result["odd"] == [None] * 7
    assert result["wrong"] == 0 and result["read"] > 500 and result["known"] == 8


# ---- the two texts -------------------------------------------------------------------


def crc(data: bytes) -> bytes:
    total = 0xFFFF
    for byte in data:
        total ^= byte << 8
        for _ in range(8):
            total = (total << 1 ^ 0x1021 if total & 0x8000 else total << 1) & 0xFFFF
    return total.to_bytes(2, "big")


def code(
    name: bytes = b"abcd",
    password: bytes = b"p" * 24,
    places: bytes = b"\x01" + bytes([0, 127, 0, 0, 1, 200, 0]),
    about: bytes = b"\x00\x09kittygame",
    head: bytes = b"\x01\x01",
) -> str:
    """An invitation as somebody could make it who means no good. Its checksum is right."""
    data = head + b"tag!" + bytes(32) + bytes([len(name)]) + name
    data += bytes([len(password)]) + password + places + about
    return base64.urlsafe_b64encode(data + crc(data)).decode().rstrip("=")


def test_an_invitation_is_read_or_refused(chrome):
    own = b"\x01" + bytes(range(32)) + b"\x12My <b>Game</b>\x00\x07 2"
    good = [code(), f"Play with me:\n https://x.org/#join/{code()} !", code(about=own)]
    broken = code()[:70] + "\n " + code()[70:]
    bad = ["", "hello", code()[:-5], code()[:40] + "A" + code()[41:], code(name=b"a\r\nb")]
    bad += [code(name=b"abc"), code(password=b"short"), code(password=b"p" * 20 + b"\r\na=x")]
    bad += [code(places=b"\x01" + bytes([0x20, 1, 2, 3, 4, 0, 9]))]
    bad += [code(places=b"\x01" + bytes([0x03, 1, 2, 3, 4, 0, 9]))]
    bad += [code(places=b"\x01" + bytes([0, 1, 2, 3, 4, 0, 0]))]
    bad += [code(places=b"\x40" + bytes([0, 1, 2, 3, 4, 0, 9]) * 64)]
    bad += [code(about=b"\x00\x05../..", places=b"\x00"), code(about=b"\x00\x02<b")]
    bad += [code(about=b"\x00\xffkittygame"), code(about=b"\x00\x09kittygameXX")]
    bad += [code(head=b"\x01\x02"), code(head=b"\x01\x07"), code(head=b"\x02\x01")]
    result = chrome.js(f"""
      const {{readCode, BadCode, Meeting}} = await import("/web/play/meeting.js");
      const good = {json.dumps([*good, broken])}.map(text => readCode(text, "join"));
      const bad = {json.dumps(bad)}.map(text => {{
        try {{ return readCode(text, "join"); }}
        catch (error) {{ return error instanceof BadCode ? error.message : `!!! ${{error}}`; }}
      }});
      // One changed letter is always noticed, whatever it is.
      const roll = dice(8), all = "{code()}";
      let noticed = 0;
      for (let n = 0; n < 3000; n++) {{
        const at = Math.floor(roll() * all.length), other = String.fromCharCode(33 + roll() * 90);
        if (other === all[at]) {{ noticed++; continue; }}
        try {{
          const found = readCode(all.slice(0, at) + other + all.slice(at + 1), "join");
          // The last letter has bits that belong to nothing.
          noticed += JSON.stringify(found) === JSON.stringify(good[0]) ? 1 : 0;
        }} catch (error) {{ noticed += error instanceof BadCode; }}
      }}
      return {{good: good.map(({{about}}) => about), bad, noticed}};
    """)
    kitty = {"free": "kittygame"}
    sums = {"sum": bytes(range(32)).hex(), "title": "My <b>Game</b> 2"}
    assert result["good"] == [kitty, kitty, sums, kitty]
    for text_, said in zip(bad, result["bad"], strict=True):
        assert isinstance(said, str) and not said.startswith("!!!"), text_
    assert "not of the same version" in result["bad"][-1]
    assert "answer, and not an invitation" in result["bad"][-3]
    assert result["noticed"] == 3000


def test_the_codes_hold_every_kind_of_address(chrome):
    """What the browser says about itself comes out at the other side."""
    result = chrome.js("""
      const {Meeting, readCode} = await import("/web/play/meeting.js");
      const lines = ["udp 9 10.1.2.3 40000 typ host", "udp 9 2001:db8::7:1 40001 typ host",
        "udp 9 203.0.113.9 40002 typ srflx raddr 0.0.0.0 rport 0", "tcp 9 10.1.2.3 9 typ host",
        "udp 9 0f8fad5b-d9cb-469f-a165-70867728950e.local 40003 typ host",
        "udp 9 ::ffff:1 40004 typ host", "udp 9 bad.example 40005 typ host"];
      const real = RTCPeerConnection.prototype;
      const own = Object.getOwnPropertyDescriptor(real, "localDescription");
      let code;
      try {
        Object.defineProperty(real, "localDescription", {configurable: true, get() {
          const {type, sdp} = own.get.call(this);
          return {type, sdp: sdp.replace(/^a=candidate.*\\r\\n/gm, "")
            + lines.map((line, i) => `a=candidate:${i} 1 ${line}\\r\\n`).join("")};
        }});
        const meeting = new Meeting(() => {});
        code = await meeting.invite({free: "coco"});
        meeting.close();
      } finally { Object.defineProperty(real, "localDescription", own); }
      const joined = new Meeting(() => {}), given = [];
      joined.browser.addIceCandidate = async one => { given.push(one.candidate); };
      await joined.join(readCode(code, "join"));
      joined.close();
      return given.map(one => one.replace(/ \\d+ (?=\\S+ \\d+ typ)/, " "));
    """)
    v6 = "2001:0db8:0000:0000:0000:0000:0007:0001"
    assert result == [
        "candidate:1 1 udp 203.0.113.9 40002 typ srflx raddr 0.0.0.0 rport 0",
        "candidate:2 1 udp 10.1.2.3 40000 typ host",
        f"candidate:3 1 udp {v6} 40001 typ host",
        "candidate:4 1 udp 0f8fad5b-d9cb-469f-a165-70867728950e.local 40003 typ host",
        "candidate:5 1 udp 0000:0000:0000:0000:0000:0000:ffff:0001 40004 typ host",
    ]


# ---- two browsers, as two people use them --------------------------------------------

HOOKS = """
window.sums = new Map(); window.refused = []; window.asked = [];
addEventListener("securitypolicyviolation", event =>
  refused.push(event.violatedDirective + " " + event.blockedURI));
{
  const Real = Worker;
  window.Worker = class extends Real {
    constructor(...all) {
      super(...all);
      this.addEventListener("message", ({data}) => {
        if (data?.type === "sum") sums.set(`${data.turn} ${data.frame}`, data.sum);
      });
    }
  };
  const Peer = RTCPeerConnection;
  window.RTCPeerConnection = class extends Peer {
    constructor(how) { super(how); asked.push(how.iceServers.length); }
  };
  /* The way to the other browser takes as long as over the internet. */
  const {send} = RTCDataChannel.prototype;
  const queue = [];
  let last = 0;
  RTCDataChannel.prototype.send = function (data) {
    const go = () => this.readyState === "open" && send.call(this, data);
    const wait = 30 + 25 * Math.random();
    if (this.label === "quick") return void (Math.random() > 0.03 && setTimeout(go, wait));
    if (document.visibilityState === "hidden") return go();
    queue.push(go);
    last = Math.max(last, performance.now() + wait);
    setTimeout(() => queue.shift()(), last - performance.now());
  };
}
"""


@pytest.fixture(scope="module")
def browsers(site, tmp_path_factory):
    with (
        tab(tmp_path_factory.mktemp("one"), ALONE) as one,
        tab(tmp_path_factory.mktemp("two"), ALONE) as two,
    ):
        for page in (one, two):
            page("Page.addScriptToEvaluateOnNewDocument", source=HOOKS)
        yield one, two


SIZES = {"wide": (1280, 800), "tall": (390, 844), "flat": (844, 390)}


@pytest.fixture
def pair(browsers, site):
    """Two people who have never been here."""
    for page in browsers:
        page("Page.navigate", url="about:blank")
        page("Storage.clearDataForOrigin", origin=site, storageTypes="all")
        size(page, "wide")
    yield *browsers, f"{site}/web/play/"
    for page in browsers:
        assert page.js("window.refused ?? []") == []
        assert page.problems == []


def size(page: Page, name: str) -> None:
    width, height = SIZES[name]
    phone = name != "wide"
    page(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=2 if phone else 1,
        mobile=phone,
    )
    page("Emulation.setTouchEmulationEnabled", enabled=phone)


def shown(page: Page, selector: str) -> bool:
    return page.js(f"!!document.querySelector('{selector}')?.checkVisibility()")


def see(page: Page, selector: str, seconds: float = 30) -> None:
    page.wait(f"document.querySelector('{selector}')?.checkVisibility()", seconds)


def invite(page: Page, url: str, game: str) -> str:
    """The first player's way to the link."""
    page("Page.navigate", url=f"{url}#play/{game}")
    page.wait("document.querySelector('#play').dataset.system")
    if not page.js("document.querySelector('#seconds').open"):
        push(page, "#second")
    push(page, "#with-far")
    push(page, "#seconds [value=play]")
    see(page, "#far-ask")
    assert page.js("asked") == []  # nothing is asked before somebody agrees
    push(page, "#far-go")
    see(page, "#far-send")
    return page.js("document.querySelector('#far-code').value")


def join(page: Page, link: str) -> str:
    page("Page.navigate", url=link)
    see(page, "#far-ask")
    assert "#" not in page.js("location.href") and page.js("asked") == []
    push(page, "#far-go")
    see(page, "#far-send")
    return page.js("document.querySelector('#far-code').value")


def paste(page: Page, answer: str) -> None:
    page.js("document.querySelector('#far-answer').focus()")
    page("Input.insertText", text=answer)


def together(*pages: Page) -> None:
    for page in pages:
        see(page, "#far-line")
        page.wait("document.querySelector('#message').hidden")


def meet(one: Page, two: Page, url: str, game: str) -> None:
    link = invite(one, url, game)
    paste(one, f"Here it is: {join(two, link)}\n")
    together(one, two)


def same(one: Page, two: Page, count: int, seconds: float = 60) -> None:
    """Until both have told so many checksums more, which are all alike."""
    first = one.js("[...sums.keys()]")
    end = time.monotonic() + seconds
    while True:
        here, there = (dict(page.js("[...sums]")) for page in (one, two))
        both = [key for key in here if key in there]
        assert [key for key in both if here[key] != there[key]] == []
        if len([key for key in both if key not in first]) >= count:
            return
        assert time.monotonic() < end, (len(both), text(one, "#paused"))
        time.sleep(0.2)


@pytest.mark.parametrize("game", ["super-tilt-bro", "firebrawl", "kittygame"])
def test_two_people_meet_and_play(pair, game):
    one, two, url = pair
    meet(one, two, url, game)
    assert "You are player 1." in text(one, "#far-line")
    assert "You are player 2." in text(two, "#far-line")
    for _ in range(6):
        one.tap("Enter", 0.1)
        two.tap("KeyX", 0.1)
        one.tap("KeyZ", 0.1)
        two.tap("ArrowRight", 0.3)
    same(one, two, 20)
    assert one.js("asked") == two.js("asked") == [0]


def test_the_two_of_them_pause_go_back_and_leave(pair):
    one, two, url = pair
    meet(one, two, url, "coco")
    same(one, two, 12)
    # Alone nobody can rewind, change the speed or keep a moment.
    for page in (one, two):
        for part in ("#rewind", "#tape", ".speeds", "#keep", "#second", "#ai"):
            assert not shown(page, part), part
        assert not shown(page, "#show-moments")
    two.tap("KeyR", 0.2)
    assert "only both of you can go back" in text(two, "#note")

    push(two, "#pause")
    one.wait("/friend has paused/.test(document.querySelector('#paused').textContent)")
    assert shown(one, "#paused") and text(two, "#paused") == "Paused"
    push(two, "#pause")
    one.wait("document.querySelector('#paused').hidden")
    push(one, "#show-settings")  # a dialog is a pause, too
    two.wait("!document.querySelector('#paused').hidden")
    push(one, "#settings-done")
    two.wait("document.querySelector('#paused').hidden")

    same(one, two, 8)
    push(two, "#both-back")
    for page in (one, two):
        page.wait("/seconds back/.test(document.querySelector('#note').textContent)")
    same(one, two, 8)
    push(one, "#restart")
    assert "for both of you" in text(one, "#restarting")
    push(one, "#restarting [value=restart]")
    two.wait("/starts again for both/.test(document.querySelector('#note').textContent)")
    same(one, two, 8)

    push(one, "#leave")
    see(two, "#message")
    assert "Your friend has left the game." in text(two, "#message")
    see(one, "#front")
    push(two, "#again")  # alone, as if nothing had been
    two.wait("!document.querySelector('#play').classList.contains('far')")
    see(two, "#rewind")


def test_a_place_of_before_is_not_touched(pair):
    """The game of both begins anew, and leaves nothing behind."""
    one, two, url = pair
    one("Page.navigate", url=f"{url}#play/rhde")
    see(one, "#rewind")
    push(one, "#keep")
    time.sleep(1)
    look = """
      const {read, readAll} = await import("/web/play/engine/store.js");
      const [game] = await readAll("games");
      return [game.id, (await read("places", game.id)).frame,
        (await readAll("moments")).length, (await readAll("saves")).length];
    """
    link = invite(one, url, "rhde")
    one.wait("document.querySelector('#paused') !== null")
    answer = join(two, link)
    time.sleep(3)
    before = one.js(look)
    paste(one, answer)
    together(one, two)
    same(one, two, 10)
    after = one.js(look)
    assert after[0] == before[0] and after[2:] == before[2:]
    assert before[1] <= after[1] <= before[1] + 120
    assert two.js("(await import('/web/play/engine/store.js')).readAll('games')") == []


def test_an_answer_can_be_opened_as_a_link(pair):
    one, two, url = pair
    link = invite(one, url, "w4f")
    answer = join(two, link)
    assert "/#answer/" in answer
    # The other tab of the first browser hands it over, and says so.
    opened = one.js(f"!!(window.other = window.open({json.dumps(answer)}))")
    assert opened
    together(one, two)
    one.wait("/has arrived/.test(other.document.querySelector('#far-end').textContent)")
    one.js("other.close()")
    # In a browser where nobody waits for it, it can at least be copied.
    two("Page.navigate", url="about:blank")
    two("Page.navigate", url=answer)
    see(two, "#far-send")
    assert "No other tab of this browser waits" in text(two, "#far-send")
    assert two.js("document.querySelector('#far-code').value") == answer


def test_wrong_texts_are_explained(pair):
    one, two, url = pair
    link = invite(one, url, "kittygame")

    def tried(words: str) -> str:
        one.js("document.querySelector('#far-says').textContent = ''")
        one.js("document.querySelector('#far-answer').value = ''")
        paste(one, words)
        one.wait("document.querySelector('#far-says').textContent")
        return text(one, "#far-says")

    assert "not a whole answer" in tried("ok, let's play")
    assert "This is the invitation itself" in tried(link)
    answer = join(two, link)
    assert "not a whole answer" in tried(answer[:-9])
    # A new invitation, and the answer to the old one.
    push(one, "#far-send [data-far=close]")
    one.wait("!document.querySelector('#far').open")
    invite(one, url, "kittygame")
    assert "another invitation" in tried(answer)
    for bad, words in (
        (url + "#join/abc", "not whole"),
        (link[:-6], "not whole"),
        (answer.replace("#answer", "#join"), "answer, and not an invitation"),
        (f"{url}#join/{code(about=bytes([0, 7]) + b'no-game')}", "does not know the game"),
    ):
        two("Page.navigate", url="about:blank")
        two("Page.navigate", url=bad)
        see(two, "#far-end")
        assert words in text(two, "#far-end")
    # A name with marks in it is only a name.
    evil = b"\x01" + bytes(32) + b"\x1c<img src=x onerror=alert(1)>"
    two("Page.navigate", url="about:blank")
    two("Page.navigate", url=f"{url}#join/{code(about=evil)}")
    see(two, "#far-ask")
    assert "<img src=x onerror=alert(1)>" in text(two, "#far-game")
    assert two.js("document.querySelectorAll('#far img').length") == 0


def give(page: Page, field: str, *paths: Path) -> None:
    root = page("DOM.getDocument")["root"]["nodeId"]
    node = page("DOM.querySelector", nodeId=root, selector=field)["nodeId"]
    page("DOM.setFileInputFiles", nodeId=node, files=[str(path) for path in paths])


def test_a_file_of_their_own_must_be_the_same(pair, tmp_path):
    """It is never sent. The second one chooses the same file, or is told that it is another."""
    one, two, url = pair
    data = (PLAY / "games" / "kittygame" / "game.wasm").read_bytes()
    # A part that no program looks at makes another game of it.
    mine, other = tmp_path / "My Cats.wasm", tmp_path / "Other.wasm"
    mine.write_bytes(data + b"\x00\x03\x02ab")
    other.write_bytes(data + b"\x00\x03\x02ac")
    one("Page.navigate", url=url)
    one.wait("document.querySelector('#front-says')?.textContent === ''")
    for page in (one, two):
        page("Page.setInterceptFileChooserDialog", enabled=True)
    push(one, "#open")
    give(one, "#game-file", mine)
    one.wait("!document.querySelector('#opening-play').disabled")
    push(one, "#opening-play")
    see(one, "#second")
    push(one, "#second")
    push(one, "#with-far")
    push(one, "#seconds [value=play]")
    see(one, "#far-ask")
    assert "needs the same file" in text(one, "#far-ask")
    push(one, "#far-go")
    see(one, "#far-send")
    two("Page.navigate", url=one.js("document.querySelector('#far-code').value"))
    see(two, "#far-ask")
    assert "My Cats" in text(two, "#far-game") and "no free game" in text(two, "#far-ask")
    push(two, "#far-go")
    give(two, "#far-file", other)
    see(two, "#far-ask-says")
    assert "not the same file" in text(two, "#far-ask-says") and two.js("asked") == []
    push(two, "#far-go")
    give(two, "#far-file", mine)
    see(two, "#far-send")
    paste(one, two.js("document.querySelector('#far-code').value"))
    together(one, two)
    same(one, two, 10)
    for page in (one, two):
        page("Page.setInterceptFileChooserDialog", enabled=False)


def test_a_closed_page_is_told(pair):
    one, two, url = pair
    meet(one, two, url, "thwaite")
    same(one, two, 4)
    two("Page.navigate", url="about:blank")
    see(one, "#message", 60)
    assert "You no longer play together" in text(one, "#message")
    two("Page.navigate", url=url)


def test_it_fits_on_every_screen(pair):
    one, two, url = pair
    link = invite(one, url, "firebrawl")
    fits = """(() => {
      const box = document.querySelector('%s').getBoundingClientRect();
      return box.left >= 0 && box.top >= 0 && box.right <= innerWidth
        && box.bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth;
    })()"""
    for page in (one, two):
        for name in SIZES:
            size(page, name)
            if page is two and not shown(two, "#far-send"):
                join(two, link)
            assert page.js(fits % "#far"), name
    paste(one, two.js("document.querySelector('#far-code').value"))
    together(one, two)
    for name in SIZES:
        size(one, name)
        time.sleep(0.3)
        for part in ("#both-back", "#pause", "#far-line", "#screens", "#leave"):
            assert one.js(fits % part), (name, part)
        # The picture keeps most of the room.
        high = one.js("document.querySelector('#upper').getBoundingClientRect().height")
        assert high > {"wide": 500, "tall": 200, "flat": 200}[name]
