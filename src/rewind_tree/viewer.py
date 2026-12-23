"""Write a search result or a play session as one offline page: the clickable tree."""

from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = Path(__file__).with_name("viewer.html")
PLACEHOLDER = "__REWIND_TREE_DATA__"


def write_html(data: dict, path: Path) -> None:
    """`data` is what `to_dict` returns in export.py or play_tree.py."""
    page = TEMPLATE.read_text(encoding="utf-8")
    if page.count(PLACEHOLDER) != 1:
        raise ValueError(f"{TEMPLATE.name} must contain {PLACEHOLDER} exactly once")
    # With no "<" left, nothing in the data can close or comment out the script tag.
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    path = Path(path)
    path.write_text(page.replace(PLACEHOLDER, payload), encoding="utf-8", newline="\n")
