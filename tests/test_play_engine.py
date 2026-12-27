"""The engine in `web/play/engine/`, driven in a real Chrome: the emulator, going back
in time, saves, patches and files. The games are the free ones of the page, and a tiny
one that is made here, which counts how often A was pressed."""

from __future__ import annotations

import base64
import functools
import hashlib
import io
import json
import lzma
import re
import runpy
import shutil
import struct
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest
from test_player import big, bps, make_ups, vcdiff, window
from test_web import Page, Quiet, Server, tab

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "web" / "play"
GAMES = json.loads((PLAY / "games" / "games.json").read_text("utf-8"))["games"]
THOROUGH = {"beatbeast", "delve", "the-stacks", "waternet"}

LIBRARY = """
const from = "/web/play/engine/";
window.engine = await import(from + "client.js");
window.parts = {};
for (const name of ["core", "history", "saves", "store"])
  parts[name] = await import(`${from}${name}.js`);
window.store = parts.store;
window.sleep = time => new Promise(done => setTimeout(done, time));
window.until = async (test, seconds = 20) => {
  const end = performance.now() + 1000 * seconds;
  while (!await test()) {
    if (performance.now() > end) throw new Error(`never true: ${test}`);
    await sleep(5);
  }
};
window.alike = (one, two) =>
  one.length === two.length && one.every((value, i) => value === two[i]);
window.savedBy = async id =>
  new Uint8Array(await (await engine.exportSave(id)).arrayBuffer());
window.sum = numbers => numbers.reduce((sum, one) => Math.imul(sum ^ one, 16777619), 7);
window.fileOf = (text, name) =>
  new File([Uint8Array.from(atob(text), letter => letter.charCodeAt(0))], name);

/* A game that runs, with a note of everything it told. */
window.Running = class {
  notes = []; alarms = []; pictures = []; sounds = []; moments = []; status = {};
  seen = new Map();
  constructor(what) {
    this.channel = engine.open(what);
    this.channel.onmessage = message => this.hear(message);
  }
  hear(message) {
    if (message instanceof ArrayBuffer) return this.binary(message);
    const {type} = message;
    if (type === "note") {
      this.notes.push(message.text);
      if (message.stay && message.save) this.alarms.push(message.text);
    }
    else if (type === "moments") this.moments = message.list;
    else this[type] = message;
  }
  binary(data) {
    const view = new DataView(data), at = performance.now();
    if (view.getUint8(0) === 2)
      return this.sounds.push({at, samples: new Int32Array(data, 8),
        rate: view.getUint32(4, true)});
    const picture = {frame: view.getUint32(8, true), back: view.getUint8(1) === 1,
      sum: sum(new Uint32Array(data, 12)), sounds: this.sounds.length};
    this.pictures.push(picture);
    if (!picture.back && !this.seen.has(picture.frame))
      this.seen.set(picture.frame, picture.sum);
  }
  get last() { return this.pictures.at(-1); }
  send(type, values) { this.channel.send({type, ...values}); }
  async started() {
    await until(() => this.ready || this.error);
    if (this.error) throw new Error(this.error.text);
    return this;
  }
  async frames(count) {
    await until(() => this.last);
    const end = this.last.frame + count;
    await until(() => this.last.frame >= end);
  }
  async press(...held) {
    this.send("keys", {held});
    await this.frames(4);
    this.send("keys", {held: []});
    await this.frames(4);
  }
  async pause() {
    this.send("pause", {on: true});
    await until(() => this.status.paused);
    await sleep(50);
  }
  async close() {
    const left = this.channel.close();
    await engine.games();   // waits until everything is saved
    return left;
  }
};
window.start = what => new Running(what).started();
return true;
"""


class Files(Quiet):
    """This repository, and an empty page that belongs to it. Tests put what is to be
    served instead of a file into `swapped`: versions, of which the last one stays."""

    swapped: dict[str, list[bytes]] = {}
    policy = ""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        if self.policy:
            self.send_header("Content-Security-Policy", self.policy)
        super().end_headers()

    def do_GET(self) -> None:
        versions = self.swapped.get(self.path)
        if self.path != "/empty" and not versions:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript" if versions else "text/html")
        self.end_headers()
        body = b"<!doctype html>"
        if versions:
            body = versions.pop(0) if len(versions) > 1 else versions[0]
        self.wfile.write(body)


def source(name: str) -> bytes:
    return (PLAY / "engine" / name).read_bytes()


def swap(name: str, *versions: bytes) -> None:
    Files.swapped[f"/web/play/engine/{name}"] = list(versions)


def visit(page: Page) -> None:
    """Leave the page without closing anything, and come again."""
    page("Page.navigate", url="about:blank")
    page.wait("location.href === 'about:blank'")
    known = len(page.problems)
    for again in (True, True, False):
        page("Page.navigate", url=page.address)
        ready = "document.readyState === 'complete'"
        page.wait(f"location.pathname === '/empty' && {ready}")
        try:
            return page.js(LIBRARY)
        except AssertionError as error:
            # Now and then a busy machine of GitHub loses a connection to itself.
            if not again or "dynamically imported module" not in str(error):
                raise
            del page.problems[known:]
            page("Page.navigate", url="about:blank")
            page.wait("location.href === 'about:blank'")


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    handler = functools.partial(Files, directory=str(ROOT))
    server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tab(tmp_path_factory.mktemp("chrome")) as page:
            page.address = f"http://127.0.0.1:{server.server_port}/empty"
            yield page
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def page(chrome):
    """Somebody who has never been here."""
    chrome("Page.navigate", url="about:blank")
    chrome.wait("location.href === 'about:blank'")
    origin = chrome.address.removesuffix("/empty")
    chrome("Storage.clearDataForOrigin", origin=origin, storageTypes="all")
    visit(chrome)
    yield chrome
    Files.swapped.clear()
    Files.policy = ""
    assert not chrome.problems


def counter(step: int = 1, name: bytes = b"COUNTER") -> bytes:
    """A game that adds `step` to its save whenever A is pressed, and shows the shade of
    its last two bits. The first byte of its save is the count."""
    code = bytes.fromhex(
        "f3 3e0a ea0000 0e00"  # switch the save memory on; C: was A held before?
        "f044 fe90 20fa"  # wait for the end of the picture
        "3e10 e000 f000 f000 2f e601 47"  # B: is A held?
        "b9 2809 4f b7 2805"  # not if that is as before, or if it was let go
        f"fa00a0 c6{step:02x} ea00a0"
        "fa00a0 e047"  # the count is the palette
        "f044 fe90 28fa 18d9"  # wait for the next picture
    )
    # The two jumps over the addition go to where the count is shown.
    show, first, second = code.index(b"\xfa\x00\xa0\xe0"), code.index(b"\x28\x09"), 0
    second = code.index(b"\x28\x05", first)
    code = bytearray(code)
    code[first + 1] = show - first - 2
    code[second + 1] = show - second - 2
    code[-1] = 256 + 8 - len(code)
    rom = bytearray(0x8000)
    rom[0x100:0x104] = b"\x00\xc3\x50\x01"
    rom[0x134 : 0x134 + len(name)] = name
    rom[0x147:0x14A] = b"\x1b\x00\x02"  # with 8 KB that last
    rom[0x14D] = -sum(byte + 1 for byte in rom[0x134:0x14D]) & 255
    rom[0x150 : 0x150 + len(code)] = code
    return bytes(rom)


GAME = counter()


def file(data: bytes, name: str = "counter.gb") -> str:
    return f"fileOf('{base64.b64encode(data).decode()}', {json.dumps(name)})"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- What lies in the folders ---------------------------------------------------------


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="this is not a clone")
def test_git_leaves_out_no_game_of_the_list():
    files = [f"web/play/games/{game['file']}" for game in GAMES]
    asked = ["git", "check-ignore", "--no-index", "--stdin"]
    # As bytes: with text Windows would end each name with a \r, which fits no rule.
    names = "\n".join(files).encode()
    done = subprocess.run(asked, input=names, cwd=ROOT, capture_output=True)
    assert done.returncode in (0, 1), done.stderr
    assert not done.stdout, done.stdout


def test_the_games_and_the_emulator_are_what_the_lists_say():
    assert {game["system"] for game in GAMES} == {
        *("GB", "GBA", "DS", "NES", "MD", "SMS", "NGP"),
        *("SNES", "LYNX", "A26", "SV"),
        *("PSX", "A78", "SG", "GG", "PCE", "VB", "W4", "ARDU", "JNB", "DOOM"),
    }
    for game in GAMES:
        data = (PLAY / "games" / game["file"]).read_bytes()
        assert len(data) == game["bytes"], game["id"]
        if game["file"].endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                whole = [
                    name
                    for name in archive.namelist()
                    if name.endswith((".bin", ".gba", ".wad"))
                ]
                (disc,) = whole
                data = archive.read(disc)
        assert sha(data) == game["sha256"], game["id"]
        assert (PLAY / "games" / game["cover"]).read_bytes()[:4] == b"\x89PNG"
        credit = game["credit"]
        licence = (PLAY / "games" / credit["licence_url"]).read_text("utf-8")
        words = " ".join(licence.split())
        assert credit["author"].split(" (")[0] in words and "unmodified" in words
        for part in credit["source_url"].split("/tree/"):  # and the version, if known
            assert part in words, game["id"]
    folders = {path.name for path in (PLAY / "games").iterdir() if path.is_dir()}
    assert folders == {game["id"] for game in GAMES}
    # Those that a newer file has replaced, or that are gone, are never in the list.
    whole = json.loads((PLAY / "games" / "games.json").read_text("utf-8"))
    past = [
        *whole["removed"],
        *(old for game in GAMES for old in game.get("before", [])),
    ]
    assert all(re.fullmatch(r"[0-9a-f]{64}", one) for one in past)
    assert not {game["sha256"] for game in GAMES} & set(past)

    # `python web/play/games/list.py` writes it.
    names = runpy.run_path(str(PLAY / "games" / "list.py"))
    assert (PLAY / "games" / "README.md").read_text("utf-8") == names["written"]()

    wasm = (PLAY / "cores" / "dingbat.wasm").read_bytes()
    record = (PLAY / "cores" / "README.md").read_text("utf-8")
    assert sha(wasm) in record and f"{len(wasm):,} bytes" in record
    (commit,) = re.findall(r"commit `(\w{40})`", record)
    assert commit in (PLAY / "cores" / "build.py").read_text("utf-8")
    assert commit in (PLAY / "engine" / "LICENCES.txt").read_text("utf-8")

    listed = json.loads((PLAY / "cores/libretro/cores.json").read_text("utf-8"))
    listed = listed.get("cores", listed)
    files = {path.stem for path in (PLAY / "cores").glob("*.wasm")}
    assert files == {"dingbat", *listed}
    said = (PLAY / "engine" / "LICENCES.txt").read_text("utf-8")
    for name, about in listed.items():
        data = (PLAY / "cores" / f"{name}.wasm").read_bytes()
        assert (len(data), sha(data)) == (about["bytes"], about["sha256"]), name
        assert about["commit"] in said and about["licence"] in said, name
        licence = PLAY / "cores/libretro/licences" / f"{name}.txt"
        assert about["commit"] in licence.read_text("utf-8")


# --- The other consoles ---------------------------------------------------------------

LYNX = b"LYNX\0\4\0\0\1".ljust(64, b"\0") + bytes(256 << 10)
A26 = bytes.fromhex(  # it draws lines, and another colour in each picture
    "a90285028500850285028502a9008500e680a5808509a2ff8502cad0fb4c00f0"
).ljust(4092, b"\xea") + bytes.fromhex("00f000f0")


def a78(program: str) -> bytes:
    head = b"\1ATARI7800".ljust(49, b"\0") + (32768).to_bytes(4, "big")
    code = bytes.fromhex(program).ljust(32762, b"\xea")
    start = b"ACTUAL CART DATA STARTS HERE"
    return head.ljust(100, b"\0") + start + code + bytes.fromhex("008000800080")


A78 = a78("78e680a58085204c0180")


def wasm(*sections: tuple[int, bytes]) -> bytes:
    made = b"".join(bytes([id, len(body)]) + body for id, body in sections)
    return b"\0asm\1\0\0\0" + made


def word(text: str) -> bytes:
    return bytes([len(text)]) + text.encode()


def w4() -> bytes:
    """A square goes to the right, faster if a player holds that button. X saves.

    Its place is in a variable of the game, not in its memory. Each picture has a sound.
    """
    calls = (("rect", 1), ("tone", 1), ("diskr", 2), ("diskw", 2))
    imports = word("env") + word("memory") + b"\2\0\1"
    for name, kind in calls:
        imports += word("env") + word(name) + bytes([0, kind])
    load = "41 80 20 41 04 10 02 1a  41 00 28 02 80 20 24 00 0b"
    right = "41 00 2d 00 {} 41 05 76 41 01 71 6a"  # the bit of a gamepad for "right"
    step = f"23 00 41 01 6a {right.format('16')} {right.format('17')} 24 00"
    draw = "23 00 41 ff 00 71 41 0a 41 14 41 14 10 00"
    sound = "23 00 41 ff 00 71 41 86 02 6a 41 01 41 e4 00 41 00 10 01"
    save = (
        "41 00 2d 00 16 41 01 71 04 40"
        " 41 00 23 00 36 02 80 20 41 80 20 41 04 10 03 1a 0b"
    )
    bodies = [bytes.fromhex(load), bytes.fromhex(f"{step} {draw} {sound} {save} 0b")]
    code = b"".join(
        len(body := b"\0" + one).to_bytes(1, "big") + body for one in bodies
    )
    return wasm(
        (1, bytes.fromhex("03 60 00 00 60 04 7f 7f 7f 7f 00 60 02 7f 7f 01 7f")),
        (2, bytes([1 + len(calls)]) + imports),
        (3, bytes([2, 0, 0])),
        (6, bytes.fromhex("01 7f 01 41 00 0b")),
        (7, b"\2" + word("start") + b"\0\4" + word("update") + b"\0\5"),
        (10, b"\2" + code),
    )


def ardu() -> bytes:
    """It adds one to the first byte that it keeps, then counts and reads buttons."""
    keep = "9af8 b500 9503 bd00 9afa 9af9"
    count = "9513 9310 0100 b12f 9320 0101 b13c 9330 0102 b143 9340 0103 cff3"
    words = [int(word, 16) for word in f"{keep} {count}".split()]
    program, lines = b"".join(word.to_bytes(2, "little") for word in words), []
    for at in range(0, len(program), 16):
        part = program[at : at + 16]
        line = bytes([len(part)]) + at.to_bytes(2, "big") + b"\0" + part
        lines.append(f":{line.hex()}{-sum(line) & 255:02x}\r\n".upper())
    return "".join([*lines, ":00000001FF\r\n"]).encode()


def jump_n_bump() -> bytes:
    """A data file for Jump 'n Bump, a grey for each thing and a flat floor."""

    def gob(images, grey):
        one = struct.pack("<4h", 8, 8, 0, 0) + bytes([grey]) * 64
        offsets = [2 + 4 * images + i * len(one) for i in range(images)]
        return struct.pack(f"<h{images}i", images, *offsets) + one * images

    def picture(grey):
        return bytes(128) + bytes([255, grey]) * 1626 + b"\x0c" + bytes(range(256)) * 3

    rows = ["0" * 22] * 13 + ["1" * 22] * 3
    song = bytes(950) + b"\x01\x7f" + bytes(128) + b"M.K." + bytes(1024)
    files = {name + ".mod": song for name in ("bump", "jump", "scores")}
    files |= {
        name + ".smp": bytes(64)
        for name in ("death", "fly", "jump", "splash", "spring")
    }
    files |= {
        name + ".pcx": picture(grey)
        for name, grey in {"level": 40, "mask": 0, "menu": 80, "menumask": 0}.items()
    }
    files |= {
        "font.gob": gob(81, 200),
        "numbers.gob": gob(10, 220),
        "objects.gob": gob(80, 120),
        "rabbit.gob": gob(72, 250),
        "levelmap.txt": "\r\n".join(rows).encode() + b"\r\n",
    }
    at, table = 4 + 20 * len(files), struct.pack("<i", len(files))
    for name, data in files.items():
        table += struct.pack("<12sii", name.encode(), at, len(data))
        at += len(data)
    return table + b"".join(files.values())


def doom_patch(grey: int, wide: int = 8, high: int = 8) -> bytes:
    column = bytes([0, high, grey]) + bytes([grey]) * high + bytes([grey, 255])
    return struct.pack(f"<4h{wide}i", wide, high, 0, 0, *[8 + 4 * wide] * wide) + column


def doom_level() -> list[tuple[str, bytes]]:
    """Two rooms, and the line between them is the end of the level."""
    a, b, c, d, e, f = range(6)
    corners = [(0, 0), (128, 0), (256, 0), (256, 128), (128, 128), (0, 128)]
    walls = [(a, f), (f, e), (e, d), (d, c), (c, b), (b, a)]
    lines = [
        struct.pack("<7H", *ends, 1, 0, 0, n, 65535) for n, ends in enumerate(walls)
    ]
    lines.append(struct.pack("<7H", b, e, 4, 52, 0, 6, 7))
    side = struct.pack("<hh8s8s8sh", 0, 0, b"-", b"-", b"WALL", 0)
    door = struct.pack("<hh8s8s8sh", 0, 0, b"-", b"-", b"-", 0)
    parts = [
        (a, f, 0x4000, 0, 0),
        (f, e, 0, 1, 0),
        (e, b, 0xC000, 6, 1),
        (b, a, 0x8000, 5, 0),
        (b, e, 0x4000, 6, 0),
        (e, d, 0, 2, 0),
        (d, c, 0xC000, 3, 0),
        (c, b, 0x8000, 4, 0),
    ]
    node = (128, 0, 0, 128, 128, 0, 128, 256, 128, 0, 0, 128, 0x8001, 0x8000)
    blocks = [-8, -8, 3, 2, *[10] * 6, 0, *range(7), -1]
    return [
        ("THINGS", struct.pack("<5h", 48, 64, 0, 1, 7)),
        ("LINEDEFS", b"".join(lines)),
        ("SIDEDEFS", side * 6 + door * 2),
        ("VERTEXES", b"".join(struct.pack("<2h", *corner) for corner in corners)),
        ("SEGS", b"".join(struct.pack("<6H", *part, 0) for part in parts)),
        ("SSECTORS", struct.pack("<4H", 4, 0, 4, 4)),
        ("NODES", struct.pack("<12h2H", *node)),
        ("SECTORS", struct.pack("<hh8s8shhh", 0, 128, b"FLOOR", b"FLOOR", 160, 0, 0)),
        ("REJECT", b"\0"),
        ("BLOCKMAP", struct.pack(f"<{len(blocks)}h", *blocks)),
    ]


def doom_wad(kind: bytes = b"IWAD", more: tuple[str, ...] = ()) -> bytes:
    """The least that Doom's engine plays: nine levels of two rooms, flat pictures.

    And empty parts with the names `more`."""
    walls = [b"NONE", b"WALL", b"SKY1", b"SKY2", b"SKY3", b"SKY4"]
    offsets = [4 + 4 * len(walls) + 32 * n for n in range(len(walls))]
    textures = struct.pack(f"<{1 + len(walls)}i", len(walls), *offsets)
    for name in walls:
        textures += struct.pack("<8sihhihhhhhh", name, 0, 64, 64, 0, 1, 0, 0, 0, 1, 0)
    demo = (
        bytes([109, 2, 1, 1, *[0] * 5, 1, 0, 0, 0])
        + bytes([25, 0, 1, 0]) * 70
        + b"\x80"
    )
    greys = bytes(value * (n % 3 + 1) // 3 for value in range(256) for n in range(3))
    lumps = [("PLAYPAL", greys * 14), ("COLORMAP", bytes(range(256)) * 34)]
    for number in range(1, 10):
        lumps += [(f"E1M{number}", b""), *doom_level()]
    lumps += [
        ("TEXTURE1", textures),
        ("PNAMES", struct.pack("<i8s", 1, b"DOT")),
        *(("P_START", b""), ("DOT", doom_patch(4, 64, 64)), ("P_END", b"")),
        *(("F_START", b""), ("FLOOR", bytes([90]) * 4096)),
        *(("F_SKY1", bytes(4096)), ("F_END", b"")),
        *((f"DEMO{n}", demo) for n in range(1, 5)),
        *((name, doom_patch(9)) for name in ("WIF", "WICOLON", "WIENTER")),
        ("STBAR", doom_patch(200, 320, 32)),
    ]
    for n, name in enumerate("TITLEPIC CREDIT HELP1 HELP2 WIMAP0 INTERPIC".split()):
        lumps.append((name, doom_patch(20 + 9 * n, 320, 200)))
    lumps += [(name, b"") for name in more]
    body, table = b"", b""
    for name, data in lumps:
        table += struct.pack("<ii8s", 12 + len(body), len(data), name.encode())
        body += data
    return struct.pack("<4sii", kind, len(lumps), 12 + len(body)) + body + table


CARTRIDGES = {  # of zeros, if nothing else is said: they start, and do nothing much
    "A26": ("own.a26", A26),
    "A78": ("own.a78", A78),
    "ARDU": ("own.hex", ardu()),
    "DOOM": ("own.wad", doom_wad()),
    "GG": ("own.gg", bytes(32768)),
    "JNB": ("own.dat", jump_n_bump()),
    "LYNX": ("own.lnx", LYNX),
    "PCE": ("own.pce", bytes(8192)),
    "PM": ("own.min", bytes(16384)),
    "SG": ("own.sg", bytes(16384)),
    "SNES": ("own.sfc", bytes(32768)),
    "SV": ("own.sv", bytes(16384)),
    "VB": ("own.vb", bytes(65536)),
    "W4": ("own.wasm", w4()),
    "WS": ("own.ws", bytes(65536)),
}


def test_the_ai_waits_for_a_game_that_is_still_loading(page):
    """A black screen for a minute is no mistake. Going back would only repeat it."""
    result = page.js("""
      const {Pilot} = await import("/web/play/engine/pilot.js");
      const {BUTTONS} = parts.core;
      const pilot = new Pilot({names: ["a", "b", "start"], bits: BUTTONS, fps: 60});
      const screen = {width: 24, height: 20, dots: new Uint32Array(480),
        picture() { return this.dots; }};
      const look = seconds => {
        let back = 0;
        for (let i = 0; i < 60 * seconds; i++) {
          pilot.next();
          back += pilot.see(screen);
        }
        return back;
      };
      const loading = look(60);
      for (let i = 0; i < 6; i++) {   // the game begins, and then nothing happens
        screen.dots.fill(0xFFFFFFFF, 0, 80 * (i + 1));
        look(1);
      }
      return [loading, look(30) > 0];
    """)
    assert result == [0, True]


def test_every_console_is_tried(page):
    known = page.js(
        """const {SYSTEMS} = await import("/web/play/engine/systems.js");
        return Object.keys(SYSTEMS)"""
    )
    assert set(known) == {*CARTRIDGES, *(game["system"] for game in GAMES)}


@pytest.mark.parametrize("system", CARTRIDGES)
def test_a_cartridge_of_every_other_console_starts_and_goes_back(page, system):
    name, data = CARTRIDGES[system]
    result = page.js(f"""
      const game = await start({{file: {file(data, name)}}});
      await game.press("a");
      await game.frames(60);
      const {{frame}} = game.last;
      game.send("rewind", {{on: true}});
      await until(() => game.last.back && game.last.frame < frame - 20);
      game.send("rewind", {{on: false}});
      await until(() => !game.last.back);
      await game.frames(20);
      const wrong = game.error?.text ?? null, {{system, ai}} = game.ready;
      return [system, ai, wrong, await game.close()];
    """)
    assert result == [system, True, None, None]


def test_an_atari_7800_knows_the_instructions_that_nobody_wrote_down(page):
    """LAX, SAX, SBX, DCP and ISC, and one that does nothing. Their results are in its
    memory, and that is in a state."""
    game = a78(
        "78 a95a 8590 a9a5 8591 a93c 8580"
        "a780 8692 a9f0 8793 a9ff cb0c 8694 c780 a580 8595"
        "38 a910 e780 8596 0400 8597 4c2a80"
    )
    result = page.js(f"""
      const {{Core}} = await import("/web/play/engine/core.js");
      const wasm = await (await fetch("/web/play/cores/prosystem.wasm")).arrayBuffer();
      const core = new Core(await WebAssembly.compile(wasm), "A78");
      const rom = new Uint8Array(await {file(game)}.arrayBuffer());
      core.room(rom.length).set(rom);
      core.start(null, 1.7e9);
      for (let n = 0; n < 3; n++) core.run({{held: 0, touch: -1, clock: 1.7e9}});
      return [...core.state()].map(byte => byte.toString(16).padStart(2, "0")).join("");
    """)
    assert "5aa53c30303bd4d4" in result


def test_a_playstation_draws_every_list_of_a_chain(page):
    """The text of this game comes in lists of its own, and each ends with the address
    of the next one. Here only the title is yellow."""
    result = page.js("""
      const game = await start("the-stacks");
      const yellow = data => {
        let dots = 0;
        for (const dot of new Uint32Array(data, 12)) {
          const [red, green, blue] = [dot & 255, dot >> 8 & 255, dot >> 16 & 255];
          dots += red > 220 && green > 140 && blue < 100;
        }
        return dots;
      };
      let most = 0;
      const hear = game.channel.onmessage;
      game.channel.onmessage = message => {
        if (message instanceof ArrayBuffer && new DataView(message).getUint8(0) !== 2)
          most = Math.max(most, yellow(message));
        hear(message);
      };
      await until(() => game.last?.frame > 660, 60);
      await game.close();
      return most;
    """)
    assert result > 150


def test_the_state_of_a_playstation_has_its_memory_card(page):
    result = page.js("""
      const {Core} = await import("/web/play/engine/core.js"), clock = 1.7e9;
      const {unpacked} = await import("/web/play/engine/zip.js");
      const get = async name => (await fetch(`/web/play/${name}`)).arrayBuffer();
      const file = new File([await get("games/the-stacks/game.zip")], "game.zip");
      const disc = new Uint8Array(await (await unpacked(file)).arrayBuffer());
      const module = await WebAssembly.compile(await get("cores/psx.wasm"));
      const core = new Core(module, "PSX");
      core.room(disc.length).set(disc);
      core.start(new Uint8Array(131072).fill(7), clock);
      const run = count => {
        for (let n = 0; n < count; n++)
          core.run({held: n >> 3 & 1, touch: -1, clock}, false);
      };
      run(30);
      const before = core.state(), saved = core.battery();
      core.start(new Uint8Array(131072).fill(9), clock);
      run(5);
      const other = core.battery();
      core.load(before);
      const again = core.battery();
      run(300);
      const one = core.sound().slice(), then = core.battery();
      core.load(before);
      run(300);
      const same = (a, b) => a.length === b.length && a.every((one, n) => one === b[n]);
      return [saved[9], other[9], again[9], same(saved, again),
        same(then, core.battery()), same(one, core.sound())];
    """)
    assert result == [7, 9, 7, True, True, True]


def test_a_neo_geo_pocket_goes_back_past_a_save(page):
    """It saves into its cartridge, so that its state becomes longer. That is also the
    save, for the next time and as a file."""
    result = page.js("""
      const {Core} = await import("/web/play/engine/core.js"), clock = 1.7e9;
      const get = async name => (await fetch(`/web/play/${name}`)).arrayBuffer();
      const rom = new Uint8Array(await get("games/stargunner/game.ngc"));
      const module = await WebAssembly.compile(await get("cores/ngp.wasm"));
      const core = new Core(module, "NGP");
      core.room(rom.length).set(rom);
      core.start(null, clock);
      const run = held => core.run({held, touch: -1, clock}, false);
      const same = (a, b) => a.length === b.length && a.every((one, i) => one === b[i]);
      let before = core.state(), held = 0, seed = 7;
      for (let n = 0; n < 20000 && core.state().length === before.length; n++) {
        if (n % 12 === 0) {
          seed = seed * 1103515245 + 12345 >>> 0;
          held = 1 << 11 * seed / 2 ** 32;
        }
        if (n % 300 === 0) before = core.state();
        run(held);
      }
      const after = core.state(), done = [after.length > before.length];
      for (const state of [before, after, before]) {
        core.load(state);
        done.push(same(core.state(), state));
      }
      for (let n = 0; n < 120; n++) run(0);
      core.load(after);
      for (let n = 0; n < 120; n++) run(0);
      const save = core.battery(), left = core.state().slice();
      core.start(null, clock);
      const none = core.battery().length;
      core.start(save, clock);
      done.push(same(core.battery(), save));

      const {id} = (await engine.games()).find(({id}) => id === "stargunner");
      let game = await start(id);
      await game.frames(60);
      await game.close();
      const refused = [], [{id: sha}] = await store.readAll("games");
      const cut = [save.subarray(1), save.subarray(0, 40)];
      for (const wrong of [new Uint8Array(8192), ...cut])
        await engine.importSave(id, new Blob([wrong]))
          .catch(({message}) => refused.push(message));
      const place = await store.read("places", sha);
      await engine.importSave(id, new Blob([save]));
      game = await start(id);
      game.send("restart");
      await until(() => game.moments.length === 2);
      await game.frames(60);
      await game.close();
      const place2 = await store.read("places", sha);
      core.load(place2.data);
      done.push(same(core.battery(), save), same(await savedBy(id), save));

      // From before there is only the place, and no save.
      await store.forget(sha, ["saves"]);
      await store.write("places", sha, {...place, save: 0, busy: false, data: left});
      game = await start(id);
      await until(async () => await store.read("saves", sha));
      done.push(same(await savedBy(id), save));
      await game.close();
      return [done, none, new Set(refused).size, refused[0], [...save.subarray(0, 20)]];
    """)
    assert result[:3] == [[True] * 8, 0, 1]
    assert "no save of a Neo Geo Pocket game" in result[3]
    # The game's own mark, after the head of an .ngf file. Its file ends long before the
    # place on the chip where it writes that.
    assert (
        bytes(result[4][:2]) == b"\x53\0"
        and bytes(result[4][16:20]).hex() == "cafe2026"
    )


SMALL = """
  const {Core, BUTTONS, PLAYER} = await import("/web/play/engine/core.js");
  const get = async name => (await fetch(`/web/play/cores/${name}.wasm`)).arrayBuffer();
  const module = await WebAssembly.compile(await get(name)), clock = 1.7e9;
  const rom = new Uint8Array(await file.arrayBuffer());
  const open = save => {
    const core = new Core(module, system);
    core.room(rom.length).set(rom);
    core.start(save, clock);
    return core;
  };
  const bit = (name, player = 0) => 1 << BUTTONS.indexOf(name) + PLAYER * player;
  const run = (core, held, frames = 1) => {
    const all = [];
    while (frames--) {
      core.run({held, touch: -1, clock}, true);
      all.push(core.picture().join(), core.sound().join());
    }
    return all.join("|");
  };
"""


def test_a_wasm_4_game_goes_back_with_its_variables(page):
    """The browser runs it, and a part of its state is not in its memory."""
    result = page.js(f"""
      const system = "W4", name = "wasm4", file = {file(w4(), "own.wasm")};
      {SMALL}
      const place = core => {{
        const dots = core.picture(), line = dots.slice(1600, 1760);
        return line.findIndex(dot => dot !== dots[0]);
      }};
      const core = open(null), places = [];
      run(core, 0, 10);
      places.push(place(core));
      run(core, bit("right"), 5);
      places.push(place(core));
      run(core, bit("right", 1), 5);         // the second player
      places.push(place(core));
      const state = core.state(), then = run(core, 0, 30);
      core.load(state);
      const again = run(core, 0, 30);
      const other = open(null);              // one that has not been there
      other.load(state);
      const there = run(other, 0, 30);
      run(core, bit("a"));
      const next = open(core.battery()), before = place(core);
      run(next, 0);
      return [places, again === then, there === then, place(next) - before,
        new Set(then.split("|")).size > 30];
    """)
    assert result == [[10, 20, 30], True, True, 1, True]


def test_an_arduboy_keeps_its_memory_and_has_its_buttons(page):
    result = page.js(f"""
      const system = "ARDU", name = "ardens", file = {file(ardu(), "own.hex")};
      {SMALL}
      const core = open(null), seen = [];
      run(core, 0, 5);
      const none = core.ram().slice(0x101, 0x104);
      for (const name of ["right", "b", "a"]) {{   // A is the left one of its buttons
        run(core, bit(name));
        seen.push([...core.ram().slice(0x101, 0x104)].map((byte, i) => byte ^ none[i]));
      }}
      const state = core.state();
      run(core, 0, 20);
      const then = core.ram().join();
      const other = open(null);
      other.load(state);
      run(other, 0, 20);
      const next = open(core.battery());
      run(next, 0, 5);
      return [seen, other.ram().join() === then, core.battery()[0], next.battery()[0]];
    """)
    assert result == [[[64, 0, 0], [0, 64, 0], [0, 0, 16]], True, 0, 1]


def test_the_name_counts_where_a_beginning_is_not_enough(page):
    """WebAssembly, lines of hexadecimal numbers and .zip files have many uses."""
    for system, name in (("W4", "own.wasm"), ("ARDU", "own.hex")):
        data = CARTRIDGES[system][1]
        assert inspect(page, file(data, name))["system"] == system
        assert not inspect(page, file(data, "other.txt"))["ok"]
        assert not inspect(page, file(b"Hello" * 100, name))["ok"]


EXACT = """
  const {Core} = await import("/web/play/engine/core.js"), clock = 1.7e9;
  const sum = data => {
    let all = 0;
    for (const one of new Uint8Array(data.buffer, data.byteOffset, data.byteLength))
      all = Math.imul(all ^ one, 0x01000193) + 1 | 0;
    return all;
  };
  const make = async (name, system, rom) => {
    const wasm = await (await fetch(`/web/play/cores/${name}.wasm`)).arrayBuffer();
    const core = new Core(await WebAssembly.compile(wasm), system);
    core.room(rom.length).set(rom);
    core.start(null, clock);
    return core;
  };
  const step = (core, held, draw = true) => core.run({held, touch: -1, clock}, draw);
  const look = core => [sum(core.picture()), sum(core.sound())].join();
"""


def test_two_rabbits_go_back_exactly(page):
    """This emulator has no states of its own, so its whole memory is one."""
    result = page.js(f"""{EXACT}
      const rom = new Uint8Array(await {file(jump_n_bump())}.arrayBuffer());
      const core = await make("jumpnbump", "JNB", rom);
      const both = held => held | held << 14;
      const right = 1 << 11, jump = 2, part = 726;
      const keys = [], seen = [], states = [];
      for (let n = 0; n < 900; n++) {{
        keys.push(core.ram()[part] === 2
          ? (n * 7919 >> 4 & 0xC02) | (n * 104729 >> 3 & 0xC02) << 14
          : both(right | (n % 24 < 12 ? jump : 0)));
        if (n % 150 === 0) states.push(core.state());
        step(core, keys[n]);
        seen.push(look(core));
      }}
      const played = core.ram()[part], end = sum(core.state());
      const again = (one, from) => {{   // all but what is not drawn is the same
        one.load(states[from / 150]);
        let wrong = 0;
        for (let n = from; n < 900; n++) {{
          step(one, keys[n], n % 5 === 0);
          wrong += n % 5 === 0 && look(one) !== seen[n];
        }}
        return wrong + (sum(one.state()) !== end);
      }};
      const other = await make("jumpnbump", "JNB", rom);
      const wrong = [[core, 750], [core, 300], [other, 450], [other, 0]]
        .map(([one, from]) => again(one, from));
      const foreign = states[2].slice(), before = sum(core.state());
      foreign[core.wasm.mark()] ^= 1;
      let refused = null;
      try {{ core.load(foreign); }} catch (error) {{ refused = error.message; }}
      const kept = sum(core.state()) === before;
      core.start(null, clock);
      const fresh = sum(core.state()) === sum(states[0]);
      const twin = core.twin(clock);
      return [played, wrong, refused, kept, fresh,
        sum(twin.state()) === sum(states[0])];
    """)
    refused = "it belongs to another version of this emulator"
    assert result == [2, [0] * 4, refused, True, True, True]


def test_a_game_of_the_engine_of_doom_goes_back_exactly(page):
    """Through its menu, eight levels, the screens between them and the last text."""
    result = page.js(f"""{EXACT}
      const rom = new Uint8Array(await {file(doom_wad())}.arrayBuffer());
      const core = await make("prboom", "DOOM", rom);
      const [shoot, start, up, map] = [2, 64, 256, 128];
      const keys = [], seen = [], states = [], parts = new Set();
      let last = 0;
      for (let n = 0; n < 4200; n++) {{
        const [part, , level, , menu] = new Int32Array(core.ram().slice().buffer);
        parts.add(part);
        last = Math.max(last, part < 3 ? level : 0);
        const walk = part === 0 && !menu;
        keys.push(n === 60 ? start : walk ? up | (n % 97 === 0 ? map : 0)
          : n > 60 && n % 20 < 3 ? shoot : 0);
        if (n % 140 === 0) states.push(core.state());
        step(core, keys[n]);
        seen.push(look(core));
      }}
      const again = async (one, from) => {{
        one.load(states[from]);
        let wrong = 0;
        for (let n = 140 * from; n < Math.min(140 * from + 280, 4200); n++) {{
          const draw = n % 3 === 0 || from % 2 === 0;
          step(one, keys[n], draw);
          wrong += draw && look(one) !== seen[n];
          const next = states[from + 1];
          wrong += !!next && n === 140 * from + 139 && sum(one.state()) !== sum(next);
        }}
        return wrong;
      }};
      const other = await make("prboom", "DOOM", rom);
      let wrong = 0;
      for (let from = states.length - 1; from >= 0; from--)
        wrong += await again(from % 3 ? other : core, from);
      core.start(null, clock);
      return [[...parts].sort(), last, wrong, sum(core.state()) === sum(states[0])];
    """)
    assert result == [[0, 1, 2, 3], 8, 0, True]


def test_a_game_can_be_inside_a_zip_file(page):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as folder:
        folder.writestr("read me.txt", "hello")
        folder.writestr("inside/own.a26", A26)
    result = page.js(f"""
      const {{unzip}} = await import("/web/play/engine/zip.js");
      const zip = {file(packed.getvalue(), "own.zip")};
      const game = await unzip(zip, name => name.endsWith(".a26"));
      const none = await unzip(zip, name => name.endsWith(".nes"));
      return [game.name, sum(new Uint8Array(await game.arrayBuffer()))
        === sum(new Uint8Array(await {file(A26)}.arrayBuffer())), none];
    """)
    assert result == ["own.a26", True, None]


def test_a_zip_file_with_a_wrong_bit_is_damaged(page):
    """Some errors change the game and not its length. The archive has a checksum."""
    zips = []
    for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", method) as folder:
            folder.writestr("own.a26", A26)
        whole = packed.getvalue()
        spoiled = bytearray(whole)
        spoiled[30 + len("own.a26") + 5] ^= 1
        zips += [file(whole, "own.zip"), file(bytes(spoiled), "own.zip")]
    result = page.js(f"""
      const {{unzip}} = await import("/web/play/engine/zip.js"), found = [];
      for (const zip of [{", ".join(zips)}])
        found.push(await unzip(zip, () => true)
          .then(({{size}}) => size, ({{message}}) => message));
      return found;
    """)
    assert result == [len(A26), "this .zip file is damaged"] * 2


# --- The AI ---------------------------------------------------------------------------


def test_the_ai_plays_until_somebody_presses_a_button(page):
    result = page.js("""
      const game = await start("libbet");
      await game.frames(60);
      const before = game.moments.length;
      game.send("ai", {on: true});
      await until(() => game.status.ai);
      const {frame} = game.last, seen = new Set();
      await until(() => {
        seen.add(game.last.sum);
        return game.last.frame > frame + 400 || game.last.back;
      }, 30);
      await until(() => !game.status.rewinding && !game.last.back);
      const kept = game.moments.length - before;
      game.send("keys", {held: ["a"]});
      await until(() => !game.status.ai);
      game.send("keys", {held: []});
      await game.frames(30);
      return [seen.size > 5, kept, game.error ?? null, await game.close()];
    """)
    assert result == [True, 1, None, None]


def test_what_the_ai_does_is_not_stored(page):
    result = page.js("""
      const game = await start("libbet");
      await game.frames(90);
      game.send("ai", {on: true});
      await until(() => game.status.ai);
      const {frame} = game.last;
      await until(() => game.last.frame > frame + 240 || game.last.back, 30);
      await game.close();
      const again = await start("libbet"), first = again.ready;
      await until(() => again.last);
      const goes = [first.resumed, !!again.status.ai];
      await again.close();
      return goes;
    """)
    assert result == [True, False]


# --- The second player ----------------------------------------------------------------

FIGHT = """
  const game = await start("super-tilt-bro");
  const both = async (held, friend, frames = 4) => {
    game.send("keys", {held, friend});
    await game.frames(frames);
    game.send("keys", {held: [], friend: []});
    await game.frames(8);
  };
"""


def test_a_friend_plays_with_the_second_controller(page):
    result = page.js(
        FIGHT
        + """
      const {players} = game.ready;
      game.send("second", {who: "friend"});
      await until(() => game.status.second === "friend");
      await game.frames(100);
      const from = game.last.frame, seen = [];
      for (let i = 0; i < 3; i++) await both(["start"], []);
      // The other one joins, and moves its own mark.
      for (let i = 0; i < 6; i++) {
        await both([], ["right"]);
        await game.frames(20);
        seen.push(game.last.sum);
      }
      // Time runs backwards for both, over the same pictures.
      await game.pause();
      const first = new Map(game.seen);
      game.pictures.length = 0;
      game.send("rewind", {on: true});
      await until(() => game.last?.back && game.last.frame < from);
      game.send("rewind", {on: false});
      const wrong = game.pictures.filter(({frame, back, sum}) =>
        back && first.has(frame) && first.get(frame) !== sum).length;
      const shown = game.pictures.filter(({back}) => back).length;
      await game.close();
      return [players, new Set(seen).size > 2, wrong, shown > 100];
    """
    )
    assert result == [2, True, 0, True]


def test_the_ai_joins_a_game_that_it_has_learned(page):
    result = page.js(
        FIGHT
        + """
      const {partner} = game.ready;
      game.send("second", {who: "ai", level: 3});
      await until(() => game.status.second === "ai 3");
      await game.frames(100);
      // It chooses its fighter by itself, and fights somebody who does nothing.
      const menu = async (...held) => { await both(held, []); await game.frames(20); };
      for (let i = 0; i < 40 && game.status.waits !== false; i++)
        await menu(i < 3 ? "start" : "a");
      // For four seconds, as it may wait behind its shield for two.
      const seen = new Set();
      for (let i = 0; i < 40 && seen.size <= 8; i++) {
        await game.frames(6);
        seen.add(game.last.sum);
      }
      // Two of them fight each other until somebody takes over.
      game.send("second", {who: "both", level: 1});
      await until(() => game.status.second === "both 1");
      await game.frames(30);
      game.send("keys", {held: ["left"]});
      await until(() => game.status.second === "ai 1");
      game.send("second", {who: "nobody"});
      await until(() => game.status.second === "nobody");
      const {error = null} = game;
      await game.close();
      return [partner.as, seen.size > 8, error, game.notes];
    """
    )
    assert result[:3] == ["opponent", True, None]
    who = "You play now. The AI goes on as the second player."
    assert result[3] == [f"{who} Where you were before is under Moments."]


LEARNED = [game["id"] for game in GAMES if "partner" in game]


@pytest.mark.parametrize("name", LEARNED)
def test_two_ais_find_the_way_to_a_round_by_themselves(page, name):
    """Who only wants to watch presses nothing, not even in the menus."""
    result = page.js(
        f"const game = await start({json.dumps(name)});"
        """
      game.send("second", {who: "both", level: 3});
      await until(() => game.status.second === "both 3");
      const {waits} = game.status;   // the page says that nobody has to press anything
      await until(() => game.status.waits === false, 40);
      const frame = game.last.frame;
      await game.frames(60);
      const {second} = game.status;
      // During a round any button takes over.
      await until(() => {
        game.send("keys", {held: ["left"]});
        game.send("keys", {held: []});
        return game.status.second === "ai 3";
      });
      await game.close();
      return [waits, second, frame >= 30, game.notes];
    """
    )
    assert result == [
        "soon",
        "both 3",
        True,
        ["You play now. The AI goes on as the second player."],
    ]


# What ends a round at once, and the frames in which the usual presses lead to one
# before that.
OVER = {
    "disk-0-madness": ({}, 1500),  # whoever does nothing loses soon
    "thwaite": ({at: 0 for at in range(0x3CC, 0x3D8)}, 330),
    "super-uwol": (None, 400),  # nothing was pressed, so it is still at its title
    "air-hockey": (None, 300),
}


@pytest.mark.parametrize("name", OVER)
def test_two_ais_go_on_where_a_game_has_ended(page, name):
    """Also for somebody who was here before, and has left at that screen."""
    game = next(game for game in GAMES if game["id"] == name)
    values = [name, game["sha256"], game["file"], *OVER[name]]
    result = page.js(
        f"const [name, id, file, pokes, frames] = {json.dumps(values)};"
        """
      const {Core, BUTTONS} = await import("/web/play/engine/core.js");
      const {SYSTEMS} = await import("/web/play/engine/systems.js");
      const {write} = await import("/web/play/engine/store.js");
      const bytes = async path => (await fetch("/web/play/" + path)).arrayBuffer();
      const about = await (await fetch(`/web/play/partners/${name}.json`)).json();
      const visit = await start(name), {system} = visit.ready;
      await visit.close();
      const core = new Core(new WebAssembly.Module(
        await bytes(`cores/${SYSTEMS[system].core}.wasm`)), system);
      const rom = new Uint8Array(await bytes("games/" + file));
      core.room(rom.length).set(rom);
      core.plug(2);
      core.start(null, 1.7e9);
      const run = held => core.run({held, touch: -1, clock: 1.7e9}, false);
      for (let i = 0; i < frames; i++) {
        const step = pokes && about.watch.find(([at]) => i >= at && i < at + 5);
        run(step ? 1 << BUTTONS.indexOf(step[1]) : 0);
      }
      for (const [at, value] of Object.entries(pokes ?? {})) core.ram()[at] = value;
      for (let i = 0; i < 900; i++) run(0);
      await write("places", id, {frame: 5000, save: 0, busy: false, raw: true,
        when: new Date().toISOString(), data: core.state().slice()});
      const game = await start(name);
      game.send("speed", {value: 4});
      game.send("second", {who: "both", level: 3});
      await until(() => game.status.second === "both 3" && game.status.waits !== null);
      const before = game.status.waits;
      await until(() => game.status.waits === false, 60);
      const {moments} = game;
      await game.close();
      return [game.ready.resumed, before, moments.length];
    """
    )
    assert result == [True, "soon", 0]


def test_what_two_ais_do_is_not_kept(page):
    """The place and the save are those of the visitor, until they play on from there.
    Then their own game becomes a moment."""
    result = page.js("""
      const {read, readAll} = await import("/web/play/engine/store.js");
      const game = await start("disk-0-madness"), [{id}] = await readAll("games");
      const place = () => read("places", id);
      const watch = async () => {
        game.send("second", {who: "both", level: 3});
        await until(() => game.status.second === "both 3"
          && game.status.waits === false, 30);
      };
      await game.frames(60);
      await game.press("a");   // now it is a game of the visitor
      await game.frames(60);
      await watch();
      const {frame} = game.last;
      await game.frames(400);
      const kept = (await place()).frame <= frame, before = game.moments.length;
      game.send("keys", {held: ["left"]});
      await until(() => game.status.second === "ai 3");
      game.send("keys", {held: []});
      await until(() => game.moments.length);
      const after = game.moments.map(({auto, frame: at}) => [auto, at <= frame]);
      await game.close();
      return [kept, before, after, (await place()).frame > frame];
    """)
    assert result == [True, 0, [[True, True]], True]


COMPANY = """
  const {Company} = await import("/web/play/engine/company.js");
  // At 4 a 1 is a round, 2 the title and 3 a game for one.
  const ram = new Uint8Array(65536);
  const about = {skip: 1, actions: [["left"]], fields: [{at: [[8], [9]]}], menu: [],
    plays: [[4, 1]], alone: [[4, 3]], title: [[4, 2]],
    watch: [[40, "start"], [60, "a"]]};
  const company = (sides, more) => {
    const one = new Company({about: {...about, ...more}, network: {run: () => [0]},
      sides, fps: 60, random: () => 0});
    one.arrived({frame: 0, born: 0});
    return one;
  };
  // The seconds until it wants to begin anew, or null.
  const patience = (one, most = 200) => {
    for (let i = 0; i < most * 60; i++) {
      one.next(ram, 0, frame++);
      if (one.stuck) return Math.round(i / 60);
    }
    return null;
  };
  let frame = 0;
"""


def test_two_ais_begin_anew_when_there_is_no_round_for_long(page):
    result = page.js(
        COMPANY
        + """
      const one = company([0, 1]), seen = [];
      seen.push(patience(one));       // after the way through the menu
      one.arrived({frame, born: frame});
      seen.push(one.stuck);
      ram[4] = 1;
      seen.push(patience(one));       // a round may be as long as it likes
      ram[4] = 2;
      seen.push(patience(one));       // back at the title
      ram[4] = 0;
      // A rule that presses again and again leads nowhere either.
      const lost = company([0, 1],
        {menu: [{side: 0, when: [[4, 0]], press: ["a"]}], watch: null});
      seen.push(patience(lost));
      // Two that defend well can go on for ever in some games.
      ram[4] = 1;
      seen.push(patience(company([0, 1], {long: 60})));
      return seen;
    """
    )
    assert result == [16, False, None, 2, 45, 60]


def test_nobody_who_has_pressed_a_button_loses_their_game(page):
    result = page.js(
        COMPANY
        + """
      const seen = [];
      // Somebody takes over, and the game ends.
      const one = company([0, 1]);
      ram[4] = 1;
      patience(one, 2);
      seen.push(one.takeOver(ram), one.alone);
      ram[4] = 2;
      seen.push(patience(one));
      // Somebody helps in the menu and begins a game for one.
      const two = company([0, 1]);
      two.takeOver(ram);
      two.next(ram, 1, frame += 100);
      ram[4] = 3;
      seen.push(patience(two), two.waits);
      // After a round of the two AIs nobody else is there.
      ram[4] = 1;
      patience(two, 1);
      ram[4] = 0;
      seen.push(patience(two));
      // With only one AI it is always the visitor's game.
      seen.push(patience(company([1])));
      ram[4] = 1;
      seen.push(patience(company([1], {long: 60})));
      return seen;
    """
    )
    assert result == [True, False, None, None, "alone", 15, None, None]


def test_the_ai_does_not_play_in_a_game_for_one(page):
    """Air Hockey has an opponent of its own for that, and shows a game by itself."""
    result = page.js("""
      const game = await start("air-hockey");
      game.send("second", {who: "ai", level: 1});
      await until(() => game.status.second === "ai 1");
      game.send("speed", {value: 4});
      const waits = new Set();
      const look = async count => {
        const end = game.last.frame + count;
        await until(() => (waits.add(game.status.waits), game.last.frame >= end), 20);
      };
      await game.frames(40);
      await look(1200);                 // the game shows itself at its title
      const title = [...waits];
      game.send("restart");
      await until(() => game.status.waits === true);
      game.send("speed", {value: 1});
      await game.frames(90);
      for (let i = 0; i < 12 && game.status.waits !== "alone"; i++) {
        await game.press("start");
        await game.frames(60);
      }
      const {waits: alone} = game.status;
      await game.close();
      return [title, alone];
    """)
    assert result == [[True], "alone"]


def test_an_ai_fetches_a_puck_that_lies_still(page):
    result = page.js("""
      const {Partner} = await import("/web/play/engine/partner.js");
      const {BUTTONS} = await import("/web/play/engine/core.js");
      const about = await (await fetch("/web/play/partners/air-hockey.json")).json();
      const ram = new Uint8Array(65536);
      // A round for two up to 7 goals, the players in their goals, and the puck just
      // below the middle at the left.
      for (const [at, value] of [[267, 1], [275, 1], [811, 1], [813, 7], [1014, 128],
        [1015, 128], [1017, 210], [1018, 30], [1016, 97], [1019, 125]]) ram[at] = value;
      const after = (side, seconds) => {
        const worth = about.actions.map((_, i) => i ? -99 : 0);   // it only waits
        const one = new Partner({about, side, network: {run: () => worth},
          bit: name => BUTTONS.indexOf(name)});
        let held = 0;
        for (let i = 0; i < seconds * 60; i++) held = one.next(ram);
        return BUTTONS.filter((_, i) => held >> i & 1).sort();
      };
      const seen = [after(0, 3), after(0, 5), after(1, 5)];
      ram[1019] = 115;
      return [...seen, after(0, 5), after(1, 5)];
    """)
    assert result == [[], ["left", "up"], [], [], ["down", "left"]]


def test_an_ai_does_not_start_the_game_before_the_visitor(page):
    result = page.js("""
      const game = await start("disk-0-madness");
      game.send("second", {who: "ai", level: 3});
      await until(() => game.status.second === "ai 3");
      await game.frames(300);
      const alone = game.status.waits;
      for (let i = 0; i < 12 && game.status.waits; i++) {
        await game.press("a");
        await game.frames(40);
      }
      const joined = !game.status.waits;
      await game.close();
      return [alone, joined];
    """)
    assert result == [True, True]


def test_every_ai_has_three_levels_that_fit_its_game(page):
    assert {"super-tilt-bro", "thwaite"} <= set(LEARNED)
    result = page.js(
        f"const learned = {json.dumps(LEARNED)};"
        """
      const {partnerOf, Sight} = await import("/web/play/engine/partner.js");
      const wrong = [], ram = Uint8Array.from({length: 65536}, (_, i) => i * 97);
      for (const id of learned)
        for (const level of [1, 2, 3]) {
          const {about, network} = await partnerOf(id, level), sight = new Sight(about);
          // Full bits everywhere: as numbers with a point they are not a number.
          const odd = new Float32Array(sight.size);
          sight.look(new Uint8Array(65536).fill(255), 1, 0, odd);
          if (!odd.every(Number.isFinite)) wrong.push([id, level, "view"]);
          const view = sight.look(ram, 1, 0, new Float32Array(sight.size));
          const worth = view && network.run(view);
          if (worth?.length !== about.actions.length || !worth.every(Number.isFinite))
            wrong.push([id, level]);
        }
      return wrong;
    """
    )
    assert result == []


def test_an_ai_follows_addresses_to_where_a_round_is(page):
    """Some games put everything somewhere else in each round. Then the menu, what shows
    that a round is on, and the shot of the other player are where addresses lead."""
    result = page.js("""
      const {Partner, Sight} = await import("/web/play/engine/partner.js");
      const ram = new Uint8Array(65536);
      const put = (at, value) => ram.set([value & 255, value >> 8], at);
      const about = {skip: 4, actions: [[], ["a"]],
        plays: [[{through: [100], at: 8}, 0], [{through: [100, 2], at: 4}, 1]],
        menu: [{when: [[{through: [100], at: 8}, 5]], press: ["start"]}],
        fields: [{kind: "from", at: [[0], [0]], through: [[100, 2], [100, 4]],
          both: [0], to: [[100, 4, 6], [100, 2, 6]], by: 100, own: true}]};
      const partner = () => new Partner({about, network: {run: () => [0, 0]}, side: 0,
        bit: name => name.length});
      const one = partner(), sight = new Sight(about);
      const seen = side => [...sight.look(ram, side, 0, new Float32Array(sight.size))]
        .slice(0, 2).map(value => Math.round(100 * value) / 100);
      const nowhere = [one.plays(ram), one.next(ram)];
      // The game is at 200 and its players are at 300 and 400. Only the second has a
      // shot, at 500.
      put(100, 200); put(202, 300); put(204, 400); put(406, 500);
      ram[300] = 50; ram[400] = 90; ram[500] = 80; ram[304] = 1;
      const on = one.plays(ram), views = [seen(0), seen(1)];
      ram[208] = 5;
      const later = partner();
      return [nowhere, on, views, later.plays(ram), later.next(ram)];
    """)
    assert result == [[False, 0], True, [[0.3, 2.4], [0, 0]], False, 32]


def test_an_ai_knows_who_is_in_its_team_and_which_goal_is_its_own(page):
    """Two against two, where each may be in either team. In the second one an AI sees
    all from the other side, and its buttons change places."""
    result = page.js("""
      const {Partner, Sight} = await import("/web/play/engine/partner.js");
      const ram = new Uint8Array(65536);
      const team = [10, 11, 12, 13], at = [[20], [21], [22], [23]];
      const about = {skip: 1, actions: [[], ["left"]], mirror: {left: "right"},
        plays: [], menu: [], turn: [[[10, 11], 1]],
        seats: {team, there: [[], [], [], [[40, 1]]]},
        fields: [{at, seat: 0, by: 100, mirror: true},
          {kind: "way", at: [[24], [25], [24], [24]], seat: 0, round: 8, mirror: true},
          ...[1, 2, 3].flatMap(seat => [{kind: "there", seat}, {at, seat, by: 100}]),
          {kind: "from", at, both: [30], seat: 1, by: 100},
          {kind: "apart", at, seat: 1, by: 100}]};
      const sight = new Sight(about), partner = side => new Partner({about, side,
        network: {run: () => [0, 99]}, bit: name => name.length});
      const look = side => [...sight.look(ram, side, 0, new Float32Array(sight.size))]
        .slice(0, 11).map(value => Math.round(100 * value) / 100);
      ram.set([10, 20, 30, 40], 20);
      ram.set([1, 2], 24);
      ram[30] = 90;
      ram.set([0, 0, 1, 1], 10);
      const both = [look(0), look(1)];   // together, and the fourth one is not there
      ram.set([1, 0, 0, 1], 10);
      ram[40] = 1;
      const apart = [look(0), look(1)];
      return [both, apart, partner(0).next(ram), partner(1).next(ram)];
    """)
    mate, others = [1, 0.2], [1, 0.3, 0, 0]
    assert result[0] == [
        [0.1, 0.71, 0.71, *mate, *others, 0.7, 5.6],
        [0.2, 0, 1, 1, 0.1, *others, 0.8, 6.4],
    ]
    assert result[1] == [
        [-0.1, -0.71, 0.71, 1, 0.4, 1, 0.2, 1, 0.3, 0.5, 4],
        [0.2, 0, 1, 1, 0.3, 1, 0.1, 1, 0.4, 0.6, 4.8],
    ]
    assert result[2:] == [1 << 5, 1 << 4]  # right and left


def test_a_game_without_an_ai_says_so(page):
    result = page.js("""
      const game = await start("rhde");
      game.send("second", {who: "ai", level: 3});
      await until(() => game.notes.length);
      const {partner, players} = game.ready, {second} = game.status;
      await game.close();
      const other = await start("libbet"), alone = other.ready.players;
      await other.close();
      return [partner, players, second, alone, game.notes[0]];
    """)
    assert result[:4] == [None, 2, "nobody", 1]
    assert result[4].startswith("The AI could not be loaded")


def test_a_ds_game_has_no_ai(page):
    result = page.js("""
      const game = await start("delve"), {ai} = game.ready;
      await game.close();
      return ai;
    """)
    assert result is False


# --- Playing and going back -----------------------------------------------------------


@pytest.mark.parametrize("first", range(0, len(GAMES), 8))
def test_every_free_game_starts(page, first):
    result = page.js(
        f"const first = {first};"
        """
      const found = [], games = (await engine.games()).slice(first, first + 8);
      for (const {id, title, system, bytes, cover, credit} of games) {
        const game = await start(id);
        await until(() => game.last?.frame > 20);
        const picture = await fetch(cover), licence = await fetch(credit.licence_url);
        found.push(game.ready.title === title && game.ready.system === system
          && !game.error && game.sounds.length > 15 && bytes > 0
          && picture.ok && licence.ok ? "right" : id);
        await game.close();
      }
      return found;
    """
    )
    assert result == ["right"] * len(GAMES[first : first + 8])


@pytest.mark.parametrize(
    "game",
    [game for game in GAMES if game["id"] in THOROUGH],
    ids=lambda game: game["id"],
)
def test_a_game_plays_and_goes_back_exactly(page, game):
    """Every picture and every sound on the way back is the one from before. A busy page
    gets fewer pictures, so only those are compared that it got both times."""
    result = page.js(f"""
      const game = await start("{game["id"]}");
      await until(() => game.last?.frame > 40);
      for (const key of ["start", "a", "right", "a", "start", "left"])
        await game.press(key);
      await game.frames(90);
      const newest = game.last.frame, playing = game.sounds.length;
      const heard = game.sounds.map(({{samples}}) => sum(samples));
      game.send("rewind", {{on: true}});
      await until(() => game.last.back && game.last.frame <= 5);
      game.send("pause", {{on: true}});
      game.send("rewind", {{on: false}});
      const back = game.pictures.filter(({{back}}) => back);
      const both = back.filter(({{frame}}) => game.seen.has(frame));
      const different = both.filter(({{frame, sum}}) => game.seen.get(frame) !== sum)
        .map(({{frame}}) => frame);
      const turned = game.sounds.slice(playing)
        .filter(({{samples}}) => heard.includes(sum(samples.toReversed())));
      await until(() => !game.status.rewinding);
      const random = [newest >> 1, 7, newest - 3, 60, newest], found = [];
      const shown = [...game.seen.keys()].filter(frame => frame <= newest);
      for (const wanted of random) {{
        const frame = shown.findLast(frame => frame <= wanted) ?? shown[0];
        game.send("seek", {{frame}});
        await until(() => game.last.frame === frame && !game.last.back);
        found.push(game.last.sum === game.seen.get(frame));
      }}
      const entry = (await engine.games()).find(({{id}}) => id === "{game["id"]}");
      await game.close();
      const {{title, system, resumed}} = game.ready;
      return {{title, system, resumed, found, error: game.error, own: entry.own,
        looks: new Set(game.seen.values()).size, first: newest - back[0].frame,
        back: back.length, both: both.length, different, turned: turned.length,
        sounds: game.sounds.length - playing}};
    """)
    assert (result["title"], result["system"]) == (game["title"], game["system"])
    assert not result["resumed"] and not result["own"] and not result.get("error")
    assert result["looks"] > 3  # so this is no comparison of black with black
    assert result["first"] <= 3 and result["back"] > 100
    assert result["different"] == []
    assert result["both"] >= 0.7 * result["back"]
    assert result["turned"] >= 0.95 * result["sounds"] > 60
    assert result["found"] == [True] * 5


def test_a_pause_never_stops_the_game_for_good(page):
    """A message may end a sleep just before the end of that sleep comes by itself. This
    late end must not touch the next sleep. Here the order is made, not left to luck."""
    result = page.js(f"""
      const {{Player}} = await import("/web/play/engine/player.js");
      const {{Helper}} = await import("/web/play/engine/helper.js");
      const rom = new Uint8Array(await {file(GAME)}.arrayBuffer());
      const core = new parts.core.Core(await WebAssembly.compile(await (await fetch(
        "/web/play/cores/dingbat.wasm")).arrayBuffer()), "GB");
      core.room(rom.length).set(rom);
      const helper = new Helper(), player = new Player({{core, send() {{}},
        game: {{id: "x", system: "GB", title: "", about: {{}}}},
        limits: {{minutes: 1, bytes: 1e7}},
        helper: (...question) => helper.ask(...question)}});
      await player.begin();
      const late = [], port1 = {{}};
      let hold = false;
      player.quick = {{port1, port2: {{postMessage() {{
        const arrive = () => port1.onmessage();
        if (hold) late.push(arrive);
        else setTimeout(arrive);
      }}}}}};
      let ended = false;
      const run = player.run().then(() => {{ ended = true; }}), rounds = [];
      for (let round = 0; round < 3; round++) {{
        hold = true;
        await until(() => late.length);                  // it sleeps after a frame
        player.hear({{type: "pause", on: true}});         // which this ends
        await until(() => player.paused && player.wake);
        late.splice(0).forEach(arrive => arrive());
        hold = false;
        const {{frame}} = player;
        player.hear({{type: "pause", on: false}});
        await until(() => player.frame > frame + 3, 3).then(() => rounds.push("plays"),
          () => rounds.push("stands still"));
      }}
      // It is told to end while it makes a new history, and nobody sleeps there.
      player.hear({{type: "pause", on: true}});
      await until(() => player.paused && player.wake, 3).catch(() => 0);
      await sleep(300);              // or the page still waits for news of the last one
      player.back.stop = async () => {{
        player.over = true;
        player.wake?.();
        return [];
      }};
      Object.assign(player, {{rewinding: true, lost: true, nextHistory: 0}});
      player.wake?.();
      await until(() => ended, 3).catch(() => 0);
      return [rounds, ended];
    """)
    assert result == [["plays"] * 3, True]


@pytest.mark.parametrize("game", ["delve", "libbet"])
def test_many_quick_pauses(page, game):
    result = page.js(f"""
      const game = await start("{game}");
      await game.frames(30);
      for (let i = 0; i < 80; i++) {{
        game.send("pause", {{on: true}});
        await until(() => game.status.paused, 5);
        await sleep(i % 4 * 5);
        game.send("pause", {{on: false}});
        await until(() => !game.status.paused, 5);
        await game.frames(1 + i % 5);
        await sleep(i % 7);
      }}
      return await game.close();
    """)
    assert result is None


def test_the_sound_is_whole_and_comes_in_time(page):
    """The same samples as from an emulator that does nothing else, although states and
    pictures are made in between, and never so late that a loudspeaker runs dry. The
    loudspeaker itself, which is no part of the machine, settles in the first frames."""
    result = page.js("""
      const game = await start("tobu-tobu-girl-deluxe");
      await until(() => game.sounds.length >= 230);
      const sounds = game.sounds.slice(0, 230), {rate} = sounds[0];
      await game.close();
      const wasm = await (await fetch("/web/play/cores/dingbat.wasm")).arrayBuffer();
      const alone = new parts.core.Core(await WebAssembly.compile(wasm), "GB");
      const url = "/web/play/games/tobu-tobu-girl-deluxe/game.gb";
      const data = new Uint8Array(await (await fetch(url)).arrayBuffer());
      alone.room(data.length).set(data);
      alone.start(null, 0);
      let same = 0, loud = 0;
      for (const [at, {samples}] of sounds.entries()) {
        alone.run({held: 0, touch: -1, clock: 0}, true);
        const sound = alone.sound(), here = new Int16Array(samples.buffer, 8);
        same += at >= 10 && alike(sound, here);
        loud = Math.max(loud, ...sound);
      }
      // Samples that are there, less those that were played since the first came.
      let made = 0, least = Infinity;
      for (const {at, samples} of sounds) {
        least = Math.min(least, 1000 * made / rate - (at - sounds[0].at));
        made += samples.length;
      }
      return {rate, same, loud, late: -least, seconds: made / rate};
    """)
    assert result["same"] == 220 and result["loud"] > 1000
    assert result["rate"] == 32768 and 3.8 < result["seconds"] < 3.9
    assert result["late"] < 60  # the page keeps that much ready


def test_a_new_way_from_an_older_frame(page):
    """The old way is kept as a moment if it was long, and so is the game before a
    restart. A moment comes back exactly."""
    result = page.js(f"""
      const game = await start({{file: {file(GAME)}}});
      await game.press("a");
      const early = game.last.frame, first = game.last.sum;
      await game.press("a");
      game.send("speed", {{value: 4}});
      await game.frames(700);
      game.send("speed", {{value: 1}});
      await game.press("a");
      await game.pause();
      const far = game.last;
      game.send("seek", {{frame: early}});
      await until(() => game.last.frame === early);
      const there = game.last.sum, asked = game.moments.length;
      game.send("pause", {{on: false}});
      await until(() => game.moments.length === 1);
      await game.press("b");
      const other = game.last.sum, {{newest}} = game.status;
      const [{{n, auto}}] = game.moments;
      game.send("moment", {{do: "load", n}});
      await until(() => game.last.sum === far.sum);
      game.send("restart");
      await until(() => game.moments.length === 2);
      await game.press("b");
      game.send("moment", {{do: "save"}});
      await until(() => game.moments.length === 3);
      game.send("moment", {{do: "delete", n}});
      await until(() => game.moments.length === 2);
      const kinds = game.moments.map(({{auto}}) => auto);
      const pictures = game.moments.map(({{picture}}) => picture.slice(0, 22));
      await game.close();
      return {{first, there, other, far: far.sum, asked, auto, kinds, pictures, newest,
        early, notes: game.notes}};
    """)
    assert result["first"] == result["there"] == result["other"] != result["far"]
    assert result["asked"] == 0 and result["auto"]
    assert result["newest"] < result["early"] + 60  # the old way is gone
    assert result["kinds"] == [True, False]
    assert result["pictures"] == ["data:image/png;base64,"] * 2
    assert "The point you came from is kept as a moment." in result["notes"]
    assert any("before your last save" in note for note in result["notes"])


@pytest.mark.parametrize("game", ["libbet", "infinity", "noonlight-paradox"])
def test_a_restart_in_a_pause_shows_the_game(page, game):
    """The first picture with something on it. The game stays paused at its start."""
    result = page.js(f"""
      const game = await start("{game}"), {{onmessage}} = game.channel;
      let colours = 0;
      game.channel.onmessage = message => {{
        if (message instanceof ArrayBuffer && new Uint8Array(message)[0] === 1)
          colours = new Set(new Uint32Array(message, 12)).size;
        onmessage(message);
      }};
      await game.frames(60);
      const restart = async () => {{
        const {{length}} = game.moments;
        game.send("restart");
        await until(() => game.moments.length > length);
        await sleep(300);
      }};
      await game.pause();
      await restart();
      const shown = colours, {{frame}} = game.last, {{paused}} = game.status;
      await sleep(300);
      const still = game.last.frame === frame;
      game.send("pause", {{on: false}});
      await game.frames(3);
      const played = game.last.frame - frame;
      await game.close();
      return [shown > 1, paused, still, played < 60];
    """)
    assert result == [True] * 4


def test_the_history_forgets_the_oldest_and_nothing_else(page):
    result = page.js("""
      const size = 65536, spacing = 15, states = new Map();
      const past = new parts.history.History(400_000, 1e9);
      const machine = crypto.getRandomValues(new Uint8Array(size));
      let answer;
      for (let frame = 0; frame < 200 * spacing; frame += spacing) {
        crypto.getRandomValues(machine.subarray(frame, frame + 5000));
        states.set(frame, machine.slice());
        answer = await past.add(frame, machine.slice().buffer, size, false);
      }
      let right = 0, count = 0;
      for (let frame = 199 * spacing; frame >= answer.oldest; frame -= 7) {
        const found = await past.reach(frame), want = states.get(found.frame);
        count++;
        right += found.frame <= frame && frame - found.frame <= spacing
          && alike(found.state, want);
      }
      return {right, count, oldest: answer.oldest, bytes: answer.bytes};
    """)
    assert result["oldest"] > 0 and result["bytes"] <= 400_000
    assert result["right"] == result["count"] > 50


# --- What is kept ---------------------------------------------------------------------


def test_a_save_and_the_place_outlast_a_closed_tab(page):
    """Also if the browser has no time to do anything at the end."""
    page.js(f"""
      window.game = await start({{file: {file(GAME)}}});
      const {{id}} = (await engine.games()).find(({{own}}) => own);
      await engine.remember(id, true);
      for (let i = 0; i < 3; i++) await game.press("a");
      await until(async () => (await store.read("saves", id))?.data[0] === 3, 3);
      const {{frame}} = game.last;
      await until(async () => (await store.read("places", id))?.frame >= frame, 3);
      return 1;
    """)
    frame = page.js("game.last.frame")
    visit(page)
    result = page.js("""
      const [entry] = (await engine.games()).filter(({own}) => own);
      const game = await start(entry.id), {resumed} = game.ready;
      const {frame, sum} = await until(() => game.last) ?? game.last;
      await game.press("b");
      const {notes} = game;
      game.send("restart");
      await until(() => game.moments.length);
      await game.press("b");
      const again = game.last.sum;
      await game.close();
      const save = await savedBy(entry.id);
      return {...entry, cover: entry.cover.slice(0, 10), resumed, frame, sum, again,
        notes, count: save[0], size: save.length};
    """)
    assert result["resumed"] and result["notes"] == []
    assert abs(result["frame"] - frame) < 130  # two seconds
    assert result["sum"] == result["again"]  # the save alone gives the same count
    assert (result["count"], result["size"]) == (3, 8192)
    assert (result["title"], result["system"]) == ("Counter", "GB")
    assert result["kept"] and not result["needs_file"]
    assert (result["bytes"], result["cover"]) == (len(GAME), "data:image")


def test_leaving_the_page_saves_what_was_just_done(page):
    page.js(f"""
      window.game = await start({{file: {file(GAME)}}});
      await game.press("a");
      await sleep(1200);
      game.send("keys", {{held: ["a"]}});
      await game.frames(3);
      dispatchEvent(new Event("pagehide"));
      window.frame = game.last.frame;
      return 1;
    """)
    result = page.js("""
      const {id} = (await engine.games()).find(({own}) => own);
      await until(async () => (await store.read("saves", id))?.data[0] === 2, 0.4);
      await until(async () => (await store.read("places", id)).frame >= frame, 0.4);
      return true;
    """)
    assert result


def test_the_newest_point_is_kept_when_the_page_is_closed_far_before_it(page):
    """Somebody went back to look at something, and closes the page there. That point is
    a moment then, only one, and also if there was no time to pack it."""
    page.js(f"""
      window.game = await start({{file: {file(GAME)}}});
      await game.press("a");
      game.send("speed", {{value: 4}});
      await until(() => game.last.frame > 1400);
      game.send("speed", {{value: 1}});
      await game.press("a");
      await game.pause();
      window.newest = game.last.frame;
      window.leave = async at => {{
        game.send("seek", {{frame: newest - at}});
        await until(() => game.last.frame === newest - at);
        dispatchEvent(new Event("pagehide"));
        dispatchEvent(new Event("pagehide"));
      }};
      await leave(400);        // less than ten seconds: then it is not worth a moment
      await sleep(500);
      window.none = game.moments.length;
      return 1;
    """)
    result = page.js("""
      await leave(1200);
      const {id} = (await engine.games()).find(({own}) => own);
      window.id = id;
      await until(async () => (await store.readAll("moments")).some(({raw}) => !raw));
      const [one, more] = await store.readAll("moments");
      const {length} = await store.read("states", [id, one.n]);
      game.send("pause", {on: false});       // it goes on from there after all
      await until(() => game.notes.some(note => note.startsWith("The point you came")));
      await game.frames(20);
      return [none, one.frame === newest, one.auto, !more, length > 100,
        game.moments.length, game.notes.at(-1)];
    """)
    kept = "The point you came from is kept as a moment."
    assert result == [0, True, True, True, True, 1, kept]

    # Now the worker that packs things does not answer, and the page is gone soon.
    asleep = b"""
      new BroadcastChannel("sleep").onmessage = () => {
        DO.pack = () => new Promise(() => {});
      };"""
    swap("history.js", source("history.js") + asleep)
    visit(page)
    page.js(f"""
      window.game = await start({{file: {file(GAME)}}});
      game.send("speed", {{value: 4}});
      await until(() => game.status.newest - game.status.oldest > 900);
      await game.pause();
      window.newest = game.last.frame;
      game.send("seek", {{frame: 0}});
      await until(() => game.last.frame === game.status.oldest);
      new BroadcastChannel("sleep").postMessage(1);
      await sleep(300);
      dispatchEvent(new Event("pagehide"));
      await sleep(60);
      return 1;
    """)
    newest = page.js("newest")
    Files.swapped.clear()
    visit(page)
    result = page.js(f"""
      const before = (await store.readAll("moments")).map(({{raw}}) => !!raw);
      window.game = await start({{file: {file(GAME)}}});
      const moments = () => store.readAll("moments");
      await until(async () => (await moments()).every(({{raw}}) => !raw));
      const {{n, frame, picture}} = game.moments.at(-1);
      game.send("moment", {{do: "load", n}});
      await until(() => game.moments.length === 2 && game.last.frame > 10);
      await game.frames(20);
      await game.close();
      return [before, frame, picture.slice(0, 10)];
    """)
    assert result == [[False, True], newest, "data:image"]


def test_only_whole_saves_are_stored(page):
    """The memory of a cartridge while a game writes it bit by bit. The times are those
    of the game, which stands still during a pause."""
    result = page.js("""
      const memory = value => new Uint8Array(512).fill(value), kept = [];
      const note = async () => {
        const save = await store.read("saves", "x");
        kept.push(save ? [save, ...save.older].map(({data}) => data[0]) : null);
      };
      const one = await parts.saves.SaveMemory.open("x", 500);
      await one.look(memory(255), 0);
      await one.look(memory(0), 100);      // it only found its memory
      await one.look(memory(0), 2000);
      await note();
      await one.look(memory(1), 2100);
      await one.look(memory(1), 2500);     // not quiet for long enough
      await note();
      await one.look(memory(1), 2600);
      await note();
      for (let at = 3000; at <= 33000; at += 200) await one.look(memory(at / 200), at);
      await note();                        // half a minute, and still not complete
      one.wentBack(memory(77));            // in the middle of that
      await one.look(memory(78), 33100);
      await one.look(memory(78), 33200, {place: {data: 0}});
      await note();
      const place = await store.read("places", "x");
      await one.look(memory(2), 33300);
      await one.look(memory(2), 33300, {sure: true});
      await note();
      for (const value of [3, 4, 5]) {
        await one.look(memory(value), 1000 * value + 40000);
        await one.look(memory(value), 1000 * value + 40600);
      }
      one.wentBack(memory(3));
      await one.look(memory(3), 60000);
      await note();
      const clock = new Uint8Array(528).fill(5);
      const two = await parts.saves.SaveMemory.open("x", 500);
      clock[520] = 1;                      // a clock behind the memory
      return {kept, whole: one.holds(memory(5)), older: one.holds(memory(3)),
        clock: two.holds(clock), busy: place.busy, save: place.save};
    """)
    assert result["kept"][:3] == [None, None, [1]]
    assert result["kept"][3:6] == [[1], [1], [2, 1]]
    assert result["kept"][6] == [5, 4, 3, 2]
    assert result["whole"] and result["clock"] and not result["older"]
    assert result["busy"] and result["save"] == 1


def mega_drive() -> bytes:
    """Whenever B is pressed, this game saves two bytes, the second 0.6 seconds after
    the first. Its emulator hands out 702 bytes, as nothing was ever written behind."""
    code = """13fc 0040 00a1 0009  4a39 0020 0001  0c39 0042 0020 0001  6708
      13fc 0042 0020 0001
      13fc 0040 00a1 0003 4e71 4e71  1039 00a1 0003 0200 0010 b200 67e6 1200 4a00 66e0
      5239 0020 0101  243c 0003 e800 5382 66fc  5239 0020 02bd  60c8"""
    rom = bytearray(0x20000)
    rom[:0x100] = struct.pack(">2I", 0xFFFE00, 0x200) + struct.pack(">I", 0x200) * 62
    rom[0x100:0x120] = b"SEGA MEGA DRIVE (C)TEST 2026.JAN"
    rom[0x120:0x180] = b"TWO BYTES".ljust(48) * 2
    rom[0x180:0x18E], rom[0x190:0x1A0] = b"GM 00000000-00", b"J".ljust(16)
    rom[0x1A0:0x1B0] = struct.pack(">4I", 0, 0x1FFFF, 0xFF0000, 0xFFFFFF)
    rom[0x1B0:0x1BC] = b"RA\xf8\x20" + struct.pack(">2I", 0x200001, 0x203FFF)
    rom[0x1F0:0x1F3] = b"JUE"
    program = bytes.fromhex(code)
    rom[0x200 : 0x200 + len(program)] = program
    return bytes(rom)


TWO = f"""
  window.rom = {file(mega_drive(), "two.md")};
  window.id = "{sha(mega_drive())}";
  window.pair = data => [data[0x101], data[0x2bd]];
  window.pairs = async () => {{
    const save = await store.read("saves", id);
    return save ? [save, ...save.older].map(({{data}}) => pair(data)) : [];
  }};
  window.has = async (...wanted) => until(async () =>
    JSON.stringify((await pairs())[0]) === JSON.stringify(wanted));
"""


def test_each_byte_of_a_save_counts(page):
    """The memory of a Mega Drive game has any length, and all of it is the save."""
    result = page.js(f"""{TWO}
      const game = await start({{file: rom}});
      await game.frames(60);
      for (const count of [0, 1, 2]) {{    // what was never written has the value 255
        await game.press("b");
        await has(count, count);
      }}
      await game.close();
      const {{sameButClock: clock, sameToTheEnd: all, sameInBoth: both}} = parts.saves;
      const one = Uint8Array.of(1, 2), longer = Uint8Array.of(1, 2, 255, 255);
      const other = Uint8Array.of(1, 2, 255, 3), long = new Uint8Array(530);
      const later = long.slice().fill(9, 512);
      return [await pairs(), [all(one, longer), all(longer, one), all(one, other),
        all(long, later), clock(long, later), both(one, other), both(other, longer)]];
    """)
    assert result[0] == [[2, 2], [1, 1], [0, 0]]
    assert result[1] == [True, True, False, False, True, True, False]


def test_the_cartridge_of_a_mega_drive_goes_back_with_the_game(page):
    """Its emulator leaves that memory out of its states. So a save was made twice when
    it was played again, and one that was interrupted lost its beginning."""
    result = page.js(f"""{TWO}
      const memory = value => new Uint8Array(702).fill(value), later = 1.7e9;
      const module = await WebAssembly.compileStreaming(
        fetch("/web/play/cores/genesis.wasm"));
      const core = new parts.core.Core(module, "MD");
      core.room(rom.size).set(new Uint8Array(await rom.arrayBuffer()));
      core.start(memory(5), later);
      const five = core.state().slice();
      core.start(null, later);
      const none = core.state().slice(), last = () => core.battery()[600];
      const seen = [last()];
      core.load(five);
      seen.push(last());
      core.load(none);
      seen.push(last());
      core.load(five.subarray(0, -710));    // one from before, without that memory
      seen.push(last());

      let game = await start({{file: rom}});
      await game.frames(60);
      for (const count of [0, 1]) {{
        await game.press("b");
        await has(count, count);
      }}
      const {{frame}} = game.last;
      await game.press("b");
      await has(2, 2);
      game.send("seek", {{frame}});
      await until(() => game.last.frame === frame);
      game.send("pause", {{on: false}});
      await game.press("b");
      await game.frames(150);
      seen.push(await pairs());
      await game.press("b");
      await game.close();                 // between the two bytes
      seen.push(await pairs());
      game = await start({{file: rom}});
      await has(3, 3);
      await game.close();
      return [...seen, await pairs()];
    """)
    before = [[2, 2], [1, 1], [0, 0]]
    assert result == [255, 5, 255, 255, before, before, [[3, 3], *before]]


def test_what_was_stored_of_a_mega_drive_game_before_still_opens(page):
    """The save lacks its end, and the places do not have the cartridge's memory."""
    result = page.js(f"""{TWO}
      let game = await start({{file: rom}});
      await game.frames(60);
      for (const count of [0, 1, 2]) {{
        await game.press("b");
        await has(count, count);
      }}
      game.send("moment", {{do: "save"}});
      await until(() => game.moments.length);
      await game.close();
      const save = await store.read("saves", id);
      const place = await store.read("places", id);
      const state = await store.read("states", [id, 1]);
      save.data[0x2bd] = 1;
      await store.write("saves", id, save);
      const old = place.data.slice(0, -710);
      await store.write("places", id, {{...place, data: old}});
      const packed = new Blob([old]).stream()
        .pipeThrough(new CompressionStream("gzip"));
      await store.write("states", [id, 1],
        new Uint8Array(await new Response(packed).arrayBuffer()));
      game = await start({{file: rom}});
      const {{resumed}} = game.ready;
      await game.frames(150);
      const before = await pairs();
      game.send("moment", {{do: "load", n: 1}});
      await game.frames(30);
      await game.press("b");
      await has(3, 2);
      await game.close();
      return [place.raw, state.length > 0, resumed, before, await pairs(), game.notes];
    """)
    before = [[2, 1], [1, 1], [0, 0]]
    assert result == [True, True, True, before, [[3, 2], *before], []]


def test_a_save_is_whole_when_the_chip_rests_too(page):
    """And if the chip never rests, when nothing has changed for 30 seconds."""
    result = page.js("""
      const memory = value => new Uint8Array(512).fill(value), times = [];
      const one = await parts.saves.SaveMemory.open("x", 1500);
      let at = 0;
      const until = async (value, chip) => {
        const begun = at;
        while (!await one.look(memory(value), at, {chip: chip(at - begun)})) at += 100;
        times.push(at - begun);
      };
      await one.look(memory(9), at, {chip: 5});
      await until(1, () => 5);
      await until(2, time => Math.min(time, 13000));  // it writes the same for so long
      await until(3, time => time);
      one.wentBack(memory(1));
      await one.look(memory(1), at += 100, {chip: 77});
      return [times, (await store.read("saves", "x")).data[0]];
    """)
    assert result == [[1500, 14500, 30000], 3]


def test_a_game_that_never_stops_writing_keeps_its_save(page):
    """It uses the memory for other things, too. Going back must not bring back a save
    from long ago, and the last whole one is still there."""
    result = page.js("""
      const memory = (save, noise) =>
        new Uint8Array(512).fill(save, 0, 500).fill(noise, 500);
      const one = await parts.saves.SaveMemory.open("x", 500);
      await one.look(memory(1, 0), 0);
      await one.look(memory(2, 0), 100);
      await one.look(memory(2, 0), 1000);
      let at = 2000;
      const write = async (value, time) => {
        for (const end = at + time; at < end; at += 250)
          await one.look(memory(value, at / 250), at);
      };
      const kept = async () => {
        const save = await store.read("saves", "x");
        return [save, ...save.older].map(({data, complete}) => [data[0], complete]);
      };
      await write(9, 70000);
      const long = await kept();
      one.wentBack(memory(8, 1));
      await write(8, 3000);
      const back = await kept();
      await one.look(memory(7, 1), at);
      await one.look(memory(7, 1), at + 500);
      return [long, back, await kept(),
        (await engine.saves("x")).map(({unfinished}) => unfinished)];
    """)
    assert result[0] == [[9, False], [2, True]]
    assert result[1] == [[8, False], [2, True]]
    assert result[2] == [[7, True], [2, True]]
    assert result[3] == [False, False]


def slow_saver() -> bytes:
    """Whenever A is pressed, this game saves 120 bytes for two seconds, one in each
    picture. All of them are the number of the save, which is also the palette."""
    code = bytearray()
    labels: dict[str, int] = {}
    jumps: list[tuple[int, str]] = []

    def add(text: str) -> None:
        for word in text.split():
            if word[0] == ":":
                labels[word[1:]] = len(code)
            elif word[0] == ">":
                jumps.append((len(code), word[1:]))
                code.append(0)
            else:
                code.extend(bytes.fromhex(word))

    # C: was A held before? D: the number of the save. E: how much of it is left.
    add("f3 3e0a ea0000 0e00 1e00 fa00a0 57 :loop f044 fe90 20 >loop")
    add("7b b7 28 >idle 26a0 6b 2d 72 1d 18 >show")
    add(":idle 3e10 e000 f000 f000 2f e601 b9 28 >show 4f b7 28 >show 14 1e78")
    add(":show 7a e047 :wait f044 fe90 28 >wait 18 >loop")
    for at, name in jumps:
        code[at] = (labels[name] - at - 1) & 255
    rom = bytearray(GAME)
    rom[0x134:0x13F] = b"SLOW SAVER\0"
    rom[0x14D] = -sum(byte + 1 for byte in rom[0x134:0x14D]) & 255
    rom[0x150:0x1D0] = code + bytes(0x80 - len(code))
    return bytes(rom)


def crc16(data: bytes) -> int:
    total = 0xFFFF
    for byte in data:
        total ^= byte
        for _ in range(8):
            total = total >> 1 ^ (0xA001 if total & 1 else 0)
    return total


def ds_saver() -> bytes:
    """Whenever A is pressed, this DS game saves for 200 pictures, one byte in each. The
    first two are the number of the save: byte 0 is written first and byte 1 last. In
    between it writes 55h, which from the second save on is there already."""
    code = bytes.fromhex(
        # the slot belongs to this processor; ask what chip it is
        "0143a0e3 1a5e84e2 020c84e2 b410d0e1 021bc1e3 b410c0e1 9f00a0e3 350000eb"
        "370000eb"
        # read byte 0, the number of the last save
        "0300a0e3 320000eb 0000a0e3 300000eb 0000a0e3 2e0000eb 0000a0e3 2c0000eb"
        "2e0000eb b260d5e1 ff6006e2 ff0056e3 0060a003 0070a0e3 0180a0e3"
        # wait for the next picture
        "b600d4e1 c00050e3 fcffff1a b600d4e1 c00050e3 fcffff0a"
        # in the middle of a save? If not, begin one if A was pressed
        "000057e3 0700001a 010c84e2 b003d0e1 010000e2 0010d8e1 0080a0e1 f1ffff0a"
        "016086e2 c870a0e3"
        # which byte comes now, and what is written there
        "017047e2 0790a0e1 55a0a0e3 c70057e3 0090a003 00005713 06a0a001 000057e3"
        "0190a003"
        # permit writing, then write: 0Ah, the address, the byte
        "0600a0e3 0d0000eb 0a00a0e3 080000eb 0000a0e3 060000eb 0000a0e3 040000eb"
        "0900a0e1 020000eb 0a00a0e1 030000eb d9ffffea"
        # send a byte to the chip, and wait until it has it
        "0a1aa0e3 401081e3 000000ea 0a1aa0e3 b010c5e1 b200c5e1 b010d5e1 800011e3"
        "fcffff1a 1eff2fe1"
    )
    rom = bytearray(0x1000)
    rom[0:16] = b"DS SAVER\0\0\0\0SAVE"
    main = 0x02000000
    struct.pack_into("<4I", rom, 0x20, 0x200, main, main, len(code))
    struct.pack_into("<4I", rom, 0x30, 0x800, 0x037F8000, 0x037F8000, 4)
    struct.pack_into("<2I", rom, 0x80, len(rom), 0x200)
    rom[0x200 : 0x200 + len(code)] = code
    struct.pack_into("<I", rom, 0x800, 0xEAFFFFFE)  # the other processor does nothing
    struct.pack_into("<H", rom, 0x15E, crc16(rom[:0x15E]))
    return bytes(rom)


SLOW = slow_saver()
SAVER = f"""
  window.file = {file(SLOW, "slow.gb")};
  window.id = "{sha(SLOW)}";
  /* The numbers of the saves, the newest first. A half one is told by its two ends. */
  window.kept = async () => {{
    const save = await store.read("saves", id);
    const name = ({{data, complete}}) =>
      data[0] === data[119] && complete ? data[0] : [data[119], data[0], complete];
    return save ? [save, ...save.older].map(name) : [];
  }};
  window.saved = async count => until(async () => (await kept())[0] === count);
  window.speed = value => game.send("speed", {{value}});
  window.tap = async then => {{
    speed(1);                            // or a single picture is the whole press
    await until(() => game.status.speed === 1);
    await game.press("a");
    speed(then);
  }};
  /* Begin a save, and stop in the middle of it. */
  window.half = async (then = 1) => {{
    await tap(then);
    await game.frames(40);
    return game.last.frame;
  }};
"""


def test_half_a_save_never_replaces_a_whole_one(page):
    """The way in which a tester has lost one: go back into the middle of saving, play
    on for a while, then switch off or leave. Also with a moment, and at each speed."""
    page.js(f"""{SAVER}
      window.game = await start({{file}});
      await tap(4);
      await saved(1);
      return 1;
    """)
    result = page.js("""
      const found = [];
      for (const [at, value] of [1, 2, 4].entries()) {
        const middle = await half(value), {length} = game.moments;
        game.send("moment", {do: "save"});
        await until(() => game.moments.length > length);
        const {n} = game.moments.at(-1);
        found.push(await kept());
        speed(4);
        await saved(at + 2);
        game.send("seek", {frame: middle});
        await until(() => game.last.frame === middle);
        speed(value);
        game.send("pause", {on: false});
        await game.frames(40);
        const before = game.last.sum;
        game.send("restart");
        await game.frames(20);
        found.push(await kept(), before === game.last.sum);
        game.send("moment", {do: "load", n});
        await game.frames(40);
        game.send("restart");              // and once more in the middle
        await game.frames(20);
        found.push(await kept());
      }
      return found;
    """)
    assert result == [
        *([1], [2, 1], True, [2, 1]),
        *([2, 1], [3, 2, 1], True, [3, 2, 1]),
        *([3, 2, 1], [4, 3, 2, 1], True, [4, 3, 2, 1]),
    ]


def test_the_ai_waits_until_the_game_has_saved(page):
    """Nothing is stored while it plays, so it would leave half a save behind."""
    result = page.js(f"""{SAVER}
      window.game = await start({{file}});
      await half();
      game.send("ai", {{on: true}});
      await until(() => game.notes.length || game.status.ai);
      const found = [game.notes.at(-1), !!game.status.ai];
      await saved(1);
      game.send("ai", {{on: true}});
      await until(() => game.status.ai);
      const {{sum}} = game.last;
      let since = null;                    // it takes some of its mistakes back
      await until(() => {{
        const {{frame, back, sum: now}} = game.last;
        if (back || now === sum) since = null;
        else since ??= frame;
        return since !== null && frame > since + 10;
      }}, 40);
      game.send("keys", {{held: ["b"]}});
      await until(() => !game.status.ai);
      await game.frames(5);
      found.push(game.notes.at(-1), await kept());
      await game.close();
      return found;
    """)
    assert "The game is saving just now" in result[0] and not result[1]
    assert "What the AI has saved in the game is not kept" in result[2]
    assert "Where you were before is under Moments." in result[2]
    assert result[3] == [1]


def test_a_ds_game_that_writes_the_same_again_has_not_finished(page):
    """In the middle of its save the memory does not change for more than three seconds.
    Only the chip that holds it tells that the game still writes."""
    game = ds_saver()
    page.js(f"""
      window.file = {file(game, "saver.nds")};
      window.id = "{sha(game)}";
      window.found = new Set();            // everything that was ever stored
      window.kept = async () => {{
        const save = await store.read("saves", id);
        const all = save ? [save, ...save.older] : [];
        for (const {{data, complete}} of all)
          found.add(`${{data[0]}} ${{data[1]}} ${{complete}}`);
        return all.map(({{data}}) => data[1]);
      }};
      window.saved = count => until(async () => (await kept())[0] === count);
      window.game = await start({{file}});
      await game.frames(20);
      await game.press("a");
      await saved(1);
      await game.press("a");
      await game.frames(30);
      window.middle = game.last.frame;
      await kept();
      await saved(2);
      return 1;
    """)
    result = page.js("""
      const seen = [await kept()];
      game.send("seek", {frame: middle});
      await until(() => game.last.frame === middle);
      game.send("pause", {on: false});
      await game.frames(40);
      game.send("restart");
      await game.frames(20);
      seen.push(await kept());
      await game.press("a");
      await game.frames(30);
      await game.close();                  // in the middle once more
      seen.push(await kept());
      window.game = await start({file});
      await saved(3);
      seen.push(await kept());
      await game.close();
      return [seen, [...found].sort(), game.notes];
    """)
    whole = ["1 1 true", "2 2 true", "3 3 true"]
    assert result == [[[2, 1], [2, 1], [2, 1], [3, 2, 1]], whole, []]


def test_a_save_goes_on_where_it_was_interrupted(page):
    """By closing the game, by another tab and by hiding the page."""
    page.js(f"""{SAVER}
      window.game = await start({{file}});
      await half();
      game.send("pause", {{on: true}});
      dispatchEvent(new Event("pagehide"));
      await sleep(200);
      window.first = await kept();
      return 1;
    """)
    first = page.js("return first")
    visit(page)
    result = page.js(f"""{SAVER}
      window.game = await start({{file}});
      const found = [await kept(), game.ready.resumed];
      speed(4);
      await saved(1);
      speed(1);
      await half();
      await game.close();
      found.push(await kept());
      window.game = await start({{file}});
      await game.frames(30);
      const other = game;
      window.game = await start({{file}});   // as another tab does it
      found.push(await kept(), !!other.closed);
      speed(4);
      await saved(2);
      await half();
      speed(1);
      await until(() => game.status.speed === 1);
      await game.close();
      window.game = await start({{file}});
      found.push(await kept(), game.notes);
      return found;
    """)
    assert first == []
    assert result == [[], True, [1], [1], True, [2, 1], []]


def test_a_save_is_kept_if_the_page_has_no_time_to_say_goodbye(page):
    """A browser may end the page and its workers before they hear of it."""
    goodbye = b'this.send({type: "hide"})'
    assert source("client.js").count(goodbye) == 2
    swap("client.js", source("client.js").replace(goodbye, b"0"))
    for number, wait in enumerate((60, 100, 200, 300, 400)):
        visit(page)
        page.js(f"""{STORED}
          window.game = await start({{file: {file(GAME)}}});
          await game.frames(3);
          game.send("keys", {{held: ["a"]}});
          await sleep({wait});
          return 1;
        """)
        visit(page)
        result = page.js(f"""{STORED}
          const game = await start({{file: {file(GAME)}}});
          await game.close();
          return [await stored(), game.ready.resumed, game.notes];
        """)
        assert result == [number + 1, True, []], wait


def test_a_place_that_is_ahead_of_its_save_brings_it(page):
    """The page was gone after the place was stored, and before the save was. But a save
    that is put in after that is newer."""
    result = page.js(f"""{STORED}
      const id = "{sha(GAME)}", play = () => start({{file: {file(GAME)}}});
      const lose = async () => {{       // the last save never arrived
        window.game = await play();
        const before = await store.read("saves", id);
        await game.press("a");
        await game.close();
        await store.write("saves", id, before);
      }};
      window.game = await play();
      await game.press("a");
      await game.close();
      await lose();
      const found = [(await store.read("saves", id)).data[0]];
      window.game = await play();
      await game.frames(60);
      found.push((await savedBy(id))[0], game.notes.length, game.ready.resumed);
      await game.close();
      await lose();
      await engine.importSave(id, new Blob([new Uint8Array(8192).fill(9)]));
      window.game = await play();
      await game.frames(60);
      await game.close();
      found.push((await savedBy(id))[0], game.ready.resumed);
      await lose();
      await engine.restoreSave(id, 1);
      window.game = await play();
      await game.frames(60);
      await game.close();
      found.push((await savedBy(id))[0], game.ready.resumed);
      return found;
    """)
    assert result == [1, 2, 0, True, 9, False, 2, False]


def test_an_older_save_can_be_put_back(page):
    """While the game runs, with the message for that, and while it does not."""
    result = page.js(f"""{SAVER}
      window.game = await start({{file}});
      for (const count of [1, 2, 3]) {{
        await tap(4);
        await saved(count);
      }}
      const {{length}} = game.moments, found = [], sums = [game.last.sum];
      game.send("restore", {{n: 1}});
      await until(() => game.moments.length > length);
      await game.frames(20);
      found.push(await kept());
      sums.push(game.last.sum);
      await engine.restoreSave(id, 1);
      await game.frames(40);
      found.push(await kept());
      sums.push(game.last.sum);
      await half();                        // not finished, so it does not count
      game.send("restore", {{n: 2}});
      await game.frames(40);
      found.push(await kept());
      await game.close();
      await engine.restoreSave(id, 2);
      found.push(await kept());
      const no = await engine.restoreSave(id, 7).catch(({{message}}) => message);
      window.game = await start({{file}});
      await game.frames(10);
      const list = await engine.saves(id);
      return {{found, sums, last: game.last.sum, no,
        times: list.map(({{when}}) => !!when),
        unfinished: list.some(({{unfinished}}) => unfinished)}};
    """)
    assert result["found"] == [[2, 3, 1], [3, 2, 1], [1, 3, 2], [2, 1, 3]]
    three, two, again = result["sums"]
    assert three == again != two == result["last"]
    assert "no longer there" in result["no"]
    assert result["times"] == [True] * 3 and not result["unfinished"]


def test_the_save_that_was_chosen_is_put_back_also_if_there_is_a_newer_one(page):
    """The list on the page is from before the game has saved again."""
    result = page.js(f"""
      const file = {file(GAME)}, id = "{sha(GAME)}";
      const game = await start({{file}});
      const all = async () => {{
        const save = await store.read("saves", id);
        return save ? [save, ...save.older].map(({{data}}) => data[0]) : [];
      }};
      const saves = async () => {{
        const before = (await all())[0] ?? 0;
        await game.press("a");
        await until(async () => (await all())[0] === before + 1);
      }};
      await saves();
      await saves();
      await saves();
      const list = await engine.saves(id), found = [];
      await saves();
      const {{length}} = game.moments;
      game.send("restore", {{n: 1, when: list[1].when}});
      await until(() => game.moments.length > length);
      await game.frames(20);
      found.push(await all());
      const old = await engine.exportSave(id, 1, list[0].when);
      found.push(new Uint8Array(await old.arrayBuffer())[0]);
      const {{frame}} = game.last;
      game.send("restore", {{n: 1, when: "2020-01-01T00:00:00.000Z"}});
      await until(() => game.notes.length);
      const gone = await engine.exportSave(id, 1, "2020").catch(() => "gone");
      found.push(await all(), game.notes, gone);
      await game.close();
      await engine.restoreSave(id, 3, list[2].when);
      return [...found, await all()];
    """)
    words = (
        "This save is no longer in the list. Open Moments again to see the newest ones."
    )
    assert result == [[2, 4, 3, 1], 3, [2, 4, 3, 1], [words], "gone", [1, 2, 4, 3]]


STORED = """
  window.id = "%s";
  window.stored = async () => (await store.read("saves", id))?.data[0];
""" % sha(GAME)


def test_saves_do_not_wait_for_the_worker_of_the_history(page):
    """That worker ends without a word. The game saves as before, another worker comes,
    and going back is exact again. At the end nobody waits for one that is gone."""
    dead = source("history.js") + b"\nsetTimeout(() => self.close(), 1000);"
    helper = source("helper.js")
    assert b"TICK = 500" in helper  # it is given up sooner here
    swap("helper.js", helper.replace(b"TICK = 500", b"TICK = 400"))
    swap("history.js", dead, source("history.js"))
    result = page.js(f"""{STORED}
      const file = {file(GAME)}, game = await start({{file}});
      await game.press("a");
      await sleep(2300);                 // now the place waits to be packed
      const begun = performance.now();
      await game.press("a");
      await until(async () => await stored() === 2);
      const time = performance.now() - begun;
      await until(() => game.notes.length && game.status.oldest);
      const {{oldest}} = game.status;
      await game.press("a");
      game.send("speed", {{value: 2}});   // of this nothing is kept ready
      await game.frames(100);
      game.send("speed", {{value: 1}});
      await game.frames(20);
      const {{frame}} = game.last;
      game.send("rewind", {{on: true}});
      await until(() => game.last.back && game.last.frame < frame - 90);
      game.send("rewind", {{on: false}});
      await until(() => !game.last.back);
      const back = game.pictures
        .filter(({{back, frame}}) => back && game.seen.has(frame));
      const right = back.filter(({{frame, sum}}) => game.seen.get(frame) === sum);
      await game.close();
      return {{time, notes: game.notes, oldest, back: back.length, right: right.length,
        frame, error: game.error}};
    """)
    assert result["time"] < 1500
    assert "The way back was lost" in result["notes"][0]
    assert 0 < result["oldest"] <= result["frame"]
    assert result["right"] == result["back"] >= 45

    swap("history.js", dead)  # and now it never works
    result = page.js(f"""
      const file = {file(GAME)}, game = await start({{file}});
      await sleep(1300);
      await game.press("a");
      const begun = performance.now(), {{sum, frame}} = game.last;
      const left = await game.close(), time = performance.now() - begun;
      const again = await start({{file}});
      await until(() => again.last);
      const {{resumed}} = again.ready, same = again.last.sum === sum;
      await again.close();
      return {{time, left, count: await stored(), resumed, same, notes: again.notes,
        from: again.last.frame - frame}};
    """)
    assert result["time"] < 3500 and result["left"] is None
    assert (result["count"], result["resumed"], result["same"]) == (4, True, True)
    assert not any("newer than" in note for note in result["notes"])


def fill(page: Page, full: bool) -> None:
    """Whether there is no room for this site, for the page and all workers."""
    code = source("store.js").decode()
    head = "async function change(names, mode, act, options) {\n"
    assert head in code
    error = 'explained(new DOMException("", "QuotaExceededError"))'
    code = code.replace(head, f"{head}if (full && mode === 'readwrite') throw {error};")
    code += f"""
      let full = {json.dumps(full)};
      new BroadcastChannel("full").onmessage = event => {{ full = event.data; }};
    """
    swap("store.js", code.encode())
    page.js(f"new BroadcastChannel('full').postMessage({json.dumps(full)}); 1")


def test_a_save_that_cannot_be_stored_is_told_and_not_lost(page):
    fill(page, False)
    visit(page)
    page.js(f"""{STORED}
      window.file = {file(GAME)};
      window.game = await start({{file}});
      await game.press("a");
      await until(async () => await stored() === 1);
      return 1;
    """)
    fill(page, True)
    result = page.js("""
      await game.press("a");
      await until(() => game.alarms.length);
      const [out] = await savedBy(id), list = await engine.saves(id);
      const before = game.last.sum;
      game.send("restart");              // from what the machine has saved
      await game.press("b");
      const after = game.last.sum;
      await game.press("a");
      await sleep(700);
      const left = await game.close(), {alarms, notes} = game;   // still full
      const [kept] = await savedBy(id);
      window.game = await start({file});
      await game.press("b");
      return {out, times: list.map(({when}) => typeof when), alarms, notes, left, kept,
        same: before === after, stored: await stored()};
    """)
    assert (result["out"], result["kept"], result["stored"]) == (2, 3, 1)
    assert result["times"] == ["object", "string"]
    assert len(result["alarms"]) == 1 and "no room left" in result["alarms"][0]
    assert not any("before your last save" in note for note in result["notes"])
    assert result["same"] and "could not be stored" in result["left"]
    fill(page, False)
    result = page.js("""
      await until(async () => await stored() === 3);
      await until(() => game.notes.includes("Your save in the game is stored now."));
      await game.press("a");
      const left = await game.close(), list = await engine.saves(id), old = [];
      for (const {n} of list) {
        const save = await engine.exportSave(id, n);
        old.push(new Uint8Array(await save.arrayBuffer())[0]);
      }
      const none = await engine.exportSave(id, list.length);
      return {left, old, none, times: list.map(({when}) => typeof when)};
    """)
    assert result == {
        "left": None,
        "old": [4, 3, 1],
        "none": None,
        "times": ["string"] * 3,
    }


def test_a_moment_that_cannot_be_stored_is_not_called_kept(page):
    fill(page, False)
    visit(page)
    page.js(f"""
      window.game = await start({{file: {file(GAME)}}});
      game.send("moment", {{do: "save"}});
      await until(() => game.notes.length);
      game.send("speed", {{value: 4}});
      await until(() => game.last.frame > 800);
      game.send("speed", {{value: 1}});
      return 1;
    """)
    fill(page, True)
    result = page.js("""
      game.send("moment", {do: "save"});
      game.send("moment", {do: "save"});
      await until(() => game.notes.length > 2);
      game.send("seek", {frame: 60});
      await until(() => game.last.frame === 60);
      game.send("pause", {on: false});
      await until(() => game.notes.some(note => note.startsWith("The point you came")));
      const {notes, moments} = game;
      await game.close();
      return [notes.filter(note => !note.startsWith("Something")), moments.length];
    """)
    why = "could not be kept: there is no room left for this site on this device."
    assert result == [
        ["Moment kept.", *[f"This moment {why}"] * 2, f"The point you came from {why}"],
        1,
    ]


def test_a_lost_connection_to_the_database_is_made_again(page):
    """Chrome can cut it without a word, and then each use of it fails."""
    result = page.js("""
      const {transaction} = IDBDatabase.prototype, cut = new WeakSet();
      let last = null, times = 0;
      IDBDatabase.prototype.transaction = function (...how) {
        if (cut.has(this)) {
          times++;
          throw new DOMException("The connection is closing.", "InvalidStateError");
        }
        return transaction.apply(last = this, how);
      };
      await store.write("saves", "x", 1);
      cut.add(last);
      await Promise.all([2, 3].map(value => store.write("saves", "x" + value, value)));
      const found = [await store.readAll("saves"), times];
      IDBDatabase.prototype.transaction = function () {   // and this helps nothing
        times++;
        throw new DOMException("The connection is closing.", "InvalidStateError");
      };
      times = 0;
      const no = await store.read("saves", "x").then(() => "", ({message}) => message);
      IDBDatabase.prototype.transaction = transaction;
      return [...found, no, times, await store.read("saves", "x")];
    """)
    assert result == [[1, 2, 3], 2, "The connection is closing.", 2, 1]


def test_a_database_with_other_stores_can_be_opened(page):
    """A later version adds one. Those that are there must stay."""
    page.js("""await store.write("saves", "x", 7); return 1""")
    code = source("store.js")
    assert b"VERSION = 1;" in code and b'"states"];' in code
    code = code.replace(b"VERSION = 1;", b"VERSION = 2;")
    swap("store.js", code.replace(b'"states"];', b'"states", "new"];'))
    visit(page)
    result = page.js("""
      await store.write("new", "y", 8);
      return [await store.read("saves", "x"), await store.read("new", "y")];
    """)
    assert result == [7, 8]


def test_a_save_and_its_place_are_stored_together_or_the_save_alone(page):
    """A place of a save that is not there would make an older memory a new save."""
    result = page.js("""
      const memory = value => new Uint8Array(512).fill(value), found = [];
      const {put} = IDBObjectStore.prototype;
      let refused = [];
      IDBObjectStore.prototype.put = function (...what) {
        if (refused.includes(this.name)) {
          this.transaction.abort();
          throw new DOMException("", "QuotaExceededError");
        }
        return put.apply(this, what);
      };
      const one = await parts.saves.SaveMemory.open("x", 500);
      one.wentBack(memory(0));
      for (const [value, ...stores] of [[1], [2, "saves"], [3, "places"], [4]]) {
        refused = stores;
        await one.look(memory(value), 1000 * value);
        const worked = await one.look(memory(value), 1000 * value + 1,
          {place: {frame: value}, sure: true}).then(() => true, () => false);
        const {data, number} = await store.read("saves", "x");
        const {frame, save} = await store.read("places", "x");
        found.push([worked, data[0], number, frame, save, !!one.due]);
      }
      IDBObjectStore.prototype.put = put;
      return found;
    """)
    assert result == [
        [True, 1, 1, 1, 1, False],
        [False, 1, 1, 1, 1, True],
        [False, 3, 3, 1, 1, False],  # and the one before was stored at last
        [True, 4, 4, 4, 4, False],
    ]


def test_a_save_that_waits_is_kept_when_another_is_put_in(page):
    """The game was left when nothing could be stored. Now there is room again."""
    fill(page, False)
    visit(page)
    page.js(f"""{STORED}
      window.game = await start({{file: {file(GAME)}}});
      await game.press("a");
      await until(async () => await stored() === 1);
      return 1;
    """)
    fill(page, True)
    left = page.js("""
      await game.press("a");
      await until(() => game.alarms.length);
      return await game.close();
    """)
    assert "could not be stored" in left
    fill(page, False)
    result = page.js("""
      const small = new Blob([new Uint8Array(512)]);
      const refused = await engine.importSave(id, small).then(() => null, () => 1);
      const kept = (await engine.saves(id)).length;
      await engine.importSave(id, new Blob([new Uint8Array(8192).fill(9)]));
      const found = [];
      for (const {n} of await engine.saves(id)) {
        const save = await engine.exportSave(id, n);
        found.push(new Uint8Array(await save.arrayBuffer())[0]);
      }
      return [refused, kept, found];
    """)
    assert result == [1, 2, [9, 2, 1]]


def test_whatever_somebody_does_no_save_is_lost():
    """An invented game is played at random, without a browser: with saves, rewinding,
    leaving, a page that is gone at once and a full disk. More of it, if you like:
    `node tests/play_fuzz.mjs 1000 5000`."""
    node = shutil.which("node")
    if not node:
        pytest.skip("this needs Node")
    version = subprocess.run([node, "-v"], capture_output=True, text=True).stdout
    if int(version[1:].split(".")[0]) < 22:
        pytest.skip("this needs Node 22")
    command = [node, str(ROOT / "tests" / "play_fuzz.mjs"), "1", "25"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=110)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_a_browser_that_does_not_answer_is_told(page):
    player = source("player.js")
    assert b"SLOW = 4000" in player
    swap("player.js", player.replace(b"SLOW = 4000", b"SLOW = 1500"))
    result = page.js(f"""{STORED}
      const game = await start({{file: {file(GAME)}}});
      const asked = indexedDB.open("rewind-tree.play");
      const base = await new Promise(done => {{
        asked.onsuccess = () => done(asked.result);
      }});
      let busy = true;
      const saves = base.transaction("saves", "readwrite").objectStore("saves");
      const hold = () => {{ if (busy) saves.get("").onsuccess = hold; }};
      hold();                            // nobody else can write now
      await game.press("a");
      await until(() => game.alarms.length, 8);
      busy = false;
      await until(async () => await stored() === 1);
      await until(() => game.notes.at(-1).includes("stored now"));
      const {{frame}} = game.last;
      await game.close();
      base.close();
      return [game.alarms.length, frame];
    """)
    assert result[0] == 1 and result[1] > 80  # and the game went on meanwhile


def test_the_place_belongs_to_the_save(page):
    """Somebody leaves just after the game has saved, without closing it. Sometimes the
    page is hidden first."""
    for number, wait in enumerate((0, 100, 200, 300, 400, 450)):
        page.js(f"""{STORED}
          window.game = await start({{file: {file(GAME)}}});
          await until(() => game.last);
          await game.press("a");
          await sleep({wait});
          if ({number % 2}) {{
            game.send("pause", {{on: true}});
            dispatchEvent(new Event("pagehide"));
          }}
          return 1;
        """)
        visit(page)
        assert page.js(f"{STORED} return await stored()") == number + 1, wait
    result = page.js(f"""{STORED}
      const game = await start({{file: {file(GAME)}}});
      await game.close();
      return [game.ready.resumed, game.notes, game.moments.length, await stored()];
    """)
    assert result == [True, [], 0, 6]


def test_a_save_goes_out_and_comes_in(page):
    other = bytes([77]) + bytes(8191)
    result = page.js(f"""
      const file = {file(GAME)}, game = await start({{file}});
      const {{id}} = (await engine.games()).find(({{own}}) => own);
      await game.press("a");
      await game.press("a");
      game.send("moment", {{do: "save"}});
      await until(() => game.moments.length);
      await game.close();
      const byte = async () => (await savedBy(id))[0];
      const before = await byte(), refused = [];
      for (const size of [0, 100, 5000, 32768, 3000000])
        await engine.importSave(id, new Blob([new Uint8Array(size)]))
          .catch(({{message}}) => refused.push(message));
      const still = await byte();
      await engine.importSave(id, {file(other, "other.sav")});
      const after = await byte(), again = await start({{file}});
      await again.press("a");
      const {{resumed}} = again.ready, {{notes, moments}} = again;
      await again.close();
      const last = await byte();
      await engine.forget(id);
      const gone = [await engine.exportSave(id)];
      gone.push((await engine.games()).some(({{own}}) => own));
      for (const name of store.STORES) gone.push((await store.readAll(name)).length);
      return {{before, refused, still, after, last, resumed, notes, gone,
        moments: moments.map(({{auto}}) => auto)}};
    """)
    assert (result["before"], result["still"], result["after"]) == (2, 2, 77)
    assert len(result["refused"]) == 5 and "32 KB" in result["refused"][3]
    assert result["last"] == 78
    assert not result["resumed"] and "newer than the place" in result["notes"][0]
    assert result["moments"] == [False, True]  # the visitor's own is still there
    assert result["gone"] == [None, False] + [0] * 6


def test_a_save_of_a_mega_drive_game_comes_in_with_any_length(page):
    """Other emulators write the whole memory, and this one leaves out its end."""
    result = page.js(f"""{TWO}
      let game = await start({{file: rom}});
      await game.frames(60);
      await game.press("b");
      await has(0, 0);
      await game.close();
      const refused = [], found = [];
      for (const size of [0, 65537])
        await engine.importSave(id, new Blob([new Uint8Array(size)]))
          .catch(({{message}}) => refused.push(message));
      const own = await savedBy(id);
      for (const size of [100, 702, 8192, 32768, 45000, 65536]) {{
        const data = new Uint8Array(size).fill(255);
        data.set(own.subarray(0, size));
        data.fill(7, 90, 0x101);
        await engine.importSave(id, new Blob([data]));
        game = await start({{file: rom}});
        await game.frames(20);
        await game.press("b");
        await has(...size < 702 ? [0, 0] : [1, 1]);
        await game.close();
        const {{data: kept}} = await store.read("saves", id);
        found.push([kept.length, kept[95], ...pair(kept)]);
      }}
      return [refused.length, own.length, found];
    """)
    assert result[:2] == [2, 702]
    # In the first file these two bytes are missing, so they count from 255.
    assert result[2] == [[702, 7, 0, 0], *[[702, 7, 1, 1]] * 5]


def test_a_free_game_with_a_newer_file_keeps_what_was_saved(page):
    """And one that is gone from the list lets its saves be exported."""
    page.js("""
      const save = (number, ...all) => {
        const [first, ...older] = all.map(value => ({complete: true, when: `${value}`,
          data: new Uint8Array(8192).fill(value)}));
        return {number, ...first, older};
      };
      for (const [id, number, ...values] of [["old", 7, 4, 3], ["older", 2, 2, 1],
        ["gone", 1, 9], ["own", 1, 8]]) {
        await store.write("saves", id, save(number, ...values));
        const about = {id, title: id, system: "GB", seconds_played: 60};
        await store.write("games", id, about);
      }
      await store.write("moments", ["old", 1], {n: 1, auto: true});
      return 1;
    """)
    games = json.loads((PLAY / "games" / "games.json").read_text("utf-8"))
    game = next(game for game in games["games"] if game["id"] == "shock-lobster")
    game["before"], games["removed"] = ["old", "older", "never"], ["gone"]
    Files.swapped["/web/play/games/games.json"] = [json.dumps(games).encode()]
    visit(page)
    result = page.js("""
      const list = await engine.games(), id = "shock-lobster", found = [];
      const {seconds_played, before} = list.find(one => one.id === id);
      for (const {n} of await engine.saves(id)) {
        const save = await engine.exportSave(id, n);
        found.push(new Uint8Array(await save.arrayBuffer())[0]);
      }
      const own = list.filter(({own}) => own)
        .map(({id, playable, problem}) => [id, playable, problem]);
      const [gone] = await savedBy("gone"), game = await start(id);
      await game.frames(10);
      await game.close();
      const moments = (await store.readAll("moments")).length;
      await engine.forget(id);
      return {seconds_played, hidden: before === undefined, found, own, gone, moments,
        notes: game.notes, left: (await store.readAll("moments")).length};
    """)
    assert result["seconds_played"] == 120 and result["hidden"]
    assert result["found"] == [4, 3, 2, 1] and result["notes"] == []
    words = "no longer offered here, but you can export your save"
    assert sorted(result["own"]) == [["gone", False, words], ["own", True, None]]
    assert (result["gone"], result["moments"], result["left"]) == (9, 1, 0)


def test_a_game_without_a_memory_takes_no_save(page):
    """It would never look at it, and the place where it was left would be given up."""
    plain = bytearray(GAME)
    plain[0x147:0x14A] = bytes(3)
    plain[0x14D] = -sum(byte + 1 for byte in plain[0x134:0x14D]) & 255
    result = page.js(f"""
      const file = {file(bytes(plain))}, game = await start({{file}});
      await game.frames(90);
      await game.close();
      const [{{id}}] = (await engine.games()).filter(({{own}}) => own);
      const why = await engine.importSave(id, new Blob([new Uint8Array(8192)]))
        .then(() => "", ({{message}}) => message);
      const again = await start({{file}});
      await again.close();
      return [why, again.ready.resumed, (await store.readAll("saves")).length];
    """)
    assert result == ["this game keeps no save of its own", True, 0]


def test_what_is_damaged_in_the_browser_is_told(page):
    """Without the place a game starts from its save. If it cannot start, it says so."""
    result = page.js(f"""
      const file = {file(GAME)}, id = "{sha(GAME)}", first = await start({{file}});
      await first.press("a");
      await first.close();
      const place = await store.read("places", id);
      place.data = place.data.slice().fill(7, 20, 60);
      await store.write("places", id, place);
      const second = await start({{file}});
      await second.press("a");
      await second.close();
      const [count] = await savedBy(id), [moment] = await store.readAll("moments");
      const packed = new Blob([await store.read("states", [id, moment.n])]).stream();
      const whole = new Response(packed.pipeThrough(new DecompressionStream("gzip")));
      const kept = alike(place.data, new Uint8Array(await whole.arrayBuffer()));
      const data = new BigUint64Array(1024);   // numbers of a kind that no save has
      await store.write("saves", id, {{number: 9, data, older: []}});
      const third = new Running({{file}});
      await until(() => third.error);
      return {{resumed: second.ready.resumed, notes: second.notes, count, kept,
        frame: moment.frame === place.frame, auto: moment.auto,
        error: third.error.text}};
    """)
    assert not result["resumed"] and result["count"] == 2
    assert "place where you stopped cannot be opened" in result["notes"][0]
    # It would be overwritten, and somebody may still want it.
    assert result["notes"][0].endswith("That place is kept as a moment.")
    assert result["kept"] and result["frame"] and result["auto"]
    assert "had to stop" in result["error"]


def test_a_file_is_only_kept_if_somebody_wants_it(page):
    page.js(f"""
      const game = await start({{file: {file(GAME)}}});
      await game.close();
      return 1;
    """)
    look = """
      const [{id, kept, needs_file}] = (await engine.games()).filter(({own}) => own);
      window.id = id;
      return [kept, needs_file];
    """
    assert page.js(look) == [False, False]  # in this visit the file is at hand
    visit(page)
    assert page.js(look) == [False, True]
    with pytest.raises(AssertionError, match="did not keep the game's file"):
        page.js("return !!await start(id)")
    page.js(f"""
      const game = await start({{file: {file(GAME)}}});
      await engine.remember(id, true);
      await game.close();
      return 1;
    """)
    visit(page)
    assert page.js(look) == [True, False]
    assert page.js("return !!await start(id)")
    page.js("return await engine.remember(id, false)")
    visit(page)
    assert page.js(look) == [False, True]


def test_a_game_runs_in_one_tab_only(page):
    result = page.js(f"""
      const file = {file(GAME)}, one = await start({{file}});
      await one.press("a");
      const begun = performance.now(), two = await start({{file}});
      const time = performance.now() - begun, {{resumed}} = two.ready;
      await until(() => two.last);
      const {{frame}} = two.last, count = one.pictures.length;
      await two.frames(20);
      const {{id}} = (await engine.games()).find(({{own}}) => own);
      const save = (await store.read("saves", id)).data[0];
      await two.close();
      return {{time, resumed, reason: one.closed?.reason, save, error: one.error,
        still: one.pictures.length === count, from: frame - one.last.frame}};
    """)
    assert "another tab" in result["reason"] and not result.get("error")
    assert result["resumed"] and result["still"] and result["save"] == 1
    assert -2 <= result["from"] <= 2 and result["time"] < 4000


def test_the_engine_keeps_to_the_policy_of_the_page(page):
    """Also in its workers, if the server sends that policy with every file."""
    html = (PLAY / "index.html").read_text("utf-8")
    (Files.policy,) = re.findall(r'Content-Security-Policy" content="([^"]+)"', html)
    visit(page)
    result = page.js(f"""{STORED}
      const file = {file(GAME)}, patch = {file(PATCHES["packed.xdelta"], "x.xdelta")};
      const game = await start({{file, patch}});
      await game.press("a");
      await game.frames(60);
      const {{frame}} = game.last;
      game.send("rewind", {{on: true}});
      await until(() => game.last.back && game.last.frame < frame - 45);
      game.send("rewind", {{on: false}});
      const left = await game.close();
      const free = await start("libbet"), list = await engine.games();
      await free.close();
      const other = await fetch("https://example.invalid/").then(() => 1, () => 0);
      return [left, list.map(({{id}}) => id).slice(0, -1), list.at(-1).own, other];
    """)
    assert result == [None, [game["id"] for game in GAMES], True, 0]


# --- Files and patches ----------------------------------------------------------------


def inspect(page: Page, data: str, patch: str = "null") -> dict:
    return page.js(f"return await engine.inspect({data}, {patch})")


def free(name: str) -> bytes:
    (game,) = (game for game in GAMES if game["id"] == name)
    return (PLAY / "games" / game["file"]).read_bytes()


def test_a_name_that_says_nothing_gives_way_to_a_sure_mark(page):
    """A .sfc file has no mark. One with that name and the mark of another console is of
    that one, but the checksum of a Game Boy game alone fits many files by chance."""
    for data, system in (
        (free("thwaite"), "NES"),
        (free("libbet"), "GB"),
        (GAME, "SNES"),  # without the picture that each Game Boy looks for
        (bytes(32768), "SNES"),
    ):
        found = inspect(page, file(data, "own.sfc"))
        assert found["ok"] and found["system"] == system, found


def test_a_picture_with_nothing_on_it_is_not_what_a_game_is_remembered_by(page):
    result = page.js(f"""
      const file = {file(GAME)}, id = "{sha(GAME)}", covers = [];   // all of one colour
      const play = async () => {{
        const game = await start({{file}});
        await game.frames(150);
        await game.close();
        covers.push((await store.read("games", id)).cover);
      }};
      await play();
      await store.update("games", id, about => ({{...about, cover: "data:,before"}}));
      await play();
      const other = await start("thwaite");
      await other.frames(200);
      await other.close();
      const game = (await engine.games()).find(({{id}}) => id === "thwaite");
      return [...covers, game.cover.slice(0, 5)];
    """)
    assert result == [None, "data:,before", "data:"]


def test_files_that_are_no_whole_game(page):
    delve = (PLAY / "games" / "delve" / "game.bin").read_bytes()
    thwaite, tilt = (
        free("thwaite"),
        free("super-tilt-bro"),
    )  # with the two kinds of header
    trained = bytearray(thwaite)
    trained[6] |= 4  # it says that there are 512 bytes more
    turned = bytearray(GAME)
    turned[0x140] ^= 1
    for data, name, words in (
        (b"", "nothing.gb", "damaged"),
        (b"", "nothing.zip", "no game that can be played here"),
        (b"Hello" * 100, "letter.txt", "no game that can be played here"),
        (bytes(5000), "zeros.gba", "no Game Boy Advance game"),
        (GAME[:-1], "short.gb", "its end is missing"),
        (bytes(turned), "turned.gb", "no Game Boy game"),
        (delve[:0x300], "short.nds", "its end is missing"),
        (delve[:0x100], "shorter.nds", "no Nintendo DS game"),
        (thwaite[:-1], "short.nes", "its end is missing"),
        (tilt[: len(tilt) // 2], "short.nes", "its end is missing"),
        (bytes(trained), "trained.nes", "its end is missing"),
        (doom_wad(b"IWAD")[:-1], "short.wad", "its end is missing"),
        (b"IWAD", "shorter.wad", "its end is missing"),
        (doom_wad(b"PWAD"), "levels.wad", "only adds to a game"),
        (bytes(5000), "zeros.wad", "no Doom engine game"),
        (bytes(5000), "other.dat", "no Jump 'n Bump game"),
    ):
        found = inspect(page, file(data, name))
        assert not found["ok"] and words in found["problem"], (name, found)
    for data in (thwaite, thwaite + b"more", tilt):
        assert inspect(page, file(data, "whole.nes"))["ok"]
    for data, name in (
        (bytes(5000), "disc.iso"),
        (b"PS-X EXE".ljust(4096, b"\0"), "game.bin"),
        (b"\0" + b"\xff" * 10 + b"\0" + bytes(4692), "disc.bin"),
    ):
        found = inspect(page, file(data, name))
        assert found["ok"] and found["system"] == "PSX", (name, found)
    # Levels alone are no game, but this one has all that a game needs.
    whole = file(doom_wad(b"PWAD", ("S_START", "DSPISTOL")), "own.wad")
    assert inspect(page, whole)["system"] == "DOOM"
    for system in ("DOOM", "JNB"):  # by what is in it, whatever its name is
        found = inspect(page, file(CARTRIDGES[system][1], "own.bin"))
        assert found["ok"] and found["system"] == system, found
    large = f"new File([{file(GAME)}, new Uint8Array(9 << 20)], 'large.gb')"
    assert "too large" in inspect(page, large)["problem"]
    assert page.js("return (await engine.games()).every(({own}) => !own)")
    # The content counts, not the name.
    found = inspect(page, file(GAME, "0123 - some_game (E)(x).bin"))
    assert found["ok"] and (found["id"], found["system"]) == (sha(GAME), "GB")
    assert found["title"] == "Some Game" and found["warning"] is None


def test_reading_a_file_can_be_stopped_and_does_not_hang(page):
    """A file of 200 MB, and a worker that never answers."""
    result = page.js("""
      const data = await (await fetch("/web/play/games/delve/game.bin")).arrayBuffer();
      const large = new File([data, new Uint8Array(200 << 20)], "large.nds");
      const stop = new AbortController(), parts = [];
      const answer = engine.inspect(large, null, ({part}) => parts.push(part),
        {signal: stop.signal});
      await until(() => parts.some(part => part > 0));
      stop.abort();
      const {ok, problem} = await answer, {length} = parts;
      await sleep(400);
      return [ok, problem, parts.length - length];
    """)
    assert result == [False, "It was stopped.", 0]
    swap("worker.js", b"onmessage = () => { for (;;); };")
    client = source("client.js")
    assert b"PREPARED = 30_000" in client
    swap("client.js", client.replace(b"PREPARED = 30_000", b"PREPARED = 1000"))
    visit(page)
    result = page.js(f"""
      const file = {file(GAME)}, {{ok, problem}} = await engine.inspect(file);
      const game = new Running({{file}});
      await until(() => game.error, 5);
      return [ok, problem, game.error.text];
    """)
    assert not result[0]
    assert "reasonable time" in result[1] and "reasonable time" in result[2]


def test_an_emulator_that_does_not_arrive_is_told_as_that(page):
    """And not as the fault of the browser. The next try begins again."""
    lost = b'import "./nothing-here.js";'
    for how in ("inspect(it)", "open({file: it})"):
        swap("worker.js", lost, lost, source("worker.js"))
        result = page.js(f"""
          const it = {file(GAME)}, told = [];
          const one = engine.{how};
          if (one.then) told.push((await one).problem);
          else {{
            await new Promise(done => {{
              one.onmessage = ({{type, text}}) => {{
                if (type === "error") done(told.push(text));
              }};
            }});
          }}
          const game = await start({{file: it}});
          await game.frames(3);
          await game.close();
          return told;
        """)
        assert result == [
            "The emulator could not be loaded. Check your connection and try again. "
            "If that does not help, try a newer browser."
        ]
    swap("worker.js", b"nothing.like.this();")
    problem = inspect(page, file(GAME))["problem"]
    assert problem.startswith("This browser cannot run the games here.")


def test_a_download_that_falls_asleep_is_asked_for_again(page):
    result = page.js("""
      const {load} = await import("/web/play/engine/load.js");
      const real = {fetch, setTimeout}, asked = [], later = setTimeout.bind(window);
      window.setTimeout = (what, time) => later(what, time === 8000 ? 60 : time);
      const answers = [[1, 2, "sleep"], [1, 2, 3, "end"]];
      window.fetch = async (address, {signal}) => {
        const steps = answers[Math.min(asked.push(address) - 1, answers.length - 1)];
        return new Response(new ReadableStream({start(stream) {
          signal.addEventListener("abort", () => stream.error(signal.reason));
          for (const step of steps)
            if (step === "end") stream.close();
            else if (step !== "sleep") stream.enqueue(new Uint8Array([step]));
        }}));
      };
      const parts = await load("one"), whole = parts.map(part => part[0]);
      answers.splice(0, 2, ["sleep"]);
      const before = asked.length;
      const none = await load("two").catch(error => error.message);
      const times = asked.length - before, stop = new AbortController();
      const left = load("three", {signal: stop.signal}).catch(() => "left");
      stop.abort();
      Object.assign(window, real);
      return [whole, before, none, times, await left, asked.length - before - times];
    """)
    assert result == [[1, 2, 3], 2, "nothing came any more", 3, "left", 1]


def test_an_emulator_that_gets_lost_once_is_fetched_again(page):
    """A bad connection may lose a file. Nobody has to know if the second try works."""
    lost = b'import "./nothing-here.js";'
    broken = source("worker.js").replace(
        b"/* The worker that plays",
        b"""
      const real = self.fetch;
      self.fetch = (...all) => {
        self.fetch = real;
        return Promise.reject(new TypeError("Failed to fetch"));
      };
      /* The worker that plays""",
    )
    assert broken != source("worker.js")
    for versions in ([lost, source("worker.js")], [broken]):
        for look in ("await engine.inspect(it)", "engine.inspect(it)", "0"):
            swap("worker.js", *versions)
            result = page.js(f"""
              const it = {file(GAME)}, found = {look};
              const game = await start({{file: it}});
              await game.frames(3);
              await game.close();
              return [game.ready.title, found?.ok ?? true, game.error ?? null];
            """)
            assert result == ["Counter", True, None]


def test_a_game_that_does_nonsense_harms_nobody(page):
    """Random code runs in the emulator, and its page can still be used and left."""
    noise = bytearray(hashlib.shake_128(b"noise").digest(0x8000))
    noise[0x134:0x150], noise[0x100:0x104] = GAME[0x134:0x150], GAME[0x100:0x104]
    delve = bytearray((PLAY / "games" / "delve" / "game.bin").read_bytes())
    delve[0x4000:0x14000] = hashlib.shake_128(b"more").digest(0x10000)
    for data, name in ((noise, "noise.gb"), (delve, "noise.nds")):
        result = page.js(f"""
          const game = await start({{file: {file(bytes(data), name)}}});
          await until(() => game.error || game.last?.frame > 60);
          await game.close();
          return game.error?.text ?? "";
        """)
        assert result == "" or "could not go on" in result
    assert page.js("return !!await start('libbet')")


PATCHED = counter(step=2)
AT = next(i for i in range(len(GAME)) if GAME[i] != PATCHED[i])


def ips() -> bytes:
    return b"PATCH" + AT.to_bytes(3, "big") + b"\0\1" + PATCHED[AT : AT + 1] + b"EOF"


def xdelta(*, packed: bool = False) -> bytes:
    """Copy, add one byte, copy."""
    rest = len(GAME) - AT - 1
    parts = [
        PATCHED[AT : AT + 1],
        b"\x13" + big(AT) + b"\x02" + b"\x13" + big(rest),
        big(0) + big(AT + 1),
    ]
    if packed:
        stream = lzma.compress(parts[1], lzma.FORMAT_XZ, lzma.CHECK_NONE)
        parts[1] = big(len(parts[1])) + stream
    options = {"base": (len(GAME), 0), "made": PATCHED, "packed": 2 if packed else 0}
    whole = window(len(PATCHED), parts, **options)
    return vcdiff(whole, compressor=2 if packed else None)


def bps_patch() -> bytes:
    return bps(GAME, PATCHED, (0, AT), (1, PATCHED[AT : AT + 1]), (0, 0x8000 - AT - 1))


PATCHES = {
    "ips": ips(),
    "ups": make_ups(GAME, PATCHED),
    "bps": bps_patch(),
    "xdelta": xdelta(),
    "packed.xdelta": xdelta(packed=True),
}


def test_a_patched_game_is_another_game(page):
    for name, patch in PATCHES.items():
        found = inspect(page, file(GAME), file(patch, f"Two steps.{name}"))
        assert found["ok"] and found["id"] == sha(PATCHED), (name, found)
        assert bool(found["warning"]) == (name == "ips"), name
    result = page.js(f"""
      const file = {file(GAME)}, patch = {file(PATCHES["bps"], "Two steps.bps")};
      const plain = await start({{file}});
      await plain.press("a");
      await plain.close();
      const game = await start({{file, patch}});
      await game.press("a");
      await game.close();
      const one = await savedBy("{sha(GAME)}"), two = await savedBy("{sha(PATCHED)}");
      return [game.ready.title, one[0], two[0]];
    """)
    assert result == ["Two steps", 1, 2]


def test_wrong_and_damaged_patches_are_refused(page):
    wrong = counter(name=b"ANOTHER")
    for name, patch in PATCHES.items():
        damaged = [patch[:-2], patch[: len(patch) // 2], b"", b"What?" + patch[5:]]
        if name != "ips":  # which has no checksum
            middle = len(patch) // 2
            turned = bytes([patch[middle] ^ 4])
            damaged.append(patch[:middle] + turned + patch[middle + 1 :])
            found = inspect(page, file(wrong), file(patch, f"x.{name}"))
            assert not found["ok"] and found["problem"], (name, found)
        for number, bad in enumerate(damaged):
            found = inspect(page, file(GAME), file(bad, f"x.{name}"))
            # Some bits of a packed patch mean nothing, but the game is never wrong.
            harmless = name == "packed.xdelta" and found.get("id") == sha(PATCHED)
            assert harmless or not found["ok"], (name, number, found)
            assert harmless or found["problem"]
    # Small, but with 85 GB to write.
    endless = b"PATCH" + (b"\x0f\0\0" + b"\0\0" + b"\xff\xff\1") * 1_300_000 + b"EOF"
    found = inspect(page, file(GAME), file(endless, "endless.ips"))
    assert not found["ok"] and "again and again" in found["problem"]
    # What comes out has to be a game, too.
    spoil = b"PATCH" + (0x14D).to_bytes(3, "big") + b"\0\1\0EOF"
    found = inspect(page, file(GAME), file(spoil, "spoil.ips"))
    assert not found["ok"] and "cannot be played" in found["problem"]
