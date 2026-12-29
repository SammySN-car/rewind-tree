"""Make the disc of an adventure that ScummVM plays on a PlayStation 2:

    python scummvm.py sky|queen scummvm-1.7.0-ps2.zip <game>.zip disc.iso

ScummVM 1.7.0 comes from https://downloads.scummvm.org/frs/scummvm/1.7.0/ and the games,
which their makers gave away for this, from https://downloads.scummvm.org/frs/extras/:
bass-cd-1.2.zip and FOTAQ_Talkie-1.1.zip. The games are unchanged, and every text that
came with them is on the disc, too, as the makers ask for that. Three numbers in the
program are changed, see QUICKER, which the disc says as well.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import zipfile
from pathlib import Path

import disc

PROGRAM = "0b3f907c522e0427998dc1d10ad2f729512aa8b86f4ca51cbc12a68c84d145ac"
GAMES = {
    "sky": (
        "Beneath a Steel Sky",
        "53209b9400eab6fd7fa71518b2f357c8de75cfeaa5ba57024575ab79cc974593",
    ),
    "queen": (
        "Flight of the Amazon Queen",
        "a25cdd5e003a0a5e402af99b218cc7ea81ad032cb36b8c05df3bd1167038d8a8",
    ),
}
# The drivers it loads, and what it has to know about each game
SHARED = {"IOMANX.IRX", "FILEXIO.IRX", "CODYVDFS.IRX", "SJPCM.IRX"}
EXTRA = {"sky": "sky.cpt", "queen": "queen.tbl"}

# Where the program (backends/platform/ps2/ps2input.cpp) has its numbers for the
# pointer: it divides the stick by 20, and what is below 31 does not count. A mouse is
# quicker and more exact.
QUICKER = {0x650C: (0x1F, 5), 0x652C: (0x1F, 5), 0x653C: (20, 5)}
CHANGES = """\
SCUMMVM.ELF on this disc is not quite the one of ScummVM 1.7.0. On 29 December 2026 the
rewind-tree project (https://github.com/SammySN-car/rewind-tree) changed three numbers
in backends/platform/ps2/ps2input.cpp, so that the page's mouse can move the pointer:
JOY_THRESHOLD is 4 instead of 30, and joyh and joyv are divided by 5 instead of 20.
web/play/ps2/source/scummvm.py there does it. The licence is still the GPL, version 2
or later: see COPYING.
"""

# A console with neither hard disk nor network. Everything else is on the disc.
SETTINGS = """[scummvm]
versioninfo=1.7.0
lastselectedgame={key}
savepath=mc0:ScummVM
themepath=cdfs:/
pluginspath=cdfs:/PLUGINS
extrapath=cdfs:/

[PlayStation2]
hdd_part=0
net_addr=0
tv_mode=ntsc

[{key}]
gameid={key}
description={title}
path=cdfs:/GAME
language=en
subtitles=true
"""
START = "BOOT2 = cdrom0:\\SCUMMVM.ELF;1\r\nVER = 1.00\r\nVMODE = NTSC\r\n"


def opened(path: Path, checksum: str) -> zipfile.ZipFile:
    if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise SystemExit(f"{path} is another file than the one this was made for.")
    return zipfile.ZipFile(path)


def quicker(program: bytes) -> bytes:
    changed = bytearray(program)
    for at, (old, new) in QUICKER.items():
        assert changed[at : at + 2] == old.to_bytes(2, "little")
        changed[at : at + 2] = new.to_bytes(2, "little")
    return bytes(changed)


def make(key: str, program: Path, game: Path, out: Path) -> int:
    title, checksum = GAMES[key]
    with tempfile.TemporaryDirectory() as made:
        root = Path(made)
        for folder in ("GAME", "PLUGINS", "TEXTS"):
            (root / folder).mkdir()
        (root / "SYSTEM.CNF").write_bytes(START.encode())
        settings = SETTINGS.format(key=key, title=title)
        (root / "SCUMMVM.INI").write_bytes(settings.encode())
        (root / "TEXTS/CHANGES").write_bytes(CHANGES.encode())
        with opened(program, PROGRAM) as files:
            for name in files.namelist():
                folder, _, base = name.partition("/")[2].rpartition("/")
                if base in SHARED or (folder, base) == ("", "SCUMMVM.ELF"):
                    to = root / base
                elif (folder, base) == ("data", EXTRA[key]):
                    to = root / base
                elif (folder, base) == ("plugins", f"{key}.plg"):
                    to = root / "PLUGINS" / base
                elif folder == "docs" and base:
                    to = root / "TEXTS" / base
                else:
                    continue
                data = files.read(name)
                to.write_bytes(quicker(data) if base == "SCUMMVM.ELF" else data)
        with opened(game, checksum) as files:
            for name in files.namelist():
                if not name.endswith("/"):
                    (root / "GAME" / Path(name).name).write_bytes(files.read(name))
        return disc.make(root, "SCUMMVM.ELF", out)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] not in GAMES:
        raise SystemExit(__doc__)
    print(make(sys.argv[1], *map(Path, sys.argv[2:])), "bytes")
