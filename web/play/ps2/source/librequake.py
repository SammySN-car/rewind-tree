"""librequake.py <q1ps2_release_1.2.0.zip> <lite.zip> <disc.iso>: makes a disc

The first file is the program (GPL-2.0), from
https://github.com/glampert/quake-ps2/releases/tag/v1.2.0
The second is the game (BSD-3-Clause, its game logic GPL-2.0), from
https://github.com/lavenderdotpet/LibreQuake/releases/tag/v0.09-beta

The program has two pictures inside that come from the original Quake and are not free:
the plaque beside the menus and the word "About". Both are replaced here with
LibreQuake's own lettering.
"""

import hashlib
import io
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

import disc

PROGRAM = "38d94c58c21b07efa47b53886de4a58b4901a8bc302bb6dc125335abde256558"
GAME = "428e736b2f01d953e09a08c60bee975bdc4a0ac2219e97fa095c8af41754da83"
# Where the pictures are in quake_disc.elf, their size, and what is there before
PLAQUE = (0xFC580, 32, 144)
ABOUT = (0xFD790, 112, 20)
CLEAR = 255
# For another engine, another game mode, or developers
LEFT_OUT = {"qwprogs.dat", "maps/dev.bsp", "default_fte.cfg", "default_darkplaces.cfg"}


def checked(path, sha256):
    data = Path(path).read_bytes()
    found = hashlib.sha256(data).hexdigest()
    if found != sha256:
        raise SystemExit(f"{path} is another file: {found}")
    return zipfile.ZipFile(io.BytesIO(data))


def read_pak(data):
    start, size = struct.unpack_from("<II", data, 4)
    files = {}
    for at in range(start, start + size, 64):
        place, length = struct.unpack_from("<II", data, at + 56)
        files[data[at : at + 56].split(b"\0")[0].decode()] = data[
            place : place + length
        ]
    return files


def picture(data):
    width, height = struct.unpack_from("<II", data)
    return [list(data[8 + y * width : 8 + (y + 1) * width]) for y in range(height)]


def cut(rows, x, y, width=12, height=16):
    return [row[x : x + width] for row in rows[y : y + height]]


def plaque(files):
    """LibreQuake's title, turned so that it reads from the bottom to the top"""
    title = picture(files["gfx/ttl_main.lmp"])
    title = [row[6:150] for row in title]
    edge = [min(row) for row in zip(*title[:3], strict=True)]
    title = [edge, edge, *title, edge, edge]
    return [[title[x][143 - y] for x in range(32)] for y in range(144)]


def about(files):
    """The word from other menus' letters. They have no B: a D with a middle line"""
    solo, main = picture(files["gfx/sp_menu.lmp"]), picture(files["gfx/mainmenu.lmp"])
    a, o, d = cut(solo, 89, 23), cut(solo, 75, 23), cut(solo, 103, 23)
    b = [row[:] for row in d]
    for y, source in zip(range(6, 10), (0, 1, 14, 15), strict=True):
        b[y][3:9] = d[source][3:9]
    b[7][11] = b[8][11] = CLEAR
    rows = [[CLEAR] * 112 for _ in range(20)]
    for i, letter in enumerate((a, b, o, cut(main, 74, 82), cut(main, 102, 82))):
        for y, row in enumerate(letter):
            rows[2 + y][44 + 14 * i : 56 + 14 * i] = row
    return rows


def pack(files):
    """A zip, as the program reads it. Demos stay as they are: it reads them in bits."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            if name in LEFT_OUT:
                continue
            info = zipfile.ZipInfo(name, (2025, 11, 5, 0, 0, 0))
            how = zipfile.ZIP_STORED if name.endswith(".dem") else zipfile.ZIP_DEFLATED
            z.writestr(info, data, how, 9)
    return out.getvalue()


def make(program, game, out):
    program, game = checked(program, PROGRAM), checked(game, GAME)
    paks = [read_pak(game.read(f"lite/id1/pak{i}.pak")) for i in range(2)]
    elf = bytearray(program.read("q1ps2_release_1.2.0/quake_disc.elf"))
    for (at, width, height), rows in (
        (PLAQUE, plaque(paks[0])),
        (ABOUT, about(paks[0])),
    ):
        data = bytes(sum(rows, []))
        assert len(data) == width * height
        elf[at : at + len(data)] = data
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "ID1").mkdir()
        (folder / "Q1PS_106.00").write_bytes(elf)
        (folder / "ID1/CONFIG.CFG").write_bytes(
            program.read("q1ps2_release_1.2.0/id1/config.cfg")
        )
        for i, files in enumerate(paks):
            (folder / f"ID1/PAK{i}.PKZ").write_bytes(pack(files))
        (folder / "README.TXT").write_bytes(
            b"Quake PS2 1.2.0: GPL-2.0, https://github.com/glampert/quake-ps2\r\n"
            b"LibreQuake 0.09: BSD-3-Clause, https://github.com/lavenderdotpet/LibreQuake\r\n\r\n"
            + program.read("q1ps2_release_1.2.0/LICENSE")
            + b"\r\n\r\n"
            + game.read("lite/id1/docs/COPYING")
            + b"\r\n\r\n"
            + game.read("lite/id1/docs/CREDITS")
        )
        return disc.make(folder, "Q1PS_106.00", out)


if __name__ == "__main__":
    print(make(*sys.argv[1:]), "bytes")
