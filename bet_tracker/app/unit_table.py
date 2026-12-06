"""The value of OddsHub's unit over time, as the extension copies it
(«Casas y saldos» → «Valor de la unidad por fechas» → «📋 Copiar para
BetTracker»): the only source of it here, nothing is guessed.

    BETTRACKER_UNIDAD
    (Valor de la unidad de OddsHub, copiado de la extensión el 2026-12-06 10:00)
    2026-11-10 00:00 = 5
    2026-11-21 08:00 = 6

Each line: from that minute (local time), one unit is that many euros. Read
strictly: a line that doesn't fit stops it, nothing is half saved."""

import json
import re
from datetime import datetime

HEADER = "BETTRACKER_UNIDAD"
LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*=\s*(\d+(?:[.,]\d+)?)\s*(?:€|eur)?$", re.I)
KEY = "oddshub_unit"


def looks_like(text):
    first = next((l.strip() for l in (text or "").splitlines() if l.strip()), "")
    return first.upper() == HEADER


def parse(text):
    """[(from 'YYYY-MM-DD HH:MM', euros)], oldest first; ValueError says what is wrong."""
    out = []
    for raw in (text or "").splitlines()[1:]:
        line = raw.strip()
        if not line or (line.startswith("(") and line.endswith(")")):
            continue
        m = LINE.match(line)
        if not m:
            raise ValueError("no entiendo la línea «%s»" % line[:60])
        try:
            datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
        except ValueError:
            raise ValueError("la fecha de «%s» no existe" % line[:60])
        v = float(m.group(2).replace(",", "."))
        if not 0 < v < 100000:
            raise ValueError("el valor de «%s» no vale" % line[:60])
        out.append((m.group(1), v))
    if not out:
        raise ValueError("no trae ningún valor")
    out.sort()
    if len({f for f, _ in out}) != len(out):
        raise ValueError("hay dos valores para la misma fecha")
    return out


def load(user_id):
    from . import db
    v = db.setting(user_id, KEY)
    if not v:
        return []
    try:
        return [(str(f), float(x)) for f, x in json.loads(v)]
    except (ValueError, TypeError):
        return []


def save(user_id, steps):
    from . import db
    db.set_setting(user_id, KEY, json.dumps(steps))


def unit_at(steps, date):
    """Euros of one unit at `date` ('YYYY-MM-DD HH:MM'): the value in force
    then, as the extension's unitAt (before the first date, the first value)."""
    v = steps[0][1] if steps else None
    for f, x in steps:
        if f <= (date or ""):
            v = x
    return v
