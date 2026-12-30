"""Rough edge of a line taken on a BetAlert line alert.

BetAlert's line alerts give Pinnacle's line: a divergence ("Total Over (4.25)
Bet365 / Pinnacle (5.25)") or a drop ("Home spread from -6.50 to -9.50", the
new line). Pinnacle's line is taken as the fair one (50/50), a distribution of
the total (or the margin) is fitted to it, and the line you took ("over 3.5
@1.6") is priced on it:

- goals (football, hockey): Poisson for totals, two Poissons (Skellam) for
  handicaps;
- points (basketball and anything with big lines): normal, sd ~ 1.2·√total for
  totals and ~0.85·√total for spreads. Live, only what is still to be scored
  counts: the score is read from the alert (and the clock, for spreads).

Asian lines are settled as such: whole lines push, quarter lines are half on
each neighbour. It is an estimate ("más o menos"), not a price."""
import math
import re

NUM = r"[-+]?\d+(?:[.,]\d+)?"


def _f(s):
    return float(s.replace(",", "."))


def _fmt(x):
    return ("%+.2f" % x).rstrip("0").rstrip(".") if x else "0"


def _line(x):
    return ("%.2f" % x).rstrip("0").rstrip(".")


# ── the alert ────────────────────────────────────────────────────────────

GOALS = ("football", "hockey")


def _sport(text, line):
    t = text.lower()
    if "⚽" in text or re.search(r"\bfootball|soccer|f[uú]tbol", t):
        return "football"
    if "🏒" in text or "hockey" in t:
        return "hockey"
    if "🎾" in text or "tennis" in t:
        return "tennis"
    if "🤾" in text or "handball" in t:
        return "handball"
    if "🏀" in text or "basket" in t or re.search(r"\bnba\b|\bwnba\b|\bncaa", t):
        return "basketball"
    return "basketball" if abs(line) >= 40 else "football"


def _side_of(label):
    t = label.lower()
    if re.search(r"\bover\b|\bm[aá]s\b", t):
        side = "over"
    elif re.search(r"\bunder\b|\bmenos\b", t):
        side = "under"
    elif re.search(r"\baway\b|visitante|\bvisit", t):
        side = "away"
    elif re.search(r"\bhome\b|local", t):
        side = "home"
    elif re.search(r"h[aá]ndicap\s*2\b|\bah\s*2\b", t):      # "Handicap 2 (+29.5)": the away team's
        side = "away"
    elif re.search(r"h[aá]ndicap\s*1\b|\bah\s*1\b", t):
        side = "home"
    else:
        side = None
    kind = "total" if side in ("over", "under") or "total" in t else ("spread" if side or re.search(
        r"spread|h[aá]ndicap|\bhdp\b|\bah\b", t) else None)
    team = None
    if kind == "total" and re.search(r"team\s*total|total\s+(?:home|away)|(?:home|away)\s+total", t):
        team = "away" if re.search(r"\baway\b", t) else "home"
    return kind, side, team


def _score(text):
    """(home, away) of a live alert ("Drina 67:58 Promo"); None if none."""
    for row in text.splitlines():
        # "⏱ 1 - 06:00 Skallagrimur 10:3 KV Reykjavik": the clock first, then the score
        row = re.sub(r"[⏰⏱🕐]\s*(?:Q|P)?\d{1,3}\s*(?:[-–·]\s*\d{1,2}:\d{2}|['’])?", " ", row)
        if re.search(r"[⏰⏱🕐]|start|\bvs\b", row, re.I):
            continue
        m = re.search(r"[^\W\d_)]\)?\s+(\d{1,3})\s*[:\-–]\s*(\d{1,3})\s+\(?[^\W\d_]", row)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def _clock(text, sport):
    """Share of the game still to play, from "⏱ 4 - 07:24" (basketball: quarter
    and time left) or "⏱ 67'" (football: minute). None if not live or unread."""
    m = re.search(r"⏱\s*(?:Q|P)?(\d)\s*[-–·]\s*(\d{1,2}):(\d{2})", text)
    if m and sport not in GOALS:
        q, left = int(m.group(1)), int(m.group(2)) + int(m.group(3)) / 60
        qlen = 12 if re.search(r"\bNBA\b", text) else 10
        if q > 4:                                    # overtime
            return max(left, 0.5) / (4 * qlen)
        return max((4 - q) * qlen + left, 0.5) / (4 * qlen)
    m = re.search(r"⏱\s*(\d{1,3})\s*['’]", text)
    if m and sport in GOALS:
        full = 60 if sport == "hockey" else 90
        return max(full - int(m.group(1)), 1) / full
    return None


def alert(text):
    """What a BetAlert line alert says about Pinnacle's line, or None:
    {sport, kind: total|spread, side, team, pin (the line in `side`'s terms),
    soft (the other book's line), live, score, left}."""
    from .picks import _line_alerts
    text = text or ""
    found = _line_alerts(text)
    if found:
        label, soft, pin = found[0]
    else:
        m = re.search(r"((?:team\s+total\s+)?(?:home|away|total)?\s*(?:total|spread|h[aá]ndicap|line)"
                      r"(?:\s+(?:home|away|over|under))?)\s+from\s+(" + NUM + r")\s+to\s+(" + NUM + r")", text, re.I)
        if not m:
            return None
        label, soft, pin = m.group(1), _f(m.group(2)), _f(m.group(3))
    kind, side, team = _side_of(label)
    if not kind:
        return None
    if kind == "total" and not side:
        side = "over"
    if kind == "spread" and not side:
        side = "home"
    sport = _sport(text, pin)
    # live: the clock or a LIVE channel. The red dot isn't live: the channel marks the alert
    # red when the difference is gone ("🔴⚽️ … ⏰ starts in 1m" is a closed prematch one)
    live = bool(re.search(r"⏱|\blive\b", text, re.I))
    a = {"sport": sport, "kind": kind, "nba": bool(re.search(r"\bNBA\b", text)), "side": side, "team": team, "pin": pin,
         "soft": soft, "live": live, "score": _score(text) if live else None,
         "left": _clock(text, sport) if live else None}
    spec = stored_pin(text)                          # Pinnacle moved since: the line you sent last
    return (_pinned(a, spec) if spec else None) or a


# ── Pinnacle's line, sent again when it moves ───────────────────────────

PIN_WORD = re.compile(r"\bpin(?:nacle|ny)?\b", re.I)
STORED = "📌 Pinnacle:"


def mentions_pin(text):
    return bool(PIN_WORD.search(text or ""))


def pin_update(text):
    """(spec, rest) of a message with Pinnacle's line: "pin -10.5 1.95",
    "pinnacle -10.5", "Pinnacle (-10.5) @1.95", "pinny se ha movido a -10.5";
    spec = (side, line, odds), rest = the message without it (maybe what you
    took). (None, text) if no line or odds are read after the word."""
    text = text or ""
    m = PIN.search(text.replace(",", ".")) if text else None
    spec = _pin_spec(m) if m and (m.group("line") or m.group("odds")) else None
    if spec:
        return spec, " ".join((text[:m.start()] + " " + text[m.end():]).split())
    w = PIN_WORD.search(text)
    if not w:
        return None, text
    seg = text[w.end():].replace(",", ".").lower()
    side = next((SIDES[x] for x in re.findall(r"[a-zá]+", seg) if x in SIDES and x not in ("o", "u", "a")), None)
    so = re.search(r"\b([ou])\s*(\d)", seg)
    side = side or (("over" if so.group(1) == "o" else "under") if so else None)
    nums = re.findall(r"(?<![\d.])[-+]?\d+(?:\.\d+)?", seg)
    if not nums:
        return None, text
    if len(nums) >= 2:
        line, odds = _f(nums[0]), _f(nums[1])
    else:
        x = nums[0]
        plain = x[0] not in "+-" and abs(_f(x)) <= 4 and not round(_f(x) * 4) % 2 and not side
        line, odds = (None, _f(x)) if plain else (_f(x), None)
    if odds is not None and not 1.01 <= odds <= 50:
        return None, text
    return (side, line, odds), " ".join(text[:w.start()].split())


def stored_pin(text):
    """The last Pinnacle line saved on a pick (STORED), as a spec, or None."""
    rows = [r for r in (text or "").splitlines() if r.startswith(STORED)]
    if not rows:
        return None
    m = PIN.search(rows[-1][len(STORED) - len("Pinnacle:"):].replace(",", "."))
    return _pin_spec(m) if m else None


def pin_row(a, spec):
    """The line saved on the pick for `spec`, or None if it doesn't fit the
    alert ("pin -1.5" on a total of 159)."""
    b = _pinned(a, spec)
    if not b:
        return None
    side, line, odds = b["pin_shown"]
    return "%s %s %s%s" % (STORED, side, _line(line) if a["kind"] == "total" else _fmt(line),
                           " @%s" % ("%.3f" % odds).rstrip("0").rstrip(".") if odds else "")


def pin_said(a, spec):
    """Pinnacle's line as the bot says it: "Local -10.5 a 1.95"."""
    side, line, odds = _pinned(a, spec)["pin_shown"]
    return "%s %s%s" % (NAMES[side], _line(line) if a["kind"] == "total" else _fmt(line),
                        " a %s" % ("%.3f" % odds).rstrip("0").rstrip(".") if odds else " (50/50)")


def with_pin_row(text, row):
    """The pick's text with `row` as its only saved Pinnacle line."""
    keep = "\n".join(r for r in (text or "").splitlines() if not r.startswith(STORED))
    return (keep[:2000 - len(row) - 1] + "\n" + row).strip()


# ── what you took ────────────────────────────────────────────────────────

WORDS = {"over", "under", "mas", "más", "menos", "de", "o", "u", "home", "away", "local", "visitante", "visit",
         "total", "spread", "handicap", "hándicap", "hdp", "ah", "linea", "línea", "a", "cuota", "@", "x",
         "pin", "pinnacle", "pinny", "fair", "justa", "con", "cogi", "cogí", "pillo", "pille", "pillé", "tengo", "he", "cogido", "pillado", "para", "el", "la",
         "al", "ese", "esa", "este", "esta", "y", "1", "2", "puntos", "goles", "pts"}


# Pinnacle's price, written after "pin": "pin 1.92" (the alert's line),
# "pin o5.5 1.85", "pin 5.5 @1.85", "pin u5.5 a 2.05", "pin -8.5 1.95",
# "pin away +8.5 1.95", or only a line ("pin o5.5", "pin -8.5": 50/50 there)
PIN = re.compile(r"\b(?:pin(?:nacle|ny)?|fair|justa)\s*[:=]?\s*"
                 r"(?P<side>over|under|home|away|local|visitante|m[aá]s(?:\s+de)?|menos(?:\s+de)?|[ou](?=\s*\d))?\s*"
                 r"(?:(?P<line>[-+]?\d+(?:[.,]\d+)?)\s*(?:@|\ba\b|\bx\b|\bcuota\b)?\s*)?"
                 r"(?:@\s*)?(?P<odds>\d+(?:[.,]\d+)?)?(?![\w.,])", re.I)
SIDES = {"over": "over", "o": "over", "más": "over", "mas": "over", "under": "under", "u": "under",
         "menos": "under", "home": "home", "local": "home", "away": "away", "visitante": "away"}


def _pin_spec(m):
    """(side, line, odds) written after "pin" (any of them None), or None."""
    side = SIDES.get((m.group("side") or "").split(" ")[0].lower()) if m.group("side") else None
    line = _f(m.group("line")) if m.group("line") else None
    odds = _f(m.group("odds")) if m.group("odds") else None
    if line is not None and odds is None and side is None and not (
            m.group("line")[0] in "+-" or abs(line) > 4 or round(line * 4) % 2):
        line, odds = None, line                      # "pin 1.92": odds; "pin 5.25", "pin -8.5": a line
    if line is None and odds is None:
        return None
    if odds is not None and not 1.01 <= odds <= 50:
        return None
    return side, line, odds


def without_pin(text):
    """What you took, without Pinnacle's price ("o3.5 @1.6 pin o5.25 1.92" -> "o3.5 @1.6")
    nor the score you sent with it ("14:9 q2 5:00")."""
    return " ".join(now_state(PIN.sub(" ", text or ""))[0].split())


# ── the score when you bet ───────────────────────────────────────────────
# The alert can be some points behind: "away +30.5 @1.80 14:9" says the score
# when you took it (home first, as in the alert), "q2 5:00" / "67'" the clock.
# Pinnacle's line is moved point for point with what was scored since the
# alert: if it went up 4 because 4 points were scored, the edge is the same.

NOW_CLOCK = re.compile(r"(?:⏱\s*)?(?:\b[qp]\s*(?P<q>\d)|\b(?P<q2>\d)\s*[qp]\b|⏱\s*(?P<q3>\d))\s*[-–·]?\s*"
                       r"(?P<mm>\d{1,2}):(?P<ss>\d{2})\b|(?:⏱\s*)?(?<![\d.])(?P<min>\d{1,3})\s*['’]|\bmin(?:uto)?\.?\s*(?P<min2>\d{1,3})\b",
                       re.I)
NOW_SCORE = re.compile(r"(?:\b(?:marcador|score|resultado|va|van)\b\s*:?\s*)?(?:(?<![\d.@+\-])(?P<h>\d{1,3})\s*:\s*(?P<a>\d{1,3})(?![\d.])"
                       r"|(?<![\w.@+\-])(?P<h2>\d{1,3})-(?P<a2>\d{1,3})(?![\w.]))", re.I)


def now_state(text):
    """(text without them, (home, away) or None, clock or None) of what you
    wrote: clock ("q2 5:00" -> ("q", 2, 5.0); "67'" -> ("min", 67)) and score ("14:9", "1-0")."""
    t = text or ""
    clock = None
    m = NOW_CLOCK.search(t)
    if m:
        if m.group("mm"):
            clock = ("q", int(m.group("q") or m.group("q2") or m.group("q3")), int(m.group("mm")) + int(m.group("ss")) / 60)
        else:
            clock = ("min", int(m.group("min") or m.group("min2")))
        t = t[:m.start()] + " " + t[m.end():]
    score = None
    m = NOW_SCORE.search(t)
    if m:
        score = (int(m.group("h") or m.group("h2")), int(m.group("a") or m.group("a2")))
        t = t[:m.start()] + " " + t[m.end():]
    return " ".join(t.split()), score, clock


def _left_now(a, clock):
    if not clock:
        return None
    fake = ("⏱ %d - %d:%02d" % (clock[1], int(clock[2]), round(clock[2] % 1 * 60)) if clock[0] == "q"
            else "⏱ %d'" % clock[1]) + (" NBA" if a.get("nba") else "")
    return _clock(fake, a["sport"])


def _moved(a, score, clock):
    """The alert at the score you sent: Pinnacle's line moved by what was scored since."""
    s0 = a.get("score") or (0, 0)
    if a["kind"] == "total":
        done = (lambda s: s[0] if a.get("team") == "home" else s[1] if a.get("team") == "away" else s[0] + s[1])
        delta = done(score) - done(s0)
        pin = a["pin"] + delta
    else:
        delta = (score[0] - score[1]) - (s0[0] - s0[1])           # the home margin's change
        pin = a["pin"] - delta if a["side"] == "home" else a["pin"] + delta
    left = _left_now(a, clock)
    if left is None:
        left = a.get("left")
    return dict(a, pin=pin, score=score, left=left, live=True,
                moved={"from": a.get("score"), "to": score, "delta": delta,
                       "shown0": a["pin_shown"][1] if a.get("pin_shown") else a["pin"]},
                pin_shown=(a["pin_shown"][0], a["pin_shown"][1] + (pin - a["pin"]) * (
                    1 if a["kind"] == "total" or a["pin_shown"][0] == a["side"] else -1), a["pin_shown"][2])
                if a.get("pin_shown") else None)


def _pinned(a, spec):
    """The alert with Pinnacle's line and odds you wrote, in the alert's side's
    terms: "pin u5.5 2.05" on a Total Over alert is over 5.5 at 1/(1-1/2.05)."""
    side, line, odds = spec
    if side and (side in ("over", "under")) != (a["kind"] == "total"):
        return None
    if line is not None and side is None and a["kind"] == "spread" and line and a["pin"] and (line > 0) != (a["pin"] > 0):
        side = "away" if a["side"] == "home" else "home"
    side = side or a["side"]
    if line is None:
        line = a["pin"] if side == a["side"] or a["kind"] == "total" else -a["pin"]
    if a["kind"] == "total" and (line < 0 or a["pin"] > 2 and not a["pin"] / 2 <= line <= a["pin"] * 2):
        return None                                  # not a total of this match ("pin -1.5" on a 5.25)
    if a["kind"] == "spread" and abs((line if side == a["side"] else -line) - a["pin"]) > max(10, abs(a["pin"])):
        return None
    shown = (side, abs(line) if a["kind"] == "total" else line, odds)
    if side != a["side"]:
        line = line if a["kind"] == "total" else -line
        odds = _other(odds) if odds else None
    return dict(a, pin=abs(line) if a["kind"] == "total" else line, pin_odds=odds, pin_shown=shown)


def taken(text, a, strict=False):
    """(side, line, odds, pin_odds, alert) of what you took, written your
    way, on alert `a`: "over 3.5 @1.6", "-7.5 @1.85", "u 156 1.9", "@1.80"
    (the alert's line). "pin 1.92" adds Pinnacle's no-vig odds for the
    alert's side at its line (else None: 50/50); "pin o5.5 1.85" another
    line of Pinnacle's (the alert returned carries it). None if it has no
    odds, or (strict) says more than a line and odds."""
    t = " ".join((text or "").lower().replace(",", ".").split())
    m = PIN.search(t)
    if m:
        spec = _pin_spec(m)
        a = spec and _pinned(a, spec)
        if not a:
            return None
        t = (t[:m.start()] + " " + t[m.end():]).strip()
    pin_odds = a.get("pin_odds")
    odds = None
    m = re.search(r"(?:@|\bcuota:?|\ba\b|\bx)\s*(\d+(?:\.\d+)?)", t)
    if m:
        odds = float(m.group(1))
        t = (t[:m.start()] + " " + t[m.end():]).strip()
    t = re.sub(r"\b([ou])(?=\s*\d)", lambda x: " over " if x.group(1) == "o" else " under ", t)
    t = re.sub(r"\+\s*de\b|\bm[aá]s\s+de\b", " over ", t)
    t = re.sub(r"-\s*de\b|\bmenos\s+de\b", " under ", t)
    nums = re.findall(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w.])", t)
    if odds is None and len(nums) >= 2:
        odds = float(nums[-1])
        cut = t.rfind(nums[-1])
        t = t[:cut] + t[cut + len(nums[-1]):]
        nums = nums[:-1]
    if odds is None or not 1.01 <= odds <= 50:
        return None
    if strict:
        left = [w for w in re.findall(r"[^\s\d.+\-@]+", t) if w not in WORDS]
        if left or len(nums) > 1:
            return None
    side = None
    for w, s in (("over", "over"), ("más", "over"), ("mas", "over"), ("under", "under"), ("menos", "under"),
                 ("home", "home"), ("local", "home"), ("away", "away"), ("visitante", "away"), ("visit", "away")):
        if re.search(r"\b%s\b" % w, t):
            side = s
            break
    line = float(nums[0]) if nums else None
    if side is None and line is not None and a["kind"] == "spread" and a["pin"] and line and (line > 0) != (a["pin"] > 0):
        side = "away" if a["side"] == "home" else "home"     # "+7.5" on a home -9.5 alert: the other side
    side = side or a["side"]
    if (side in ("over", "under")) != (a["kind"] == "total"):
        return None                                  # a total on a spread alert, or the other way round
    if line is None:
        line = a["soft"] if side == a["side"] else -a["soft"] if a["kind"] == "spread" else a["soft"]
    if a["kind"] == "total":
        line = abs(line)
        if a["pin"] > 2 and not a["pin"] / 2 <= line <= a["pin"] * 2:
            return None                              # not a line of this alert ("over 3.5" on a 159)
    elif abs(line - (a["pin"] if side == a["side"] else -a["pin"])) > max(10, abs(a["pin"])):
        return None
    return side, line, odds, pin_odds, a


# ── distributions ────────────────────────────────────────────────────────

def _poisson(lam, top):
    p = [math.exp(-lam)]
    for k in range(1, top + 1):
        p.append(p[-1] * lam / k)
    return p


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _normal(mu, sd):
    lo, hi = int(math.floor(mu - 7 * sd)) - 1, int(math.ceil(mu + 7 * sd)) + 1
    return {n: _norm_cdf((n + 0.5 - mu) / sd) - _norm_cdf((n - 0.5 - mu) / sd) for n in range(lo, hi + 1)}


def _bet(side, line):
    """(sign, offset): the bet wins when sign·X + offset > 0 (X the total, or
    the home margin)."""
    return {"over": (1, -line), "under": (-1, line), "home": (1, line), "away": (-1, line)}[side]


def _halves(off):
    q = round(off * 4) / 4
    return (q - 0.25, q + 0.25) if abs(q * 2 - round(q * 2)) > 1e-9 else (q,)


def settle(pmf, side, line):
    """(win, push, lose) shares of the stake, Asian settlement."""
    sign, off = _bet(side, line)
    parts = _halves(off)
    w = p = l = 0.0
    for o in parts:
        for x, pr in pmf.items():
            v = sign * x + o
            if v > 1e-9:
                w += pr
            elif v < -1e-9:
                l += pr
            else:
                p += pr
    n = len(parts)
    return w / n, p / n, l / n


def _fit(make, side, line, lo, hi, fair=2.0):
    """make(c) -> pmf, with c the parameter that pushes `side` up: the c that
    makes `fair` the fair odds of `side` at `line` (2.0: an even bet)."""
    for _ in range(60):
        mid = (lo + hi) / 2
        w, _p, l = settle(make(mid), side, line)
        lo, hi = (lo, mid) if w * (fair - 1) > l else (mid, hi)
    return make((lo + hi) / 2)


def _other(o):
    """The no-vig odds of the other side."""
    return 1 / (1 - 1 / o) if o and o > 1.0001 else 2.0


GOAL_TOTAL = {"football": 2.6, "hockey": 5.8}
POINTS_K = {"tennis": 1.0, "handball": 0.9}


def model(a):
    """The distribution of X (the total, or the home margin) fitted to
    Pinnacle's line, and a short note on how."""
    sport, kind, pin, side = a["sport"], a["kind"], a["pin"], a["side"]
    score, left = a.get("score"), a.get("left")
    done = 0
    if score and kind == "total":
        done = score[0] if a.get("team") == "home" else score[1] if a.get("team") == "away" else sum(score)
    margin0 = score[0] - score[1] if score else 0
    if sport in GOALS:
        if kind == "total":
            def make(lam):
                return {done + k: pr for k, pr in enumerate(_poisson(lam, 30))}
            pmf = _fit(make, "over", pin, 0.01, 25, a.get("fair", 2.0))
            return pmf, "Poisson de goles" + (" (con el marcador %d-%d)" % score if score else "")
        total = GOAL_TOTAL[sport] * (left if left is not None and score else 1)
        top = 20

        def make(d):
            d = max(min(d, total - 0.02), -(total - 0.02))
            ph, pa = _poisson((total + d) / 2, top), _poisson((total - d) / 2, top)
            out = {}
            for i, x in enumerate(ph):
                for j, y in enumerate(pa):
                    out[margin0 + i - j] = out.get(margin0 + i - j, 0) + x * y
            return out
        pmf = _fit(make, side, pin, -total, total, a.get("fair", 2.0)) if side == "home" else _fit(
            lambda d: make(-d), side, pin, -total, total, a.get("fair", 2.0))
        return pmf, "Poisson de goles (%.1f goles%s)" % (total, " por jugar" if score else "")
    k = POINTS_K.get(sport, 1.2)
    if kind == "total":
        rest = max(pin - done, 1)
        sd = k * math.sqrt(rest)
        pmf = _fit(lambda mu: _normal(mu, sd), "over", pin, done, pin * 2 + 10, a.get("fair", 2.0))
        note = "normal, ±%.0f pts" % sd
        if score:
            note += " (marcador %d:%d: quedan ~%.0f pts según Pinnacle)" % (score[0], score[1], rest)
        return pmf, note
    total = 225 if a.get("nba") else 160
    if score and left is not None:
        played = sum(score)
        total = played / max(1 - left, 0.05) * left
    elif sport in POINTS_K:
        total = {"tennis": 22, "handball": 55}[sport]
    sd = (0.85 if sport not in POINTS_K else 0.7) * math.sqrt(max(total, 1))
    make = lambda mu: _normal(mu, sd)
    pmf = _fit(make, side, pin, -200, 200, a.get("fair", 2.0)) if side == "home" else _fit(
        lambda mu: make(-mu), side, pin, -200, 200, a.get("fair", 2.0))
    note = "normal, margen ±%.0f pts" % sd
    if score and left is not None:
        note += " (marcador %d:%d, quedan ~%.0f pts)" % (score[0], score[1], total)
    elif a.get("live"):
        note += " (no leo el marcador o el reloj: como si fuera previa)"
    return pmf, note


# ── the answer ───────────────────────────────────────────────────────────

TEAM_JUNK = {"kk", "fc", "cf", "cd", "bc", "bk", "sc", "ac", "club", "basket", "basketball", "de", "del", "la", "el"}


def _fold(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()


def teams_of(alert_text):
    """(home, away) of an alert ("Cibona vs Alkar"), or None."""
    for ln in (alert_text or "").splitlines():
        ln = re.sub(r"^[^\w(]+", "", ln.strip())
        m = re.match(r"^(.+?)\s+(?:vs\.?|v|@)\s+(.+?)$", ln, re.I)
        if not m and not re.search(r"\d", ln):
            m = re.match(r"^(.+?)\s+[-–]\s+(.+?)$", ln)
        if not m:                                   # live: "⏱ 3 Beijing Ducks 59:49 Liaoning"
            m = re.search(r"([^\W\d][^\d:]*?)\s+\d{1,3}:\d{1,3}\s+([^\W\d].*)$", ln)
        if m and len(m.group(1)) <= 40 and len(m.group(2)) <= 40:
            return m.group(1), m.group(2)
    return None


def with_sides(alert_text, line_text):
    """"Cibona -16.5 @1.85" -> "home -16.5 @1.85": a team of the alert written
    by its name is its side (the name's other words go)."""
    teams = teams_of(alert_text)
    if not teams:
        return line_text
    t = _fold(line_text)
    for team, side in zip(teams, ("home", "away")):
        words = [w for w in re.findall(r"[a-z0-9]+", _fold(team)) if w not in TEAM_JUNK and len(w) >= 3]
        hit = next((w for w in words if re.search(r"\b%s" % re.escape(w[:max(4, len(w) - 2)]), t)), None)
        if not hit:
            continue
        for w in re.findall(r"[a-z0-9]+", _fold(team)):
            if not re.fullmatch(r"\d+", w):
                t = re.sub(r"\b%s\w*\b" % re.escape(w[:max(4, len(w) - 2)] if len(w) >= 4 else w), " ", t)
        return side + " " + " ".join(w for w in t.split() if w not in TEAM_JUNK)
    return line_text


def estimate(alert_text, line_text, strict=False):
    """{side, line, odds, win, push, lose, fair, ev, pin, note} for what you
    took on this alert, or None if the alert or the line are not read."""
    a = alert(alert_text)
    if not a:
        return None
    line_text = with_sides(alert_text, line_text)
    line_text, now_score, now_clock = now_state(line_text)
    t = taken(line_text, a, strict)
    if not t:
        return None
    side, line, odds, pin_odds, a = t
    if now_score:
        a = _moved(a, now_score, now_clock)
    pin = a["pin"] if side == a["side"] or a["kind"] == "total" else -a["pin"]
    # the fit is on "over" (totals) or on your side (spreads): Pinnacle's odds,
    # given for the alert's side, turned to that side
    fit_side = "over" if a["kind"] == "total" else side
    fair = 2.0 if pin_odds is None else pin_odds if fit_side == a["side"] else _other(pin_odds)
    pmf, note = model(dict(a, side=side, pin=pin, fair=fair))
    w, p, l = settle(pmf, side, line)
    return {"side": side, "line": line, "odds": odds, "win": w, "push": p, "lose": l,
            "fair": 1 + l / w if w > 1e-9 else None, "ev": w * (odds - 1) - l, "pin": pin,
            "kind": a["kind"], "note": note, "pin_odds": pin_odds, "moved": a.get("moved"), "live": bool(a.get("live")),
            "pin_shown": a.get("pin_shown") or (a["side"], a["pin"], pin_odds)}


NAMES = {"over": "Over", "under": "Under", "home": "Local", "away": "Visitante"}


def describe(e):
    """The estimate for the bot (HTML)."""
    what = "%s %s" % (NAMES[e["side"]], _line(e["line"]) if e["kind"] == "total" else _fmt(e["line"]))
    side, pline, podds = e["pin_shown"]
    pin = "%s %s" % (NAMES[side], _line(pline) if e["kind"] == "total" else _fmt(pline))
    mv = e.get("moved")
    if mv:                                       # moved with the score you sent
        was = _line(mv["shown0"]) if e["kind"] == "total" else _fmt(mv["shown0"])
        pin += " (en la alerta %s%s; movida con tu marcador %d:%d)" % (
            was, " con %d:%d" % tuple(mv["from"]) if mv["from"] else ", antes del partido", mv["to"][0], mv["to"][1])
    pin += " a %s (sin margen)" % ("%.3f" % podds).rstrip("0").rstrip(".") if podds else " tomada como justa (50/50)"
    prob = "%.0f%%" % (100 * e["win"])
    if e["push"] > 0.005:
        prob += " (nulo/medio %.0f%%)" % (100 * e["push"])
    fair = "%.2f" % e["fair"] if e["fair"] and e["fair"] < 100 else "—"
    ev = 100 * e["ev"]
    verdict = "✅" if ev >= 2 else "⚠️" if ev > -1 else "❌"
    return ("📐 <b>Ventaja estimada</b>: %s @%s\n"
            "Prob. %s · cuota justa %s · <b>EV %+.1f%%</b> %s\n"
            "<i>Aprox.: línea de Pinnacle %s; %s.</i>"
            % (what, ("%.2f" % e["odds"]).rstrip("0").rstrip("."), prob, fair, ev, verdict, pin, e["note"]))
