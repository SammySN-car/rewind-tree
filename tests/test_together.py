"""Two players of one game over the internet: two engines in one page, with a way
between them that is slow, uneven and loses messages, as this file wants it. And the
two texts with which two browsers find each other. test_friend_page.py does the same
with two real browsers."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import re
import threading
from pathlib import Path

import pytest
from test_web import Page, Quiet, Server, tab

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "web" / "play"
RUN = "core.run({held: one | two << PLAYER"
STUN = '"stun:stun.cloudflare.com:3478"'
KEEP = "this.copies.push({frame, state, sum, agreed: false});"
# Whatever a page may ask for, nothing leaves this computer.
ALONE = "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1 , EXCLUDE *.local"


def changed(path: str) -> str | None:
    """Files that are served with a change: no server for addresses, and the engine
    tells its checksums, four times as often, and which buttons there were. If a
    game file is called slow, the second player has a device that needs 26 ms more
    for each frame."""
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
    asked: list = []  # the paths, and whether the browser wanted no old copy
    broken = False

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        self.asked.append((path, "no-cache" in self.headers.get("Cache-Control", "")))
        if path == "/break":
            Files.broken = True
        if self.broken:
            return self.send_error(503)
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

LIBRARY = Path(__file__).with_name("together.js")


@pytest.fixture(scope="module")
def chrome(site, tmp_path_factory):
    with tab(tmp_path_factory.mktemp("chrome"), ALONE) as page:
        page("Page.navigate", url=f"{site}/empty")
        page.wait(
            "location.pathname === '/empty' && document.readyState === 'complete'"
        )
        page.js(LIBRARY.read_text("utf-8"))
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
    # NES, Super Nintendo, Mega Drive, Master System, WASM-4 and a game for the PC; and
    # one for the Game Boy Advance, although no second player can do anything in it.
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
      const two = await new Two(await fileOf("mice-and-frogs"),
        {json.dumps(FAR)}).started();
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
      const result = {{found, different, sums, turns: [turns(a), turns(b)],
        error: a.error}};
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
    """One wrong checksum takes both back to where they were the same. If they
    differ again and again, that is said."""
    result = chrome.js(f"""
      let lies = 1;
      const change = (data, sure) => {{
        const message = wire.read(data, sure);
        if (message?.type !== "check" || message.frame < 90 || lies < 1) return [data];
        lies--;
        return [wire.check({{...message, sum: message.sum ^ 1}})];
      }};
      const file = await fileOf("miss-input");
      const two = await new Two(file, {json.dumps(FAR)}, {{...{json.dumps(FAR)},
        change}})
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
      await until(() => two.a.status.waiting === "weak" &&
        two.b.status.waiting === "weak");
      for (const way of two.ways) way.to.postMessage("gone");
      await until(() => two.a.error && two.b.error);
      said.push(two.a.error.text, two.b.error.text);
      return said;
    """)
    assert (
        result
        == ["Your friend has left the game."]
        + ["The connection to your friend was lost."] * 2
    )


def test_buttons_may_come_before_the_first_message(chrome):
    """What is sure to arrive may take a second, and then buttons overtake it."""
    result = chrome.js("""
      const two = new Two(await fileOf("kittygame"), {delay: 60});
      // The second message is the one that begins the game.
      const {to} = two.ways[0], held = [];
      let open = false;
      two.ways[0].to = {postMessage(message) {
        if (!message.sure || open) return to.postMessage(message);
        if (held.push(message) !== 2) return;
        setTimeout(() => {
          open = true;
          for (const one of held) to.postMessage(one);
        }, 1500);
      }};
      await until(() => two.a.error || two.b.error
        || Math.min(two.a.frame, two.b.frame) > 60);
      const {different, sums} = two.compare();
      await two.close();
      return {different, sums, errors: [two.a.error?.text, two.b.error?.text]};
    """)
    assert result["errors"] == [None, None]
    assert result["different"] == 0 and result["sums"] > 0


def test_going_back_all_the_time_ends_the_game(chrome):
    """A new machine costs time. An honest first player orders one a second at most."""
    result = chrome.js(f"""
      const file = await fileOf("kittygame"), near = {json.dumps(NEAR)};
      const two = await new Two(file, near).started(), {{a, b}} = two;
      await two.play(60);
      two.ways[0].cut = true;
      for (let turn = 1; turn <= 100; turn++)
        two.ways[0].to.postMessage({{sure: true,
          data: wire.back({{turn, frame: 0, why: 2}})}});
      await until(() => b.error || b.notes.length >= 100);
      const flood = {{error: b.error?.text, times: b.notes.length}};
      for (const {{to}} of two.ways) to.postMessage("gone");
      // Honest ones may press it as often as they like, on any way.
      const other = await new Two(file, near).started();
      await other.play(400);
      const [way] = other.ways, post = way.to, held = [];
      const press = setInterval(() => {{
        other.a.send("restart");
        other.b.send("together");
      }}, 50);
      await sleep(3000);
      way.to = {{postMessage: message => held.push(message)}};
      await sleep(6000);
      way.to = post;
      for (const one of held) post.postMessage(one);
      await sleep(3000);
      clearInterval(press);
      await sleep(500);
      const after = await other.play(200);
      await other.close();
      return {{flood, after}};
    """)
    assert "does not belong" in result["flood"]["error"]
    assert result["flood"]["times"] <= 6
    assert result["after"]["errors"] == [None, None]
    assert result["after"]["different"] == 0 and len(result["after"]["notes"]) > 6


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


ALIKE = [
    *("core.js", "flash.js", "cart.js", "files.js"),
    *("systems.js", "together.js", "wire.js"),
]


def test_the_version_is_that_of_the_files():
    """Both players need the same ones, so a change of any makes another version."""
    every = b""
    for name in ALIKE:
        words = (PLAY / "engine" / name).read_text("utf-8")
        every += re.sub(r"VERSION = 0x\w+", "", words).encode()
    version = f"0x{hashlib.sha256(every).hexdigest()[:8].upper()}"
    here = re.search(r"VERSION = (0x\w+)", (PLAY / "engine" / "wire.js").read_text())[1]
    assert here == version, f"write VERSION = {version} into web/play/engine/wire.js"


def test_after_an_update_both_get_the_newest_files(chrome):
    """The browser's own copies are good for ten minutes, also for a new page."""
    look = """
      const change = (data, sure) => {
        if (new Uint8Array(data)[0] === 1) new DataView(data).setUint32(1, 7);
        return [data];
      };
      const two = new Two(await fileOf("kittygame"), {delay: 2, change});
      await until(() => two.a.error && two.b.error);
      return [two.a.error.text, two.b.error.text];
    """
    Files.asked.clear()
    for said in chrome.js(look):
        assert "not of the same version" in said and "has got the newest" in said
    anew = {path.split("/")[-1] for path, new in Files.asked if new}
    assert {*ALIKE, "worker.js", "client.js", "wasm4.wasm"} <= anew
    assert "game.wasm" not in anew
    try:  # "/break" is asked for as soon as both have all that they need
        said = chrome.js(
            look.replace(
                "const change =",
                """const wait = new XMLHttpRequest();
          const change =""",
            ).replace(
                "return [data];",
                """if (!wait.status) {
            wait.open("GET", "/break", false);
            wait.send();
          }
          return [data];""",
            )
        )
    finally:
        Files.broken = False
    assert all("in ten minutes" in one for one in said)


def test_the_friend_can_only_press_the_second_controller(chrome):
    result = chrome.js(f"""
      const two = await new Two(await fileOf("kittygame"),
        {json.dumps(NEAR)}).started();
      const {{a, b}} = two;
      const all = ["a", "b", "x", "y", "l", "r", "start", "select", "up", "down",
        "left",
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
    """Every message with changed bytes, cut off, too long, twice or from the wrong
    player. A few are ignored, and many end the game."""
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
        wire.back({{turn: 1, frame: 0, why: 1}}), wire.back({{turn: 9, frame: 120,
          why: 3}}),
        wire.hello({{game: new Uint8Array(32), core: new Uint8Array(32)}}),
        wire.check({{turn, frame: max, sum: 1}}), wire.check({{turn, frame: 7,
          sum: 1}})];
      const quick = [wire.press({{turn, first: max - 9, need: 0, now: 0, lead: 0,
        room: 0,
        held: [1, 2, 3]}}), wire.press({{turn, first: 0, need: max, now: max, lead: 127,
          room: -127,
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
        const change = (data, sure) => sure || !two.b.ready || two.b.frame < 60 ||
          !once-- ? [data]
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
      const real = [wire.hello({game, core}), wire.start(1.8e9), wire.bye(),
        wire.pause(true),
        wire.press({turn: 3, first: 7, need: 9, now: 8, lead: -1.5, room: 2, held: [1,
          0x3FFF]}),
        wire.check({turn: 1, frame: 120, sum: 2 ** 32 - 1}), wire.ask(2),
        wire.back({turn: 255, frame: 240, why: 3})];
      const back = real.map((data, i) => wire.read(data, i !== 4));
      const swapped = real.map((data, i) => wire.read(data, i === 4));
      let wrong = 0, read = 0;
      for (let n = 0; n < 60000; n++) {
        const data = n % 2 ? new Uint8Array(real[whole(real.length)].slice(0))
          : Uint8Array.from({length: whole(160)}, () => whole(256));
        for (let i = 0; i < 3 &&
          data.length; i++) data[whole(data.length)] = whole(256);
        const message = wire.read(data.buffer, whole(2) === 1);
        if (!message) continue;
        read++;
        known.add(message.type);
        const {frame = 0, first = 0, need = 0, now = 0, held = [], why = 1,
          clock = 1.8e9} = message;
        if (Math.max(frame, first, need, now) >= 2 ** 30 || held.length > 64 ||
          !(why > 0 && why < 4)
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
    """An invitation of somebody who means no good. Its checksum is right."""
    data = head + b"tag!" + bytes(32) + bytes([len(name)]) + name
    data += bytes([len(password)]) + password + places + about
    return base64.urlsafe_b64encode(data + crc(data)).decode().rstrip("=")


def test_an_invitation_is_read_or_refused(chrome):
    own = b"\x01" + bytes(range(32)) + b"\x12My <b>Game</b>\x00\x07 2"
    good = [code(), f"Play with me:\n https://x.org/#join/{code()} !", code(about=own)]
    broken = code()[:70] + "\n " + code()[70:]
    bad = [
        "",
        "hello",
        code()[:-5],
        code()[:40] + "B" + code()[41:],
        code(name=b"a\r\nb"),
    ]
    bad += [
        code(name=b"abc"),
        code(password=b"short"),
        code(password=b"p" * 20 + b"\r\na=x"),
    ]
    bad += [code(places=b"\x01" + bytes([0x20, 1, 2, 3, 4, 0, 9]))]
    bad += [code(places=b"\x01" + bytes([0x03, 1, 2, 3, 4, 0, 9]))]
    bad += [code(places=b"\x01" + bytes([0, 1, 2, 3, 4, 0, 0]))]
    bad += [code(places=b"\x40" + bytes([0, 1, 2, 3, 4, 0, 9]) * 64)]
    bad += [code(about=b"\x00\x05../..", places=b"\x00"), code(about=b"\x00\x02<b")]
    bad += [code(about=b"\x00\xffkittygame"), code(about=b"\x00\x09kittygameXX")]
    bad += [
        code(head=b"\x01\x02", about=b""),
        code(head=b"\x01\x07"),
        code(head=b"\x02\x01"),
    ]
    result = chrome.js(f"""
      const {{readCode, BadCode, Meeting}} = await import("/web/play/meeting.js");
      const good = {json.dumps([*good, broken])}.map(text => readCode(text, "join"));
      const bad = {json.dumps(bad)}.map(text => {{
        try {{ return readCode(text, "join"); }}
        catch (error) {{
          return error instanceof BadCode ? error.message : `!!! ${{error}}`;
        }}
      }});
      // One changed letter is always noticed, whatever it is.
      const roll = dice(8), all = "{code()}";
      let noticed = 0;
      for (let n = 0; n < 3000; n++) {{
        const at = Math.floor(roll() * all.length),
          other = String.fromCharCode(33 + roll() * 90);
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
      const lines = ["udp 9 10.1.2.3 40000 typ host",
        "udp 9 2001:db8::7:1 40001 typ host",
        "udp 9 203.0.113.9 40002 typ srflx raddr 0.0.0.0 rport 0",
          "tcp 9 10.1.2.3 9 typ host",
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
