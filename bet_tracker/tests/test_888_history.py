from app.books_fresh import SETTLED_FIRST, book_name
from app.extract import chunk_text

CARD = """Simple
1.50
Por encima de (3.5)Total de goles - Por encima/debajo
Importe
10,00 €
Ganada15,00 €
Asentadas: 13:10 16 dic 2026
Id. de la apuesta: 1023448{n:04d}, 11:30 16 dic 2026
Tiffy Army FC contra Ministry of Interior FA,12:00 16 dic 2026"""


def test_888_history_cut_between_cards():
    text = "\n".join(CARD.format(n=n) for n in range(40))
    chunks = chunk_text(text)
    assert len(chunks) > 1
    for c in chunks:
        lines = c.splitlines()
        assert lines[0] == "Simple"
        assert " contra " in lines[-1]          # the match line stays with its card
    assert sum(c.count("Id. de la apuesta") for c in chunks) == 40


def test_888_is_read_by_settlement():
    assert book_name("888sport ES") == "888sport"
    assert "888sport" in SETTLED_FIRST
