"""The one tar.gz shape the install package allows for its outer archive. $0.

The build writes the archive in exactly this form and the final-archive check accepts nothing else: it reads the members, writes them again with
`canonical_tar` and compares the bytes. A plain ustar header per file (type '0', mode 0644, uid/gid 0, no owner names, a fixed mtime, no link name, no
extended or long-name record), members sorted by name, every data block padded with zeros to 512 bytes, then two zero blocks and nothing more (no
record padding). Every other byte, in a header field, in the padding, between entries or after the end, makes the comparison fail, so no field of the
tar structure needs a rule of its own. The gzip wrapper is fixed too: a 10-byte header without file name, comment, extra field or timestamp, then
one deflate stream and the trailer (the stream's own bytes depend on the zlib build, so the check compares the decompressed tar, not the stream).
"""
from __future__ import annotations

import zlib
from collections.abc import Iterable

MTIME = 1700000000
GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"     # deflate, no flags, mtime 0, level 9 flag, unknown OS


def _split(name: str) -> tuple[str, str]:
    if len(name) <= 100:
        return name, ""
    for i, ch in enumerate(name):
        if ch == "/" and 0 < i <= 155 and len(name) - i - 1 <= 100 and len(name) - i - 1 > 0:
            return name[i + 1:], name[:i]
    raise ValueError("the name does not fit a ustar header")


def _header(name: str, size: int) -> bytes:
    base, prefix = _split(name)
    h = bytearray(512)
    for off, val, width in ((0, base.encode("ascii"), 100), (100, b"0000644\0", 8), (108, b"0000000\0", 8), (116, b"0000000\0", 8),
                            (124, b"%011o\0" % size, 12), (136, b"%011o\0" % MTIME, 12), (156, b"0", 1), (257, b"ustar\0", 6), (263, b"00", 2),
                            (329, b"0000000\0", 8), (337, b"0000000\0", 8), (345, prefix.encode("ascii"), 155)):
        h[off:off + len(val)] = val
    h[148:156] = b"        "
    h[148:156] = b"%06o\0 " % sum(h)
    return bytes(h)


def canonical_tar(entries: Iterable[tuple[str, bytes]]) -> bytes:
    items = sorted(entries, key=lambda e: e[0])
    names = [n for n, _ in items]
    if len(set(names)) != len(names):
        raise ValueError("duplicate member name")
    out = bytearray()
    for name, data in items:
        if not isinstance(name, str) or not name or not name.isascii() or "\0" in name or not isinstance(data, (bytes, bytearray)) or len(data) >= 8 ** 11:
            raise ValueError("a member name must be a non-empty ASCII string and the data bytes")
        out += _header(name, len(data)) + bytes(data) + b"\0" * (-len(data) % 512)
    return bytes(out) + b"\0" * 1024


def canonical_gzip(raw: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    body = c.compress(raw) + c.flush()
    return GZIP_HEADER + body + (zlib.crc32(raw) & 0xFFFFFFFF).to_bytes(4, "little") + (len(raw) & 0xFFFFFFFF).to_bytes(4, "little")
