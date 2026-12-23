"""Small made-up sessions; the pictures are plain colours, not from any game."""

from __future__ import annotations

import base64
import io
import json

import pytest
from PIL import Image

from rewind_tree import play_tree
from rewind_tree.play_tree import describe_moves, read_log, to_dict

SIZE = (240, 160)
MAGENTA = (200, 0, 200)


def entry(step, parent, moves="a", note="", frames=60, **more) -> dict:
    return {
        "step": step,
        "parent": parent,
        "moves": moves,
        "note": note,
        "frames": frames,
        **more,
    }


def sheet(colours, columns=None, size=SIZE, empty=MAGENTA) -> Image.Image:
    columns = columns or min(4, len(colours))
    rows = -(-len(colours) // columns)
    image = Image.new("RGB", (columns * size[0], rows * size[1]), empty)
    for index, colour in enumerate(colours):
        at = (index % columns * size[0], index // columns * size[1])
        image.paste(Image.new("RGB", size, colour), at)
    return image


@pytest.fixture
def session(tmp_path):
    """Writes a session: log entries, and the screens of each step by number."""

    def write(entries, pictures=None):
        folder = tmp_path / "runs" / "play" / "made-up"
        folder.mkdir(parents=True, exist_ok=True)
        lines = "".join(json.dumps(entry) + "\n" for entry in entries)
        (folder / "log.jsonl").write_text(lines, encoding="utf-8")
        for number, picture in (pictures or {}).items():
            picture.save(folder / f"{number}.png")
        return folder

    return write


def decoded(uri: str) -> Image.Image:
    prefix = "data:image/webp;base64,"
    assert uri.startswith(prefix)
    data = base64.b64decode(uri.removeprefix(prefix), validate=True)
    return Image.open(io.BytesIO(data)).convert("RGB")


# Step 3 was left for a second try from step 1.
FORKED = [
    entry(0, -1, note="start", rom="C:\\games\\12 - My Game (U) [!].gba"),
    entry(1, 0),
    entry(2, 1, note="first try"),
    entry(3, 2),
    entry(4, 1, note="lost; try again"),
    entry(5, 4),
]


def test_the_main_route_leads_to_the_last_step(session):
    nodes = to_dict(session(FORKED))["nodes"]
    assert [node["step"] for node in nodes if node["main"]] == [0, 1, 4, 5]


def test_a_rewind_is_a_step_that_grew_from_an_older_one(session):
    nodes = to_dict(session(FORKED))["nodes"]
    assert [node["step"] for node in nodes if node["rewind"]] == [4]
    assert nodes[4]["note"] == "lost; try again"
    left_by = {node["step"]: node["left_by"] for node in nodes if not node["main"]}
    assert left_by == {2: 4, 3: 4}
    assert all(node["left_by"] is None for node in nodes if node["main"])


def test_game_time_counts_the_route_and_the_whole_session(session):
    data = to_dict(session(FORKED))
    assert [node["route_frames"] for node in data["nodes"]] == [
        *(60, 120, 180, 240),
        *(180, 240),
    ]
    assert [node["spent"] for node in data["nodes"]] == [60, 120, 180, 240, 300, 360]
    assert data["frames"] == 360


def test_the_name_comes_from_the_rom_but_its_folder_does_not(session):
    data = to_dict(session(FORKED))
    assert data["game"] == "My Game"
    assert "games" not in json.dumps(data)


def test_stray_and_missing_numbers_do_not_shift_the_tree(session):
    log = [
        entry(0, -1),
        entry(1, 0),
        entry(2, 1),
        entry(3, 2, moves="", frames=1),
        entry(3, 2, note="the real one"),
        entry(5, 2),
        entry(6, 5),
    ]
    data = to_dict(session(log))
    nodes = data["nodes"]
    assert [node["step"] for node in nodes] == [0, 1, 2, 3, 5, 6]
    assert [node["parent"] for node in nodes] == [-1, 0, 1, 2, 2, 4]
    assert nodes[3]["note"] == "the real one"
    assert [node["step"] for node in nodes if node["rewind"]] == [5]
    assert data["frames"] == 360


def test_a_repeated_number_keeps_the_later_entry(session):
    log = [entry(0, -1), entry(1, 0, note="old"), entry(1, 0, note="new"), entry(2, 1)]
    steps = read_log(session(log) / "log.jsonl")
    assert [(step["step"], step["note"]) for step in steps] == [
        (0, ""),
        (1, "new"),
        (2, ""),
    ]


def test_steps_after_an_empty_one_join_the_step_before_it(session):
    log = [entry(0, -1), entry(1, 0, moves=" "), entry(2, 1)]
    steps = read_log(session(log) / "log.jsonl")
    assert [(step["step"], step["parent"]) for step in steps] == [(0, -1), (2, 0)]


@pytest.mark.parametrize(
    ("log", "message"),
    [([], "no steps"), ([entry(0, -1), entry(5, 4)], "step 5 grew from step 4")],
)
def test_a_log_that_makes_no_tree_is_refused(session, log, message):
    with pytest.raises(ValueError, match=message):
        to_dict(session(log))


def test_a_broken_line_is_named(session):
    log = session(FORKED) / "log.jsonl"
    log.write_text(log.read_text(encoding="utf-8") + '{"step": 6', encoding="utf-8")
    with pytest.raises(ValueError, match=r"log\.jsonl, line 7"):
        read_log(log)


def test_moves_are_grouped_by_the_picture_they_led_to():
    made, unmade = describe_moves(
        "a*2 .90 ! b+up:32 up#3 ! touch:64,52 x right#1", None
    )
    assert made == [
        ["A ×2", "wait 1.5 s"],
        ["hold B + Up 0.5 s", "walk up 3 tiles"],
        ["touch 64, 52", "X", "walk right 1 tile"],
    ]
    assert unmade == []


def test_a_script_that_ends_with_a_picture_has_no_extra_group():
    assert describe_moves("start !", None)[0] == [["Start"]]
    assert describe_moves(".1 ! !", None)[0] == [["wait 1 frame"], []]


def test_moves_after_a_battle_started_are_listed_as_never_made():
    # Tapping is two moves for play.py. It stopped while waiting, before "! b b".
    made, unmade = describe_moves("a ! up:60 ! b*2", "battle started; 5 moves left")
    assert made == [["A"], ["hold Up 1 s"]]
    assert unmade == ["B ×2"]


def test_every_step_keeps_its_screens_unchanged(session):
    red, green, blue = (200, 0, 0), (0, 200, 0), (0, 0, 200)
    five = sheet([red, green, blue, red, green])
    folder = session(
        [entry(0, -1, "a ! a ! a ! a ! a"), entry(1, 0)], {0: five, 1: sheet([blue])}
    )
    data = to_dict(folder)
    first, second = data["nodes"]
    assert data["screen"] == SIZE
    assert (first["screens"], first["columns"]) == (5, 4)
    assert (second["screens"], second["columns"]) == (1, 1)
    assert decoded(data["pictures"][first["shot"]]).tobytes() == five.tobytes()


def test_old_sheets_do_not_count_the_repeated_last_screen_or_black_cells(session):
    red, green = (200, 0, 0), (0, 200, 0)
    old = sheet([red, green, green], columns=4, empty=(0, 0, 0))
    data = to_dict(session([entry(0, -1, "a ! a !")], {0: old}))
    assert data["nodes"][0]["screens"] == 2


def test_the_small_picture_is_the_last_screen_that_shows_something(session):
    drawn = Image.new("RGB", (256, 384), (0, 200, 0))
    drawn.paste((200, 0, 0), (0, 0, 128, 192))
    strip = Image.new("RGB", (512, 384))  # the second screen is black
    strip.paste(drawn, (0, 0))
    data = to_dict(session([entry(0, -1, "a ! a")], {0: strip}))
    assert data["screen"] == (256, 384)
    small = decoded(data["thumbs"][0])
    assert small.size == (160, 120)  # the upper of the two DS screens
    assert small.getpixel((20, 60))[0] > 150 > small.getpixel((140, 60))[0]


def test_a_step_without_a_picture_is_still_shown(session):
    data = to_dict(session([entry(0, -1), entry(1, 0)], {1: sheet([(9, 9, 9)])}))
    assert [node["shot"] for node in data["nodes"]] == [None, 0]


def test_place_and_party_are_passed_on_when_logged(session):
    party = [{"level": 5, "hp": 3, "max": 19}]
    log = [entry(0, -1), entry(1, 0, map="3.1", x=4, y=5, battle=True, party=party)]
    first, second = to_dict(session(log))["nodes"]
    assert "map" not in first
    assert (second["map"], second["x"], second["y"]) == ("3.1", 4, 5)
    assert second["battle"] and second["party"] == party


def test_the_command_writes_the_page_and_leaves_the_session_alone(
    session, tmp_path, monkeypatch, capsys
):
    folder = session(FORKED, {n: sheet([(n, n, n)]) for n in range(6)})
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    monkeypatch.setattr(play_tree, "ROOT", tmp_path)
    out = tmp_path / "new" / "page.html"
    assert play_tree.main(["made-up", "--out", str(out)]) == 0
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    html = out.read_text(encoding="utf-8")
    data, _ = json.JSONDecoder().raw_decode(html[html.index('{"game":') :])
    assert data == json.loads(json.dumps(to_dict(folder)))
    assert "rewinds 1" in capsys.readouterr().out
    assert play_tree.main(["made-up"]) == 0
    assert (folder / "tree.html").exists()
    assert play_tree.main(["missing"]) == 2
