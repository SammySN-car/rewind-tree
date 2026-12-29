"""The public player as somebody visits it: the real page with its real engine, for what
only the two together can show."""

from __future__ import annotations

import functools
import json
import re
import threading
import time
from pathlib import Path

import pytest
from test_play_engine import GAME
from test_play_page import noted, pick
from test_player_page import hidden, push, text
from test_web import Page, Quiet, Server, tab

ROOT = Path(__file__).resolve().parents[1]
COUNTER = "document.querySelectorAll('#free-list li').length"
RAW = re.compile(
    r"\.\.|denied|permission|undefined|null|invalid|unsupported|\(\)", re.I
)


class Files(Quiet):
    """This repository, as a site that lets a browser keep its files for ten minutes."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "max-age=600")
        super().end_headers()


@pytest.fixture(scope="module")
def address():
    handler = functools.partial(Files, directory=str(ROOT))
    server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/web/play/"
    finally:
        server.shutdown()
        server.server_close()


def visit(page: Page, address: str, game: str = "") -> None:
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=address + (game and f"#play/{game}"))
    page.wait("document.querySelector('#front-says')?.textContent === ''")


def plays(page: Page) -> bool:
    return page.wait(
        "!!document.querySelector('#play')?.dataset.system"
        " && document.querySelector('#message').hidden",
        40,
    )


def blocked(profile: Path) -> Path:
    """A browser in which somebody has blocked the data of all sites."""
    (profile / "Default").mkdir(parents=True)
    content = {"default_content_setting_values": {"cookies": 2}}
    (profile / "Default" / "Preferences").write_text(
        json.dumps({"profile": content}), "utf-8"
    )
    return profile


def test_where_nothing_may_be_stored_one_can_play_and_is_told(address, tmp_path):
    with tab(blocked(tmp_path / "chrome")) as page:
        visit(page, address)
        with pytest.raises(AssertionError):
            page.js("return localStorage.length")  # it really is blocked
        page.wait("!document.querySelector('#lacks').hidden")
        words = text(page, "#lacks")
        assert "You can play" in words and "stores nothing" in words
        assert not RAW.search(words)

        path = tmp_path / "Counter.gb"
        path.write_bytes(GAME)
        pick(page, path)
        page.wait("!document.querySelector('#opening-play').disabled", 40)
        push(page, "#opening-play")
        plays(page)
        assert noted(page) == words
        # Going back, and a moment, work as always.
        page.key("KeyR")
        page.wait("document.querySelector('#play').classList.contains('back')")
        page.key("KeyR", "keyUp")
        page.key("KeyM")
        page.key("KeyM", "keyUp")
        page.wait("document.querySelectorAll('#moment-list li').length === 1")
        # The game saves. That cannot be stored, but one can have it as a file.
        page.key("KeyX")
        page.wait("!document.querySelector('#alarm').hidden")
        page.key("KeyX", "keyUp")
        words = text(page, "#alarm p")
        assert "keeps nothing for this page" in words and not RAW.search(words)
        assert not hidden(page, "#alarm-save")
        push(page, "#leave")
        page.wait("!document.querySelector('#front').hidden")


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    with tab(tmp_path_factory.mktemp("chrome")) as page:
        yield page


ERROR = ("message", "again")


def error(page: Page) -> str:
    seen = [f"document.querySelector('#{one}').checkVisibility()" for one in ERROR]
    page.wait(" && ".join(seen), 40)
    return " ".join([text(page, "#message h2"), text(page, "#message p")])


def test_a_disc_that_is_none_is_told_in_plain_words(address, chrome, tmp_path):
    visit(chrome, address)
    path = tmp_path / "Disc.chd"
    path.write_bytes(b"MComprHD" + bytes(200_000))
    pick(chrome, path)
    chrome.wait("!document.querySelector('#opening-play').disabled", 40)
    push(chrome, "#opening-play")
    words = error(chrome)
    assert "cannot open this game" in words and "damaged" in words
    assert "could not start" in words  # it never ran, so nothing had to stop
    assert not RAW.search(words)


def offline(page: Page, on: bool) -> None:
    page("Network.enable")
    page(
        "Network.emulateNetworkConditions",
        offline=on,
        latency=0,
        downloadThroughput=-1,
        uploadThroughput=-1,
    )


def test_a_game_that_is_still_here_starts_without_a_connection(address, chrome):
    """The browser may have the file, whose checksum tells that it is the right one."""
    visit(chrome, address, "libbet")
    plays(chrome)
    push(chrome, "#leave")
    chrome.wait("!document.querySelector('#front').hidden")
    offline(chrome, True)
    try:
        chrome.js("location.hash = '#play/libbet'; 0")
        plays(chrome)
        # One that never came cannot be played, and nothing has stopped then.
        push(chrome, "#leave")
        chrome.wait("!document.querySelector('#front').hidden")
        chrome.js("location.hash = '#play/rhde'; 0")
        assert error(chrome) == (
            "The game could not start The game could not be loaded. "
            "Look at your connection, then try again."
        )
    finally:
        offline(chrome, False)


def test_the_short_address_leads_to_the_games(chrome, address):
    """Somebody types only the first part, or gets a link to it with a game."""
    short = address.removesuffix("web/play/")
    for end in ("", "#play/tideline-gt"):
        chrome("Page.navigate", url="about:blank")
        chrome("Page.navigate", url=short + end)
        chrome.wait(f"location.href === '{address}{end}'")
    assert plays(chrome) is None and chrome.problems == []


# The browser never answers about the database with this name.
SILENT = """const open = IDBFactory.prototype.open;
  IDBFactory.prototype.open = function (name, ...more) {
    return open.call(this, name === "rewind-tree.play" ? "nobody" : name, ...more);
  };
  for (const on of ["onsuccess", "onupgradeneeded"]) {
    const {set} = Object.getOwnPropertyDescriptor(
      on === "onsuccess" ? IDBRequest.prototype : IDBOpenDBRequest.prototype, on);
    Object.defineProperty(IDBOpenDBRequest.prototype, on, {configurable: true,
      set(act) {
        set.call(this, event => this.result.name === "nobody" || act.call(this, event));
      }});
  }"""
BASES = "return (await indexedDB.databases()).map(({name}) => name).sort()"


def test_a_database_that_was_never_finished_is_replaced(address, tmp_path):
    """Chrome does not answer about it any more if the first visit was cut short."""
    with tab(tmp_path / "chrome") as page:
        script = page("Page.addScriptToEvaluateOnNewDocument", source=SILENT)
        visit(page, address)
        assert hidden(page, "#lacks")
        assert "rewind-tree.play.2" in page.js(BASES)
        page(
            "Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"]
        )

        # From now on it is the one, for the page and for the game.
        page("Page.navigate", url="about:blank")
        page("Page.navigate", url=f"{address}#play/infinity")
        plays(page)
        push(page, "#leave")
        page.wait("!document.querySelector('#front').hidden")
        visit(page, address)
        page.wait("!!document.querySelector('#last h2')")
        assert text(page, "#last h2") == "Infinity"
        assert "rewind-tree.play" not in page.js(BASES)
        assert page.problems == []


def test_a_database_with_saves_is_never_given_up(address, tmp_path):
    """If it is there but does not answer, one can play, and is told."""
    with tab(tmp_path / "chrome") as page:
        visit(page, address)
        assert page.js(BASES) == ["rewind-tree.play"]
        page("Page.addScriptToEvaluateOnNewDocument", source=SILENT)
        page("Page.navigate", url="about:blank")
        page("Page.navigate", url=address)
        page.wait(
            "/does not answer/.test(document.querySelector('#lacks')?.textContent)"
        )
        page.wait(COUNTER + " > 20")
        assert "rewind-tree.play.2" not in page.js(BASES)
        assert page.problems == []


def test_who_holds_a_key_can_leave_the_game(address, chrome):
    for held, way in (
        ("KeyX", "document.querySelector('#leave').click(), 0"),
        ("KeyR", "history.back(), 0"),
    ):
        visit(chrome, address)
        chrome.js("location.hash = '#play/infinity', 0")
        plays(chrome)
        chrome.key(held)
        time.sleep(0.2)
        chrome.js(way)
        chrome.wait("!document.querySelector('#front').hidden")
        assert hidden(chrome, "#play")
        chrome.key(held, "keyUp")
        assert not chrome.js("!!document.querySelector('#play .on')")
        assert chrome.problems == []


@pytest.mark.parametrize("game", ["infinity", "miniplanets"])
def test_the_buttons_fit_on_the_smallest_phones(address, chrome, game):
    chrome("Emulation.setTouchEmulationEnabled", enabled=True)
    size = {"width": 320, "deviceScaleFactor": 1, "mobile": True}
    try:
        for height in (480, 568):
            chrome("Emulation.setDeviceMetricsOverride", height=height, **size)
            visit(chrome, address, game)
            plays(chrome)
            outside = chrome.js(
                """// The widest letters that a system has for this
                document.documentElement.style.setProperty(
                  "--text", "Verdana, 'DejaVu Sans'");
                const seen = [...document.querySelectorAll("#play button")]
                  .filter(button => button.checkVisibility());
                return [seen.length, seen.filter(button => {
                  const {left, right, top, bottom} = button.getBoundingClientRect();
                  return Math.min(left, top) < 0 || right > innerWidth
                    || bottom > innerHeight;
                }).map(button => button.id || button.dataset.hold)]"""
            )
            assert outside[0] > 12 and outside[1] == []
    finally:
        chrome("Emulation.clearDeviceMetricsOverride")
        chrome("Emulation.setTouchEmulationEnabled", enabled=False)
