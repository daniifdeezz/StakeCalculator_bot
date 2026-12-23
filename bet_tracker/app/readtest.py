"""«Probar lectura»: a pasted history read as an upload would read it, but
nothing is saved. What came out, bet by bet, and a plain-text report (the
text, how it was cut, what the AI answered, what the app made of it, and what
the user says is wrong) to hand over so the reading can be tuned."""
import json
import re

from . import extract as ex
from . import rules
from .betlogic import book_from_text, canonical_book, book_from_ticket, clean_extracted
from .config import OPENROUTER_MODEL, now_local

# the references a page prints, to tell a ticket the AI skipped
REFS = (
    re.compile(r"(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\s*:?\s*(\d{5,})", re.I),        # Retabet
    re.compile(r"\bID\s+del\s+cup[oó]n\s*:?\s*(\d{5,})", re.I),                # Paf
    re.compile(r"\bC[oó]digo\s+de\s+la\s+hoja\s+de\s+apuesta\s+([A-Z0-9]{8,})", re.I),   # PokerStars
    re.compile(r"\bPIN:\s*(\d{10,})"),                                            # Luckia
    re.compile(r"\b(?:ID de la|N[úu]mero de) apuesta:\s*(\d{6,})", re.I),        # Sportium, Versus
    re.compile(r"\bO/\d{6,}/\d+\b"),                                            # Betfair
    re.compile(r"\b[A-Z0-9]{8}\s*/\s*\d{8,12}\b"),                              # Winamax
)
SHOWN = ("ticket_id", "bookmaker", "placed_at", "kickoff", "sport", "competition", "event", "market_raw",
         "market_type", "selection", "team_side", "line", "home_handicap", "odds", "stake", "status",
         "payout", "is_live", "is_freebet", "is_parlay", "doubts", "review_reasons")


def refs_in(text):
    out = []
    for rx in REFS:
        for m in rx.finditer(text or ""):
            r = re.sub(r"\s+", " ", m.group(1) if rx.groups else m.group(0)).strip()
            if r not in out:
                out.append(r)
    return out


def _same_ref(a, b):
    a, b = (a or "").strip().upper(), (b or "").strip().upper()
    if re.search(r"[A-Z]", a) or re.search(r"[A-Z]", b):
        return a == b != ""                            # PokerStars "ES01FQJH3I6HZNKUAO5S"
    return re.sub(r"\D", "", a) == re.sub(r"\D", "", b) != ""


async def run(text, note=""):
    from .service import casa_written, fill_missing_events, fix_printed_side, printed_placed, printed_sides, split_by_bookmaker
    now = now_local()
    parts, raw = [], []
    for k, (book, part) in enumerate(split_by_bookmaker(text)):
        if not part.strip():
            continue
        if not book:
            book, part = casa_written(part)
        book = book or book_from_text(part)
        got, failed = await ex.extract(text=part, note=note)
        rules_n = sum(1 for r in got if r.get("_rule"))
        chunks = ex.chunk_text(rules.read(part)[1] if rules_n else part)
        for r in got:
            r["_part"] = len(parts)
            if book:
                r["_book"] = book
        raw += got
        parts.append({"book": book, "chunks": [{"chars": len(c), "first": c.splitlines()[0][:80]} for c in chunks],
                      "failed": failed, "rules": rules_n})
    cleaned = fill_missing_events([(r.get("_src"), clean_extracted(r, now=now)) for r in raw])
    placed = printed_placed(text)
    sides = printed_sides(text)
    bets = []
    for b, r in zip(cleaned, raw):
        b["bookmaker"] = r.get("_book") or canonical_book(r.get("bookmaker")) or book_from_ticket(b["ticket_id"])
        when = next((v for k, v in placed.items() if b["ticket_id"] and _same_ref(k, b["ticket_id"])), None)
        if when:
            b["placed_at"] = when
        fix_printed_side(b, sides)
        ai = {k: v for k, v in r.items() if not k.startswith("_") and v not in (None, "", [], False)}
        bets.append({"app": {k: b.get(k) for k in SHOWN}, "ai": ai, "rule": bool(r.get("_rule")), "chunk": (r.get("_src") or ("txt", 0))[1],
                     "part": r.get("_part", 0)})
    refs = refs_in(text)
    read = [b["app"]["ticket_id"] for b in bets]
    missing = [x for x in refs if not any(_same_ref(x, y) for y in read)]
    counts = {}
    for y in read:
        if y:
            counts[y] = counts.get(y, 0) + 1
    return {"model": OPENROUTER_MODEL, "at": now.strftime("%Y-%m-%d %H:%M"), "parts": parts, "bets": bets,
            "refs": len(refs), "missing": missing, "repeated": [y for y, n in counts.items() if n > 1]}


def report(res, text, note="", wrong=(), comment=""):
    """The report to hand over, as plain text."""
    wrong = set(wrong or ())
    out = ["=== BetTracker · prueba de lectura ===",
           "Fecha: %s · Modelo: %s" % (res.get("at"), res.get("model"))]
    for i, p in enumerate(res.get("parts", [])):
        out.append("Parte %d: casa %s · %d trozo(s)%s" % (i + 1, p.get("book") or "¿?", len(p["chunks"]),
                                                         " · %d fallido(s)" % p["failed"] if p.get("failed") else ""))
        if p.get("rules"):
            out.append("  %d leída(s) con reglas, sin IA" % p["rules"])
        for n, c in enumerate(p["chunks"]):
            out.append("  trozo %d (%d caracteres) empieza: %s" % (n + 1, c["chars"], c["first"]))
    out.append("Referencias en el texto: %d · apuestas leídas: %d" % (res.get("refs", 0), len(res.get("bets", []))))
    if res.get("missing"):
        out.append("SIN LEER: " + ", ".join(res["missing"]))
    if res.get("repeated"):
        out.append("REPETIDAS: " + ", ".join(res["repeated"]))
    if note:
        out.append("Nota: " + note)
    if comment:
        out += ["", "Lo que está mal, según el usuario:", comment.strip()]
    out += ["", "--- Apuestas (✗ = marcada como mal) ---"]
    for i, b in enumerate(res.get("bets", [])):
        a = b["app"]
        out.append("%s #%d [%s] %s" % ("✗" if i in wrong else "·", i + 1, "regla" if b.get("rule") else "trozo %d" % (b["chunk"] + 1),
                                            json.dumps({k: v for k, v in a.items() if v not in (None, "", 0) or k in ("odds", "stake", "payout")},
                                                       ensure_ascii=False)))
        out.append("    %s: " % ("regla" if b.get("rule") else "IA") + json.dumps(b["ai"], ensure_ascii=False))
    out += ["", "--- Texto pegado ---", text.strip()[:40000], "=== fin ==="]
    return "\n".join(out)
