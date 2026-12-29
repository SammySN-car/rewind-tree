"""disc.py <folder> <start program> <disc.iso>: makes a PS2 disc from a folder

A plain ISO 9660 disc. The same files always give the same bytes. If the folder has no
SYSTEM.CNF, one that starts the given program is added.
"""

import struct
import sys
from pathlib import Path

SECTOR = 2048
DATE = bytes([100, 1, 1, 0, 0, 0, 0])  # 1 January 2000
LONG_DATE = b"2000010100000000\0"


def both16(n):
    return struct.pack("<H", n) + struct.pack(">H", n)


def both32(n):
    return struct.pack("<I", n) + struct.pack(">I", n)


def sectors(size):
    return (size + SECTOR - 1) // SECTOR


def record(name, place, size, is_folder):
    odd = b"" if len(name) % 2 else b"\0"
    body = (
        b"\0"
        + both32(place)
        + both32(size)
        + DATE
        + bytes([2 if is_folder else 0, 0, 0])
        + both16(1)
    )
    body += bytes([len(name)]) + name + odd
    return bytes([len(body) + 1]) + body


def pack(records):
    """Records one after the other; none may cross the border of a sector."""
    out = b""
    for r in records:
        left = SECTOR - len(out) % SECTOR
        if len(r) > left:
            out += bytes(left)
        out += r
    return out + bytes(-len(out) % SECTOR)


def disc_name(path):
    name = path.name.upper()
    if len(name) > 30:
        raise ValueError(f"name too long for a disc: {name}")
    return name.encode("ascii") if path.is_dir() else (name + ";1").encode("ascii")


def make(folder, start, out):
    folder = Path(folder)
    config = folder / "SYSTEM.CNF"
    if not any(p.name.upper() == "SYSTEM.CNF" for p in folder.iterdir()):
        boot = f"BOOT2 = cdrom0:\\{start.upper()};1"
        config.write_text(
            f"{boot}\r\nVER = 1.00\r\nVMODE = NTSC\r\n", "ascii", newline=""
        )

    folders = [folder] + sorted(
        (p for p in folder.rglob("*") if p.is_dir()),
        key=lambda p: (len(p.parts), str(p).upper()),
    )
    inside = {d: sorted(d.iterdir(), key=disc_name) for d in folders}
    size = {
        d: len(
            pack(
                [record(b"\0", 0, 0, True)] * 2
                + [record(disc_name(p), 0, 0, p.is_dir()) for p in inside[d]]
            )
        )
        for d in folders
    }

    def path_table(order, place):
        out = b""
        for d in folders:
            name = b"\0" if d == folder else disc_name(d)
            up = 1 if d == folder else folders.index(d.parent) + 1
            out += (
                bytes([len(name), 0])
                + struct.pack(order + "IH", place.get(d, 0), up)
                + name
                + bytes(len(name) % 2)
            )
        return out

    table_size = len(path_table("<", {}))
    table = sectors(table_size)
    place, at = {}, 18 + 2 * table
    for d in folders:
        place[d] = at
        at += sectors(size[d])
    # What the console needs first is at the front
    files = [p for d in folders for p in inside[d] if p.is_file()]
    for p in files:
        place[p] = at
        size[p] = p.stat().st_size
        at += max(1, sectors(size[p]))

    def text(s, n):
        return s.encode("ascii").ljust(n)

    root = record(b"\0", place[folder], size[folder], True)
    head = (
        b"\1CD001\1\0"
        + text("PLAYSTATION", 32)
        + text("PS2 GAME", 32)
        + bytes(8)
        + both32(at)
        + bytes(32)
    )
    head += both16(1) * 2 + both16(SECTOR) + both32(table_size)
    head += struct.pack("<II", 18, 0) + struct.pack(">II", 18 + table, 0) + root
    head += (
        text("", 128) * 3
        + text("PLAYSTATION", 128)
        + text("", 37) * 3
        + LONG_DATE * 4
        + b"\1\0"
    )
    with open(out, "wb") as f:
        f.write(
            bytes(16 * SECTOR)
            + head.ljust(SECTOR, b"\0")
            + b"\xffCD001\1".ljust(SECTOR, b"\0")
        )
        for order in "<>":
            f.write(path_table(order, place).ljust(table * SECTOR, b"\0"))
        for d in folders:
            up = folder if d == folder else d.parent
            records = [
                record(b"\0", place[d], size[d], True),
                record(b"\1", place[up], size[up], True),
            ]
            f.write(
                pack(
                    records
                    + [
                        record(disc_name(p), place[p], size[p], p.is_dir())
                        for p in inside[d]
                    ]
                )
            )
        for p in files:
            assert f.tell() == place[p] * SECTOR
            data = p.read_bytes()
            f.write(data + bytes(max(1, sectors(len(data))) * SECTOR - len(data)))
    return at * SECTOR


if __name__ == "__main__":
    print(make(*sys.argv[1:]), "bytes")
