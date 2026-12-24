"""Made-up fights; the pictures are plain colours, not from any game."""

from __future__ import annotations

import base64
import copy
import io
import json
import random
import re
from html.parser import HTMLParser

import pytest
from PIL import Image

from rewind_tree import fight_page
from rewind_tree.coach import wilson
from rewind_tree.fight_page import analyse, write_html


def option(move, wins, fights=100, unfinished=0) -> dict:
    low, high = wilson(wins, fights)
    return {
        "move": move,
        "pp": 20,
        "wins": wins,
        "fights": fights,
        "unfinished": unfinished,
        "low": low,
        "high": high,
    }


def picture(size=(240, 160)) -> str:
    data = io.BytesIO()
    Image.new("RGB", size, (90, 90, 90)).save(data, "PNG")
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def fight(*turns, result="lost", policy="Bump every turn", pictures=(), **more) -> dict:
    """Each turn is (chosen move, {move: wins out of 100})."""
    mon = {"name": "Mossling", "level": 5, "hp": 9, "max_hp": 20}
    foe = {"name": "Cinderpup", "level": 5, "hp": 9, "max_hp": 18, "team_hp": 9}
    return {
        "game": "Made-up Red",
        "title": "Rival battle",
        "policy": policy,
        "fights": 100,
        "result": result,
        "turns": [
            {
                "turn": number,
                "me": mon,
                "foe": foe,
                "options": [option(move, wins) for move, wins in odds.items()],
                "chose": list(odds).index(chosen),
                "judgement": "",
                "events": [],
                "pictures": list(pictures),
            }
            for number, (chosen, odds) in enumerate(turns, 1)
        ],
        "end": {"me": mon, "foe": foe, "pictures": []},
        **more,
    }


def test_a_drop_after_a_sound_choice_is_luck():
    found = analyse(
        fight(
            ("Bump", {"Bump": 85, "Glare": 80}),
            ("Bump", {"Bump": 17, "Glare": 14}),
            ("Bump", {"Bump": 10, "Glare": 12}),
        )
    )
    assert (found["at"], found["kind"], found["sharp"]) == (0, "luck", True)
    assert found["headline"] == "The fight turned on turn 1, and that was luck."
    assert "85% with Bump on turn 1" in found["detail"]
    assert "17% with Bump on turn 2" in found["detail"]
    assert "about 68 points" in found["detail"]
    assert "do not show that any choice was a mistake" in found["detail"]
    assert [turn["choice"]["level"] for turn in found["turns"]] == ["none"] * 3
    assert found["turns"][2]["choice"]["text"].startswith("Too close to call")
    # 17% then 10% is a change these fights cannot vouch for.
    assert not found["turns"][1]["luck"]["clear"]
    assert "too small to be sure of" in found["turns"][1]["luck"]["text"]


def test_a_clearly_worse_move_is_the_choice_and_not_luck():
    found = analyse(
        fight(
            ("Bump", {"Bump": 75, "Nap": 20}),
            ("Nap", {"Bump": 74, "Nap": 14}),
            ("Bump", {"Bump": 15, "Nap": 5}),
        )
    )
    assert (found["at"], found["kind"]) == (1, "choice")
    assert found["headline"] == "The fight turned on turn 2, and that was the choice."
    assert "Bump had a 74% chance, but Nap was played, with 14%" in found["detail"]
    assert "gave away about 60 points" in found["detail"]
    assert "mistake" not in found["detail"]
    assert not found["turns"][1]["luck"]["clear"]
    assert found["turns"][1]["choice"]["change"] == pytest.approx(-0.6)


def test_luck_follows_the_policy_and_not_a_better_move_it_ignores():
    """The chance with Bump stays the same, so nothing lucky happened; the policy
    just never uses Leaf Cut."""
    turns = [("Bump", {"Bump": 50, "Leaf Cut": 90})] * 3
    found = analyse(fight(*turns, result="unfinished"))
    assert [turn["luck"] and turn["luck"]["change"] for turn in found["turns"]] == [
        0,
        0,
        None,
    ]
    assert found["kind"] == "choice"

    better = ("Bump", {"Bump": 90, "Leaf Cut": 95, "Nap": 5})
    luck = analyse(fight(turns[0], better))["turns"][0]["luck"]
    assert luck["clear"]
    assert luck["change"] == pytest.approx(0.4)


@pytest.mark.parametrize(
    "later, clear, words",
    [
        ({"Bump": 12, "Glare": 8}, True, "it was at best 12% with Bump"),
        ({"Bump": 48, "Glare": 8}, False, "it was at best 48% with Bump"),
        ({"Bump": 98, "Glare": 95}, True, "it was at least 95% with Glare"),
        ({"Bump": 95, "Glare": 8}, False, "on both sides"),
    ],
)
def test_with_a_mixed_policy_every_move_must_show_the_swing(later, clear, words):
    data = fight(("Bump", {"Bump": 55, "Glare": 50}), ("Bump", later))
    luck = analyse({**data, "policy": "Glare, then Bump"})["turns"][0]["luck"]
    assert luck["clear"] is clear
    assert words in luck["text"]


def test_a_gap_that_only_one_turn_supports_is_called_a_hint():
    """62 against 45 is enough for one comparison, not for the best of forty turns."""
    turns = [("Glare", {"Bump": 62, "Glare": 45})]
    turns += [("Glare", {"Bump": 45, "Glare": 45})] * 39
    found = analyse(fight(*turns, result="unfinished"))
    assert found["turns"][0]["choice"]["level"] == "hint"
    assert "as a hint only" in found["turns"][0]["choice"]["text"]
    assert found["at"] is None
    assert found["headline"] == "No turn stands out."


def test_equal_moves_and_positions_are_rarely_given_a_story():
    """All true chances are 50%. A 95% range at every turn alone would name something
    in most of these fights."""
    rng = random.Random(4)

    def wins():
        return sum(rng.random() < 0.5 for _ in range(100))

    fights = [
        fight(
            *[
                ("Bump", {move: wins() for move in ("Bump", "Glare", "Nap")})
                for _ in range(20)
            ],
            result="unfinished",
        )
        for _ in range(60)
    ]
    assert sum(analyse(data)["at"] is not None for data in fights) <= 8


@pytest.mark.parametrize(
    "result, wins, change, heading",
    [
        ("won", 97, 0.03, "won on turn 1"),
        ("lost", 97, -0.97, "lost on turn 1"),
        ("draw", 40, -0.40, "a draw on turn 1"),
        ("unfinished", 40, None, "not finished by turn 1"),
    ],
)
def test_the_last_turn_is_compared_with_the_result(result, wins, change, heading):
    found = analyse(fight(("Bump", {"Bump": wins}), result=result))
    luck = found["turns"][0]["luck"]
    assert (luck and luck["change"]) == (change and pytest.approx(change))
    assert found["heading"] == f"Rival battle: {heading}"
    assert "never another move" in found["detail"]


def test_a_small_swing_is_not_called_the_turning_point():
    found = analyse(fight(("Bump", {"Bump": 97, "Nap": 90}), result="won"))
    assert not found["sharp"]
    assert "turned" not in found["headline"]


def test_a_given_judgement_is_kept():
    data = fight(("Bump", {"Bump": 50, "Glare": 40}))
    data["turns"][0]["judgement"] = "Made-up verdict."
    assert analyse(data)["turns"][0]["choice"]["text"] == "Made-up verdict."


def test_no_wins_and_near_certain_chances():
    turns = analyse(fight(("Bump", {"Bump": 0, "Glare": 0})))["turns"]
    assert turns[0]["choice"]["text"].startswith("No move won any")
    assert not turns[0]["luck"]["clear"]
    data = fight(("Bump", {"Bump": 0}))
    data["turns"][0]["options"] = [option("Bump", 1999, 2000), option("Nap", 1, 2000)]
    shown = analyse(data)["turns"][0]["options"]
    assert [entry["chance"] for entry in shown] == ["over 99%", "under 1%"]


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.scripts = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        if self.lasttag == "script":
            self.scripts.append(data)


def saved(data, tmp_path):
    path = write_html(data, tmp_path / "fight.html")
    assert path == tmp_path / "fight.html"
    page = Page(path.read_text(encoding="utf-8"))
    return page, json.loads(page.scripts[0])


def test_the_page_holds_the_data_and_nothing_from_elsewhere(tmp_path):
    nasty = "</script><!--<script>é\u2028"
    data = fight(("Bump", {"Bump": 50, nasty: 40}), title=nasty, pictures=[picture()])
    before = copy.deepcopy(data)
    page, written = saved(data, tmp_path)
    assert data == before
    assert {key: written[key] for key in data} == data
    assert written["found"] == json.loads(json.dumps(analyse(data)))
    assert written["screen"] == [240, 160]
    assert [tag for tag, _ in page.tags].count("script") == 2
    assert not [a for _, a in page.tags if {"src", "href"} & set(a)]
    policy = next(a["content"] for _, a in page.tags if "http-equiv" in a)
    assert policy.startswith("default-src 'none'; img-src data:;")
    code = fight_page.TEMPLATE.read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|insertAdjacent|document\.write|@import", code)


def test_the_size_of_a_picture_comes_from_the_first_one(tmp_path):
    data = fight(("Bump", {"Bump": 50}))
    assert saved(data, tmp_path)[1]["screen"] is None
    data["end"]["pictures"] = [picture((256, 384))]
    assert saved(data, tmp_path)[1]["screen"] == [256, 384]


@pytest.mark.parametrize(
    "address", ["https://example.com/a.png", "data:image/png;base64,AAAA"]
)
def test_pictures_that_would_be_fetched_or_are_broken_are_refused(address, tmp_path):
    data = fight(("Bump", {"Bump": 5}), pictures=[address])
    with pytest.raises(ValueError, match="picture"):
        write_html(data, tmp_path / "a")
    assert not (tmp_path / "a").exists()


def test_every_picture_is_checked_not_only_the_first(tmp_path):
    data = fight(("Bump", {"Bump": 5}), pictures=[picture()])
    data["end"]["pictures"] = ["https://example.com/a.png"]
    with pytest.raises(ValueError, match="must be data:image/"):
        write_html(data, tmp_path / "a")


def test_impossible_fights_are_refused():
    with pytest.raises(ValueError, match="at least one turn"):
        analyse(fight())
    data = fight(("Bump", {"Bump": 5}))
    data["turns"][0]["chose"] = 1
    with pytest.raises(ValueError, match="turn 1: the chosen move"):
        analyse(data)


def test_luck_follows_the_move_a_solved_plan_would_make():
    """Its move changes with the position, so each turn says which one it is."""
    turns = ("Bump", {"Bump": 50, "Glare": 10}), ("Bump", {"Bump": 5, "Glare": 90})
    data = fight(*turns, policy="The solver's move each turn")
    data["turns"][1]["follows"] = 1
    luck = analyse(data)["turns"][0]["luck"]
    assert luck["change"] == pytest.approx(0.4)


def test_a_choice_without_pp_is_shown_without_it(tmp_path):
    """A switch has no PP; the page must not write "null PP"."""
    data = fight(("Bump", {"Bump": 50, "Switch to Gullet": 90}))
    data["turns"][0]["options"][1]["pp"] = None
    data["turns"][0]["me"] = {**data["turns"][0]["me"], "team_hp": 21}
    _, written = saved(data, tmp_path)
    assert written["turns"][0]["options"][1]["pp"] is None
    assert (
        "Switch to Gullet did better" in written["found"]["turns"][0]["choice"]["text"]
    )
    code = fight_page.TEMPLATE.read_text(encoding="utf-8")
    assert 'option.pp === null ? "" :' in code


@pytest.mark.parametrize("result", ["ran", "caught", "foe ran", "ended (6)"])
def test_a_fight_can_end_without_a_winner(tmp_path, result):
    """The page is written after minutes of simulated fights, so it must not fail."""
    data = fight(("Bump", {"Bump": 50, "Glare": 40}), result=result)
    found = analyse(data)
    assert found["heading"] == "Rival battle: over on turn 1 without a winner"
    assert (
        "then the fight was over without a winner" in found["turns"][0]["luck"]["text"]
    )
    page = write_html(data, tmp_path / "a.html").read_text(encoding="utf-8")
    assert '?? "No winner"' in page
