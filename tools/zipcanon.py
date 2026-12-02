"""The one zip shape the install package allows for its product wheel. $0.

The build writes the product wheel in exactly this form and the final-archive check accepts nothing else: it reads the members, writes them again with
`canonical_zip` and compares the bytes. Members are stored (not compressed, so the bytes do not depend on a zlib build), sorted by name, with no flags,
no extra fields, no data descriptors, no comments, a fixed timestamp (1980-01-01 00:00) and unix mode 0644. Every other byte, in a header, between
entries or after the end record, makes the comparison fail, so no field of the zip structure needs a rule of its own.
"""
from __future__ import annotations

import struct
import zlib
from collections.abc import Iterable

DOS_DATE = 0x21                       # 1980-01-01
DOS_TIME = 0
MADE_BY = (3 << 8) | 20               # unix, version 2.0
EXTERNAL_ATTR = 0o100644 << 16        # a regular file, mode 0644


def canonical_zip(entries: Iterable[tuple[str, bytes]]) -> bytes:
    items = sorted(entries, key=lambda e: e[0])
    names = [n for n, _ in items]
    if len(set(names)) != len(names):
        raise ValueError("duplicate member name")
    body, central, offset = bytearray(), bytearray(), 0
    for name, data in items:
        if not isinstance(name, str) or not name.isascii() or not name or len(name) > 255 or not isinstance(data, (bytes, bytearray)) or len(data) >= 0xFFFFFFFF:
            raise ValueError("a member name must be a non-empty ASCII string of at most 255 characters and the data bytes below 4 GiB")
        nb, crc = name.encode("ascii"), zlib.crc32(data) & 0xFFFFFFFF
        local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, 0, DOS_TIME, DOS_DATE, crc, len(data), len(data), len(nb), 0) + nb + bytes(data)
        central += struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", MADE_BY, 20, 0, 0, DOS_TIME, DOS_DATE, crc, len(data), len(data), len(nb), 0, 0, 0, 0,
                               EXTERNAL_ATTR, offset) + nb
        body += local
        offset += len(local)
    if len(items) >= 0xFFFF or offset + len(central) >= 0xFFFFFFFF:
        raise ValueError("too large for a plain zip")
    return bytes(body) + bytes(central) + struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(items), len(items), len(central), len(body), 0)
