"""Writes slices in Versus' format, so the tests need neither network nor its data."""

import lzma
import struct

from app.binbag import BOOL, NUMBERS, TEXT

KINDS = {"node_id": 7, "parent_node_id": 7, "odd_map_id": 3, "market_type_id": 3, "market_handicap": 4,
         "node_type_id": 0, "origin_timestamp": 7, "value": TEXT, "data": TEXT, "market_type": TEXT,
         "is_active": BOOL, "is_displayed": BOOL}


def slice_(tables):
    """tables: {name: [row dicts]} -> compressed bytes."""
    names = ["BinBag", *tables]
    head = 18 + 4 * len(names)
    pool, texts = b"", {}
    for rows in tables.values():
        for row in rows:
            for v in row.values():
                if isinstance(v, str) and v not in texts:
                    texts[v] = head + len(pool)
                    raw = v.encode()
                    pool += struct.pack("<H", len(raw)) + raw
    body, offsets = pool, []
    for name in names:
        start = head + len(body)
        offsets.append(start)
        rows = tables.get(name, [])
        cols = list(rows[0]) if rows else []
        t_head = 10 + 4 * len(cols) + 2 + len(name)
        blobs, at, places = b"", start + t_head, []
        for c in cols:
            values, kind = [r[c] for r in rows], KINDS.get(c, 5)
            if kind == BOOL:
                data = bytearray((len(values) + 7) // 8)
                for i, v in enumerate(values):
                    data[i >> 3] |= bool(v) << (i & 7)
                data = bytes(data)
            elif kind == TEXT:
                data = struct.pack(f"<{len(values)}I", *(texts[v] for v in values))
            else:
                data = struct.pack(f"<{len(values)}{NUMBERS[kind]}", *values)
            c_head = 23 + len(c)
            places.append(at + len(blobs))
            blobs += struct.pack("<BIHIIBIBH", 0xCE, c_head + len(data), c_head, len(values), len(values),
                                 kind, 0, 0xCF, len(c)) + c.encode() + data
        body += struct.pack("<BIHHB", 0xCB, t_head + len(blobs), t_head, len(cols), 0xCC)
        body += struct.pack(f"<{len(cols)}I", *places) + struct.pack("<H", len(name)) + name.encode() + blobs
    raw = struct.pack("<BIHIHIB", 0xC9, head + len(body), head, 0, len(names), 0, 0xCA)
    raw += struct.pack(f"<{len(names)}I", *offsets) + body
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)
