"""One-off repairs of data stored by older code, run at startup.

Each runs once per database and is remembered in `settings` (user 0), so a
restart or a deploy doesn't go over every bet again. To run one again (its
logic, or the matching it relies on, changed and old rows need the new
rule), raise its version."""

import logging

from . import db

log = logging.getLogger("bettracker")

GLOBAL = 0                     # settings row not tied to a user


def _repairs():
    from . import picks, service
    # (name, version, function, what its count means in the log)
    return (
        ("divergence_lines", 1, picks.repair_divergence, None),
        ("betalert_refs", 1, picks.drop_betalert_refs, "BetAlert reference lines no longer kept as picks"),
        ("wrong_pick_links", 1, picks.unlink_wrong_picks, "Saved bets unlinked from a pick of another market"),
        ("double_chance_labels", 1, service.relabel_double_chances, "Merged double chances relabelled"),
        ("oddshub_away_spreads", 1, service.fix_oddshub_away_spreads, "OddsHub away spreads given their own line"),
        ("euro_handicaps", 1, service.fix_handicaps, "Betfair handicaps moved to their Asian line (-1 -> -1.5)"),
        ("ticket_copies", 1, service.drop_ticket_copies, "Copies of bets already stored (same reference) discarded"),
        ("sportsbook_names", 1, service.fix_sportsbook_names, "Bets of 'Betfair Sportsbook' renamed 'Betfair'"),
    )


def run():
    """The repairs not run yet on this database (or with an older version).
    Returns the names run."""
    ran = []
    for name, version, fn, what in _repairs():
        key = "repair:" + name
        if db.setting(GLOBAL, key) == str(version):
            continue
        n = fn()
        if n and what:
            log.info("%s: %s", what, n)
        db.set_setting(GLOBAL, key, str(version))
        ran.append(name)
    return ran
