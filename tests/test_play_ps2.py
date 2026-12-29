"""The page for PlayStation 2 games: its files, and the emulator with a small game."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import time
from pathlib import Path

import pytest
from test_play_visit import address  # noqa: F401
from test_player_page import push, text
from test_web import Page, tab

PAGE = Path(__file__).resolve().parents[1] / "web/play/ps2"
GAMES = json.loads((PAGE / "games.json").read_text("utf-8"))["games"]


@pytest.mark.parametrize("game", GAMES, ids=lambda game: game["id"])
def test_a_game_is_whole_and_has_its_licence(game):
    folder = PAGE / "games" / game["id"]
    packed = (folder / game["file"]).read_bytes()
    assert len(packed) == game["bytes"] < 100_000_000  # GitHub takes no more
    data = gzip.decompress(packed)
    assert len(data) == game["size"]
    assert hashlib.sha256(data).hexdigest() == game["sha256"]
    assert len((folder / "LICENCE.txt").read_text("utf-8")) > 1000
    assert (folder / "cover.webp").is_file()
    assert set(game["credit"]) == {"author", "licence", "source"}


def test_the_core_is_the_one_that_its_readme_describes():
    words = (PAGE / "source/README.md").read_text("utf-8")
    rows = re.findall(r"^\| `(.+?)` \| ([\d,]+) \| `(\w{64})` \|$", words, re.M)
    assert [name for name, *_ in rows] == ["Play.js", "Play.wasm", "LIBSD"]
    for name, size, checksum in rows:
        data = (PAGE / "core" / name).read_bytes()
        assert len(data) == int(size.replace(",", ""))
        assert hashlib.sha256(data).hexdigest() == checksum


def begin(page: Page, name: str) -> None:
    number = [game["id"] for game in GAMES].index(name)
    page.wait(f"document.querySelectorAll('#games button').length > {number}")
    page.js(f"document.querySelectorAll('#games button')[{number}].click(); return 0")
    page.wait("globalThis.ps2 && document.querySelector('#message').hidden", 60)
    page.wait("ps2.machine.time > 1500", 60)


def test_a_game_plays_is_saved_and_goes_on_another_day(address, tmp_path):  # noqa: F811
    address += "ps2/"
    with tab(tmp_path / "chrome") as page:
        # The server sends no special headers: the page gets them by itself.
        page("Page.navigate", url=address)
        page.wait("document.body?.dataset.ready === 'true'", 40)
        assert page.js("return crossOriginIsolated")
        assert "PlayStation 2" in text(page, "h1")

        begin(page, "assteroids")
        assert page.js("return location.hash") == "#play/assteroids"
        assert "thrust" in text(page, "#keys")
        page.js("ps2.pads.key('KeyZ', true); return 0")
        page.wait("ps2.pads.sent[0][13] === 1")
        page.js("ps2.pads.letGo(); return 0")
        page.wait("ps2.pads.sent[0][13] === 0")

        push(page, "#pause")
        time.sleep(0.5)
        still = page.js("return ps2.machine.time")
        time.sleep(0.5)
        assert page.js("return ps2.machine.time") == still
        push(page, "#pause")
        page.wait(f"ps2.machine.time > {still}")

        push(page, "#save")
        page.wait("document.querySelector('#told').textContent.startsWith('Saved')")
        page.js("location.reload(); return 0")
        time.sleep(1)
        page.wait("document.body?.dataset.ready === 'true'", 40)
        begin(page, "assteroids")
        page.wait("!document.querySelector('#load').disabled")
        push(page, "#load")
        page.wait("document.querySelector('#told').textContent.startsWith('You are')")
        before = page.js("return ps2.machine.time")
        page.wait(f"ps2.machine.time > {before} + 200")
        assert not page.problems


def test_a_file_that_is_no_game_is_refused_with_words(address, tmp_path):  # noqa: F811
    with tab(tmp_path / "chrome") as page:
        page("Page.navigate", url=address + "ps2/")
        page.wait("document.body?.dataset.ready === 'true'", 40)
        for name, words in (("game.zip", "Unpack that first"), ("a.txt", ".iso")):
            page.js(
                "const all = new DataTransfer();"
                f"all.items.add(new File(['x'], {json.dumps(name)}));"
                "dispatchEvent(new DragEvent('drop', {dataTransfer: all})); return 0"
            )
            assert words in text(page, "#own-says")
        assert page.js("return document.querySelector('#play').hidden")
