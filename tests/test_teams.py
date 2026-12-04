"""Team names: other clubs must never pass for the same one (a bet would get
another match's pick), and the same club written another way must."""

import pytest

from app import picks
from app.matching import same_team

DIFFERENT = [
    ("Atletico MG", "Atletico Madrid"), ("SKA St Petersburg", "Zenit St Petersburg"), ("RB Leipzig", "Lok Leipzig"),
    ("Real Madrid", "Real Madrid Castilla"), ("Barcelona", "Barcelona Atlètic"), ("Ajax", "Jong Ajax"),
    ("Sevilla", "Sevilla Atlético"), ("Inter", "Inter Primavera"), ("Hoffenheim", "Hoffenheim 2"),
    ("Bayern München", "Bayern München Frauen"), ("Barcelona", "Barcelona Femení"), ("Juventus", "Juventus Femminile"),
    ("England", "England U21s"), ("England", "England Under-21"), ("Williams V.", "Williams S."),
    ("Kudermetova V.", "Kudermetova P."), ("B. Dortmund", "Borussia Dortmund II"), ("Austria", "Australia"),
    ("Slovakia", "Slovenia"), ("Porto", "Portsmouth"), ("Celtic", "Celta Vigo"), ("Lille", "Lillestrom"),
    ("Valencia", "Valenciennes"), ("Bayern", "Bayer 04"), ("Inter Milan", "Internacional"), ("Iran", "Iraq"),
    ("Gent", "Genk"), ("Monaco", "Monza"), ("Milan", "Millwall"), ("Torino", "Toronto"), ("Bologna", "Bolton"),
    ("Brest", "Brescia"), ("Paris SG", "Paris FC"), ("Club Brugge", "Cercle Brugge"), ("Kalinskaya A.", "Kalinina A."),
    ("Real Madrid", "Real Sociedad"), ("Manchester United", "Manchester City"), ("Zverev A.", "Zverev M."),
]
SAME = [
    ("C. Alcaraz", "Carlos Alcaraz"), ("Alcaraz C.", "Carlos Alcaraz"), ("A. Zverev", "Alexander Zverev"),
    ("St. Pauli", "Sankt Pauli"), ("St Etienne", "Saint-Étienne"), ("Borussia M'gladbach", "Borussia Mönchengladbach"),
    ("Gladbach", "Borussia Mönchengladbach"), ("PSG", "Paris SG"), ("PSG", "Paris Saint-Germain"),
    ("Köln", "Cologne"), ("Dynamo Kyiv", "Dinamo Kiev"), ("England U21", "England U21s"), ("Wolves", "Wolverhampton"),
    ("Bayern München", "Bayern Munich"), ("Sevilla", "Seville"), ("Atl. Madrid", "Atlético de Madrid"),
    ("Man Utd", "Manchester United"), ("SC Bengaluru", "Sporting Club Bengaluru"), ("Hørsholm", "Horsholm"),
    ("Atleti", "Atlético Madrid"), ("Olympiacos", "Olympiakos"), ("Lyon", "Olympique Lyonnais"),
    ("WSV Broncos", "Wipptal Broncos Weihenstephan"),
]


@pytest.mark.parametrize("x,y", DIFFERENT)
def test_other_teams(x, y):
    assert not same_team(x, y)


@pytest.mark.parametrize("x,y", SAME)
def test_same_team(x, y):
    assert same_team(x, y)


def m(h, a):
    return {"event": "%s vs %s" % (h, a), "home": h, "away": a}


@pytest.mark.parametrize("bet,pick", [
    (m("Man City", "Liverpool"), m("Man United", "Liverpool")),
    (m("Barcelona", "Atlético Madrid"), m("Barcelona", "Real Madrid")),
    (m("Sheffield Wednesday", "Leeds"), m("Sheffield United", "Leeds")),
    (m("Hapoel Tel Aviv", "Beitar"), m("Maccabi Tel Aviv", "Beitar")),
    (m("Alcaraz C.", "Zverev M."), m("Alcaraz C.", "Zverev A.")),
    (m("Ajax", "PSV"), m("Jong Ajax", "Jong PSV")),
    (m("Club Brugge", "Gent"), m("Cercle Brugge", "Genk")),
])
def test_other_matches(bet, pick):
    assert picks.same_fixture(bet, pick) == 0


def test_a_list_names_teams_of_other_matches():
    text = "1. Valencia vs Osasuna más de 9,5 córners\n2. Sevilla vs Betis ambos marcan"
    assert picks.same_fixture(m("Osasuna", "Sevilla"), {"home": "Valencia", "away": "Osasuna", "text": text}) == 0
    assert picks.same_fixture(m("Osasuna", "Sevilla"), {"text": text}) == 0
    assert picks.same_fixture(m("Sevilla", "Betis"), {"text": text}) == 1
    assert picks.same_fixture(m("Inter", "Roma"), {"text": "Partido interesante, vamos a romper la banca"}) == 0


def test_apejes_still_half_alike():
    assert picks.same_fixture(m("Victoria United", "Apejes de Mfou"), m("Victoria Utd Limbe", "APEJES Academy")) == 1


def test_loose_orientation_one_word_with_the_rival_equal():
    from app.matching import loose_orientation
    assert loose_orientation(m("HC Broncos", "EK Zeller Eisbaren"), m("Wipptal Broncos Weihenstephan", "EK Die Zeller Eisbären")) == 1
    assert loose_orientation(m("EK Zeller Eisbaren", "HC Broncos"), m("Wipptal Broncos Weihenstephan", "EK Die Zeller Eisbären")) == -1
    # the rival differs too: not the same match
    assert loose_orientation(m("HC Broncos", "Bolzano"), m("Wipptal Broncos Weihenstephan", "EK Die Zeller Eisbären")) == 0
    # another side of the club is still another team
    assert loose_orientation(m("Ajax", "PSV"), m("Jong Ajax", "PSV")) == 0
