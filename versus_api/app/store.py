"""The odds in memory: a full snapshot plus the changes published on top."""

import json
from collections import defaultdict

# Columns kept of each table; "Small" tables carry only the ones that changed.
COLUMNS = {
    "Structure": ("parent_node_id", "node_type_id", "dictionary_id"),
    "Event": ("parent_node_id", "start_date", "participant_home_dictionary_id",
              "participant_away_dictionary_id", "is_displayed", "is_active"),
    "Outright": ("parent_node_id", "start_date", "dictionary_id", "is_displayed", "is_active"),
    "Market": ("parent_node_id", "market_type_id", "dictionary_id", "is_active", "is_displayed", "market_handicap"),
    "Result": ("parent_node_id", "dictionary_id", "handicap_dictionary_id", "odd_map_id"),
}
SPORT, CATEGORY, COMPETITION = 1, 2, 3
# How each sport is written in the site's links
SLUGS = {"Fútbol": "soccer", "Baloncesto": "basketball", "Tenis": "tennis", "Tenis de Mesa": "table_tennis",
         "Balonmano": "handball", "Béisbol": "baseball", "Boxeo": "boxing", "Críquet": "cricket", "Dardos": "darts",
         "Fútbol Americano": "american_football", "Fútbol Australiano": "australian_football",
         "Fútbol Sala": "futsal", "Golf": "golf", "Hockey sobre Hielo": "ice_hockey", "MMA": "martial_arts",
         "Motor": "motorsport", "Rugby League": "rugby_league", "Rugby Union": "rugby_union", "Snooker": "snooker",
         "Vóleibol": "volleyball", "eSports": "esports", "Ciclismo en Ruta": "cycling",
         "Deportes de invierno": "winter_sports"}


class Store:
    def __init__(self):
        self.rows = {t: {} for t in COLUMNS}
        self.words, self.odds, self.market_types, self.live = {}, {}, {}, {}
        self.markets_of, self.results_of = defaultdict(set), defaultdict(set)
        self.updated_at = 0            # epoch seconds, from Versus

    def apply(self, tables, only_new=False):
        """Merge a slice. only_new: never overwrite what we have (an event's
        full slice can be older than the changes already applied)."""
        for name, cols in tables.items():
            base = name[:-5] if name.endswith("Small") else name
            if base in COLUMNS:
                self._merge(base, cols, only_new)
            elif name == "DictionaryEntry":
                self.words.update(zip(cols["id"], cols["value"]))
            elif name == "OddMap":
                self.odds.update(zip(cols["id"], cols["dec"]))
            elif name == "MarketType":
                self.market_types.update(zip(cols["id"], cols["market_type"]))
            elif name == "NodesInPlayDetail":
                for node, data in zip(cols["node_id"], cols["data"]):
                    if not (only_new and node in self.live):
                        self.live[node] = data
            elif name == "RepoContentSlice":
                self.updated_at = max(self.updated_at, *cols["origin_timestamp"])

    def _merge(self, table, cols, only_new):
        rows, wanted = self.rows[table], COLUMNS[table]
        children = {"Market": self.markets_of, "Result": self.results_of}.get(table)
        present = [(i, cols[c]) for i, c in enumerate(wanted) if c in cols]
        for n, node in enumerate(cols["node_id"]):
            row = rows.get(node)
            if row is None:
                row = rows[node] = [None] * len(wanted)
            old_parent = row[0]
            for i, values in present:
                if not only_new or row[i] is None:
                    row[i] = values[n]
            if children is not None and row[0] != old_parent:
                if old_parent is not None:
                    children[old_parent].discard(node)
                children[row[0]].add(node)

    # -- reading ---------------------------------------------------------

    def word(self, i):
        return self.words.get(i, "") if i else ""

    def path(self, node):
        """{node type: (id, name)} from a competition up to its sport."""
        out, seen = {}, set()
        while node in self.rows["Structure"] and node not in seen:
            seen.add(node)
            parent, kind, name = self.rows["Structure"][node]
            out.setdefault(kind, (node, self.word(name)))
            node = parent
        return out

    def live_data(self, node):
        try:
            d = json.loads(self.live.get(node) or "{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def events(self):
        """Every event on sale, matches and outrights, without its markets."""
        for node, r in self.rows["Event"].items():
            if r[4] and r[0] is not None:
                yield self._event(node, r[0], r[1], r[5], self.word(r[2]), self.word(r[3]))
        for node, r in self.rows["Outright"].items():
            if r[3] and r[0] is not None:
                yield self._event(node, r[0], r[1], r[4], None, None, self.word(r[2]))

    def event(self, node):
        for e in ("Event", "Outright"):
            r = self.rows[e].get(node)
            if r and r[0] is not None:
                if e == "Event":
                    return self._event(node, r[0], r[1], r[5], self.word(r[2]), self.word(r[3]))
                return self._event(node, r[0], r[1], r[4], None, None, self.word(r[2]))
        return None

    def _event(self, node, parent, start, active, home, away, name=None):
        path, live = self.path(parent), self.live_data(node)
        in_play = bool(live.get("inPlay"))
        score = live.get("totalScores") or {}
        slug = SLUGS.get(path.get(SPORT, (None, None))[1])
        return {
            "id": node, "tipo": "partido" if name is None else "largo_plazo",
            "nombre": name if name is not None else " - ".join(x for x in (home, away) if x),
            "local": home, "visitante": away,
            "deporte": path.get(SPORT, (None, None))[1], "categoria": path.get(CATEGORY, (None, None))[1],
            "competicion": path.get(COMPETITION, (None, None))[1],
            "competicion_id": path.get(COMPETITION, (None, None))[0],
            "inicio": start, "activo": bool(active), "en_directo": in_play,
            "enlace": f"https://www.versus.es/apuestas/sports/{slug}/events/{node}" if slug and name is None else None,
            "marcador": f"{score.get('home')}-{score.get('away')}" if in_play and score else None,
        }

    def _fill(self, text, home, away):
        return text.replace("{0}", home or "{0}").replace("{1}", away or "{1}")

    def markets(self, event):
        """The markets on sale of an event, each with its selections and odds."""
        home, away, out = event["local"], event["visitante"], []
        for node in sorted(self.markets_of.get(event["id"], ())):
            _, kind, name, active, shown, line = self.rows["Market"][node]
            if not shown:
                continue
            picks = []
            for rid in self.results_of.get(node, ()):
                _, label, handicap, odd = self.rows["Result"][rid]
                # "Más de|+|O|0|": text, sign, code, display order
                parts = (self.word(label) + "||||").split("|")
                dec = self.odds.get(odd) or 0
                order = int(parts[3]) if parts[3].lstrip("-").isdigit() else 0
                # 1.00 or less is how a withdrawn price comes
                picks.append((order, rid, {
                    "id": rid, "seleccion": self._fill(parts[0], home, away),
                    "codigo": None if parts[2].startswith("unknown") else parts[2] or None,
                    "linea": self.word(handicap) or None,
                    "cuota": dec / 1000 if dec > 1000 else None}))
            picks.sort(key=lambda p: p[:2])
            out.append({
                "id": node, "mercado": self._fill(self.word(name), home, away),
                "tipo": self.market_types.get(kind), "linea": line / 4 if line else None,
                "activo": bool(active and event["activo"]), "selecciones": [p[2] for p in picks]})
        return out
