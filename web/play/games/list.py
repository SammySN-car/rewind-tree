"""Writes `README.md`, the list of the free games, from `games.json`.

Run it after a change of the games: `python web/play/games/list.py`."""

from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = {
    "story": "Stories and adventures",
    "action": "Action",
    "puzzle": "Puzzles and planning",
    "racing": "Racing",
    "sport": "Sport",
    "board": "Board and card games",
    "music": "Music",
    "more": "More games",
}
PLAYERS = {
    "coop": "two people together",
    "versus": "two people against each other",
    "both": "two people, together or against each other",
}


def consoles() -> dict[str, str]:
    """The names, from the list that the page uses."""
    text = (HERE.parent / "engine" / "systems.js").read_text("utf-8")
    return dict(re.findall(r'^  (\w+): \{.*?\bname: "([^"]+)"', text, re.M | re.S))


def written() -> str:
    games = json.loads((HERE / "games.json").read_text("utf-8"))["games"]
    names = consoles()
    lines = [
        "# The free games",
        "",
        f"These {len(games)} games come with the page. They belong to their authors, who",
        "allow everybody to share them, and each folder has a `LICENCE.txt` with the",
        "terms and the source. Some may not be used commercially. This list is made by",
        "`list.py`.",
    ]
    for kind, title in KINDS.items():
        some = [game for game in games if game.get("kind", "more") == kind]
        if not some:
            continue
        lines += ["", f"## {title}", "", "| Game | Console | Author | Licence |"]
        lines.append("|---|---|---|---|")
        for game in sorted(some, key=lambda game: game["title"].casefold()):
            credit, notes = game["credit"], []
            if game.get("short"):
                notes.append(game["short"])
            if game.get("players", 1) > 1:
                notes.append(PLAYERS[game["together"]])
            if "partner" in game:
                notes.append("an AI has learned it")
            cell = f"[{game['title']}]({credit['source_url']})"
            if notes:
                cell += f" ({', '.join(notes)})"
            licence = f"[{credit['licence']}]({credit['licence_url']})"
            cells = [cell, names[game["system"]], credit["author"], licence]
            lines.append(f"| {' | '.join(one.replace('|', '/') for one in cells)} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    (HERE / "README.md").write_text(written(), "utf-8", newline="\n")
