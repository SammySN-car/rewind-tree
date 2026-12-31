"""The public player in `web/play/`, driven in a real Chrome. In place of the emulators
there is a small engine that draws pictures and makes a tone, so these tests are about
the page: opening files, what it says and keeps, and the player itself on a phone."""

from __future__ import annotations

import contextlib
import functools
import json
import re
import threading
import time
import zipfile
from pathlib import Path

import pytest
from test_player_page import MEASURE, hidden, mouse, pictured, push, text, until
from test_web import Page, Quiet, Server, tab

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "web" / "play"
LOCAL = ROOT / "src" / "rewind_tree" / "player" / "page"
SHARED = (
    "view.js stage.js link.js input.js screen.js settings.js sound.js speaker.js "
    "tape.js wake.js console.js player.css"
).split()

ENGINE = Path(__file__).with_name("play_engine.js")


class Files(Quiet):
    """This repository, with the engine above in place of the real one."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if path.startswith("/web/play/games/fake/"):
            return self.game(path.split("/")[-1].removesuffix(".gb"))
        if path == "/web/play/ps2/games.json":  # these have an engine of their own
            data, kind = b'{"games": []}', "application/json"
        elif path == "/web/play/engine/client.js":
            data, kind = ENGINE.read_bytes(), "text/javascript; charset=utf-8"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def game(self, name: str) -> None:
        """A free game. The large one comes slowly, until somebody has enough of it."""
        self.send_response(200)
        self.end_headers()
        self.wfile.write(f"free {name}".encode())
        with contextlib.suppress(ConnectionError):
            for _ in range(200 if name == "night-walk" and self.server.slow else 0):
                self.wfile.write(b" " * 100_000)
                time.sleep(0.05)
            return
        self.server.stopped = True


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    handler = functools.partial(Files, directory=str(ROOT))
    server = Server(("127.0.0.1", 0), handler)
    server.slow = server.stopped = False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tab(tmp_path_factory.mktemp("chrome")) as page:
            page.server = server
            page(
                "Page.addScriptToEvaluateOnNewDocument",
                source="""window.refused = [];
                addEventListener("securitypolicyviolation", event =>
                  refused.push(event.violatedDirective + " " + event.blockedURI));""",
            )
            yield page, f"http://127.0.0.1:{server.server_port}/web/play/"
    finally:
        server.shutdown()
        server.server_close()


def show(site, width: int = 1366, height: int = 650, *, fresh: bool = True) -> Page:
    """The front page, as somebody sees it who has never been here."""
    page, url = site
    phone = width < 600 or height < 500
    page(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=2 if phone else 1,
        mobile=phone,
    )
    page("Emulation.setTouchEmulationEnabled", enabled=phone)
    if fresh:
        origin = url.split("/web/")[0]
        page("Storage.clearDataForOrigin", origin=origin, storageTypes="local_storage")
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=url)
    page.wait("document.querySelector('#front-says')?.textContent === ''")
    return page


def give(page: Page, field: str, *paths: Path) -> None:
    """Choose files, as the browser's own window would do it."""
    root = page("DOM.getDocument")["root"]["nodeId"]
    node = page("DOM.querySelector", nodeId=root, selector=field)["nodeId"]
    page("DOM.setFileInputFiles", nodeId=node, files=[str(path) for path in paths])


@pytest.fixture
def made(tmp_path):
    """Invented files; the engine of these tests only reads the first word."""

    def make(name: str, words: str = "one") -> Path:
        path = tmp_path / name
        path.write_text(words)
        return path

    return make


def pick(page: Page, *paths: Path) -> None:
    page("Page.setInterceptFileChooserDialog", enabled=True)
    push(page, "#open")
    give(page, "#game-file", *paths)
    page.wait("document.querySelector('#opening').open")
    page("Page.setInterceptFileChooserDialog", enabled=False)


def start(page: Page) -> None:
    page.wait("!document.querySelector('#opening-play').disabled")
    push(page, "#opening-play")
    playing(page)


def playing(page: Page) -> None:
    page.wait("window.engine?.active?.seen.frame > 20", 20)
    # The message is also hidden for the first moment, before the game is there.
    page.wait(
        "document.querySelector('#play').dataset.system"
        " && document.querySelector('#message').hidden"
    )


def said(page: Page, kind: str) -> list[dict]:
    return page.js(f"engine.log.filter(message => message.type === '{kind}')")


def noted(page: Page) -> str:
    """The last message over the game, also if it has gone by now on a slow machine."""
    return page.js("document.querySelector('#note').textContent")


def calls(page: Page, name: str) -> list[list]:
    return page.js(f"engine.calls.filter(call => call[0] === '{name}')")


# ---- the front ---------------------------------------------------------------------


def test_the_first_view_says_what_this_is_and_offers_games(site):
    page = show(site)
    assert "Take back any mistake" in text(page, "h1")
    words = text(page, ".pitch")
    assert "Your file stays on this device. Use only games you own." in words
    assert page.js("document.querySelectorAll('#free-list li').length") == 4
    first = text(page, "#kind-more + ul li")
    for part in ("Lantern Hill", "Climb a hill", "A. Nobody", "MIT"):
        assert part in first
    assert "beta" in text(page, ".words") and "private window" in text(page, ".words")
    assert hidden(page, "#mine-part") and hidden(page, "#empty")
    page.js("document.querySelector('#kind-more + ul a').click()")
    playing(page)
    assert page.js("document.title") == "Lantern Hill"
    push(page, "#leave")
    page.wait("!document.querySelector('#front').hidden")
    page.wait("!document.querySelector('#last').hidden")
    assert text(page, "#last h2") == "Lantern Hill" and hidden(page, "#hero")
    assert not hidden(page, "#last #open")
    push(page, "#last a.now")
    playing(page)
    page.wait("document.querySelector('#note').textContent.includes('you stopped')")
    assert page.problems == []


def test_many_games_stand_on_shelves_and_can_be_found(site):
    page = show(site)
    assert hidden(page, "#finder")  # four games need no search
    page.js("localStorage.setItem('many', '1'); location.reload()")
    page.wait("document.querySelectorAll('#free-list h3').length === 6")
    count = "document.querySelectorAll('%s').length"
    assert text(page, "#kind-ai") == "AI teammates and opponents"
    assert page.js(count % "#kind-ai + ul li") == 1
    assert page.js(count % "#kind-together + ul li") == 4
    assert "GB, AI teammate" in text(page, "#kind-together + ul li")
    assert "2 players" in text(page, "#kind-together + ul li:nth-child(2)")
    # A long shelf shows some of its games, and the others when somebody asks.
    assert page.js(count % "#kind-action + ul li") == 8
    page.js("document.querySelector('#kind-action ~ .more').click()")
    assert page.js(count % "#kind-action + ul li") == 14
    assert page.js("document.activeElement.textContent.includes('Number 9')")
    assert page.js(count % "#kind-action ~ .more") == 0

    def look(**values):
        ids = {"words": "find", "console": "of-console", "two": "for-two"}
        for name, value in values.items():
            page.js(f"""{{
              const field = document.getElementById("{ids[name]}");
              field["{"checked" if name == "two" else "value"}"] = {json.dumps(value)};
              field.dispatchEvent(new Event("input", {{bubbles: true}}));
            }}""")
        return text(page, "#free-list h3"), page.js(count % "#free-list li")

    assert look(words="  number 2") == ("6 games", 6)  # 2, and 20 to 24, but not 12
    assert look(console="GBA") == ("2 games", 2)
    assert look(words="", console="", two=True) == ("4 games", 4)
    assert look(words="racing 18") == ("1 game", 1)
    assert look(words="nothing like it")[0].startswith("No game fits")
    assert look(words="", two=False)[1] == 1 + 4 + 14 + 8 + 1 + 3
    assert page.problems == []


def test_the_search_knows_the_names_of_the_consoles(site):
    """In the real list, by all names that people use, and by how words begin."""
    page = show(site)
    games = json.loads((PLAY / "games" / "games.json").read_text(encoding="utf-8"))
    found = page.js(
        f"""const {{search}} = await import("/web/play/shop.js");
        const list = {json.dumps(games["games"])};
        return Object.fromEntries({json.dumps([*NAMED, *WORDS, "ai", "2 players"])}
          .map(words => [words, search(list, words, "", false)
            .map(({{id, title, system, partner, players}}) =>
              ({{id, title, system, partner: !!partner, pair: players > 1}}))]))"""
    )
    every = games["games"]
    for words, systems in NAMED.items():
        wanted = {one["id"] for one in every if one["system"] in systems.split()}
        assert {one["id"] for one in found[words]} == wanted, words
        assert wanted, words
    for words, names in WORDS.items():
        titles = [one["title"] for one in found[words]]
        assert titles[: len(names)] == names, (words, titles)
    assert [one["partner"] for one in found["ai"]] == [True] * sum(
        "partner" in one for one in every
    )
    assert [one["pair"] for one in found["2 players"]] == [True] * sum(
        one.get("players", 1) > 1 for one in every
    )


NAMED = {
    **{"gba": "GBA", "Game Boy Advance": "GBA", "gb": "GB", "GBC": "GB"},
    **{"game boy": "GB", "gameboy": "GB", "nes": "NES", "snes": "SNES", "ds": "DS"},
    **{"super nintendo": "SNES", "mega drive": "MD", "Genesis": "MD", "sms": "SMS"},
    **{"playstation": "PSX", "ps1": "PSX", "atari": "A26 A78 LYNX", "pc": "JNB DOOM"},
    **{"pc engine": "PCE", "sega": "MD SMS GG SG", "nds": "DS", "arduboy": "ARDU"},
}
# What has to come first. Not every game has a word that begins like this in its title.
WORDS = {
    "rpg": ["Infinity"],
    "tuxe": ["Tuxemon"],
    "uxemon": [],
    "game boy chess": ["Game Boy Chess"],
    "coqui": ["Coquí al Anochecer"],
    "libbet": ["Libbet and the Magic Floor"],
}


def test_the_front_counts_its_games_and_says_what_else_there_is(site):
    page = show(site)
    assert text(page, "#how-many") == "4"
    words = text(page, "#hero")
    assert "AI" in words and "friend" in words and "over the internet" in words
    # Who has no game yet begins with a free one, so that button is the yellow one.
    assert page.js("[...document.querySelectorAll('#hero .now')].map(one => one.hash)")
    assert page.js("document.querySelector('#hero .now').hash") == "#free"
    # Both stand in the first view, on a laptop as well as on a phone.
    for width, height in ((1366, 650), (390, 844)):
        page = show(site, width, height)
        for button in ("#hero .now", "#open"):
            assert (
                page.js(
                    f"document.querySelector('{button}').getBoundingClientRect().bottom"
                )
                <= height
            ), (button, width)
    # No number of games is written by hand.
    for path in (PLAY / "index.html", ROOT / "web" / "index.html"):
        assert not re.search(r"\d+ (free )?games", path.read_text(encoding="utf-8"))


def test_an_address_of_no_game_is_told(site):
    page = show(site)
    assert hidden(page, "#unknown")
    page.js("location.hash = '#play/of-long-ago'; 0")
    page.wait("!document.querySelector('#unknown').hidden")
    assert page.js("location.hash") == "" and not hidden(page, "#front")
    page.js("location.hash = '#play/lantern'; 0")
    playing(page)
    push(page, "#leave")
    page.wait("!document.querySelector('#front').hidden")
    assert hidden(page, "#unknown")


def test_the_keyboard_goes_on_from_a_heading_after_a_game(site):
    page = open_free(site, "lantern")
    push(page, "#leave")
    page.wait("!document.querySelector('#last').hidden")
    time.sleep(2)  # the list is loaded again, and once more after a while
    assert page.js("document.activeElement.textContent") == "Lantern Hill"
    page(
        "Input.dispatchKeyEvent",
        type="keyDown",
        key="Tab",
        code="Tab",
        windowsVirtualKeyCode=9,
    )
    assert page.js("document.activeElement.textContent") == "Continue"


def test_the_page_keeps_to_its_policy(site):
    page = open_free(site, "lantern")
    assert "default-src 'none'" in page.js(
        "document.querySelector('meta[http-equiv]').content"
    )
    push(page, "#leave")
    page.wait("document.querySelector('#demo-screen').isConnected && !refused.length")
    assert page.js("refused") == []


def test_a_warning_and_the_size_come_before_the_game(site):
    page = show(site)
    assert "horror" in text(page, "#kind-story + ul li")
    assert "20 MB" in text(page, "#kind-story + ul li")
    page.js("document.querySelector('#kind-story + ul a').click()")
    page.wait("document.querySelector('#before').open")
    words = text(page, "#before")
    assert "not for children" in words and "20 MB" in words
    push(page, "#before-cancel")
    assert not calls(page, "inspect") and not hidden(page, "#front")
    # Once more, and then the download is stopped half way.
    page.server.slow, page.server.stopped = True, False
    page.js("document.querySelector('#kind-story + ul a').click()")
    push(page, "#before-play")
    page.wait("document.querySelector('#progress').value > 0.02")
    assert text(page, "#back") == "Cancel" and hidden(page, "#again")
    push(page, "#back")
    page.wait("!document.querySelector('#front').hidden")
    until(lambda: page.server.stopped)
    page.server.slow = False
    # It does not ask twice.
    page.js("document.querySelector('#kind-story + ul a').click()")
    playing(page)
    assert page.problems == []


def test_the_pictures_of_the_games_wait_until_they_are_near(site):
    page = show(site)
    loading = "[...document.querySelectorAll('#free-list img')].map(img => img.loading)"
    assert set(page.js(loading)) == {"lazy"}


def test_the_game_in_the_first_view_rewinds_by_itself_and_can_be_stopped(site):
    # A Windows server has no animations, and then the page does not start by itself.
    wanted = [{"name": "prefers-reduced-motion", "value": "no-preference"}]
    site[0]("Emulation.setEmulatedMedia", features=wanted)
    page = show(site)
    page.wait("document.querySelector('#demo').classList.contains('back')")
    assert not hidden(page, "#demo-badge")
    push(page, "#demo-stop")
    picture = "document.querySelector('#demo-screen').toDataURL()"
    time.sleep(0.2)
    before = page.js(picture)
    time.sleep(0.6)
    assert page.js(picture) == before and text(page, "#demo-stop") == "Let it play"
    page("Emulation.setEmulatedMedia", features=[])
    assert page.problems == []


def test_less_motion_stops_the_demonstration(site):
    page, _ = site
    wanted = [{"name": "prefers-reduced-motion", "value": "reduce"}]
    page("Emulation.setEmulatedMedia", features=wanted)
    show(site)
    page.wait("document.querySelector('#demo-stop').textContent === 'Let it play'")
    page("Emulation.setEmulatedMedia", features=[])


def test_a_file_is_opened_checked_and_only_kept_if_wanted(site, made):
    page = show(site)
    pick(page, made("My Island.gba"))
    page.wait("!document.querySelector('#opening-play').disabled")
    assert text(page, "#opening-title") == "My Island"
    assert "GBA game" in text(page, "#opening-says")
    assert not page.js("document.querySelector('#keep-file').checked")
    start(page)
    assert calls(page, "open") == [["open", "My Island.gba"]]
    assert not calls(page, "remember")
    page.js("history.back()")
    page.wait("document.querySelectorAll('#mine li').length === 1")

    # After a reload the file is gone, so the page asks for it, and says what it is for.
    page = show(site, fresh=False)
    assert "asked for its file again" in text(page, "#last")
    assert "choose the file again" in text(page, "#mine")
    push(page, "#last a.now")
    page.wait("document.querySelector('#opening').open")
    assert text(page, "#opening-title") == "My Island"
    assert "Choose it again" in text(page, "#opening-says")
    page("Page.setInterceptFileChooserDialog", enabled=True)
    push(page, "#choose")
    give(page, "#game-file", made("Other.gba", "two"))
    page.wait("!document.querySelector('#opening-play').disabled")
    assert "not the same file as for My Island" in text(page, "#opening-warning")
    push(page, "#opening-cancel")
    push(page, "#last a.now")
    page.wait("document.querySelector('#opening').open")
    push(page, "#choose")
    give(page, "#game-file", made("Renamed.gba"))
    page("Page.setInterceptFileChooserDialog", enabled=False)
    page.wait("!document.querySelector('#opening-play').disabled")
    assert hidden(page, "#opening-warning")
    push(page, "#keep-file")
    start(page)
    until(lambda: calls(page, "remember") == [["remember", "own-one", True]])
    page = show(site, fresh=False)
    push(page, "#last a.now")
    playing(page)
    assert page.problems == []


def test_a_patch_can_come_with_the_file_or_later(site, made):
    page = show(site)
    pick(page, made("Quiet Road.gb"), made("rain.bps"))
    page.wait("!document.querySelector('#opening-play').disabled")
    assert text(page, "#opening-title") == "Quiet Road (patched)"
    assert hidden(page, "#opening-warning")
    push(page, "#add-patch")  # take it away
    page.wait("document.querySelector('#opening-title').textContent === 'Quiet Road'")
    page("Page.setInterceptFileChooserDialog", enabled=True)
    push(page, "#add-patch")
    give(page, "#patch-file", made("snow.ips"))
    page.wait("!document.querySelector('#opening-warning').hidden")
    page("Page.setInterceptFileChooserDialog", enabled=False)
    assert "right original" in text(page, "#opening-warning")
    start(page)
    assert page.js("engine.active.id") == "own-one-patched"


def test_files_that_do_not_work_are_explained(site, made):
    page = show(site)
    pick(page, made("holiday.jpg"))
    assert "a game ends in .gb" in text(page, "#opening-says")
    push(page, "#opening-cancel")
    pick(page, made("games.7z"))
    assert "Unpack it first" in text(page, "#opening-says")
    push(page, "#opening-cancel")
    pick(page, made("games.zip"))
    page.wait(
        "/could not be opened/.test("
        "document.querySelector('#opening-says').textContent)"
    )
    push(page, "#opening-cancel")
    pick(page, made("Half.gba", "broken"))
    page.wait("/cut off/.test(document.querySelector('#opening-says').textContent)")
    assert page.js("document.querySelector('#opening-play').disabled")
    push(page, "#opening-cancel")
    pick(page, made("only.ups"))
    assert "choose the original" in text(page, "#opening-says")
    push(page, "#opening-cancel")
    # A phone's file may have been moved between two looks at it.
    page.js("engine.fail.inspect = 'not found'; 0")
    pick(page, made("Gone.gba"))
    page.wait(
        "/moved or deleted/.test(document.querySelector('#opening-says').textContent)"
    )
    page.js("engine.fail = {}; 0")


def test_other_games_of_an_archive_are_not_passed_over_in_silence(site, tmp_path):
    page = show(site)
    for names, says in (
        (["one.gb"], None),
        (["__MACOSX/._one.gb", "one.gb", "read.me"], None),
        (["one.gb", "two.gba"], "There is one more game in this .zip file."),
        (
            ["one.gb", "two.gb", "three.nes"],
            "There are 2 more games in this .zip file.",
        ),
    ):
        path = tmp_path / "games.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, "one")
        pick(page, path)
        page.wait("!document.querySelector('#opening-play').disabled")
        assert text(page, "#opening-title") == "one"
        if says:
            assert says in text(page, "#opening-warning")
        else:
            assert hidden(page, "#opening-warning")
        push(page, "#opening-cancel")


def test_cancel_stops_the_engine_and_a_long_wait_is_explained(site, made):
    page = show(site)
    page.js(
        """const real = window.setTimeout;
        window.setTimeout = (act, time, ...rest) =>
          real(act, time === 10_000 ? 100 : time, ...rest);
        return 0"""
    )
    pick(page, made("Endless.gba", "endless"))
    page.wait(
        "/longer than usual/.test(document.querySelector('#opening-says').textContent)"
    )
    assert not calls(page, "stopped")
    push(page, "#opening-cancel")
    until(lambda: calls(page, "stopped") == [["stopped", "Endless.gba"]])
    pick(page, made("My Island.gba"))
    start(page)
    assert len(calls(page, "stopped")) == 1


def drag(page: Page, kind: str, *paths: Path) -> None:
    data = {
        "items": [],
        "files": [str(path) for path in paths],
        "dragOperationsMask": 1,
    }
    page("Input.dispatchDragEvent", type=kind, x=600, y=300, data=data)


def test_a_game_can_be_dropped_with_its_patch(site, made):
    page = show(site)
    paths = made("Paper Moon.gba"), made("night.ups")
    drag(page, "dragEnter", *paths)
    drag(page, "dragOver", *paths)
    page.wait("!document.querySelector('#drop').hidden")
    drag(page, "drop", *paths)
    page.wait("!document.querySelector('#opening-play').disabled")
    assert text(page, "#opening-title") == "Paper Moon (patched)"
    assert hidden(page, "#drop")
    push(page, "#opening-cancel")


def test_saves_can_be_exported_imported_and_deleted(site, made):
    page = show(site)
    pick(page, made("My Island.gba"))
    start(page)
    push(page, "#leave")
    page.wait("document.querySelectorAll('#mine li').length === 1")
    page.js("document.querySelector('#mine .link').click()")
    assert text(page, "#managing-title") == "My Island"
    page("Browser.setDownloadBehavior", behavior="deny")
    page.wait("!document.querySelector('#older').hidden")
    push(page, "#older summary")
    assert page.js("document.querySelectorAll('#older li').length") == 2
    push(page, "#older li button")
    until(lambda: [call[2] for call in calls(page, "export")] == [1])
    assert calls(page, "export")[0][3].startswith("2025-01-08T")  # by its time, too
    assert "unfinished" in text(page, "#older li")
    page.wait(
        "/not finished/.test(document.querySelector('#managing-says').textContent)"
    )
    push(page, "#export")
    page.wait(
        "/exported\\.$/.test(document.querySelector('#managing-says').textContent)"
    )
    page("Page.setInterceptFileChooserDialog", enabled=True)
    push(page, "#import")
    give(page, "#save-file", made("old.sav", "from another device"))
    page("Page.setInterceptFileChooserDialog", enabled=False)
    page.wait("/imported/.test(document.querySelector('#managing-says').textContent)")
    assert calls(page, "import") == [["import", "own-one", "from another device"]]

    page.js("engine.fail.remember = 'There is no room left on this device.'; 0")
    push(page, "#keep-now")
    page.wait("/no room/.test(document.querySelector('#managing-says').textContent)")
    assert not page.js("document.querySelector('#keep-now').checked")

    page.js("document.querySelector('#forget').click()")
    assert "Really" in text(page, "#forget") and not calls(page, "forget")
    page.js("document.querySelector('#forget').click()")
    page.wait("document.querySelector('#mine-part').hidden")
    assert calls(page, "forget") == [["forget", "own-one"]]
    assert not hidden(page, "#open")  # it was in the part that is gone
    assert page.problems == []


def test_a_game_that_is_gone_can_still_export_its_save(site):
    page = show(site)
    words = "no longer offered here, but you can export your save"
    gone = {"title": "Old Friend", "system": "GB", "own": True}
    all = json.dumps({"gone": gone | {"playable": False, "problem": words}})
    page.js(f"localStorage.setItem('fake', {json.dumps(all)}); 0")
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=site[1])
    page.wait("document.querySelectorAll('#mine li').length === 1")
    said = text(page, "#mine .facts")
    assert words in said and "choose the file" not in said
    assert page.js("document.querySelector('#mine a[href]')") is None
    page("Browser.setDownloadBehavior", behavior="deny")
    page.js("document.querySelector('#mine .link').click()")
    push(page, "#export")
    until(lambda: calls(page, "export") == [["export", "gone", 0]])
    assert page.problems == []


def test_everything_can_be_deleted_at_once(site):
    page = open_free(site, "lantern")
    push(page, "#sound")
    assert page.js("localStorage.getItem('rewind-tree.player') !== null")
    push(page, "#leave")
    page.wait("!document.querySelector('#empty').hidden")
    page.js("document.querySelector('#empty').click()")
    assert not calls(page, "forget")
    page.js("document.querySelector('#empty').click()")
    page.wait("document.querySelector('#empty').hidden")
    assert calls(page, "forget") == [["forget", "lantern"]]
    assert page.js("localStorage.getItem('rewind-tree.player')") is None
    assert "Everything was deleted" in text(page, "#front-says")
    assert not hidden(page, "#hero") and not hidden(page, "#open")
    assert page.problems == []


def test_a_credit_is_one_line_of_text(site):
    page = show(site)
    display = "getComputedStyle(document.querySelector('.credit a')).display"
    assert page.js(display) == "inline"


def test_what_can_go_wrong_with_a_running_game(site, made):
    page = show(site)
    page.js("engine.delay = 700; location.hash = '#play/tide'; 0")
    page.wait("!document.querySelector('#progress').hidden")
    assert "Reading" in text(page, "#message")
    playing(page)
    assert hidden(page, "#progress")
    page.js("engine.delay = 0; engine.active.tell({type: 'closed', reason: ''}); 0")
    page.wait("document.querySelector('#again').checkVisibility()")
    assert "another tab" in text(page, "#message h2")
    push(page, "#again")
    playing(page)
    page.js("engine.active.tell({type: 'note', text: 'There is no room left.'}); 0")
    assert noted(page) == "There is no room left."
    page.js("engine.active.tell({type: 'error', text: 'It ran out of memory.'}); 0")
    page.wait("document.querySelector('#again').checkVisibility()")
    assert "out of memory" in text(page, "#message p")
    page.js("engine.fail.open = 'The emulator could not be loaded.'; 0")
    push(page, "#again")
    page.wait(
        "/could not be loaded/.test(document.querySelector('#message p').textContent)"
    )
    assert page.problems == []


def test_a_save_that_could_not_be_written_is_not_overlooked(site):
    page = open_free(site, "kites")
    page("Browser.setDownloadBehavior", behavior="deny")
    message = (
        "{type: 'note', text: 'The save could not be written.', stay: true, save: true}"
    )
    page.js(f"engine.active.tell({message}); 0")
    assert not hidden(page, "#alarm")
    page.js("engine.active.tell({type: 'note', text: 'Something else.'}); 0")
    time.sleep(4)  # a usual note is gone by now
    assert hidden(page, "#note") and "could not be written" in text(page, "#alarm")
    push(page, "#alarm-save")
    until(lambda: calls(page, "export") == [["export", "kites", 0]])
    push(page, "#alarm-close")
    assert hidden(page, "#alarm")
    page.js(
        "engine.active.tell({type: 'error', text: 'No room is left.', save: true}); 0"
    )
    page.wait("document.querySelector('#save-now').checkVisibility()")
    push(page, "#save-now")
    until(lambda: len(calls(page, "export")) == 2)
    assert page.problems == []


def test_a_moment_is_called_kept_when_the_engine_says_so(site):
    page = open_free(site, "kites")
    why = "This moment could not be kept: there is no room left."
    page.js(f"""window.heard = [];
      const line = document.querySelector("#note");
      new MutationObserver(() => heard.push(line.textContent))
        .observe(line, {{childList: true}});
      engine.fail.moment = {json.dumps(why)}; 0""")
    push(page, "#keep")
    page.wait("heard.length > 0")
    assert page.js("heard") == [why]
    page.js("delete engine.fail.moment; 0")
    push(page, "#keep")
    page.wait("heard.length > 1")
    assert noted(page) == "Moment kept." and page.problems == []


def test_the_alarm_about_a_save_goes_when_it_is_stored(site):
    page = open_free(site, "kites")
    alarm = "{type: 'note', text: 'No room.', stay: true, save: true}"
    page.js(f"engine.active.tell({alarm}); 0")
    assert not hidden(page, "#alarm")
    # The words are the engine's own, as the page goes by them.
    engine = (PLAY / "engine" / "player.js").read_text("utf-8")
    (stored,) = re.findall(r'"(Your save [^"]* stored now\.)"', engine)
    page.js(f"engine.active.tell({{type: 'note', text: {json.dumps(stored)}}}); 0")
    page.wait("document.querySelector('#alarm').hidden")
    assert noted(page) == stored and page.problems == []


def test_what_could_not_be_saved_on_leaving_is_told_on_the_front(site):
    page = open_free(site, "kites")
    page("Browser.setDownloadBehavior", behavior="deny")
    page.js("engine.farewell = 'Your save could not be stored.'; 0")
    push(page, "#leave")
    page.wait("!document.querySelector('#trouble').hidden")
    assert "Kite Season: Your save could not be" in text(page, "#trouble")
    push(page, "#trouble-save")
    until(lambda: calls(page, "export") == [["export", "kites", 0]])
    push(page, "#trouble-close")
    assert hidden(page, "#trouble")
    # It is over when the same game is opened again, as the engine goes on with it.
    page.js("location.hash = '#play/kites'; 0")
    playing(page)
    push(page, "#leave")
    page.wait("!document.querySelector('#trouble').hidden")
    page.js("engine.farewell = null; location.hash = '#play/kites'; 0")
    playing(page)
    push(page, "#leave")
    page.wait("!document.querySelector('#front').hidden")
    assert hidden(page, "#trouble") and page.problems == []


def test_an_old_browser_is_told_what_is_missing(site):
    page, url = site
    lacks = "This browser cannot run the emulators: it has no WebAssembly SIMD."
    script = page(
        "Page.addScriptToEvaluateOnNewDocument",
        source=f"""let made;
        Object.defineProperty(window, "engine", {{get: () => made,
          set(value) {{ made = {{...value, lacks: {json.dumps(lacks)}}}; }}}});""",
    )["identifier"]
    show(site)
    page.wait("!document.querySelector('#lacks').hidden")
    assert text(page, "#lacks") == lacks
    page("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


# ---- the player --------------------------------------------------------------------


def open_free(site, name: str, width: int = 1366, height: int = 650) -> Page:
    page = show(site, width, height)
    page.js(f"location.hash = '#play/{name}'; 0")
    playing(page)
    return page


def test_the_same_player_as_at_home(site):
    page = open_free(site, "kites")
    page.key("ArrowLeft")
    until(lambda: said(page, "keys")[-1:] == [{"type": "keys", "held": ["left"]}])
    page.key("ArrowLeft", "keyUp")
    page.wait("engine.active.seen.frame > 200")
    page.key("KeyR")
    page.wait("document.querySelector('#play').classList.contains('back')")
    page.wait("engine.active.seen.frame < 60")
    page.key("KeyR", "keyUp")
    page.wait("!document.querySelector('#play').classList.contains('back')")
    page.wait("engine.active.seen.frame > 150")
    x, y = page.centre("#tape")
    for kind, by in (("mousePressed", 0), ("mouseMoved", 20), ("mouseReleased", 20)):
        mouse(page, kind, x + by, y)
    page.wait("engine.active.seen.paused")
    page.wait("document.querySelector('#pause').textContent.trim() === 'Play'")
    until(lambda: pictured(page) == page.js("engine.active.seen.frame"))
    assert page.problems == []


def test_sixty_pictures_a_second_are_all_shown(site):
    page = open_free(site, "tide")
    result = page.js(MEASURE)
    print(result)
    if result["refreshes"] > 295:  # or the browser itself was too slow for all
        assert result["shown"] >= 0.95 * result["played"], result


@pytest.mark.parametrize("phone", [False, True])
def test_the_button_for_full_screen_works(site, phone):
    """Chrome without a window never gets there, so only the asking is looked at."""
    page = show(site, 390, 844) if phone else show(site)
    page.js(
        """window.asked = [];
        Element.prototype.requestFullscreen = async function () {
          asked.push("on");
          Object.defineProperty(document, "fullscreenElement",
            {value: this, configurable: true});
          document.dispatchEvent(new Event("fullscreenchange"));
        };
        document.exitFullscreen = async () => {
          asked.push("off");
          delete document.fullscreenElement;
          document.dispatchEvent(new Event("fullscreenchange"));
        };
        location.hash = "#play/lantern";
        return 0"""
    )
    playing(page)
    for wanted in (["on"], ["on", "off"]):
        if phone:
            page.touch("#full", 0.05)
        else:
            push(page, "#full")
        until(lambda wanted=wanted: page.js("asked") == wanted)
        on = str(len(wanted) == 1).lower()
        page.wait(f"document.querySelector('#full').ariaPressed === '{on}'")
    assert page.problems == []


def test_without_full_screen_there_is_no_button_for_it(site):
    """As on an iPhone."""
    page, _ = site
    code = """Object.defineProperty(Document.prototype, "fullscreenEnabled",
        {value: false, configurable: true});"""
    script = page("Page.addScriptToEvaluateOnNewDocument", source=code)["identifier"]
    try:
        show(site, 390, 844)
        page.js("location.hash = '#play/lantern'; 0")
        playing(page)
        assert hidden(page, "#full")
    finally:
        page("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


PHONES = [(390, 844), (360, 640), (844, 390), (667, 375)]


@pytest.mark.parametrize(("width", "height"), PHONES)
def test_a_phone_has_everything_in_reach(site, width, height):
    page = show(site, width, height)
    assert page.js("document.documentElement.scrollWidth") <= width
    seen = """(selectors) => selectors.filter(selector => {
          const box = document.querySelector(selector).getBoundingClientRect();
          return box.width < 20 || box.left < -1 || box.top < -1
            || box.right > innerWidth + 1 || box.bottom > innerHeight + 1;
        })"""
    assert page.js(f"return ({seen})(['h1', '#open'])") == []
    for name in ("lantern", "kites", "tide"):
        page.js(f"location.hash = '#play/{name}'; 0")
        if name == "tide":
            page.wait("document.querySelector('#before').open")
            assert "too slowly" in text(page, "#before")
            push(page, "#before-play")
        page.wait(f"window.engine.active?.id === '{name}'")
        playing(page)
        wanted = ["#upper", "#rewind", "#tape", "#pause", "#leave", "#cross"]
        wanted += ["[data-hold=a]", "[data-hold=b]", "[data-hold=start]"]
        wanted += ["#lower", "[data-hold=x]"] if name == "tide" else []
        assert page.js(f"return ({seen})({json.dumps(wanted)})") == [], name
        assert page.js("document.documentElement.scrollHeight") <= height
        page.js("location.hash = ''; 0")
        page.wait("!document.querySelector('#front').hidden")
    assert page.problems == []


WINDOWS = [(844, 390), (844, 340), (667, 320), (390, 664), (360, 640)]


@pytest.mark.parametrize(("width", "height"), WINDOWS)
def test_on_a_phone_no_button_of_any_console_is_under_another(site, width, height):
    page = open_free(site, "kites", width, height)
    page.js("document.querySelector('#second').hidden = false; 0")
    result = page.js(
        """const {dress} = await import("/web/play/console.js");
        const {SYSTEMS} = await import("/web/play/engine/systems.js");
        const play = document.querySelector("#play");
        const pads = play.querySelector("#pads");
        const wrong = [], narrow = [];
        for (const [system, {buttons}] of Object.entries(SYSTEMS)) {
          for (const button of pads.querySelectorAll("[data-hold]")) {
            const name = button.dataset.hold;
            if (/^(up|down|left|right)$/.test(name)) continue;
            button.hidden = !buttons[name];
            button.textContent = buttons[name] ?? "";
          }
          dress(play, pads, system, buttons);
          // The picture moves to its new place a moment later, on a slow computer
          // after several frames. What is still covered then stays covered.
          let covered = [];
          for (const end = performance.now() + 2000; performance.now() < end;) {
            for (let n = 0; n < 3; n++) await new Promise(requestAnimationFrame);
            covered = [];
            for (const button of play.querySelectorAll("button, a")) {
              const {x, y, width: w, height: h} = button.getBoundingClientRect();
              if (!button.checkVisibility() || w < 2) continue;
              const places = [[w / 2, h / 2], [4, h / 2], [w - 4, h / 2], [w / 2, 4],
                [w / 2, h - 4]];
              const at = places.map(([right, down]) =>
                document.elementFromPoint(x + right, y + down)?.closest("button, a"));
              if (at.some(found => found !== button))
                covered.push(`${system}: ${button.dataset.hold ?? (button.id || w)}`);
            }
            if (!covered.length) break;
          }
          wrong.push(...covered);
          const part = document.querySelector("#upper").offsetWidth / innerWidth;
          if (innerWidth < innerHeight && part < 0.55) narrow.push([system, part]);
        }
        return {wrong, narrow}"""
    )
    assert result == {"wrong": [], "narrow": []}


def test_the_question_who_plays_too_keeps_its_buttons_in_sight(site):
    page = open_free(site, "kites", 844, 390)
    for width, height in ((844, 390), (667, 320), (360, 640)):
        page(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=2,
            mobile=True,
        )
        page.wait(f"innerWidth === {width}")
        seen = page.js(
            """const dialog = document.querySelector("#seconds");
            dialog.showModal();
            const {bottom, right} = dialog.querySelector("[value=play]")
              .getBoundingClientRect();
            dialog.close();
            return [bottom <= innerHeight, right <= innerWidth]"""
        )
        assert seen == [True, True], (width, height)


@pytest.mark.parametrize("width", [521, 600, 768])
def test_on_a_tablet_the_last_game_leaves_room_for_the_words(site, width):
    page = open_free(site, "kites", width, 1024)
    page.js("location.hash = ''; 0")
    page.wait("!!document.querySelector('#last:not([hidden]) .picture')")
    result = page.js(
        """const parts = [...document.querySelectorAll("#last *")];
        return [Math.max(...parts.map(part => part.getBoundingClientRect().right)),
          document.querySelector("#last .picture").offsetWidth]"""
    )
    assert result[0] <= width
    assert result[1] >= 150


def test_a_phone_vibrates_only_if_wanted_and_stays_awake(site):
    page = show(site, 390, 844)
    page.js(
        """window.felt = 0;
        navigator.vibrate = () => { felt++; };
        window.locks = 0;
        navigator.wakeLock.request = async () => {
          const lock = new EventTarget();
          locks++;
          lock.release = () => { locks--; lock.dispatchEvent(new Event("release")); };
          return lock;
        };
        location.hash = "#play/lantern";
        return 0"""
    )
    playing(page)
    page.wait("locks === 1")
    page.touch("[data-hold=a]", 0.1)
    until(lambda: len(said(page, "keys")) >= 2)
    assert page.js("felt") == 0
    page.js(
        """const menu = document.querySelector("[data-setting=vibrate]");
        menu.value = "on";
        menu.dispatchEvent(new Event("change", {bubbles: true}));
        return 0"""
    )
    page.touch("[data-hold=a]", 0.1)
    until(lambda: page.js("felt") == 1)
    page.touch("#pause", 0.05)
    page.wait("engine.active.seen.paused && locks === 0")
    action = "getComputedStyle(document.querySelector('#play')).touchAction"
    assert page.js(action) == "manipulation"  # two quick taps do not zoom
    assert page.problems == []


# ---- for everybody -----------------------------------------------------------------


def test_everything_that_can_be_operated_has_a_name(site, made):
    page = show(site)
    pick(page, made("My Island.gba"))
    start(page)
    push(page, "#leave")
    page.wait("document.querySelectorAll('#mine li').length === 1")
    nodes = page("Accessibility.getFullAXTree")["nodes"]
    roles = {"button", "link", "checkbox", "combobox", "image"}
    named = [
        (node["role"]["value"], node.get("name", {}).get("value", ""))
        for node in nodes
        if not node["ignored"] and node["role"]["value"] in roles
    ]
    assert len(named) >= 12
    assert all(name for _, name in named), named


def test_leaving_while_the_sound_still_wakes_up_is_no_error(site):
    page = show(site)
    page.js(
        """const {Sound} = await import("/web/play/sound.js");
        const sound = new Sound(() => {}), data = new ArrayBuffer(808);
        const head = new DataView(data);
        head.setUint8(0, 2);
        head.setUint32(4, 32768, true);
        sound.take(data);
        sound.rest(true);
        sound.rest(false);
        sound.stop();
        await new Promise(done => setTimeout(done, 300));
        return 0"""
    )
    page.js("1")
    assert page.problems == []


def test_every_console_has_its_look(site):
    page, _ = site
    result = page.js(
        """const {LOOKS, dress, on} = await import("/web/play/console.js");
        const {SYSTEMS} = await import("/web/play/engine/systems.js");
        const light = colour => [1, 3, 5]
          .map(at => parseInt(colour.slice(at, at + 2), 16) / 255)
          .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
          .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
        const wrong = [], pads = document.querySelector("#pads");
        for (const [system, {name, buttons}] of Object.entries(SYSTEMS)) {
          const look = LOOKS[system];
          if (look?.name !== name) wrong.push([system, look?.name]);
          for (const back of [look.case, ...Object.values([look.faces].flat()
              .flatMap(one => typeof one === "string" ? [one] : Object.values(one)))]) {
            const [a, b] = [light(back), light(on(back))].sort((x, y) => y - x);
            if ((a + 0.05) / (b + 0.05) < 4.5) wrong.push([system, back]);
          }
          const play = document.createElement("div");
          dress(play, pads, system, buttons);
          // Every button that the console has is there once.
          for (const one of Object.keys(buttons))
            if (pads.querySelectorAll(`[data-hold=${one}]`).length !== 1)
              wrong.push([system, one]);
          if (!pads.querySelector(".faces [data-hold=b]")) wrong.push(system);
        }
        return wrong"""
    )
    assert result == []


def test_whoever_is_new_to_a_game_sees_its_keys_for_a_while(site):
    page = open_free(site, "kites")
    shown = "!document.querySelector('#my-keys-now').hidden"
    page.wait(shown)
    words = text(page, "#my-keys-now")
    assert words.startswith("Arrows move")
    for one in ("X = A", "Z = B", "Enter = Start", "Backspace = Select", "Q = L"):
        assert one in words
    assert "S = X" not in words  # this console has no X
    # It is over the strip, and neither over the picture nor where a note comes.
    apart = """const [a, b, c] = ["#my-keys-now", "#stage", "#tape"].map(one =>
        document.querySelector(one).getBoundingClientRect());
      return a.top >= b.bottom && a.left >= c.left && a.right <= c.left + 0.72 * c.width
        && a.bottom <= c.bottom + 1"""
    assert page.js(apart)
    # A key that is changed meanwhile is changed there, too. An open dialog
    # takes no time from it.
    push(page, "#show-settings")
    push(page, "#key-list [data-key=a]")
    page.key("KeyC")
    push(page, "#settings-done")
    assert "C = A" in text(page, "#my-keys-now")
    page.wait(f"!({shown})", 40)
    assert page.js("JSON.parse(localStorage['rewind-tree.player']).seen") == ["kites"]
    # Once is enough for a game, but another one has other buttons.
    for name, seen in (("kites", False), ("lantern", True)):
        page.js("location.hash = ''; 0")
        page.wait("!document.querySelector('#front').hidden")
        page.js(f"location.hash = '#play/{name}'; 0")
        playing(page)
        assert page.js(shown) is seen
    # A phone has buttons on its screen.
    page = open_free(site, "kites", 390, 844)
    assert not page.js(shown)


def test_the_question_who_plays_too_tells_both_their_keys(site):
    page = with_a_partner(site)
    words = text(page, "#my-keys")
    assert (
        words == "Your own keys are the arrows to move, Space or X = A, Z = B, "
        "Enter = Start, Backspace = Select."
    )
    # Until it is answered, nobody has had time to read the ones over the strip.
    assert page.js("!document.querySelector('#my-keys-now').hidden")


def test_the_names_of_a_console_are_told_for_keys_and_gamepad(site):
    page = open_free(site, "lantern")
    push(page, "#show-settings")
    assert "the lower one is B and the right one is A" in text(page, "#pad-help")
    page.js("document.querySelector('#settings').close(); 0")
    # The Start of a Master System is called Pause, and so is a button of this page.
    page.js("""engine.active.tell({type: "ready", title: "One", system: "SMS",
      width: 160, height: 144, fps: 60,
      buttons: {b: "1", a: "2", start: "Pause"}}); 0""")
    page.wait("document.querySelector('#play').dataset.system === 'SMS'")
    assert "Space X = 2 Z = 1 Enter = Pause" in " ".join(
        text(page, "#my-keys-now").split()
    )
    push(page, "#show-settings")
    rows = page.js(
        "[...document.querySelectorAll('#key-list span')].map(e => e.innerText)"
    )
    assert len(rows) == len(set(rows)) and "Pause (this page)" in rows
    page.js("document.querySelector('#settings').close(); 0")


def test_a_key_of_the_browser_is_refused_with_a_word(site):
    """With Ctrl held down, W would close the page. So such a key never did anything."""
    page = open_free(site, "lantern")
    push(page, "#show-settings")
    for code, name in (("ControlLeft", "Left Ctrl"), ("AltLeft", "Alt Left")):
        push(page, "#key-list [data-key=a]")
        page.key(code)
        assert (
            text(page, "#key-help")
            == f"{name} belongs to the browser. Press another key."
        )
        page.key("KeyC")
        assert text(page, "#key-list [data-key=a]") == "C"
        push(page, "#first-keys")
    page.js("document.querySelector('#settings').close(); 0")


def test_a_gamepad_does_nothing_behind_a_dialog(site):
    page = open_free(site, "lantern")
    page("Page.bringToFront")
    page.js("""window.pressed = new Set();
      navigator.getGamepads = () => [{connected: true, axes: [0, 0],
        buttons: Array.from({length: 17}, (_, i) =>
          ({pressed: pressed.has(i), value: 0}))}]; 0""")
    page.js("pressed.add(6); 0")  # its left trigger
    page.wait("engine.active.seen.rewinding")
    page.js("pressed.clear(); 0")
    page.wait("!engine.active.seen.rewinding")
    push(page, "#show-settings")
    page.wait("engine.active.seen.paused")
    before = len(page.js("engine.log"))
    page.js("pressed.add(6).add(0); 0")
    time.sleep(0.4)
    assert len(page.js("engine.log")) == before
    page.js("pressed.clear(); 0")
    push(page, "#settings-done")
    page.wait("!engine.active.seen.paused")  # as before the dialog


def test_a_console_can_have_its_own_keys(site):
    page, _ = site
    result = page.js(
        """const {changeKey, firstKeys, forgetSettings, keysOf} =
          await import("/web/play/settings.js");
        forgetSettings();
        const show = system => ["y", "b", "a", "rewind"].map(name =>
          keysOf(system)[name].replace("Key", "")).join("");
        const seen = [show("SNES"), show("MD")];
        changeKey("NES", "a", "KeyL");         // only there
        seen.push(show("SNES"), show("NES"));
        changeKey("GB", "rewind", "KeyS");  // so B of the Mega Drive moves
        const keys = keysOf("MD");
        const different = new Set(Object.values(keys)).size;
        seen.push(show("NES"), different === Object.keys(keys).length, keys.rewind);
        firstKeys("NES");
        seen.push(show("NES"), show("MD"));
        forgetSettings();
        return seen"""
    )
    assert result == ["AZXR", "ASDR", "AZXR", "AZLR", "AZLS", True, "KeyS"] + [
        "AZXR",
        "ASDR",
    ]


def test_no_key_ever_means_two_things(site):
    """Up on W took the R button of every other console away."""
    page, _ = site
    result = page.js(
        """const {changeFriendKey, changeKey, forgetSettings, friendKeysOf, keysOf,
          uses} = await import("/web/play/settings.js");
        forgetSettings();
        const consoles = {NES: "a b start select", GBA: "a b l r start select",
          SNES: "a b x y l r start select", MD: "a b x y l r start select"};
        for (const [system, names] of Object.entries(consoles))
          uses(system, names.split(" "));
        const wrong = [];
        const check = when => {
          for (const [system, names] of Object.entries(consoles)) {
            const mine = keysOf(system), all = [mine, friendKeysOf(system)]
              .flatMap(Object.values);
            if (new Set(all).size !== all.length || all.includes(undefined)
                || names.split(" ").some(name => !mine[name]))
              wrong.push([when, system, mine]);
          }
        };
        const others = [changeKey("NES", "up", "KeyW")];   // no button of a NES has W
        check("up");
        others.push(changeKey("NES", "a", "Space"), keysOf("NES").main,
          keysOf("GBA").main);
        check("a");
        others.push(changeFriendKey("SNES", "x", "KeyC"),
          changeFriendKey("NES", "a", "KeyZ"));
        check("friend");
        const codes = [..."QWERTASDFGZXCVBIJKLP"].map(one => `Key${one}`)
          .concat("Space", "Enter");
        let n = 7;
        const some = list => list[(n = n * 16807 % 2147483647) % list.length];
        for (let i = 0; i < 300; i++) {
          const system = some(Object.keys(consoles));
          changeKey(system, some(Object.keys(keysOf(system))), some(codes));
          check(i);
        }
        forgetSettings();
        return [others, wrong.slice(0, 2)]"""
    )
    assert result == [[None, "main", "KeyX", "Space", None, "first"], []]


def test_who_played_fast_with_space_gets_another_key_for_it(site):
    page = open_free(site, "lantern")
    old = {"keys": {"fast": "Space", "rewind": "KeyV"}, "own": {}, "friend": {}}
    page.js(
        f"localStorage.setItem('rewind-tree.player', {json.dumps(json.dumps(old))}); 0"
    )
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=site[1] + "#play/lantern")
    page.wait("document.querySelector('#play').dataset.system === 'GB'")
    keys = page.js("return (await import('/web/play/settings.js')).keysOf('GB')")
    assert (keys["main"], keys["rewind"]) == ("Space", "KeyV")
    assert keys["fast"] not in ("Space", "KeyV") and len(set(keys.values())) == len(
        keys
    )


HELD = """engine.log.filter(message => message.type === 'keys').at(-1)?.held.join()"""


def test_space_presses_what_jumps_and_the_help_says_so(site):
    page = show(site, 1366, 650)
    page.js("localStorage.setItem('many', '1'); 0")
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=site[1] + "#play/many-7")
    page.wait("document.querySelector('#play').dataset.system === 'GBA'")
    help_ = "#my-keys-now"
    assert "Arrows move Space Z jump (B) X throw (A)" in " ".join(
        text(page, help_).split()
    )
    page("Page.bringToFront")
    page.key("Space")
    page.wait(f"{HELD} === 'b'")
    page.key("KeyZ")  # two keys for one button do not let go of each other
    page.key("Space", "keyUp")
    time.sleep(0.1)
    assert page.js(HELD) == "b"
    page.key("KeyZ", "keyUp")
    page.wait(f"{HELD} === ''")
    # After a click Space belongs to the game, and not to the button that was clicked.
    push(page, "#show-moments")
    opened = page.js("document.querySelector('#moments').hidden")
    page.key("Space")
    page.wait(f"{HELD} === 'b'")
    page.key("Space", "keyUp")
    assert page.js("document.querySelector('#moments').hidden") == opened


def test_a_key_that_does_nothing_brings_the_help_back(site):
    page = open_free(site, "lantern")
    page.js("document.querySelector('#my-keys-now').hidden = true; 0")
    page.key("KeyX")
    page.key("KeyX", "keyUp")
    assert page.js("document.querySelector('#my-keys-now').hidden")
    page.key("KeyJ")
    page.wait("!document.querySelector('#my-keys-now').hidden")


def test_the_buttons_that_games_explain_are_there():
    systems = (PLAY / "engine" / "systems.js").read_text("utf-8")
    assert systems.count('main: "b"') == 6
    games = json.loads((PLAY / "games" / "games.json").read_text("utf-8"))["games"]
    for game in games:
        does = dict(game.get("does", {}))
        for name in [*does.pop("main", "a").split(), *does]:
            assert name in "up a b x y l r l2 r2 start select both".split(), game["id"]


def with_a_partner(site, width: int = 1366, height: int = 650) -> Page:
    """A game for two that an AI has learned, as seen on the first visit."""
    page = show(site, width, height)
    page.js("localStorage.setItem('many', '1'); 0")
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=site[1] + "#play/many-6")
    # The game waits for the answer.
    page.wait("document.querySelector('#seconds')?.open")
    return page


def test_enter_in_the_question_for_the_second_player_means_play(site):
    page = with_a_partner(site)
    page.press_enter()
    page.wait("!document.querySelector('#seconds').open")
    page.wait("engine.log.some(message => message.type === 'second')")
    assert [(one["who"], one["level"]) for one in said(page, "second")] == [("ai", 2)]
    # What to choose in the menu stays there until the round begins, and then goes.
    page.wait("!document.querySelector('#note').hidden")
    time.sleep(4)  # a usual note is gone by now
    assert page.js("document.querySelector('#note').hidden") is False
    assert noted(page) == "Choose 2 Players in the menu."
    page.js("engine.active.seen.waits = false; 0")
    page.wait("document.querySelector('#note').hidden")


def test_what_to_choose_in_the_menu_is_told_until_a_round_begins(site):
    page = with_a_partner(site)
    page.js("""
      const now = performance.now.bind(performance);
      window.later = 0;
      performance.now = () => now() + later;
      0""")
    page.press_enter()
    page.wait("!document.querySelector('#note').hidden")
    how, shown = (
        "Choose 2 Players in the menu.",
        "!document.querySelector('#note').hidden",
    )
    # A moment that looks like a round changes nothing, and neither does a long time.
    page.js("engine.active.seen.waits = false; 0")
    time.sleep(0.5)
    page.js("engine.active.seen.waits = true; later += 60000; 0")
    time.sleep(0.5)
    assert page.js(shown) is True and noted(page) == how
    # Another note is read first, and then it comes back.
    page.js("engine.active.tell({type: 'note', text: 'Something else.'}); 0")
    page.wait("document.querySelector('#note').textContent === 'Something else.'")
    page.wait(f"document.querySelector('#note').textContent === {how!r} && {shown}")
    # The round begins. A pause between two of them is no reason to say it again.
    page.js("engine.active.seen.waits = false; 0")
    time.sleep(1.5)
    page.js("later += 10000; 0")
    page.wait("document.querySelector('#note').hidden")
    page.js("engine.active.seen.waits = true; 0")
    time.sleep(0.5)
    assert page.js(shown) is False
    # But somebody who is in the menu for longer is told once more.
    page.js("later += 20000; 0")
    page.wait(shown)
    assert noted(page) == how
    page.wait("document.querySelector('#note').hidden")
    time.sleep(0.5)
    assert page.js(shown) is False


def test_a_game_for_one_is_no_game_with_the_ai(site):
    page = with_a_partner(site)
    page.press_enter()
    page.wait("!document.querySelector('#note').hidden")
    label = "document.querySelector('#second span').textContent"
    assert page.js(label) == "With the AI"
    page.js("engine.active.seen.waits = 'alone'; 0")
    page.wait(f"{label} === 'The AI cannot join'")
    page.wait("document.querySelector('#note').textContent.includes('a game for one')")
    assert noted(page).endswith("Choose 2 Players in the menu.")
    # Who plays on alone is not told again and again.
    page.wait("document.querySelector('#note').hidden")
    time.sleep(1.5)
    assert page.js("document.querySelector('#note').hidden") is True
    page.js("engine.active.seen.waits = false; 0")
    page.wait(f"{label} === 'With the AI'")


def test_a_pause_in_one_game_is_none_in_the_next(site):
    """The question for the second player pauses the game, also after such a pause."""
    page = show(site)
    page.js("localStorage.setItem('many', '1'); 0")
    page("Page.navigate", url="about:blank")
    page("Page.navigate", url=site[1] + "#play/lantern")
    playing(page)
    push(page, "#pause")
    page.wait("!document.querySelector('#paused').hidden")
    push(page, "#leave")
    page.wait("!document.querySelector('#front').hidden")
    page.js("engine.log.length = 0; location.hash = '#play/many-6'; 0")
    page.wait("document.querySelector('#seconds')?.open")
    page.wait("engine.active.seen.paused === true")
    page.press_enter()
    page.wait("engine.active.seen.paused === false")
    assert [one["on"] for one in said(page, "pause")] == [True, False]


def test_only_who_plays_with_the_ai_is_told_about_its_menu(site):
    page = with_a_partner(site)
    page.js("document.querySelector('#seconds [value=friend]').click(); 0")
    words = page.js("document.querySelector('#friend-how').textContent")
    assert "Start" in words and "Select" in words
    push(page, "#seconds [value=play]")
    page.wait("engine.log.some(message => message.type === 'second')")
    time.sleep(0.5)
    assert "Choose 2 Players" not in noted(page)
    # Cancel asks nothing of the engine, and Escape neither.
    push(page, "#second")
    push(page, "#seconds-cancel")
    page.wait("!document.querySelector('#seconds').open")
    assert len(said(page, "second")) == 1


def test_a_game_for_one_offers_no_second_player(site):
    page = open_free(site, "kites")
    assert page.js("document.querySelector('#second').hidden") is True


def test_a_playstation_has_two_more_shoulder_buttons(site, made):
    page = show(site)
    pick(page, made("mine.exe"))
    start(page)
    for code, name in (("Digit1", "l2"), ("Digit2", "r2"), ("KeyQ", "l")):
        page.key(code)
        until(
            lambda name=name: (
                said(page, "keys")[-1:] == [{"type": "keys", "held": [name]}]
            )
        )
        page.key(code, "keyUp")
        until(lambda: said(page, "keys")[-1:] == [{"type": "keys", "held": []}])
    page.js("document.querySelector('#back')?.click()")


def test_both_players_share_their_files():
    for name in SHARED:
        assert (PLAY / name).read_bytes() == (LOCAL / name).read_bytes(), name


def test_a_page_whose_files_do_not_come_says_so(site):
    page, url = site
    page("Network.enable")
    page("Network.setBlockedURLs", urls=["*start.js", "*front.js"])
    try:
        page("Page.navigate", url="about:blank")
        page("Page.navigate", url=url)
        page.wait("document.querySelector('#front-says') !== null")
        after = "getComputedStyle(document.querySelector('#front-says'), '::after')"
        page.wait(f"/reload/.test({after}.content)")
        assert page.js(f"{after}.visibility") == "hidden"
        page.js("document.getAnimations().forEach(one => one.finish()); 0")
        page.wait(f"{after}.visibility === 'visible'")
    finally:
        page("Network.setBlockedURLs", urls=[])
        page("Network.disable")


def test_every_free_game_has_its_place(site):
    page = show(site)
    games = json.loads((PLAY / "games" / "games.json").read_text(encoding="utf-8"))
    known = page.js(
        f"""const {{about}} = await import("/web/play/shop.js");
        return {json.dumps(games["games"])}.map(game =>
          [game.id, about(game).kind, about(game).warning ?? "", game.credit.line])"""
    )
    for name, kind, warning, line in known:
        assert kind != "more", name
        for word in ("horror", "flashing"):  # what the list says is said before, too
            assert word not in line.lower() or word in warning.lower(), name


def test_the_app_can_be_installed_without_a_service_worker():
    app = json.loads((PLAY / "app.webmanifest").read_text(encoding="utf-8"))
    assert all((PLAY / icon["src"]).is_file() for icon in app["icons"])
    for path in PLAY.glob("*.js"):
        assert "serviceWorker" not in path.read_text(encoding="utf-8")


def test_the_puzzle_page_and_the_player_know_each_other():
    assert 'href="play/"' in (ROOT / "web/index.html").read_text(encoding="utf-8")
    player = (PLAY / "index.html").read_text(encoding="utf-8")
    assert 'href="../"' in player
    # The AI of that page only guesses, so nothing may promise that it learns.
    assert "learn" not in re.search(r'<a href="../">(.*?)</a>', player)[1]
