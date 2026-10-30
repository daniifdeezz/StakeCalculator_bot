# BetTracker — Plan

Herramienta para registrar apuestas **sin teclearlas**: mandas una captura (o pegas
el historial de la casa), una IA la lee, eliges el tipster con un botón y exportas
a Bet-Analytix con un CSV por tipster. Desplegado en **Railway**, como
StakeCalculator_bot.

---

## 1. Lluvia de ideas (y por qué se descartan o se eligen)

| Idea | Ventajas | Problemas | Veredicto |
|---|---|---|---|
| **A. Bot de Telegram + IA con visión** | Captura desde el móvil en 2 segundos, ya usas Telegram y Railway, reutiliza el exportador del StakeCalculator | Revisar 50 apuestas de golpe en un chat es incómodo | ✅ **Núcleo (Fase 1)** |
| **B. Panel web (arrastrar capturas / pegar historial → tabla editable → ZIP de CSVs)** | Ideal para importar en masa y corregir en bloque | Más trabajo (UI + login) | ✅ **Fase 3**, mismo backend |
| C. Scraping / API de cada casa | 100 % automático | Cada casa es distinta, se rompe con cada cambio, riesgo de bloqueo de cuenta, credenciales | ❌ |
| D. Reenviar emails de confirmación | Automático | Muchas casas no mandan email por apuesta | ❌ |
| E. Parser específico por casa (regex) | Gratis, determinista | Hay que escribir uno por casa (y usas ~10); se rompe con cambios de formato | ❌ como base; IA para todo |
| F. OCR clásico (Tesseract) + reglas | Barato | Malo con capturas de apps, no entiende mercados | ❌ |

**Elegido: A + B sobre un único backend.** Una sola canalización de IA
(`captura | texto → JSON estructurado`) sirve para las dos interfaces y para
todas las casas (PokerStars, Winamax, Betfair, Retabet, 888, Luckia, DAZN Bet,
Versus, Speedybet...). No hace falta un parser por casa.

**Principio clave:** la IA **solo lee** (extrae campos). Todos los cálculos
(equivalencias de hándicap, cuotas efectivas, P&L, deduplicado) los hace
**código determinista** con tests. Así un error de la IA se ve en la tarjeta de
confirmación, y nunca es un cálculo silenciosamente malo.

---

## 2. Flujo de uso

### Día a día (Telegram)
1. Mandas 1 o varias capturas (un álbum vale), o pegas texto.
2. El bot responde en ~5–10 s con una tarjeta por apuesta:
   ```
   🧾 Winamax · Real Madrid vs Getafe · 30/10 21:00
   Hándicap europeo Real Madrid (-1) @ 2.10 · 10,00 €
   Estado: Pendiente
   ¿Tipster?  [Pepe Picks] [ValueBets Pro] [Propias] [➕ Nuevo]
              [✏️ Corregir] [🗑 Descartar]
   ```
   El último tipster usado sale primero. Para un álbum o un historial hay un
   botón **"Mismo tipster para todas"**.
3. Si detecta una combinación equivalente a un asiático (sección 4), lo propone:
   ```
   🔗 Estas 2 apuestas equivalen a: Real Madrid AH -1 @ 1.575 · 13,33 €
   [✅ Agrupar] [No, dejarlas separadas]
   ```
4. Cuando se resuelven: mandas la captura de "apuestas cerradas" o el
   historial y el bot **actualiza** las que ya tenía (no duplica). También puedes
   usar `/pendientes` → botones Ganada / Perdida / Nula / ½ Ganada / ½ Perdida /
   Cashout.
5. `/exportar` → un CSV **por tipster y por mes**, en el formato de importación
   de Bet-Analytix.

### En masa
- **Telegram:** pegar el historial copiado (p. ej. Winamax → Mis apuestas →
  seleccionar todo → copiar), o mandarlo como `.txt` o `.csv`. Varias capturas
  en un álbum.
- **Web (Fase 3):** arrastrar N capturas + pegar texto → tabla editable (tipster
  por fila o en bloque, filas dudosas resaltadas) → "Guardar" → "Descargar ZIP".

---

## 3. Lectura con IA

- **API de Claude** (SDK oficial `anthropic`, Python), con visión para las
  capturas y texto para los historiales.
- **Salida estructurada** con un esquema Pydantic (`client.messages.parse` /
  `output_config.format`): la respuesta siempre es JSON válido con el esquema,
  sin tener que parsear texto.
- Modelo configurable con la variable `CLAUDE_MODEL`. Por defecto
  `claude-opus-5-5` (el que mejor lee capturas difíciles), con esfuerzo
  `low`/`medium`. `claude-sonnet-5-5` cuesta la mitad, por si se quiere abaratar
  tras medir la precisión.
- **Coste orientativo** con Opus 5.5 ($4 / $20 por millón de tokens): ~2.500
  tokens de entrada y ~800 de salida por captura ≈ **0,03 $ por captura**.
  Para 300 apuestas al mes son unos **5–10 $/mes**. El prompt del sistema
  (glosario largo) se cachea, así que sale más barato.
- La importación masiva desde la web puede usar la **Batch API** (−50 %) cuando
  no corra prisa. Por defecto, llamadas en paralelo para que sea rápido.

### Esquema de extracción (por apuesta)
```
bookmaker, ticket_id?, placed_at?, sport, competition?, event, home?, away?,
kickoff?, is_live, market_raw (texto literal), market_type, selection,
team_side (home|away|draw|over|under|yes|no|other), line?, eh_handicap? ("0:1"),
odds, stake, currency, is_freebet, status (pending|won|lost|void|half_won|
half_lost|cashout), payout?, is_parlay, legs[] (si es combinada),
confidence (0–1), dudas (texto)
```
`market_type` ∈ `MATCH_1X2, DOUBLE_CHANCE, DNB, ASIAN_HANDICAP,
EURO_HANDICAP, TOTAL, ASIAN_TOTAL, TEAM_TOTAL, BTTS, CORRECT_SCORE,
PLAYER_PROP, OUTRIGHT, OTHER`.

### Glosario en el prompt (casas españolas)
"Hándicap (0:1)", "Empate (0:1)", "Hándicap europeo/3 vías", "Hándicap
asiático", "-0,75 / -0.5,-1", "Más de / Menos de", "Ambos marcan", "Apuesta sin
empate", "Doble oportunidad", "Combinada / Múltiple", "Ganada / Perdida /
Reembolsada / Nula / Cash out", cuotas con coma decimal, importes en €. Para
cada casa se añaden ejemplos breves según vayan saliendo fallos.

### Calidad
- Validación determinista tras la IA: cuota > 1, `stake × cuota ≈ pago` si está
  ganada, fechas coherentes, etc. Si algo no cuadra → la fila se marca
  `needs_review` y la tarjeta lo dice.
- **Banco de pruebas:** 20–30 capturas reales tuyas de distintas casas, con
  el resultado correcto escrito a mano. Se mide la precisión antes de cada
  cambio de prompt o de modelo.

---

## 4. Motor de equivalencias (EH + EH ⇒ AH)

Es la parte que pediste explícitamente. Se resuelve con **matemática, no con IA**.

### Idea
Cada apuesta de fútbol de la familia resultado/hándicap es una **función de pago
según la diferencia de goles** `d = goles_local − goles_visitante`:

| Mercado | Pago en función de `d` |
|---|---|
| 1X2 Local | gana si d ≥ 1 |
| EH Local (−1) | gana si d ≥ 2 |
| EH Empate (−1) | gana si d = 1 |
| EH Visitante (+1) | gana si d ≤ 0 |
| AH Local −1 | gana si d ≥ 2, devuelve si d = 1, pierde si d ≤ 0 |
| AH Local −0.75 | gana d ≥ 2, ½ gana d = 1, pierde d ≤ 0 |

Para un grupo de apuestas del **mismo partido** se suma el retorno de todas
para cada `d` entre −6 y +6, y se compara con todos los AH posibles (líneas de
−3 a +3 en pasos de 0,25, para local y visitante):

- Por cada `d`, el AH candidato da Gana / ½ Gana / Nula / ½ Pierde / Pierde.
- Con los `d` "Gana" se despeja la cuota efectiva `o = retorno / stake_total`.
- Se comprueba que el resto encaje: Nula → retorno = stake_total,
  ½ Gana → stake·(1+o)/2, ½ Pierde → stake/2, Pierde → 0 (con tolerancia de
  ±1,5 % por redondeos de stake).
- Si encaja → **"equivale a AH L @ o"**. Si no → "combinación personalizada"
  (se guardan las piernas por separado y se muestra la tabla de pagos).

### Ejemplo
- EH Real Madrid (−1) @ 2.10 · 10 €
- EH Empate (−1) @ 4.00 · 3,33 €  (stake pensado para recuperar lo invertido)

| d | Retorno | Total 13,33 € | Resultado |
|---|---|---|---|
| ≥ 2 | 21,00 | | Gana → o = 1,575 |
| 1 | 13,33 | = stake | Nula |
| ≤ 0 | 0 | | Pierde |

⇒ **Real Madrid AH −1 @ 1.575, 13,33 €.** Si el empate se hubiera cubierto con
la mitad, saldría AH −0.75. El mismo motor reconoce también DNB sintético (1X2 +
Empate), doble oportunidad (dos resultados) y, más adelante, totales asiáticos
(mismo método con `goles_totales` en lugar de `d`).

### Cuándo propone agrupar
- Si están en la misma captura o el mismo historial, o en el mismo partido con
  el mismo tipster y colocadas con menos de 30 min de diferencia.
- Siempre con confirmación (botón). Nunca agrupa sin que lo confirmes.

### Cómo se exporta un grupo
- Una sola fila: `Label = "Real Madrid AH -1 (EH -1 + EH X)"`, `Odds = 1.575`,
  `Stake = 13.33` y el estado del AH (W / L / C, o ½ si es una línea de cuarto).
- Si no es un AH exacto, se exportan las piernas por separado con
  `[GRUPO #id]` en el comentario.

---

## 5. Exportación a Bet-Analytix

Se porta tal cual el exportador de StakeCalculator_bot (`build_betanalytix_csv`),
ya probado contra la plantilla oficial:

- Separador `;`, todo entre comillas, UTF-8, columnas `Date; Type; Sport; Label;
  Odds; Stake; State; Bookmaker; Tipster; Category; Competition; BetType;
  Closing; EstimatedProbability; Commission; Live; Freebet; Cashout; EachWay;
  Comment`.
- Estados `W / L / C / P / CASH` y mapeo de deportes `BET_ANALYTIX_SPORTS`
  (copiado del otro bot).
- **Tipster, Bookmaker, Category, Competition y BetType se quedan en blanco**,
  porque Bet-Analytix rechaza la fila si el nombre no coincide exactamente con
  uno de tu cuenta (lección aprendida en el otro bot). En su lugar:
  - **un archivo por tipster y mes**: `betanalytix_<Tipster>_<YYYY-MM>.csv`;
  - el tipster, la casa y el partido van en `Comment`:
    `Tipster: Pepe | Winamax | Real Madrid vs Getafe | KO 2026-10-30 21:00`.
- `Live = 1` si es en directo y `Freebet` si aplica.
- **Combinadas (parlays):** `Type` de combinada, con la cuota total y las
  selecciones en el `Label`.
- Exporta **solo lo nuevo** por defecto (se marca `exported_at`). También hay
  `/exportar oct`, `/exportar todo` y `/reexportar` si un envío falla, como en el
  otro bot.

**A verificar con la plantilla oficial de Bet-Analytix** (antes de dar la Fase 2
por terminada): los códigos de ½ ganada / ½ perdida y el `Type` exacto de las
combinadas. Si no existen, se usa el plan B: estado W/L con la cuota ajustada
para que el beneficio coincida exactamente.

---

## 6. Arquitectura

```
bet_tracker/
├── app/
│   ├── main.py           # arranca FastAPI + bot de Telegram en el mismo proceso
│   ├── config.py         # variables de entorno
│   ├── db.py             # SQLite (archivo en el volumen /data de Railway)
│   ├── models.py         # Pydantic: Bet, Leg, Tipster, Group
│   ├── extract/
│   │   ├── schema.py     # esquema de salida estructurada
│   │   ├── prompt.py     # prompt + glosario (cacheado)
│   │   └── claude.py     # llamadas a la API (imagen/texto, paralelo, batch)
│   ├── validate.py       # comprobaciones deterministas
│   ├── dedup.py          # ticket_id o hash; actualiza pendientes → resueltas
│   ├── equivalence.py    # motor EH/1X2 → AH
│   ├── export/betanalytix.py
│   ├── bot/              # handlers de Telegram (fotos, álbumes, texto, botones)
│   └── web/              # FastAPI + 1 página HTML (sin build), login por enlace
└── tests/                # equivalence, export, dedup, fixtures de capturas
```

- **Python 3.12**, `python-telegram-bot` 21, `fastapi` + `uvicorn`, `anthropic`
  y `pydantic`.
- **SQLite** en lugar de JSON (bot y web comparten datos y es fácil de
  consultar). Tablas: `tipsters`, `bets`, `legs`, `groups`, `exports`.
- **Deduplicado:** `ticket_id` de la casa si aparece; si no, el hash de
  (casa, partido normalizado, mercado, selección, línea, cuota, stake, hora). Si
  llega una captura de una apuesta que ya existe pero ahora cerrada, se
  **actualiza** el estado en lugar de duplicarla.
- **Acceso:** lista blanca de usuarios de Telegram (como `access_gate` del otro
  bot). La web entra con un enlace firmado y de un solo uso que genera `/web`.
- **Privacidad:** las capturas se envían a la API de Anthropic para leerlas y
  no se guardan en disco (solo el JSON extraído y un hash).

---

## 7. Despliegue en Railway

- **Servicio nuevo** en Railway (proyecto propio o el mismo que
  StakeCalculator_bot), conectado a `daniifdeezz/bet_tracker`, rama `main`, con
  deploy automático en cada push.
- **Un solo proceso:** `web: uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
  FastAPI sirve la web y recibe el **webhook de Telegram** en `/telegram/<secret>`
  (más eficiente que polling con un dominio público de Railway).
- **Volumen** montado en `/data` → `bettracker.db`, con backups diarios
  rotativos dentro del volumen y un `/backup` que te manda el `.db` por Telegram.
- **Variables de entorno:**
  | Variable | Para qué |
  |---|---|
  | `BOT_TOKEN` | Token de un bot **nuevo** de @BotFather (no reutilizar el de StakeCalculator) |
  | `ANTHROPIC_API_KEY` | API de Claude |
  | `CLAUDE_MODEL` | Opcional, por defecto `claude-opus-5-5` |
  | `ALLOWED_USERS` | Tu ID de Telegram (y los de quien invites) |
  | `PUBLIC_URL` | Dominio de Railway, para registrar el webhook |
  | `WEBHOOK_SECRET` | Ruta y cabecera secretas del webhook |
  | `DATA_DIR` | `/data` |
  | `BOT_TIMEZONE` | `Europe/Madrid` |
- Archivos: `Procfile` (o `railway.json`), `requirements.txt`, `runtime.txt`.
  Healthcheck en `/health`.

---

## 8. Fases

| Fase | Contenido | Resultado |
|---|---|---|
| **0. Base** | Esqueleto, configuración, SQLite, modelos, exportador portado con tests, deploy en Railway con `/health` | El bot responde en Railway |
| **1. MVP Telegram** | Captura/álbum → IA → tarjeta → botones de tipster → guardar; `/tipsters`; `/pendientes` con botones de resultado; `/exportar` por tipster y mes; deduplicado y actualización | **Ya sustituye la entrada manual** |
| **2. Equivalencias** | `equivalence.py` con tabla de casos y tests (AH 0, ±0.25…±2, DNB, DC); propuesta de agrupar; exportación del grupo; verificar códigos ½ en Bet-Analytix | EH + EH se exporta como AH |
| **3. Masivo + Web** | Historial pegado o `.txt`/`.csv` (troceado de ~40 apuestas por llamada); panel web: subida múltiple, tabla editable, tipster en bloque, ZIP de CSVs | Importar meses de golpe |
| **4. Extras** | Estadísticas por tipster (yield, unidades, racha) en `/stats`; mapeo opcional de nombres exactos de Bet-Analytix (si algún día creas los tipsters allí); stake en unidades del tipster; totales asiáticos sintéticos | Comodidades |

---

## 9. Riesgos

- **La IA lee mal una cuota o un stake** → siempre se confirma en la tarjeta,
  hay validaciones cruzadas y el banco de capturas mide la precisión.
- **Bet-Analytix cambia la plantilla** → el exportador tiene un único punto de
  definición y tests.
- **Capturas con varias apuestas o recortadas** → el esquema admite N
  apuestas por imagen; si falta algún campo, la apuesta queda en `needs_review`
  y el bot lo pregunta.
- **Coste de la API** → modelo configurable, prompt cacheado y Batch API para
  la importación masiva.

---

## 10. Preguntas abiertas

1. **"Uno al empate del hándicap europeo y otro al menos o al más"**: lo
   interpreto como EH Empate (−1) + EH equipo (−1 o +1). Si te referías a
   Más/Menos de goles, avísame; el motor también lo puede cubrir con totales.
2. **Combinadas (parlays)**: ¿las usas? ¿Se exportan como combinada o no te
   importan?
3. **Stake**: ¿en euros, o quieres guardar también las unidades del tipster
   (p. ej. "stake 3/10")?
4. **Banco de pruebas**: ¿puedes pasarme 20–30 capturas reales variadas (casas,
   pendientes/cerradas, EH, combinadas)?
