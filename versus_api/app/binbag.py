"""Reader for the slices versus.es publishes: LZMA over a columnar container.

File:   C9 u32 size, u16 header, u32 ts, u16 n_tables, CB u32, CA, n x u32 offsets
Table:  CB u32 size, u16 header, u16 n_cols, CC, n x u32 offsets, u16 len, name
Column: CE u32 size, u16 header, u32 rows, u32 values, u8 type, u32 0, CF, u16 len, name, data
Everything is little endian; strings are offsets to a u16-length UTF-8 string."""

import lzma
import struct

BOOL, TEXT = 1, 10
NUMBERS = {0: "B", 3: "H", 4: "i", 5: "I", 6: "I", 7: "q"}
MAX_SIZE = 200 * 1024 * 1024


class FormatError(ValueError):
    """The file is not what we know how to read (the site changed its format)."""


def _text(b, p):
    n, = struct.unpack_from("<H", b, p)
    return b[p + 2:p + 2 + n].decode("utf-8")


def _column(b, p):
    if b[p] != 0xCE:
        raise FormatError("column mark missing")
    size, head, rows, _, kind = struct.unpack_from("<IHIIB", b, p + 1)
    name, data = _text(b, p + 21), b[p + head:p + size]
    if kind == BOOL:
        return name, [bool(data[i >> 3] >> (i & 7) & 1) for i in range(rows)]
    if kind == TEXT:
        return name, [_text(b, q) for q in struct.unpack(f"<{rows}I", data)]
    if kind not in NUMBERS:
        raise FormatError(f"unknown column type {kind} in {name}")
    return name, struct.unpack(f"<{rows}{NUMBERS[kind]}", data)


def parse(b):
    """{table: {column: values}} of an already decompressed slice."""
    try:
        if b[0] != 0xC9 or b[17] != 0xCA:
            raise FormatError("not a BinBag file")
        count, = struct.unpack_from("<H", b, 11)
        out = {}
        for t in struct.unpack_from(f"<{count}I", b, 18):
            if b[t] != 0xCB:
                raise FormatError("table mark missing")
            cols, = struct.unpack_from("<H", b, t + 7)
            offsets = struct.unpack_from(f"<{cols}I", b, t + 10)
            name = _text(b, t + 10 + 4 * cols)
            if name != "BinBag":                 # the string pool itself
                out[name] = dict(_column(b, c) for c in offsets)
        return out
    except (struct.error, IndexError, UnicodeDecodeError) as e:
        raise FormatError(f"unreadable slice: {e}") from e


def load(raw):
    try:
        d = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
        b = d.decompress(raw, max_length=MAX_SIZE)
    except lzma.LZMAError as e:
        raise FormatError(f"not LZMA: {e}") from e
    return parse(b)
