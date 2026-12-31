"""PlayStation 2 games on the page: their files, and the emulator with a small game."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import pytest
from test_play_visit import address  # noqa: F401
from test_player_page import push, text
from test_web import Page, tab

PAGE = Path(__file__).resolve().parents[1] / "web/play/ps2"
sys.path.insert(0, str(PAGE / "source"))

import disc  # noqa: E402

GAMES = json.loads((PAGE / "games.json").read_text("utf-8"))["games"]


@pytest.mark.parametrize("game", GAMES, ids=lambda game: game["id"])
def test_a_game_is_whole_and_has_its_licence(game):
    folder = PAGE / "games" / game["id"]
    packed = (PAGE / "games" / game["file"]).read_bytes()
    assert len(packed) == game["bytes"] < 100_000_000  # GitHub takes no more
    data = gzip.decompress(packed)
    assert len(data) == game["size"]
    assert hashlib.sha256(data).hexdigest() == game["sha256"]
    assert len((folder / "LICENCE.txt").read_text("utf-8")) > 1000
    assert (folder / "cover.webp").is_file()
    assert {"author", "licence", "source_url"} <= set(game["credit"])


def test_the_core_is_the_one_that_its_readme_describes():
    words = (PAGE / "source/README.md").read_text("utf-8")
    rows = re.findall(r"^\| `(.+?)` \| ([\d,]+) \| `(\w{64})` \|$", words, re.M)
    assert [name for name, *_ in rows] == ["Play.js", "Play.wasm", "LIBSD"]
    for name, size, checksum in rows:
        data = (PAGE / "core" / name).read_bytes()
        assert len(data) == int(size.replace(",", ""))
        assert hashlib.sha256(data).hexdigest() == checksum


# The emulator draws with WebGL 2, and a build machine has no graphics card.
DRAWS = "--use-angle=swiftshader", "--enable-unsafe-swiftshader"


def ready(page: Page) -> None:
    page.wait("document.querySelector('#front-says')?.textContent === ''", 40)


def play(page: Page, seconds: float = 60) -> None:
    page.wait(
        "globalThis.ps2 && document.querySelector('#p2-message')?.hidden", seconds
    )
    page.wait("ps2.machine.time > 1500", seconds)


def test_a_game_plays_is_saved_and_goes_on_another_day(address, tmp_path):  # noqa: F811
    with tab(tmp_path / "chrome", *DRAWS) as page:
        page("Page.navigate", url=address)
        ready(page)
        assert not page.js("return crossOriginIsolated")
        # It stands among all others, and has an address like them.
        search = (
            "const menu = document.querySelector('#of-console'); menu.value = 'PS2';"
        )
        page.js(f"{search} document.querySelector('#finder').dispatchEvent("
                "new Event('input')); return 0")  # fmt: skip
        links = "[...document.querySelectorAll('#free-list li > a')]"
        assert page.js(f"return {links}.map(a => a.hash)") == [
            f"#play/{game['id']}" for game in GAMES
        ]
        # The server sends no special headers: the page gets them by itself.
        page.js(f"{links}.find(a => a.hash === '#play/assteroids').click(); return 0")
        play(page)
        assert page.js("return crossOriginIsolated")
        assert page.js("return location.hash") == "#play/assteroids"
        assert "thrust" in text(page, "#p2-keys")
        page.js("ps2.pads.key('KeyZ', true); return 0")
        page.wait("ps2.pads.sent[0][13] === 1")
        page.js("ps2.pads.letGo(); return 0")
        page.wait("ps2.pads.sent[0][13] === 0")
        # Space does what a game needs most: here it fires, which is R2.
        page.js("ps2.pads.key('Space', true); return 0")
        page.wait("ps2.pads.sent[0][18] === 1 && ps2.pads.sent[0][13] === 0")
        page.js("ps2.pads.letGo(); return 0")
        assert "Space" in text(page, "#p2-keys")

        push(page, "#p2-pause")
        time.sleep(0.5)
        still = page.js("return ps2.machine.time")
        time.sleep(0.5)
        assert page.js("return ps2.machine.time") == still
        push(page, "#p2-pause")
        page.wait(f"ps2.machine.time > {still}")

        told = "document.querySelector('#p2-told').textContent"
        push(page, "#p2-save")
        page.wait(f"{told}.startsWith('Saved')")
        push(page, "#p2-back")
        page.wait("document.querySelector('#last h2')?.textContent === 'Assteroids'")
        assert not page.js("return !!document.querySelector('#p2-play')")
        push(page, "#last a")
        play(page)
        page.wait("!document.querySelector('#p2-load').disabled")
        push(page, "#p2-load")
        page.wait(f"{told}.startsWith('You are')")
        before = page.js("return ps2.machine.time")
        page.wait(f"ps2.machine.time > {before} + 200")

        # The other consoles go on as always in the same page.
        page.js("location.hash = '#play/infinity'; return 0")
        page.wait(
            "document.querySelector('#play')?.dataset.system === 'GB'"
            " && document.querySelector('#message').hidden",
            60,
        )
        assert not page.problems


def test_a_browser_without_3d_graphics_is_told(address, tmp_path):  # noqa: F811
    with tab(tmp_path / "chrome", "--disable-software-rasterizer") as page:
        page("Page.navigate", url=address + "#play/pong")
        ready(page)
        if page.js("return !!document.createElement('canvas').getContext('webgl2')"):
            pytest.skip("this Chrome has a graphics card all the same")
        page.wait("!!document.querySelector('#p2-message-again:not([hidden])')", 40)
        assert "WebGL 2" in text(page, "#p2-message-text")
        push(page, "#p2-message-again")
        page.wait("!document.querySelector('#p2-play')")
        ready(page)


def test_a_visitors_own_file_waits_until_the_page_is_ready(address, tmp_path):  # noqa: F811
    with tab(tmp_path / "chrome", *DRAWS) as page:
        page("Page.navigate", url=address)
        ready(page)
        packed = f"ps2/games/{next(g['file'] for g in GAMES if g['id'] == 'pong')}"
        page.js(
            f"const packed = await fetch({json.dumps(packed)});"
            "const data = await new Response(packed.body.pipeThrough("
            "new DecompressionStream('gzip'))).blob();"
            "const all = new DataTransfer();"
            "all.items.add(new File([data], 'Mine.elf'));"
            "dispatchEvent(new DragEvent('drop', {dataTransfer: all})); return 0"
        )
        page.wait("!document.querySelector('#opening-play').disabled")
        assert text(page, "#opening-title") == "Mine"
        assert "PS2 game" in text(page, "#opening-says")
        push(page, "#opening-play")
        play(page)
        assert text(page, "#p2-title") == "Mine"
        assert page.js("return location.hash").startswith("#play/ps2-")


def test_a_disc_tells_which_playstation_it_is_for(address, tmp_path):  # noqa: F811
    """Both are .iso files: the name of the program to start is what differs."""
    for name, line in (("one", "BOOT = cdrom:"), ("two", "BOOT2 = cdrom0:")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "GAME.ELF").write_bytes(b"x" * 5000)
        (folder / "SYSTEM.CNF").write_text(f"{line}\\GAME.ELF;1\r\n")
        disc.make(folder, "GAME.ELF", tmp_path / f"{name}.iso")
    with tab(tmp_path / "chrome", *DRAWS) as page:
        page("Page.navigate", url=address)
        for name, right in (("one", False), ("two", True)):
            data = base64.b64encode((tmp_path / f"{name}.iso").read_bytes()).decode()
            assert right is page.js(
                "const {isOne} = await import('/web/play/ps2/shelf.js');"
                f"const data = Uint8Array.from(atob('{data}'), c => c.charCodeAt(0));"
                "return isOne(new File([data], 'a.iso'))"
            )
