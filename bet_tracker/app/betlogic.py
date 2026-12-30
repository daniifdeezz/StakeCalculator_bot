"""Deterministic bet handling: cleaning what the model extracted, duplicate
keys, and settled profit. Everything numeric about a bet lives here so the
bot, the export and the tests agree on it."""

import re
from functools import lru_cache
import unicodedata
from datetime import datetime, timedelta

STATUSES = ("pending", "won", "lost", "void", "half_won", "half_lost", "cashout")
STATUS_ES = {
    "pending": "Pendiente", "won": "Ganada", "lost": "Perdida", "void": "Nula",
    "half_won": "½ Ganada", "half_lost": "½ Perdida", "cashout": "Cashout",
}
MARKET_TYPES = (
    "MATCH_1X2", "DOUBLE_CHANCE", "DNB", "ASIAN_HANDICAP", "EURO_HANDICAP",
    "TOTAL", "ASIAN_TOTAL", "TEAM_TOTAL", "BTTS", "CORRECT_SCORE",
    "PLAYER_PROP", "OUTRIGHT", "OTHER",
)
TEAM_SIDES = (
    "home", "away", "draw", "home_draw", "home_away", "draw_away",
    "over", "under", "yes", "no", "other",
)
LOW_CONFIDENCE = 0.7
# Profits within this many euros of a boundary (zero, full win, full loss) are
# that boundary: synthetic lines built from stakes rounded to the cent miss by
# a cent or two. Shared by the export and the stats so both read a bet alike.
MONEY_EPS = 0.015


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", ".").replace("€", "").strip()) + 0.0     # never -0.0
    except ValueError:
        return None


def _str(v):
    return str(v).strip() if v not in (None, "") else ""


def norm_text(s):
    """Lowercase, accent-free, punctuation-free: the same fixture written as
    'Atlético - Getafe' and 'Atletico vs Getafe' must compare equal."""
    return _norm_text(s or "") if isinstance(s, str) or s is None else _norm_text(str(s))


@lru_cache(maxsize=200000)
def _norm_text(s):
    # the same team names are compared over and over when matching
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"\b(vs|v)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def book_from_ticket(ticket):
    """The bookmaker a bet reference belongs to, when its shape says so:
    'O/14203801/0002512' is Betfair, '6KUBLCMI / 2969427285' is Winamax."""
    t = (ticket or "").strip().upper()
    if re.fullmatch(r"O/\d+/\d+", t):
        return "Betfair"
    if re.fullmatch(r"[A-Z0-9]{8}\s*/\s*\d{8,12}", t):
        return "Winamax"
    return None


# Copied histories whose bookmaker the words of the page give away: Retabet's
# tickets say "Nº de boleto: 742669873", Paf's "ID del cupón: 13430798391".
TEXT_BOOKS = (
    (re.compile(r"(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\b", re.I), "Retabet"),
    (re.compile(r"\bID\s+del\s+cup[oó]n\b", re.I), "Paf"),
    (re.compile(r"\b(?:C[oó]digo|Detalle)\s+de\s+la\s+hoja\s+de\s+apuesta\b", re.I), "PokerStars"),
    # Luckia's ticket: "PIN:" / "1503024922154" … "Importe apostado:" / "Ganancias totales:"
    (re.compile(r"\bPIN:\s*\d{10,}[\s\S]{0,300}?Importe\s+apostado|Ganancias\s+totales:[\s\S]{0,300}?\bPIN:\s*\d{10,}", re.I), "Luckia"),
)


OU_MARKETS = ("TOTAL", "ASIAN_TOTAL", "TEAM_TOTAL", "OTHER", "PLAYER_PROP")
OU_RX = re.compile(r"(?:^|[\s:(])(m[aá]s|menos|over|under|\+|-)\s*(?:de\s+)?(\d+(?:[.,]\d+)?)\b", re.I)


def ou_side(text):
    """("over"|"under", line) from "Más de 2.5", "+ de 2,5", "Under 51.5"…; else None."""
    m = OU_RX.search(text or "")
    if not m:
        return None
    w = m.group(1).lower()
    return ("over" if w in ("más", "mas", "over", "+") else "under"), float(m.group(2).replace(",", "."))


def set_ou_side(b, side, line):
    """The bet's over/under side and line as given, with its selection
    written to match ("Menos de 2.5" -> "Más de 2.5"). True when it changed."""
    if b.get("team_side") == side and (line is None or b.get("line") == line):
        return False
    word = "Más de" if side == "over" else "Menos de"
    sel = b.get("selection") or ""
    new = re.sub(r"\b(m[aá]s|menos)\s+de\b|\b(over|under)\b", word, sel, count=1, flags=re.I)
    if new == sel:
        new = (word + " " + ("%g" % line if line is not None else "")).strip()
    if line is not None:
        new = re.sub(r"\d+(?:[.,]\d+)?", "%g" % line, new, count=1)
        b["line"] = line
    b["team_side"], b["selection"] = side, new
    return True


def book_from_text(text):
    """'Retabet' / 'Paf' when a pasted history has their wording, else None."""
    found = {book for rx, book in TEXT_BOOKS if rx.search(text or "")}
    return found.pop() if len(found) == 1 else None


# How people write the bookmakers they use ("b365", "wina", "pinna"): the
# brand as the extension and the stats name it.
BOOK_ALIASES = {
    "bet365": "Bet365", "b365": "Bet365", "365": "Bet365",
    "winamax": "Winamax", "wina": "Winamax", "wmx": "Winamax",
    "pinnacle": "Pinnacle", "pinna": "Pinnacle", "pinny": "Pinnacle",
    "betfair": "Betfair", "bf": "Betfair", "retabet": "Retabet", "reta": "Retabet",
    "codere": "Codere", "bwin": "Bwin", "sportium": "Sportium", "williamhill": "William Hill",
    "william hill": "William Hill", "wh": "William Hill", "888": "888sport", "888sport": "888sport",
    "marcaapuestas": "Marca Apuestas", "marca apuestas": "Marca Apuestas", "luckia": "Luckia",
    "betway": "Betway", "kirolbet": "Kirolbet", "interwetten": "Interwetten", "betsson": "Betsson",
    "speedybet": "Speedybet", "speedy bet": "Speedybet", "speedy": "Speedybet",
    "leovegas": "LeoVegas", "betfair sportsbook": "Betfair", "paf": "Paf", "versus": "Versus", "tonybet": "TonyBet", "dafabet": "Dafabet",
}
# (not the short or ambiguous ones: "365", "bf", "reta", "versus" are also plain words;
# "paf" is short but no word: a note "paf" / "speedy" tells the Kambi twins apart)
BOOK_IN_TEXT = re.compile(r"\b(" + "|".join(sorted((re.escape(k) for k in BOOK_ALIASES if (len(k) > 3 or k == "paf") and k not in (
    "reta", "versus")), key=len, reverse=True)) + r")\b", re.I)


def book_named(text):
    """The one casa a note or a line names ("speedybet", "son de Speedybet"), else None."""
    found = {canonical_book(m.group(1)) for m in BOOK_IN_TEXT.finditer(text or "")}
    return found.pop() if len(found) == 1 else None


def canonical_book(name):
    """'b365' -> 'Bet365', 'wina' -> 'Winamax'; any other name as written."""
    n = " ".join((name or "").split())
    if not n:
        return None
    return BOOK_ALIASES.get(n.lower().replace(".", ""), n[:40])


def fmt_hcap(x):
    return ("%+.2f" % x).rstrip("0").rstrip(".")


# How each bookmaker's whole-line handicap works, as the user told it: Betfair's
# plain "Hándicap" has three outcomes ("Real Madrid -1" wins only by two or
# more, the same as Asian -1.5: a one-goal win is the draw outcome, not a push);
# Winamax's "-1" is a true Asian -1. Any other bookmaker is asked once.
HCAP_PRESETS = {"Betfair": "euro", "Winamax": "asian"}


def bet_book(b):
    return b.get("bookmaker") or book_from_ticket(b.get("ticket_id"))


def whole_line_handicap(b):
    """A team handicap on a whole line (-1, +2, 0) read as Asian, not from a
    market that says it is Asian: it depends on the bookmaker what it means."""
    line = b.get("line")
    return (b.get("market_type") == "ASIAN_HANDICAP" and line is not None
            and b.get("team_side") in ("home", "away") and abs(line - round(line)) < 1e-9
            and not re.search(r"asi[aá]t|asian", b.get("market_raw") or "", re.I))


def betfair_handicap(b, bookmaker=None):
    """Betfair's rule (HCAP_PRESETS) on one bet; True when it changed b."""
    if (bookmaker or bet_book(b)) != "Betfair" or not whole_line_handicap(b):
        return False
    to_three_way(b)
    return True


HCAP_DOUBT = re.compile(r"h[aá]ndicap|\bnul|asi[aá]tic|europe|devuel|push|\bvoid", re.I)


def drop_hcap_doubts(b):
    """The reader's doubts about how a whole-line handicap settles ("con 1-2 el
    -1 sería nulo") are settled by the bookmaker's rule: dropped."""
    reasons = [r for r in (b.get("review_reasons") or "").split("; ") if r and not HCAP_DOUBT.search(r)]
    b["review_reasons"] = "; ".join(reasons)
    b["needs_review"] = 1 if reasons else 0
    if b.get("doubts") and HCAP_DOUBT.search(b["doubts"]):
        b["doubts"] = None


def to_three_way(b):
    """A whole-line handicap of a 3-outcome market as its Asian equivalent,
    half a goal further: -1 -> -1.5, +1 -> +0.5, 0 -> -0.5."""
    line = b["line"]
    new = line - 0.5
    sel = b.get("selection") or ""
    printed = fmt_hcap(line)
    shown = re.sub(r"(?<![\d.])[-+]?%s(?![\d.])" % re.escape(printed.lstrip("+-")),
                   fmt_hcap(new), sel, count=1) if sel else ""
    b["line"] = new
    b["selection"] = ((shown if shown != sel else (sel + " " + fmt_hcap(new)).strip())
                      + " (%s %s)" % (bet_book(b) or "casa", printed))[:200]
    b["dedup_key"] = dedup_key(b)


def split_event(event):
    """('home', 'away') from 'Home vs Away' / 'Home - Away'."""
    parts = re.split(r"\s+(?:vs\.?|v|-|–)\s+", event or "", maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return "", ""


DATE_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%d/%m/%y %H:%M", "%d/%m/%y", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d")


def parse_date(value, now=None):
    """('YYYY-MM-DD HH:MM' or 'YYYY-MM-DD', year_fixed) from whatever the model
    wrote, or ('', False). A date more than two days in the future is almost
    always a year resolved wrongly (a December slip read in January), so it is
    moved back one year and reported."""
    raw = _str(value)
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
        has_time = "%H" in fmt
        fixed = False
        if now is not None and dt > now + timedelta(days=2):
            try:
                dt = dt.replace(year=dt.year - 1)
                fixed = True
            except ValueError:            # 29 Feb
                pass
        return dt.strftime("%Y-%m-%d %H:%M" if has_time else "%Y-%m-%d"), fixed
    return "", False


def clean_extracted(raw, now=None):
    """Turn one model-extracted bet into a DB-ready dict. Never raises: bad
    fields are blanked and the reason recorded so the card can flag them.
    `now` (naive local) enables the future-date check."""
    reasons = []
    b = {
        "ticket_id": _str(raw.get("ticket_id")),
        "placed_at": "",
        "sport": _str(raw.get("sport")) or "Football",
        "competition": _str(raw.get("competition")),
        "event": _str(raw.get("event")),
        "home": _str(raw.get("home")),
        "away": _str(raw.get("away")),
        "kickoff": "",
        "is_live": 1 if raw.get("is_live") else 0,
        "market_raw": _str(raw.get("market_raw")),
        "market_type": raw.get("market_type") if raw.get("market_type") in MARKET_TYPES else "OTHER",
        "selection": _str(raw.get("selection")),
        "team_side": raw.get("team_side") if raw.get("team_side") in TEAM_SIDES else "other",
        "line": _num(raw.get("line")),
        "home_handicap": _num(raw.get("home_handicap")),
        "odds": _num(raw.get("odds")),
        "stake": _num(raw.get("stake")),
        "currency": _str(raw.get("currency")) or "EUR",
        "is_freebet": 1 if raw.get("is_freebet") else 0,
        "status": raw.get("status") if raw.get("status") in STATUSES else "pending",
        "status_raw": _str(raw.get("status_raw")),
        "payout": _num(raw.get("payout")),
        "is_parlay": 1 if raw.get("is_parlay") else 0,
        "legs": raw.get("legs") or [],
        "confidence": _num(raw.get("confidence")),
        "doubts": _str(raw.get("doubts")),
    }
    value, fixed = parse_date(raw.get("placed_at"), now)
    b["placed_at"] = value
    if fixed:
        reasons.append("fecha en el futuro: he puesto el año anterior, revísala")
    # a match is often days ahead: its year is only wrong when it is far after the bet
    value, _ = parse_date(raw.get("kickoff"))
    placed = parse_date(b["placed_at"])[0] if b["placed_at"] else ""
    if value and placed:
        k, pl = datetime.strptime(value[:10], "%Y-%m-%d"), datetime.strptime(placed[:10], "%Y-%m-%d")
        if (k - pl).days > 300:
            try:
                value = k.replace(year=k.year - 1).strftime("%Y-%m-%d") + value[10:]
            except ValueError:
                pass
    elif value and now is not None and not b["placed_at"]:
        value, _ = parse_date(raw.get("kickoff"), now + timedelta(days=300))
    b["kickoff"] = value
    if not b["placed_at"]:
        reasons.append("sin fecha de apuesta" + (": uso la del partido" if b["kickoff"] else ""))
    if not b["event"]:
        reasons.append("partido no visible")
    if b["event"] and not (b["home"] and b["away"]):
        h, a = split_event(b["event"])
        b["home"] = b["home"] or h
        b["away"] = b["away"] or a
    _cashout_check(b, reasons)
    if (not b["odds"] or b["odds"] <= 1.0) and b["stake"] and b["payout"] and not b["is_freebet"]:
        # Histories like Winamax's show no odds, only the stake and the gross
        # return: a winning bet's odds follow exactly from them.
        if b["status"] == "won" and b["payout"] > b["stake"]:
            b["odds"] = round(b["payout"] / b["stake"], 3)
        elif b["status"] == "half_won" and b["payout"] > b["stake"]:
            b["odds"] = round((2 * b["payout"] - b["stake"]) / b["stake"], 3)
    if not b["odds"] or b["odds"] <= 1.0:
        reasons.append("falta la cuota")
        b["odds"] = None
    if not b["stake"] or b["stake"] <= 0:
        reasons.append("stake no leído")
        b["stake"] = b["stake"] if b["stake"] and b["stake"] > 0 else None
    elif not re.fullmatch(r"(?i)eur|€|euros?", b["currency"]):
        reasons.append("stake en %s, no en euros: pon el importe" % b["currency"][:12])
    if b["market_type"] == "EURO_HANDICAP" and b["home_handicap"] is None:
        reasons.append("hándicap europeo sin línea")
    if b["market_type"] in ("ASIAN_HANDICAP", "TOTAL", "ASIAN_TOTAL") and b["line"] is None:
        reasons.append("línea no leída")
    if (b["status"] == "won" and b["payout"] and b["odds"] and b["stake"]
            and not b["is_freebet"]
            and abs(b["payout"] - b["odds"] * b["stake"]) > 0.02 * b["payout"] + 0.05):
        reasons.append("el pago no cuadra con cuota × stake")
    if b["confidence"] is not None and b["confidence"] < LOW_CONFIDENCE:
        reasons.append("lectura dudosa")
    if b["doubts"]:
        reasons.append(b["doubts"][:100])
    b["needs_review"] = 1 if reasons else 0
    b["review_reasons"] = "; ".join(reasons)
    b["dedup_key"] = dedup_key(b)
    return b


# The words bookmakers print for a bet closed early. ("Cerrada" alone is not
# one: many books call every settled bet "cerrada".)
CASHOUT_WORDS = re.compile(r"cash\s*-?\s*out|retirad[ao]|vendid[ao]|cobro anticipado|cerrad[ao] con|"
                           r"cerrar apuesta|cobrar apuesta|cobrad[ao] (?:con|anticipad)", re.I)


def _cashout_check(b, reasons):
    """The model's status is only one signal: the printed result word and the
    money also tell a cash-out apart."""
    st, pay, stake, odds = b["status"], b["payout"], b["stake"], b["odds"]
    if st == "cashout":
        if pay is None:
            reasons.append("cashout sin importe cobrado")
        return
    if b.get("status_raw") and CASHOUT_WORDS.search(b["status_raw"]):
        b["status"] = "cashout"
        if pay is None:
            reasons.append("cashout sin importe cobrado")
        return
    if not pay or not stake or b["is_freebet"] or b["is_parlay"] and not odds:
        return
    if st == "won" and odds and abs(pay - (odds - 1) * stake) <= 0.02 * stake + 0.05:
        b["payout"] = round(pay + stake, 2)           # the net winnings were read: make it the return
        return
    if st == "lost" and odds and abs(pay - odds * stake) <= 0.02 * pay + 0.05:
        b["payout"] = 0.0                              # the potential return was read, not a payment
        return
    why = None
    if st == "lost" and pay > 0.01:
        why = "perdida pero cobró %.2f €" % pay                   # a lost bet pays nothing
    elif st == "won" and odds and pay < odds * stake * 0.97 - 0.05:
        why = "cobró %.2f € de %.2f € posibles" % (pay, odds * stake)
    elif st == "void" and abs(pay - stake) > 0.02 * stake + 0.05:
        why = "nula pero cobró %.2f € de %.2f €" % (pay, stake)
    if why:
        b["status"] = "cashout"
        reasons.append("cashout deducido: " + why)


DEDUCED = ("partido deducido", "fecha deducida")


def split_reasons(b):
    """(warnings, deduced): what the user must check vs. what was filled in
    from another bet on the same match (informative, not an error)."""
    if not b.get("needs_review") or not b.get("review_reasons"):
        return [], []
    parts = [r for r in b["review_reasons"].split("; ") if r]
    return ([r for r in parts if not r.startswith(DEDUCED)],
            [r for r in parts if r.startswith(DEDUCED)])


def deduced_note(deduced):
    what = [w for w, p in (("partido", "partido"), ("fecha", "fecha")) if any(r.startswith(p) for r in deduced)]
    return ("%s de otra apuesta del mismo partido" % " y ".join(what).capitalize()) if what else ""


def dedup_key(b):
    """Identity of a bet independent of its settlement state, so the 'settled'
    screenshot of a bet already stored as pending updates it instead of adding
    a second copy. Built from structured fields, not the free-text selection,
    which the model may word differently on each read."""
    def r(v):
        return "" if v is None else "%.2f" % (v + 0.0)     # -0.0 is 0
    return "|".join([
        norm_text(b.get("event")),
        b.get("market_type") or "", b.get("team_side") or "",
        r(b.get("line")), r(b.get("home_handicap")),
        r(b.get("odds")), r(b.get("stake")),
    ])


def realized_profit(b):
    """Settled profit in money, or None while pending. Freebets never risk the
    stake: a loss is 0 and a win pays only the winnings."""
    status = b.get("status")
    stake = b.get("stake") or 0.0
    odds = b.get("odds") or 1.0          # unknown odds never invent a profit
    payout = b.get("payout")
    fb = bool(b.get("is_freebet"))
    if status == "pending" or status is None:
        return None
    if status == "won":
        if fb:
            return stake * (odds - 1)
        if payout and payout >= stake:
            return payout - stake
        return stake * (odds - 1)
    if status == "lost":
        return 0.0 if fb else -stake
    if status == "void":
        return 0.0
    if status == "half_won":
        return stake * (odds - 1) / 2
    if status == "half_lost":
        return 0.0 if fb else -stake / 2
    if status == "cashout":
        return (payout or 0.0) - (0.0 if fb else stake)
    return None
