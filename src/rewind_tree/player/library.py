"""The games in a folder: their titles, icons, problems, and what is known of them."""

from __future__ import annotations

import hashlib
import io
import re
import threading
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .. import BadInput
from ..play import find_core
from .patches import KINDS, BadPatch, another_version, look_at
from .saves import read_json, write_json

SYSTEMS = {".gb": "GB", ".gbc": "GB", ".gba": "GBA", ".nds": "DS"}
# Only DS games carry a title that is worth showing. The others go by their file name,
# or by what NAMES_FILE in the folder of the games says: {"code in the header": "title"}
NAMES_FILE = "names.json"
TITLES = {"LIBBET": "Libbet and the Magic Floor"}
DS_HEADER, DS_BANNER = 0x200, 0x840
ENGLISH = 1


PATCHES = "patches"  # the folder in `roms/` for them
ARCHIVES = (".zip", ".7z", ".rar")  # patches often come in one of these
NAMES = ".for."
WHOSE = (
    "Which game is this patch for? Rename it to NAME.for.ORIGINAL{suffix}, where "
    "ORIGINAL is the file name of your game without its ending. Or put it in a folder "
    "with that name inside patches."
)


@dataclass(frozen=True)
class Game:
    id: str
    title: str
    system: str
    path: Path  # what the emulator opens; a patched game is made when it is started
    problem: str | None
    mark: str = ""  # changes with the content of the game
    size: int = 0
    crc: int = 0
    patch: Path | None = None
    base: Game | None = None

    @property
    def original(self) -> Game:
        return self.base or self


class Library:
    """The games of a folder, and a folder of its own for each of them."""

    def __init__(self, roms: Path, data: Path) -> None:
        self.roms, self.data = Path(roms).resolve(), Path(data).resolve()
        self._lock = threading.Lock()

    def games(self) -> list[Game]:
        """All games, by title. The same file twice counts as one game."""
        with self._lock:
            known = read_json(self.data / "library.json")
            names = TITLES | read_json(self.roms / NAMES_FILE)
            files, games = {}, {}
            paths = [path for path in sorted(self.roms.rglob("*")) if path.is_file()]
            for path in paths:
                if path.suffix.lower() in SYSTEMS:
                    entry = self._entry(path, known, files)
                    name = names.get(entry.get("code"))
                    if isinstance(name, str) and name.strip():
                        entry["title"] = name.strip()
                    game = self._game(path, entry)
                    games.setdefault(game.id, game)
            originals = list(games.values())
            patches = [
                path
                for path in paths
                if path.suffix.lower() in (*KINDS, *ARCHIVES)
                and path.relative_to(self.roms).parts[0].lower() == PATCHES
            ]
            # Archives come last: one that lies beside its unpacked patch is not shown.
            patches.sort(key=lambda path: path.suffix.lower() in ARCHIVES)
            for path in patches:
                entry = self._entry(path, known, files)
                game = self._patched(path, entry, originals)
                games.setdefault(game.id, game)
            if files != known:
                write_json(self.data / "library.json", files)
        return sorted(games.values(), key=lambda game: game.title.casefold())

    def find(self, name: str) -> Game | None:
        return next((game for game in self.games() if game.id == name), None)

    def gone(self, name: str) -> str:
        """What to say when there is no game of this name (any more)."""
        folder = self.data / name
        if not folder.is_dir():
            return "There is no such game."
        title = read_json(folder / "info.json").get("title") or name
        return (
            f"The file of {title} is not in {self.roms} any more. Its saves are kept: "
            "put the file back and the game goes on."
        )

    def _entry(self, path: Path, known: dict, files: dict) -> dict:
        """What is known of a file. It is only read again after it has changed."""
        name = path.relative_to(self.roms).as_posix()
        read = _game_entry if path.suffix.lower() in SYSTEMS else _patch_entry
        try:
            about = path.stat()
            stamp = [VERSION, about.st_size, about.st_mtime_ns]
            entry = known.get(name)
            if not isinstance(entry, dict) or entry.get("stamp") != stamp:
                entry = {"stamp": stamp, **read(path)}
            files[name] = entry
        except OSError as error:
            entry = {"title": clean_name(path.stem), "problem": str(error)}
        return {"hash": "", "size": 0, "crc": 0, **entry}

    def _game(self, path: Path, entry: dict) -> Game:
        problem = entry["problem"]
        if problem is None:
            try:
                find_core(path)
            except BadInput as error:
                problem = str(error)
        return Game(
            self._id(entry["title"], entry["hash"]),
            entry["title"],
            SYSTEMS[path.suffix.lower()],
            path,
            problem,
            entry["hash"],
            entry["size"],
            entry["crc"],
        )

    def _patched(self, path: Path, entry: dict, originals: list[Game]) -> Game:
        """A patch as a game of its own. Its saves go by the name of the patch, so
        that a newer version of it can go on with them."""
        name = path.relative_to(self.roms / path.relative_to(self.roms).parts[0])
        key = name.with_suffix("").as_posix().casefold()
        ident = self._id(entry["title"], hashlib.sha1(key.encode()).hexdigest()[:8])
        problem, base = entry["problem"], None
        if problem is None:
            base, problem = _original_of(path, entry, originals)
        if base is None:
            system = _guess_system(entry["size"])
            return Game(ident, entry["title"], system, path, problem, patch=path)
        made = self.data / ident / f"game{base.path.suffix.lower()}"
        mark = f"{entry['hash']}-{base.mark}"
        problem = problem or base.problem
        return Game(
            ident, entry["title"], base.system, made, problem, mark, 0, 0, path, base
        )

    def _id(self, title: str, mark: str) -> str:
        """Saves are found by the content of the game, so it may be renamed. A folder
        that is there already keeps its name if a later version gives other titles."""
        if mark:
            for folder in sorted(self.data.glob(f"*-{mark}")):
                if folder.is_dir():
                    return folder.name
        return "-".join(filter(None, (slug(title), mark)))

    def folder(self, game: Game) -> Path:
        return self.data / game.id

    def describe(self) -> dict:
        """The answer to `/api/games`."""
        games = []
        for game in self.games():
            folder = self.folder(game)
            info = read_json(folder / "info.json")
            address = f"/api/games/{game.id}"
            games.append(
                {
                    "id": game.id,
                    "title": game.title,
                    "system": game.system,
                    "file": (game.patch or game.path).relative_to(self.roms).as_posix(),
                    "patch": game.patch.name if game.patch else None,
                    "base": game.base.title if game.base else None,
                    "playable": game.problem is None,
                    "problem": game.problem,
                    "last_played": info.get("last_played"),
                    "seconds_played": int(info.get("seconds_played", 0)),
                    "cover": f"{address}/cover.png"
                    if (folder / "cover.png").is_file()
                    else None,
                    "icon": f"{address}/icon.png" if game.system == "DS" else None,
                }
            )
        return {"games": games, "folder": str(self.roms)}


VERSION = 4  # of what is noted about a file


def _checksums(path: Path) -> dict:
    digest, crc, size = hashlib.sha1(), 0, 0
    with path.open("rb") as file:
        while part := file.read(1 << 20):
            digest.update(part)
            crc, size = zlib.crc32(part, crc), size + len(part)
    return {"hash": digest.hexdigest()[:8], "size": size, "crc": crc}


def _game_entry(path: Path) -> dict:
    title, code, problem = read_header(path)
    title = title or clean_name(path.stem)
    return {**_checksums(path), "title": title, "code": code, "problem": problem}


def _patch_entry(path: Path) -> dict:
    """Here size and CRC32 are those of the original, or None."""
    name = path.stem
    at = name.lower().rfind(NAMES)
    entry = {"title": clean_name(name if at < 1 else name[:at])}
    try:
        if path.suffix.lower() in ARCHIVES:
            raise BadPatch("Take the patch out of this archive first.")
        about, problem = look_at(path), None
    except BadPatch as error:
        about, problem = {"size": None, "crc": None}, str(error)
    mark = _checksums(path)["hash"]
    entry |= {"hash": mark, "size": about["size"], "crc": about["crc"]}
    return {**entry, "problem": problem}


def _original_of(
    path: Path, entry: dict, originals: list[Game]
) -> tuple[Game | None, str | None]:
    """The game that a patch is for, or why there is none."""
    at = path.stem.lower().rfind(NAMES)
    wanted = path.stem[at + len(NAMES) :] if at > 0 else None
    if wanted is None and path.parent.name.lower() != PATCHES:
        wanted = path.parent.name
    named = None
    if wanted is not None:
        fits = (game for game in originals if _same_name(game.path, wanted))
        named = next(fits, None)
    size, crc = entry["size"], entry["crc"]
    if crc is not None:  # the patch knows its original better than any name
        for game in originals:
            if (game.size, game.crc) == (size, crc):
                return game, None
        if named is None:
            alike = [game for game in originals if game.size == size]
            named = alike[0] if len(alike) == 1 else None
        yours = (named.size, named.crc) if named else None
        return None, another_version(size, crc, yours)
    if named:
        return named, None
    if wanted is None:
        return None, WHOSE.format(suffix=path.suffix)
    return None, f"This patch is for {wanted}, which is not among your games."


def _same_name(path: Path, name: str) -> bool:
    return name.casefold().strip() in (path.stem.casefold(), path.name.casefold())


def _guess_system(size: int | None) -> str:
    """For a patch without its original, by the size that this should have."""
    if size and size > 32 << 20:
        return "DS"
    return "GB" if size and size <= 2 << 20 else "GBA"


def slug(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:40].strip("-")


def clean_name(stem: str) -> str:
    """A title out of a file name: `4781 - Some Game (U)(Group)` is Some Game."""
    name = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", stem)
    name = re.sub(r"^\s*\d{3,5}\s*-\s*", "", name)
    name = " ".join(name.replace("_", " ").split())
    return (name.title() if name.islower() else name) or stem


def read_header(path: Path) -> tuple[str | None, str, str | None]:
    """What the game itself says: its title if there is a good one, and its code (for
    a Game Boy its short name). And why it cannot be played, if so."""
    size = path.stat().st_size
    with path.open("rb") as file:
        head = file.read(0x200)
        system = SYSTEMS[path.suffix.lower()]
        if system == "DS":
            return _ds_title(file, head), _text(head[12:16]), _ds_problem(head, size)
    code = _text(head[0xAC:0xB0] if system == "GBA" else head[0x134:0x143])
    if system == "GBA":
        if len(head) < 0xC0 or head[0xB2] != 0x96:
            return (
                None,
                code,
                "This file is damaged, or it is no Game Boy Advance game.",
            )
        return None, code, None
    if len(head) < 0x150 or _gb_checksum(head) != head[0x14D]:
        return None, code, "This file is damaged, or it is no Game Boy game."
    if head[0x148] <= 8 and size < 0x8000 << head[0x148]:
        return None, code, "This file is damaged: its end is missing."
    return None, code, None


def _text(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("ascii", "replace").strip()


def _gb_checksum(head: bytes) -> int:
    return -sum(value + 1 for value in head[0x134:0x14D]) & 0xFF


def _crc16(data: bytes) -> int:
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
    return value


def _ds_problem(head: bytes, size: int) -> str | None:
    if len(head) < DS_HEADER or _crc16(head[:0x15E]) != _word(head, 0x15E, 2):
        return "This file is damaged, or it is no Nintendo DS game."
    if size < _word(head, 0x80):
        return "This file is damaged: its end is missing."
    return None


def _word(data: bytes, at: int, size: int = 4) -> int:
    return int.from_bytes(data[at : at + size], "little")


def _banner(file: io.BufferedReader, head: bytes) -> bytes:
    at = _word(head, 0x68)
    file.seek(at)
    banner = file.read(DS_BANNER) if at else b""
    return banner if len(banner) == DS_BANNER else b""


def _ds_title(file: io.BufferedReader, head: bytes) -> str | None:
    """Title, subtitle and maker, on up to three lines."""
    banner = _banner(file, head)
    text = banner[0x240 + 0x100 * ENGLISH :][:0x100].decode("utf-16-le", "replace")
    lines = [line.strip() for line in text.split("\0")[0].splitlines()]
    return " ".join(filter(None, lines[:-1] if len(lines) > 1 else lines)) or None


def ds_icon(path: Path) -> bytes | None:
    """The 32 by 32 icon of a DS game as a PNG, with a clear background."""
    with path.open("rb") as file:
        banner = _banner(file, file.read(DS_HEADER))
    if not banner:
        return None
    pairs = np.frombuffer(banner, np.uint8, 512, 0x20)
    dots = np.stack((pairs & 15, pairs >> 4), axis=-1).reshape(4, 4, 8, 8)
    dots = dots.transpose(0, 2, 1, 3).reshape(32, 32)  # tiles of 8 by 8
    colours = np.frombuffer(banner, "<u2", 16, 0x220)
    parts = [(colours >> shift & 31) * 255 // 31 for shift in (0, 5, 10)]
    solid = np.where(np.arange(16) > 0, 255, 0)
    palette = np.stack((*parts, solid), axis=-1).astype(np.uint8)
    picture = io.BytesIO()
    Image.fromarray(palette[dots]).save(picture, "PNG")
    return picture.getvalue()
