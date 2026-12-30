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
import unicodedata
from functools import lru_cache
from difflib import SequenceMatcher

from .betlogic import norm_text, split_event

# words that say nothing about which club it is
GENERIC = {"fc", "cf", "cd", "ud", "sd", "sc", "ac", "afc", "as", "ss", "us", "bc", "bk", "cb", "kk", "fk", "sk",
           "if", "club", "clube", "de", "del", "la", "el", "le", "les", "du", "des", "the", "and", "y", "et",
           # Brazil / Portugal: "EC" Esporte Clube, "SE" Sociedade Esportiva, "CR" Clube de Regatas...
           "ec", "esporte", "se", "sociedade", "esportiva", "associacao", "ca", "cr", "regatas",
           "do", "da", "dos", "das"}
# words that make it ANOTHER team of the same club
RESERVES = {"b", "ii", "iii", "res", "reserve", "reserves", "reservas", "amateur", "amateurs", "castilla", "jong",
            "primavera", "youth", "juvenil", "juniors", "junior", "mestalla", "nextgen", "rising"}
# ...only after the club's name: "Sevilla Atlético", "Barcelona Atlètic", "Hoffenheim 2" (never "Atlético Madrid")
RESERVES_AFTER = {"atletico", "atletic", "2"}
WOMEN = {"w", "women", "woman", "fem", "femenino", "femenina", "feminas", "feminin", "feminines", "ladies", "damen",
         "femeni", "feminino", "femminile", "frauen", "vrouwen", "dames", "damer", "kvinner", "wfc"}
YOUTH = re.compile(r"u\d{2}")
# one club, several names: the one we compare
ALIASES = {"wolves": "wolverhampton", "munich": "munchen", "cologne": "koln", "kiev": "kyiv",
           "st": "saint", "sankt": "saint", "spurs": "tottenham", "nottm": "nottingham", "mgladbach": "monchengladbach",
           "gladbach": "monchengladbach", "barca": "barcelona", "atleti": "atletico", "naples": "napoli",
           "seville": "sevilla", "lisbon": "lisboa", "turin": "torino", "milano": "milan", "rome": "roma",
           "dinamo": "dynamo", "belgrade": "beograd", "prague": "praha", "athens": "athina", "copenhagen": "kobenhavn",
           "brunswick": "braunschweig", "nuremberg": "nurnberg", "hertha": "hertha", "okc": "oklahoma"}
# near spellings that are other clubs
NOT_SAME = {frozenset(("bayer", "bayern"))}


# letters that are not an accent on a Latin one ("Hørsholm", "Łódź", "Straße"): their
# plain spelling, so the name isn't cut in two (norm_text alone drops them)
TRANSLIT = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ß": "ss",
                          "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th",
                          "ı": "i"})


def _plain(s):
    """norm_text without dropping "v" (an initial: "Williams V.")."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _tokens(name):
    """The words of a name, initials marked: 'Alcaraz C.' -> ['alcaraz', '^c']."""
    name = (name or "").translate(TRANSLIT)
    # "(F)" Winamax, "(W)" Pinnacle: women, but only in brackets,
    # where the letter can't be an initial ("F. Bilbao")
    name = re.sub(r"\((?:f|w|fem|wom)\.?\)", " women ", name, flags=re.I)
    name = re.sub(r"(?<![A-Za-z])([A-Za-z])\.(?![A-Za-z]{2})", r" qqinit\1 ", name)
    s = re.sub(r"\b(?:u|sub|under)\s?(\d{2})s?\b", r"u\1", _plain(name))
    return ["^" + t[6:] if t.startswith("qqinit") and len(t) == 7 else t for t in s.split()]


@lru_cache(maxsize=100000)
def team_key(name):
    """(qualifiers, tokens): 'FC Barcelona B' -> ({'reserves'}, ['barcelona'])."""
    quals, core = set(), []
    for t in _tokens(name):
        if t.startswith("^"):
            core.append(t[1:])                         # an initial: a word, never "B" (reserves) or "W" (women)
        elif t in RESERVES:
            quals.add("reserves")
        elif t in WOMEN:
            quals.add("women")
        elif YOUTH.fullmatch(t):
            quals.add(t)
        elif t not in GENERIC:
            core.append(ALIASES.get(t, t))
    if len(core) >= 2 and core[-1] in RESERVES_AFTER:
        core.pop()
        quals.add("reserves")
    return frozenset(quals), tuple(core)


@lru_cache(maxsize=100000)
def _generic(name):
    return frozenset(t for t in _tokens(name) if t in GENERIC)


def _subsequence(short, long):
    it = iter(long)
    return all(c in it for c in short)


@lru_cache(maxsize=100000)
def _token_match(p, q):
    """The same word written another way: 'atl'/'atletico', 'utd'/'united',
    'munich'/'munchen', 'sevilla'/'seville'."""
    if p == q:
        return True
    if p.isdigit() or q.isdigit():
        return False                                   # "1860", "04": only equal
    short, long = (p, q) if len(p) <= len(q) else (q, p)
    if len(short) == 1:
        return len(long) >= 3 and long[0] == short     # an initial: "C." / "Carlos"
    if frozenset((p, q)) in NOT_SAME:
        return False
    n = 0
    while n < len(short) and short[n] == long[n]:
        n += 1
    if n == len(short) and (n <= 4 or len(long) - n <= 2):
        return True                                    # "atl" / "atletico", "atleti" / "atletico" (not "inter" / "internacional")
    if len(short) >= 6 and long.endswith(short):
        return True                                    # "gladbach" / "monchengladbach"
    if len(short) >= 5 and len(long) - len(short) <= 1 and short[0] == long[0] \
            and SequenceMatcher(None, p, q).ratio() >= 0.8:
        return True                                    # "sevilla" / "seville", "olympiacos" / "olympiakos"
    # a letter the bookmaker lost ("Hrsholm" for "Hørsholm"): one missing, the rest in place
    if len(short) >= 5 and len(long) == len(short) + 1 and short[0] == long[0] and \
            any(long[:i] + long[i + 1:] == short for i in range(1, len(long))):
        return True
    # an abbreviation that keeps the first letter: utd / united. One leaves its vowels out:
    # "bnei" is not "braunschweig", nor "tel" "trelleborg"
    return not set(short[1:]) & set("aeiou") and 3 <= len(short) <= 4 and len(long) >= 5 and short[0] == long[0] and _subsequence(short, long)


# Names you (or the AI, searching the web) said are, or are not, the same team:
# {frozenset((plain a, plain b)): True / False}. Loaded from db.team_names.
KNOWN_NAMES = {}


def name_pair(x, y):
    return frozenset((_plain((x or "").translate(TRANSLIT)), _plain((y or "").translate(TRANSLIT))))


def set_known_names(rows):
    """[(a, b, same)] from the database: what was settled about two names."""
    KNOWN_NAMES.clear()
    for a, b, same in rows:
        if same in (0, 1):
            KNOWN_NAMES[name_pair(a, b)] = bool(same)
    same_team.cache_clear()
    loose_same_team.cache_clear()


@lru_cache(maxsize=100000)
def same_team(x, y):
    """Strict on purpose: every word of the shorter name must have its own
    counterpart in the longer one, and reserves / women / youth sides are
    other teams."""
    known = KNOWN_NAMES.get(name_pair(x, y))
    if known is not None:
        return known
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
        # "Paris FC" is not "Paris SG", nor "Club Brugge" "Cercle Brugge": the word
        # that told them apart was dropped as generic
        sx, lx = (x, y) if len(a) <= len(b) else (y, x)
        return not (free and _generic(sx) and not _generic(lx))
    # initials: "psg" / "paris saint germain", "psg" / "paris sg"
    # in any order: "FSK" / "Futbol Kulubu Spor"
    if len(left) == 1 and 2 <= len(left[0]) <= 4 and len(free) >= 2:
        if sorted(left[0]) == sorted("".join(u if len(u) <= 2 else u[0] for u in free)):
            return True
        # a club's own initials next to the name the other side spells out
        # ("WSV Broncos" / "Wipptal Broncos Weihenstephan": Wipptaler
        # SportVerein): the acronym starts like the long name's first word and
        # a distinctive word is shared. Only when the long name has words to
        # spare ("Atlético MG" is never "Atlético Madrid").
        shared = [t for t in short if t not in left]
        return long[0] in free and long[0][0] == left[0][0] and len(long) >= 3 and \
            any(len(t) >= 5 for t in shared)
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


@lru_cache(maxsize=100000)
def loose_same_team(x, y):
    """same_team, but a side only one of the names marks ('Spar Uni Girona
    (F)' / 'Uni Girona Cb': OddsHub and BetAlert leave the women's mark out)
    is not another team. Reserves ('Jong Ajax', 'Barcelona B') are always
    written, so those stay other teams."""
    if same_team(x, y):
        return True
    known = KNOWN_NAMES.get(name_pair(x, y))
    if known is not None:
        return known
    qa, a = team_key(x)
    qb, b = team_key(y)
    if (qa - {"women"}) != (qb - {"women"}) or not a or not b:
        return False
    return same_team(" ".join(a), " ".join(b))


def _shares_word(x, y):
    """The same kind of side (not reserves, women, youth) and a word of its
    own in common: 'Broncos' in 'WSV Broncos' / 'Wipptal Broncos Weihenstephan'."""
    qa, a = team_key(x)
    qb, b = team_key(y)
    return bool(a and b and qa == qb and any(len(t) >= 4 and not t.isdigit() and any(_token_match(t, u) for u in b) for t in a))


def loose_orientation(a, b):
    """fixture_orientation, or else: one team is the same and the other shares
    a word of its own. Only for bets already alike in everything else (casa,
    odds, market, a few hours apart): a team plays one match a day, so with
    the rival the same, 'Broncos' is enough. Never to tell matches apart in
    general ('Manchester United' / 'Manchester City')."""
    o = fixture_orientation(a, b)
    if o:
        return o
    ha, aa = teams_of(a)
    hb, ab = teams_of(b)
    if not (ha and aa and hb and ab):
        return 0
    st = loose_same_team
    near = lambda x, y: st(x, y) or _shares_word_free(x, y) or _initials_link(x, y)
    if (st(ha, hb) and near(aa, ab)) or (st(aa, ab) and near(ha, hb)):
        return 1
    if (st(ha, ab) and near(aa, hb)) or (st(aa, hb) and near(ha, ab)):
        return -1
    return 0


def _initials_link(x, y):
    """One name's short word is the initials of words in a row of the other:
    "GV Club Deportivo San Jose de Oruro" / "CD Gualberto Villarroel SJ" (GV:
    Gualberto Villarroel; SJ: San José). Only next to everything else alike,
    like _shares_word_free."""
    (qa, a), (qb, b) = team_key(x), team_key(y)
    if (qa - {"women"}) != (qb - {"women"}) or not a or not b:
        return False
    for short, long in ((a, b), (b, a)):
        for t in short:
            n = len(t)
            if 2 <= n <= 4 and t.isalpha() and any(
                    "".join(w[0] for w in long[i:i + n]) == t for i in range(len(long) - n + 1)):
                return True
    return False


def _shares_word_free(x, y):
    """_shares_word, the side marks aside ('Rutronik Stars Keltern (F)' / 'Stars Keltern')."""
    (qa, a), (qb, b) = team_key(x), team_key(y)
    if (qa - {"women"}) != (qb - {"women"}):
        return False
    return bool(a and b and any(len(t) >= 4 and not t.isdigit() and any(_token_match(t, u) for u in b) for t in a))


# words many clubs of a place or a sport share: having one in common says nothing
SHARED_WORDS = {"united", "utd", "city", "real", "sporting", "athletic", "atletico", "deportivo", "racing", "inter",
                "dynamo", "olympic", "olympique", "union", "town", "rovers", "wanderers", "county", "state", "university",
                "universidad", "stars", "rangers", "academy", "academia", "hapoel", "maccabi", "bnei", "beitar", "ironi",
                "lokomotiv", "spartak", "cska", "partizan", "torpedo", "fortuna", "borussia", "eintracht", "saint", "san",
                "santa", "new", "north", "south", "east", "west", "tigers", "lions", "eagles", "bears", "wolves", "hawks",
                "basketball", "basket", "baloncesto", "basquet", "basquete", "handball", "balonmano", "volley", "volleyball",
                "football", "futbol", "futebol", "calcio", "hockey", "sport", "sports", "sportklub", "team", "elite"}


def _name_hint(x, y):
    """A word of its own in common: the two names could be the same club's."""
    (qa, a), (qb, b) = team_key(x), team_key(y)
    if (qa - {"women"}) != (qb - {"women"}):
        return False
    return any(_token_match(t, u) for t in a for u in b
               if min(len(t), len(u)) >= 4 and not t.isdigit() and not {t, u} & SHARED_WORDS)


def name_gaps(one, two, swap=False):
    """The pairs of names that keep two matches (home, away) apart, `one`'s first:
    [(x, y)]; [] when nothing does; None when they are different matches: a pair known
    to be two teams, or names with nothing to do with each other. It takes one team
    alike, or a word of its own in common in each pair, for the names to be in doubt.
    `swap`: the teams may be listed the other way round."""
    best = None
    for other in ((two, two[::-1]) if swap else (two,)):
        both = [(x, y) for x, y in zip(one, other) if x and y]
        left = [(x, y) for x, y in both if not loose_same_team(x, y)]
        if any(KNOWN_NAMES.get(name_pair(x, y)) is False for x, y in left):
            continue
        if len(left) == len(both) and not all(_name_hint(x, y) for x, y in left):
            continue
        if best is None or len(left) < len(best):
            best = left
    return best


_OVER = re.compile(r"\b(m[aá]s\s+de|over|por\s+encima)\b", re.I)
_UNDER = re.compile(r"\b(menos\s+de|under|por\s+debajo)\b", re.I)


def side_of(bet):
    """home / away / other, also when the reader left the side out but the
    selection names one of the teams: Winamax's 'Broncos' in 'Wipptal Broncos
    Weihenstephan vs EK Die Zeller Eisbären' is the home side."""
    side = bet.get("team_side") or "other"
    sel = bet.get("selection") or ""
    if side not in ("over", "under") and (bet.get("market_type") in ("TOTAL", "ASIAN_TOTAL", "TEAM_TOTAL", "OTHER")
                                          or side == "other"):
        # "Hull City Menos de 2.5 tarjetas" read with the team as its side: a count's side
        # is más / menos (whose count it is: db._ou_team)
        o, u = _OVER.search(sel), _UNDER.search(sel)
        if (o or u) and not (o and u) and re.search(r"\d", sel):
            return "over" if o else "under"
    if side in ("home", "away", "over", "under"):
        return side                                # whose count an over/under is: db._ou_team
    home, away = teams_of(bet)
    if not (sel and home and away):
        return side
    h = same_team(sel, home) or _shares_word(sel, home)
    a = same_team(sel, away) or _shares_word(sel, away)
    return "home" if h and not a else "away" if a and not h else side


def same_match(a, b):
    return fixture_orientation(a, b) != 0
