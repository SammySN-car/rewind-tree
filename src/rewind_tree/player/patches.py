"""Fan-made versions of games: patch files that are applied to your own copy.

IPS, UPS, BPS and VCDIFF (xdelta) are read here. A patch comes from somebody else, so
nothing in it is believed: every offset is checked, and the result may not be larger
than a real cartridge. The original is only read.
"""

from __future__ import annotations

import lzma
import zlib
from pathlib import Path

KINDS = {
    ".ips": "IPS",
    ".ups": "UPS",
    ".bps": "BPS",
    ".xdelta": "VCDIFF",
    ".vcdiff": "VCDIFF",
}
LARGEST = {"GB": 16 << 20, "GBA": 64 << 20, "DS": 512 << 20}  # bytes of a result
MARKS = {"IPS": b"PATCH", "UPS": b"UPS1", "BPS": b"BPS1", "VCDIFF": b"\xd6\xc3\xc4"}
LARGEST_PATCH = 512 << 20


class BadPatch(Exception):
    """This patch cannot be used. The message is for the player."""


class _Damaged(Exception):
    """Somewhere the bytes make no sense."""


DAMAGED = "This patch is damaged"


class _Reader:
    """Bytes one after the other. Reading past the end means a damaged patch."""

    def __init__(self, data: bytes, end: int | None = None) -> None:
        self.data, self.at = data, 0
        self.end = len(data) if end is None else end

    def take(self, count: int) -> bytes:
        at = self.at
        if count > self.end - at:
            raise _Damaged("it ends too early")
        self.at = at + count
        return self.data[at : self.at]

    def byte(self) -> int:
        if self.at >= self.end:
            raise _Damaged("it ends too early")
        self.at += 1
        return self.data[self.at - 1]

    def left(self) -> int:
        return self.end - self.at

    def beat(self) -> int:
        """A number as in UPS and BPS: seven bits at a time, the lowest first."""
        value, shift = 0, 1
        while shift < 1 << 63:
            byte = self.byte()
            value += (byte & 127) * shift
            if byte & 128:
                return value
            shift <<= 7
            value += shift
        raise _Damaged("a number is too long")

    def number(self) -> int:
        """A number as in VCDIFF: seven bits at a time, the highest first."""
        value = 0
        while value < 1 << 56:
            byte = self.byte()
            value = value << 7 | byte & 127
            if not byte & 128:
                return value
        raise _Damaged("a number is too long")


def look_at(path: Path) -> dict:
    """What a patch says about itself: its kind, and the size and CRC32 of the
    original for those that name it."""
    kind = KINDS[path.suffix.lower()]
    if path.stat().st_size > LARGEST_PATCH:
        raise BadPatch("This patch is far too large.")
    data = path.read_bytes()
    if not data.startswith(MARKS[kind]):
        raise BadPatch(f"{DAMAGED}, or it is no {kind} file.")
    about = {"kind": kind, "size": None, "crc": None}
    if kind not in ("UPS", "BPS"):
        return about
    if len(data) < 18 or zlib.crc32(data[:-4]) != _little(data[-4:]):
        raise BadPatch(f"{DAMAGED}: its checksum is wrong. Get it again.")
    try:
        size = _Reader(data[4:-12]).beat()
    except _Damaged as error:
        raise BadPatch(f"{DAMAGED}: {error}.") from None
    return {**about, "size": size, "crc": _little(data[-12:-8])}


def apply_patch(kind: str, patch: bytes, source: bytes, most: int) -> bytes:
    """The patched game, checked as far as the format allows it."""
    if not patch.startswith(MARKS[kind]):
        raise BadPatch(f"{DAMAGED}, or it is no {kind} file.")
    how = {"IPS": _ips, "UPS": _ups, "BPS": _bps, "VCDIFF": _vcdiff}[kind]
    try:
        return bytes(how(patch, source, most))
    except _Damaged as error:
        raise BadPatch(f"{DAMAGED}: {error}.") from None


def another_version(size: int, crc: int, yours: tuple[int, int] | None) -> str:
    text = (
        "This patch needs another version of the game: it expects CRC32 "
        f"{crc:08X} ({size:,} bytes)"
    )
    if yours is None:
        return f"{text}, and none of your games is that."
    return f"{text}, yours is {yours[1]:08X} ({yours[0]:,} bytes)."


def _little(data: bytes) -> int:
    return int.from_bytes(data, "little")


def _limit(size: int, most: int) -> None:
    if size > most:
        raise BadPatch(
            f"This patch makes a game of more than {most >> 20} MB, which cannot be "
            "right."
        )


def _xor(a: bytes, b: bytes) -> bytes:
    size = len(a)
    mixed = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    return mixed.to_bytes(size, "little")


# --- IPS ------------------------------------------------------------------------------


def _ips(patch: bytes, source: bytes, most: int) -> bytearray:
    """Pieces to be put at an offset. The format has no check of any kind."""
    out, read = bytearray(source), _Reader(patch)
    read.take(5)
    while True:
        place = read.take(3)
        # The end mark could also be an offset, if more follows.
        if place == b"EOF" and read.left() in (0, 3):
            break
        at, size = int.from_bytes(place, "big"), int.from_bytes(read.take(2), "big")
        if size:
            piece = read.take(size)
        else:
            count = int.from_bytes(read.take(2), "big")
            piece = read.take(1) * count
        _limit(at + len(piece), most)
        if at > len(out):
            out += bytes(at - len(out))
        out[at : at + len(piece)] = piece
    if read.left():
        del out[int.from_bytes(read.take(3), "big") :]
    return out


# --- UPS and BPS ----------------------------------------------------------------------


def _checks(patch: bytes, source: bytes, size: int) -> int:
    """Compare the original, and return the CRC32 that the result must have."""
    if zlib.crc32(patch[:-4]) != _little(patch[-4:]):
        raise _Damaged("its checksum is wrong. Get it again")
    crc, found = _little(patch[-12:-8]), zlib.crc32(source)
    if (size, crc) != (len(source), found):
        raise BadPatch(another_version(size, crc, (len(source), found)))
    return _little(patch[-8:-4])


def _check_result(out: bytearray, crc: int) -> bytearray:
    if zlib.crc32(out) != crc:
        raise _Damaged("the patched game is not what it should be")
    return out


def _ups(patch: bytes, source: bytes, most: int) -> bytearray:
    """Where the games differ, both are mixed with exclusive or."""
    read = _Reader(patch, len(patch) - 12)
    read.take(4)
    size, target = read.beat(), read.beat()
    _limit(target, most)
    crc = _checks(patch, source, size)
    out = bytearray(source[:target]).ljust(target, b"\0")
    at = 0
    while read.left():
        at += read.beat()
        end = patch.find(b"\0", read.at, read.end)
        if end < 0:
            raise _Damaged("it ends too early")
        # A longer original goes on after the end of the result.
        run = patch[read.at : end][: max(0, target - at)]
        out[at : at + len(run)] = _xor(run, out[at : at + len(run)])
        at += end - read.at + 1
        read.at = end + 1
    return _check_result(out, crc)


def _bps(patch: bytes, source: bytes, most: int) -> bytearray:
    """The result from its beginning to its end, copied from three places."""
    read = _Reader(patch, len(patch) - 12)
    read.take(4)
    size, target = read.beat(), read.beat()
    _limit(target, most)
    crc = _checks(patch, source, size)
    read.take(read.beat())  # notes of its maker
    out, from_source, from_out = bytearray(), 0, 0
    while read.left():
        action = read.beat()
        count, what = (action >> 2) + 1, action & 3
        if len(out) + count > target:
            raise _Damaged("it makes more than it says")
        if what == 0:
            if len(out) + count > size:
                raise _Damaged("it reads past the end of the original")
            out += source[len(out) : len(out) + count]
        elif what == 1:
            out += read.take(count)
        else:
            jump = read.beat()
            jump = -(jump >> 1) if jump & 1 else jump >> 1
            if what == 2:
                from_source += jump
                if not 0 <= from_source <= size - count:
                    raise _Damaged("it reads past the end of the original")
                out += source[from_source : from_source + count]
                from_source += count
            else:
                from_out += jump
                _repeat(out, from_out, count)
                from_out += count
    return _check_result(out, crc)


def _repeat(out: bytearray, at: int, count: int) -> None:
    """Copy from the result itself, also what is only being written by this copy."""
    if not 0 <= at < len(out):
        raise _Damaged("it copies from nowhere")
    piece = out[at : at + count]
    if len(piece) < count:
        piece = (piece * (count // len(piece) + 1))[:count]
    out += piece


# --- VCDIFF ---------------------------------------------------------------------------

ADD, RUN, COPY = 1, 2, 3
NEAR, SAME = 4, 3
SOURCE, TARGET, ADLER = 1, 2, 4  # of a window
COMPRESSED, OWN_TABLE, NOTES = 1, 2, 4  # of the file
COMPRESSORS = {1: "DJW", 2: "LZMA", 16: "FGK"}


def _code_table() -> list[tuple[tuple[int, int, int], ...]]:
    """What each of the 256 codes means: one or two of (what, size, mode). Size 0
    stands for a size that is given separately. RFC 3284, section 5.6."""
    table = [((RUN, 0, 0),)]
    table += [((ADD, size, 0),) for size in range(18)]
    for mode in range(9):
        table += [((COPY, size, mode),) for size in (0, *range(4, 19))]
    for mode in range(9):
        for add in range(1, 5):
            for copy in range(4, 7 if mode < 6 else 5):
                table.append(((ADD, add, 0), (COPY, copy, mode)))
    table += [((COPY, 4, mode), (ADD, 1, 0)) for mode in range(9)]
    return table


CODES = _code_table()


class _Section:
    """One of the three streams of a file. LZMA goes on from window to window."""

    def __init__(self, compressor: int | None) -> None:
        self._name = COMPRESSORS.get(compressor, f"number {compressor}")
        self._lzma = None
        if compressor == 2:
            self._lzma = lzma.LZMADecompressor(lzma.FORMAT_XZ, memlimit=256 << 20)

    def read(self, data: bytes, compressed: bool, most: int) -> _Reader:
        if not compressed:
            return _Reader(data)
        if self._lzma is None:
            raise BadPatch(
                f"This patch is compressed with {self._name}, which this player cannot "
                "read. Ask its maker for one without secondary compression, made with "
                "`xdelta3 -S none`."
            )
        read = _Reader(data)
        size = read.number()
        _limit(size, most)
        data, out = data[read.at :], bytearray()
        try:
            while len(out) < size:
                part = self._lzma.decompress(data, size - len(out))
                if not part and self._lzma.needs_input:
                    raise _Damaged("a part of it ends too early")
                out += part
                data = b""
            # The decoder may not have looked at the last bytes yet.
            if not self._lzma.needs_input and not self._lzma.eof:
                if self._lzma.decompress(b"", 1):
                    raise _Damaged("a part of it is longer than it says")
        except (lzma.LZMAError, EOFError):
            raise _Damaged("a part of it cannot be unpacked") from None
        return _Reader(bytes(out))


def _vcdiff(patch: bytes, source: bytes, most: int) -> bytearray:
    read = _Reader(patch)
    read.take(3)
    if read.byte() != 0:
        raise BadPatch("This patch has a version of VCDIFF that is not known.")
    flags = read.byte()
    compressor = read.byte() if flags & COMPRESSED else None
    if flags & OWN_TABLE:
        raise BadPatch("This patch has its own table of codes, which is not supported.")
    if flags & NOTES:
        read.take(read.number())
    sections = [_Section(compressor) for _ in range(3)]
    out = bytearray()
    while read.left():
        _window(read, source, out, most, sections)
    return out


def _window(
    read: _Reader,
    source: bytes,
    out: bytearray,
    most: int,
    sections: list[_Section],
) -> None:
    flags = read.byte()
    base = b""
    if flags & (SOURCE | TARGET):
        size, at = read.number(), read.number()
        whole = source if flags & SOURCE else out
        if at + size > len(whole):
            raise BadPatch(
                "This patch needs another version of the game: it reads past the end "
                "of yours."
            )
        base = bytes(whole[at : at + size])
    whole_size = read.number()
    end = read.at + whole_size
    target = read.number()
    _limit(len(out) + target, most)
    packed = read.byte()
    sizes = [read.number() for _ in range(3)]
    adler = int.from_bytes(read.take(4), "big") if flags & ADLER else None
    if read.at + sum(sizes) != end:
        raise _Damaged("the sizes in it do not fit together")
    parts = [
        section.read(read.take(size), bool(packed >> bit & 1), most)
        for bit, (section, size) in enumerate(zip(sections, sizes, strict=True))
    ]
    made = _instructions(*parts, base, target)
    if adler is not None and zlib.adler32(made) != adler:
        raise BadPatch(
            "This patch needs another version of the game, or it is damaged: a "
            "checksum in it does not fit yours."
        )
    out += made


def _instructions(
    data: _Reader, codes: _Reader, places: _Reader, base: bytes, target: int
) -> bytearray:
    out = bytearray()
    near, turn, same = [0] * NEAR, 0, [0] * (SAME * 256)
    while codes.left():
        for what, size, mode in CODES[codes.byte()]:
            size = size or codes.number()
            if len(out) + size > target:
                raise _Damaged("it makes more than it says")
            if what == ADD:
                out += data.take(size)
                continue
            if what == RUN:
                out += data.take(1) * size
                continue
            here = len(base) + len(out)
            if mode == 0:
                at = places.number()
            elif mode == 1:
                at = here - places.number()
            elif mode < 2 + NEAR:
                at = near[mode - 2] + places.number()
            else:
                at = same[(mode - 2 - NEAR) * 256 + places.byte()]
            if not 0 <= at < here:
                raise _Damaged("it copies from nowhere")
            near[turn], turn = at, (turn + 1) % NEAR
            same[at % (SAME * 256)] = at
            piece = base[at : at + size]
            out += piece
            if len(piece) < size:
                _repeat(out, max(0, at - len(base)), size - len(piece))
    if len(out) != target:
        raise _Damaged("it makes less than it says")
    return out
