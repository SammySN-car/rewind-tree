"""Write one reviewed fight as an offline page that replays it with a win-chance bar.

What the page says is worked out here, so it can be tested without a browser. The
chances assume a fixed policy after each move, and a change in them has two sources:

- The choice: at one turn, the best move's chance minus the chosen move's.
- Luck: the chosen move's chance, against the chance a turn later of going on with the
  same policy. If the choice were all that mattered these two would be equal, because
  the first is the average of the second over everything that could have happened.
  Comparing with the next turn's best move instead would count a weak policy as good
  luck, so that is only done when the policy is not one repeated move.

Both also hold sampling error. They are only named when the difference stays clear of
zero in a 95% range widened for every comparison made in the fight.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import math
from pathlib import Path
from statistics import NormalDist

from PIL import Image

from .coach import Odds, difference, wilson

TEMPLATE = Path(__file__).with_name("fight_page.html")
PLACEHOLDER = "__FIGHT_DATA__"
SHARP = 0.25  # a smaller swing is reported, but not as the point where a fight turned
ENDINGS = {
    "won": "won on turn {}",
    "lost": "lost on turn {}",
    "draw": "a draw on turn {}",
    "unfinished": "not finished by turn {}",
}
OTHER_END = "over on turn {} without a winner"  # somebody ran, or a wild one was caught


def write_html(data: dict, path: Path) -> Path:
    """`data` is one fight: its turns, the odds of every move and the pictures."""
    page = TEMPLATE.read_text(encoding="utf-8")
    if page.count(PLACEHOLDER) != 1:
        raise ValueError(f"{TEMPLATE.name} must contain {PLACEHOLDER} exactly once")
    full = {**data, "screen": _screen(data), "found": analyse(data)}
    # With no "<" left, nothing in the data can close or comment out the script tag.
    payload = json.dumps(full, separators=(",", ":"), allow_nan=False)
    path = Path(path)
    path.write_text(
        page.replace(PLACEHOLDER, payload.replace("<", "\\u003c")),
        encoding="utf-8",
        newline="\n",
    )
    return path


def analyse(data: dict) -> dict:
    """Everything the page says about the fight, in words and numbers."""
    turns = data["turns"]
    if not turns:
        raise ValueError("a fight needs at least one turn")
    for turn in turns:
        if not 0 <= turn["chose"] < len(turn["options"]):
            raise ValueError(f"turn {turn['turn']}: the chosen move is not an option")
    after = [_after(data, index) for index in range(len(turns))]
    comparisons = sum(math.comb(len(turn["options"]), 2) for turn in turns)
    comparisons = max(1, comparisons + sum(len(options) for options in after))
    choices = [_choice(turn, comparisons) for turn in turns]
    lucks = [
        _luck(data, index, after[index], comparisons) for index in range(len(turns))
    ]
    return {
        "heading": f"{data['title']}: "
        + ENDINGS.get(data["result"], OTHER_END).format(turns[-1]["turn"]),
        **_turning(data, choices, lucks),
        "turns": [
            {
                "options": [_shown(option) for option in turn["options"]],
                "choice": choice,
                "luck": luck,
            }
            for turn, choice, luck in zip(turns, choices, lucks, strict=True)
        ],
        "method": _method(data, comparisons),
    }


def _screen(data: dict) -> list[int] | None:
    """The size of one picture. Also refuses pictures that are not in the data itself,
    because the page must never fetch anything."""
    size = None
    for part in [*data["turns"], data["end"]]:
        for picture in part["pictures"]:
            if not picture.startswith("data:image/"):
                raise ValueError("pictures must be data:image/ addresses")
            if size is None:
                try:
                    raw = base64.b64decode(picture.partition(",")[2], validate=True)
                    size = list(Image.open(io.BytesIO(raw)).size)
                except (binascii.Error, OSError) as error:
                    raise ValueError(f"unreadable picture: {error}") from None
    return size


def _odds(option: dict) -> Odds:
    return Odds((), option["fights"], option["wins"], 0.0)


def _rate(option: dict) -> float:
    return _odds(option).rate


def _percent(rate: float) -> str:
    if 0 < rate < 0.005:
        return "under 1%"
    if 0.995 < rate < 1:
        return "over 99%"
    return f"{rate:.0%}"


def _shown(option: dict) -> dict:
    if not option["fights"]:
        return {"rate": None, "chance": "no fights", "range": "unknown"}
    return {
        "rate": _rate(option),
        "chance": _percent(_rate(option)),
        "range": f"{option['low']:.0%} to {option['high']:.0%}",
    }


def _points(change: float, low: float, high: float) -> str:
    ends = sorted(abs(end) * 100 for end in (low, high))
    size = round(abs(change) * 100)
    return f"about {size} point{'s' * (size != 1)} ({ends[0]:.0f} to {ends[1]:.0f})"


def _after(data: dict, index: int) -> list[dict | None]:
    """What the chosen move's chance is compared with: the policy's move a turn later,
    or every move then if that move is not known. [None] is the result."""
    turns = data["turns"]
    if index == len(turns) - 1:
        return [] if data["result"] == "unfinished" else [None]
    options = turns[index + 1]["options"]
    follows = turns[index + 1].get("follows")
    if follows is not None:
        return [options[follows]]
    policy = data["policy"].casefold().strip()
    named = [o for o in options if policy == f"{o['move']} every turn".casefold()]
    return named or options


def _choice(turn: dict, comparisons: int) -> dict:
    """How the chosen move compares with the best one at the same turn."""
    options, mine = turn["options"], turn["options"][turn["chose"]]
    best = max(options, key=_rate)
    cost = _rate(best) - _rate(mine)
    low, high = difference(_odds(best), _odds(mine), comparisons)
    alone, _ = difference(_odds(best), _odds(mine), math.comb(len(options), 2) or 1)
    level = "clear" if low > 0 else "hint" if alone > 0 else "none"
    if len(options) == 1:
        text = "There was no other move to choose."
    elif not any(option["wins"] for option in options):
        text = "No move won any of the simulated fights from here."
    elif not cost:
        text = "No other move did better."
    elif level == "none":
        text = (
            f"Too close to call: {best['move']} came first, but these fights cannot "
            "tell the two apart."
        )
    else:
        text = f"{best['move']} did better, by about {cost * 100:.0f} points."
    text = turn["judgement"].strip() or text
    if level == "hint":
        text += (
            " Take that as a hint only: with this many turns and moves compared, one "
            "gap of this size can appear by accident."
        )
    return {
        "level": level,
        "best": options.index(best),
        "change": -cost,
        "low": -high,
        "high": -low,
        "text": text,
    }


def _luck(
    data: dict, index: int, after: list[dict | None], comparisons: int
) -> dict | None:
    """How far the chance moved once the move was made. None: it cannot be known."""
    if not after:
        return None
    turn = data["turns"][index]
    mine = turn["options"][turn["chose"]]
    start = f"{_percent(_rate(mine))} with {mine['move']} on turn {turn['turn']}"
    if after == [None]:
        end = float(data["result"] == "won")
        z = NormalDist().inv_cdf(1 - 0.025 / comparisons)
        ends = wilson(mine["wins"], mine["fights"], z)
        change, low, high = end - _rate(mine), end - ends[1], end - ends[0]
        finish = {
            "won": "the fight was won",
            "lost": "the fight was lost",
            "draw": "the fight was a draw, which is not a win",
        }.get(data["result"], "the fight was over without a winner")
    else:
        # Not knowing which of several moves the policy meant, only a change that
        # holds for all of them counts: down to the best one or up to the worst.
        ranked = sorted(after, key=_rate)
        fell = _rate(ranked[-1]) < _rate(mine)
        if not fell and _rate(ranked[0]) < _rate(mine):
            return {
                "clear": False,
                "change": 0.0,
                "text": "The next turn’s moves lie on both sides of this chance, so "
                "no swing of luck can be shown.",
            }
        near = ranked[-1] if fell else ranked[0]
        change = _rate(near) - _rate(mine)
        gaps = [difference(_odds(o), _odds(mine), comparisons) for o in after]
        pick = max if fell else min
        low, high = (pick(gap[side] for gap in gaps) for side in (0, 1))
        rank = "" if len(after) == 1 else "at best " if fell else "at least "
        finish = (
            f"it was {rank}{_percent(_rate(near))} with {near['move']} "
            f"on turn {data['turns'][index + 1]['turn']}"
        )
    clear = low > 0 or high < 0
    story = f"The chance was {start}; then {finish}"
    if clear:
        verb = "added" if change > 0 else "cost"
        text = f"{story}. Luck {verb} {_points(change, low, high)}."
    elif change:
        text = f"{story}. That change is too small to be sure of."
    else:
        text = f"{story}."
    return {
        "clear": clear,
        "change": change,
        "low": low,
        "high": high,
        "text": text,
    }


def _turning(data: dict, choices: list[dict], lucks: list[dict | None]) -> dict:
    """The biggest swing that the simulated fights can vouch for."""
    turns = data["turns"]
    swings = {
        "choice": [i for i, c in enumerate(choices) if c["level"] == "clear"],
        "luck": [i for i, swing in enumerate(lucks) if swing and swing["clear"]],
    }
    source = {"choice": choices, "luck": lucks}
    biggest = {
        kind: max(where, key=lambda i, kind=kind: abs(source[kind][i]["change"]))
        for kind, where in swings.items()
        if where
    }
    if all(len(turn["options"]) == 1 for turn in turns):
        no_mistake = "There was never another move to choose."
    else:
        no_mistake = (
            "The simulated fights do not show that any choice was a mistake."
            if "choice" not in biggest
            else ""
        )
    if not biggest:
        return {
            "at": None,
            "kind": None,
            "sharp": False,
            "headline": "No turn stands out.",
            "detail": "Every change in the chance of winning is too small for this "
            f"many simulated fights to be sure of. {no_mistake}",
        }
    kind = max(biggest, key=lambda k: abs(source[k][biggest[k]]["change"]))
    at = biggest[kind]
    number, swing = turns[at]["turn"], source[kind][at]
    sharp = abs(swing["change"]) >= SHARP
    cause = "the choice" if kind == "choice" else "luck"
    parts = [_given_away(turns[at], swing) if kind == "choice" else swing["text"]]
    if kind == "luck" and "choice" in biggest:
        worst = biggest["choice"]
        parts.append(
            f"The costliest choice was on turn {turns[worst]['turn']}. "
            + _given_away(turns[worst], choices[worst])
        )
    elif kind == "choice" and "luck" in biggest:
        other = biggest["luck"]
        parts.append(
            f"The biggest swing of luck was on turn {turns[other]['turn']}. "
            + lucks[other]["text"]
        )
    return {
        "at": at,
        "kind": kind,
        "sharp": sharp,
        "headline": f"The fight turned on turn {number}, and that was {cause}."
        if sharp
        else f"No sharp turn. The biggest change was {cause}, on turn {number}.",
        "detail": " ".join([*parts, no_mistake]).strip(),
    }


def _given_away(turn: dict, choice: dict) -> str:
    best, mine = (turn["options"][i] for i in (choice["best"], turn["chose"]))
    return (
        f"{best['move']} had a {_percent(_rate(best))} chance, but {mine['move']} was "
        f"played, with {_percent(_rate(mine))}. That gave away "
        f"{_points(choice['change'], choice['low'], choice['high'])}."
    )


def _method(data: dict, comparisons: int) -> list[str]:
    repeated = data["policy"].casefold().strip().endswith(" every turn") or all(
        "follows" in turn for turn in data["turns"]
    )
    return [
        f"At each turn, every move was played in {data['fights']:,} simulated fights "
        "from exactly that position, each with new luck. The chance is the share that "
        "were won. Draws and unfinished fights count as not won.",
        "The choice is judged within one turn: the best move’s chance against that of "
        "the move that was played.",
        "Luck is judged from one turn to the next: the chance with the move that was "
        "played, against the chance a turn later"
        + (
            " when going on with the same plan."
            if repeated
            else ". The plan is not one repeated move, so only a change that holds for "
            "every move then counts, and starting the plan afresh each turn can be a "
            "small part of it."
        )
        + " It covers everything the move did not decide, such as damage, misses and "
        "what the foe did.",
        "Both also contain error, because the number of fights is limited. A swing is "
        "only named as luck or as the choice if its 95% range stays clear of zero "
        f"after allowing for all {comparisons} comparisons in this fight. The ranges "
        "in brackets after points are these wider ones.",
    ]
