from app import edge

ALERT = "🏀 Croatia A1 Liga\nCibona vs Alkar\nHome spread from -15.00 to -18.00\nstarts in 16m"


def test_team_written_by_name_is_its_side():
    for text in ("Cibona -16.5@1.85", "KK Cibona -16.5 @1.85", "Home -16.5@1.85", "-16.5 @1.85"):
        e = edge.estimate(ALERT, text, True)
        assert e and e["side"] == "home" and e["line"] == -16.5 and abs(e["fair"] - 1.80) < 0.01, text
    e = edge.estimate(ALERT, "alkar +16.5 1.95", True)
    assert e and e["side"] == "away" and e["line"] == 16.5


def test_teams_of_live_alerts():
    assert edge.teams_of("🟢🏀 Divergence LIVE Soft\n⏱ 3 Beijing Ducks 59:49 Liaoning\nTotal Over (179.5) Bet365") == ("Beijing Ducks", "Liaoning")
    assert edge.teams_of("⏱ 1 - 00:00 Reading Rockets 24:24 Hemel Storm") == ("Reading Rockets", "Hemel Storm")
    assert edge.teams_of(ALERT) == ("Cibona", "Alkar")
