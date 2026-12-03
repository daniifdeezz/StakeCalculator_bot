"""Is it the same team, the same match? Two bookmakers rarely write a fixture
the same way ("Atl. Madrid - Getafe" / "Atlético de Madrid vs Getafe CF",
"Man Utd" / "Manchester United", "Paris SG" / "PSG"), and some list the away
team first. Merging bets across bookmakers depends on getting this right in
both directions: the same match must be recognised, and "Real Madrid" must
never pass for "Real Sociedad", nor "Barcelona" for "Barcelona B".

Used for merging bets into one (service.auto_merge and friends). Finding a
re-read of the same bet (db.find_existing) has its own, looser test, because
there stake, odds, line and wording are compared as well."""

import re
from difflib import SequenceMatcher

from .betlogic import norm_text, split_event

# words that say nothing about which club it is
GENERIC = {"fc", "cf", "cd", "ud", "sd", "sc", "ac", "afc", "as", "ss", "us", "bc", "bk", "cb", "kk", "fk", "sk",
           "if", "club", "clube", "de", "del", "la", "el", "le", "les", "du", "des", "the", "and", "y", "et",
           # Brazil / Portugal: "EC" Esporte Clube, "SE" Sociedade Esportiva, "CR" Clube de Regatas...
           "ec", "esporte", "se", "sociedade", "esportiva", "associacao", "ca", "cr", "regatas",
           "do", "da", "dos", "das"}
# words that make it ANOTHER team of the same club
RESERVES = {"b", "ii", "iii", "res", "reserve", "reserves", "reservas", "amateur", "amateurs"}
WOMEN = {"w", "women", "woman", "fem", "femenino", "femenina", "feminas", "feminin", "feminines", "ladies", "damen"}
YOUTH = re.compile(r"u\d{2}")


# letters that are not an accent on a Latin one ("Hørsholm", "Łódź", "Straße"): their
# plain spelling, so the name isn't cut in two (norm_text alone drops them)
TRANSLIT = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ß": "ss",
                          "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th",
                          "ı": "i"})


def team_key(name):
    """(qualifiers, tokens): 'FC Barcelona B' -> ({'reserves'}, ['barcelona'])."""
    name = (name or "").translate(TRANSLIT)
    # "(F)" Winamax, "(W)" Pinnacle: women, but only in brackets,
    # where the letter can't be an initial ("F. Bilbao")
    name = re.sub(r"\((?:f|w|fem|wom)\.?\)", " women ", name or "", flags=re.I)
    s = re.sub(r"\b(?:u|sub)\s?(\d{2})\b", r"u\1", norm_text(name))
    quals, core = set(), []
    for t in s.split():
        if t in RESERVES:
            quals.add("reserves")
        elif t in WOMEN:
            quals.add("women")
        elif YOUTH.fullmatch(t):
            quals.add(t)
        elif t not in GENERIC:
            core.append(t)
    return frozenset(quals), core


def _subsequence(short, long):
    it = iter(long)
    return all(c in it for c in short)


def _token_match(p, q):
    """The same word written another way: 'atl'/'atletico', 'utd'/'united',
    'munich'/'munchen', 'sevilla'/'seville'."""
    if p == q:
        return True
    if p.isdigit() or q.isdigit():
        return False                                   # "1860", "04": only equal
    short, long = (p, q) if len(p) <= len(q) else (q, p)
    n = 0
    while n < len(short) and short[n] == long[n]:
        n += 1
    if n >= 4 or (n >= 3 and n == len(short)):
        return True
    if n >= 3 and SequenceMatcher(None, p, q).ratio() >= 0.6:
        return True
    # a letter the bookmaker lost ("Hrsholm" for "Hørsholm"): one missing, the rest in place
    if len(short) >= 5 and len(long) == len(short) + 1 and short[0] == long[0] and \
            any(long[:i] + long[i + 1:] == short for i in range(1, len(long))):
        return True
    # an abbreviation that keeps the first letter: utd / united
    return 3 <= len(short) <= 4 and len(long) >= 5 and short[0] == long[0] and _subsequence(short, long)


def same_team(x, y):
    """Strict on purpose: every word of the shorter name must have its own
    counterpart in the longer one, and reserves / women / youth sides are
    other teams."""
    qa, a = team_key(x)
    qb, b = team_key(y)
    if not a or not b or qa != qb:
        return False
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    free = list(long)
    left = []
    for t in short:
        hit = next((u for u in free if _token_match(t, u)), None)
        if hit is None:
            left.append(t)
        else:
            free.remove(hit)
    if not left:
        return True
    # initials: "psg" / "paris saint germain", "paris sg" / "paris saint germain"
    # in any order: "FSK" / "Futbol Kulubu Spor"
    if len(left) == 1 and 2 <= len(left[0]) <= 4 and len(free) >= 2:
        return sorted(left[0]) == sorted(u[0] for u in free)
    return False


def teams_of(bet):
    home, away = bet.get("home") or "", bet.get("away") or ""
    if not (home and away):
        home, away = split_event(bet.get("event") or "")
    return home, away


def fixture_orientation(a, b):
    """1: bets a and b are on the same match, teams in the same order;
    -1: the same match with home and away swapped (bookmakers that list the
    visitor first); 0: not the same match, as far as the names tell."""
    ea, eb = norm_text(a.get("event")), norm_text(b.get("event"))
    if ea and ea == eb:
        return 1
    ha, aa = teams_of(a)
    hb, ab = teams_of(b)
    if not (ha and aa and hb and ab):
        return 0
    if same_team(ha, hb) and same_team(aa, ab):
        return 1
    if same_team(ha, ab) and same_team(aa, hb):
        return -1
    return 0


def same_match(a, b):
    return fixture_orientation(a, b) != 0
