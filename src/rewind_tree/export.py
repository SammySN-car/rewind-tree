"""Turn a search result into the JSON the tree viewer reads."""

from __future__ import annotations

import base64

from .env import ACTION_NAMES, FLOOR_NAMES
from .search import RULE_HELP, Result


def to_dict(result: Result) -> dict:
    """Nodes are listed in the order they happened, so a parent always precedes
    its children. `pictures` holds unique PNGs; each node's `shot` indexes it."""
    unique: dict[bytes, int] = {}
    shots = [unique.setdefault(png, len(unique)) for png in result.pictures]
    winning = set(result.path(len(result.nodes) - 1)) | {0} if result.won else set()
    return {
        "game": "Libbet and the Magic Floor",
        "rule": result.rule,
        "rule_help": RULE_HELP[result.rule],
        "floor": FLOOR_NAMES[result.floor],
        "seed": result.seed,
        "won": result.won,
        "frames": result.frames,
        "moves": result.moves,
        "falls": result.falls,
        "rewinds": result.rewinds,
        "best_score": result.best_score,
        "max_score": result.max_score,
        "nodes": [
            {
                "parent": node.parent,
                "move": ACTION_NAMES[node.inputs[-1]] if node.inputs else "start",
                "blocked": max(0, len(node.inputs) - 1),
                "x": node.x,
                "y": node.y,
                "score": node.score,
                "kind": node.kind,
                "depth": node.depth,
                "route_frames": node.route_frames,
                "spent": node.spent,
                "winning": index in winning,
                "shot": shots[index] if shots else None,
            }
            for index, node in enumerate(result.nodes)
        ],
        "pictures": [
            "data:image/png;base64," + base64.b64encode(png).decode() for png in unique
        ],
    }
