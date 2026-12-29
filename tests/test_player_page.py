"""The page of the local player, driven in a real Chrome against a small server that
speaks the same language as the real one but plays drawn pictures and tones. So these
tests need no game and no emulator, and they run without sound."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from test_web import Page, Server, tab

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "src" / "rewind_tree" / "player" / "page"
SIZES = {"GB": (160, 144), "GBA": (240, 160), "DS": (256, 384)}
RATE = 48_000
# As strict as the real server, so that nothing here works only by chance.
POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"
)
KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}


# ---- invented games ----------------------------------------------------------------


@lru_cache(maxsize=8)
def land(width: int, height: int, seed: int) -> tuple[np.ndarray, list[np.ndarray]]:
    """A sky and three rows of hills, as heights, that go round without an edge."""
    turns = 2 * np.pi * np.arange(1024) / 1024
    hills = []
    for row in range(3):
        waves = sum(
            np.sin(turns * (k * (row + 2)) + seed * k + row) / k for k in (1, 2, 3, 5)
        )
        hills.append(
            (height * (0.52 + 0.15 * row) - waves * height * 0.055).astype(int)
        )
    return np.linspace(0, 1, height)[:, None], hills


COLOURS = {
    1: [(38, 60, 92), (240, 176, 120), (74, 92, 120), (48, 84, 92), (26, 52, 60)],
    2: [
        (120, 190, 214),
        (238, 240, 214),
        (126, 176, 150),
        (78, 138, 104),
        (40, 88, 72),
    ],
    3: [(58, 40, 66), (232, 140, 110), (120, 70, 92), (84, 52, 84), (44, 32, 58)],
}


def scene(system: str, seed: int, frame: int, touch=None) -> np.ndarray:
    """The picture of one frame, as rows of RGBA. Its first pixel holds the number of
    the frame, so that a test can see which one is shown."""
    width, height = SIZES[system]
    high = 192 if system == "DS" else height
    sky, hills = land(width, high, seed)
    low, up, *grounds = [np.array(colour) for colour in COLOURS[1 + seed % 3]]
    part = np.floor(sky * 12) / 12
    top = np.broadcast_to(
        (low + (up - low) * part)[:, None, :], (high, width, 3)
    ).copy()
    y, x = np.ogrid[:high, :width]
    sun = (x - width * 0.72) ** 2 + (y - high * 0.3) ** 2 < (high * 0.11) ** 2
    top[sun] = (255, 238, 190)
    for row, (heights, colour) in enumerate(zip(hills, grounds, strict=True)):
        now = heights[(np.arange(width) + (frame * (row + 1)) // 3) % 1024]
        top[y >= now[None, :]] = colour
    ball = int(high * 0.68 - abs(np.sin(frame / 11)) * high * 0.2)
    near = (x - width * 0.33) ** 2 + (y - ball) ** 2
    top[near < 90] = (30, 30, 40)
    top[near < 56] = (250, 214, 90)
    if system == "GB":
        grey = top.mean(axis=2)
        steps = np.digitize(grey, (70, 120, 180))
        top = np.array([20, 85, 165, 240])[steps][:, :, None].repeat(3, axis=2)
    if system == "DS":
        low_y, low_x = np.ogrid[:192, :256]
        map_ = np.full((192, 256, 3), (226, 222, 198))
        map_[(low_x % 32 == 0) | (low_y % 32 == 0)] = (206, 200, 172)
        way = 96 + 46 * np.sin(np.arange(256) / 30 + seed)
        map_[abs(low_y - way[None, :]) < 4] = (120, 150, 160)
        at = frame // 4 % 256
        map_[(low_x - at) ** 2 + (low_y - way[at]) ** 2 < 60] = (190, 70, 60)
        if touch:
            map_[(low_x - touch[0]) ** 2 + (low_y - touch[1]) ** 2 < 100] = (
                30,
                90,
                200,
            )
        top = np.concatenate([top, map_])
    picture = np.full((height, width, 4), 255, dtype=np.uint8)
    picture[:, :, :3] = top
    picture[0, 0] = (frame & 255, frame >> 8 & 255, 77, 255)
    return picture


def png(picture: np.ndarray, size: tuple[int, int] | None = None) -> bytes:
    image, out = Image.fromarray(picture).convert("RGB"), io.BytesIO()
    (image.resize(size) if size else image).save(out, "PNG")
    return out.getvalue()


def game(name: str, title: str, system: str, seed: int, **more: object) -> dict:
    entry = {
        "id": name,
        "title": title,
        "system": system,
        "file": f"{name}.{system.lower()}",
        "playable": True,
        "problem": None,
        "last_played": None,
        "seconds_played": 0,
        "cover": None,
        "icon": None,
        "patch": None,
        "base": None,
        "seed": seed,
    }
    entry.update(more)
    if entry["last_played"]:
        entry["cover"] = f"/api/games/{name}/cover.png"
    return entry


GAMES = [
    game("harbour", "Harbour Lights", "GBA", 0, last_played="2026-12-24T18:40:00Z")
    | {"seconds_played": 11_640},
    game("comet", "Paper Comet", "DS", 1, last_played="2026-12-23T20:05:00Z")
    | {"seconds_played": 2_700},
    game("moss", "Moss and Stone", "GB", 2, last_played="2026-12-10T09:00:00Z")
    | {"seconds_played": 540},
    game("orchard", "The Tin Orchard", "GBA", 4),
    game("lantern", "Lantern Keeper", "DS", 5, icon="/api/games/lantern/icon.png"),
    game("lights2", "Harbour Lights: Low Tide", "GBA", 7)
    | {"patch": "patches/low-tide.bps", "base": "Harbour Lights"},
    game("ferry", "Night Ferry", "GB", 3, playable=False)
    | {"problem": "The file is cut off: 131,072 of 262,144 bytes."},
    game("moss2", "Moss and Stone: Rain", "GB", 3, playable=False)
    | {
        "patch": "patches/rain.ips",
        "problem": "The original of this patch is missing.",
    },
]


# ---- the server --------------------------------------------------------------------


class Play:
    """One connection: a clock, a history that is only a pair of numbers, and pictures
    that can be drawn again for any frame."""

    def __init__(self, server: Fake, entry: dict, handler: Handler) -> None:
        self.server, self.game, self.handler = server, entry, handler
        self.lock, self.open = threading.Lock(), True
        start = server.history.get(entry["id"], server.before)
        self.frame = self.newest = start
        self.oldest, self.fps = max(0, start - 18_000), 60.0
        self.paused = self.rewinding = False
        self.sound, self.speed, self.touch, self.phase = True, 1, None, 0
        self.moments = [
            {"n": n, "frame": max(0, start - back), "when": when}
            for n, back, when in [
                (1, 2_900, "2026-12-24T18:31:00Z"),
                (2, 1_300, "2026-12-24T18:36:00Z"),
            ]
            if start > back
        ]

    # frames of the WebSocket protocol
    def write(self, kind: int, data: bytes) -> None:
        size = len(data)
        if size < 126:
            head = struct.pack("!BB", 0x80 | kind, size)
        elif size < 65536:
            head = struct.pack("!BBH", 0x80 | kind, 126, size)
        else:
            head = struct.pack("!BBQ", 0x80 | kind, 127, size)
        with self.lock:
            if not self.open:
                return
            try:
                self.handler.wfile.write(head + data)
            except OSError:
                self.open = False

    def say(self, **message: object) -> None:
        self.write(1, json.dumps(message).encode())

    def read(self) -> str | None:
        file = self.handler.rfile
        head = file.read(2)
        if len(head) < 2 or head[0] & 15 == 8:
            return None
        size = head[1] & 127
        if size > 125:
            size = int.from_bytes(file.read(2 if size == 126 else 8), "big")
        mask = file.read(4)
        return bytes(b ^ mask[i % 4] for i, b in enumerate(file.read(size))).decode()

    # what the page is told
    def status(self) -> None:
        self.say(
            type="status",
            paused=self.paused,
            rewinding=self.rewinding,
            speed=self.speed,
            sound=self.sound,
            frame=self.frame,
            oldest=self.oldest,
            newest=self.newest,
            history_bytes=5_000 * (self.newest - self.oldest),
        )

    def show_moments(self) -> None:
        name = self.game["id"]
        shown = [
            one | {"picture": f"/api/games/{name}/moments/{one['n']}.png"}
            for one in self.moments
        ]
        self.say(type="moments", list=shown)

    def thumb(self, frame: int) -> None:
        width, height = SIZES[self.game["system"]]
        data = png(self.picture(frame), (width // 2, height // 2))
        url = "data:image/png;base64," + base64.b64encode(data).decode()
        self.say(type="thumb", frame=frame, png=url)

    def picture(self, frame: int) -> np.ndarray:
        return scene(self.game["system"], self.game["seed"], frame, self.touch)

    def send_picture(self) -> None:
        width, height = SIZES[self.game["system"]]
        head = struct.pack("<BBHHHI", 1, self.rewinding, width, height, 0, self.frame)
        self.write(2, head + self.picture(self.frame).tobytes())

    def send_sound(self) -> None:
        t = (self.phase + np.arange(800)) / RATE
        self.phase += 800
        pitch = 330 if self.rewinding else 220
        wave = (6_000 * np.sin(2 * np.pi * pitch * t)).astype("<i2")
        both = np.repeat(wave, 2).tobytes()
        self.write(2, struct.pack("<BBHI", 2, 0, 0, RATE) + both)

    def take(self, message: dict) -> None:
        kind = message["type"]
        self.server.log.append(message)
        if kind == "rewind":
            self.rewinding = message["on"]
            if message["on"]:
                self.paused = False
        elif kind == "pause":
            self.paused = message["on"]
        elif kind == "speed":
            self.speed = message["value"]
        elif kind == "sound":
            self.sound = message["on"]
        elif kind == "touch":
            self.touch = None if message["x"] is None else (message["x"], message["y"])
        elif kind == "seek":
            self.frame = min(self.newest, max(self.oldest, message["frame"]))
            self.paused = True
            self.send_picture()
        elif kind == "moment":
            self.moment(message["do"], message.get("n"))
        elif kind == "restart":
            self.moment("save", None)
            self.frame = self.newest = self.oldest = 0
            self.say(type="note", text="Restarted. The point before is a saved moment.")
        self.status()

    def moment(self, do: str, n: int | None) -> None:
        if do == "save":
            n = 1 + max([one["n"] for one in self.moments], default=0)
            self.moments.append(
                {"n": n, "frame": self.frame, "when": "2026-12-24T19:00:00Z"}
            )
        elif do == "delete":
            self.moments = [one for one in self.moments if one["n"] != n]
        else:
            self.frame = next(one["frame"] for one in self.moments if one["n"] == n)
            self.send_picture()
        self.show_moments()

    def run(self) -> None:
        """The clock. Late frames are caught up, as in the real player."""
        width, height = SIZES[self.game["system"]]
        self.say(
            type="ready",
            title=self.game["title"],
            system=self.game["system"],
            width=width,
            height=height,
            fps=self.fps,
            resumed=self.frame > 0,
            unfinished=self.server.unfinished,
        )
        self.show_moments()
        for frame in range(-(-self.oldest // 300) * 300, self.newest + 1, 300):
            self.thumb(frame)
        self.send_picture()
        self.status()
        due = time.perf_counter()
        ticks = 0
        while self.open:
            due += 1 / self.fps
            time.sleep(max(0, due - time.perf_counter()))
            ticks += 1
            if self.rewinding:
                self.frame = max(self.oldest, self.frame - 2)
            elif not self.paused:
                self.frame += self.speed
                self.newest = self.frame
                self.oldest = max(self.oldest, self.newest - 18_000)
                if self.frame % 300 < self.speed:
                    self.thumb(self.frame)
            if self.rewinding or not self.paused:
                self.send_picture()
                if self.sound and self.speed == 1:
                    self.send_sound()
                if ticks % 6 == 0:
                    self.status()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_: object) -> None:
        pass

    def answer(self, data: bytes, kind: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", POLICY)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path, server = self.path.split("?")[0], self.server
        parts = path.strip("/").split("/")
        if path == "/api/games":
            if server.lost:
                server.lost -= 1
                return self.answer(b"later", "text/plain", 503)
            shown = [
                {k: v for k, v in one.items() if k != "seed"} for one in server.games
            ]
            body = {"games": shown, "folder": r"C:\Games\rewind-tree\roms"}
            return self.answer(json.dumps(body).encode(), "application/json")
        if parts[-1] == "saves":
            return self.answer(json.dumps(server.saves).encode(), "application/json")
        if parts[:2] == ["api", "games"]:
            entry = next(one for one in server.games if one["id"] == parts[2])
            frame = 40 + 977 * (int(parts[4][:-4]) if len(parts) > 4 else 0)
            picture = scene(entry["system"], entry["seed"], frame)
            if parts[3] == "icon.png":
                picture = picture[60:124, 60:124]
            return self.answer(png(picture), "image/png")
        if parts[0] == "ws":
            return self.play(next(one for one in server.games if one["id"] == parts[1]))
        file = FILES / (path.strip("/") or "index.html")
        if file.parent != FILES or not file.is_file():
            return self.answer(b"not here", "text/plain", 404)
        self.answer(file.read_bytes(), KINDS[file.suffix])

    def play(self, entry: dict) -> None:
        server = self.server
        if server.refuse:
            return self.answer(b"no", "text/plain", 503)
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        accept = base64.b64encode(hashlib.sha1(key.encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True
        play = Play(server, entry, self)
        if server.now:
            server.now.say(
                type="closed", reason="The game was opened in another window."
            )
            server.now.open = False
        server.now = play
        clock = threading.Thread(target=play.run, daemon=True)
        clock.start()
        try:
            while text := play.read():
                play.take(json.loads(text))
        except OSError:
            pass
        play.open = False
        server.history[entry["id"]] = play.frame
        if server.now is play:
            server.now = None


class Fake(Server):
    daemon_threads = True

    def __init__(self, before: int = 0) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.games, self.log, self.now = list(GAMES), [], None
        self.before, self.history, self.refuse = before, {}, False
        self.saves = [{"n": 0, "when": "2026-12-24T19:00:00Z", "unfinished": False}]
        self.unfinished = None  # when the save was made that is offered
        self.lost = 0  # how many of the next questions for the games fail
        self.url = f"http://127.0.0.1:{self.server_port}/"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def said(self, kind: str) -> list[dict]:
        return [message for message in self.log if message["type"] == kind]

    def drop(self) -> None:
        """Cut the connection, as if the program had stopped."""
        self.now.open = False
        self.now.handler.connection.shutdown(2)

    def handle_error(self, *_: object) -> None:
        pass  # a page that goes away in the middle of an answer


# ---- helpers -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    with tab(tmp_path_factory.mktemp("chrome")) as page:
        yield page


@pytest.fixture
def fake():
    server = Fake()
    yield server
    server.shutdown()
    server.server_close()


def show(page: Page, fake: Fake, name: str = "", width: int = 1366, height: int = 650):
    """Open the library, or a game and wait until it plays."""
    phone = width < 600 or height < 500
    page(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=2 if phone else 1,
        mobile=phone,
    )
    page("Emulation.setTouchEmulationEnabled", enabled=phone)
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=fake.url + (f"#play/{name}" if name else ""))
    if name:
        title = next(one["title"] for one in fake.games if one["id"] == name)
        page.wait(f"document.querySelector('#title')?.textContent === '{title}'")
        until(lambda: fake.now and fake.now.frame > 0)
        page.wait("document.querySelector('#tape').ariaValueMax > 0")
    else:
        page.wait("document.querySelector('#library-says')?.textContent === ''")
    # When its letters come late, everything moves away from where somebody clicks.
    page.js("await document.fonts.ready; return 0")
    # Chrome drops clicks that come before it has painted the page for the first time.
    page.wait("performance.getEntriesByType('paint').length > 0")


def until(true, seconds: float = 10) -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "never true"
        time.sleep(0.02)


def held(fake: Fake) -> list[str] | None:
    """The buttons that the page last said are held, in order of their names."""
    said = fake.said("keys")
    return sorted(said[-1]["held"]) if said else None


def text(page: Page, selector: str) -> str:
    return page.js(f"document.querySelector('{selector}').textContent.trim()")


def hidden(page: Page, selector: str) -> bool:
    return page.js(f"!document.querySelector('{selector}').checkVisibility()")


def push(page: Page, selector: str) -> None:
    page.click(*page.centre(selector))


def mouse(page: Page, kind: str, x: float, y: float) -> None:
    page(
        "Input.dispatchMouseEvent",
        type=kind,
        x=x,
        y=y,
        button="left",
        buttons=0 if kind == "mouseReleased" else 1,
        clickCount=1,
    )


def pictured(page: Page) -> int:
    """The number of the frame that is on the screen."""
    return page.js(
        """const [a, b] = document.querySelector("#upper").getContext("2d")
          .getImageData(0, 0, 1, 1).data;
        return a + 256 * b"""
    )


# ---- the library -------------------------------------------------------------------


def test_the_library_shows_every_game_and_what_is_wrong_with_it(chrome, fake):
    show(chrome, fake)
    assert text(chrome, "#last h2") == "Harbour Lights"
    assert "3 h 14 min" in text(chrome, "#last p")
    names = "[...document.querySelectorAll('#shelf b')].map(e => e.textContent)"
    assert chrome.js(names) == [
        "Paper Comet",
        "Moss and Stone",
        "Harbour Lights: Low Tide",
        "Lantern Keeper",
        "The Tin Orchard",
    ]
    based = "[...document.querySelectorAll('.based')].map(e => e.textContent)"
    assert chrome.js(based) == ["Based on Harbour Lights"]
    broken = text(chrome, "#broken-list")
    assert "cut off" in broken and "original of this patch is missing" in broken
    assert hidden(chrome, "#nothing") and hidden(chrome, "#filters")
    chrome.js("document.querySelector('#last a').click()")
    until(lambda: fake.now and fake.now.game["id"] == "harbour")
    # The way back is also the browser's own.
    chrome.js("history.back()")
    chrome.wait("!document.querySelector('#library').hidden")
    until(lambda: fake.now is None)
    assert chrome.problems == []


def test_an_empty_library_says_where_games_go(chrome, fake):
    fake.games = []
    show(chrome, fake)
    assert not hidden(chrome, "#nothing")
    assert text(chrome, "#folder") == r"C:\Games\rewind-tree\roms"
    assert text(chrome, "#patches") == r"C:\Games\rewind-tree\roms\patches"
    assert hidden(chrome, "#last") and hidden(chrome, "#shelf li, #heading")
    fake.games = GAMES[:2]
    push(chrome, "#look-again")
    chrome.wait("document.querySelectorAll('#shelf li').length === 1")
    assert hidden(chrome, "#nothing") and not hidden(chrome, "#last")


def test_one_lost_answer_does_not_end_the_library(chrome, fake):
    fake.games = []
    show(chrome, fake)
    fake.games, fake.lost = GAMES[:2], 1
    push(chrome, "#look-again")
    chrome.wait("document.querySelectorAll('#shelf li').length === 1")
    assert text(chrome, "#library-says") == "" and not hidden(chrome, "#look-again")


def test_a_long_list_can_be_searched_and_filtered(chrome, fake):
    fake.games = [
        game(f"g{i}", f"Game number {i}", ("GB", "GBA")[i % 2], i) for i in range(12)
    ]
    fake.games[4] |= {"patch": "patches/four.ups", "base": "Game number 2"}
    fake.games[5] |= {"last_played": "2026-12-24T18:40:00Z"}
    show(chrome, fake)
    kinds = "[...document.querySelectorAll('#kinds button')].map(e => e.textContent)"
    assert chrome.js(kinds) == ["All", "GB", "GBA", "Patched"]
    count = "document.querySelectorAll('#shelf li').length"
    for number, shown in ((3, 6), (4, 1), (1, 11)):
        push(chrome, f"#kinds :nth-child({number})")
        assert chrome.js(count) == shown
        assert hidden(chrome, "#last") == (number != 1)
    chrome.js("document.querySelector('#find').focus()")
    chrome("Input.insertText", text="number 11")
    assert chrome.js("document.querySelectorAll('#shelf li').length") == 1
    chrome("Input.insertText", text="!")
    assert text(chrome, "#library-says") == "No game fits."


# ---- playing -----------------------------------------------------------------------


def test_keys_reach_the_game_and_never_stay_down(chrome, fake):
    show(chrome, fake, "harbour")
    chrome.key("ArrowRight")
    chrome.key("KeyX")
    until(lambda: held(fake) == ["a", "right"])
    chrome.key("ArrowRight", "keyUp")
    until(lambda: held(fake) == ["a"])
    chrome.js("window.dispatchEvent(new Event('blur'))")
    until(lambda: held(fake) == [])
    chrome.key("KeyX", "keyUp")

    # In a hidden tab nothing is held either, and the game waits.
    chrome.key("KeyR")
    until(lambda: fake.now.rewinding)
    hide = """Object.defineProperty(document, "hidden",
          {value: %s, configurable: true});
        document.dispatchEvent(new Event("visibilitychange"))"""
    chrome.js(hide % "true")
    until(lambda: fake.now.paused and not fake.now.rewinding)
    chrome.js(hide % "false")
    until(lambda: not fake.now.paused)
    chrome.key("KeyR", "keyUp")

    # A game that the player paused stays paused.
    chrome.tap("KeyP")
    until(lambda: fake.now.paused)
    chrome.js(hide % "true")
    chrome.js(hide % "false")
    time.sleep(0.2)
    assert fake.now.paused and text(chrome, "#pause") == "Play"
    assert chrome.problems == []


def test_the_keys_stay_with_the_game_after_the_mouse(chrome, fake):
    show(chrome, fake, "harbour")
    for used in ("#volume", "#show-moments", "#show-moments", "#sound", "#pause"):
        chrome.click(*chrome.centre(used))
        chrome.wait("document.activeElement.id === 'screens'")
        chrome.key("ArrowRight")
        until(lambda: held(fake) == ["right"])
        chrome.key("ArrowRight", "keyUp")
        until(lambda: held(fake) == [])
    assert chrome.problems == []


PACE = """const {Screen} = await import(new URL("screen.js",
      document.querySelector("script[type=module][src]").src));
  const refresh = 1000 / %s, fps = %s, stays = {}, waits = [];
  const boxes = Array.from({length: 4}, () => document.createElement("div"));
  const screen = new Screen(...boxes);
  const real = performance.now.bind(performance), count = 20 * fps;
  let now = 1000, seed = 7, last = null, next = 0;
  const some = () => (seed = seed * 16807 %% 2147483647) / 2147483647;
  const comes = Array.from({length: count},
    (_, i) => 1000 + (i * 1000 + 600 * some()) / fps);
  performance.now = () => now;
  try {
    for (let i = 1; next < count; i++) {
      const at = 1000 + i * refresh;
      while (comes[next] <= at) {
        const data = new ArrayBuffer(16), head = new DataView(data);
        for (const place of [2, 4]) head.setUint16(place, 1, true);
        head.setUint32(8, next, true);
        now = comes[next++];
        screen.take(data);
      }
      now = at;
      if (!screen.draw(at, fps)) continue;
      if (last && i * refresh > 3000) {
        stays[i - last] = (stays[i - last] ?? 0) + 1;
        waits.push(at - comes[screen.frame]);
      }
      last = i;
    }
  } finally { performance.now = real; }
  return [Object.keys(stays).map(Number), Math.max(...waits), screen.skipped];"""


@pytest.mark.parametrize(
    ("display", "fps", "stays"),
    [(60, 60, {1}), (120, 50, {2, 3}), (144, 60, {2, 3}), (165, 60, {2, 3})],
)
def test_pictures_stay_equally_long_on_a_fast_display(
    chrome, fake, display, fps, stays
):
    """They come up to 12 ms late. None may be lost, or be shown much later for it."""
    show(chrome, fake)
    seen, longest, skipped = chrome.js(PACE % (display, fps))
    assert set(seen) == stays and longest < 34 and skipped == 0
    assert chrome.problems == []


def test_a_gamepad_plays_and_rewinds(chrome, fake):
    show(chrome, fake, "comet")
    chrome.js(
        """document.hasFocus = () => true;
        window.pad = {connected: true, axes: [0, 0],
          buttons: Array.from({length: 17}, () => ({pressed: false, value: 0}))};
        navigator.getGamepads = () => [null, pad];
        pad.buttons[1].pressed = true;
        pad.axes[0] = -0.9;"""
    )
    until(lambda: held(fake) == ["a", "left"])
    chrome.js(
        "pad.buttons[1].pressed = false; pad.axes[0] = 0; pad.buttons[6].value = 1"
    )
    until(lambda: fake.now.rewinding and held(fake) == [])
    chrome.js("pad.connected = false")
    until(lambda: not fake.now.rewinding)


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_holding_r_or_the_button_runs_time_backwards(chrome, motion):
    fake = Fake(before=3_000)
    wanted = [{"name": "prefers-reduced-motion", "value": motion}]
    chrome("Emulation.setEmulatedMedia", features=wanted)
    show(chrome, fake, "harbour")
    ghosts = """const c = document.querySelector("#wake");
        return c.getContext("2d").getImageData(0, 0, c.width, c.height).data
          .some((value, i) => i % 4 === 3 && value > 0)"""
    before = fake.now.frame
    chrome.key("KeyR")
    chrome.wait("document.querySelector('#play').classList.contains('back')")
    assert not hidden(chrome, "#badge")
    until(lambda: fake.now.frame < before - 100)
    assert chrome.js(ghosts) == (motion == "no-preference")
    assert text(chrome, "#ago").endswith("back")
    chrome.key("KeyR", "keyUp")
    until(lambda: not fake.now.rewinding)
    chrome.wait("!document.querySelector('#play').classList.contains('back')")
    time.sleep(0.5)
    assert not chrome.js(ghosts)

    x, y = chrome.centre("#rewind")
    mouse(chrome, "mousePressed", x, y)
    until(lambda: fake.now.rewinding)
    mouse(chrome, "mouseReleased", x, y)
    until(lambda: not fake.now.rewinding)
    # And with the keyboard on the button.
    chrome.js("document.querySelector('#rewind').focus()")
    chrome(
        "Input.dispatchKeyEvent", type="keyDown", key="Enter", code="Enter", text="\r"
    )
    until(lambda: fake.now.rewinding)
    chrome("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter")
    until(lambda: not fake.now.rewinding)
    chrome("Emulation.setEmulatedMedia", features=[])
    assert chrome.problems == []
    fake.shutdown()


def test_the_strip_can_be_dragged_clicked_and_used_with_keys(chrome):
    fake = Fake(before=6_000)
    show(chrome, fake, "harbour")
    x, y = chrome.centre("#tape")
    start = fake.now.frame
    mouse(chrome, "mousePressed", x, y)
    for by in range(0, 181, 30):  # 180 pixels are ten seconds: 90 for each picture
        mouse(chrome, "mouseMoved", x + by, y)
        time.sleep(0.03)
    mouse(chrome, "mouseReleased", x + 180, y)
    until(lambda: fake.now.paused and 480 < start - fake.now.frame < 640)
    time.sleep(0.3)
    at = fake.now.frame
    assert pictured(chrome) == at and fake.said("seek")[-1]["frame"] == at
    assert text(chrome, "#pause") == "Play" and "back" in text(chrome, "#paused")
    assert chrome.js("document.activeElement.id") == "screens"

    chrome.js("document.querySelector('#tape').focus()")
    chrome.tap("ArrowLeft")
    until(lambda: fake.now.frame == at - 300)
    chrome.tap("Home")
    until(lambda: fake.now.frame == fake.now.oldest)
    assert chrome.js("document.querySelector('#tape').ariaValueNow") == "0"
    assert not fake.said("keys")  # these arrows were not for the game
    left, top, width = chrome.js(
        """const box = document.querySelector("#bar").getBoundingClientRect();
        return [box.x, box.y + box.height / 2, box.width]"""
    )
    chrome.click(left + width / 2, top)
    until(lambda: abs(fake.now.frame - fake.now.newest / 2) < 30)
    middle = fake.now.frame
    push(chrome, "#pause")
    until(lambda: fake.now.frame > middle + 20)
    assert fake.now.newest == fake.now.frame  # the later part is gone
    chrome.wait("document.querySelector('#ago').textContent === 'now'")
    assert chrome.problems == []
    fake.shutdown()


@pytest.mark.parametrize("layout", ["auto", "stacked", "side", "top", "lower"])
def test_the_lower_screen_can_be_touched_in_every_layout(chrome, fake, layout):
    show(chrome, fake, "comet")
    chrome.js(
        f"""const menu = document.querySelector(".top select");
        menu.value = "{layout}";
        menu.dispatchEvent(new Event("change", {{bubbles: true}}));
        return 0"""
    )
    x, y, width, height = chrome.js(
        """const box = document.querySelector("#lower").getBoundingClientRect();
        return [box.x, box.y, box.width, box.height]"""
    )
    assert abs(width / height - 256 / 192) < 0.01
    assert x >= 0 and y >= 0 and x + width <= 1366 and y + height <= 650
    point = [x + width * 64.5 / 256, y + height * 150.5 / 192]
    mouse(chrome, "mousePressed", *point)
    until(lambda: fake.said("touch"))
    assert fake.said("touch")[-1] == {"type": "touch", "x": 64, "y": 150}
    mouse(chrome, "mouseMoved", x + 2 * width, y - 50)  # it stops at the edge
    until(lambda: fake.said("touch")[-1] == {"type": "touch", "x": 255, "y": 0})
    mouse(chrome, "mouseReleased", x + 2 * width, y - 50)
    until(lambda: fake.said("touch")[-1] == {"type": "touch", "x": None})
    chrome.js("localStorage.clear()")
    assert chrome.problems == []


def test_moments_are_kept_opened_and_deleted(chrome):
    fake = Fake(before=4_000)
    show(chrome, fake, "harbour")
    chrome.tap("KeyM")
    chrome.wait("document.querySelector('#show-moments').textContent.includes('(3)')")
    push(chrome, "#show-moments")
    assert chrome.js("document.querySelectorAll('#moment-list li').length") == 3
    chrome.js("document.querySelector('#moment-list li:last-child .go').click()")
    until(lambda: fake.said("moment")[-1] == {"type": "moment", "do": "load", "n": 1})
    assert hidden(chrome, "#moments")
    push(chrome, "#show-moments")
    drop = "document.querySelector('#moment-list li:last-child .button')"
    chrome.js(f"{drop}.click()")
    assert chrome.js(f"{drop}.textContent") == "Really?"
    time.sleep(0.1)
    assert len(fake.now.moments) == 3
    chrome.js(f"{drop}.click()")
    chrome.wait("document.querySelectorAll('#moment-list li').length === 2")
    assert [one["n"] for one in fake.now.moments] == [2, 3]
    assert chrome.problems == []
    fake.shutdown()


def test_restarting_asks_inside_the_page(chrome, fake):
    show(chrome, fake, "moss")
    push(chrome, "#restart")
    assert chrome.js("document.querySelector('#restarting').open")
    until(lambda: fake.now.paused)
    chrome.tap("ArrowUp")
    push(chrome, "#restarting button:first-child")
    until(lambda: not fake.now.paused)
    assert not fake.said("restart") and not fake.said("keys")
    push(chrome, "#restart")
    push(chrome, "#restarting button:last-child")
    until(lambda: fake.said("restart"))
    until(lambda: not fake.now.paused)


def test_an_older_save_comes_back_after_a_question(chrome, fake):
    show(chrome, fake, "harbour")
    push(chrome, "#show-moments")
    time.sleep(0.2)
    assert hidden(chrome, "#older-saves")  # there is only the last one
    push(chrome, "#hide-moments")
    fake.saves = [
        {"n": 0, "when": "2026-12-24T19:00:00Z", "unfinished": False},
        {"n": 1, "when": "2026-12-23T12:00:00Z", "unfinished": True},
        {"n": 2, "when": "2026-12-22T12:00:00Z", "unfinished": False},
    ]
    push(chrome, "#show-moments")
    chrome.wait("!document.querySelector('#older-saves').hidden")
    push(chrome, "#older-saves summary")
    rows = "[...document.querySelectorAll('#save-list span')].map(s => s.textContent)"
    one, two = chrome.js(rows)
    assert "23 Dec" in one and "Unfinished" in one
    assert "22 Dec" in two and "Unfinished" not in two
    push(chrome, "#save-list li:last-child button")
    time.sleep(0.1)
    assert not fake.said("restore")
    assert text(chrome, "#save-list li:last-child button") == "Really?"
    push(chrome, "#save-list li:last-child button")
    # With the time, as the engine may have given others new numbers since then.
    chosen = {"type": "restore", "n": 2, "when": "2026-12-22T12:00:00Z"}
    until(lambda: fake.said("restore") == [chosen])
    assert hidden(chrome, "#moments") and chrome.problems == []


def test_a_save_that_never_was_finished_is_offered_as_such(chrome, fake):
    fake.saves = [{"n": 4, "when": "2026-12-23T12:00:00Z", "unfinished": True}]
    show(chrome, fake, "harbour")
    push(chrome, "#show-moments")
    chrome.wait("!document.querySelector('#older-saves').hidden")
    assert "Unfinished" in chrome.js(
        "document.querySelector('#save-list li').textContent"
    )


def test_a_save_from_a_crash_is_offered_in_one_click(chrome, fake):
    fake.unfinished = "2026-12-23T12:00:00Z"
    show(chrome, fake, "harbour", 390, 844)
    chrome.wait("!document.querySelector('#alarm').hidden")
    says = text(chrome, "#alarm p")
    assert "23 Dec" in says and "may be only half done" in says
    assert "the save from before stays" in says
    assert hidden(chrome, "#alarm-save")
    # The engine's note with the same news is not shown a second time, the next one is.
    fake.now.say(type="note", text="The same news.")
    fake.now.say(type="note", text="Something else.")
    chrome.wait("document.querySelector('#note').textContent === 'Something else.'")
    time.sleep(0.5)
    assert not hidden(chrome, "#alarm") and not fake.said("restore")
    box = "document.querySelector('#alarm').getBoundingClientRect()"
    assert chrome.js(f"{box}.left >= 0 && {box}.right <= innerWidth")
    push(chrome, "#alarm-restore")
    until(lambda: fake.said("restore") == [{"type": "restore", "n": 4}])
    assert hidden(chrome, "#alarm")

    # It is offered once, and an offer that nobody took goes with the next start.
    show(chrome, fake, "harbour")
    chrome.wait("!document.querySelector('#alarm').hidden")
    fake.unfinished = None
    fake.drop()
    chrome.wait("document.querySelector('#alarm').hidden")
    assert chrome.problems == []


def test_the_offer_of_a_first_save_names_no_earlier_one(chrome, fake):
    fake.unfinished = "2026-12-23T12:00:00Z"
    fake.saves = [{"n": 4, "when": fake.unfinished, "unfinished": True}]
    show(chrome, fake, "harbour")
    chrome.wait("!document.querySelector('#alarm').hidden")
    says = text(chrome, "#alarm p")
    assert "the game starts without a save" in says
    assert "stays" not in says and "Older saves" not in says
    push(chrome, "#alarm-restore")
    until(lambda: fake.said("restore") == [{"type": "restore", "n": 4}])
    assert chrome.problems == []


def test_older_saves_go_by_their_numbers(chrome, fake):
    """After 3 come 5 to 9, as 4 is the unfinished one."""
    when = "2026-12-{:02}T12:00:00Z"
    fake.saves = [
        {"n": n, "when": when.format(20 - at), "unfinished": n == 4}
        for at, n in enumerate((0, 4, 1, 2, 3, 5, 6, 7, 8, 9))
    ]
    show(chrome, fake, "harbour", 390, 844)
    push(chrome, "#show-moments")
    chrome.wait("!document.querySelector('#older-saves').hidden")
    push(chrome, "#older-saves summary")
    assert chrome.js("document.querySelectorAll('#save-list li').length") == 9
    for _ in range(2):
        chrome.js("document.querySelector('#save-list li:last-child button').click()")
    until(lambda: [one["n"] for one in fake.said("restore")] == [9])


def test_going_on_and_the_hint_about_sound_are_both_told(chrome, fake):
    show(chrome, fake, "harbour")
    until(lambda: fake.now.frame > 20)
    # By its address, without a click before: the browser allows no sound yet.
    show(chrome, fake, "harbour")
    chrome.wait("/hear the game/.test(document.querySelector('#note').textContent)")
    assert text(chrome, "#note") == (
        "You go on where you stopped. You can rewind as far as this point. "
        "Click anywhere to hear the game."
    )
    time.sleep(1)
    assert not hidden(chrome, "#note") and chrome.problems == []


def test_pause_works_right_after_the_page_has_paused_by_itself(chrome, fake):
    show(chrome, fake, "harbour")
    # Both in one go, before the player program can answer.
    chrome.js(
        """const key = type => document.querySelector("#screens").dispatchEvent(
          new KeyboardEvent(type, {code: "KeyP", key: "p", bubbles: true}));
        for (const hidden of [true, false]) {
          Object.defineProperty(document, "hidden",
            {value: hidden, configurable: true});
          document.dispatchEvent(new Event("visibilitychange"));
        }
        key("keydown");
        key("keyup");
        return 0"""
    )
    until(lambda: [one["on"] for one in fake.said("pause")] == [True, False, True])
    time.sleep(0.5)
    assert fake.now.paused and text(chrome, "#pause") == "Play"


def test_keys_can_be_changed_and_are_kept(chrome, fake):
    show(chrome, fake, "harbour")
    push(chrome, "#show-settings")
    chrome.js("document.querySelector('[data-key=a]').click()")
    chrome.tap("KeyZ")  # it was B's, so the two change places
    assert "B is now on X" in text(chrome, "#key-help").replace("KeyX", "X")
    chrome.js("document.querySelector('[data-key=rewind]').click()")
    chrome.tap("KeyT")
    push(chrome, "#settings-done")
    show(chrome, fake, "harbour")
    fake.log.clear()
    chrome.tap("KeyZ")
    until(lambda: {"type": "keys", "held": ["a"]} in fake.log)
    chrome.tap("KeyT", 0.2)
    until(lambda: len(fake.said("rewind")) == 2)
    push(chrome, "#show-settings")
    push(chrome, "#first-keys")
    push(chrome, "#settings-done")
    chrome.tap("KeyX")
    until(lambda: fake.said("keys")[-2]["held"] == ["a"])
    assert chrome.problems == []


def test_speed_and_fast_while_held(chrome, fake):
    show(chrome, fake, "moss")
    push(chrome, "[data-speed]:nth-child(2)")
    until(lambda: fake.now.speed == 2)
    chrome.key("Space")
    until(lambda: fake.now.speed == 4)
    chrome.key("Space", "keyUp")
    until(lambda: fake.now.speed == 2)
    pressed = "document.querySelector('[aria-pressed=true][data-speed]').dataset.speed"
    chrome.wait(f"{pressed} === '2'")


def test_in_full_screen_the_bars_leave_until_they_are_needed(chrome):
    """Chrome without a window never gets there, so the page is only told so."""
    fake = Fake(before=2_000)
    show(chrome, fake, "harbour")
    before = chrome.js("document.querySelector('#upper').offsetHeight")
    chrome.js(
        """Object.defineProperty(document, "fullscreenElement",
          {value: document.body, configurable: true});
        document.dispatchEvent(new Event("fullscreenchange"))"""
    )
    chrome.wait("document.querySelector('#play').classList.contains('idle')")
    assert chrome.js("document.querySelector('#upper').offsetHeight") > before
    see = "Number(getComputedStyle(document.querySelector('.deck')).opacity)"
    chrome.wait(f"{see} === 0")
    chrome.key("KeyR")
    chrome.wait(f"{see} === 1")
    chrome.key("KeyR", "keyUp")
    chrome.wait(f"{see} === 0")
    mouse(chrome, "mouseMoved", 300, 300)
    chrome.wait(f"{see} === 1")
    assert chrome.problems == []
    fake.shutdown()


# ---- when something goes wrong -----------------------------------------------------


def test_a_cut_connection_comes_back_by_itself(chrome, fake):
    show(chrome, fake, "harbour")
    first = fake.now
    chrome.key("ArrowUp")
    fake.drop()
    until(lambda: fake.now and fake.now is not first)
    chrome.wait("document.querySelector('#message').hidden")
    fake.log.clear()
    chrome.key("ArrowUp", "keyUp")
    chrome.tap("KeyX")
    until(lambda: fake.said("keys"))
    assert fake.said("keys")[0]["held"] == ["a"]  # Up was let go when it was cut


def test_a_stopped_program_is_explained_and_can_be_reached_again(chrome, fake):
    show(chrome, fake, "harbour")
    fake.refuse = True
    fake.drop()
    chrome.wait("document.querySelector('#message').textContent.includes('cut')")
    chrome.wait("document.querySelector('#again').checkVisibility()", 20)
    assert "has stopped" in text(chrome, "#message h2")
    fake.refuse = False
    push(chrome, "#again")
    until(lambda: fake.now)
    chrome.wait("document.querySelector('#message').hidden")


def test_another_window_takes_the_game_and_gives_it_back(chrome, fake):
    show(chrome, fake, "harbour")
    first = fake.now
    chrome.js("window.other = new WebSocket(`ws://${location.host}/ws/harbour`); 0")
    until(lambda: fake.now and fake.now is not first)
    chrome.wait("document.querySelector('#again').checkVisibility()")
    assert "another window" in text(chrome, "#message p")
    second = fake.now
    time.sleep(1)
    assert fake.now is second  # the page does not fight for it
    push(chrome, "#again")
    until(lambda: fake.now is not second)
    chrome.wait("document.querySelector('#message').hidden")
    # The same message comes when the game or the program was closed.
    for reason, words in (
        ("The game was closed.", "The game was closed"),
        ("The player was closed.", "The player program has stopped"),
    ):
        before = fake.now
        before.say(type="closed", reason=reason)
        chrome.wait("document.querySelector('#again').checkVisibility()")
        assert text(chrome, "#message h2") == words
        push(chrome, "#again")
        chrome.wait("document.querySelector('#message').hidden")
        until(lambda before=before: fake.now and fake.now is not before)
    fake.now.say(type="error", text="The game asked for something unknown.")
    chrome.wait("document.querySelector('#again').checkVisibility()")
    assert "something unknown" in text(chrome, "#message p")


def test_a_page_with_a_missing_part_says_so(chrome, fake):
    chrome("Network.enable")
    chrome("Network.setCacheDisabled", cacheDisabled=True)
    chrome("Network.setBlockedURLs", urls=["*/tape.js"])
    try:
        chrome("Page.navigate", url=fake.url)
        says = "document.querySelector('#library-says')?.textContent"
        chrome.wait(f"/could not be loaded/.test({says})")
    finally:
        chrome("Network.setBlockedURLs", urls=[])
        chrome("Network.setCacheDisabled", cacheDisabled=False)


def test_a_program_that_does_not_answer_is_named_in_the_library(chrome, fake):
    show(chrome, fake)
    chrome("Network.enable")
    chrome("Network.setBlockedURLs", urls=["*/api/games*"])
    try:
        chrome.js("document.querySelector('#look-again').click()")
        says = "document.querySelector('#library-says').textContent"
        chrome.wait(f"/does not answer/.test({says})")
    finally:
        chrome("Network.setBlockedURLs", urls=[])


# ---- sound and speed ---------------------------------------------------------------


LISTEN = """
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (to, ...rest) {
    if (to === this.context.destination) {
      window.output = new AnalyserNode(window.context = this.context);
      connect.call(this, output);
    }
    return connect.call(this, to, ...rest);
  };
  window.heard = async seconds => {
    const wave = new Float32Array(2048), end = performance.now() + 1000 * seconds;
    let loudest = 0, quietest = 9;
    while (performance.now() < end) {
      await new Promise(done => setTimeout(done, 15));
      output.getFloatTimeDomainData(wave);
      const most = Math.max(...wave.map(Math.abs));
      [loudest, quietest] = [Math.max(loudest, most), Math.min(quietest, most)];
    }
    return [quietest, loudest];
  };"""


def test_the_game_is_heard_without_gaps_and_the_volume_works(chrome, fake):
    script = chrome("Page.addScriptToEvaluateOnNewDocument", source=LISTEN)
    show(chrome, fake, "harbour")
    chrome("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])
    push(chrome, "#title")
    chrome.wait("window.context?.state === 'running'")
    time.sleep(0.5)
    quietest, loudest = chrome.js("heard(2)")
    # The tone is 0.183 loud, and 70% of the volume is 0.49 of that.
    assert 0.07 < quietest and 0.08 < loudest < 0.1
    volume = """const range = document.querySelector("#volume");
        range.value = %d;
        range.dispatchEvent(new Event("input"));
        return 0"""
    chrome.js(volume % 100)
    time.sleep(0.4)
    assert chrome.js("heard(0.5)")[1] > 0.17
    push(chrome, "#sound")
    until(lambda: not fake.now.sound)
    time.sleep(0.4)
    assert chrome.js("heard(0.3)")[1] < 1e-3
    push(chrome, "#sound")
    until(lambda: fake.now.sound)
    push(chrome, "#pause")
    time.sleep(0.4)
    assert chrome.js("heard(0.3)")[1] < 1e-3
    chrome.js("localStorage.clear()")
    assert chrome.problems == []


MEASURE = """const upper = document.querySelector("#upper").getContext("2d");
  const seen = [], gaps = [], start = performance.now();
  for (let last = start; last - start < 5000;) {
    const now = await new Promise(requestAnimationFrame);
    if (seen.length) gaps.push(now - last);
    last = now;
    await null;
    const [a, b] = upper.getImageData(0, 0, 1, 1).data;
    seen.push(a + 256 * b);
  }
  const shown = new Set(seen);
  gaps.sort((a, b) => a - b);
  return {shown: shown.size, played: Math.max(...seen) - Math.min(...seen) + 1,
    refreshes: seen.length, slow: gaps[Math.floor(gaps.length * 0.99)]}"""


def test_sixty_pictures_a_second_are_all_shown(chrome, fake):
    """256x384 pixels with sound. A picture may come late once in a while on a busy
    computer, but no more than that."""
    show(chrome, fake, "comet")
    push(chrome, "#title")
    time.sleep(1)
    result = chrome.js(MEASURE)
    print(result)
    assert result["played"] > 280, result
    if result["refreshes"] > 295:  # or the browser itself was too slow for all
        assert result["shown"] >= 0.97 * result["played"], result


# ---- for everybody -----------------------------------------------------------------


def test_a_phone_plays_with_its_thumbs(chrome, fake):
    show(chrome, fake, "comet", 390, 844)
    for name in ("l", "r", "x", "y", "a", "b", "start", "select"):
        assert not hidden(chrome, f"[data-hold={name}]"), name

    def finger(kind: str, *points: list) -> None:
        chrome(
            "Input.dispatchTouchEvent",
            type=kind,
            touchPoints=[{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)],
        )

    cross, a, b = (
        chrome.centre(what) for what in ("#cross", "[data-hold=a]", "[data-hold=b]")
    )
    finger("touchStart", [cross[0] - 45, cross[1]])
    until(lambda: held(fake) == ["left"])
    finger("touchMove", [cross[0] - 40, cross[1] - 40])
    until(lambda: held(fake) == ["left", "up"])
    finger("touchStart", [cross[0] - 40, cross[1] - 40], b)
    until(lambda: "b" in held(fake))
    finger("touchMove", [cross[0] - 40, cross[1] - 40], a)
    until(lambda: held(fake) == ["a", "left", "up"])
    finger("touchEnd")
    until(lambda: held(fake) == [])
    chrome.touch("#rewind", 0.3)
    until(lambda: [one["on"] for one in fake.said("rewind")] == [True, False])
    chrome.touch("#lower", 0.01)
    until(lambda: fake.said("touch")[-1:] == [{"type": "touch", "x": None}])

    show(chrome, fake, "moss", 390, 844)
    assert hidden(chrome, "[data-hold=l]") and hidden(chrome, "[data-hold=x]")
    assert not hidden(chrome, "[data-hold=b]")
    assert chrome.problems == []


SIZES_TO_FIT = [(1366, 650), (1280, 800), (1920, 1080), (2560, 1440), (820, 1180)]
PHONES = [(390, 844), (360, 640), (844, 390)]


@pytest.mark.parametrize(("width", "height"), SIZES_TO_FIT + PHONES)
@pytest.mark.parametrize("name", ["moss", "harbour", "comet"])
def test_picture_and_controls_are_in_sight_at_once(chrome, fake, name, width, height):
    show(chrome, fake, name, width, height)
    controls = ["#upper", "#rewind", "#tape", "#pause", "#keep", "#leave"]
    if name == "comet":
        controls.append("#lower")
    if (width, height) in PHONES:
        controls += ["[data-hold=down]", "[data-hold=a]", "[data-hold=start]"]
    outside = chrome.js(
        f"""return {json.dumps(controls)}.filter(selector => {{
          const box = document.querySelector(selector).getBoundingClientRect();
          return box.width < 20 || box.left < -1 || box.top < -1
            || box.right > innerWidth + 1 || box.bottom > innerHeight + 1;
        }})"""
    )
    assert outside == []
    assert chrome.js("document.documentElement.scrollWidth") <= width
    assert chrome.js("document.documentElement.scrollHeight") <= height
    apart = chrome.js(
        """const box = id => document.getElementById(id).getBoundingClientRect();
        return box("deck").top - box("screens").bottom"""
    )
    assert apart >= 0


@pytest.mark.parametrize("name", ["", "comet"])
def test_everything_that_can_be_operated_has_a_name(chrome, fake, name):
    show(chrome, fake, name)
    nodes = chrome("Accessibility.getFullAXTree")["nodes"]
    roles = {"button", "combobox", "slider", "link", "application", "searchbox"}
    named = [
        (node["role"]["value"], node.get("name", {}).get("value", ""))
        for node in nodes
        if not node["ignored"] and node["role"]["value"] in roles
    ]
    assert len(named) >= (14 if name else 5)
    assert all(label for _, label in named), named


def light(colour: str) -> float:
    colour = colour.lstrip("#")
    if len(colour) == 3:
        colour = "".join(2 * part for part in colour)
    parts = [int(colour[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def test_words_can_be_read_on_every_ground():
    """The contrast of all the pairs of colours that carry words, in both schemes."""
    css = (FILES / "look.css").read_text(encoding="utf-8")
    first, dark = css.split("@media (prefers-color-scheme: dark)", 1)
    colours = {}
    for name, part in (("light", first), ("dark", dark.split("*, ::before")[0])):
        found = dict(colours.get("light", {}))
        for line in part.split(";"):
            key, _, value = line.rpartition("--")[2].partition(":")
            if value.strip().startswith("#") and " " not in value.strip():
                found[key.strip()] = value.strip()
        colours[name] = found
    pairs = [("ink", ground) for ground in ("ground", "field", "raised")]
    pairs += [("soft", ground) for ground in ("ground", "field", "raised")]
    pairs += [("on-now", "now"), ("on-back", "back"), ("on-flood", "flood")]
    pairs += [("back", "ground"), ("ground", "ink")]
    for scheme, known in colours.items():
        assert known["ground"] != colours["light"]["ground"] or scheme == "light"
        for one, other in pairs:
            low, high = sorted((light(known[one]), light(known[other])))
            assert (high + 0.05) / (low + 0.05) >= 4.5, (scheme, one, other)


def test_the_shared_files_are_the_same_as_on_the_public_page():
    for name in ("look.css", "wake.js", "speaker.js", "anybody.woff2"):
        assert (FILES / name).read_bytes() == (ROOT / "web" / name).read_bytes(), name
    assert (FILES / "anybody-licence.txt").is_file()


def test_the_page_asks_nothing_from_other_places():
    for path in FILES.iterdir():
        if path.suffix in {".html", ".js", ".css"}:
            found = path.read_text(encoding="utf-8").replace("http://www.w3.org/", "")
            assert "http://" not in found and "https://" not in found, path.name
