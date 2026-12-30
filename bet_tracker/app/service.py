"""Use-cases shared by the Telegram bot and (later) the web panel."""

import json
import re
from collections import OrderedDict
from datetime import datetime, timedelta
from itertools import combinations

from . import db, undo
from .betlogic import (HCAP_PRESETS, OU_MARKETS, BOOK_ALIASES, bet_book, book_named, drop_hcap_doubts, book_from_text, book_from_ticket, canonical_book,
                       ou_side, set_ou_side, clean_extracted, to_three_way,
                       whole_line_handicap, dedup_key, norm_text, realized_profit)
from .config import now_local
from .equivalence import Fit, axis_of, fit, fit_label, fmt_line
from .export_betanalytix import bet_month, bet_row, build_csv, group_row, safe_filename
from .extract import extract
from .matching import fixture_orientation, same_match

GROUP_WINDOW_MIN = 30          # exact Asian-line suggestions (EH + EH = AH)
LADDER_WINDOW_H = 72           # several lines on one match merged automatically
# A team at -k.5 plus the draw at -k (wins by exactly k) is joined on its own
# when the draw pays back roughly the whole stake (AH -k) or half (-k.25):
# the worst outcome may miss by this share of the total stake.
DRAW_COVER_TOL = 0.15
# Goal-based sports, where the Asian-line maths applies. A basketball spread
# ladder must never be mistaken for a football handicap combination.
GOAL_SPORTS = ("Football", "Futsal")
# Markets where several bets on the same side are the same idea at different
# lines/prices. Player props, correct scores and "other" can be unrelated bets.
LADDER_MARKETS = ("MATCH_1X2", "DOUBLE_CHANCE", "DNB", "ASIAN_HANDICAP", "EURO_HANDICAP",
                  "TOTAL", "ASIAN_TOTAL", "BTTS")


BOOK_HEADER = re.compile(r"^BETTRACKER_CASA:[ \t]*(.*?)[ \t]*$", re.M)


def split_by_bookmaker(text):
    """[(bookmaker or None, text)]: each 'BETTRACKER_CASA: X' line starts a
    part read as placed at X (the line itself is dropped)."""
    text = text or ""
    marks = list(BOOK_HEADER.finditer(text))
    if not marks:
        return [(None, text)]
    out = [(None, text[:marks[0].start()])] if text[:marks[0].start()].strip() else []
    for m, nxt in zip(marks, marks[1:] + [None]):
        out.append((canonical_book(m.group(1)[:40]), text[m.end():nxt.start() if nxt else len(text)]))
    return out


def casa_written(text):
    """(casa or None, the text without it): written by hand on the first line of what
    was pasted ("Speedybet", then the bets) or after it ("Ganancia 25,60 € speedy")."""
    text = (text or "").strip()
    name = lambda s: canonical_book(s) if s.lower() in BOOK_ALIASES else None
    first, _, rest = text.partition("\n")
    book = name(first.strip().rstrip(":"))
    if book:
        return book, rest
    m = re.search(r"(?:\n|€)[ \t]*([^\W\d][\w ]{1,24}?)[ \t]*\.?$", text)
    book = name(m.group(1)) if m else None
    return (book, text[:m.start(1)].rstrip()) if book else (None, text)


def import_oddshub(user_id, text):
    """An OddsHub CSV export, read directly (no AI). Its bets are tracked in
    OddsHub, so here they are only remembered (state 'oddshub', see db.OUTSIDE):
    a history pasted later recognises them instead of asking for a tipster.
    Drafts it explains stop waiting; nothing is added twice."""
    from . import oddshub
    rows = oddshub.parse(text)
    tid = db.add_tipster(user_id, oddshub.TIPSTER)
    batch_id = db.new_batch(user_id, "oddshub")
    now = now_local()
    saved, updated, dups, matched, claimed, keep_oh = [], [], 0, set(), [], []
    for raw in rows:
        b = clean_extracted(raw, now=now)
        b["bookmaker"] = raw.get("_bookmaker")
        b["closing_odds"], b["clv"] = raw.get("_closing"), raw.get("_clv")
        # every row of the export is its own bet: never match one inserted from this file
        old = db.find_existing(user_id, b, exclude=matched | set(saved))
        if not old:
            # read from a bookmaker's history before this file: its stake is in
            # euros, the export's in units
            draft = db.find_unit_twin(user_id, b, "draft", exclude=matched | set(saved))
            if draft:
                matched.add(draft["id"])
                claimed += db.save_batch(user_id, draft["batch_id"], tid, only_bet=draft["id"])
                db.update_bet(user_id, draft["id"], oddshub_claimed=1)
                _oddshub_book(user_id, draft, b["bookmaker"])
                keep_oh.append((draft["id"], raw))
                continue
            kept = db.find_unit_twin(user_id, b, db.OUTSIDE, exclude=matched | set(saved))
            if kept:                                   # claimed from a history in an earlier import
                matched.add(kept["id"])
                keep_oh.append((kept["id"], raw))
                db.update_bet(user_id, kept["id"], oddshub_claimed=1)
                dups += 1
                continue
        if old:
            matched.add(old["id"])
            keep_oh.append((old["id"], raw))
            # imported before: a bookmaker's history read since may hold the
            # same bet in euros, still waiting for a tipster
            draft = db.find_unit_twin(user_id, b, "draft", exclude=matched | set(saved)) \
                if old["state"] == db.OUTSIDE else None
            if draft:
                matched.add(draft["id"])
                claimed += db.save_batch(user_id, draft["batch_id"], tid, only_bet=draft["id"])
                db.update_bet(user_id, draft["id"], oddshub_claimed=1)
                _oddshub_book(user_id, draft, b["bookmaker"])
            fill_gaps(user_id, old, b)
            better = _read_better(old, b)
            if better:
                db.update_bet(user_id, old["id"], **better)
            if b["closing_odds"]:                       # the latest closing line wins
                db.update_bet(user_id, old["id"], closing_odds=b["closing_odds"], clv=b["clv"])
            if old["state"] == "draft":                 # waiting for a tipster: it is OddsHub's
                claimed += db.save_batch(user_id, old["batch_id"], tid, only_bet=old["id"])
            keep = old["status"] == "cashout" and b["status"] in ("won", "lost")
            if b["status"] != "pending" and b["status"] != old["status"] and not keep:
                db.settle(user_id, old["id"], b["status"], b["payout"])
                updated.append((old["id"], old["status"], b["status"]))
            else:
                dups += 1
            continue
        if db.find_existing(user_id, b, exclude=matched, trashed=True):       # deleted here: stays deleted
            dups += 1
            continue
        bid = db.insert_bet(user_id, batch_id, b)
        saved += db.save_batch(user_id, batch_id, tid, only_bet=bid)
        keep_oh.append((bid, raw))
    claimed += claim_split_bets(user_id)
    for bid, raw in keep_oh:                           # the export's own figures, for the OddsHub graphs
        if raw.get("_oh"):
            db.update_bet(user_id, bid, oh=json.dumps(raw["_oh"], ensure_ascii=False))
    return {"rows": len(rows), "new": saved, "updated": updated, "dups": dups, "claimed": claimed,
            "merged": [], "tipster": oddshub.TIPSTER, "batch_id": batch_id}


def _read_better(old, b):
    """What an OddsHub row kept from an earlier export said wrong: a half read as the
    whole match ("Totals HT"), a team's goals without the team, skiing as «Other»."""
    out = {}
    if old["state"] != db.OUTSIDE:
        return out
    if old.get("sport") == "Other" and b.get("sport") not in (None, "", "Other"):
        out["sport"] = b["sport"]
    was, now = old.get("selection") or "", b.get("selection") or ""
    if was and was != now and old.get("market_raw") == b.get("market_raw") and now.endswith(was.rsplit(" ", 1)[-1]) and (
            b["market_type"] == "OTHER" and old.get("market_type") in ("TOTAL", "ASIAN_TOTAL", "ASIAN_HANDICAP")
            or b["market_type"] == old.get("market_type") == "TEAM_TOTAL" and now.endswith(was)):
        out.update({k: b.get(k) for k in ("market_type", "selection", "team_side", "line", "dedup_key")})
    return out


def oddshub_status(user_id):
    """Whether the OddsHub export is up to date: {state, imported, newest,
    rows, after}. 'none': never sent; 'behind': bets waiting for a tipster
    placed after the last export was sent (they may be OddsHub's, not in it
    yet); 'ok': it covers everything waiting."""
    with db.conn() as c:
        last = c.execute("SELECT MAX(created_at) AS t FROM batches WHERE user_id=? AND source='oddshub'",
                         (user_id,)).fetchone()["t"]
        if not last:
            return {"state": "none", "imported": None, "newest": None, "rows": 0, "after": 0}
        row = c.execute("SELECT COUNT(*) AS n, MAX(placed_at) AS newest FROM bets WHERE user_id=? AND state=?",
                        (user_id, db.OUTSIDE)).fetchone()
        after = c.execute("SELECT COUNT(*) AS n FROM bets WHERE user_id=? AND state='draft' AND COALESCE(is_parlay,0)=0 "
                          "AND COALESCE(placed_at,'')>?", (user_id, last)).fetchone()["n"]
    return {"state": "behind" if after else "ok", "imported": last, "newest": row["newest"],
            "rows": row["n"], "after": after}


def recheck_oddshub(user_id):
    """Bets waiting for a tipster that are an OddsHub bet already imported
    (the 'Revisar con OddsHub' button): each goes to OddsHub, without sending
    the export again. Returns the ids saved."""
    claimed, used = [], set()
    # the same casa first: the same pick at Paf and at Speedybet, OddsHub's one is
    # the one at its casa; the other casa of the pair only for what is left
    for siblings in (False, True):
        for d in db.bets_where(user_id, "state='draft'", order="id"):
            twin = db.find_unit_twin(user_id, d, db.OUTSIDE, exclude=used, siblings=siblings)
            if not twin:
                continue
            used |= {twin["id"], d["id"]}                 # a bet saved as OddsHub's is no one's twin either
            claimed += claim_oddshub(user_id, d["id"], twin["id"])
    return claimed + claim_split_bets(user_id)


def claim_split_bets(user_id):
    """Bets waiting for a tipster that top up a bet OddsHub already has (one
    pick placed in two bets): OddsHub's too. Returns the ids saved."""
    claimed = []
    for d in db.bets_where(user_id, "state='draft'", order="id"):
        if db.find_split_sibling(user_id, d):
            claimed += claim_oddshub(user_id, d["id"], None)
    return claimed


def claim_oddshub(user_id, bet_id, twin_id):
    """A bet waiting for a tipster is the OddsHub export's bet `twin_id`:
    saved as OddsHub's. Returns the ids saved."""
    from . import oddshub
    d = db.get_bet(user_id, bet_id)
    if not d or d["state"] != "draft":
        return []
    tid = db.add_tipster(user_id, oddshub.TIPSTER)
    claimed = db.save_batch(user_id, d["batch_id"], tid, only_bet=d["id"])
    db.update_bet(user_id, d["id"], oddshub_claimed=1)
    twin = db.get_bet(user_id, twin_id) if twin_id else None
    if twin:
        _oddshub_book(user_id, d, twin.get("bookmaker"))
    return claimed


def _oddshub_book(user_id, d, book):
    """OddsHub knows the casa: a Speedybet bet read as Paf's takes it."""
    if book and d.get("bookmaker") and db._other_book(d, {"bookmaker": book}):
        db.update_bet(user_id, d["id"], bookmaker=book)


TYPED = "typed"                # source of bets the user wrote by hand in the chat


async def ingest(user_id, images=(), text="", source="telegram", note=""):
    """Read bets, drop duplicates, update bets that were pending and now come
    back settled, and store the rest as drafts of a new batch (they become
    'saved' once a tipster is chosen)."""
    # The browser extension marks the date the user asked to start from: the
    # last page it loaded also shows a few older bets, which must not count
    # as "missing".
    since = re.search(r"^BETTRACKER_DESDE:\s*(\d{4}-\d{2}-\d{2})\s*$", text or "", re.M)
    since = since.group(1) if since else None
    if since:
        text = re.sub(r"^BETTRACKER_DESDE:.*$", "", text, count=1, flags=re.M)
    # The extension heads what it copies with the bookmaker of the page; the
    # web may join several such files, each read with its own bookmaker.
    raw, failed = [], 0
    # a casa named in the note ("speedybet"): Speedybet's history reads just like Paf's
    noted = book_named(note)
    for k, (book, part) in enumerate(split_by_bookmaker(text)):
        if not book:
            book, part = casa_written(part)
        book = book or noted
        if not part.strip() and (k or not images):
            continue
        got, f = await extract(images=images if k == 0 else (), text=part, note=note,
                               **({"typed": True} if source == TYPED else {}))
        told = bool(book)                              # the extension's header, the note or the first line say it
        book = book or book_from_text(part)            # Retabet's "Nº de boleto", Paf's "ID del cupón"
        for r in got:
            if book:
                r["_book"] = book
                r["_told"] = told
        raw += got
        failed += f
    # «hasta dónde has leído cada casa»: when each casa's history was copied last
    if source != TYPED and raw:
        from . import books_fresh
        books_fresh.copied(user_id, [r.get("_book") or canonical_book(r.get("bookmaker")) or book_from_ticket(r.get("ticket_id"))
                                     for r in raw])
    # what was read is stored as one change, which can be undone (the slow
    # reading above doesn't hold back the user's other changes)
    async with undo.action(user_id, "web" if source == "web" else "bot"):
        return _store_read(user_id, raw, failed, since, source, text, images)


def _typed_result_of(user_id, b, exclude):
    """"Betis over 2.5 ganada": the result of a bet typed before, written
    without its odds or stake. The latest pending bet on that team, market,
    side and line."""
    if not (b.get("home") or b.get("event")):
        return None
    rows = db.bets_where(user_id, "status='pending' AND state IN ('draft','saved') AND market_type=? AND team_side=?",
                         (b["market_type"], b["team_side"]), order="id DESC")
    for r in rows:
        if r["id"] in exclude or (b.get("line") is not None and r.get("line") != b["line"]):
            continue
        if b.get("odds") and r.get("odds") and abs(b["odds"] - r["odds"]) > 0.02:
            continue
        if b.get("stake") and r.get("stake") and abs(b["stake"] - r["stake"]) > 0.011:
            continue
        if (b.get("event") and same_match(b["event"], r.get("event") or "")) or \
                (b.get("home") and r.get("home") and db._same_team(b["home"], r["home"])):
            return r
    return None


def keep_unread(user_id, text):
    """Bets typed by hand that could not be read: one draft per line, with the
    words as written, so nothing the user wrote is lost (completed in /web)."""
    batch_id = db.new_batch(user_id, TYPED)
    now = now_local()
    ids = []
    for line in [l.strip() for l in (text or "").splitlines() if l.strip()]:
        b = clean_extracted({"market_raw": line[:200], "selection": line[:200],
                             "placed_at": now.strftime("%Y-%m-%d %H:%M"),
                             "doubts": "no la he podido leer: complétala"}, now=now)
        ids.append(db.insert_bet(user_id, batch_id, b))
    return ids


# A card of a casa's history the AI could not read (reading.py): kept with its
# text and reference, and read again the next time its history is.
UNREAD = "no he podido leer esta apuesta: complétala, o se vuelve a intentar al leer la casa"


def keep_unread_card(user_id, book, ref, text):
    """The card as a draft in «Por guardar» (one per reference). -> its id"""
    now = now_local()
    words = " · ".join(l.strip() for l in (text or "").splitlines() if l.strip())[:300]
    b = clean_extracted({"market_raw": words, "selection": words, "ticket_id": ref, "doubts": UNREAD,
                         "placed_at": printed_placed(text).get(ref) if ref else None}, now=now)
    b["bookmaker"] = book
    old = db.find_existing(user_id, b) if ref else None
    if old:
        return old["id"]
    return db.insert_bet(user_id, db.new_batch(user_id, "web"), b)


def is_unread(b):
    """Still as keep_unread_card left it (you have not completed it)."""
    return b.get("state") == "draft" and b.get("doubts") == UNREAD and b.get("selection") == b.get("market_raw")


MONTHS_ES = {m: i for i, m in enumerate(("enero febrero marzo abril mayo junio julio agosto septiembre octubre "
                                           "noviembre diciembre").split(), 1)}
MONTHS_ES["setiembre"] = 9
PLACED_RX = re.compile(r"(?:ID\s+de\s+apuesta|Ref(?:erencia)?)\s*[.:]?\s*\n?\s*([A-Z0-9][A-Z0-9/ ]{5,40}?)\s*\n\s*"
                       r"Realizada\s*:?\s*\n?\s*(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de\s+(\d{4})"
                       r"(?:\s*(?:a\s+las|,)?\s*(\d{1,2}):(\d{2}))?", re.I)


MONTHS_SHORT_ES = {m: i for i, m in enumerate("ene feb mar abr may jun jul ago sep oct nov dic".split(), 1)}
# Retabet: "Premiado" / "05/12/2026 - 15:56" / "Nº de boleto: 742669873" (the
# match's own date comes later, under the league).
# Luckia: "SIMPLE" / "04/12/2026 12:48" (placed) … "PIN:" / "1503024922154"
LUCKIA_PLACED = re.compile(r"\b(?:SIMPLE|COMBINADA|M[ÚU]LTIPLE|SISTEMA)\s+(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})"
                           r"(?:(?!\bPIN:)[\s\S]){0,3000}?\bPIN:\s*(\d{10,})")
RETABET_PLACED = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s*-\s*(\d{1,2}):(\d{2})\s*N\s*[º°o]\.?\s*de\s+boleto\s*:?\s*(\d{5,})", re.I)
# Paf: "5 dic 2026 • 15:13" / "ID del cupón: 13430798391"
PAF_PLACED = re.compile(r"(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})\s*[•·\-,]?\s*(\d{1,2}):(\d{2})\s*ID\s+del\s+cup[oó]n\s*:?\s*(\d{5,})", re.I)


# a ticket's reference, then its lines until the next one (Retabet, Paf)
TICKET_REF = re.compile(r"(?:N\s*[º°o]\.?\s*de\s+boleto|ID\s+del\s+cup[oó]n)\s*:?\s*(\d{5,})", re.I)
OU_LINE = re.compile(r"^(?!\W*resultado)[ \t]*([^:\n]{2,80}):\s*((?:\+|-|m[aá]s|menos|over|under)\s*(?:de\s+)?\d+(?:[.,]\d+)?)\s*$", re.I | re.M)


def printed_sides(text):
    """{reference: ("over"|"under", line)}: the over/under each single ticket
    prints in its "Market: selection" line (Retabet "Más/menos goles: + de
    2,5"). Its "Resultado: - de 2,5" is what happened, not the bet: the AI
    once took it for the selection."""
    out = {}
    refs = list(TICKET_REF.finditer(text or ""))
    for m, nxt in zip(refs, refs[1:] + [None]):
        block = text[m.end():nxt.start() if nxt else len(text)]
        lines = OU_LINE.findall(block)
        if len(lines) == 1:                            # a combined ticket has several: left alone
            side = ou_side(lines[0][1])
            if side:
                out[m.group(1)] = side
    for m in PS_SIDE.finditer(text or ""):
        out[m.group(3).upper()] = ("over" if m.group(2).upper().startswith("M") and not m.group(2).upper().startswith("ME") else "under",
                                   float(m.group(1).replace(",", ".")))
    return out


# PokerStars: the line in the market ("EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR
# TARJETAS…"), the side below it ("MÁS DE (1.80)"), the result after
# ("Informe: MENOS DE", not the bet), and the reference at the end.
PS_SIDE = re.compile(r"(?:M[ÁA]S/MENOS|MENOS/M[ÁA]S)\s+DE\s+(\d+(?:[.,]\d+)?)[^\n]*\n\s*(?:\n\s*)?(M[ÁA]S|MENOS)\s+DE\s*\([\d.,]+\)"
                     r"(?:(?!C[óo]digo de la hoja)[\s\S]){0,600}?C[óo]digo de la hoja de apuesta\s+([A-Z0-9]{8,})", re.I)
PS_PLACED = re.compile(r"C[óo]digo de la hoja de apuesta\s+([A-Z0-9]{8,})[\s\S]{0,80}?Fecha de venta\s+(\d{1,2})/(\d{1,2})/(\d{4})\s*-\s*(\d{1,2}):(\d{2})", re.I)


def fix_printed_side(b, sides):
    """The side and line the page prints for this ticket beat the reader's."""
    t = (b.get("ticket_id") or "").strip().upper()
    side = sides.get(t) or sides.get(re.sub(r"\D", "", t))
    if not side or b.get("market_type") not in OU_MARKETS or b.get("team_side") not in ("over", "under") or b.get("is_parlay"):
        return False
    return set_ou_side(b, *side)


def fix_printed_hcap(b, hcaps):
    """Luckia prints the home side's handicap: the chosen team's sign, put right."""
    side, line = hcaps.get(re.sub(r"\D", "", b.get("ticket_id") or "")) or (None, None)
    was = b.get("line")
    if side is None or b.get("is_parlay") or b.get("team_side") != side or was is None or was == line or abs(was) != abs(line):
        return False
    b["line"] = line
    b["selection"] = re.sub(r"[+-]?%s\b" % re.escape("%g" % abs(line)), "%+g" % line, (b.get("selection") or "").replace(",", "."), count=1)
    return True


def printed_placed(text):
    """{reference: 'YYYY-MM-DD HH:MM'} from a copied history that prints when
    each bet was placed after its reference (Betfair: "ID de Apuesta" /
    "O/14203801/0002813" / "Realizada" / "4 de diciembre de 2026 a las
    20:14"). What the page says beats the reader, which may take the settled
    date ("Asentadas") for it."""
    out = {}
    for m in PLACED_RX.finditer(text or ""):
        month = MONTHS_ES.get(m.group(3).lower())
        if not month:
            continue
        d = "%s-%02d-%02d" % (m.group(4), month, int(m.group(2)))
        out[m.group(1).strip()] = d + (" %02d:%s" % (int(m.group(5)), m.group(6)) if m.group(5) else "")
    for m in LUCKIA_PLACED.finditer(text or ""):
        out.setdefault(m.group(6), "%s-%02d-%02d %02d:%s" % (m.group(3), int(m.group(2)), int(m.group(1)), int(m.group(4)), m.group(5)))
    for m in RETABET_PLACED.finditer(text or ""):
        out[m.group(6)] = "%s-%02d-%02d %02d:%s" % (m.group(3), int(m.group(2)), int(m.group(1)), int(m.group(4)), m.group(5))
    for m in PS_PLACED.finditer(text or ""):
        out[m.group(1).upper()] = "%s-%02d-%02d %02d:%s" % (m.group(4), int(m.group(3)), int(m.group(2)), int(m.group(5)), m.group(6))
    for m in PAF_PLACED.finditer(text or ""):
        month = MONTHS_SHORT_ES.get(m.group(2).lower())
        if month:
            out[m.group(6)] = "%s-%02d-%02d %02d:%s" % (m.group(3), month, int(m.group(1)), int(m.group(4)), m.group(5))
    return out


def printed_ref(ref, printed, text, taken=()):
    """The reference as the page prints it. One that isn't on the page was copied wrong
    (a digit), and would pass for another bet: the printed one left that is like it,
    or none (the bet is then told by its match, odds and stake)."""
    from difflib import SequenceMatcher
    flat = lambda s: re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    if not ref or not printed or flat(ref) in flat(text) or any(db.same_ticket(ref, k) for k in printed):
        return ref
    near = [k for k in printed if SequenceMatcher(None, flat(ref), flat(k)).ratio() >= 0.8]
    if not near:
        return ref
    left = [k for k in near if not any(t and db.same_ticket(t, k) for t in taken)]
    return left[0] if len(left) == 1 else None


def _maybe_twice(user_id, b, exclude):
    """The bet from another upload that reads the same as this one, with another reference: two bets, or one read twice."""
    when = db._when(b)
    if not b.get("ticket_id") or not when or not b.get("event"):
        return None
    for x in db.bets_where(user_id, "state IN ('draft','saved') AND dedup_key=?", (b["dedup_key"],)):
        w = db._when(x)
        if x["id"] not in exclude and x.get("ticket_id") and w and w != when and abs((w - when).total_seconds()) < 6 * 3600 \
                and not db._other_book(b, x):
            return x["id"]
    return None


def _store_read(user_id, raw, failed, since, source, text, images):
    from . import alert_bets, rules
    batch_id = db.new_batch(user_id, source)
    new_ids, updated, dups = [], [], 0
    ask_hcap = {}                                      # bookmaker -> a bet: how is its handicap?
    srcs = [r.get("_src") for r in raw]
    cleaned = fill_missing_events([(s, clean_extracted(r, now=now_local())) for s, r in zip(srcs, raw)])
    placed = printed_placed(text)
    sides, hcaps = printed_sides(text), rules.luckia_handicaps(text)
    told = {id(b) for b, r in zip(cleaned, raw) if r.get("_told")}   # the casa said (not guessed from the words)
    for b in cleaned:
        b["ticket_id"] = printed_ref(b["ticket_id"], placed, text, [x["ticket_id"] for x in cleaned if x is not b])
    for b, r in zip(cleaned, raw):
        # the extension says where it copied from; failing that, the shape of
        # the reference does ("O/14203801/0002512" is Betfair's)
        b["bookmaker"] = r.get("_book") or canonical_book(r.get("bookmaker")) or book_from_ticket(b["ticket_id"])
        if source == TYPED and not b["placed_at"] and b["status"] == "pending":
            # written as it is placed: its bet date is now (a settled one without a
            # date is more likely the result of one written before: left to match it)
            b["placed_at"] = now_local().strftime("%Y-%m-%d %H:%M")
            b["review_reasons"] = "; ".join(_drop_reasons(b, *DATE_REASONS))
            b["needs_review"] = 1 if b["review_reasons"] else 0
            b["dedup_key"] = dedup_key(b)
        when = placed.get(next((k for k in placed if b["ticket_id"] and db.same_ticket(k, b["ticket_id"])), None))
        if when and when != b["placed_at"]:
            b["placed_at"] = when                      # as the page prints it, not as the reader took it
            b["review_reasons"] = "; ".join(_drop_reasons(b, *DATE_REASONS))
            b["needs_review"] = 1 if b["review_reasons"] else 0
            b["dedup_key"] = dedup_key(b)
        if fix_printed_side(b, sides) or fix_printed_hcap(b, hcaps):     # "+ de 2,5" printed, "Menos" read
            b["dedup_key"] = dedup_key(b)
        book = apply_hcap_rule(user_id, b)             # Betfair "-1" (3 outcomes) is -1.5
        if book:
            ask_hcap.setdefault(book, b.get("selection") or "")
    older = 0
    if since:
        keep = [i for i, b in enumerate(cleaned) if not (b["placed_at"] and b["placed_at"][:10] < since)]
        older = len(cleaned) - len(keep)
        cleaned, srcs = [cleaned[i] for i in keep], [srcs[i] for i in keep]
    # Bets with a ticket reference are matched first, so a collapsed twin
    # without one can't take the stored bet that the reference identifies.
    order = sorted(range(len(cleaned)), key=lambda i: (not cleaned[i]["ticket_id"], i))
    matched, inserted_from, unreadable = set(), {}, 0
    waiting, known = [], {}                            # drafts read again; tipsters of the bets already saved
    seen_tickets = []                                  # references already handled in this upload
    trashed = 0                                        # in the Papelera: they don't come back by reading them again
    oh_dups = 0                                        # of the dups, OddsHub's (kept there, not listed here)
    fates = [("dup", None)] * len(cleaned)             # what became of each one: (new | updated | dup | outside | trash, bet id)
    for i in order:
        b = cleaned[i]
        # A reference is unique: the same one twice in one upload is the same
        # bet copied twice (a page that repeats each card), never a twin.
        if b["ticket_id"] and any(db.same_ticket(b["ticket_id"], t) for t in seen_tickets):
            dups += 1
            continue
        if b["ticket_id"]:
            seen_tickets.append(b["ticket_id"])
        # Two identical slips in the SAME screenshot are two bets (the same
        # line taken twice). Across screenshots of one album they may be the
        # same slip seen twice (scrolled captures overlap), so those still
        # match. A pasted history is cut into pieces that never overlap, so
        # identical rows anywhere in it are distinct bets.
        is_text = isinstance(srcs[i], tuple) and srcs[i][0] == "txt"
        same_shot = {bid for bid, s in inserted_from.items()
                     if s == srcs[i] or (is_text and isinstance(s, tuple) and s[0] == "txt")}
        old = db.find_existing(user_id, b, exclude=matched | same_shot)
        if not old:                                    # placed from an alert and saved then, its teams written otherwise
            old = alert_bets.twin(user_id, b, matched | same_shot)
        if not old and source == TYPED and b["status"] != "pending":
            old = _typed_result_of(user_id, b, matched | same_shot)
        if not old:
            twin = db.find_unit_twin(user_id, b, db.OUTSIDE, exclude=matched)
            if twin:                                   # an OddsHub bet (its export counts in units)
                matched.add(twin["id"])
                fates[i] = ("outside", twin["id"])
                known[twin["tipster_id"]] = known.get(twin["tipster_id"], 0) + 1
                dups += 1
                oh_dups += 1
                continue
        if old:
            matched.add(old["id"])
            fates[i] = ("dup", old["id"])
            if is_unread(old) and b.get("doubts") != UNREAD:   # now it is read: the bet instead of its text
                db.update_bet(user_id, old["id"], **{f: b.get(f) for f in db.BET_FIELDS
                                                     if f not in ("status", "payout", "closing_odds", "clv")})
                old = db.get_bet(user_id, old["id"])
                fates[i] = ("updated", old["id"])
            fill_gaps(user_id, old, b)
            # the same ticket copied again saying its casa (the extension, the note): that casa
            # (Speedybet's history reads like Paf's: its bets were saved as Paf's)
            if id(b) in told and b.get("bookmaker") and old.get("bookmaker") != b["bookmaker"] and b["ticket_id"] \
                    and old.get("ticket_id") and db.same_ticket(b["ticket_id"], old["ticket_id"]):
                db.update_bet(user_id, old["id"], bookmaker=b["bookmaker"])
            if old["state"] == "draft":
                waiting.append(old["id"])              # read before, still without a tipster: ask again
            elif old.get("tipster_id"):
                known[old["tipster_id"]] = known.get(old["tipster_id"], 0) + 1
            # a later read that misses the cash-out (plain won/lost) doesn't undo it
            keep = old["status"] == "cashout" and b["status"] in ("won", "lost")
            if b["status"] != "pending" and b["status"] != old["status"] and not keep:
                db.settle(user_id, old["id"], b["status"], b["payout"])
                updated.append((old["id"], old["status"], b["status"]))
                fates[i] = ("updated", old["id"])
            else:
                dups += 1
                oh_dups += old["state"] == db.OUTSIDE
            continue
        # Deleted: it only comes back from the Papelera (or written by hand, which is
        # also how a misread one is put right).
        gone = db.find_existing(user_id, b, exclude=matched, trashed=True) if source != TYPED else None
        if gone:
            matched.add(gone["id"])
            fates[i] = ("trash", gone["id"])
            trashed += 1
            continue
        if since and not (b["placed_at"] or b["event"] or b["ticket_id"]):
            # still collapsed on the page: nothing to tell when or what it was,
            # so it can't be checked against the tracker (often older than
            # "Desde", loaded at the bottom while the extension finished)
            unreadable += 1
            continue
        twice = _maybe_twice(user_id, b, set(inserted_from))
        if twice:
            b["review_reasons"] = "; ".join(x for x in (b.get("review_reasons"), "¿repetida? igual que la #%d" % twice) if x)
            b["needs_review"] = 1
        bid = db.insert_bet(user_id, batch_id, b)
        inserted_from[bid] = srcs[i]
        fates[i] = ("new", bid)
        if not b.get("is_parlay") and db.find_split_sibling(user_id, db.get_bet(user_id, bid)):
            claim_oddshub(user_id, bid, None)          # the same pick at another casa (or topped up): OddsHub's
            fates[i] = ("dup", bid)
            dups += 1
            oh_dups += 1
            continue
        new_ids.append(bid)
    new_ids.sort()                                     # reading order, whatever the matching order
    # drafts read again join this batch, so its buttons (and its picks) cover them
    for i in waiting:
        db.update_bet(user_id, i, batch_id=batch_id)
    names = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    # a pasted history is a check against what was added from screenshots
    return {"batch_id": batch_id, "new": new_ids, "updated": updated,
            "dups": dups, "oh_dups": oh_dups, "trashed": trashed, "failed": failed, "fates": fates,
            "history": bool(text and text.strip()) and not images and source != TYPED,
            "since": since, "older": older, "unreadable": unreadable, "waiting": sorted(waiting),
            "ask_hcap": ask_hcap,
            "known": {names.get(t, "?"): n for t, n in sorted(known.items(), key=lambda x: -x[1])}}


# Fields one read may have and another lack (a Winamax history has no odds, a
# collapsed screenshot no match): a re-read of the same bet completes them.
GAP_FIELDS = ("odds", "stake", "payout", "event", "home", "away", "competition", "kickoff",
              "placed_at", "ticket_id", "market_type", "team_side", "line", "home_handicap", "bookmaker",
              "closing_odds", "clv")


FOLDED = re.compile(r"\W*(?:combinada|m[uú]ltiple|sistema|crea tu apuesta)\W*\d{0,2}\W*|.*\b\d{1,2} selecciones\b.*", re.I)


def is_folded(b):
    """A combined bet read with its card shut: how many selections, not which."""
    return len(b.get("legs") or []) < 2 and bool(b.get("selection")) and bool(FOLDED.fullmatch(b["selection"]))


def fill_gaps(user_id, old, new):
    changes = {k: new[k] for k in GAP_FIELDS
               if new.get(k) not in (None, "") and old.get(k) in (None, "")
               and not (k in ("market_type", "team_side") and old.get(k) not in (None, "", "OTHER", "other"))}
    if old.get("sport") in (None, "", "Football") and new.get("sport") not in (None, "", "Football"):
        changes["sport"] = new["sport"]
    if is_folded(old) and len(new.get("legs") or []) > 1:       # its card, opened now
        said = " + ".join(l.get("selection") or "?" for l in new["legs"])[:200]
        changes.update(legs=new["legs"], is_parlay=1, market_raw=new.get("market_raw") or old.get("market_raw"),
                       selection=said if FOLDED.fullmatch(new.get("selection") or "") else new["selection"])
        if new.get("event") and " vs " not in (old.get("event") or ""):
            changes["event"] = new["event"]
        if old.get("sport") == "Other" and new.get("sport") not in (None, "", "Other"):
            changes["sport"] = new["sport"]
    if not changes:
        return
    merged = dict(old, **changes)
    changes["dedup_key"] = dedup_key(merged)
    if "odds" in changes and "falta la cuota" in (old.get("review_reasons") or ""):
        rest = [r for r in old["review_reasons"].split("; ") if r and r != "falta la cuota"]
        changes["review_reasons"] = "; ".join(rest)
        changes["needs_review"] = 1 if rest else 0
    db.update_bet(user_id, old["id"], **changes)
    if old.get("group_id") and ("odds" in changes or "stake" in changes):
        rebuild_group(user_id, old["group_id"])


GENERIC_NAME_TOKENS = {"basket", "basketball", "club", "futbol", "football", "real", "sport",
                       "sporting", "united", "city", "deportivo", "atletico", "athletic", "korvpall"}
DATE_REASONS = ("sin fecha de apuesta",)


def _names_in(b, text):
    """True when the home or away team of `b` is named in `text` (already
    normalized): the whole name, or its most distinctive word."""
    for name in (b.get("home"), b.get("away")):
        n = norm_text(name)
        if not n:
            continue
        if n in text:
            return True
        words = [w for w in n.split() if len(w) >= 4 and w not in GENERIC_NAME_TOKENS]
        if words and max(words, key=len) in text.split():
            return True
    return False


RESOLVED_DOUBT = re.compile(r"partido|evento|equipo|deporte|competici|liga|fecha|hora", re.I)
MARKET_DOUBT = re.compile(r"mercado|tipo de apuesta|total de puntos|h[aá]ndicap", re.I)


def _unresolved_doubts(b):
    """The parts of the model's doubts not about fields filled in from another
    bet. Market doubts count as resolved when the market type and line were read."""
    market_ok = b["market_type"] != "OTHER" and (b.get("line") is not None or b.get("home_handicap") is not None)
    keep = [p.strip() for p in re.split(r"[;,.]|\by\b", b["doubts"] or "") if p.strip()
            and not RESOLVED_DOUBT.search(p) and not (market_ok and MARKET_DOUBT.search(p))]
    return "; ".join(keep)


def _drop_reasons(b, *prefixes):
    return [r for r in b["review_reasons"].split("; ") if r and not r.startswith(prefixes)]


def fill_missing_events(items):
    """[(source, bet)] -> [bet]. Betfair collapses a bet's details, so a bet
    may show only "Rae Koss -10" or "Más de +158.5" with no match and no date.

    Its match is taken, in order, from: the bet in the upload whose team is
    named in its selection; the single match of its own screenshot; the single
    match of the whole upload. A bet still without a bet date then takes the
    bet date of another bet on the same match (preferred over the kickoff, as
    the bet date is what the user tracks). Everything deduced stays flagged."""
    def only_event(bets):
        events = {norm_text(b["event"]): b for b in bets if b["event"]}
        return next(iter(events.values())) if len(events) == 1 else None

    everything = [b for _, b in items]
    for src, b in items:
        if b["event"]:
            continue
        sel = norm_text("%s %s" % (b.get("selection") or "", b.get("market_raw") or ""))
        named = {norm_text(o["event"]): o for o in everything if o["event"] and _names_in(o, sel)}
        donor = next(iter(named.values())) if len(named) == 1 else None
        # "the only match visible" only holds for screenshots: a pasted history
        # with one expanded bet among many collapsed ones would give its match
        # to all of them
        is_text = isinstance(src, tuple) and src[0] == "txt"
        if not donor and not is_text:
            donor = only_event([o for s, o in items if s == src]) or only_event(everything)
        if not donor:
            continue
        for k in ("event", "home", "away", "competition", "kickoff", "sport"):
            if not b.get(k) or k == "sport":
                b[k] = donor.get(k) or b.get(k)
        if b["market_type"] in ("ASIAN_HANDICAP", "DNB", "MATCH_1X2", "EURO_HANDICAP") and named:
            if _names_in({"home": b["away"]}, sel):        # the selection names the away team
                b["team_side"] = "away"
            elif _names_in({"home": b["home"]}, sel):
                b["team_side"] = "home"
        reasons = _drop_reasons(b, "partido no visible")
        # the model's doubts about what is now filled in (match, sport, market
        # of a collapsed bet) are resolved; low confidence with no other doubt
        # left was about that too
        if b["doubts"]:
            old = set(b["doubts"][:100].split("; "))   # stored split on the same separator
            kept = _unresolved_doubts(b)
            reasons = [r for r in reasons if r not in old] + ([kept] if kept else [])
            b["doubts"] = kept
        if not b["doubts"]:
            reasons = [r for r in reasons if r != "lectura dudosa"]
        reasons.append("partido deducido de otra apuesta")
        b["review_reasons"] = "; ".join(reasons)
        b["needs_review"] = 1

    for src, b in items:
        if b["placed_at"] or not b["event"]:
            continue                                   # (a sibling's bet date beats the kickoff)
        same = sorted((s != src, i) for i, (s, o) in enumerate(items)
                      if o is not b and o["placed_at"] and norm_text(o["event"]) == norm_text(b["event"]))
        same = [items[i][1] for _, i in same]          # same screenshot first
        if same:
            b["placed_at"] = same[0]["placed_at"]
            reasons = _drop_reasons(b, *DATE_REASONS)
            reasons.append("fecha deducida de otra apuesta del mismo partido")
            b["review_reasons"] = "; ".join(reasons)
            b["needs_review"] = 1
    for _, b in items:
        b["dedup_key"] = dedup_key(b)
    return everything


def _dt(b):
    for v in (b.get("placed_at"), b.get("created_at")):
        try:
            return datetime.strptime((v or "")[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return None


def _groupable(b):
    return (b["state"] == "saved" and not b.get("group_id") and not b.get("is_freebet")
            and not b.get("is_parlay") and b.get("odds") and b.get("stake")
            and not b.get("no_group") and axis_of(b) is not None
            and (b.get("sport") or "Football") in GOAL_SPORTS)


def _asian_fit(legs, allow_approx=False):
    if any(axis_of(l) is None or (l.get("sport") or "Football") not in GOAL_SPORTS for l in legs):
        return None
    # the maths reads every leg as home minus away: legs on another match (a
    # forced join) or with the teams the other way round are not one line
    if any(fixture_orientation(legs[0], l) != 1 for l in legs[1:]):
        return None
    return fit(legs, allow_approx=allow_approx)


def position_fit(legs):
    """Several bets kept as one: total stake, and the odds that make a full
    win of every leg pay what it really pays (stake-weighted)."""
    stake = sum(l["stake"] for l in legs)
    odds = sum(l["stake"] * l["odds"] for l in legs) / stake
    return Fit(axis=None, side=None, line=None, odds=round(odds, 4), stake=round(stake, 2),
               exact=True, max_error=0.0)


def position_label(legs):
    """'Más de 158.5 / 160.5', 'Real Madrid AH -1 / -1.5', or the distinct
    selections joined."""
    first = legs[0]
    types = {l["market_type"] for l in legs}
    sides = {l["team_side"] for l in legs}
    lines = sorted({l["line"] for l in legs if l.get("line") is not None})
    if len(sides) == 1 and lines and all(l.get("line") is not None for l in legs):
        joined = " / ".join(fmt_line(x).lstrip("+") for x in lines)
        if types <= {"TOTAL", "ASIAN_TOTAL"} and first["team_side"] in ("over", "under"):
            return ("Más de " if first["team_side"] == "over" else "Menos de ") + joined
    if types <= set(HANDICAP_TYPES) and len(sides) == 1 and first["team_side"] in ("home", "away"):
        hcaps = [_team_handicap(l) for l in legs]
        if all(h is not None for h in hcaps):
            team = first.get("home") if first["team_side"] == "home" else first.get("away")
            return "%s AH %s" % (team or "", " / ".join(fmt_line(x) for x in sorted(set(hcaps))))
    dc = _double_chance_label(legs)
    if dc:
        return dc
    sels = list(OrderedDict.fromkeys(l.get("selection") or l.get("market_raw") or "?" for l in legs))
    label = " / ".join(sels)
    return label + (" ×%d" % len(legs) if len(sels) == 1 and len(legs) > 1 else "")


def _double_chance_label(legs):
    """A double chance with other lines of the same team ("Ceuta o empate" +
    "Ceuta sin empate"): the Asian line they come close to, 'AD Ceuta B +0.25
    (aprox.)' — the stake-weighted handicap (a double chance is +0.5) to the
    nearest quarter."""
    if not any(l["market_type"] == "DOUBLE_CHANCE" for l in legs) or not all(l.get("stake") for l in legs):
        return None
    fams = {_market_family(l) for l in legs}
    if len(fams) != 1 or next(iter(fams))[0] != "handicap":
        return None
    side = next(iter(fams))[1]
    hs = [0.5 if l["market_type"] == "DOUBLE_CHANCE" else _team_handicap(l) for l in legs]
    if any(h is None for h in hs):
        return None
    stake = sum(l["stake"] for l in legs)
    line = round(sum(h * l["stake"] for h, l in zip(hs, legs)) / stake * 4) / 4
    team = legs[0].get("home") if side == "home" else legs[0].get("away")
    return "%s %s (aprox.)" % (team or "", "sin empate" if abs(line) < 1e-9 else fmt_line(line))


def relabel_double_chances():
    """Merged bets saved before a double chance had its own label get it.
    Returns how many."""
    n = 0
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT id, user_id, label FROM groups WHERE kind='position'")]
    for g in rows:
        legs = db.bets_where(g["user_id"], "group_id=?", (g["id"],))
        label = _double_chance_label(legs) if len(legs) > 1 else None
        if label and label != g["label"]:
            with db.conn() as c:
                c.execute("UPDATE groups SET label=? WHERE id=?", (label, g["id"]))
            n += 1
    return n


HANDICAP_TYPES = ("ASIAN_HANDICAP", "EURO_HANDICAP", "DNB")


def _market_family(b):
    """Markets that are the same idea at another line. The model may label one
    handicap slip 'European' and its collapsed sibling 'Asian' (Betfair just
    says 'Apuestas con hándicap'), so handicaps on a team are one family, as
    are match totals."""
    mt, side = b["market_type"], b["team_side"]
    if mt in ("TOTAL", "ASIAN_TOTAL"):
        return "total", side
    if mt in HANDICAP_TYPES and side in ("home", "away"):
        return "handicap", side
    # a double chance is the team +0.5: "Ceuta o empate" with "Ceuta sin empate"
    # (AH 0), placed together for Ceuta +0.25, is one bet
    if mt == "DOUBLE_CHANCE" and side in ("home_draw", "draw_away"):
        return "handicap", "home" if side == "home_draw" else "away"
    return mt, side


SIDE_SWAPPED = {"home": "away", "away": "home", "home_draw": "draw_away", "draw_away": "home_draw"}


def _same_ladder(a, b, same_tipster=True):
    """Bets a and b are the same idea: same match (however each bookmaker
    writes it), market family and side — and the same tipster. When one
    bookmaker lists the teams the other way round, 'home' at one is 'away'
    at the other."""
    if same_tipster and a["tipster_id"] != b["tipster_id"]:
        return False
    way = fixture_orientation(a, b)
    if not way:
        return False
    fam_b, side_b = _market_family(b)
    if way < 0:
        side_b = SIDE_SWAPPED.get(side_b, side_b)
    return _market_family(a) == (fam_b, side_b) and _market_scope(a) == _market_scope(b)


def _market_scope(b):
    """The part of the match and what is counted: "1ª parte más de 0.5" and
    "tiros más de 24.5" are not a ladder of "más de 2.5 goles"."""
    from . import picks
    text = " ".join(x for x in (b.get("market_raw"), b.get("selection")) if x)
    fam = picks._family(text)
    return picks._period(text), fam if fam in picks.OVER_UNDER and fam != "total" else None


def _team_handicap(l):
    """Handicap of the selected team, whatever the market type says."""
    if l["market_type"] == "DNB":
        return 0.0
    if l["market_type"] == "EURO_HANDICAP" and l.get("home_handicap") is not None:
        return l["home_handicap"] if l["team_side"] == "home" else -l["home_handicap"]
    return l.get("line")


def _ladderable(b, state="saved"):
    return (b["state"] == state and b.get("event") and not b.get("is_freebet")
            and not b.get("is_parlay") and b.get("odds") and b.get("stake")
            and not b.get("no_group") and b["market_type"] in LADDER_MARKETS
            and b["team_side"] != "other")


def auto_merge(user_id, bet_ids):
    """Merge the just-saved bets with the user's other bets on the same match,
    tipster, market and side (placed within LADDER_WINDOW_H) into one bet.
    A new line joins an existing merged bet. Bets the user split apart, or
    that already form an Asian combination with other markets, are left
    alone. Returns [(group_id, label, legs, kind)]."""
    groups = {}
    with db.conn() as c:
        for r in c.execute("SELECT id, kind FROM groups WHERE user_id=?", (user_id,)):
            groups[r["id"]] = r["kind"]
    out, done = [], set()
    for b in (db.get_bet(user_id, i) for i in bet_ids):
        if not b or not _ladderable(b) or b["id"] in done:
            continue
        if b.get("group_id") and groups.get(b["group_id"]) != "position":
            continue
        t0 = _dt(b)
        pool = [o for o in db.bets_where(user_id, "state='saved' AND tipster_id IS ?", (b["tipster_id"],))
                if _ladderable(o) and _same_ladder(b, o)
                and (not o.get("group_id") or groups.get(o["group_id"]) == "position")
                and (t0 is None or _dt(o) is None
                     or abs(_dt(o) - t0) <= timedelta(hours=LADDER_WINDOW_H))]
        done.update(o["id"] for o in pool)
        if len(pool) < 2:
            continue
        old = sorted({o["group_id"] for o in pool if o.get("group_id")})
        if len(old) == 1 and all(o.get("group_id") for o in pool):
            continue                                   # nothing new to add
        for gid in old[1:]:                            # several merged bets -> keep the first
            db.ungroup(user_id, gid, by_user=False)
        gid, f, label, kind = _create(user_id, pool, allow_approx=False,
                                      into=old[0] if old else None)
        out.append((gid, label, pool, kind))
    return out + draw_covers(user_id, bet_ids)


def _covers(b):
    return (_groupable(b) and axis_of(b) == "diff"
            and b["team_side"] in ("home", "away", "draw"))


def draw_covers(user_id, bet_ids):
    """Join a team handicap with the draw bet that covers it (Real Madrid -1.5
    + Empate (Real Madrid -1)) into the Asian line they make, when the stakes
    fit closely enough (DRAW_COVER_TOL): the draw refunding the whole stake is
    AH -1, half of it AH -1.25. Same match, tipster, within LADDER_WINDOW_H,
    and neither bet merged already. Returns [(group_id, label, legs, kind)]."""
    out, used = [], set()
    for anchor in (db.get_bet(user_id, i) for i in bet_ids):
        if not anchor or anchor["id"] in used or not _covers(anchor):
            continue
        t0 = _dt(anchor)
        pool = [b for b in db.bets_where(
                    user_id, "state='saved' AND group_id IS NULL AND tipster_id IS ?", (anchor["tipster_id"],))
                if _covers(b) and b["id"] not in used and fixture_orientation(anchor, b) == 1
                and (t0 is None or _dt(b) is None or abs(_dt(b) - t0) <= timedelta(hours=LADDER_WINDOW_H))]
        best = None
        for size in range(2, min(len(pool), 4) + 1):
            for combo in combinations(pool, size):
                sides = {b["team_side"] for b in combo}
                if anchor["id"] not in [b["id"] for b in combo] or "draw" not in sides or sides == {"draw"}:
                    continue
                f = _asian_fit(list(combo), allow_approx=True)
                if f and f.max_error <= DRAW_COVER_TOL and (best is None or f.max_error < best[0].max_error - 1e-9):
                    best = (f, list(combo))
        if best:
            legs = best[1]
            used.update(b["id"] for b in legs)
            gid, f, label, kind = _create(user_id, legs, allow_approx=True)
            out.append((gid, label, legs, kind))
    return out


def group_shape(legs, allow_approx=False):
    """(fit, label, kind) for legs grouped as one bet, without saving it."""
    f = _asian_fit(legs, allow_approx=allow_approx)
    if f:
        first = legs[0]
        return f, fit_label(f, first.get("home") or "Local", first.get("away") or "Visitante"), "asian"
    return position_fit(legs), position_label(legs), "position"


def preview_clusters(user_id, bet_ids):
    """How the given drafts will be merged once they get a tipster (they all
    get the same one when assigned in bulk): [[legs], ...] in input order,
    singles as one-element lists."""
    bets = [b for b in (db.get_bet(user_id, i) for i in bet_ids) if b]
    clusters, ladders = [], []
    for b in bets:
        if _ladderable(b, state=b["state"]):
            mine = next((c for c in ladders if _same_ladder(c[0], b, same_tipster=False)), None)
            if mine:
                mine.append(b)
                continue
            ladders.append([b])
            clusters.append(ladders[-1])
        else:
            clusters.append([b])
    return clusters


def _create(user_id, legs, allow_approx, into=None):
    """Group legs as an Asian line when they are one, else as a position.
    With `into`, that existing group is updated in place."""
    f, label, kind = group_shape(legs, allow_approx=allow_approx)
    ids = [l["id"] for l in legs]
    if into:
        db.update_group(user_id, into, label, f, ids, kind)
        return into, f, label, kind
    return db.create_group(user_id, label, f, ids, kind=kind), f, label, kind


def set_odds(user_id, bet_id, odds):
    """Give a bet its odds (typed by the user when the history had none)."""
    b = db.get_bet(user_id, bet_id)
    rest = [r for r in (b.get("review_reasons") or "").split("; ") if r and r != "falta la cuota"]
    b["odds"] = odds
    db.update_bet(user_id, bet_id, odds=odds, dedup_key=dedup_key(b),
                  review_reasons="; ".join(rest), needs_review=1 if rest else 0)
    if b.get("group_id"):
        rebuild_group(user_id, b["group_id"])
    else:
        auto_merge(user_id, [bet_id])                  # now it can join its match's other lines
    return db.get_bet(user_id, bet_id)


def discard_bets(user_id, bet_ids):
    """Delete bets; a group that loses a line is recomputed, or dissolved when
    a single line is left."""
    gids = {b["group_id"] for b in (db.get_bet(user_id, i) for i in bet_ids) if b and b.get("group_id")}
    db.discard(user_id, bet_ids)
    for gid in gids:
        rebuild_group(user_id, gid)


def restorable(user_id, limit=500):
    """Deleted bets that can come back: not the ones that are stored again
    (re-imported since, or a copy of a bet that is still there)."""
    return [b for b in db.discarded(user_id, limit) if not db.find_existing(user_id, b)]


def restore_bets(user_id, bet_ids):
    """Undo a delete. A bet that exists again in the meantime is left deleted
    (restoring it would count it twice). Restored saved bets rejoin the other
    lines of their match. Returns (restored ids, how many were skipped)."""
    done, skipped = [], 0
    for i in bet_ids:
        b = db.get_bet(user_id, i)
        if not b or b["state"] != "discarded":
            continue
        # two identical bets deleted together are twins, not copies: both return
        if db.find_existing(user_id, b, exclude=done):
            skipped += 1
            continue
        db.restore(user_id, i)
        done.append(i)
    auto_merge(user_id, [i for i in done if db.get_bet(user_id, i)["state"] == "saved"])
    return done, skipped


def hcap_rule(user_id, book):
    """'euro' | 'asian' | None (not known yet: ask)."""
    return db.book_rules(user_id).get(book) or HCAP_PRESETS.get(book) if book else None


def apply_hcap_rule(user_id, b):
    """Read the bet's whole-line handicap as its bookmaker means it. Returns
    the bookmaker's name when it has to be asked first, else None."""
    if not whole_line_handicap(b):
        return None
    book = bet_book(b)
    rule = hcap_rule(user_id, book)
    if rule == "euro":
        to_three_way(b)
    if rule:
        drop_hcap_doubts(b)
    return book if book and not rule else None


def set_hcap_rule(user_id, book, rule):
    """The user's answer for a bookmaker; its stored bets follow it. Returns
    how many bets changed."""
    db.set_book_rule(user_id, book, rule)
    return fix_handicaps(user_id) if rule == "euro" else 0


def unknown_hcap_books(user_id):
    """{bookmaker: a bet's selection} with whole-line handicaps and no rule yet."""
    out = {}
    for b in db.bets_where(user_id, "market_type='ASIAN_HANDICAP' AND state!='discarded'"):
        book = bet_book(b)
        if book and whole_line_handicap(b) and not hcap_rule(user_id, book):
            out.setdefault(book, b.get("selection") or "")
    return out


def fix_handicaps(user_id=None):
    """Stored whole-line handicaps of the bookmakers whose handicap has three
    outcomes: the same correction as when reading them, once (afterwards the
    line is no longer whole). Merged bets they are in are recomputed. Returns
    how many changed."""
    with db.conn() as c:
        users = [user_id] if user_id else [r[0] for r in c.execute("SELECT DISTINCT user_id FROM bets")]
    n = 0
    for u in users:
        groups = set()
        for b in db.bets_where(u, "market_type='ASIAN_HANDICAP' AND state!='discarded'"):
            if whole_line_handicap(b) and hcap_rule(u, bet_book(b)) == "euro":
                to_three_way(b)
                drop_hcap_doubts(b)
                db.update_bet(u, b["id"], line=b["line"], selection=b["selection"], dedup_key=b["dedup_key"],
                              review_reasons=b["review_reasons"], needs_review=b["needs_review"])
                n += 1
                if b.get("group_id"):
                    groups.add(b["group_id"])
        for gid in groups:
            rebuild_group(u, gid)
    return n


def fix_oddshub_away_spreads():
    """OddsHub exports a spread on the away team with the home side's line
    ("away -11.5" for the away team +11.5). Rows imported before that was
    known get their own line back (the export's number stays in market_raw,
    so each is fixed once), and the bookmaker's copy still waiting for a
    tipster is now recognised as OddsHub's. Returns how many were fixed."""
    from .oddshub import TIPSTER
    n = 0
    with db.conn() as c:
        users = [r[0] for r in c.execute("SELECT DISTINCT user_id FROM bets")]
    for u in users:
        rows = db.bets_where(u, "market_type='ASIAN_HANDICAP' AND team_side='away' AND line IS NOT NULL AND "
                                "market_raw LIKE 'Spread · away %' AND batch_id IN "
                                "(SELECT id FROM batches WHERE source='oddshub')")
        tid = None
        for b in rows:
            m = re.search(r"away\s+([-+]?\d+(?:\.\d+)?)\s*$", b["market_raw"] or "")
            if not m or abs(b["line"] - float(m.group(1))) > 1e-9 or b["line"] == 0:
                continue                                   # already its own line
            b["line"] = -b["line"]
            b["selection"] = "%s %+g" % (b.get("away") or "", b["line"])
            b["dedup_key"] = dedup_key(b)
            db.update_bet(u, b["id"], line=b["line"], selection=b["selection"], dedup_key=b["dedup_key"])
            n += 1
            if b["state"] == db.OUTSIDE:
                draft = db.find_unit_twin(u, b, "draft")
                if draft:
                    tid = tid or db.add_tipster(u, TIPSTER)
                    db.save_batch(u, draft["batch_id"], tid, only_bet=draft["id"])
                    db.update_bet(u, draft["id"], oddshub_claimed=1)
    return n


def drop_ticket_copies():
    """Copies of one bet (the same bookmaker reference) stored before uploads
    were de-duplicated by reference, e.g. Betfair texts with every card x4.
    Keeps one (an exported one if any; else a saved one; else the oldest),
    discards the other copies that were never exported, and recomputes the
    merged bets they were part of. Returns how many were discarded."""
    with db.conn() as c:
        dup = c.execute(
            "SELECT user_id, ticket_id FROM bets WHERE state IN ('draft','saved') "
            "AND COALESCE(ticket_id,'')!='' GROUP BY user_id, ticket_id HAVING COUNT(*) > 1").fetchall()
    dropped = 0
    for r in dup:
        rows = db.bets_where(r["user_id"], "state IN ('draft','saved') AND ticket_id=?", (r["ticket_id"],),
                             order="(exported_at IS NULL), (state!='saved'), id")
        extra = [b["id"] for b in rows[1:] if not b.get("exported_at")]
        if extra:
            discard_bets(r["user_id"], extra)
            dropped += len(extra)
    return dropped


def fix_sportsbook_names():
    """OddsHub's 'Betfair Sportsbook' is the same Betfair account as 'Betfair
    ES': bets imported with that name become 'Betfair', so stats and the
    bookmaker filter show one casa. Returns how many were renamed."""
    with db.conn() as c:
        return c.execute("UPDATE bets SET bookmaker='Betfair' "
                         "WHERE LOWER(TRIM(bookmaker)) IN ('betfair sportsbook', 'betfair sportsbook es')").rowcount


def save_found(user_id, tipster_id, ids):
    """Bets a pick explains (picks.late_link) saved with its tipster: those
    waiting, with their slip mates, and those you saved with another tipster."""
    saved = []
    for i in ids:
        b = db.get_bet(user_id, i)
        if b and b["state"] == "saved" and b["tipster_id"] != tipster_id:     # saved by hand with another tipster
            saved += set_tipster(user_id, i, tipster_id)
            continue
        if not b or b["state"] != "draft":
            continue
        legs = [b] + ([o for o in db.bets_where(user_id, "state='draft' AND group_id=?", (b["group_id"],))
                       if o["id"] != b["id"]] if b.get("group_id") else [])
        for leg in legs:
            saved += db.save_batch(user_id, leg["batch_id"], tipster_id, only_bet=leg["id"])
    return saved


def save_drafts(user_id, items):
    """Waiting bets saved, each with its tipster: [(bet id, tipster id)]. Those joined to others
    (same slip, Asian combo) go with them. Returns (ids saved, auto_merge's)."""
    from . import picks
    saved = []
    for i, tid in items:
        b = db.get_bet(user_id, i)
        if not b or b["state"] != "draft":
            continue
        legs = [b] + ([o for o in db.bets_where(user_id, "state='draft' AND group_id=?", (b["group_id"],))
                       if o["id"] != b["id"]] if b.get("group_id") else [])
        for leg in legs:
            saved += db.save_batch(user_id, leg["batch_id"], tid, only_bet=leg["id"])
    picks.stamp(user_id, saved)
    return saved, auto_merge(user_id, saved)


def link_to_pick(user_id, pick_id, bet_id):
    """You say this bet is this pick's (the button of a pick you corrected):
    saved with its tipster and linked to it, whatever the times say."""
    p, b = db.get_pick(user_id, pick_id), db.get_bet(user_id, bet_id)
    if not p or not b or not p.get("tipster_id") or b["state"] not in ("draft", "saved", db.OUTSIDE):
        return []
    tid = p["tipster_id"]
    if b["state"] == db.OUTSIDE:                       # taken for OddsHub's: back to waiting first
        for leg in [b] + ([o for o in db.bets_where(user_id, "group_id=?", (b["group_id"],)) if o["id"] != b["id"]]
                          if b.get("group_id") else []):
            db.update_bet(user_id, leg["id"], state="draft", tipster_id=None, oddshub_claimed=0)
    saved = save_found(user_id, tid, [bet_id]) or ([bet_id] if b["state"] == "saved" and b["tipster_id"] == tid else [])
    for i in saved:
        db.update_bet(user_id, i, pick_id=pick_id, channel=p.get("channel"))
    return saved


def set_tipster(user_id, bet_id, tipster_id):
    """A merged bet has one tipster: changing it on a line changes all lines."""
    b = db.get_bet(user_id, bet_id)
    ids = [l["id"] for l in db.bets_where(user_id, "group_id=?", (b["group_id"],))] if b.get("group_id") else [bet_id]
    for i in ids:
        if db.get_bet(user_id, i).get("tipster_id") != tipster_id:
            db.update_bet(user_id, i, tipster_id=tipster_id, pick_id=None, channel=None)   # the old tipster's pick goes
    db.touch_tipster(tipster_id)
    from . import picks
    picks.stamp(user_id, [i for i in ids if not db.get_bet(user_id, i).get("pick_id")])
    return ids


def bet_edited(user_id, bet_id, fields):
    """After you change a bet's match, date or selection: the teams are read
    again from the match, and its pick, which may no longer be its, is looked
    for again."""
    b = db.get_bet(user_id, bet_id)
    if not b:
        return
    if "event" in fields:
        from .betlogic import split_event
        home, away = split_event(b.get("event") or "")
        db.update_bet(user_id, bet_id, home=home or None, away=away or None)
    if {"event", "placed_at", "selection", "market_raw"} & set(fields) and b.get("pick_id"):
        db.update_bet(user_id, bet_id, pick_id=None, channel=None)
        from . import picks
        picks.stamp(user_id, [bet_id])


def rebuild_group(user_id, group_id):
    """Recompute a group after one of its legs changed (odds, stake...)."""
    legs = db.bets_where(user_id, "group_id=? AND state='saved'", (group_id,))
    if len(legs) >= 2:
        _create(user_id, legs, allow_approx=True, into=group_id)
    else:
        db.ungroup(user_id, group_id, by_user=False)


def suggest_groups(user_id, bet_ids):
    """Exact synthetic lines formed by the just-saved bets together with the
    user's other ungrouped bets on the same match, same tipster, placed within
    GROUP_WINDOW_MIN minutes. Returns [(fit, [legs])], largest sets first."""
    fresh = [b for b in (db.get_bet(user_id, i) for i in bet_ids) if b and _groupable(b)]
    out, used = [], set()
    for anchor in fresh:
        if anchor["id"] in used:
            continue
        t0 = _dt(anchor)
        pool = [b for b in db.bets_where(
                    user_id, "state='saved' AND group_id IS NULL AND tipster_id IS ?",
                    (anchor["tipster_id"],))
                if _groupable(b) and fixture_orientation(anchor, b) == 1
                and axis_of(b) == axis_of(anchor) and b["id"] not in used
                and (t0 is None or _dt(b) is None
                     or abs(_dt(b) - t0) <= timedelta(minutes=GROUP_WINDOW_MIN))]
        if len(pool) < 2:
            continue
        found = None
        for size in range(len(pool), 1, -1):
            for combo in combinations(pool, size):
                if anchor["id"] not in [b["id"] for b in combo]:
                    continue
                f = fit(list(combo))
                if f:
                    found = (f, list(combo))
                    break
            if found:
                break
        if found:
            used.update(b["id"] for b in found[1])
            out.append(found)
    return out


class DifferentMatch(ValueError):
    """The bets don't look like the same match: joined only if the user insists."""


def _maybe_same_match(a, b):
    """Looser than same_match: at least the teams share a word on each side,
    in either order (names in another language, nicknames...)."""
    if same_match(a, b):
        return True
    (ha, aa), (hb, ab) = db._teams(a), db._teams(b)
    if not (ha and aa and hb and ab):
        return False
    return ((db._same_team(ha, hb) and db._same_team(aa, ab))
            or (db._same_team(ha, ab) and db._same_team(aa, hb)))


def make_group(user_id, bet_ids, allow_approx=True, align_tipster=False, force=False):
    """Join bets (and the groups they already belong to) into one bet.
    align_tipster: give every line the tipster of the first bet instead of
    refusing when they differ (the user explicitly picked what to join).
    force: join even if the matches don't look the same (two bookmakers can
    name a fixture in ways no rule recognises; the user knows).
    Returns (group_id, fit, label) or raises ValueError for the user."""
    picked = [db.get_bet(user_id, i) for i in bet_ids]
    if any(l is None for l in picked):
        raise ValueError("Alguna apuesta no existe.")
    legs, seen = [], set()
    for b in picked:
        for l in (db.bets_where(user_id, "group_id=?", (b["group_id"],)) if b.get("group_id") else [b]):
            if l["id"] not in seen:
                seen.add(l["id"])
                legs.append(l)
    if len(legs) < 2:
        raise ValueError("Hacen falta al menos 2 apuestas.")
    if any(l["state"] != "saved" for l in legs):
        raise ValueError("Primero asigna un tipster a todas las apuestas.")
    if len({l["tipster_id"] for l in legs}) != 1:
        if not align_tipster:
            raise ValueError("Las apuestas son de tipsters distintos.")
        for l in legs:
            l["tipster_id"] = picked[0]["tipster_id"]
    if not force:
        odd = next((l for l in legs[1:] if not _maybe_same_match(legs[0], l)), None)
        if odd:
            raise DifferentMatch("No parecen del mismo partido: «%s» y «%s»." % (
                legs[0].get("event") or "?", odd.get("event") or "?"))
    if any(l.get("is_freebet") or l.get("is_parlay") for l in legs):
        raise ValueError("No se pueden unir freebets ni combinadas.")
    if any(not l.get("odds") or not l.get("stake") for l in legs):
        raise ValueError("A alguna apuesta le falta la cuota o el stake.")
    for l in legs:                                     # an explicit join overrides an earlier split
        db.update_bet(user_id, l["id"], tipster_id=l["tipster_id"], no_group=0)
    old = sorted({l["group_id"] for l in legs if l.get("group_id")})
    for gid in old[1:]:
        db.ungroup(user_id, gid, by_user=False)
    gid, f, label, kind = _create(user_id, legs, allow_approx=allow_approx, into=old[0] if old else None)
    return gid, f, label


def join_candidates(user_id, bet_id):
    """Other saved bets on the same match as `bet_id`, one entry per bet as
    it goes to Bet-Analytix: [(kind 'g'|'b', id, label)]."""
    b = db.get_bet(user_id, bet_id)
    if not b or not b.get("event"):
        return []
    out, groups = [], set()
    for o in db.bets_where(user_id, "state='saved' AND id!=?", (bet_id,)):
        if not _maybe_same_match(b, o) or (o.get("group_id") and o["group_id"] == b.get("group_id")):
            continue
        if o.get("group_id"):
            if o["group_id"] not in groups:
                groups.add(o["group_id"])
                g = db.get_group(user_id, o["group_id"])
                out.append(("g", o["group_id"], "🔗 %s @%.2f" % (g["label"], g["odds"])))
        else:
            out.append(("b", o["id"], "#%d %s @%.2f" % (o["id"], o.get("selection") or "?", o["odds"] or 0)))
    return out


def group_status(legs):
    """'pending' until every leg is settled, else the realized profit."""
    if any(l["status"] == "pending" for l in legs):
        return None
    return sum(realized_profit(l) for l in legs)


def missing_odds(user_id):
    """Settled, not yet exported bets that can't be exported because the odds
    (or stake) are unknown — e.g. losing bets from a Winamax history."""
    return [b for b in db.bets_where(user_id, "state='saved' AND status!='pending' AND exported_at IS NULL")
            if not b.get("odds") or not b.get("stake")]


def _export_entries(user_id, mode="new", month=None, tipster_id=None):
    """The rows Bet-Analytix gets, before they are grouped into files:
    [(tipster_id, tipster, month, sort_key, row, bet_ids)] and, per tipster,
    the bets left out because they (or part of their group) are pending.
    mode 'last': what that tipster's last export of the new ones had."""
    bets = db.bets_where(user_id, "state='saved'")
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    for b in bets:
        if b["tipster_id"] not in tips:
            t = db.tipster(b["tipster_id"], user_id)
            tips[b["tipster_id"]] = t["name"] if t else "Sin tipster"

    items, pending = [], {}
    by_group = OrderedDict()
    for b in bets:
        if b.get("group_id"):
            by_group.setdefault(b["group_id"], []).append(b)
            continue
        if b["status"] == "pending":
            pending[b["tipster_id"]] = pending.get(b["tipster_id"], 0) + 1
            continue
        items.append((b, None, [b]))
    for gid, legs in by_group.items():
        if group_status(legs) is None:
            pending[legs[0]["tipster_id"]] = pending.get(legs[0]["tipster_id"], 0) + len(legs)
            continue
        items.append((None, db.get_group(user_id, gid), legs))

    last = {}
    if mode == "last":
        for b in bets:
            if b.get("exported_at"):
                last[b["tipster_id"]] = max(last.get(b["tipster_id"], ""), b["exported_at"])

    out = []
    for single, group, legs in items:
        if any(not l.get("odds") or not l.get("stake") for l in legs):
            continue                                   # see missing_odds(): never export a made-up price
        ref = single or min(legs, key=lambda l: l.get("placed_at") or l["created_at"])
        if tipster_id and ref["tipster_id"] != tipster_id:
            continue
        m = bet_month(ref.get("placed_at"), ref.get("kickoff"), ref["created_at"])
        if mode in ("new", "newmonth") and all(l.get("exported_at") for l in legs):
            continue
        if mode == "last" and not any(l.get("exported_at") and l["exported_at"] == last.get(ref["tipster_id"]) for l in legs):
            continue
        if mode in ("month", "newmonth") and m != month:
            continue
        row = bet_row(single) if single else group_row(group, legs)
        out.append((ref["tipster_id"], tips.get(ref["tipster_id"], "Sin tipster"), m,
                    ref.get("placed_at") or ref["created_at"], row, [l["id"] for l in legs]))
    if tipster_id:
        pending = {k: v for k, v in pending.items() if k == tipster_id}
    return out, pending


def build_exports(user_id, mode="new", month=None, tipster_id=None):
    """CSV files for Bet-Analytix (only that tipster's with `tipster_id`).
    mode: 'new' (settled, not yet exported: one file per tipster) | 'last'
    (each tipster's last export of the new ones, again) | 'all' | 'month'
    (needs month 'YYYY-MM'); these two, one file per tipster and month |
    'newmonth' (the new ones of that month, one file per tipster).
    Returns [(filename, bytes, n_rows, bet_ids)] and the number of bets left
    out because they (or part of their group) are still pending."""
    entries, pending = _export_entries(user_id, mode, month, tipster_id)
    by_tipster = mode in ("new", "last", "newmonth")
    today = now_local().strftime("%Y-%m-%d")
    files = OrderedDict()
    for tid, tname, m, when, row, ids in entries:
        files.setdefault((tname, None if by_tipster else m), []).append((when, row, ids))
    out = []
    for (tname, m), rows in sorted(files.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        rows.sort(key=lambda e: e[0])
        if mode == "new":
            name = "betanalytix_%s_nuevas_%s.csv" % (safe_filename(tname), today)
        elif mode == "last":
            name = "betanalytix_%s_ultima.csv" % safe_filename(tname)
        elif mode == "newmonth":
            name = "betanalytix_%s_%s_nuevas.csv" % (safe_filename(tname), month)
        else:
            name = "betanalytix_%s_%s.csv" % (safe_filename(tname), m or "sin_fecha")
        ids = [i for e in rows for i in e[2]]
        out.append((name, build_csv([e[1] for e in rows]), len(rows), ids))
    return out, sum(pending.values())


def export_status(user_id):
    """For the Exportar box, like the OddsHub one: per tipster, how many
    settled bets are not in Bet-Analytix yet, how many wait for a result,
    and when the last export was. {state: 'ok'|'behind'|'none', new,
    tipsters: [{id, name, new, pending, unpriced, exported, last, last_n}]}"""
    # every exportable row once; the new ones are those with a leg not exported yet
    every, pending = _export_entries(user_id, "all")
    with db.conn() as c:
        done_ids = {r[0] for r in c.execute("SELECT id FROM bets WHERE user_id=? AND state='saved' "
                                            "AND exported_at IS NOT NULL", (user_id,))}
    entries = [e for e in every if not all(i in done_ids for i in e[5])]
    rows = {}

    def row(tid):
        if tid not in rows:
            t = db.tipster(tid, user_id) if tid else None
            rows[tid] = {"id": tid, "name": t["name"] if t else "Sin tipster", "new": 0, "pending": 0,
                         "unpriced": 0, "exported": 0, "last": None, "last_n": 0}
        return rows[tid]

    for tid, tname, *_ in entries:
        row(tid)["new"] += 1
    for tid, n in pending.items():
        row(tid)["pending"] += n
    for b in missing_odds(user_id):
        row(b["tipster_id"])["unpriced"] += 1
    with db.conn() as c:
        done = c.execute("SELECT tipster_id, COUNT(DISTINCT COALESCE('g'||group_id, 'b'||id)) AS n, MAX(exported_at) AS last FROM bets "
                         "WHERE user_id=? AND state='saved' AND exported_at IS NOT NULL GROUP BY tipster_id",
                         (user_id,)).fetchall()
        for d in done:
            r = row(d["tipster_id"])
            r["exported"], r["last"] = d["n"], d["last"]
            r["last_n"] = c.execute("SELECT COUNT(DISTINCT COALESCE('g'||group_id, 'b'||id)) AS n FROM bets WHERE user_id=? AND state='saved' "
                                    "AND tipster_id IS ? AND exported_at=?",
                                    (user_id, d["tipster_id"], d["last"])).fetchone()["n"]
    tips = sorted(rows.values(), key=lambda r: (-r["new"], r["name"].lower()))
    new = sum(r["new"] for r in tips)
    exported = sum(r["exported"] for r in tips)
    # per month (newest first), as the extension shows them: how many in all
    # and how many new, for everyone and per tipster ({tipster id: [all, new]})
    fresh = {tuple(e[5]) for e in entries}
    months = OrderedDict()
    for tid, tname, m, when, row_, ids in sorted(every, key=lambda e: e[2] or "", reverse=True):
        x = months.setdefault(m or "", {"month": m, "n": 0, "new": 0, "by": {}})
        isnew = tuple(ids) in fresh
        x["n"] += 1
        x["new"] += isnew
        by = x["by"].setdefault(str(tid or 0), [0, 0])
        by[0] += 1
        by[1] += isnew
    return {"state": "behind" if new else ("ok" if exported or tips else "none"), "new": new, "tipsters": tips,
            "months": [x for x in months.values() if x["month"]]}


def unsave(user_id, batch_id, tipster_id):
    """Undo a save: the bets of `batch_id` given `tipster_id` (not exported
    yet) go back to drafts without tipster, pick or merge; the merged bets
    they were in are recomputed with the lines left. Returns their ids."""
    return unsave_ids(user_id, [b["id"] for b in db.unsave_rows(user_id, batch_id, tipster_id)])


def unsave_ids(user_id, ids):
    """Those saved (or OddsHub-remembered) bets back to drafts; exported ones stay."""
    rows = [b for b in (db.get_bet(user_id, i) for i in ids)
            if b and b["state"] in ("saved", db.OUTSIDE) and not b.get("exported_at")]
    ids = [b["id"] for b in rows]
    if not ids:
        return []
    groups = {b["group_id"] for b in rows if b.get("group_id")}
    for i in ids:
        db.update_bet(user_id, i, state="draft", tipster_id=None, pick_id=None, channel=None, group_id=None)
    for gid in groups:
        rebuild_group(user_id, gid)
    return ids
