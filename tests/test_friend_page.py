"""Two browsers that find each other as two people would, over WebRTC on this
computer, and play one game. The way between them is as slow as over the internet.
No other server is asked: the address of the one that tells a browser its own is
taken out of the page."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
import test_together
from test_player_page import push, text
from test_together import ALONE, PLAY, Files, code
from test_web import Page, tab

site = test_together.site
HOOKS = Path(__file__).with_name("friend.js").read_text("utf-8")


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
    page.wait(
        "document.querySelector('#play')?.dataset.system || "
        "document.querySelector('#before')?.open"
    )
    if page.js("document.querySelector('#before').open"):
        push(page, "#before-play")  # a game with a warning
        page.wait("document.querySelector('#play')?.dataset.system")
    asked = page.js("asked.length")
    if not page.js("document.querySelector('#seconds').open"):
        push(page, "#second")
    push(page, "#with-far")
    push(page, "#seconds [value=play]")
    see(page, "#far-ask")
    assert page.js("asked.length") == asked  # nothing before somebody agrees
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
        page.wait("document.querySelector('#message')?.hidden")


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
    one.wait("/friend has paused/.test(document.querySelector('#paused')?.textContent)")
    assert shown(one, "#paused") and text(two, "#paused") == "Paused"
    push(two, "#pause")
    one.wait("document.querySelector('#paused')?.hidden")
    # A page that cannot be seen is a pause, and so is a dialog.
    hide = """
      Object.defineProperty(document, "hidden", {value: %s, configurable: true});
      document.dispatchEvent(new Event("visibilitychange"));"""
    two.js(hide % "true")
    one.wait("!document.querySelector('#paused')?.hidden")
    two.js(hide % "false")
    one.wait("document.querySelector('#paused')?.hidden")
    push(one, "#show-settings")
    two.wait("!document.querySelector('#paused')?.hidden")
    push(one, "#settings-done")
    two.wait("document.querySelector('#paused')?.hidden")

    same(one, two, 8)
    push(two, "#both-back")
    for page in (one, two):
        page.wait("/seconds back/.test(document.querySelector('#note')?.textContent)")
    same(one, two, 8)
    push(one, "#restart")
    assert "for both of you" in text(one, "#restarting")
    push(one, "#restarting [value=restart]")
    two.wait("/again for both/.test(document.querySelector('#note')?.textContent)")
    same(one, two, 8)

    push(one, "#leave")
    see(two, "#message")
    assert "Your friend has left the game." in text(two, "#message")
    see(one, "#front")
    push(two, "#again")  # alone, as if nothing had been
    two.wait("!document.querySelector('#play')?.classList.contains('far')")
    see(two, "#rewind")
    # A later trouble is no matter of the two of them any more.
    two.js("""newest.dispatchEvent(new MessageEvent("message",
      {data: {type: "error", text: "Some trouble."}}))""")
    see(two, "#message")
    assert "no longer play together" not in text(two, "#message")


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
    kept = "return (await import('/web/play/engine/store.js')).readAll('games')"
    assert two.js(kept) == []


ASLEEP = 17  # seconds; the first player is told after 15, and gives up after 300


def test_the_first_player_waits_for_a_page_that_sleeps(pair):
    """As a phone does with the page of somebody who is in the messenger."""
    one, two, url = pair
    two("Page.navigate", url=invite(one, url, "kittygame"))
    see(two, "#far-ask")
    for page in (one, two):  # neither gets through to the other
        page.js("""{
          const {addIceCandidate} = RTCPeerConnection.prototype;
          window.asleep = true;
          RTCPeerConnection.prototype.addIceCandidate = async function (where) {
            if (!asleep) return addIceCandidate.call(this, where);
          };
        }""")
    push(two, "#far-go")
    see(two, "#far-send")
    paste(one, two.js("document.querySelector('#far-code').value"))
    time.sleep(ASLEEP)
    assert "go back to it, without loading it again" in text(one, "#far-says")
    for page in (one, two):
        page.js("asleep = false")
    together(one, two)


def test_an_answer_can_be_opened_as_a_link(pair):
    one, two, url = pair
    link = invite(one, url, "w4f")
    answer = join(two, link)
    assert "/#answer/" in answer
    # The other tab of the first browser hands it over, and says so.
    opened = one.js(f"!!(window.other = window.open({json.dumps(answer)}))")
    assert opened
    together(one, two)
    one.wait(
        "/has arrived/.test(other.document.querySelector('#far-end')?.textContent)"
    )
    one.js("other.close()")
    # In a browser where nobody waits for it, it can at least be copied.
    two("Page.navigate", url="about:blank")
    two("Page.navigate", url=answer)
    see(two, "#far-send")
    assert "No other tab of this browser waits" in text(two, "#far-send")
    assert two.js("document.querySelector('#far-code').value") == answer


def test_an_answer_may_be_opened_in_the_tab_that_waits(pair):
    """Nothing is lost by it, also not if it is opened again later."""
    one, two, url = pair
    link = invite(one, url, "w4f")
    game = one.js("location.hash")
    answer = join(two, link)
    two("Page.navigate", url=answer)  # by mistake, where it was made
    two.wait("/your own answer/.test(document.querySelector('#far-says')?.textContent)")
    assert shown(two, "#far-send") and "#" not in two.js("location.href")
    one("Page.navigate", url=answer.replace("#answer/", "#answer/AAAA"))
    one.wait("/not a whole/.test(document.querySelector('#far-says')?.textContent)")
    assert shown(one, "#far-send") and one.js("location.hash") == game
    one("Page.navigate", url=answer)
    together(one, two)
    assert one.js("location.hash") == game
    one("Page.navigate", url=answer)
    time.sleep(1)
    assert one.js("location.hash") == game
    same(one, two, 6)


def test_an_answer_opened_in_another_game_can_be_copied(pair):
    """A dialog that is closed late must not take the place of the next one."""
    one, two, url = pair
    answer = join(two, invite(one, url, "kittygame"))
    two("Page.navigate", url="about:blank")
    two("Page.navigate", url=f"{url}#play/w4f")
    two.wait("document.querySelector('#play')?.dataset.system")
    push(two, "#second")
    push(two, "#with-far")
    push(two, "#seconds [value=play]")
    see(two, "#far-ask")
    two("Page.navigate", url=answer)
    see(two, "#far-send")
    assert two.js("document.querySelector('#far-code').value") == answer


def test_a_page_that_stood_still_goes_on(pair):
    one, two, url = pair
    meet(one, two, url, "kittygame")
    same(one, two, 4)
    one.js("""(() => {
      const end = performance.now() + 14000;
      while (performance.now() < end);
    })()""")
    same(one, two, 12)
    for page in (one, two):
        assert not shown(page, "#message")


def test_a_save_that_was_not_stored_is_still_told_afterwards(pair):
    one, two, url = pair
    link = invite(one, url, "rhde")
    two("Page.navigate", url=f"{url}#play/rhde")
    see(two, "#rewind")
    time.sleep(1)
    two.js("""newest.dispatchEvent(new MessageEvent("message",
      {data: {type: "unsaved", data: new Uint8Array(8192)}}))""")
    push(two, "#leave")
    see(two, "#trouble")
    two("Page.navigate", url=link)
    see(two, "#far-ask")
    push(two, "#far-go")
    see(two, "#far-send")
    paste(one, two.js("document.querySelector('#far-code').value"))
    together(one, two)
    push(two, "#leave")
    see(two, "#front")
    assert shown(two, "#trouble")
    assert "could not be stored" in text(two, "#trouble")


def test_a_game_alone_loads_nothing_of_all_this(pair):
    one, _, url = pair
    Files.asked.clear()
    one("Page.navigate", url=f"{url}#play/w4f")
    one.wait("document.querySelector('#play')?.dataset.system")
    asked = {path.split("/")[-1] for path, _ in Files.asked}
    assert "worker.js" in asked
    assert not asked & {"friend.js", "meeting.js", "together.js", "wire.js"}


def test_both_are_told_that_nothing_is_kept(pair):
    one, two, url = pair
    link = invite(one, url, "kittygame")
    push(one, "#far-send [data-far=close]")
    push(one, "#second")
    assert "beta" in text(one, "#with-far").lower()
    push(one, "#with-far")
    push(one, "#seconds [value=play]")
    see(one, "#far-ask")
    two("Page.navigate", url=link)
    see(two, "#far-ask")
    for page in (one, two):
        words = text(page, "#far-ask")
        assert "Nothing of this game is kept, not even what you save inside it" in words
        assert "your own saves stay as they are" in words
        assert "beta" in words.lower()


def test_wrong_texts_are_explained(pair):
    one, two, url = pair
    link = invite(one, url, "kittygame")

    def tried(words: str) -> str:
        one.js("document.querySelector('#far-says').textContent = ''")
        one.js("document.querySelector('#far-answer').value = ''")
        paste(one, words)
        one.wait("document.querySelector('#far-says')?.textContent")
        return text(one, "#far-says")

    assert "not a whole answer" in tried("ok, let's play")
    assert "This is the invitation itself" in tried(link)
    answer = join(two, link)
    assert "not a whole answer" in tried(answer[:-9])
    # A new invitation, and the answer to the old one.
    push(one, "#far-send [data-far=close]")
    one.wait("!document.querySelector('#far')?.open")
    invite(one, url, "kittygame")
    assert "another invitation" in tried(answer)
    for bad, words in (
        (url + "#join/abc", "not whole"),
        (link[:-6], "not whole"),
        (answer.replace("#answer", "#join"), "answer, and not an invitation"),
        (
            f"{url}#join/{code(about=bytes([0, 7]) + b'no-game')}",
            "does not know the game",
        ),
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
    """It is never sent. The second one chooses the same file, or is told it is not."""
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
    one.wait("!document.querySelector('#opening-play')?.disabled")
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
    assert "My Cats" in text(two, "#far-game")
    assert "no free game" in text(two, "#far-ask")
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


def test_a_warning_comes_first_and_a_closed_page_is_told(pair):
    one, two, url = pair
    link = invite(one, url, "thwaite")
    two("Page.navigate", url=link)
    see(two, "#far-ask")
    assert "flashing lights" in text(two, "#far-ask")  # before anybody joins
    push(two, "#far-go")
    see(two, "#far-send")
    paste(one, two.js("document.querySelector('#far-code').value"))
    together(one, two)
    same(one, two, 4)
    two("Page.navigate", url="about:blank")
    see(one, "#message", 60)
    assert "You no longer play together" in text(one, "#message")
    two("Page.navigate", url=url)


def test_it_fits_on_every_screen(pair):
    one, two, url = pair
    link = invite(one, url, "firebrawl")
    fits = """return (() => {
      const box = document.querySelector('%s').getBoundingClientRect();
      return box.left >= 0 && box.top >= 0 && box.right <= innerWidth
        && box.bottom <= innerHeight &&
          document.documentElement.scrollWidth <= innerWidth;
    })()"""
    for page in (one, two):
        for name in SIZES:
            size(page, name)
            if page is two and not shown(two, "#far-send"):
                two("Page.navigate", url=link)
                see(two, "#far-ask")
                size(two, "flat")  # too low for all of it, so it begins at the top
                two.js("document.querySelector('#far').close()")
                two.wait("!document.querySelector('#far')?.open")
                two("Page.navigate", url=link)
                see(two, "#far-ask")
                assert two.js("document.querySelector('#far').scrollTop") == 0
                assert two.js(fits % "#far-title")
                size(two, name)
                join(two, link)
            # A new size takes a moment to arrive.
            page.wait(fits % "#far")
    paste(one, two.js("document.querySelector('#far-code').value"))
    together(one, two)
    for name in SIZES:
        size(one, name)
        for part in ("#both-back", "#pause", "#far-line", "#screens", "#leave"):
            one.wait(fits % part)
        # The picture keeps most of the room.
        high = {"wide": 500, "tall": 200, "flat": 200}[name]
        tall = "document.querySelector('#upper').getBoundingClientRect().height"
        one.wait(f"{tall} > {high}")
