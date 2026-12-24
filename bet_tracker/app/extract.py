"""Reading bets out of screenshots and pasted histories through OpenRouter.

The model only transcribes: it returns structured JSON (schema below) and all
arithmetic happens afterwards in betlogic/equivalence."""

import asyncio
import base64
import json
import logging
import re

import httpx

from . import rules
from .betlogic import MARKET_TYPES, STATUSES, TEAM_SIDES, book_named
from .config import OPENROUTER_API_KEY, OPENROUTER_MODEL, now_local
from .export_betanalytix import SPORTS

log = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TEXT_CHUNK = 3500          # chars of pasted history per request (~10-15 bets)
SPLIT_DEPTH = 3            # a piece the model can't finish is halved up to this many times
CONCURRENCY = 4


class ExtractError(Exception):
    pass


class TooLongError(ExtractError):
    """The answer was cut off or unreadable: retry with less input."""


def _nullable(t):
    return {"type": [t, "null"]}


LEG_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["event", "selection", "odds"],
    "properties": {
        "event": _nullable("string"),
        "selection": {"type": "string"},
        "odds": _nullable("number"),
    },
}

BET_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "ticket_id", "bookmaker", "placed_at", "sport", "competition", "event",
        "home", "away", "kickoff", "is_live", "market_raw", "market_type",
        "selection", "team_side", "line", "home_handicap", "odds", "stake",
        "currency", "is_freebet", "status", "status_raw", "payout", "is_parlay", "legs",
        "confidence", "doubts",
    ],
    "properties": {
        "ticket_id": _nullable("string"),
        "bookmaker": _nullable("string"),
        "placed_at": _nullable("string"),
        "sport": {"type": "string", "enum": SPORTS},
        "competition": _nullable("string"),
        "event": _nullable("string"),
        "home": _nullable("string"),
        "away": _nullable("string"),
        "kickoff": _nullable("string"),
        "is_live": {"type": "boolean"},
        "market_raw": {"type": "string"},
        "market_type": {"type": "string", "enum": list(MARKET_TYPES)},
        "selection": {"type": "string"},
        "team_side": {"type": "string", "enum": list(TEAM_SIDES)},
        "line": _nullable("number"),
        "home_handicap": _nullable("number"),
        "odds": _nullable("number"),
        "stake": _nullable("number"),
        "currency": {"type": "string"},
        "is_freebet": {"type": "boolean"},
        "status": {"type": "string", "enum": list(STATUSES)},
        "status_raw": _nullable("string"),
        "payout": _nullable("number"),
        "is_parlay": {"type": "boolean"},
        "legs": {"type": "array", "items": LEG_SCHEMA},
        "confidence": {"type": "number"},
        "doubts": _nullable("string"),
    },
}

RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["bets"],
    "properties": {"bets": {"type": "array", "items": BET_SCHEMA}},
}

SYSTEM_PROMPT = """You transcribe sports bets from bookmaker screenshots or copied bet histories (mostly Spanish bookmakers) into JSON.

Return every bet slip you can see — two slips with identical content are two bets (the same bet placed twice): return both — and nothing that is not a placed bet (ignore promotions, odds boards not yet bet, balance, menus). If there is no bet, return {"bets": []}. Transcribe; never invent. Use null for anything not visible and lower `confidence` (0-1) when you had to guess.

doubts: null unless you are unsure about something the user must check: odds, stake, payout, status, market/selection/line, or the bet date. Then at most 12 words in Spanish naming the field, e.g. "cuota poco legible", "no sé si el hándicap es europeo o asiático". Missing kickoff, live/pre-match, the ticket reference or the competition are NOT doubts, and neither is a match or date hidden because the bet's details are collapsed: the app fills those in, so don't mention them and don't lower confidence for them.

Collapsed bets (Betfair "Mostrar información de selección") show only the result, "Simple @ odds", the selection, stake and returns. Read them fully anyway: "Más de +158.5" / "Menos de +158.5" -> TOTAL, over/under, line 158.5 (sport and match from the other bets on that match); "Rae Koss -10" -> ASIAN_HANDICAP on Rae Koss, line -10 (team_side home unless you can see that team plays away); "Rae Koss" alone -> MATCH_1X2 for that team.

Fields
- bookmaker: the bookmaker the bet was placed at if its name or logo is shown or written ("b365" -> "Bet365", "wina" -> "Winamax", "pinna" -> "Pinnacle"), else null.
- ticket_id: the bet/ticket reference if shown (e.g. "Ref: 6KRPIBA4 / 2964925619" -> "6KRPIBA4 / 2964925619").
- placed_at (IMPORTANT): the date and time the bet was placed, as printed on the slip — usually in the footer next to the reference ("22:35 - 30 octubre 2026"), or labelled "Fecha de la apuesta" / "Realizada" (Betfair: "Realizada 30 de octubre de 2026 a las 21:48" -> "2026-10-30 21:48"; always keep the time when one is printed). "Asentada(s)" / "Liquidada" is when the bet was settled, NOT when it was placed: never use it for placed_at. Do not use the match date for it unless the slip shows no other date. kickoff: match start if shown (often a date/time above the teams). Both "YYYY-MM-DD HH:MM" (24h), or "YYYY-MM-DD" if no time is shown. Never guess a date: null if none is visible. Month names are Spanish (ene, feb, mar, abr, may, jun, jul, ago, sep/sept, oct, nov, dic). The current date is given in the user message; resolve "hoy", "ayer", weekday names and dates without a year against it.
- event: "Home vs Away" exactly as the teams appear on THAT bet ("Sampaense Basket - Academica" -> "Sampaense Basket vs Academica"); home and away separately too. For tennis etc. use "Player A vs Player B". If a bet's match is not visible (e.g. Betfair's collapsed "Mostrar información de selección"), set event, home, away and competition to null: never copy the match from another bet, even if it looks related — unless the user's note says the bets are on the same match, in which case use that match for all of them.
- sport: one of the enum values (English). Football = soccer.
- market_raw: the market and selection text exactly as printed, e.g. "Hándicap (0:1) - Empate", "Total de goles - Más de 2.5".
- selection: short human label in Spanish, e.g. "Real Madrid (-1) EH", "Empate (Real Madrid -1) EH", "Más de 2.5", "Getafe AH +0.25".
- odds: decimal odds of the slip (convert "2,10" -> 2.10; fractional -> decimal). stake: amount risked. payout: amount returned/paid if settled (gross, stake included) or the cash-out amount. Numbers use a dot as decimal separator, no currency symbols.
- status: pending (abierta/en curso/pendiente), won (ganada/ganado), lost (perdida/perdido), void (nula/reembolsada/anulada/anulado), half_won, half_lost (asian quarter lines settled half), cashout (closed early for money: "Cash Out", "Cashout", "Cash out realizado", "Cerrada con Cash Out", "Retirada", "Vendida", "Cobro anticipado", "Cerrar apuesta" done, Betfair's "Cash Out" tag or "Cobrado con Cash Out"; the amount shown is the payout). A cashed-out bet often still shows the original odds and potential winnings: the status is cashout, payout = the cash-out amount, never the potential return. "Pago anticipado" (bet365 early payout, two goals ahead) is won, not cashout.
- Betfair: "Apuesta retirada" (or "Cash Out") at the top of a card is a cash-out: status cashout, payout = "Devoluciones". The "Ganada"/"Perdida" inside its expanded details is what the selection did, not the bet: not a doubt, don't mention it.
- status_raw: the result word(s) exactly as printed on the slip ("Ganada", "Perdida", "Cash Out", "Cashout 5,96 €"...), null if none is visible.
- is_live: placed in play (directo/en vivo). is_freebet: paid with a free bet / apuesta gratis / bono.
- is_parlay: combinada/múltiple/acumulada with several selections; then fill legs (one per selection) and put the combined odds in odds. market_type of a parlay = OTHER. A "bet builder"/"crea tu apuesta" on one match is also a parlay.

market_type, team_side, line, home_handicap
- MATCH_1X2 (1X2 / resultado final / ganador del partido): team_side home|draw|away.
- DOUBLE_CHANCE: team_side home_draw (1X) | home_away (12) | draw_away (X2).
- DNB (apuesta sin empate / empate no válido): team_side home|away.
- ASIAN_HANDICAP (hándicap asiático, lines like -0.25, -0.75, -1.25, or written "-1,-1.5"): team_side home|away; line = the handicap of the SELECTED team as printed (e.g. Getafe +0.25 -> away, 0.25). "-1,-1.5" -> -1.25.
- EURO_HANDICAP (hándicap europeo / hándicap 3 vías / hándicap with a draw option, e.g. "Hándicap (0:1)"): team_side home|draw|away is the selected outcome AFTER applying the handicap; home_handicap = goals added to the HOME team's score. Examples: "Real Madrid (-1)" -> home_handicap -1; "Getafe (+1)" (Getafe away) -> home_handicap -1; "Hándicap (0:1) Empate" -> home_handicap -1, team_side draw; "Hándicap (1:0) Visitante" -> home_handicap +1, team_side away. line = null.
- TOTAL (más/menos de X goles, x.5 or whole lines) and ASIAN_TOTAL (quarter lines such as 2.25, 2.75 or "2.5,3"): team_side over|under; line = X ("2.5,3" -> 2.75). Use these for match goals only.
- TEAM_TOTAL (goles de un equipo), BTTS (ambos marcan: yes|no), CORRECT_SCORE, PLAYER_PROP (jugador: goleador, tiros, tarjetas...), OUTRIGHT (ganador del torneo), OTHER (corners, cards, anything else): fill line if there is one, team_side other unless obvious.
- A market on part of the match (1ª parte / primera mitad / descanso, 2ª parte, cuarto, periodo, set, mapa, primeros N minutos) is never MATCH_1X2/DNB/TOTAL/ASIAN_*/EURO_HANDICAP: market_type OTHER, team_side and line as usual, and the part kept in market_raw ("1ª parte - Total goles").
- Corners, cards, shots, fouls, offsides, a player's points: never TOTAL/ASIAN_TOTAL. OTHER (PLAYER_PROP for a player), with team_side over/under from Más/Menos and its line.
- TEAM_TOTAL: the selection starts with the team's name ("Goztepe Más de 2.5"); team_side over|under. PLAYER_PROP: the selection starts with the player's name and the stat ("Lamine Yamal 2+ faltas recibidas"); team_side over|under when it says Más/Menos/Over/Under.
- line is never the odds: a number after "@", "Cuota" or in the odds box is the odds; the line is the number in the selection, and the selection shows the same signed number as line.
- Numeric dates are day/month[/year] (01/11/2026 = 1 November).
For non-football sports use the closest type (e.g. tennis match winner -> MATCH_1X2 home/away; game handicap -> ASIAN_HANDICAP; total games -> TOTAL).

Bets typed by hand (the message says so): the user's own words, usually one bet per line, e.g. "Betis over 2.5 a 1.90 10€ en Bet365", "asia lions -2.5 1.85 20 euros winamax", "combi Betis gana + Madrid gana @3.20 10€". Every line with a selection and odds or a stake is a placed bet. A number after "@", "a", "x" or "cuota" is the odds; one with "€", "e", "eur", "euros", "pavos" or after "stake" is the stake; "2u" is 2 units: stake 2, currency "u". A single team written ("Betis over 2.5") goes in home, with event and away null — never invent the rival. "ganada"/"✅", "perdida"/"❌", "nula"/"void", "cashout 15" are the status (payout 15). placed_at only if a day is written ("ayer", "el sábado" -> the last one, "hoy"); an hour alone ("20:45") or "esta noche" is the kickoff. "en vivo"/"live" -> is_live.

Copied text histories (often a whole "Mis apuestas" page pasted from a bookmaker's website, table columns separated by tabs or line breaks) list many bets in a row: return each one with its own date. "ID de la apuesta" / "Ref." is ticket_id. Ignore headers, filters, totals and summary rows ("Total", "Beneficio neto", "Mostrar más"...). The text you get may be one piece of a longer history.
Never guess odds: if the history doesn't show them (Winamax's doesn't), odds = null — the app works them out from the return when it can.
Winamax web history: a row "6KTB7WAW / 2967746184<TAB>01/11/2026 01:30:59<TAB>Simple<TAB>Ganado<TAB>5,00<TAB>12,25" is ticket_id, placed_at, type, status, stake, payout (gross return; empty if lost, void or open); the next line is "Sport - Country - Competition - Home / Away" (sport in Spanish: Fútbol, Baloncesto, Tenis...; competition = "Country - Competition"; event "Home vs Away"); then one "Market : Selection" line, e.g. "Número total de puntos : Más de 222,5" -> TOTAL over 222.5, "Resultado : Flora Tallinn" -> MATCH_1X2, "Ganador : Villars Basket" -> MATCH_1X2 for that team, "Hándicap de puntos (handicap) : Villars Basket -3.5" -> ASIAN_HANDICAP. Several "Market : Selection" lines under one reference (a bet builder, sometimes in French: "Effectue 2 tirs ou plus", "Plus de 5,5") -> is_parlay with one leg per line, market_type OTHER. "Supercuotas ... La Gran Supercuota: Racing de Santander - Real Madrid" is a boosted special on that match: event "Racing de Santander vs Real Madrid", market_type OTHER.
Winamax "Finalizadas" page (one card per bet): "Simple" | result ("Ganada", "Perdida", "Reembolsada"...) | short date "01/11" | home team | home score | away score | away team | market ("Número total de puntos", "Hándicap de puntos (handicap)", "Ganador", "Resultado") | selection ("Más de 191,5", "BK Rapid Wien +28.5") | ODDS ("1,52") | sometimes live numbers like "189" / "191.5" (ignore) | "Importe" stake | "Ganancias" return | "Ref: 6KUBLCMI / 2969427285" (ticket_id) | "18:29 - 1 noviembre 2026" (placed_at). The two numbers between the teams are the final score, never the odds; in esports a time like "10:00" may sit there instead (not a score, not odds). A date written once as a heading (e.g. "30 de octubre") applies to every bet under it until the next heading.
Card variants on that page:
- Odds may be whole numbers ("46", "15", "65"): the number right before "Importe"/"Apuesta Freebets" (or before the market lines of a bet builder) is still the odds.
- Bet builder ("Crea tu apuesta"): after the teams comes the odds, then several lines without a "Market"/"Selection" split ("Realiza 2 o más remates Davide Frattesi", "Número de tiros a puerta Más de 5,5") -> one bet, is_parlay true, one leg per line (market_type OTHER, selection = the line), odds = the card's odds, event = the match.
- "Combinada" with "(2)"/"(3)": each leg has its own date, teams, score, market, selection and odds; "Cuota total 4,54" is the bet's odds -> is_parlay true, one leg per match.
- "Anulado"/"Anulada" with two odds lines ("1,47" then "1,00") and "Anulado 5,00 €" at the end -> status void, odds 1.47 (the first), stake from "Importe", payout = the refunded amount.
- "Reembolsado - Has cancelado esta apuesta" + "Apuesta reembolsada 5,00 €" -> status void, stake 5, payout 5.
- "Cashout" -> status cashout, payout = "Ganancias".
- "Apuesta Freebets 1,00 €" in place of "Importe" -> is_freebet true, stake 1.00.
- "The Walking Bet - Día 6" and similar lines are promotion labels: ignore them (never the stake, market or selection).
- "La Gran Supercuota: Racing de Santander - Real Madrid" (no date/score) -> event "Racing de Santander vs Real Madrid", market_type OTHER, selection = the special ("Real Madrid marca al menos 3 goles"); placed_at from the "Ref" line below.
888sport history (bookmaker "888sport"; one card per bet, as its "Asentadas"/"Abiertas" page copies): "Simple" (or "Combinada": a parlay) | the odds ("1.50") | the selection glued to the market name, no space between them: "Por encima de (3.5)Total de goles - Por encima/debajo" -> TOTAL over 3.5 (selection "Más de 3.5"; "Por debajo de (2.5)" -> under 2.5), "Hangzhou JingweiGanador" -> selection "Hangzhou Jingwei", market "Ganador" (MATCH_1X2 for that team) — the market starts where its capitalised name starts | "Importe" | the stake ("10,00 €") | the result glued to the gross return: "Ganada15,00 €" -> won, payout 15.00; "Perdida" / "Perdida0,00 €" -> lost, payout 0; "Anulada"/"Reembolsada"/"Nula" -> void; "Cerrada"/"Cash out" -> cashout | "Asentadas: 13:10 16 dic 2026" (when it settled: never placed_at) | "Id. de la apuesta: 10234481745, 11:30 16 dic 2026" -> ticket_id "10234481745", placed_at "2026-12-16 11:30" | "Home contra Away,12:00 16 dic 2026" -> event "Home vs Away", kickoff "2026-12-16 12:00". That event line comes LAST, after the "Id." line: it belongs to the card above it, never to the next "Simple".
Retabet history (bookmaker "Retabet"; one card per ticket): state ("Premiado" = won, "No premiado" = lost, "Activo"/"Pendiente"/"En juego" = pending, "Anulado"/"Nulo"/"Devuelto" = void, "Cobrado"/"Cash out" = cashout) | date and time the ticket was placed ("05/12/2026 - 15:56" -> placed_at "2026-12-05 15:56") | "Nº de boleto: 742669873" (ticket_id "742669873") | sport and league ("BALONCESTO > SEGUNDA FEB": sport Basketball, competition "Segunda FEB") | the match's date ("05/12/2026 - 19:14" -> kickoff, never placed_at) | "Home - Away" (event "Home vs Away") | "Market: selection" | "Resultado: ..." | "Cuota: 1,65" (odds) | "Importe apostado 14,00 €" (stake) | "Ganancia 23,10 €" (payout: gross return, stake included). "Resultado:" is what happened in the match (or the winning selection), NOT the bet's selection: never use it for selection, line or status. The selection is ONLY the "Market: selection" line above it: "Más/menos goles: + de 2,5" / "Resultado: - de 2,5" / "No premiado" is OVER 2.5 (selection "Más de 2.5", team_side over), lost — never "Menos". "+ de" is always Más (over), "- de" always Menos (under). A "LIVE" tag next to the sport -> is_live. "Ganancia máxima" (on lost or pending tickets) is only the potential return: payout 0 if lost, null if pending. Markets: "Ganador partido: 1" / "1-X-2: 1" -> MATCH_1X2 home ("X" draw, "2" away); "Más/menos goles: - de 51,5" -> TOTAL under 51.5 ("+ de" = over; also for handball/basketball points); "Hándicap: Busan Bnk Sum (-3,5)" -> ASIAN_HANDICAP on that team, line -3.5 (team_side from where it plays in "Home - Away"); "Doble oportunidad: 1X" -> DOUBLE_CHANCE home_draw. Several matches under one ticket -> is_parlay with one leg each.
PokerStars history (bookmaker "PokerStars"; one ticket per bet, as the extension copies it): "Apuesta total: 10,91€" / "Ganancia: 19,63€" (or "No has ganado") / "Ver detalle" / "Individual" / "05/12/2026 12:28:11" / "Has ganado 19,63€" (won) or "No has ganado" (lost) / competition ("Premier League") / an event number ("4995545": ignore) / home team / away team / kickoff ("5/12 16:00" -> kickoff, year from the placed date) / two numbers, the final score (never odds) / the MARKET line / the SELECTION line with, in brackets, the price when it was added ("MÁS DE (1.80)": not the odds) / sometimes "Informe: MENOS DE" — the market's RESULT, what happened, NEVER the bet: never use it for selection, side or status / "Cuota: 1.79" (the odds: always this one) / "Apuesta Total: 10,91€" (stake) / "Ganancia: 19,63€" (payout, gross) or "Ganancia potencial: 24,50€" (lost: payout 0) / "Código de la hoja de apuesta ES01FQJH3I6HZNKUAO5S" (ticket_id "ES01FQJH3I6HZNKUAO5S") / "Fecha de venta 05/12/2026 - 12:28:11" (placed_at "2026-12-05 12:28"). "Fecha de caducidad" is not a date of the bet. market_raw is the MARKET line alone, as printed (not the selection). These are normal on every PokerStars ticket and never a doubt: the bracket price differing from "Cuota:", an "Informe:" that disagrees with the selection, "Ver detalle", "Número de cuenta". Leave doubts empty unless something really is missing or contradictory. The line of an over/under is in the MARKET line, the side in the selection line:
- "MÁS/MENOS DE 2.5" + "MÁS DE (1.65)" -> TOTAL over 2.5, selection "Más de 2.5" (match goals).
- "MENOS/MÁS DE 1.5 - EQUIPO 2" + "MÁS DE (2.30)" -> TEAM_TOTAL of the away team, over 1.5, selection "<away team> Más de 1.5" (EQUIPO 1 = home, EQUIPO 2 = away).
- "EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)" + "MÁS DE (1.80)" -> card points of the away team: market_type OTHER, team_side over, line 2.5, selection "<away team> Más de 2.5 tarjetas", market_raw the market line as printed. Without "EQUIPO n:" it is the match's card points: selection "Más de 4.5 tarjetas".
- "MÁS/MENOS DE 10.5 CÓRNERES" / "MENOS/MÁS DE 4.5 CÓRNERES - EQUIPO 1" + "MÁS DE (2.40)" -> OTHER, over, line 10.5 / 4.5 ("<home team> Más de 4.5 córners").
- "RESULTADO DEL PARTIDO" / "GANADOR - RESULTADO" + "2 (3.60)" -> MATCH_1X2 away ("1" home, "X" draw, "2" away); "ENFRENTAMIENTO DIRECTO" + "1 (3.50)" -> MATCH_1X2 home.
- "SIMEONE GIULIANO O SU SUSTITUTO RECIBEN UNA TARJETA" + "SÍ (5.00)" -> PLAYER_PROP, selection "Giuliano Simeone recibe tarjeta: Sí".
Luckia history (bookmaker "Luckia"; the extension copies each ticket's window; older copies have its card closed before it — ONE bet, read it once, from the window): "Volver" (the window's back button: ignore) / "SIMPLE" (or "COMBINADA": a parlay) / "04/12/2026 12:48" (placed_at "2026-12-04 12:48") / "PERDIDA" lost, "GANADA" won, "ANULADA"/"NULA" void, "PENDIENTE" pending, "CERRADA"/"CASH OUT" cashout / the match "Dyn. Altai Barnaul - Ryazan" (home - away) / the SELECTION, then the odds: "1" / "2,40" ("1" home, "X" draw, "2" away, or the selection's own words: "Más de 2.5", a team, a player) / the market "Hándicap -0.5" / competition, kickoff time and day: "Rusia Vhl - 13:00 - 04/12/2026" (competition "Rusia Vhl", kickoff "2026-12-04 13:00"; the sport from the competition and teams: VHL/KHL/NHL ice hockey; Euroliga, Eurocup, Eurocup (F), ACB, NBA, "Estados Unidos Ncaa" basketball; "Ehf Liga De Campeones", Bundesliga of handball clubs (Dormagen, Eintracht Hagen) handball; "Hándicap puntos" is never football) / "Ver resultado" (ignore) / "PIN: 1503024922154" (ticket_id "1503024922154") / "Cuota total: 2,40" (odds) / "Importe apostado: 14,00 €" (stake) / "Ganancias totales: 0,00 €" (payout, gross; 0 when lost). In the closed card the same bet is "Dyn. Altai Barnaul - Ryazan | Hándicap -0.5" with "Apostado" / "Ganancias": not another bet. Markets:
- "Hándicap -0.5" + "1" -> ASIAN_HANDICAP, the home team -0.5 (home_handicap -0.5); + "2" -> the away team -0.5 (home_handicap +0.5): the line printed is the chosen side's. "Hándicap puntos -1.5 (incl. prórroga)" + "1" -> home -1.5; "Hándicap puntos 35.5 (incl. prórroga)" + "2" -> the away team +35.5 (home_handicap -35.5).
- Two tickets alike in everything but the PIN are two bets (placed twice): read both.
- "Ganador sin empate" + "1"/"2" -> DNB home/away. "1X2" / "Ganador del partido" + "1"/"X"/"2" -> MATCH_1X2 ("Ganador del partido (incluida prórroga)" too).
- "Total goles"/"Más/Menos" + "Más de 2.5"/"Menos de 2.5" -> TOTAL over/under with that line.
Sportium history (and Versus, the same page; the bookmaker is the one named at the top): "SIMPLE" / "Ganada", "Perdida", "Anulada" or "Cash Out Cobrado" (cashout: payout = "Ganancias") / "23/11/2026, 21:48" (placed_at "2026-11-23 21:48") / the SELECTION / the MARKET / "Home v Away" / odds / "Apuesta Total" (stake) / "Ganancias" (payout, gross) / "ID de la apuesta: 187300001" (ticket_id "187300001"). Opened from the whole history it is "Número de apuesta:" / the id, then after "DETALLES" the selection, the odds, the market and the match, and "Fecha inicio:23 nov, 20:30" is the kickoff. "+De 166.5"/"-De 166.5" -> TOTAL over/under; "Ganador con Handicap" + "Team +12.5" -> ASIAN_HANDICAP; "Empate No Cuenta" -> DNB; "Ganador del Partido" -> MATCH_1X2. It never names the sport or the competition: take the sport from the teams and the line.
Paf history (bookmaker "Paf"; one card per ticket): "Sencilla @ 4.50 • Perdida" (type, odds, state: "Ganadas"/"Ganada" = won, "Perdida" = lost, "Nula" = void, "Abierta"/"Pendiente" = pending; the parts may come on separate lines: "Sencilla", "@", "4.50", "Perdida") | "5 dic 2026 • 15:13" (placed_at "2026-12-05 15:13") | "ID del cupón: 13430798391" (ticket_id "13430798391") | "Market: selection" | the event line | "Apuesta: 2.85€" (stake) | "Pago: 8.69€" (payout, gross; missing when lost -> payout 0). Odds in brackets ("@ (2.15)" on a "Nula" ticket) are still the odds. "Cuotas del partido: Isabella Barrera Aguirre" with the event "Luciana Moyano - Isabella Barrera Aguirre" -> MATCH_1X2 on that player (team_side from her place in the event: away here); a tennis-looking pair of names with no sport shown -> sport Tennis. "Mejor Posición Final: Miha Hrobat (Cameron Alexander - Miha Hrobat)" is a head-to-head: who of the two finishes better -> market_type MATCH_1X2, event "Cameron Alexander vs Miha Hrobat", home/away those two, selection "Miha Hrobat", team_side from his place in the brackets (away here); the line below ("Super G Men Beaver Creek (FIS World Cup 2026/27)") is the competition, and sport follows from it (skiing: "Winter sports"). "Total de goles de Libertad Asuncion: Más de 2.5" (event "Sportivo Ameliano - Libertad Asuncion") -> TEAM_TOTAL, selection "Libertad Asuncion Más de 2.5", team_side over, line 2.5 (one team's goals, never the match TOTAL). "Apuesta sin empate: Norddjurs Haandbold" (event "Elitesport Vendsyssel - Norddjurs Haandbold") -> DNB, team_side away (where that team plays in the event); "Haandbold", "HK", "Handball" in a team's name -> sport Handball. Paf shows no sport: take it from the competition and team names (two people's names in a match line -> Tennis unless the competition says otherwise)."""


def _clean_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ExtractError("respuesta sin JSON")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise ExtractError("JSON inválido: %s" % e) from e


# Anthropic models (Haiku 5.5...) refuse a schema with more than 16 fields
# that may be null ("too many parameters with union types"): text fields go
# as plain text, empty when not shown, and are null again once read.
NULL_TEXT = ["string", "null"]


def _plain_text(schema):
    """The schema with every nullable text field as plain text."""
    if isinstance(schema, dict):
        if schema.get("type") == NULL_TEXT:
            return {**{k: v for k, v in schema.items() if k != "type"}, "type": "string",
                    "description": "Empty string when not shown."}
        return {k: _plain_text(v) for k, v in schema.items()}
    if isinstance(schema, list):
        return [_plain_text(v) for v in schema]
    return schema


def _nulls_back(data, schema):
    """Empty text in a field that may be null: null."""
    if not isinstance(schema, dict):
        return data
    if schema.get("type") == NULL_TEXT:
        return None if isinstance(data, str) and data.strip().lower() in ("", "null", "none") else data
    if isinstance(data, dict) and "properties" in schema:
        return {k: _nulls_back(v, schema["properties"].get(k)) for k, v in data.items()}
    if isinstance(data, list) and "items" in schema:
        return [_nulls_back(v, schema["items"]) for v in data]
    return data


async def _call(client, content, max_tokens=16000, system=None, schema=None, key="bets", plugins=None):
    if not OPENROUTER_API_KEY:
        raise ExtractError("falta OPENROUTER_API_KEY")
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            # cache_control lets Anthropic models served through OpenRouter
            # cache the long, unchanging instructions; others ignore it.
            {"role": "system", "content": [
                {"type": "text", "text": system or SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]},
            {"role": "user", "content": content},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": key, "strict": True, "schema": _plain_text(schema or RESPONSE_SCHEMA)},
        },
        "max_tokens": max_tokens,
    }
    if plugins:
        payload["plugins"] = plugins
    headers = {
        "Authorization": "Bearer " + OPENROUTER_API_KEY,
        "X-Title": "BetTracker",
    }
    for attempt in range(3):
        try:
            r = await client.post(OPENROUTER_URL, json=payload, headers=headers, timeout=300)
        except httpx.HTTPError as e:
            if attempt == 2:
                raise ExtractError("sin conexión con OpenRouter: %s" % e) from e
            await asyncio.sleep(2 ** attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == 2:
                raise ExtractError("OpenRouter %d: %s" % (r.status_code, r.text[:200]))
            await asyncio.sleep(2 ** (attempt + 1))
            continue
        if r.status_code != 200:
            raise ExtractError("OpenRouter %d: %s" % (r.status_code, r.text[:300]))
        data = r.json()
        if data.get("error"):
            raise ExtractError("OpenRouter: %s" % data["error"])
        try:
            msg = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ExtractError("respuesta inesperada de OpenRouter") from e
        if isinstance(msg, list):
            msg = "".join(p.get("text", "") for p in msg if isinstance(p, dict))
        usage = data.get("usage") or {}
        log.info("openrouter %s tokens in=%s out=%s", data.get("model"),
                 usage.get("prompt_tokens"), usage.get("completion_tokens"))
        if (data["choices"][0].get("finish_reason") or "") == "length":
            raise TooLongError("respuesta cortada")
        try:
            bets = _nulls_back(_clean_json(msg), schema or RESPONSE_SCHEMA).get(key)
        except ExtractError as e:
            raise TooLongError(str(e)) from e
        if not isinstance(bets, list):
            raise ExtractError("respuesta sin lista")
        return [b for b in bets if isinstance(b, dict)]
    raise ExtractError("OpenRouter no respondió")


def _intro(extra=""):
    now = now_local()
    return ("Fecha y hora actual (Europe/Madrid): %s (%s). %s"
            % (now.strftime("%Y-%m-%d %H:%M"), now.strftime("%A"), extra)).strip()


MONTHS_RE = r"(ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)[a-z]*\.?"
# A line that starts a new bet in a copied history: a date at the start of the
# line (30/10/2026, 30-oct, 30 de octubre, vie 30 oct...) or a bet reference.
BET_START = re.compile(
    r"^\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|\d{1,2}\s+(de\s+)?" + MONTHS_RE
    + r"|(lun|mar|mi[eé]|jue|vie|s[aá]b|dom)[a-z]*\.?,?\s+\d{1,2}\b|\d{4}-\d{2}-\d{2}\b)"
    r"|\b[A-Z]/\d{6,}/\d+\b|ID de (la )?apuesta"
    r"|^\s*[A-Z0-9]{6,10}\s*/\s*\d{8,}"           # Winamax reference "6KTB7WAW / 2967746184"
    r"|^\s*(simple|combinada|m[uú]ltiple|sistema)\s*$", re.I)   # Winamax card: "Simple" alone on a line
# (A date without year — "01/11" — is not a start: on Winamax cards it sits in
# the middle of the bet, after "Simple" and the result.)


# Pages whose tickets start in a way of their own; there, the dates inside a
# ticket (the match's) must not split it.
# Retabet: "Premiado" / "05/12/2026 - 15:56" / "Nº de boleto: 742669873"
# (state, date and reference may come on one line or on three).
RETABET_REF = re.compile(r"(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\b", re.I)
RETABET_HEAD = re.compile(r"^\s*([A-Za-zÁÉÍÓÚáéíóúÑñ ]{3,20}|[\d/:\s-]{8,20})\s*$")
# Paf: "Sencilla @ 4.50 • Perdida" (or "Sencilla" alone, the rest below) ...
# "ID del cupón: 13430798391"
PAF_REF = re.compile(r"\bID\s+del\s+cup[oó]n\b", re.I)
PAF_START = re.compile(r"^\s*(sencilla|combinada|doble|triple|cu[aá]druple|qu[ií]ntuple|s[eé]xtuple|s[eé]ptuple|[oó]ctuple|sistema)(?:\b|(?=(?:ganad|perdid|pendient|nula|abiert)))(?!\s+oportunidad)", re.I)


# PokerStars (copied by the extension, one ticket per bet): "Apuesta total:"
# (lower-case t: the "Apuesta Total:" inside a ticket is another line)
PS_REF = re.compile(r"\b(?:C[oó]digo|Detalle)\s+de\s+la\s+hoja\s+de\s+apuesta\b", re.I)
PS_START = re.compile(r"^\s*Apuesta total:\s*$")


# Luckia (copied by the extension: the card, then its window): "SIMPLE" /
# "COMBINADA"… heads both; a ticket starts at the first head after a "PIN:"
LUCKIA_REF = re.compile(r"^\s*PIN:\s*(\d{10,})?\s*$")
LUCKIA_HEAD = re.compile(r"^\s*(?:SIMPLE|COMBINADA|M[ÚU]LTIPLE|SISTEMA)\b")


def _luckia_starts(lines):
    out, after_pin = set(), True
    for i, l in enumerate(lines):
        if LUCKIA_REF.match(l):
            after_pin = True
        elif after_pin and LUCKIA_HEAD.match(l):
            out.add(i - 1 if i and lines[i - 1].strip().lower() == "volver" else i)   # the window's "Volver" with it
            after_pin = False
    return out


# Winamax's cards end with "Ref: 6KTB7WAW / 2967746184"; Sportium's and Versus' say
# "ID de la apuesta: …" (or "Número de apuesta:"). All start with their type, alone.
TYPED_REF = re.compile(r"^\s*(?:Ref:\s*[A-Z0-9]{8}\s*/\s*\d{8,12}\s*$|ID de la apuesta:\s*\d{6,}|N[úu]mero de apuesta:)", re.I)
TYPED_START = re.compile(r"^\s*(?:simple|doble|triple|combinada|m[uú]ltiple|sistema)\s*$", re.I)


# Betfair: "Ganada" / "Simple @ 2.35" / … / "ID de Apuesta" / "O/14203801/0002790" /
# "Realizada" / "3 de diciembre de 2026 a las 12:14" / "Asentadas" / date. Its dates
# and its reference come at the END of a card: a ticket starts at "Simple @" (or
# "Doble @"…), with the state line just above it.
BETFAIR_REF = re.compile(r"\b[A-Z]/\d{6,}/\d+\b")
BETFAIR_HEAD = re.compile(r"^\s*(simple|doble|triple|cu[aá]druple|combinada|m[uú]ltiple|acumulada|sistema|trixie|"
                          r"yankee|patent|lucky\s*\d+|canadian|heinz|goliath|\w+fold)\b[^\n]{0,20}@\s*\d", re.I)
BETFAIR_STATE = re.compile(r"^\s*(ganada|perdida|abierta|nula|anulada|reembolsada|apuesta retirada|cash ?out|"
                           r"pendiente|en curso|medio ganada|medio perdida)\s*$", re.I)
# The copier puts this line between two bets: there and only there a piece may be cut.
CARD_MARK = "BETTRACKER_APUESTA"


def _betfair_starts(lines):
    out = set()
    for i, l in enumerate(lines):
        if BETFAIR_HEAD.match(l):
            j = i - 1 if i and BETFAIR_STATE.match(lines[i - 1]) else i
            out.add(j)
    return out


def _site_starts(lines):
    """The lines that start a ticket on Retabet's, Paf's, PokerStars', Luckia's or Betfair's page, or None."""
    if any(l.strip() == CARD_MARK for l in lines):
        return {i for i, l in enumerate(lines) if l.strip() == CARD_MARK}
    if any(LUCKIA_REF.match(l) for l in lines) and any(re.search(r"Importe apostado", l, re.I) for l in lines):
        return _luckia_starts(lines) or None
    if any(PS_REF.search(l) for l in lines):
        return {i for i, l in enumerate(lines) if PS_START.match(l)} or None
    if any(RETABET_REF.search(l) for l in lines):
        out = set()
        for i, l in enumerate(lines):
            if RETABET_REF.search(l):
                j = i
                while j > 0 and i - j < 2 and RETABET_HEAD.match(lines[j - 1]):
                    j -= 1
                out.add(j)
        return out
    if any(PAF_REF.search(l) for l in lines):
        return {i for i, l in enumerate(lines) if PAF_START.match(l)}
    if any(BETFAIR_REF.search(l) for l in lines) and any(BETFAIR_HEAD.match(l) for l in lines):
        return _betfair_starts(lines) or None
    if any(TYPED_REF.match(l) for l in lines):
        return {i for i, l in enumerate(lines) if TYPED_START.match(l)} or None
    return None


def _boundaries(lines):
    """(strong, weak): indexes of lines a chunk may start at. Strong: a line
    that starts a bet. Weak: a line after a blank one (some sites also leave
    blank lines inside a bet), used only when no strong one is near."""
    site = _site_starts(lines)
    strong = ({0} | site) if site else {i for i, l in enumerate(lines) if i == 0 or BET_START.search(l)}
    weak = {i for i in range(1, len(lines)) if not lines[i - 1].strip()}
    if site:
        weak = set()                       # the site's own starts only: a blank line inside a ticket isn't one
    return strong, weak


def _unmark(text):
    return re.sub(r"\n{3,}", "\n\n", "\n".join(l for l in text.splitlines() if l.strip() != CARD_MARK)).strip()


def chunk_text(text, size=TEXT_CHUNK):
    """Split a long pasted history into pieces of about `size` characters,
    cutting only between bets (blank lines or a line that starts a bet), so
    each request stays small and a bet is rarely split in two."""
    lines = text.strip().splitlines()
    if not lines:
        return []
    strong, weak = _boundaries(lines)
    chunks, begin, length, last_strong, last_weak = [], 0, 0, None, None
    for i, line in enumerate(lines):
        if i > begin and i in strong:
            last_strong = i
        if i > begin and i in weak:
            last_weak = i
        length += len(line) + 1
        if length > size and i > begin:
            cut = last_strong or last_weak or i
            chunks.append("\n".join(lines[begin:cut]).strip())
            begin, last_strong, last_weak = cut, None, None
            length = sum(len(l) + 1 for l in lines[begin:i + 1])
    chunks.append("\n".join(lines[begin:]).strip())
    return [c for c in (_unmark(c) for c in chunks) if c]


def split_half(chunk):
    """Two halves of a chunk, cut at the bet boundary closest to the middle."""
    lines = chunk.splitlines()
    if len(lines) < 2:
        mid = len(chunk) // 2
        return chunk[:mid], chunk[mid:]
    strong, weak = _boundaries(lines)
    starts = sorted(strong - {0}) or sorted(weak) or list(range(1, len(lines)))
    cut = min(starts, key=lambda i: abs(i - len(lines) / 2))
    return "\n".join(lines[:cut]), "\n".join(lines[cut:])


async def extract(images=(), text="", note="", typed=False):
    """(bets, failed_requests) for the given images (list of (bytes, mime))
    and/or text. The tickets of a copied history that a casa's rules account for
    whole are read without the AI (rules.py, `_rule`); the rest: each image and each text chunk is one request, run
    concurrently; raises ExtractError only if every request failed.

    Every bet carries `_src`: ("img", n) for the n-th image, ("txt", n) for
    the n-th piece of text. A text piece the model can't finish is halved and
    retried rather than lost."""
    # (a note may say something of the bets: then the AI reads it with them)
    ruled, whole = [], text
    if text and not typed and (not (note or "").strip() or book_named(note)):
        ruled, text = rules.read(text)
    jobs = []
    hint = ("Nota del usuario sobre estas apuestas: " + note.strip() + "\n") if note and note.strip() else ""
    for data, mime in images:
        url = "data:%s;base64,%s" % (mime or "image/jpeg", base64.b64encode(data).decode())
        jobs.append((("img", len(jobs)), [
            {"type": "text", "text": _intro(hint + "Transcribe las apuestas de esta captura.")},
            {"type": "image_url", "image_url": {"url": url}},
        ]))
    pieces = chunk_text(text) if text and text.strip() else []
    if not jobs and not pieces:
        return _in_order(ruled, [], whole), 0
    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient() as client:
        async def call(content, max_tokens=16000):
            async with sem:
                return await _call(client, content, max_tokens=max_tokens)

        async def read_text(piece, depth=0):
            ask = ("Apuestas que el usuario ha escrito a mano, no un historial copiado:" if typed
                   else "Transcribe las apuestas de este historial copiado:")
            content = [{"type": "text", "text": _intro(hint + ask) + "\n\n" + piece}]
            try:
                return await call(content, max_tokens=32000)
            except TooLongError:
                if depth >= SPLIT_DEPTH or len(piece.splitlines()) < 2:
                    raise
                log.info("history piece too long for one answer: splitting (%d chars)", len(piece))
                halves = await asyncio.gather(*(read_text(h, depth + 1) for h in split_half(piece)))
                return halves[0] + halves[1]

        tasks = [call(content) for _, content in jobs] + [read_text(p) for p in pieces]
        srcs = [src for src, _ in jobs] + [("txt", n) for n in range(len(pieces))]
        results = await asyncio.gather(*tasks, return_exceptions=True)
    bets, errors = [], []
    for src, r in zip(srcs, results):
        if isinstance(r, Exception):
            errors.append(r)
        else:
            for b in r:
                b["_src"] = src          # which screenshot / text piece it came from
            bets.extend(r)
    if errors and not bets and not ruled:
        raise errors[0] if isinstance(errors[0], ExtractError) else ExtractError(str(errors[0]))
    for e in errors:
        log.warning("partial extraction failure: %s", e)
    return _in_order(ruled, bets, whole), len(errors)


def _in_order(ruled, bets, text):
    """The bets read by rule among the AI's, as they come in the text (by where
    their reference is; one without it, after the one before it)."""
    if not ruled:
        return bets
    squash = lambda s: re.sub(r"\s+", "", s or "").upper()
    flat = squash(text)
    out, last = [], -1
    for b in ruled + bets:
        b.setdefault("_src", ("rule", 0))
        at = flat.find(squash(b.get("ticket_id"))) if b.get("ticket_id") else -1
        last = at if at >= 0 else last
        out.append((last, len(out), b))
    return [b for _, _, b in sorted(out, key=lambda x: x[:2])]


# ── tipsters' picks ─────────────────────────────────────────────────────
# A pick is not a placed bet: a tipster's message ("Barcelona vs Atl. Madrid ·
# tiros Menos de 29,5 @ 1.72"), an alert, or a line of a list. Only the match,
# the market and the date matter: they say whose a bet is later on.

PICK_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["from_image", "source", "date", "sport", "home", "away", "market", "line", "odds"],
    "properties": {
        "from_image": {"type": "boolean"},
        "source": _nullable("string"),
        "date": _nullable("string"),
        "sport": _nullable("string"),
        "home": _nullable("string"),
        "away": _nullable("string"),
        "market": _nullable("string"),
        "line": _nullable("number"),
        "odds": _nullable("number"),
    },
}
PICKS_RESPONSE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["picks"],
    "properties": {"picks": {"type": "array", "items": PICK_SCHEMA}},
}

PICK_PROMPT = """You read betting tips (picks) and alerts that a tipster posted, and list every pick as JSON. A pick names a match and what to bet on it. Transcribe; never invent: null for anything not shown.

- home / away: the two teams or players of the match exactly as written ("FC Barcelona", "Atl. Madrid"; "CLE Cavaliers" / "MIA Heat"). In "Trabzon FK 0 - 0 Sariyer" or "Cavaliers 63:63 Heat" the numbers are the live score, not part of the names; a leading number ("1461 Trabzon FK") is an id, not part of the name either. If only one team or player is named, put it in home and null in away.
- market: the market and selection in a few words, as written ("Número de tiros Menos de 29,5", "Total Over 227.5", "Home win", "Remates: Nusa 1+, Baumgartner 2+"). If the alert lists the same match at several bookmakers, name each option once ("Home win / X2").
- line: the main number of the selection if there is one (29.5, 227.5, -1.5), else null. odds: the decimal odds recommended (the first if several), else null.
- Keep in market everything that makes it another bet: the part of the match ("Over 0.5 1ª parte", "1er cuarto", "2º set"), what is counted ("Más de 9.5 córners", "tiros a puerta"), the team of a team total ("Goztepe Over 2.5"; a match total says "Total Over 2.5"), and over/under or yes/no.
- line never holds a stake or units ("2u", "stake 3/10"), a minute, a score ("2-0") or the odds ("@1.90", "x1.80", "c. 5,30" are odds). A split line is its middle ("-0,5/-1" -> -0.75; "0, -0.5" -> -0.25). For a handicap, line is the backed team's, with its sign, and market names that team ("Real Madrid -1.5").
- A bet on one player: market starts with "Jugador <name>: " ("Jugador Baumgartner: tiros Over 2.5", "Jugador Lamine Yamal: 2+ faltas recibidas").
- Odds alerts (drops, arbs, "BET365 Drops", moneyline, "Δ 7%"): the numbers in brackets ARE odds: odds = the first bookmaker's, line null.
- Dates written with numbers are day/month ("03/12" is 3 December).
- Line alerts compare LINES, not odds: in "Total Over (3.0) Bet365 / Pinnacle (4.25) / Δ 1.25" or "Away spread from +19.00 to +14.00" the numbers are lines. line = the first bookmaker's (3.0; +14.0 where it moved to), market "Total Over 3.0", and odds null unless a price is written as odds ("@ 1.85", "odds 1.85").
- BetAlert alerts (Divergence, Drops, Hard/Soft/Medium...): the FIRST market line (shown in bold) is the pick to bet; the lines under it are references (the other side, other prices). List only that first line as the pick, with its odds.
- sport: Football, Basketball, Tennis, ... in English.
- date: the day of the match or of the pick if it is written ("YYYY-MM-DD", resolve weekday names and dates without year against the current date), else null.
- A message with an IMAGE (a bet card / slip): its main pick is what the image shows — read the teams, every market line and the odds from it (from_image true), and list it first. The text under the image may add other bets on the same match, e.g. a ladder ("escalera", 🪜, "3 de Baumgartner, 2 de Nusa, 1 de Baku (c. 5,30)"): list each as its own pick too (from_image false), with the match of the image, market starting "Escalera: " for a ladder, and its odds ("c. 5,30" -> 5.3). A message without an image has its picks in the text (from_image false).
- source: in a screenshot of a posted message (Telegram, X, WhatsApp...), the channel, group or account name shown at its top ("PREMIUM - BETINUM"); null if none is shown. In a one-line note typed by hand, the tipster's name written before or after the pick, exactly as written ("asia lions -2.5 sus tg" -> source "sus tg", home "Asia Lions", market "Asia Lions -2.5"; "betinum: Betis over 2.5" -> "betinum"); null if no name is added.
- A screenshot of a bookmaker's bet slip that was NOT placed (a "Place Bet" / "Apostar" button, no stake or bet reference) is a pick: the selection on the slip.
- Not picks: prose, analysis, bookmaker promotions and links.
- A list with several picks: one entry per pick. If there is no pick, return {"picks": []}."""


async def extract_picks(images=(), text=""):
    """Picks in a forwarded message (its photo and caption/text) or in a
    pasted list. Raises ExtractError if it can't be read."""
    content = [{"type": "text", "text": _intro("Lista los picks de este mensaje:") + ("\n\n" + text if text else "")}]
    for data, mime in images:
        url = "data:%s;base64,%s" % (mime or "image/jpeg", base64.b64encode(data).decode())
        content.append({"type": "image_url", "image_url": {"url": url}})
    async with httpx.AsyncClient() as client:
        picks = await _call(client, content, max_tokens=4000, system=PICK_PROMPT,
                            schema=PICKS_RESPONSE, key="picks")
    # the image's pick first: it is the main one, the caption adds extras (a ladder)
    return sorted(picks, key=lambda p: not p.get("from_image"))


NAMES_PROMPT = """You decide whether two names, read from two places (a bookmaker's slip, \
a tipster's alert, a tracking site's export), are the SAME team in the same match. Search the \
web when you are not certain: the competition's fixtures that day, the club's full name, sponsors.

Rules:
- Sponsor names, city names, "CB", "FC", "Club" and the like come and go: "Spar Uni Girona" \
and "Uni Girona CB" are the same club.
- A women's side without the mark in one of the names, in a women's competition, is the same team.
- Another club with a word in common is NOT the same ("Real Madrid" / "Real Sociedad").
- Reserves, youth (U19, U21...) and first teams are different teams, unless the match makes \
clear both names are the same side.
- Two clubs of different cities or countries, with nothing in common in their names, are "no": \
don't answer "unsure" just because you found no page that says so.
- "yes" or "no" only when you are sure (checked, or plainly obvious); otherwise "unsure".
- why: one short sentence in Spanish, what you found."""

NAMES_RESPONSE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answers"],
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["i", "same", "why"],
        "properties": {
            "i": {"type": "integer"},
            "same": {"type": "string", "enum": ["yes", "no", "unsure"]},
            "why": {"type": "string"},
        }}}},
}


async def same_teams(pairs):
    """[{a, b, sport, competition, date, match_a, match_b}] -> {index: (1 / 0 /
    None, why)}. Searches the web through OpenRouter; without it if the
    model or the account can't."""
    if not pairs:
        return {}
    lines = []
    for i, q in enumerate(pairs):
        lines.append("%d. «%s» / «%s» — %s%s, %s. Partido: «%s» / «%s»" % (
            i, q["a"], q["b"], q.get("sport") or "?", (", " + q["competition"]) if q.get("competition") else "",
            q.get("date") or "?", q.get("match_a") or "?", q.get("match_b") or "?"))
    content = [{"type": "text", "text": _intro("¿Es el mismo equipo?") + "\n\n" + "\n".join(lines)}]
    async with httpx.AsyncClient() as client:
        try:
            got = await _call(client, content, max_tokens=3000, system=NAMES_PROMPT, schema=NAMES_RESPONSE,
                              key="answers", plugins=[{"id": "web", "max_results": 3}])
        except ExtractError as e:
            log.warning("same_teams with web search failed (%s): without it", e)
            got = await _call(client, content, max_tokens=3000, system=NAMES_PROMPT, schema=NAMES_RESPONSE,
                              key="answers")
    out = {}
    for a in got:
        i = a.get("i")
        if isinstance(i, int) and 0 <= i < len(pairs):
            out[i] = ({"yes": 1, "no": 0}.get(a.get("same")), (a.get("why") or "").strip()[:300])
    return out


BETS_PROMPT = """You decide whether a bet the user placed at a bookmaker (A) is the SAME bet as \
a candidate (B): the same bet tracked on OddsHub, or a tipster's pick the user followed. \
A deterministic matcher already found them close (same day, similar match, similar odds) but \
could not be sure. You see both as they were read.

The same bet means: the same match, the same market (full match / a half / a team's count / \
cards / corners...), the same side, and the same line, or a line the user could take for that \
pick (a pick's line often moves a point or so before you place it; an alert for a line at one \
bookmaker is taken at another with its own line; "Home -0.5 first half" is the 1st-half winner).

Read the way each side writes things:
- Team names change between sources: sponsors, city, "CB"/"FC", "(W)"/"Women", abbreviations \
("Glint Korfez Basket" = "Korfez Basket", "Ravens de Geneve Women" = "Geneve Elite Basket (W)"). \
Another club with a word in common is NOT the same team ("Real Madrid" / "Real Sociedad").
- OddsHub writes a spread's line as the HOME team's handicap: "Spread · away -11.5" is the away \
team +11.5. A sign read the other way round on one side, with everything else equal, is the same bet.
- "Más de"/"Over", "Menos de"/"Under"; "Empate"/"Draw"; "Empate no válido"/"Draw No Bet"; \
"Bookings Totals Away" = the away team's cards; "Total 2-Way" is the match's total.
- Over is never under; one team is never the other; the 1st half is not the match; a team's \
count is not the match's.

- "yes" or "no" only when you are sure; otherwise "unsure".
- why: one short sentence in Spanish."""


async def same_bets(pairs):
    """[{a: text, b: text}] -> {index: (1 / 0 / None, why)}: whether bet A and
    candidate B are the same bet (no web search: everything is in the texts)."""
    if not pairs:
        return {}
    lines = ["%d.\nA (tu apuesta): %s\nB (%s): %s" % (i, q["a"], q.get("who") or "candidata", q["b"])
             for i, q in enumerate(pairs)]
    content = [{"type": "text", "text": _intro("¿Es la misma apuesta?") + "\n\n" + "\n\n".join(lines)}]
    async with httpx.AsyncClient() as client:
        got = await _call(client, content, max_tokens=3000, system=BETS_PROMPT, schema=NAMES_RESPONSE, key="answers")
    out = {}
    for a in got:
        i = a.get("i")
        if isinstance(i, int) and 0 <= i < len(pairs):
            out[i] = ({"yes": 1, "no": 0}.get(a.get("same")), (a.get("why") or "").strip()[:300])
    return out
