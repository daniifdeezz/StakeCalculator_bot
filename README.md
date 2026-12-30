# Apuestas: tracker y extensiones

Todo en un solo repo, cada parte en su carpeta:

| Carpeta | Qué es | Se despliega |
|---|---|---|
| [`bet_tracker/`](bet_tracker/) | **BetTracker**: bot de Telegram y web que lee tus picks y apuestas (capturas o historial), las une y exporta a Bet-Analytix. | Railway, servicio con *Root Directory* `/bet_tracker` |
| [`tests_extension/`](tests_extension/) | Pruebas de las extensiones contra casas simuladas y el tracker. GitHub las pasa solas, con las del tracker, en cada cambio. | No |
| [`oddshub-stake-extension/`](oddshub-stake-extension/) | **Apostar**, extensión de Chrome: OddsHub, el cuadro del stake en las casas, alertas y casas y saldos. | Se carga en Chrome (carpeta descomprimida) |
| [`tracker-extension/`](tracker-extension/) | **Tracker**, extensión de Chrome: lee tus apuestas en las casas y las guarda en BetTracker. | Se carga en Chrome (carpeta descomprimida) |
| [`versus_api/`](versus_api/) | **API de cuotas de Versus**: busca al momento las cuotas de versus.es. Privada, para uso personal. | Railway, servicio con *Root Directory* `/versus_api` |

El tracker venía del repo `daniifdeezz/bet_tracker`; su historial está aquí entero
(`git log --follow bet_tracker/app/bot.py`).

**Stake Calculator** (el bot de Telegram antiguo de la calculadora de stake y
`/summary`): ya no está en `main`; su código está entero en la rama
[`stake-calculator-bot`](../../tree/stake-calculator-bot) (`bot.py`, `Procfile`,
`requirements.txt` en la raíz).

## Railway

- **BetTracker:** Settings → Source → repo `daniifdeezz/StakeCalculator_bot`, rama
  `main`, **Root Directory** `/bet_tracker`, **Config file path**
  `/bet_tracker/railway.json` (el de la carpeta no se lee solo) y **Watch Paths**
  `/bet_tracker/**` (así un cambio de la extensión no lo redespliega). El volumen
  `/data` y las variables se quedan como están.
- **Stake Calculator** (si lo sigues usando): rama `stake-calculator-bot`, raíz del repo.
