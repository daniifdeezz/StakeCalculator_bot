# BetTracker

Bot de Telegram que lee tus apuestas a partir de **capturas de pantalla** o del
**historial copiado** de la casa (con IA vía OpenRouter). Te deja asignar cada
apuesta a un tipster con un botón y exporta un **CSV por tipster y mes**
listo para importar en Bet-Analytix. Detecta cuándo varias apuestas forman una
línea asiática (EH −1 + EH empate = AH −1; Más 2,5 + Más 3 = Más 2,75).

El diseño completo y las fases están en [PLAN.md](PLAN.md).

## Despliegue en Railway

1. **Bot nuevo:** en Telegram, @BotFather → `/newbot` → copia el token.
2. **OpenRouter:** crea una API key en openrouter.ai (Keys) y añade saldo.
3. **Railway:** New Project → *Deploy from GitHub repo* → `daniifdeezz/StakeCalculator_bot`, y en
   Settings: **Root Directory** `/bet_tracker`, **Config file path** `/bet_tracker/railway.json`,
   **Watch Paths** `/bet_tracker/**` (el repo también tiene la extensión y la calculadora de stake).
4. En el servicio:
   - **Volume** → *Add volume* montado en `/data`.
   - **Settings → Networking → Generate Domain** (el bot usará ese dominio
     para el webhook; Railway lo expone como `RAILWAY_PUBLIC_DOMAIN`).
   - **Variables:**

     | Variable | Valor |
     |---|---|
     | `BOT_TOKEN` | token de @BotFather |
     | `OPENROUTER_API_KEY` | tu clave de OpenRouter |
     | `ALLOWED_USERS` | tu ID de Telegram (si no lo sabes, despliega sin él y escríbele al bot: te lo dice) |
     | `WEBHOOK_SECRET` | una cadena aleatoria de letras/números/`_`/`-` |
     | `DATA_DIR` | `/data` |
     | `OPENROUTER_MODEL` | opcional; por defecto `anthropic/claude-sonnet-5.5` |
     | `BOT_TIMEZONE` | opcional; por defecto `Europe/Madrid` |
     | `BACKUP_HOUR` | opcional; hora de la copia diaria por Telegram, por defecto `5` (`-1` la quita) |
     | `WEB_SECRET` | opcional; clave de las sesiones web (por defecto se deriva de `BOT_TOKEN`) |

5. Railway arranca `uvicorn app.main:app` (ver `railway.json`) y comprueba
   `/health`. Escríbele `/start` al bot.

## Uso

**Dos cosas distintas:** 📌 **PICKS** (lo que publican Betinum, BetAlert,
Gamester…; no es dinero tuyo) y 🧾 **APUESTAS** (lo que tú has apostado). El
bot contesta a cada cosa con su marca para que no se confundan, y la web las
tiene en pestañas separadas (📌 Picks · 🧾 Por guardar · Apuestas).

- **Todo se puede deshacer.** Cada cambio (del bot 📱 o de la web 🌐: leer
  apuestas, guardarlas, cambiar un tipster, editar, borrar, unir, guardar un
  pick, «borrar todo»…) queda apuntado. En la web, tras cada cambio sale
  «Deshacer», y el botón ↩️ de arriba lista los últimos cambios. En el bot,
  `/deshacer` (o «↩️ Deshacer» bajo cada lectura). Deshacer devuelve las filas
  a como estaban, respetando lo que cambiaste después; deshacer un «Deshecho»
  lo vuelve a hacer. Se guardan los 60 últimos cambios (`app/undo.py`).
- **¿Está bien colocada?** En la web, pestaña Apuestas, cada apuesta dice por
  qué es de su tipster: «📌 pick: …» (el pick con el que se reconoció, y
  «⚠️ cuota peor que la del pick» si cogiste menos cuota), «✋ elegido a mano»
  o «⚠️ el pick era de otro». Arriba, el resumen «📌 N con su pick · ✋ N a
  mano · ⚠️ N a revisar» y el filtro para ver solo las que revisar.
- **Conector para Claude** (`app/connector.py`): Claude lee tus apuestas y sus números, y corrige lo que se leyó mal. En la web, botón
  de dispositivos → «Conectar con Claude»: da la dirección (`https://tu-dominio/mcp`) y una clave propia, que vale un año, no abre
  nada más y se revoca sola. En Claude: Conectores → «Add custom connector» → pega la dirección → «Sign-in method»: «API key» →
  pega la clave («Authorization: Bearer»). Para leer: `sin_pareja` (picks sin apuesta y apuestas sin pick, sin las de OddsHub), `por_guardar` (las que esperan tipster, con su pick y si parecen repetidas), `resumen`, `estadisticas` (por canal, casa, tipster, deporte,
  mercado, cuota, directo, mes, hora… cruzando hasta tres), `apuestas` y `dinero_en_casas`. Los números son los mismos que los de la
  web, con el margen del yield para no fiarse de rachas cortas. Para corregir: `corregir` (deporte, mercado, partido, texto,
  competición, casa, canal, tipster, fecha, directo, y la cuota si falta), `quitar_repetida` (a la papelera, y solo si las dos son
  iguales), `guardar` y `descartar` (solo las de «Por guardar») y `deshacer`. No cambia importes, resultados ni cobros. Cada cambio sale en «Deshacer» de la web, como «Claude».
- **Menú del bot reducido:** /web, /deshacer, /picks, /estadisticas,
  /exportar, /ayuda. Los demás comandos siguen funcionando aunque no salgan
  en el menú; cada lectura trae «🌐 Revisar en la web».

- Manda capturas (una o un álbum), pega el historial o manda un `.txt`.
- Elige el tipster con los botones (o "➕ Nuevo tipster").
- **Con reglas, sin IA** (`app/rules.py`): los tickets de **Betfair** (simples resueltas con
  el detalle abierto), **Retabet**, **Paf** y **Speedybet** (pendientes y resueltas, también
  varias selecciones de un mismo partido), **Winamax**, **PokerStars**, **Luckia** y **Sportium** (simples
  resueltas; las de Winamax, también «Crea tu apuesta») se leen con reglas si encajan todas sus líneas y
  cuadra el cobro. Si algo no encaja, ese ticket lo lee la IA. En la web, «Probar lectura»
  dice cuántas se han leído de cada forma, sin guardar nada.
- «Buscar las que no sé leer», en la extensión Tracker, dice qué apuestas no entienden las reglas y por qué,
  sin guardar nada.
- Paf y Speedybet copian lo mismo: escribe «speedy» en la primera línea o al final de lo
  que pegas; si no, se guardan como Paf.
- Cuando se resuelvan, vuelve a mandar la captura/historial: se actualizan
  solas.
- **Historial completo**: copia toda la página de "Mis apuestas" de la web de
  la casa (Ctrl+A, Ctrl+C) y pégala en el bot o en la pestaña Importar de la
  web. Telegram la parte en varios mensajes; el bot los junta. Se lee por
  partes y se detectan las repetidas (por ID de apuesta, o por partido,
  mercado, cuota y stake): no se duplican y las pendientes se actualizan.
- **Flujo recomendado (Winamax)**: las apuestas se añaden con **capturas**
  (traen la cuota). El historial web se pega solo para **comprobar**: responde
  "📋 Historial comprobado: N · ✅ X ya las tenías · ➕ Y faltaban" y añade las
  que faltan. Como ese historial no trae la cuota, tras elegir el tipster sale
  un botón «✏️ Cuota» por cada una (para las ganadas se calcula sola:
  ganancias ÷ importe). Sin cuota no se exportan; también se completan desde
  `/apuestas` → «⚠️ Sin cuota», `/editar 12 cuota 1.85` o la web.
- `/apuestas` — buscador por páginas (como en StakeCalculator): cada apuesta
  es un botón que abre su ficha (resultado, tipster, borrar). Filtros
  Pendientes / Resueltas / Todas, por mes, por tipster y por texto.
  `/pendientes` abre directamente las pendientes; `/buscar madrid` busca.
- **Hasta dónde has leído cada casa:** en «Subir» (y en pequeño arriba de «Por
  guardar») sale la fecha de la última apuesta de cada casa, en verde (hoy o
  ayer), ámbar (2–3 días) o rojo (más). Se toma en el orden del historial de
  la casa: por realización (Retabet, PokerStars, PAF, Winamax, Luckia…) o por
  finalización (Betfair; como la hora de liquidación no está en el boleto, se
  usa la del partido). Si una casa las ordena al revés, toca
  «realización / finalización» para cambiarlo. También dice cuántas pendientes
  tiene y desde cuándo, para volver a leerlas cuando se resuelvan.
- **Picks de tipsters (saber de quién es cada apuesta sin acordarte):**
  - **Gamester, BetAlert y cualquier canal que deje reenviar:** cuando apuestes
    un pick o una alerta, **reenvíaselo al bot** (mantener pulsado → Reenviar).
    El bot lo guarda como *pick* (no como apuesta) con su canal y la hora a la
    que se publicó, y contesta «🎯 Gamester · Barcelona vs Atl. Madrid · tiros
    Menos de 29,5». Sabe solo que «GAMESTER» y «Las Reglas Del Juego» son de
    Gamester y que los canales de BetAlert (Divergence, Drops, ARBS, Betfair
    Hard…) son de BetAlert; un canal que no conoce te lo pregunta una vez.
  - **Ventaja estimada en las alertas de línea de BetAlert** (Divergence,
    drops de spread/total): tras reenviar la alerta, manda lo que cogiste,
    `over 3.5 @1.6`, `-7.5 @1.85`, `u 160 1.9` o solo `@1.9` (la línea de la
    alerta). También vale como comentario del reenvío o respondiendo a la
    tarjeta del pick. El bot toma la línea de Pinnacle como justa (50/50) y
    calcula probabilidad, cuota justa y EV. Si añades la cuota sin margen
    de Pinnacle para el lado de la alerta (`o3.5 @1.6 pin 1.92`), la usa en
    vez del 50/50. Si es de otra línea, escríbela delante de la cuota:
    `o3.5 @1.6 pin o5.5 1.85`, `pin u5.5 2.18`, `-7.5 @1.85 pin -8.5 1.95`
    (o solo la línea, `pin o5.5`, para tomarla como 50/50). Si Pinnacle se
    mueve después, manda solo su línea (`pin -10.5 1.95`, suelto tras la
    alerta, respondiendo a la tarjeta o en «✏️ Corregir»): se guarda en el
    pick sin tocarlo y la ventaja de lo que cogiste se recalcula con ella: Poisson para goles (fútbol,
    hockey), normal para puntos (baloncesto…). En directo usa el marcador
    (y el reloj para spreads). Si la alerta se queda atrás, añade el marcador
    de cuando apostaste, local primero, y si quieres el reloj
    (`away +30.5 @1.80 14:9 q2 5:00`, `over 2.5 @1.9 1-0 70'`): la línea de
    Pinnacle se mueve punto por punto con lo marcado desde la alerta (si
    subió 4 porque hubo 4 puntos, la ventaja es la misma). Es una estimación, no un precio. Una línea
    suelta solo cuenta para la última alerta, si es de hace menos de 30 min.
  - **Betinum y canales que no dejan reenviar:** si tienes la captura de su
    lista, mándala con el pie `pick Betinum` (o `/lista Betinum` y pega el
    texto, o la pestaña Picks de la web). Si no la tienes, no hace falta: al
    subir la apuesta pulsas «Betinum». Un pick suelto en una línea también
    vale: `pick Betinum Betis - Sevilla más de 2,5 @ 1.90`.
  - **Pick que llega después de su apuesta:** si la apuesta seguía sin
    tipster, el bot avisa «🧾 Ya me habías mandado su apuesta» con «✅ Guardar
    con Gamester»; si ya la habías guardado con ese tipster, le pone el pick y
    el canal sin preguntar.
  - **Escrito sin más**, cuando no puedes reenviar el mensaje: una línea con
    el partido, lo que coges y el tipster al final (o al principio):
    `asia lions -2.5 sus tg`, `sus tg: Asia Lions -2.5 @ 1.90`. Se guarda
    como pick de ese tipster; si aún no lo tienes, se crea (con un botón
    «No es de…» por si el nombre no era ese). Sin nombre, te pregunta de qué
    tipster es. Da igual mayúsculas, tildes, puntos o paréntesis alrededor
    del nombre (`(Sus TG)`, `de sus tg:`), y una errata pequeña en un
    tipster que ya tienes («betinun») no crea otro. Varios picks, uno por
    línea, cada uno con su tipster. También vale con `pick` delante:
    `pick sus tg asia lions -2.5`. Si respondes («Responder») a la pregunta
    «¿De qué tipster es?» con el nombre, se asigna; si respondes a un pick con
    otra línea o cuota, se corrige (solo la cuota deja la línea como estaba).
  - **Pick o apuesta:** una línea con dinero (`10€`, `10e`, `20 euros`) o con
    el resultado (`ganada`, `void`) es una apuesta tuya, no un pick. Una casa
    sin tipster (`Madrid -1 1.95 codere`) también; una casa nunca se toma por
    tipster. Si el lector no responde, el pick de un tipster que ya tienes se
    guarda igual, con su texto.
  - **Si la IA lo lee mal: ✏️ Corregir.** Cada tarjeta de pick y de apuesta
    tiene el botón; tócalo (o desliza la tarjeta para responderle) y escribe
    cómo es de verdad. Lo que escribes sustituye a lo leído:
    - en un pick: el partido, el mercado, la cuota y, si no es ese, el
      tipster (`Asia Lions - Tokyo -2.5 @1.90 sus tg`). Sigue siendo el mismo
      pick (mismo canal y hora), así que sus apuestas se siguen encontrando.
      Solo la línea y la cuota (`Over 229.5 @ 1.85`) cambian solo eso. Con
      importe (`… 10€ b365`) era tu apuesta: el pick se borra y se guarda
      la apuesta;
    - en una apuesta: se descarta la leída y se lee lo que escribes
      (`Betis - Sevilla over 2.5 @1.90 10€ b365`). Si escribes un pick con su
      tipster (`Betis over 2.5 betinum`), queda como pick. En una lectura de
      varias, «Ver una a una» y «✏️ Corregir» en la que esté mal.
    Todo se deshace con /deshacer.
  - **Una apuesta tuya escrita:** `Betis over 2.5 a 1.90 10€ b365`, una por
    línea. Guarda la casa (b365, wina, pinna, reta… se entienden), la fecha
    de hoy si no pones otra y te avisa si el importe va en unidades (`2u`).
    Escribir después `Betis over 2.5 ganada` liquida esa apuesta. Si
    respondes a un pick con `lo cogí a 1.85 10€ en bet365`, se guarda la
    apuesta y el pick queda como estaba. Si el lector falla, cada línea queda
    en /web («Por guardar») para completarla: no se pierde nada.
  - **Una captura** (un tweet, una story): mándala al bot con el pie de foto
    `pick Gamester` (vale el principio del nombre: `pick game`). Un pick en
    texto: `pick Gamester` en la primera línea y el pick debajo. Cuenta para
    el día en que lo mandas (o el del partido si sale), así que da igual
    mandarlo antes o después de apostar.
  - **Una captura sin pie de foto** que no tiene ninguna apuesta hecha pero sí
    un pick (la captura del mensaje del canal, un boleto de bet365 sin apostar)
    se guarda como pick. El tipster sale del nombre del canal que se ve arriba
    («PREMIUM - BETINUM» → Betinum); si no se ve, el bot pregunta.
  - **Al importar tus apuestas** (captura o historial), cada una se busca entre
    los picks: el mismo partido (aunque cada uno escriba los equipos a su
    manera), publicado antes de apostar (hasta 4 días; en las listas, el día
    que trae cada pick) y del mismo tipo de mercado (tiros, córners, tarjetas,
    totales, hándicap, ganador). Las reconocidas salen con 🎯 y su tipster, y
    un solo botón **«✅ Guardar las N reconocidas»** las guarda todas; luego te
    pregunta solo por el resto. Si dos tipsters dieron lo mismo, te pregunta
    entre los dos. En la web, la barra «🎯 N reconocidas → Guardar» y el
    tipster sugerido el primero en cada fila.
  - **Cogiste otra línea o cuota** (la alerta era Over 227.5 y tú cogiste
    229.5): en Telegram, desliza la respuesta del bot a ese pick para
    contestarla y escribe lo que cogiste (`Over 229.5 @ 1.85`, `Más de 2,5
    1,90`), o pulsa **✏️ Editar**. En la web, «Editar» en la pestaña Picks. El
    partido no cambia, así que la apuesta se sigue reconociendo (lo hace
    igual aunque no lo edites: basta con el mismo partido y tipo de mercado).
  - **Ver y borrar picks:** `/picks` en el bot (los 10 últimos, con 🗑), o la
    pestaña **Picks** de la web: subir capturas o pegar listas, ver los últimos
    picks, cuáles ya tienen su apuesta (✓ #12) y borrarlos. Reenviar otra vez
    el mismo mensaje sustituye lo que guardó. **«Revisar todos los picks»** hace con todos lo que reenviarlos uno a uno: enlaza las ya
    guardadas, lee los que se quedaron sin leer y enseña las apuestas que encajan para guardarlas con su tipster (las que habías
    guardado de otra forma salen sin marcar).
  - **Enlazar la apuesta con su pick, dos vías:** (1) manda la captura de la
    apuesta: si coincide con un pick sale «✅ Guardar con su tipster»; (2) pega
    el historial entero: las que ya conoce (las de OddsHub, las ya guardadas) se
    cuentan por tipster («✅ 9 ya las tenías (OddsHub 8 · Gamester 1)»), las de
    tus picks salen reconocidas y las demás te las pregunta. «🙈 Son de
    OddsHub» las quita sin guardarlas. Las que leyó antes y siguen sin tipster vuelven a salir
    (con su 🎯 si ya tienen pick) cada vez que pegas el historial o su captura.
  - **Por canal:** cada apuesta reconocida recuerda de qué canal venía. En
    Estadísticas (bot y web) sale la tabla «Por canal», para ver qué canales
    de BetAlert te dan dinero.
- **Hándicap de línea entera según la casa:** en Betfair el «Hándicap» normal
  tiene 3 opciones: «Real Madrid -1» solo gana por 2 o más, así que se guarda
  como **-1.5** («Real Madrid -1.5 (Betfair -1)»); su «Empate (-1)» es el
  europeo, y juntos son el asiático -1. En Winamax
  «-1» es asiático (si gana por 1, se devuelve). Con cualquier otra casa, la
  primera vez que sale un hándicap de línea entera el bot pregunta cómo es
  («3 opciones» o «Asiático») y lo recuerda; al contestar corrige también las
  ya guardadas. `/handicap` lo muestra y lo cambia. Los mercados que dicen
  «asiático» no se tocan.
- `/exportar` → un CSV por tipster y mes (solo las resueltas que no habías exportado). `/exportar todo`, `/exportar oct`.
  Un solo tipster: `/exportar Gamester`, `/exportar Gamester todo`, `/exportar BetAlert oct` (en la web, el selector de tipster).
- La **fecha** guardada es la de la apuesta (sale en cada tarjeta con 📅).
  Si no aparece en el ticket se avisa con ⚠️; corrígela con
  `/editar 12 fecha 30/10 22:35`.
- `/estadisticas` — por tipster: beneficio, yield, acierto, cuota media,
  racha, máxima caída, últimos 30 días, por mes y gráfica (o
  `/estadisticas pepe` para uno). Con "Todos" compara a los tipsters.
- **Suscripciones** (en la web, pestaña Tipsters): pon lo que pagas por cada tipster (precio, cada cuánto y desde
  cuándo) y dice lo pagado hasta hoy, el próximo cobro, lo que han ganado sus apuestas mientras has estado suscrito y
  el neto. «Dar de baja» la deja hasta el día del próximo cobro, que ya no cuenta. Si cambia el precio, dala de baja y
  añade otra: editarla cambia también lo ya pagado. No toca el beneficio ni el yield del resto de la web.
- `/web` — te manda un enlace (válido 15 min) al **panel web**:
  importar en bloque (arrastrar capturas o pegar historial), revisar y
  corregir en tabla, asignar tipster en bloque, unir apuestas, estadísticas
  con gráfica y exportar un ZIP con los CSV. La sesión dura 30 días.
  **Filtros** (⚙️ en «Por guardar»): crea los que quieras con deporte,
  importe y/o un texto («NBA», «Betis»), y elige de qué tipster es cada uno
  (un tipster puede tener varios). También «💾 Guardar como filtro» con lo
  que tengas puesto en los desplegables. Cada filtro es una vista; nunca
  asignan nada solos. Una apuesta que encaja con filtros de dos tipsters
  (15 € de baloncesto) sale en las dos vistas con la marca «🎯 Basket o
  Quince» para que elijas tú.
  **Asignar es un clic**: cada apuesta muestra como botones los tipsters de
  sus filtros; pulsar uno la guarda al momento («Otro…» para cualquier otro).
  En la vista de un filtro hay un botón «✅ Guardar las N marcadas como X»
  (quita antes la marca de las que no sean suyas), y abajo «Guardar marcadas
  como…» para cualquier selección. Si te equivocas, se cambia en «Apuestas».
  Entra siempre con el enlace de `/web`; la dirección de Railway a secas te
  lleva al panel, pero sin sesión.
- **Unir apuestas de un mismo partido**: varias apuestas del mismo tipster al
  mismo partido, mercado y lado se juntan solas en una (a 72 h como mucho),
  también si están en **dos casas distintas**: reconoce el partido aunque cada
  casa lo escriba a su manera («Atl. Madrid - Getafe» / «Atlético de Madrid vs
  Getafe CF», «Man Utd» / «Manchester United», «PSG» / «Paris Saint-Germain») o
  ponga primero al visitante. Nunca junta equipos que solo se parecen (Real
  Madrid / Real Sociedad, Barcelona / Barcelona B, masculino / femenino) ni
  lados contrarios. La casa de cada línea sale en el comentario del CSV y la
  tabla «Por casa» reparte el beneficio entre las dos. Si unes a mano dos
  apuestas cuyos partidos no reconoce como el mismo (nombres en otro idioma),
  pregunta antes: en la web acepta el aviso; en el bot, `/unir 12 13 forzar`.
- **Hándicap + su empate se unen solos**: «Real Madrid -1.5» y «Empate (Real
  Madrid -1)» del mismo tipster y partido (a 72 h como mucho) se guardan como
  el asiático que forman si los importes encajan más o menos: si el empate
  devuelve todo lo apostado, **AH -1** (15 € a 2,50 + 5 € a 4,00 = AH -1 a
  1,875 con 20 €); si devuelve la mitad, **AH -1.25**; si paga casi lo mismo
  que ganar por 2, **AH -0.5**. Se admite un desajuste de hasta el 15 % del
  total. Si no encajan, quedan separadas (`/unir` las junta igual). Da igual
  cuál llegue primero. «✂️ Separar» las deshace y no se vuelven a unir.
- **Panel web**: en «Por guardar», pulsa el tipster de una fila para guardarla,
  o marca varias (clic en la fila, Mayús+clic para un tramo) y elige el
  tipster en la barra flotante o con las teclas 1–9. Botón claro/oscuro
  arriba a la derecha; la gráfica se ve por nº de apuesta o por fecha.
- **Eliminar se puede deshacer** (web): al eliminar apuestas sale «Deshacer»
  unos segundos, y después siguen en la **Papelera** (pestaña Importar), desde
  donde se recuperan a donde estaban. «Quitar marcas» solo desmarca. Una
  eliminada no vuelve a entrar al leer la casa, pegar el historial o mandar la
  captura otra vez: solo desde la Papelera (o escribiéndola a mano en el bot).
- **OddsHub** (oddshub.io): sus apuestas **no se guardan aquí** (ya se llevan en
  OddsHub). El bot solo las recuerda para no preguntarte por ellas: no salen en
  /apuestas, estadísticas ni /exportar. Dos formas: pulsar «🙈 Son de OddsHub»
  (o elegir el tipster OddsHub) cuando te pregunta, o mandarle el CSV que
  exporta OddsHub (se lee sin IA; repetirlo no duplica nada). OddsHub exporta
  el stake en unidades y la casa en euros: se reconocen por partido, mercado,
  lado, línea, casa, cuota (±5 %) y hora (±12 h), no por el importe. Da igual
  si mandas antes el CSV o el historial. Las que ya
  estaban guardadas como OddsHub pasan solas a este estado.
  En la web, la pestaña **Apuestas** las enseña aparte, debajo de la lista, en
  «Apuestas de OddsHub (N) · total»: solo lectura, siguen los filtros (mes,
  sección, deporte, casa, búsqueda) y salen en euros si has pegado el historial
  de unidades. Se abre sola al buscar o al filtrar por el tipster OddsHub.
- **Nombres de equipos distintos** («Spar Uni Girona (F)» en Winamax, «Uni
  Girona Cb» en OddsHub). Una marca de femenino que solo pone uno de los dos
  no cuenta como otro equipo (los filiales, «B», «Jong», sí). Si aun así todo
  encaja (casa, cuota, mercado, línea, hora) menos los nombres, o un pick
  encaja salvo por ellos, el bot **pregunta a la IA, que busca en internet** si
  son el mismo club: si lo tiene claro, la apuesta se guarda sola (y te avisa);
  si no, queda en la pestaña **Dudas** de la web (solo aparece cuando hay
  alguna), con «Es la misma» / «No es esa». Lo que diga la IA o digas tú se
  recuerda para las siguientes (`app/doubts.py`, tabla `team_names`); lo tuyo
  manda sobre la IA. La búsqueda web usa el plugin `web` de OpenRouter (cobra
  aparte cada búsqueda); si falla, pregunta sin buscar.
- `/borrartodo` — borra todas las apuestas para empezar de cero (pide
  confirmación y antes te manda una copia de la base de datos). En la web:
  Exportar → «Empezar de cero». Tipsters y filtros se quedan.
- **Un historial largo** (4 apuestas o más) se contesta con un resumen corto:
  cuántas ya tenías, cuántas son nuevas, cuántas reconoce por un pick y de
  quién, cuántas no encajan con ningún pick y cuántas hay que revisar. Con
  «👁 Ver una a una» salen de una en una: la apuesta, **por qué es de quien
  es** (el pick con el que encaja: texto, canal y hora) y un botón por tipster
  (también 🙈 OddsHub y 🗑). Al tocar uno se guarda y pasa a la siguiente, con
  «↩️ Deshacer». «Todas a un tipster…» está detrás de un botón, para no
  dárselas todas a uno sin querer.
- **Cómo sabe de quién es una apuesta:** busca un pick que sea del mismo
  partido (los nombres pueden estar escritos distinto), de un mercado parecido
  (hándicap con hándicap, totales con totales; ganador vale para un hándicap
  -0.25/-0.75) y de fechas cercanas: la apuesta de hasta 3 días antes del
  pick a 4 días después (la hora del pick es la del mensaje, y lo puedes
  reenviar o escribir horas después de apostar). Si hay varias, la más
  cercana en el tiempo. Si solo coincide un equipo y el otro tiene un nombre
  que no se parece en nada (BetAlert «Manaw FC», Winamax «Kachin United FC»),
  vale si la apuesta es de 12 horas alrededor del pick, en deportes de
  equipo. En BetAlert el pick es siempre la primera línea (la de negrita); las
  de debajo son referencia y su cuota no tiene que cuadrar. El pick dice el tipster: por el canal del que
  lo reenvías (Betinum, BetAlert, Gamester se reconocen solos), por el nombre
  que se ve en la captura, o por `pick Betinum`. Si encajan picks de dos
  tipsters, pregunta.
- **Borrar absolutamente todo:** `/borrartodo` → «💣 Absolutamente todo» (o en
  la web, Exportar → Empezar de cero): apuestas, picks, lo recordado de
  OddsHub, la Papelera y todos los tipsters menos Betinum, BetAlert y
  Gamester. Pide confirmación dos veces, antes manda una copia y se puede
  deshacer.
- **¿Guardadas con el tipster equivocado?** El mensaje de «guardadas» trae
  «↩️ Deshacer: no son de X»: vuelven a «por guardar» sin tipster, para
  elegir otra vez (o `/deshacer` y el cambio que sea).
- `/unir 12 13`, `/separar 4`, `/editar 12 cuota 2.10`, `/borrar 12`,
  `/resumen`, `/backup`, `/ayuda`.

## Desarrollo local

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -q
```

```bash
BOT_TOKEN=... OPENROUTER_API_KEY=... ALLOWED_USERS=... uvicorn app.main:app --port 8000
```

Sin `PUBLIC_URL`/`RAILWAY_PUBLIC_DOMAIN` el bot usa polling en vez de webhook.

## Subir las apuestas desde las casas (extensión)

Las lee la extensión Tracker, [`tracker-extension/`](../tracker-extension/)
(la que había aquí, en `extension/`, se quitó: estaba duplicada y vieja). En
«Mis apuestas» de una casa, su icono → **Leer esta página**; o
**Leer todas**.

**El tracker decide qué falta** (`app/reading.py`), no la memoria del navegador:
- le dice a la extensión qué boletos tiene, cuáles están pendientes y hasta qué
  fecha hay que bajar. En las casas que ordenan por fecha de apuesta (Winamax,
  PokerStars, Paf, Retabet, Luckia) es la pendiente más antigua: una que se
  resuelve tarde sale en su sitio, debajo de otras ya leídas. En las que
  ordenan por fecha de resolución (Betfair), la última lectura entera. La
  primera vez, 30 días;
- cada apuesta llega suelta, con su referencia, y vuelve con su respuesta:
  **nueva**, **resuelta**, **ya estaba**, **sin leer** (la IA no la entiende:
  queda en «Por guardar» con su texto) o **no guardada** (la IA no contestó: se
  manda otra vez). La que la IA se salta entre varias se relee sola;
- repetir una subida no duplica nada, y cada subida se deshace desde la web;
- **Comprobar que no falta ninguna** (`POST /api/ext/check`): compara todas las
  de una casa hasta una fecha con las de aquí. Sin IA y sin guardar nada.

`POST /api/ext/known` `{book, days?}` y `POST /api/ext/history`
`{book, cards: [{ref, text, open}], done?, open_seen?}`. Una casa solo queda
apuntada como leída con `done`, que la extensión manda si la lectura fue entera.

**Marca la casa**: el texto que se copia a mano empieza por `BETTRACKER_CASA:
Betfair` (sale de la web en la que estás), y el tracker pone esa casa a cada
apuesta. Las que ya tenías por captura reciben la casa cuando el historial las
reconoce; la misma apuesta en dos casas distintas nunca se toma por repetida. Se
ve en el bot (🏦), en la web (editable, con filtro en «Apuestas» y tabla «Por
casa» en Estadísticas) y se corrige con `/editar 12 casa Betfair`. En el CSV de
Bet-Analytix la columna Bookmaker sigue en blanco: BA rechaza la fila si el
nombre no coincide exactamente con uno de tu cuenta.

## Copia de seguridad diaria

Cada día, a partir de las 5:00, el bot te manda por Telegram una copia de la base
de datos (`bettracker_….db`; en `.zip` si pesa mucho), en silencio. Es la misma que
`/backup`. La hora se cambia con la variable `BACKUP_HOUR` (0-23; `-1` la quita).
