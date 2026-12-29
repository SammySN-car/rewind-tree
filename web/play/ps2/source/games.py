"""Pack games for the page: `python games.py <disc or program>…` puts each of them, with
gzip, where `games.json` wants it, and writes its size and checksum there. The file goes
by the name that it has there, such as quake.iso or pong.elf."""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1]
LIST = PAGE / "games.json"


def main(files: list[str]) -> None:
    known = json.loads(LIST.read_text("utf-8"))
    for path in map(Path, files):
        (game,) = [g for g in known["games"] if g["file"] == f"{path.name}.gz"]
        data = path.read_bytes()
        packed = gzip.compress(data, 9, mtime=0)
        (PAGE / "games" / game["id"] / game["file"]).write_bytes(packed)
        game["bytes"], game["size"] = len(packed), len(data)
        game["sha256"] = hashlib.sha256(data).hexdigest()
        print(path.name, len(data), "bytes, packed", len(packed))
    text = json.dumps(known, indent=1, ensure_ascii=False) + "\n"
    LIST.write_text(text, "utf-8", newline="\n")


if __name__ == "__main__":
    main(sys.argv[1:])
