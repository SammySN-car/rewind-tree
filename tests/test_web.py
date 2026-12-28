"""The page in `web/`, driven in a real Chrome through its debugging port."""

from __future__ import annotations

import base64
import contextlib
import functools
import json
import os
import runpy
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from rewind_tree.env import ACTIONS
from rewind_tree.search import Node, open_env, search

ROOT = Path(__file__).resolve().parents[1]
ENGINE = """
  const {Game, Timeline, firstNode} = await import("./game.js");
  const {newRun, search} = await import("./search.js");
  const bytes = async path => new Uint8Array(await (await fetch(path)).arrayBuffer());
  const wasm = await WebAssembly.compile(await bytes("rewind_gb.wasm"));
  const rom = await bytes("../roms/libbet/libbet.gb");
"""


def find_chrome() -> str | None:
    if chosen := os.environ.get("CHROME"):
        return chosen
    names = ("google-chrome", "google-chrome-stable", "chromium", "chrome")
    folders = [os.environ.get(key) for key in ("PROGRAMFILES", "PROGRAMFILES(X86)")] + [
        "/Applications/Google Chrome.app/Contents/MacOS"
    ]
    paths = [
        Path(folder) / name
        for folder in folders
        if folder
        for name in ("Google/Chrome/Application/chrome.exe", "Google Chrome")
    ]
    found = [path for name in names if (path := shutil.which(name))]
    found += [str(path) for path in paths if path.is_file()]
    return found[0] if found else None


class Socket:
    """Just enough of a WebSocket client for messages of text."""

    def __init__(self, url: str) -> None:
        host, path = url.removeprefix("ws://").split("/", 1)
        name, port = host.split(":")
        self.socket = socket.create_connection((name, int(port)), timeout=60)
        self.file = self.socket.makefile("rb")
        key = base64.b64encode(os.urandom(16)).decode()
        self.socket.sendall(
            f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        assert b"101" in self.file.readline()
        while self.file.readline() != b"\r\n":
            pass

    def send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        size = len(data)
        if size < 126:
            head = struct.pack("!BB", 0x81, 0x80 | size)
        elif size < 65536:
            head = struct.pack("!BBH", 0x81, 0x80 | 126, size)
        else:
            head = struct.pack("!BBQ", 0x81, 0x80 | 127, size)
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
        self.socket.sendall(head + mask + masked)

    def receive(self) -> str:
        message, last = b"", False
        while not last:
            first, size = self.file.read(2)
            if size == 126:
                (size,) = struct.unpack("!H", self.file.read(2))
            elif size == 127:
                (size,) = struct.unpack("!Q", self.file.read(8))
            message += self.file.read(size)
            last = bool(first & 0x80)
        return message.decode()


class Page:
    """One tab. Errors on the page are collected in `problems`."""

    def __init__(self, url: str) -> None:
        self.socket, self.count, self.problems = Socket(url), 0, []
        self("Runtime.enable")
        self("Page.enable")

    def __call__(self, method: str, **params: object) -> dict:
        self.count += 1
        message = {"id": self.count, "method": method, "params": params}
        self.socket.send(json.dumps(message))
        while True:
            answer = json.loads(self.socket.receive())
            if answer.get("method") == "Runtime.exceptionThrown":
                self.problems.append(answer["params"]["exceptionDetails"])
            if answer.get("id") == self.count:
                assert "error" not in answer, answer
                return answer["result"]

    def js(self, code: str) -> object:
        """The value of an expression, or of what a block of code returns."""
        if "return " in code:
            code = f"""Promise.race([
                (async () => {{ {code} }})(),
                new Promise((_, fail) =>
                  setTimeout(() => fail(new Error("not done in 50 s")), 50_000)),
            ])"""
        answer = self(
            "Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True
        )
        assert "exceptionDetails" not in answer, answer["exceptionDetails"]
        return answer["result"].get("value")

    def wait(self, condition: str, seconds: float = 30) -> None:
        end = time.monotonic() + seconds
        while not self.js(condition):
            assert time.monotonic() < end, f"never true: {condition}; {self.status}"
            time.sleep(0.05)

    def open(self, url: str, width: int = 1280, height: int = 800) -> None:
        self(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=width < 600,
        )
        self("Emulation.setTouchEmulationEnabled", enabled=width < 600)
        self("Page.navigate", url=url)
        self.wait("!!document.querySelector('#watch:enabled')")

    @property
    def status(self) -> str:
        return self.js(
            "document.querySelector('#status, #library:not([hidden]) #library-says')"
            "?.textContent"
        )

    def fact(self, name: str) -> str:
        return self.js(f"document.querySelector('#{name}').textContent")

    def key(self, code: str, kind: str = "keyDown") -> None:
        self(
            "Input.dispatchKeyEvent", type=kind, code=code, key=code.replace("Key", "")
        )

    def tap(self, code: str, seconds: float = 0.05, *, held: str = "") -> None:
        for name in filter(None, (held, code)):
            self.key(name)
        time.sleep(seconds)
        for name in filter(None, (code, held)):
            self.key(name, "keyUp")

    def centre(self, selector: str) -> list[float]:
        return self.js(
            f"""const e = document.querySelector('{selector}');
            const box = e.getBoundingClientRect();
            return [box.x + box.width / 2, box.y + box.height / 2]"""
        )

    def press_enter(self, key: str = "Enter") -> None:
        code = {"Enter": 13, " ": 32}[key]
        named = {"key": key, "code": key if code == 13 else "Space"}
        self(
            "Input.dispatchKeyEvent",
            type="keyDown",
            text="\r" if code == 13 else " ",
            windowsVirtualKeyCode=code,
            **named,
        )
        self("Input.dispatchKeyEvent", type="keyUp", **named)

    def click(self, x: float, y: float) -> None:
        for kind in ("mousePressed", "mouseReleased"):
            self(
                "Input.dispatchMouseEvent",
                type=kind,
                x=x,
                y=y,
                button="left",
                clickCount=1,
            )

    def touch(self, selector: str, seconds: float) -> None:
        x, y = self.js(
            f"""const e = document.querySelector('{selector}');
            e.scrollIntoView({{block: "center"}});
            const box = e.getBoundingClientRect();
            return [box.x + box.width / 2, box.y + box.height / 2]"""
        )
        points = [{"x": x, "y": y}]
        self("Input.dispatchTouchEvent", type="touchStart", touchPoints=points)
        time.sleep(seconds)
        self("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def picture(self, path: Path) -> None:
        data = self("Page.captureScreenshot", format="png")["data"]
        Path(path).write_bytes(base64.b64decode(data))


def test_a_build_without_the_target_says_how_to_get_it(monkeypatch, tmp_path):
    def cargo(command, check=False, **_):
        done = subprocess.CompletedProcess(command, 101)
        if check:
            done.check_returncode()
        return done

    monkeypatch.setattr(subprocess, "run", cargo)
    monkeypatch.setattr("sys.argv", ["build.py", "--out", str(tmp_path / "new.wasm")])
    with pytest.raises(SystemExit, match="rustup target add wasm32") as stopped:
        runpy.run_path(str(ROOT / "web" / "build.py"), run_name="__main__")
    assert "\n" not in stopped.value.code
    assert not list(tmp_path.iterdir())


class Quiet(SimpleHTTPRequestHandler):
    """Keeps its connections. With a new one for each file, a busy machine of GitHub
    lost one of the many thousand now and then."""

    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # or every small answer waits for a moment

    def end_headers(self) -> None:
        sent = b"".join(getattr(self, "_headers_buffer", ())).lower()
        if b"content-length:" not in sent:
            self.send_header("Connection", "close")  # which says where the answer ends
        super().end_headers()

    def log_message(self, *_: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    """Lets many requests wait: a busy machine refuses them when only 5 may."""

    request_queue_size = 128


@contextlib.contextmanager
def tab(profile: Path, *more: str):
    """A page in a new Chrome that belongs only to the tests. `more` are options."""
    chrome = find_chrome()
    if not chrome:
        pytest.skip("Chrome is not installed; set CHROME to its path")
    options = ["--headless=new", "--remote-debugging-port=0", "--no-first-run"]
    options += ["--no-default-browser-check", "--disable-extensions", "--disable-gpu"]
    options.append("--mute-audio")  # the page plays as always, but nobody hears it
    options += more
    if os.environ.get("CI"):
        options.append("--no-sandbox")  # not allowed on some build machines
    process = subprocess.Popen(
        [chrome, *options, f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    page = None
    try:
        port, end = "", time.monotonic() + 40
        while "\n" not in port:
            assert time.monotonic() < end, "Chrome did not start"
            time.sleep(0.1)
            with contextlib.suppress(OSError):  # not there yet, or being written
                port = (profile / "DevToolsActivePort").read_text()
        port = port.split("\n")[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json") as answer:
            tabs = json.load(answer)
        page = Page(
            next(tab for tab in tabs if tab["type"] == "page")["webSocketDebuggerUrl"]
        )
        yield page
    finally:
        if page:
            page.socket.send(json.dumps({"id": 0, "method": "Browser.close"}))
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    """A page in a new Chrome, and the address of the files, both only for tests."""
    handler = functools.partial(Quiet, directory=str(ROOT))
    server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tab(tmp_path_factory.mktemp("chrome")) as page:
            yield page, f"http://127.0.0.1:{server.server_port}/web/"
    finally:
        server.shutdown()
        server.server_close()


def said(number: int, node: Node, best: int) -> str:
    return (
        f"Move {number}: column {node.x + 1}, row {node.y + 1}. "
        f"Score {node.score} of {best}."
    )


@pytest.fixture(scope="module")
def route():
    """The first moves of the AI's best route on the floor the page opens with, one with
    a jump, as (direction, jump, what the page should say)."""
    result = search("undo", floor=2, seed=107, core="auto")
    nodes = [result.nodes[index] for index in result.path(len(result.nodes) - 1)[:8]]
    moves = [
        (*ACTIONS[node.inputs[-1]], said(number, node, result.max_score))
        for number, node in enumerate(nodes, 1)
    ]
    assert len(moves) == 8 and any(jump for _, jump, _ in moves)
    return moves


def play(page: Page, moves: list) -> None:
    for direction, jump, expected in moves:
        page.tap(f"Arrow{direction.title()}", held="KeyX" if jump else "")
        page.wait(f"document.querySelector('#status').textContent === '{expected}'")


@pytest.mark.parametrize(
    ("rule", "floor", "seed"),
    [("undo", 2, 8), ("undo-4", 3, 105), ("restart", 1, 110), ("restart", 4, 104)]
    + [("archive", 2, 109), ("archive-progress", 5, 107), ("none", 2, 104)],
)
def test_a_search_in_the_browser_is_the_same_as_in_python(browser, rule, floor, seed):
    """Every move: the same parent, inputs, tile, score, kind and number of frames."""
    page, url = browser
    page.open(url)
    expected = search(rule, floor, seed, budget=20_000, core="auto")
    result = page.js(
        f"""{ENGINE}
        const game = new Game(wasm, rom, {floor}, {seed});
        const {{timeline}} = game, run = newRun(firstNode(game));
        const play = search(game, run, "{rule}", {seed}, 20000);
        for (let turn; !(turn = play.next()).done;)
          if (typeof turn.value === "number") timeline.play(turn.value);
          else timeline.goTo(turn.value);
        const index = new Map(run.nodes.map((node, i) => [node, i]));
        return {{won: run.won, frames: run.spent, moves: run.moves, falls: run.falls,
          rewinds: run.rewinds, best_score: run.best, max_score: game.maxScore,
          nodes: run.nodes.map(n => [index.get(n.parent) ?? -1, n.inputs, n.x, n.y,
            n.score, n.kind, n.depth, n.time, n.spent])}}"""
    )
    nodes = [
        [n.parent, list(n.inputs), n.x, n.y, n.score, n.kind, n.depth]
        + [n.route_frames, n.spent]
        for n in expected.nodes
    ]
    assert result.pop("nodes") == nodes
    assert result == {name: getattr(expected, name) for name in result}
    assert expected.falls  # or the rule would have had nothing to do


def test_any_frame_of_any_branch_comes_back_exactly(browser):
    """All of the machine and its picture, for frames in seven branches."""
    page, url = browser
    page.open(url)
    checked, branches, bytes_per_minute = page.js(
        f"""{ENGINE}
        const {{timeline, machine}} = new Game(wasm, rom, 2, 8);
        const seen = [];
        let random = 1;
        const next = n => (random = random * 48271 % 2147483647) % n;
        for (let branch = 0; branch < 7; branch++) {{
          if (branch) timeline.goTo(seen[next(seen.length)]);
          for (let i = 0, held = 0; i < 400; i++) {{
            if (i % 9 === 0) held = next(3) ? 0 : 1 << next(5);
            timeline.play(held, true);
            seen.push({{...timeline.here(), state: machine.state().slice(),
              picture: timeline.picture}});
          }}
        }}
        const same = (a, b) => a.every((value, i) => value === b[i]);
        const pictures = new Set();
        for (let i = 0; i < 500; i++) {{
          const then = seen[next(seen.length)];
          timeline.goTo(then);
          if (!same(then.state, machine.state())) throw new Error("another state");
          if (!same(then.picture, timeline.picture)) throw new Error("another picture");
          if (timeline.time !== then.time) throw new Error("another time");
          pictures.add(then.picture.join(""));
        }}
        timeline.goTo({{stretch: seen.at(-1).stretch, time: 0}});
        if (!same(timeline.first, machine.state())) throw new Error("another start");
        const size = Timeline.size(seen);
        return [pictures.size, new Set(seen.map(at => at.stretch)).size,
          size.bytes / size.frames * 60 * 60]"""
    )
    assert checked > 50 and branches == 7
    assert bytes_per_minute < 150_000


def test_play_rewind_and_branch_with_the_keyboard(browser, route):
    page, url = browser
    page.open(url)
    play(page, route)
    assert page.fact("moves") == "8" and page.fact("rewinds") == "0"

    page.key("KeyR")
    page.wait("!document.querySelector('#badge').hidden")
    assert "Let go" in page.status
    time.sleep(1.5)
    page.key("KeyR", "keyUp")
    page.wait("document.querySelector('#badge').hidden")
    reached = int(page.status.split(":")[0].split()[1])
    assert reached < 8 and page.status.startswith(route[reached - 1][2])
    # Letting go never replays the move it was in the middle of.
    time.sleep(1)
    assert page.fact("moves") == "8"
    assert page.fact("rewinds") == "1"

    # Playing on makes a branch beside the old one, which is still there.
    page.js("document.querySelector('#restart').click()")
    play(page, route[:3])
    assert page.fact("moves") == "11"
    x, y = page.js(
        """const box = document.querySelector('#tree').getBoundingClientRect();
        return [box.x + 20, box.y + 20]"""
    )
    page.click(x + 8 * 18, y)
    assert page.status.startswith(route[7][2])
    page.click(x + 3 * 18, y + 20)
    assert page.status.startswith(route[2][2])
    # A click leaves the arrow keys with the game, so play goes on from there.
    play(page, route[3:5])
    assert page.fact("moves") == "13"

    # With the tree focused, the arrow keys move along it instead.
    page.js("document.querySelector('#tree').focus()")
    page.tap("Home")
    assert page.status.startswith("The start of the floor")
    page.tap("ArrowRight")
    assert page.status.startswith("Move 1:")
    page.tap("Enter")
    assert page.js("document.activeElement.id") == "screen"
    assert page.problems == []


def test_a_phone_can_play_with_touch(browser, route):
    page, url = browser
    page.open(url, 390, 844)
    assert page.js("document.documentElement.scrollWidth") == 390
    for direction, jump, expected in route:
        if jump:
            page.touch("[data-hold=a]", 0.05)
            assert page.js(
                "!!document.querySelector('[data-hold=a][aria-pressed=true]')"
            )
        page.touch(f"[data-hold={direction}]", 0.05)
        page.wait(f"document.querySelector('#status').textContent === '{expected}'")
        assert page.js("!document.querySelector('[data-hold=a][aria-pressed=true]')")
    page.touch("[data-hold=rewind]", 1.2)
    assert page.status.endswith("Now try something else.")
    assert int(page.status.split(":")[0].split()[1]) < 8
    assert page.problems == []


def test_watching_the_ai_and_taking_over(browser):
    page, url = browser
    page.open(url)
    expected = search("undo", floor=2, seed=107, core="auto")
    assert expected.won and expected.falls
    page.js("document.querySelector('#speed').value = '16'")
    page.js("document.querySelector('#watch').click()")
    page.wait("Number(document.querySelector('#moves').textContent) > 20")
    page.tap("ArrowLeft")
    button = "document.querySelector('#watch').textContent"
    assert page.js(button) == "Let the AI go on"
    page.wait(
        "/^(Move|You fell|From|No )/.test("
        "document.querySelector('#status').textContent)"
    )

    # What a visitor did in between must not change the rest of the search.
    page.js("document.querySelector('#restart').click()")
    page.tap("ArrowLeft")
    page.wait("document.querySelector('#status').textContent.startsWith('Move 1:')")
    page.js("document.querySelector('#speed').value = '0'")
    page.js("document.querySelector('#watch').click()")
    page.wait(f"{button} === 'Watch the AI'", 60)
    assert page.status.startswith(
        f"The AI cleared the floor after {expected.moves:,} random moves, "
        f"{expected.falls} falls and {expected.rewinds} rewinds "
        f"({int(expected.frames * 70224 / 4194304 // 60)} min "
        f"{int(expected.frames * 70224 / 4194304 % 60)} s of play)"
    )
    assert page.problems == []


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_the_ai_is_shown_rewinding_unless_less_motion_is_wanted(browser, motion):
    page, url = browser
    wanted = [{"name": "prefers-reduced-motion", "value": motion}]
    page("Emulation.setEmulatedMedia", features=wanted)
    page.open(url)
    shown = page.js(
        """const get = id => document.querySelector("#" + id);
        let shown = 0;
        new MutationObserver(() => { shown += !get("badge").hidden; })
          .observe(get("badge"), {attributes: true});
        get("speed").value = "16";
        get("watch").click();
        while (get("rewinds").textContent !== "2")
          await new Promise(done => setTimeout(done, 20));
        await new Promise(done => setTimeout(done, 200));
        return shown"""
    )
    page("Emulation.setEmulatedMedia", features=[])
    assert (shown > 0) == (motion == "no-preference")


def test_you_are_here_is_right_when_somebody_interrupts_a_rewind(browser):
    """The AI goes back from move 7 to move 3, and a key is pressed on the way."""
    page, url = browser
    wanted = {"color-scheme": "light", "reduced-motion": "no-preference"}
    features = [{"name": f"prefers-{key}", "value": wanted[key]} for key in wanted]
    page("Emulation.setEmulatedMedia", features=features)
    page.open(url)
    before, after = page.js(
        """const get = id => document.getElementById(id);
        const frame = () => new Promise(done => requestAnimationFrame(done));
        const here = () => {  // the move with a frame in the colour of "you are here"
          const canvas = get("branches"), line = canvas.getContext("2d")
            .getImageData(0, 20, canvas.width, 1).data;
          for (let x = 0; x < canvas.width; x++)
            if (line[4 * x] === 255 && line[4 * x + 1] === 198) return (x - 10) / 18;
        };
        get("rule").value = "undo-4";
        get("watch").click();
        while (get("badge").hidden) await frame();
        await frame();
        const before = here(), key = {code: "ArrowLeft", bubbles: true};
        get("screen").dispatchEvent(new KeyboardEvent("keydown", key));
        for (let i = 0; i < 3; i++) await frame();
        const after = here();
        get("screen").dispatchEvent(new KeyboardEvent("keyup", key));
        return [before, after]"""
    )
    page("Emulation.setEmulatedMedia", features=[])
    assert round(before) > 3 and round(after) == 3
    assert page.problems == []


def test_sound_never_changes_the_game(browser):
    """The same buttons and rewinds, with sound switched on and off in between, lead to
    the same states."""
    page, url = browser
    page.open(url)
    loudest = page.js(
        f"""{ENGINE}
        const games = [0, 1].map(() => new Game(wasm, rom, 2, 107));
        const [quiet, loud] = games.map(game => game.timeline);
        let random = 1, loudest = 0;
        const next = n => (random = random * 48271 % 2147483647) % n;
        const compare = what => {{
          const other = loud.machine.state();
          if (!quiet.machine.state().every((word, i) => word === other[i]))
            throw new Error(`another state after ${{what}}`);
        }};
        for (let round = 0; round < 12; round++) {{
          for (let i = 0, held = 0; i < 150; i++) {{
            if (i % 9 === 0) held = next(3) ? 0 : 1 << next(5);
            quiet.play(held);
            loud.play(held, false, round % 4 === 3 ? 0 : 48000);
            const sound = loud.machine.samples();
            if (i > 5) loudest = Math.max(loudest, ...sound);
            compare("a frame");
          }}
          const time = next(quiet.time);
          loud.soundSince(time, 48000, new Map());
          for (const line of [quiet, loud]) line.goTo({{stretch: line.stretch, time}});
          compare("a rewind");
        }}
        return loudest"""
    )
    assert loudest > 2000  # there was something to hear


def test_rewinding_plays_what_was_heard_backwards(browser):
    page, url = browser
    page.open(url)
    alike, turned, faster = page.js(
        f"""{ENGINE}
        const {{turnRound}} = await import("./sound.js");
        const {{timeline}} = new Game(wasm, rom, 2, 107), heard = [];
        for (let i = 0; i < 300; i++) {{
          timeline.play(i % 60 < 3 ? 4 >> (i / 60 & 1) : 0, false, 48000);
          heard.push(timeline.machine.samples());
        }}
        // Samples made later may begin at another point of the same wave.
        const alike = (one, other) => Math.max(...[-2, 0, 2].map(shift => {{
          let same = 0, a = 1, b = 1;
          for (let i = 2; i < one.length - 4; i++) {{
            const [x, y] = [one[i], other[i + shift]];
            [same, a, b] = [same + x * y, a + x * x, b + y * y];
          }}
          return same / Math.sqrt(a * b);
        }}));
        const known = new Map();
        let least = 1, loud = 0;
        while (timeline.time > 100) {{  // two frames at a time, as on a slow screen
          const time = timeline.time - 2;
          const parts = timeline.soundSince(time, 48000, known);
          for (const [i, part] of parts.entries()) {{
            const then = heard[time + 1 - i];
            if (Math.max(...then) < 1000) continue;
            loud++;
            least = Math.min(least, alike(part, then));
          }}
          timeline.goTo({{stretch: timeline.stretch, time}});
        }}
        if (loud < 20) throw new Error("too little to hear");
        const parts = [[5, 6, 7, 8], [1, 2, 3, 4]].map(part => new Int16Array(part));
        return [least, [...turnRound(parts, 2)], [...turnRound(parts, 1)]]"""
    )
    assert alike > 0.9
    # Left stays left. Twice as fast, each sample is the mean of two, and quieter.
    assert turned == [7, 8, 5, 6, 3, 4, 1, 2]
    assert faster == [4, 4, 1, 2]


def test_sound_comes_out_whole_although_frames_come_unevenly(browser):
    """`speaker.js` on a clock of our own: three seconds of a tone, sent like frames on
    a busy computer, then nothing, then a tone that starts at its loudest."""
    page, url = browser
    page.open(url)
    result = page.js(
        """const context = new OfflineAudioContext(2, 4.5 * 48000, 48000);
        await context.audioWorklet.addModule("speaker.js");
        const speaker = new AudioWorkletNode(context, "speaker",
          {numberOfInputs: 0, outputChannelCount: [2]});
        speaker.connect(context.destination);
        const tone = i => Math.round(16000 * Math.cos(i * 0.05));
        const sent = [];
        const send = async (at, count, fresh) => {
          await context.suspend(at);
          const samples = new Int16Array(2 * count);
          for (let i = 0; i < count; i++) {
            samples[2 * i] = tone(sent.length);
            samples[2 * i + 1] = -samples[2 * i];
            sent.push(samples[2 * i]);
          }
          speaker.port.postMessage({samples, fresh});
          await new Promise(done => setTimeout(done, 1));
          context.resume();
        };
        const plan = [];
        for (let i = 0; i < 180; i++)  // up to 25 ms late
          plan.push(send((i + 1) / 60 + [0, 0.012, 0.003, 0.025][i % 4], 800, i === 0));
        plan.push(send(3.6, 4800, true));
        const sound = await context.startRendering();
        await Promise.all(plan);
        const [left, right] = [0, 1].map(side => sound.getChannelData(side));
        const steps = left.map((value, i) => i ? Math.abs(value - left[i - 1]) : 0);
        const begin = left.findIndex(value => value !== 0);
        // The cut at the start fades within 100 ms. From then on every sample counts.
        let from = begin, wrong = 0;
        const off = (i, at) => Math.abs(left[at] - sent[i] / 32768);
        let shift = 0, least = 9;
        for (let s = begin - 5; s < begin + 5; s++)
          if (off(9000, s + 9000) + off(9031, s + 9031) < least)
            [shift, least] = [s, off(9000, s + 9000) + off(9031, s + 9031)];
        for (let i = 4800; i < 180 * 800 - 2; i++) wrong += off(i, i + shift) > 1e-4;
        const most = values => values.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
        const peak = (a, b) => most(left.slice(a * 48000, b * 48000));
        return {wrong, begin: begin / 48000, step: most(steps),
          silence: peak(3.2, 3.55), again: peak(3.65, 3.7), end: peak(3.9, 4.5),
          sides: most(left.map((value, i) => value + right[i]))}"""
    )
    assert result["wrong"] == 0
    assert 0.03 < result["begin"] < 0.1  # how late it is
    # The tone itself moves by 0.0245 at most: more would be a click.
    assert result["step"] < 0.027
    assert result["silence"] < 1e-3 and result["end"] < 1e-3 < 0.4 < result["again"]
    assert result["sides"] < 1e-6


LISTEN = """
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (to, ...rest) {
    if (to === this.context.destination) {
      window.output = new AnalyserNode(window.context = this.context);
      connect.call(this, output);
    }
    return connect.call(this, to, ...rest);
  };
  window.loudest = async seconds => {
    const wave = new Float32Array(2048), end = performance.now() + 1000 * seconds;
    let loudest = 0;
    while (performance.now() < end) {
      await new Promise(done => setTimeout(done, 15));
      output.getFloatTimeDomainData(wave);
      loudest = Math.max(loudest, ...wave.map(Math.abs));
    }
    return loudest;
  };"""


def test_when_the_page_makes_a_sound(browser):
    page, url = browser
    script = page("Page.addScriptToEvaluateOnNewDocument", source=LISTEN)["identifier"]
    page.open(url)
    page("Page.removeScriptToEvaluateOnNewDocument", identifier=script)
    page.tap("ArrowUp")
    page.wait("document.querySelector('#status').textContent.startsWith('Move 1')")
    assert page.fact("sound") == "Sound: off" and page.js("!window.context")

    def switch() -> None:
        page.js("document.querySelector('#sound').focus()")
        page.press_enter()

    def loudest(seconds: float = 0.6) -> float:
        time.sleep(0.25)  # what was still under way
        return page.js(f"loudest({seconds})")

    def ai(speed: str) -> None:
        page.js(f"document.querySelector('#speed').value = '{speed}'")
        page.js("document.querySelector('#watch').click()")

    switch()
    page.wait("window.context?.state === 'running'")
    assert page.fact("sound") == "Sound: on"
    assert loudest() < 1e-3  # nothing is being played
    ai("1")
    assert 0.02 < loudest(2) < 0.5
    ai("1")  # pause
    assert page.fact("watch") == "Let the AI go on" and loudest() < 1e-3
    page.key("KeyR")
    assert loudest(1.5) > 0.01
    page.key("KeyR", "keyUp")
    ai("4")
    assert loudest(1.5) < 1e-3

    page.js("document.querySelector('#speed').value = '1'")
    hide = """Object.defineProperty(document, "hidden",
          {value: %s, configurable: true});
        document.dispatchEvent(new Event("visibilitychange"))"""
    page.js(hide % "true")
    page.wait("context.state === 'suspended'", 5)
    page.js(hide % "false")
    page.wait("context.state === 'running'", 5)
    assert loudest(2) > 0.02
    switch()
    assert page.fact("sound") == "Sound: off" and loudest() < 1e-3
    assert page.problems == []


def choose(page: Page, menu: str, value: str, *, mouse: bool) -> None:
    """Chrome shows the list of a menu in its own window, which tests cannot click."""
    if mouse:
        page.click(*page.centre(menu))
        page.tap("Escape")
        page.click(*page.centre(menu))
    else:
        page.js(f"document.querySelector('{menu}').focus()")
        page.tap("Tab", 0)
        page.js(f"document.querySelector('{menu}').focus()")
    page.js(
        f"""const menu = document.querySelector('{menu}');
        menu.value = '{value}';
        menu.dispatchEvent(new Event("change", {{bubbles: true}}));
        return 0"""
    )


FOCUS = "document.activeElement.id"


def test_after_a_choice_with_the_mouse_the_keys_play(browser):
    page, url = browser
    page.open(url)
    choose(page, "#speed", "1", mouse=True)
    assert page.js(FOCUS) == "screen"
    choose(page, "#floor", "3", mouse=False)
    assert page.js(FOCUS) == "floor"  # who uses the keyboard goes on choosing
    choose(page, "#floor", "2", mouse=True)
    page.tap("ArrowUp")
    page.wait("document.querySelector('#status').textContent.startsWith('Move 1:')")

    # A click on this button must not leave Space with it either.
    page.click(*page.centre("#restart"))
    assert page.status.startswith("The start")
    page.tap("ArrowUp", held="Space")
    page.wait("/^(Move|From)/.test(document.querySelector('#status').textContent)")
    assert page.js(FOCUS) == "screen" and page.problems == []


def test_other_keys_do_not_end_a_rewind_after_a_click_on_its_button(browser, route):
    page, url = browser
    page.open(url)
    play(page, route[:4])
    page.js("document.querySelector('[data-hold=rewind]').focus()")
    page.key("KeyR")
    page.wait("!document.querySelector('#badge').hidden")
    page.tap("KeyQ")
    time.sleep(0.1)
    assert page.js("!document.querySelector('#badge').hidden")
    page.key("KeyR", "keyUp")
    page.wait("document.querySelector('#badge').hidden")

    # The same while the mouse holds the button.
    x, y = page.centre("[data-hold=rewind]")
    mouse = {"x": x, "y": y, "button": "left", "clickCount": 1}
    page("Input.dispatchMouseEvent", type="mousePressed", **mouse)
    page.wait("!document.querySelector('#badge').hidden")
    page.tap("KeyQ")
    time.sleep(0.1)
    assert page.js("!document.querySelector('#badge').hidden")
    page("Input.dispatchMouseEvent", type="mouseReleased", **mouse)
    page.wait("document.querySelector('#badge').hidden")


def test_the_words_are_right_when_the_ai_is_interrupted(browser):
    page, url = browser
    wanted = [{"name": "prefers-reduced-motion", "value": "no-preference"}]
    page("Emulation.setEmulatedMedia", features=wanted)
    page.open(url)
    rewinding = """document.querySelector("#rule").value = "restart";
        document.querySelector("#watch").click();
        while (document.querySelector("#badge").hidden)
          await new Promise(done => requestAnimationFrame(done));
        const key = {code: "KeyR", bubbles: true};
        document.body.dispatchEvent(new KeyboardEvent("keydown", key));
        document.body.dispatchEvent(new KeyboardEvent("keyup", key));
        return 0"""
    page.js(rewinding)
    page("Emulation.setEmulatedMedia", features=[])
    assert page.fact("watch") == "Let the AI go on"
    assert page.status.startswith("The start of the floor")

    page.js("document.querySelector('#watch').click()")
    page.wait("document.querySelector('#status').textContent.startsWith('The AI is')")
    page.key("ArrowLeft")
    assert "AI is playing" not in page.status
    page.key("ArrowLeft", "keyUp")
    page.js("document.querySelector('#watch').click()")
    choose(page, "#rule", "undo", mouse=False)
    assert "stopped" in page.status and page.fact("watch") == "Watch the AI"


def test_no_game_of_the_visitor_is_lost(browser, route):
    """The AI, another floor and another layout all start new games. One button brings
    back every game that the visitor has played in, and only those."""
    page, url = browser
    page.open(url)
    hidden = "document.querySelector('#mine').hidden"
    play(page, route[:3])
    page.js("document.querySelector('#watch').click()")
    page.wait("document.querySelector('#moves').textContent !== '0'")
    assert "Your own game is kept" in page.status and not page.js(hidden)
    choose(page, "#floor", "3", mouse=True)  # nobody but the AI played before this
    page.js("document.querySelector('#mine').click()")
    assert page.status.startswith(route[2][2])
    page.wait("document.querySelector('#moves').textContent === '3'")
    assert page.js(hidden)
    play(page, route[3:4])  # it goes on as if nothing had happened

    page.js("document.querySelector('#seed').value = 3")
    page.js("document.querySelector('#seed').dispatchEvent(new Event('change'))")
    assert "Your last game is kept" in page.status
    for key in ("ArrowUp", "ArrowLeft", "ArrowRight"):
        page.tap(key, 0.1)
        time.sleep(0.8)
    second = page.fact("moves")
    assert second != "0"
    page.js("document.querySelector('#other').click()")
    seen = []
    for _ in range(3):
        page.js("document.querySelector('#mine').click()")
        time.sleep(0.1)
        seen.append(
            (page.js("document.querySelector('#seed').value"), page.fact("moves"))
        )
    assert seen == [("3", second), ("107", "4"), ("3", second)]
    assert page.problems == []


def test_a_blocked_move_is_explained(browser):
    """Against what the game does, for all moves on many tiles of two floors."""
    page, url = browser
    page.open(url)
    tried, blocked = page.js(
        f"""{ENGINE}
        const {{ACTIONS, BUTTON}} = await import("./game.js");
        const ways = Object.keys(BUTTON);
        let tried = 0, blocked = 0, random = 1;
        const next = n => (random = random * 48271 % 2147483647) % n;
        for (const [floor, seed] of [[2, 107], [5, 7]]) {{
          const game = new Game(wasm, rom, floor, seed), {{timeline}} = game;
          const step = action => {{
            const moves = game.step(action, false);
            for (;;) {{
              const {{value, done}} = moves.next();
              if (done) return value.kind;
              timeline.play(value);
            }}
          }};
          for (let i = 0; i < 40; i++) {{
            const at = timeline.here();
            for (let action = 0; action < 8; action++) {{
              timeline.goTo(at);
              const says = game.ahead(ways[action % 4], action < 4 ? 1 : 2).allowed;
              const works = step(action) !== "blocked";
              if (says !== works) throw new Error(`floor ${{floor}}, move ${{action}}`);
              tried++;
              blocked += !works;
            }}
            timeline.goTo(at);
            if (step(next(8)) === "won") break;
          }}
        }}
        return [tried, blocked]"""
    )
    assert tried > 400 and 100 < blocked < tried
    # White is where the page's first floor starts. To the left is a white tile, to the
    # right a striped one, and below nothing.
    page.tap("ArrowRight")
    page.wait("document.querySelector('#status').textContent.startsWith('From')")
    assert page.status == (
        "From a white tile you can go to white or dark ones. That one is striped."
    )
    page.tap("ArrowDown")
    page.wait("document.querySelector('#status').textContent === 'No tile there.'")
    marks = "[...document.querySelectorAll('#shades i')].map(tile => tile.className)"
    assert page.js(marks) == ["small", "small", "small", "here", ""]
    page.tap("ArrowLeft")
    page.wait("document.querySelector('#status').textContent.startsWith('Move 1:')")
    assert page.fact("moves") == "1"


def test_another_layout_has_trap_doors_that_can_be_avoided(browser):
    page, url = browser
    page.open(url)
    for floor in (1, 2, 3):
        page.js(f"document.querySelector('#floor').value = '{floor}'")
        for _ in range(3):
            page.js("document.querySelector('#other').click()")
            seed = int(page.js("document.querySelector('#seed').value"))
            env = open_env("auto", floor, seed)
            obs = env.start_obs
            env.close()
            assert obs.holes and obs.clearable_without_falls, (floor, seed)
    # Some layouts have none, and a number that somebody types is never changed.
    page.js("document.querySelector('#seed').value = '3'")
    page.js("document.querySelector('#seed').dispatchEvent(new Event('change'))")
    assert page.js("document.querySelector('#seed').value") == "3"


def test_the_last_picture_and_the_counts_are_up_to_date(browser):
    page, url = browser
    page.open(url)
    page.js("document.querySelector('#speed').value = '16'")
    page.js("document.querySelector('#watch').click()")
    page.wait("document.querySelector('#watch').textContent === 'Watch the AI'", 60)
    moves, stale = page.js(
        f"""{ENGINE}
        await new Promise(done => setTimeout(done, 100));
        const game = new Game(wasm, rom, 2, 107), run = newRun(firstNode(game));
        const {{timeline}} = game, play = search(game, run, "undo", 107, 60000);
        for (let turn; !(turn = play.next()).done;)
          if (typeof turn.value === "number") timeline.play(turn.value, true);
          else timeline.goTo(turn.value);
        const shown = document.querySelector("#screen").getContext("2d")
          .getImageData(0, 0, 160, 144).data;
        const greys = [255, 170, 85, 0];
        return [run.moves, timeline.picture.reduce((wrong, grey, i) =>
          wrong + (shown[4 * i] !== greys[grey]), 0)]"""
    )
    assert stale == 0 and page.fact("moves") == f"{moves:,}"

    # Moves that lead nowhere are counted at once as well, not at the next square.
    late = page.js(
        """const get = id => document.getElementById(id);
        get("speed").value = "1";
        get("watch").click();
        const seen = new Set();
        for (let i = 0; i < 240; i++) {
          await new Promise(done => requestAnimationFrame(done));
          seen.add(Number(get("moves").textContent));
        }
        return Math.max(...[...seen].map((n, i, all) => i ? n - all[i - 1] : 0))"""
    )
    assert late == 1


def test_the_arrow_keys_scroll_when_the_game_is_out_of_sight(browser):
    page, url = browser
    page.open(url, 700, 500)
    page.js("window.scrollTo(0, 0)")
    page.js("document.querySelector('#screen').scrollIntoView()")
    page.tap("ArrowUp")  # in sight: play
    page.wait("document.querySelector('#status').textContent.startsWith('Move 1:')")
    taken = """const key = {code: "ArrowDown", bubbles: true, cancelable: true};
        return !document.body.dispatchEvent(new KeyboardEvent("keydown", key))"""
    page.js("document.querySelector('.credit').scrollIntoView()")
    page.js("document.activeElement.blur()")
    assert not page.js(taken)
    page.js("document.querySelector('#screen').scrollIntoView()")
    assert page.js(taken)
    page.js("document.querySelector('h1').scrollIntoView()")
    page.click(*page.centre("h1"))  # in sight, but somebody is reading
    assert not page.js(taken)


@pytest.mark.parametrize("lost", ["tree.js", "rewind_gb.wasm"])
def test_a_page_that_cannot_load_says_so_and_stays_quiet(browser, lost):
    page, url = browser
    page("Network.enable")
    page("Network.setCacheDisabled", cacheDisabled=True)
    page("Network.setBlockedURLs", urls=[f"*{lost}*"])
    try:
        page("Page.navigate", url=url)
        page.wait(
            "/could not be loaded/.test(document.querySelector('#status')?.textContent)"
        )
        assert (
            page.js(
                "document.querySelectorAll('button:enabled, select:enabled').length"
            )
            == 0
        )
        problems = len(page.problems)
        page.click(*page.centre("#tree"))
        page.js("document.querySelector('#tree').focus()")
        page.tap("ArrowRight")
        page.tap("KeyR")
        assert len(page.problems) == problems
    finally:
        page("Network.setBlockedURLs", urls=[])
        page("Network.setCacheDisabled", cacheDisabled=False)
        page.problems.clear()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (320, 640), (844, 390)])
def test_a_phone_shows_what_belongs_together(browser, width, height):
    """While playing the picture and its buttons, while watching the picture, the tree
    and the button that pauses."""
    page, url = browser
    page.open(url, width, height)
    if width > 600:  # on its side it is still a phone
        page("Emulation.setTouchEmulationEnabled", enabled=True)
        page("Page.reload")
        page.wait("!!document.querySelector('#watch:enabled')")
    assert page.status.count("Tap an arrow") == 1
    seen = """selectors => selectors.every(selector => {
          const box = document.querySelector(selector).getBoundingClientRect();
          return box.width > 0 && box.top >= -1 && box.bottom <= innerHeight + 1;
        })"""
    page.js("document.querySelector('#game').scrollIntoView()")
    assert page.js(
        f"return ({seen})(['#screen', '[data-hold=down]', '[data-hold=rewind]'])"
    )
    page.js("document.querySelector('#watch').click()")
    time.sleep(0.3)
    assert page.js(f"return ({seen})(['#screen', '#watch'])")
    assert page.js("""document.querySelector('.view').getBoundingClientRect().top
        < innerHeight - 100""")
    assert page.js("document.documentElement.scrollWidth") <= width
    assert "Pause it" in page.status
    page.js("document.querySelector('#watch').click()")
    assert page.js("document.querySelector('[data-hold=up]').offsetWidth") > 40
    page("Emulation.setTouchEmulationEnabled", enabled=False)


def test_a_small_phone_shows_buttons_without_scrolling(browser):
    page, url = browser
    for width, height in ((390, 664), (360, 640), (320, 568)):
        page.open(url, width, height)
        for font in ("inherit", "Verdana, 'DejaVu Sans'"):  # and in wide letters
            page.js(f'document.body.style.fontFamily = "{font}"; 0')
            for one in ("up", "left", "right", "down", "rewind"):
                box = f"document.querySelector('[data-hold={one}]')"
                low = page.js(f"{box}.getBoundingClientRect().bottom")
                assert 0 < low <= height, (one, font, width)


def test_everything_that_can_be_operated_has_a_name(browser):
    page, url = browser
    page.open(url)
    tree = page("Accessibility.getFullAXTree")["nodes"]
    roles = {"button", "combobox", "spinbutton", "link", "application"}
    named = [
        (node["role"]["value"], node.get("name", {}).get("value", ""))
        for node in tree
        if not node["ignored"] and node["role"]["value"] in roles
    ]
    assert len(named) >= 17
    assert all(name for _, name in named), named
