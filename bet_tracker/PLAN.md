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
2. El bot responde en ~5–10 s con la lista de lo que ha leído (aquí, una
   apuesta) y botones de tipster para todo el lote, o "📝 Uno a uno":
   ```
   🧾 #12 Real Madrid vs Getafe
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

- **OpenRouter** (`/api/v1/chat/completions`), con visión para las capturas y
  texto para los historiales. Una llamada por captura o por trozo de historial,
  4 en paralelo.
- **Salida estructurada** (`response_format: json_schema`, `strict`) y,
  además, un parseo tolerante del JSON por si el modelo elegido no la soporta.
- Modelo configurable con `OPENROUTER_MODEL`. Por defecto
  `anthropic/claude-sonnet-5.5` (≈ $2 / $10 por millón de tokens, más la
  comisión de OpenRouter). Cualquier modelo con entrada de imagen vale;
  comprueba el id exacto en openrouter.ai/models antes de cambiarlo.
- **Coste orientativo** con Sonnet 5.5: ~2.500 tokens de entrada y ~800 de
  salida por captura ≈ **0,015 $ por captura**, unos **3–5 $/mes** para 300
  apuestas. El prompt largo se marca con `cache_control`, que OpenRouter
  aplica en los modelos de Anthropic.

### Esquema de extracción (por apuesta) — `app/extract.py`
```
ticket_id?, placed_at? (fecha de la apuesta), sport, competition?, event, home?, away?,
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

## 4. Motor de equivalencias (EH + EH ⇒ AH, totales) — `app/equivalence.py`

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

⇒ **Real Madrid AH −1 @ 1.575, 13,33 €.**

Mismo método para las líneas de cuarto, según cuánto devuelva el empate cuando
se gana por 1:
- devuelve todo lo invertido → **AH −1**;
- devuelve la mitad → **AH −1,25**;
- devuelve la mitad más la mitad de la ganancia → **AH −0,75**.

También reconoce DNB sintético (1X2 + Empate) y una sola EH −1 (= AH −1,5).

**Totales** (eje = goles totales): Más de 2,5 + Más de 3 con el mismo stake →
**Más de 2,75**. Si las dos cuotas son iguales, es exacto. Si son distintas (p. ej.
1,80 y 2,20), no es un 2,75 puro: `/unir` lo acepta como **aproximado**, con
la cuota de cuando ganan las dos (2,00), y al exportar se usa el beneficio real.

### Cuándo propone agrupar
- **Automático (solo exactos):** al guardar, si hay apuestas del mismo partido
  y el mismo tipster, colocadas con menos de 30 min de diferencia, que forman
  una línea exacta → botón "✅ Agrupar". Nunca agrupa sin que lo confirmes.
- **Manual:** `/unir 12 13` (exactos o aproximados) y `/separar <grupo>`.

### Cómo se exporta un grupo
- Una sola fila: `Label = "Real Madrid AH -1 (Real Madrid vs Getafe)"`,
  `Odds = 1.575`, `Stake = 13.33`, y el estado que sale del beneficio real de
  las patas. Las patas van en el comentario: `[GRUPO #4: ... ]`.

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
  - `Comment` vacío salvo cuando la fila difiere del ticket (½ ganada/perdida,
    cashout, freebet, grupo), para explicar la cuota o stake ajustados.
- **La casa la marca la extensión** (cabecera `BETTRACKER_CASA`), no la IA; en
  el CSV la columna Bookmaker sigue en blanco (BA exige nombres exactos).
- `Live` y `Freebet` se dejan en blanco (formato no verificado).
- Exporta **solo lo nuevo** por defecto (se marca `exported_at`). También hay
  `/exportar oct`, `/exportar todo` y `/reexportar` si un envío falla, como en el
  otro bot.

**Estados:** solo se usan `W / L / C`, los que sabemos que se importan bien.
Los casos ½ ganada, ½ perdida, cashout y grupos aproximados se expresan para que
Bet-Analytix calcule **exactamente el beneficio real**:
- ganancia parcial → `W` con la cuota efectiva;
- pérdida parcial → `L` con el importe perdido como stake.

El detalle va en el comentario. **Combinadas:** `Type = Simple`, con la cuota
total y `Combinada: A / B / C` en el `Label`.

---

## 6. Arquitectura

```
bet_tracker/
├── app/
│   ├── main.py           # arranca FastAPI + bot de Telegram en el mismo proceso
│   ├── config.py         # variables de entorno
│   ├── db.py             # SQLite (archivo en el volumen /data de Railway)
│   ├── extract.py        # OpenRouter: prompt + glosario, esquema JSON, troceado
│   ├── betlogic.py       # limpieza/validación, clave de duplicados, beneficio
│   ├── equivalence.py    # motor EH/1X2/AH/totales → línea asiática
│   ├── export_betanalytix.py
│   ├── service.py        # casos de uso (leer, agrupar, exportar), reutilizables por la web
│   ├── bot.py            # handlers de Telegram (fotos, álbumes, texto, botones)
│   └── web/              # (Fase 3) FastAPI + 1 página HTML, login por enlace
└── tests/                # equivalencias, flujo completo con la IA simulada
```

- **Python 3.12+**, `python-telegram-bot` 21, `fastapi` + `uvicorn` y `httpx`
  (para OpenRouter).
- **SQLite** en lugar de JSON (bot y web comparten datos y es fácil de
  consultar). Tablas: `tipsters`, `bets`, `legs`, `groups`, `exports`.
- **Deduplicado:** referencia del ticket si aparece; si no, la clave
  (partido normalizado, mercado, lado, línea, cuota, stake). Si
  llega una captura de una apuesta que ya existe pero ahora cerrada, se
  **actualiza** el estado en lugar de duplicarla.
- **Acceso:** lista blanca de usuarios de Telegram (como `access_gate` del otro
  bot). La web entra con un enlace firmado y de un solo uso que genera `/web`.
- **Privacidad:** las capturas se envían a OpenRouter (y de ahí al proveedor
  del modelo) para leerlas, y no se guardan en disco: solo se guardan los datos
  extraídos.

---

## 7. Despliegue en Railway

- **Servicio nuevo** en Railway (proyecto propio o el mismo que
  StakeCalculator_bot), conectado a `daniifdeezz/bet_tracker`, rama `main`, con
  deploy automático en cada push.
- **Un solo proceso:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
  FastAPI recibe el **webhook de Telegram** en `/telegram` (verificado con un
  token secreto) y sirve `/health`. Si no hay dominio público, el bot cae a
  polling (útil en local).
- **Volumen** montado en `/data` → `bettracker.db`. `/backup` te manda el `.db`
  por Telegram.
- **Variables de entorno:**
  | Variable | Para qué |
  |---|---|
  | `BOT_TOKEN` | Token de un bot **nuevo** de @BotFather (no reutilizar el de StakeCalculator) |
  | `OPENROUTER_API_KEY` | Clave de OpenRouter |
  | `OPENROUTER_MODEL` | Opcional, por defecto `anthropic/claude-sonnet-5.5` |
  | `ALLOWED_USERS` | Tu ID de Telegram (y los de quien invites) |
  | `WEBHOOK_SECRET` | Token secreto del webhook (`[A-Za-z0-9_-]`) |
  | `PUBLIC_URL` | Opcional: Railway ya da `RAILWAY_PUBLIC_DOMAIN` al generar el dominio |
  | `DATA_DIR` | `/data` |
  | `BOT_TIMEZONE` | `Europe/Madrid` |
- Archivos: `railway.json` (arranque + healthcheck en `/health`),
  `Procfile`, `requirements.txt`. Los pasos están en el README.

---

## 8. Fases

| Fase | Contenido | Resultado |
|---|---|---|
| **0. Base** ✅ | Esqueleto, configuración, SQLite, exportador portado con tests, config de Railway con `/health` | Listo para desplegar |
| **1. MVP Telegram** ✅ | Captura/álbum/texto/.txt → IA → lista → botones de tipster → guardar; `/tipsters`; `/pendientes` con botones de resultado; `/exportar` por tipster y mes; deduplicado y actualización; `/editar`, `/borrar`, `/resumen`, `/backup` | **Ya sustituye la entrada manual** |
| **2. Equivalencias** ✅ | Motor con tests (AH −1, −1,25, −0,75, DNB, Más 2,75…); propuesta automática; `/unir` y `/separar`; exportación del grupo | EH + EH se exporta como AH |
| **2b. Buscador** ✅ | `/apuestas`, `/pendientes`, `/buscar`: páginas con un botón por apuesta, ficha con acciones, filtros por estado, mes, tipster y texto | Revisar y corregir sin comandos |
| **3. Masivo + Web** ✅ | Panel web en el mismo servicio (`/web` → enlace firmado de un solo uso; sesión de 30 días): importar capturas/historial, tabla editable, tipster en bloque, unir/separar, estadísticas con gráfica, ZIP de CSVs | Importar meses de golpe |
| **3b. Estadísticas** ✅ | `/estadisticas`: beneficio, yield, acierto, cuota media, racha, máx. caída, 30 días, por mes, ranking; gráfica PNG (acumulado + barras por mes). Un grupo cuenta como una apuesta | Comparar tipsters |
| **4. Extras** | Estadísticas más completas; mapeo opcional de nombres exactos de Bet-Analytix (si algún día creas los tipsters allí); stake en unidades del tipster; banco de capturas para medir la precisión | Comodidades |

---

## 9. Riesgos

- **La IA lee mal una cuota o un stake** → siempre se confirma en la tarjeta,
  hay validaciones cruzadas y el banco de capturas mide la precisión.
- **Bet-Analytix cambia la plantilla** → el exportador tiene un único punto de
  definición y tests.
- **Capturas con varias apuestas o recortadas** → el esquema admite N
  apuestas por imagen; si falta algún campo, la apuesta queda en `needs_review`
  y el bot lo pregunta.
- **Coste de la API** → modelo configurable y prompt cacheado.

---

## 10. Decisiones tomadas

1. **EH + empate EH = AH**: confirmado (−1, −1,25, −0,75… según el stake del
   empate). También unir totales: Más 2,5 + Más 3 = Más 2,75.
2. **Combinadas**: pocas. Se leen y se exportan como una fila con la cuota
   total; no se agrupan.
3. **Unidades del tipster**: de momento no; solo euros.
4. **Banco de capturas** para medir la precisión: más adelante.
5. **Modelo**: vía OpenRouter.
7. **Casa de apuestas**: la marca la extensión según la web; capturas sin casa
   hasta que un historial las reconozca.
9. **Varias líneas al mismo partido** (escalonar): se **unen solas** en una
   apuesta cuando coinciden partido, tipster, mercado y lado (colocadas en
   menos de 72 h). Una línea nueva se añade al grupo existente. En Bet-Analytix
   es una fila (stake sumado, beneficio exacto) y el comentario detalla cada
   línea con su cuota, stake y resultado. "✂️ Separar" las deja sueltas para
   siempre. La matemática de líneas asiáticas solo se aplica a fútbol/futsal.
8. **Fecha (clave)**: la de la apuesta tal como sale en el ticket; si no
   aparece, la del partido; si tampoco, el momento del envío. Todo lo que no
   sea la fecha del ticket se marca con ⚠️ y se corrige con
   `/editar 12 fecha 30/10 22:35`. Una fecha en el futuro (año mal deducido)
   se pasa al año anterior y se avisa.
6. **Despliegue**: Railway.
