from app.extract import chunk_text, split_half


def _card(n, kind="Simple @ 2.10", state="Perdida"):
    return ("%s\n%s\nMás 5,5 Goles\nCantidad apostada\n10,00 €\nDevoluciones\n0,00 €\nShan United %d - Port FC\n"
            "ID de Apuesta\nO/14203801/%07d\nRealizada\n19 de diciembre de 2026 a las 14:%02d\n"
            "Asentadas\n19 de diciembre de 2026 a las 16:%02d" % (state, kind, n, 2900 + n, n % 60, n % 60))


def _whole(chunk):
    """every ticket in the piece complete: from its state line to its «Asentadas» date"""
    lines = chunk.splitlines()
    return lines[0] in ("Perdida", "Ganada") and lines[-1].startswith("19 de diciembre") and lines[-2] == "Asentadas"


def test_betfair_history_is_cut_between_tickets_only():
    """A long Betfair history cut in the footer of a ticket gave an empty bet
    (only «Realizada … 14:05» in the next piece): its dates and reference come
    at the end of the card, so a piece starts at a ticket's state line."""
    cards = [_card(i, "Doble @ 1.58" if i % 7 == 3 else "Simple @ 2.10", "Ganada" if i % 2 else "Perdida") for i in range(30)]
    text = "BETTRACKER_CASA: Betfair\n\n" + "\n\n".join(cards)
    pieces = chunk_text(text)
    assert len(pieces) > 1
    assert all(_whole(p) for p in pieces[1:]) and pieces[0].splitlines()[-2] == "Asentadas"
    assert sum(p.count("ID de Apuesta") for p in pieces) == 30
    a, b = split_half(pieces[1])
    assert _whole(a) and _whole(b)


def test_copier_mark_is_the_only_cut_and_goes_away():
    cards = ["Bet %d\nline\n\n12 dic 2026 18:00\nmore\n\nID de apuesta: %d" % (i, i) for i in range(60)]
    text = "\n\nBETTRACKER_APUESTA\n\n".join(cards)
    pieces = chunk_text(text, size=500)
    assert len(pieces) > 2 and all(p.startswith("Bet ") for p in pieces)
    assert all("BETTRACKER_APUESTA" not in p for p in pieces)
    assert sum(p.count("ID de apuesta") for p in pieces) == 60
    assert chunk_text("Bet 1\nx\n\nBETTRACKER_APUESTA\n\nBet 2\ny") == ["Bet 1\nx\n\nBet 2\ny"]
