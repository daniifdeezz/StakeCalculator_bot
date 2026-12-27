"""Search over the store: accents, case and word order do not matter."""

import re
import unicodedata


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"[a-z0-9]+(?:[.,][0-9]+)?", s))


def matches(query, *texts):
    """Every word of the query starts a word of the texts ("barc real" finds
    "FC Barcelona - Real Madrid"; "real" does not find "Montreal")."""
    words = norm(" ".join(t for t in texts if t)).split()
    return all(any(w.startswith(q) for w in words) for q in norm(query).split())
