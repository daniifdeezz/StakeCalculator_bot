# Apuestas: tracker, extensión y calculadora de stake

Todo en un solo repo, cada parte en su carpeta:

| Carpeta | Qué es | Se despliega |
|---|---|---|
| [`bet_tracker/`](bet_tracker/) | **BetTracker**: bot de Telegram y web que lee tus picks y apuestas (capturas o historial), las une y exporta a Bet-Analytix. | Railway, servicio con *Root Directory* `/bet_tracker` |
| [`oddshub-stake-extension/`](oddshub-stake-extension/) | **Extensión de Chrome** para OddsHub y las casas (stake, avisos, copiar historial, «Copiar para BetTracker»). | Se carga en Chrome (carpeta descomprimida) |
| raíz (`bot.py`, `Procfile`, `requirements.txt`) | **Stake Calculator**: el bot de Telegram original de la calculadora de stake y `/summary`. | Railway, servicio con la raíz del repo |

El tracker venía del repo `daniifdeezz/bet_tracker`; su historial está aquí entero
(`git log --follow bet_tracker/app/bot.py`).

## Railway

- **BetTracker:** Settings → Source → repo `daniifdeezz/StakeCalculator_bot`,
  **Root Directory** `/bet_tracker`, **Config file path** `/bet_tracker/railway.json`
  (el de la carpeta no se lee solo) y **Watch Paths** `/bet_tracker/**` (así un
  cambio de la extensión no lo redespliega). El volumen `/data` y las variables
  se quedan como están.
- **Stake Calculator:** raíz del repo; Watch Paths `/bot.py`, `/requirements.txt`,
  `/Procfile`.
