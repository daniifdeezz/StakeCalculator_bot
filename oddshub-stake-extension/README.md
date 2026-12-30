# Apostar (extensión de Chrome/Edge/Brave; antes OddsHub Stake Cap)

**Desde la 2.0.0, leer y copiar el historial de las casas está en otra extensión,
[Tracker](../tracker-extension/).** Lo que se cuenta aquí de «Leer apuestas» y «Copiar historial» vale para ella.

Vigilante sobre el plan de stake de OddsHub. Todo lo que OddsHub ya sabe hacer
(tope por apuesta, valor de la unidad, fracción de Kelly) se configura en
OddsHub (Ajustes → Staking plan) y la extensión no lo repite. Así OddsHub
funciona igual en el móvil, sin la extensión.

La extensión **lee ese plan de OddsHub** cada vez que abres Ajustes → Staking
plan (banca, Kelly, máximo por apuesta y "1 unit is worth"). El icono muestra
el plan leído.

## En el terminal
- **EV > 20 %:** el stake se recalcula como Kelly con el EV limitado al 20 %,
  a partir de la cuota, y nunca por encima del stake de OddsHub (así su tope
  por apuesta se mantiene). Si OddsHub muestra el dinero, también se ajusta.
- **Dinero:** `stake 1.4u · 7€`, con el valor de la unidad de OddsHub. OddsHub
  solo lo muestra una vez registrada la apuesta; si algún día lo muestra en la
  fila, la extensión no lo repite.
- **Avisos:** `⚠ EV>20`, `⚠ EV<5` (por debajo del EV mínimo) y `⚠ cuota>5` en rojo. La cuota se deduce de
  `fair × (1 + EV)`.
- Pasando el ratón por encima se ve el stake original de OddsHub y por qué se
  ha cambiado.
- **Filas repetidas ocultas (1.72.0, temporal):** si OddsHub enseña la misma
  apuesta varias veces (mismo partido, apuesta, casa y cuota), se queda la
  primera y las demás se ocultan (solo con CSS, no se borra nada); debajo de su
  edad pone cuántas («+3 rep.»). Se quita en Ajustes → General → «Ocultar filas
  repetidas del terminal».
- **Hacia dónde se ha movido Pinnacle (1.64.2):** debajo de la columna de
  apertura de OddsHub («2.00 → 1.56 · sharp -22%») sale «Pinnacle ↑5.9% ↓4.7%
  ↑0.4% = ↑1.3%»: los tres últimos cambios del fair sin margen de esa apuesta,
  del más antiguo al más reciente, y su total. ↓ = Pinnacle la baja (a favor,
  confirma el valor); ↑ = la sube (en contra). Menos de un 1% es ruido. Verde
  si el último movimiento de verdad (1% o más) y el total van a favor, rojo si
  los dos van en contra, ámbar si no coinciden. Si después del último cambio
  Pinnacle solo ha movido el límite (sin tocar la cuota), se añade
  «· lím ↑€500». Al pasar el ratón, la hora y las cuotas de cada cambio.
- **Cuánto lleva Pinnacle sin moverse (1.63.2):** sin abrir nada, la extensión
  pide a OddsHub el detalle de cada fila visible, el mismo que enseña el panel
  al abrirla (`/api/realtime/detail`, con su historial de Pinnacle), de una en
  una cada 1,5 s y cada fila otra vez a los 30 s; solo con la pestaña a la
  vista. Saca de qué partido, mercado y línea es cada fila de los propios
  datos del terminal (`/api/terminal/value-bets`: `eventId`, `market.name`,
  `market.hdp`, `betSide`, casa y cuota; en Totals home = over y away =
  under; si al abrir una fila OddsHub lo nombra distinto, lo aprende). Si alguna fila no la
  reconoce, abrirla (clic) también vale: lee el panel. La columna «updated …»
  de OddsHub (que solo dice que algo cambió; el qué, al pasar el ratón) pasa a
  enseñar a la vista `Luckia: hace 5m`, cuándo cambió por última vez la cuota
  de la casa, y debajo la fila enseña
  `Pinnacle: hace 1m 37s`, un contador en verde (menos de 1 min), ámbar (menos
  de 5) o rojo. Si el fair de la fila no es el del último movimiento (la fila
  se queda atrás del panel), añade en rojo `fair 1.685 → EV +6.8%`: el EV con
  el fair nuevo. Solo de las apuestas que has abierto; mientras el panel está
  abierto se va actualizando. Ojo: que Pinnacle no se mueva no siempre es que
  esté desactualizado, un mercado tranquilo puede pasar minutos igual. Se
  apaga en Ajustes → General.

## Comprobador de cuotas (2.6.0)
Cada 3 minutos (se cambia en Configuración → OddsHub) mira en la propia casa si
la cuota de cada apuesta de la tabla sigue en pie, y lo pone junto a ella:
- `✓` sigue igual (verde).
- `▲ 2.15 · EV +9.1%` ha subido. `▼ 1.95 · EV +5.4%` ha bajado: en naranja si
  aún llega a tu EV mínimo, en rojo si no. El EV es el nuevo, con el fair que
  tiene OddsHub en ese momento.
- `✗ ya no está`, `✗ suspendida`, `✗ empezado`.
- `?` sin comprobar; al pasar el ratón dice por qué.

Abajo a la izquierda sale el resumen; al pulsarlo comprueba al momento. Una
apuesta que acaba de entrar en la tabla se comprueba enseguida. Solo trabaja
con OddsHub a la vista; al volver a la pestaña comprueba si ya toca.

En las filas que juntan PAF, Speedybet y LeoVegas, el botón de cada casa
lleva su propio resultado.

**Casas:** PAF y Speedybet (mismas cuotas, una sola consulta), Luckia (2.7.0) y PokerStars (2.10.0). Las demás salen
con `?`, también LeoVegas: es la misma plataforma, pero sus cuotas a menudo son otras. **Mercados:** ganador, empate, empate no válido, hándicap asiático, más/menos
y totales por equipo, de partido o de una parte, y córners y tarjetas. No los
de jugadores. Si no reconoce la apuesta o el mercado con seguridad pone `?`,
no «ya no está».

Lee la fuente pública de cuotas que usa la web de la casa: sin tu cuenta, sin
abrir pestañas y sin tocar el boleto. Agrupa los partidos y, si la casa pide
esperar, para 10 minutos. Está en `comprobar.js`; pruebas:
`tests_extension/comprobar.test.js`.

**Luckia** no tiene fuente pública: se lee la página del partido
(`apuestas.luckia.es/apuestas/eventos/<nombre>/<número>/`), sin tu cuenta, de
una en una y con 3 s entre cada una. Solo si el enlace de OddsHub lleva al
partido; si no, `?` y al pasar el ratón se ve el enlace. Si Luckia pone una
comprobación o rechaza la petición, para 10 minutos; no la salta. Los nombres de
los mercados de fútbol salen de una página de verdad; los de baloncesto, de sus
justificantes; los de otros deportes, si no los reconoce, `?`.

**PokerStars** (2.10.0): la misma fuente que lee su página
(`betting.pokerstars.es`), sin tu cuenta. El enlace de OddsHub dice deporte,
competición y partido; de sus listas sale el número y de ahí, todos los
mercados. En las tarjetas «Más», el EV va con el fair de PokerStars. En fútbol y
balonmano, un «Enfrentamiento directo» sin empate no se da por bueno: `?`. Un
partido que ya no está en su lista también sale `?`: puede haber empezado.

## En la ventana Track bet
- Con EV > 20 %, el campo **Stake** se ajusta solo con la misma regla cada vez
  que OddsHub lo rellena. La etiqueta muestra el stake y el dinero
  (`STAKE → 1.4u · 7€`) y, si se ha ajustado, el de OddsHub (`(OddsHub 2u)`).
- Si escribes tú un stake, o el dinero en la casilla de debajo, se respeta tal
  cual.

## My Bets: pendiente por casa
Encima de la tabla de apuestas de My Bets aparece lo que tienes pendiente en
cada casa y el total, en unidades y en dinero:
`Retabet ES 7.2u · 36€ (5) · Winamax ES 1.1u · 5.5€ (1) · Total 8.3u · 41.5€ (6)`.
Se actualiza solo al resolverse o borrarse apuestas. Cuenta las filas que
OddsHub tiene cargadas en la tabla. El dinero de cada apuesta va a la unidad que
había cuando la hiciste (su hora «placed»): si subes de 6 a 7 €/u, las que
ya estaban abiertas siguen contando a 6 €. Lo mismo en Casas y saldos («En
apuestas» sin escribir y la propuesta de reparto).

Cada fila lo dice junto al stake: `2u · 12€ · 6€/u`, en naranja si esa
unidad no es la de ahora. Si tienes pendientes a unidades distintas, la barra
lo resume en naranja: `4 a 6€/u · 2 a 7€/u`.

## Tarjeta en directo de las alertas (2.1.0)
Al abrir una apuesta desde «📡 Alertas» o «Buscar en OddsHub», la tarjeta de la casa enseña:
- **El marcador** y el periodo, y **cuánto hace de la última lectura** de OddsHub (verde, naranja
  o rojo). Con la pestaña de la casa delante, pide las cuotas cada 2 s y el marcador cada 8 s
  (cada 4 s pasados 15 min o minimizada; cada 10 s con la apuesta hecha), sin pasar de 40 peticiones por minuto entre todo.
- **Todas las líneas** de ese mercado que se ven en la página (`lines.js`), con su cuota, su EV y su
  stake, y marca la de más valor: «Apuesta a esta». Si la casa cambia una línea o una cuota,
  se vuelve a leer al momento.
- **Al pulsar una línea**, calcula su stake y te lleva a ella en la página (con un marco verde).
  No pulsa ni cambia nada en la casa. Si la metes en el boleto, manda la línea del boleto.
- **El marco verde sale solo** (2.11.0): en la línea de más valor o, si ninguna llega al EV mínimo,
  en la que abriste (la tarjeta sigue diciendo que no apuestes). La página baja hasta ella una vez.
  Antes, sin valor, no marcaba nada; y si estaba fuera de la pantalla, no se veía.
- **Deja de recomendar** si los datos tienen más de 20 s (en directo) o la casa cierra el mercado.
- Una línea solo cuenta si su título es el de ese mercado (ni mitades, ni equipos, ni córners…),
  están los dos lados y sus cuotas cuadran entre sí, con Pinnacle y con las demás líneas. Si no puede
  leer la página, lo dice y usa las líneas de OddsHub para esa casa. «Copiar boleto
  (diagnóstico)» incluye qué ha leído y qué ha descartado.

Las apuestas abiertas desde OddsHub siguen con la tarjeta de siempre, y desde la 2.9.0 también
con el **marco verde** en la página de la casa:
- Marca la opción de tu apuesta y lleva la página hasta ella, una vez. Sigue ahí si la casa cambia
  la cuota, y se quita si la línea desaparece, al hacer la apuesta o al cerrar la tarjeta.
- Ganador, empate, empate no válido, hándicap y más/menos: del partido, de una parte, de un equipo,
  de córners o de tarjetas. No los de jugadores.
- Solo si está seguro: esa línea exacta, en ese mercado y con una cuota parecida a la justa. Si no,
  no marca nada, y «Copiar boleto (diagnóstico)» dice qué ha descartado y por qué.
- Como en las alertas, despliega la sección del partido en Paf y Speedybet y la lista de líneas en
  Winamax. Si en Paf o Speedybet la línea está detrás del slider, marca el slider. No pulsa ninguna cuota.
- Pruebas: `tests_extension/recuadro.test.js`.

## Tarjeta con la apuesta en la casa
Al abrir el enlace de una casa desde OddsHub, abajo a la derecha de la página
de la casa aparece una tarjeta con la apuesta (selección, mercado y partido),
la cuota de OddsHub, la justa y el EV, y una casilla **"Cuota aquí"**:
- Lee la cuota: del boleto en Retabet, PokerStars, Betfair, Luckia, Winamax, PAF y 888sport, y de la
  página en las demás casas (compruébala). Si no puede, usa la de OddsHub y
  dice por qué (boleto vacío, la selección ya estaba, otra apuesta…). Puedes
  escribir la que ves.
- **Copiar boleto (diagnóstico)** (1.65.0), al pie de la tarjeta: copia cómo
  es el boleto de esa casa (etiquetas, clases, textos cortos, la cuota y el
  importe escrito) y, si ya está, el justificante de la apuesta hecha. No
  copia saldo, usuario, correo ni números largos. Sirve para pegárselo a
  Claude y que escriba el lector de esa casa.
- **EV mínimo (5 %; 10 % con cuota mayor de 3):** por debajo dice **No apuestes** y no deja copiar. Muestra
  la cuota mínima para apostar (fair × 1,05). También se aplica al importe que
  se copia solo y al aviso `NO` del icono.
- Calcula al momento el stake en unidades y euros, o avisa de **Sin valor**
  si la cuota está por debajo de la justa.
- En Retabet, PokerStars, Betfair y Luckia, en cuanto lee la cuota del boleto
  **copia el importe solo** y la tarjeta lo confirma ("✓ Copiado 5,40 € — pega
  con Ctrl+V"), o dice por qué no (sin valor de unidad, no se pudo copiar…).
- **Copiar importe** lo copia listo para pegar (en las demás casas, siempre con
  el botón).
- Se mueve arrastrando la barra de arriba, y **cada casa recuerda su sitio**.
  Doble clic en la barra la devuelve a la esquina.
- `–` la minimiza a una pastilla (en el mismo sitio; también se arrastra);
  `×` la cierra para esa apuesta.

- **Lo que apuestas de verdad:** si en el boleto (Retabet, PokerStars, Betfair,
  Luckia) escribes otro importe que el copiado, la tarjeta lo dice («En el
  boleto: 7,5 €») y eso es lo que se rellena en el Track de OddsHub, no el
  importe sugerido. El Track guarda las unidades con 4 decimales, para que
  10 € a 6 €/u sean 10,00 € en OddsHub (con 2 decimales salían 10,02 €).
  En Betfair, al hacer la apuesta se lee además el resguardo («Apuesta
  realizada con éxito»): la cuota y la cantidad apostada que salen ahí son las
  que pasan a OddsHub («✓ Apuesta hecha: 14 € a 2.3»), aunque escribieras el
  importe y apostaras tan rápido que la tarjeta no llegara a leerlo.
- **Una apuesta repartida entre casas** (Paf y luego Speedybet, por ejemplo): lo que
  ya pusiste en una (con su justificante leído o su Track guardado, en las últimas
  6 horas) se resta en la siguiente: la tarjeta dice «Ya llevas 5 € en PAF a 2,5» y
  copia solo el resto. Si ya cubre el stake, dice «Ya la tienes puesta» y no copia nada;
  «No la metí» olvida lo apuntado y vuelve el stake entero. El recibo se lee también si ya
  te has ido a otra pestaña. Si no lo ve, en la otra casa sale lo que escribiste en el
  boleto y tú dices «La metí» o «No la metí».
  A OddsHub pasa **una sola apuesta**, en la casa del Track que tengas abierto, con los
  importes sumados y la cuota media según lo que pusiste en cada una (5 € a 2,50 y 4 € a
  2,40 = 9 € a 2,456). Lo que ya guardaste en otro Track no se suma otra vez: lo dice, y
  «Sumar aquí también» lo suma si aquel no llegó a guardarse o lo vas a borrar.
  Si la línea es distinta en cada casa, no se suman. Cada boleto sigue
  entrando en BetTracker por separado, con su casa, su cuota y su importe.

Funciona en las casas españolas habituales (Winamax, PAF, Betsson, Codere,
888, LeoVegas, DAZN Bet, Speedybet…). La tarjeta va en un contenedor aislado y
no lee ni cambia nada de la página de la casa. Se puede desactivar en el icono.

## Casas y saldos
Icono de la extensión → **Casas y saldos** (se abre en una pestaña):
- **Historial por casa:** unidades apostadas (30 días y total), nº de apuestas,
  % del total y resultado. Sale del CSV de OddsHub (botón "Importar CSV") y de
  lo que vas viendo en My Bets, que se guarda solo.
- **Beneficio por casa:** gráfica del resultado acumulado de cada casa (las
  apuestas resueltas del CSV y de My Bets), en unidades o en € (cada apuesta al
  valor de la unidad de su fecha), de todo, 30 o 7 días. Las curvas están
  suavizadas pero se quedan planas cuando no apuestas en esa casa; al pasar el
  ratón (o el dedo) ves el valor exacto de cada casa en ese momento. Pulsa una
  casa en la leyenda para quitar o poner su línea ("todas", "ninguna", "solo
  total"); el eje vertical se ajusta a las líneas que se ven. La línea
  discontinua es el total. Se acuerda de lo elegido.
- **Valor frente al cierre:** debajo de la gráfica, por casa y en el mismo
  periodo y unidad: apuestas con cierre, CLV (tu cuota frente al "Closing Fair"
  sin margen, por unidad apostada; verde desde 3 %), lo esperado según el
  cierre, lo real y la diferencia (suerte). Las nulas cuentan en el CLV (la
  cuota era buena o no) pero no en lo esperado ni en la suerte: devolvieron el
  dinero y no podían ganar nada.
- **Rendimiento:** el yield (beneficio por cada unidad o euro apostado) de
  todo, 30 o 7 días: recuadros con yield, esperado por el cierre (CLV),
  beneficio, apostado, % de acertadas y cuota media, y una frase que dice si va
  bien (ganas y el cierre ve valor), si es mala racha (el cierre ve valor pero
  aún no ganas), si puede ser suerte o si va mal. Gráfica del **yield
  acumulado** (empieza a las 15 apuestas) frente al esperado por el cierre y al
  de las últimas 100 apuestas, y tabla de **yield por** casa, deporte, rango de
  cuota o mercado (por familias: tarjetas, córners, totales…), con barra y CLV;
  en gris las filas de menos de 10 apuestas. Deporte y mercado salen de las
  importaciones del CSV desde la 1.52.0.
  Cuadra con el Profit de OddsHub: cuenta todas las casas (también las
  eliminadas de la tabla) y lo apostado como OddsHub (las nulas no cuentan y
  las medio ganadas o medio perdidas cuentan la mitad).
- **CSV y My Bets:** el CSV manda. Lo visto en My Bets solo resuelve las que
  el CSV tenía pendientes y añade las apuestas posteriores a la última del
  CSV; una fila de My Bets anterior que no casa con ninguna es la misma
  apuesta escrita de otra forma y no se cuenta dos veces.
- **Saldos sin actualizar:** encima de la tabla salen en naranja las casas
  activas cuyo efectivo o en apuestas lleva más de 24 h sin leerse ni
  escribirse, y bajo cada casilla el "actualizado hace…" se pone naranja.
- **Exportar a Bet-Analytix:** eliges el CSV de OddsHub y salen botones para
  descargarlo todo (`betanalytix-AAAA-MM-DD.csv`) o un mes
  (`betanalytix-AAAA-MM.csv`), cada uno con cuántas apuestas lleva. Usa la plantilla de importación de Bet-Analytix
  (el mismo formato que el bot): fecha, deporte, selección legible ("Over 2.5
  (Stoke City vs Millwall FC)", "Stoke City -1.5", "Czechia Over 2.5 bookings"),
  cuota, stake en € (al valor de la unidad de cada fecha) o en u, estado W/L/R
  (R = devuelta; HW/HL medias), cierre justo de Pinnacle (sin margen, como el
  CLV de OddsHub) y probabilidad justa. La casa, la liga, el EV y la hora del
  partido van en el comentario (Bet-Analytix rechaza la fila si Bookmaker o
  Competition no existen ya en tu cuenta). Recuerda qué apuestas resueltas has
  exportado y no las repite; las pendientes solo salen si lo marcas.
  **Fecha:** la de la apuesta, o "la del partido (como OddsHub)": la tabla
  "Per day" de OddsHub cuenta cada apuesta el día de su partido (comprobado:
  los 21 días de noviembre coinciden), así días y meses cuadran con ella.
- **Eliminar casas:** la × al final de cada fila la quita de la tabla, la gráfica
  y la propuesta, y borra su efectivo y lo en apuestas escritos. Sus apuestas
  siguen en el historial: se recupera con "↺" debajo de la tabla.
- **En juego:** lo pendiente en cada casa, leído al abrir My Bets → abiertas.
- **Leer saldos (nada se lee solo):** el botón **Leer** de cada fila abre la
  página de apuestas abiertas de esa casa, y **Leer todas** va casa por casa:
  guarda el efectivo y lo que hay en juego de una y pasa a la siguiente, sin
  cerrar pestañas (la próxima vez usa las mismas). Al lado del botón pone cuáles
  se han leído. Una casa que pide iniciar sesión sale en «inicia sesión en…» y
  se lee cuando entras; de la que no enseña nada en 45 s, pasa. La extensión nunca
  usa ni guarda contraseñas. En esas páginas sale abajo a la izquierda "En juego
  X € · Saldo Y € · Total Z € [Leer]", y la extensión guarda solo el efectivo y
  lo que hay en juego en cuanto la página se queda quieta (y otra vez si cambia,
  durante 10 minutos). Si entras por tu cuenta, el cuadro sale igual pero solo
  guarda al pulsar su botón **Leer**.
  - Efectivo: exacto en Retabet, Betfair (sin bonos), Luckia, PokerStars (bloque
    "Balance"), Winamax (sin freebets), PAF (botón del perfil) y LeoVegas (botón
    del saldo) y 888sport (su menú de cuenta); en las demás, un "Saldo" con su cifra,
    marcado "compruébalo".
  - En juego: Betfair (Mis apuestas → Abiertas) y Retabet (Mis apuestas →
    Activas): desliza hasta el final, va sumando según aparecen. Winamax
    (historial): pasa por todas las páginas. PokerStars: panel Mis apuestas →
    Abiertas. Luckia: panel de tickets, filtro "todas". 888sport: Mis apuestas →
    Apuestas abiertas (ver 2.5.9).
  - PAF y LeoVegas: abre directamente "Mis apuestas" (#bethistory) y suma el
    importe "Apuesta" de los cupones "Pendiente" / "0 de 3 finalizadas", por ID
    de cupón (si sale "Mostrar más", púlsalo hasta el final). Si te pide iniciar
    sesión, al entrar te devuelve a "Mis apuestas". Speedybet: lectura genérica
    (apuestas con "Apuesta/Importe" que no pone ganada/perdida), compruébala.
- **Efectivo y En apuestas:** escribe en cada casa lo disponible y lo que
  tienes apostado pendiente, de todas tus estrategias (OddsHub, drops…), en €
  o en u, o usa Leer. La tabla no se redibuja mientras escribes. La banca real es la suma. "En juego OddsHub" es solo informativo.
  Puedes añadir casas o cuentas y desmarcar "Activa" en las limitadas.
  **LeoVegas: cuenta cerrada (baneada, diciembre 2026).** Sale como «cuenta
  cerrada», no activa: el plan saca lo que quede y «Leer todas» la salta. Sus
  enlaces de OddsHub se siguen usando solo para sacar el número de partido de
  Speedybet. Si algún día vuelve, marca «Activa» otra vez.
- **Aguanta:** días que te dura el efectivo de cada casa a tu ritmo de las últimas
  2 semanas (rojo < 2 días, naranja < 5).
- **Propuesta de reparto:** reparte lo que hay en cada casa (efectivo + en
  apuestas, que vuelve ahí al resolverse) según dónde apuestas en los últimos 30
  días, con un colchón de 5 apuestas al máximo en cada casa activa. Si no hay
  dinero para ese colchón en todas, baja (hasta 2 apuestas al máximo) y el resto
  sigue al volumen, en vez de repartirse a partes iguales. Solo propone mover
  efectivo ("Retira 40 € de Winamax → ingrésalos en Luckia"), redondeado a 5 €.
  Lo que quede en casas no activas, a tu banco.
- **Quiero ingresar X €:** escribe cuánto vas a meter y te dice en qué casas
  ("Ingresa 60 € en Retabet, 25 € en Winamax…"): va a las casas activas que más
  por debajo están de su objetivo (contando ya el dinero nuevo), en múltiplos de
  5 € y al menos 10 € por casa, para que sean pocas transferencias. La propuesta
  de reparto de debajo se recalcula como si ya estuviera dentro. "Ya lo he
  ingresado" suma esas cantidades al efectivo de cada casa.
- **Una fila por casa:** "PAF" y "PAF ES", "LeoVegas" y "LeoVegas ES", o
  "Betfair ES" y "Betfair Sportsbook" (1.61.1), son la misma cuenta y salen juntas (con el nombre ES). Solo cuenta como no activa si
  las desmarcas todas; al marcar o desmarcar se cambian a la vez.
- **Valor de la unidad por fechas:** OddsHub solo guarda unidades, así que aquí
  queda apuntado cuánto valía la unidad en cada momento (5 € desde el 10/11/2026,
  6 € desde el 21/11/2026 por la mañana). Cada apuesta se pasa a euros con el
  valor de su fecha (resultado por casa y total). Los cambios de "1 unit is
  worth" en OddsHub se apuntan solos; se pueden añadir o corregir a mano.
  **📋 Copiar para BetTracker** copia esta tabla (una línea por valor,
  `2026-11-21 08:00 = 6`) para pegarla en el bot de BetTracker: sus gráficas de
  OddsHub pasan cada apuesta a euros con ella, igual que el CSV para Bet-Analytix.
- **¿Subo el stake?:** con tu banca real (efectivo + en apuestas) te dice si subir,
  mantener o bajar la unidad. El stake sigue a la banca, no a la racha:
  sube solo cuando la banca está un 20 % por encima de la que corresponde a tu
  unidad (unidad × 100), como mucho una vez por semana; baja en cuanto cae un
  15 %. La nueva unidad es el 1 % de la banca, redondeada a 0,50 € hacia abajo.
  Con el CSV importado compara lo ganado en 30 días con lo que predice el
  cierre, para separar racha de ventaja, y frena la subida si tu valor frente
  al cierre baja del 3 %.

## Enlaces de Retabet, Luckia y LeoVegas
- `apuestas.retabet.es/...` se abre en `madrid.retabet.es/...`, con la misma
  ruta del partido.
- `apuestas.luckia.es/...` (donde no se puede iniciar sesión) se abre en
  `www.luckia.es/apuestas/`, que no tiene páginas por partido: al pulsar el
  enlace se copia un trozo del nombre del equipo para pegarlo en el buscador,
  como en Betfair.
- `888sport.com/sport/basketball/.../a-vs-b-e-8740250/` (888 internacional,
  1.71.0) se abre en `888sport.es/basketball/.../a-vs-b-e-8740250/`: 888sport.es
  abre la misma ruta en inglés sin `/sport`.
- `www.888sport.es` (1.70.1): OddsHub solo enlaza la portada; al pulsar el
  enlace se copia un trozo del nombre del equipo para el buscador (y la
  tarjeta tiene los botones «Buscar»), como en Betfair.
- `leovegas.com/<país>/...#event/<id>` (LeoVegas sin sufijo, la internacional)
  se abre en `www.leovegas.es/apuestas-deportivas#event/<id>`: mismo partido
  en la web española. Se cambia al pulsar el enlace en OddsHub.
Las de Retabet y Luckia se pueden desactivar en el icono.

## Volver a la apuesta tras iniciar sesión (todas las casas)
Muchas casas te llevan a la portada al iniciar sesión y pierdes el partido del
enlace. Si en los 10 minutos siguientes a pulsar el enlace en OddsHub acabas en
la portada de esa casa (también si inicias sesión en una ventana sin que se
recargue la página), la extensión te devuelve al partido: como mucho dos veces
por apuesta y nunca dos veces en 5 s, para que no pueda entrar en bucle.
No lo hace:
- mientras haya una casilla de contraseña a la vista ni en páginas de acceso,
  registro, depósito o retirada;
- en páginas que no son la portada (Mis apuestas, una liga…);
- nunca en Luckia (sus enlaces de OddsHub no abren el partido), ni tampoco sale
  allí el botón. En Betfair, solo si OddsHub no trae la fila de "Betfair
  Sportsbook": con ella, su enlace (betfair.com) abre el partido en betfair.es,
  y se vuelve a esa misma página. Si el enlace acaba en la portada, sale el
  botón pero no te lleva solo;
- si el enlace de OddsHub no lleva a un partido;
- si cerraste la tarjeta, o si después pulsaste **Leer** en Casas y saldos.
En PAF, LeoVegas y Speedybet (Kambi) te devuelve desde cualquier página a la
que caigas, como antes; y si pulsaste **Leer**, a "Mis apuestas". Si aun así
acabas en otra página, la tarjeta tiene el botón **↩ Volver a la apuesta**.

## Ocultar los avisos de la DGOJ
Oculta en pantalla, solo en tu navegador, las franjas con el aviso obligatorio
("La ludopatía es un riesgo del juego. Solo para mayores de 18 años.
www.juegoseguro.es"), como la de arriba en Betfair, en las casas y en
Sofascore (su ventana "Juego más seguro" / "Juega con responsabilidad", con el
fondo oscuro que la acompaña). Los que salen como ventana unos segundos se ocultan en el momento en
que aparecen. Solo quita el bloque del aviso y los contenedores que no tienen
nada más (o la ventana entera si lo único que añade es "Cerrar" o la cuenta
atrás); nunca el resto de la página.
Reconoce también los mensajes de la resolución de la DGOJ de 18/09/2026 (BOE
6/10/2026, obligatorios desde el 5/12/2026): «La probabilidad de ser un
jugador que pierde dinero es del 75 %», «Las pérdidas del total de jugadores
superan en 4 veces sus ganancias» y «El juego es un riesgo», en el recuadro
nuevo de 4-5 líneas (cada línea puede ser un elemento aparte: se oculta el
recuadro entero, no línea a línea). En PokerStars quita la franja de arriba
(`.top-rg-banner`) y la ventana que sale al entrar, y devuelve el scroll a la
página (su ventana la bloquea mientras está abierta). Lo oculto sigue
oculto aunque la casa lo vuelva a abrir después con su propio estilo
(PokerStars abre su ventana cuando ya estaba oculta), y el fondo oscuro que
crea al abrirla también se quita. También cuando el
aviso de esa ventana es una imagen (el recuadro gris con el texto): se
reconoce por su texto alternativo o el nombre del archivo, y solo dentro de
una ventana, nunca una imagen de la página. Nunca esconde lo que sirve para
entrar o registrarse («Acceder», «Entrar», «Regístrate», «Alta» o la casilla
de contraseña): si el aviso está en la misma barra (Luckia), se quita solo
el texto del aviso y la barra se queda. Si la barra se pinta después del
aviso (Luckia la dibuja un poco más tarde), en cuanto aparece se vuelve a
mostrar y solo se oculta el aviso.
Se puede desactivar en Configuración → En las casas → «Ocultar avisos de la
DGOJ».

## Reglas de las casas
Cuando la casa liquida distinto que Pinnacle (de donde sale el fair de OddsHub),
la tarjeta de la apuesta lo avisa en naranja (las tarjetas de PokerStars, solo con su fair).
- **PokerStars, tarjetas:** cuenta tarjetas, como mucho 2 por jugador (lo pone
  el propio mercado: «MÁX. 2 POR JUGADOR»): roja directa = 1, doble amarilla y
  roja = 2. Pinnacle cuenta «bookings»: amarilla 1, roja 2, la segunda amarilla
  no cuenta, hasta 3 por jugador. Cada roja suma uno menos en PokerStars, así
  que sus «Más» valen menos que lo que dice OddsHub y sus «Menos», algo más.
  La tarjeta calcula el fair con la regla de PokerStars (Poisson con las
  amarillas que da el fair de OddsHub y una tasa de rojas habitual: 0,17 por
  partido) y, para los «Más», calcula el stake con él: Más de 4.5 del partido
  ≈ −4 % de EV, Más de 5.5 ≈ −7 %, Más de 2.5 de un equipo ≈ −3 %. Los «Menos»
  solo lo enseñan (no se sube ningún stake). Se puede quitar en Configuración
  → Reglas de las casas.
  **También en OddsHub (1.53.0):** en el terminal, cada fila «Over … Bookings»
  de PokerStars ya sale con su EV con la regla de PokerStars: el EV de OddsHub
  tachado y a su lado, grande, «PS +1.4%» (en rojo si queda por debajo de tu
  EV mínimo o sin EV, en naranja si aún lo supera; desde la 1.53.1), «PS
  tarjetas» junto al stake y el stake rebajado con él (a 0 sin EV),
  así no hace falta entrar en PokerStars para ver que no compensa. Al pasar el
  ratón por el stake se ve el fair con su regla y el EV de OddsHub. Los
  «Menos» y las demás casas no cambian. El cálculo es el mismo en las dos
  páginas (`cardsrule.js`).
  **Más claro (1.60.5):** el EV de OddsHub de la fila (el «+14.8%» del que sale
  el stake, no otra cifra como «sharp +2.8%») sale tachado en rojo y a su lado
  «✓ EV en PokerStars +10.3% · llega al 7%» en verde, o «✗ … no llega al 7%» /
  «sin EV» en rojo, con tu EV mínimo. Junto al stake, «fair PokerStars 2.72».
  En los «Menos», un aviso verde pequeño «▲ EV en PokerStars +18.2% (mayor)»
  (el stake no se toca). Al pasar el ratón por el EV, la explicación (ⓘ).
  **1.60.6:** el fair de OddsHub de la fila (la columna y el «fair 2.61» bajo el
  EV) se sustituye por el de PokerStars, en rojo en los «Más» y en verde en los
  «Menos» (al pasar el ratón, el de OddsHub). Y si OddsHub vuelve a pintar el EV
  o el fair, las marcas se ponen otra vez.
- **Tus avisos:** en Configuración → Reglas de las casas, casa (parte de su web
  o nombre, vacío = todas), palabras que debe tener la apuesta o el partido y
  el texto del aviso.

## PokerStars: mercados de tarjetas
Para "Over 5.5 Bookings" PokerStars usa "MÁS/MENOS DE 5.5 PUNTOS POR TARJETAS
(MÁX. 2 POR JUGADOR)", y para un equipo "EQUIPO 1: …" (local) o "EQUIPO 2: …"
(visitante). Al llegar desde OddsHub con una apuesta de tarjetas, la tarjeta te
dice qué mercado buscar y deja copiada la palabra «tarjetas» (cada vez que abres
el partido; también hay un botón **Copiar «tarjetas»**). Pégala en el buscador del
partido y la extensión baja hasta ese mercado y lo marca en azul, con la opción
Más o Menos en verde. Cuando pulsas una opción de ese mercado, la página sube
sola hasta el boleto, donde se pone el importe (si no encuentra el boleto, sube
arriba del todo). No pulsa ni cambia nada de la página, solo desplaza; el botón
**Ir** te vuelve a llevar al mercado.

## Retabet, PokerStars, Betfair, Luckia, Winamax y PAF: cuota real y stake al portapapeles
- **Speedybet (1.74.0):** OddsHub no da enlace al partido de Speedybet, pero
  es Kambi, como PAF y LeoVegas, con el mismo número de evento. Al pulsar
  Speedybet, la extensión coge el número del enlace de PAF o LeoVegas de esa
  misma apuesta (`paf.es/apuestas#event/1028339557`) y abre
  `speedybet.es/betting#event/1028339557`. En la tabla, la de PAF es otra
  fila del mismo partido (mismo `data-event-id` de OddsHub); si esa fila ya no
  está a la vista, usa el número que vio antes (lo mira cada 3 s). Si no hay
  ninguna de PAF/LeoVegas de ese partido, deja el enlace como estaba (1.74.2). En Speedybet lee el
  boleto como en PAF (Kambi).
- **888sport (1.73.0, boleto en 1.73.1):** lee la cuota del «Talón de
  apuestas» (con el número del evento, para no confundirla con otra apuesta
  del boleto) y el importe que escribes. Con el boleto oculto (ventana
  estrecha), la de la selección marcada en la página del partido. El número
  del evento sale del enlace de OddsHub (`…-e-8762105/`). Los enlaces que abren
  el partido ya no copian los nombres de los equipos. Aún no lee el
  justificante: falta un «Copiar boleto» con la apuesta ya hecha a la vista.
- **Diagnóstico más útil (1.73.0):** cada caja tiene su propio límite de
  líneas, el boleto sale primero y las listas largas de mercados se resumen en
  una línea (dejando la selección marcada). Antes la página de mercados de 888
  se comía todo y el boleto no llegaba a copiarse.
- **Lectura al momento en todas las casas (1.71.1):** si el boleto está vacío
  al abrir el enlace (sigue vacío en dos vistazos, o a los 2 s), lo que añades
  se lee al momento. Antes la extensión pasaba hasta 7 s «mirando qué había» y,
  si la cuota se había movido más de un 5% respecto a OddsHub, la tomaba por
  una apuesta que ya estaba y no la leía (PAF, Betfair…). Lo que sí estaba en el
  boleto al abrir el enlace se sigue tratando como antes.
- **Justificantes de PAF y Luckia (1.70.0):** PAF (Kambi, «¡Tu apuesta se ha
  realizado!») trae el número del evento: solo cuenta si es el del enlace de
  OddsHub. Luckia («Apuesta realizada con éxito») no lo trae: solo una apuesta
  simple que aparece después del enlace y a una cuota cerca de la de OddsHub.
  Con esto todas las casas que usas pasan la cuota e importe reales al apostar.
- **Justificantes de Winamax y PokerStars (1.69.0):** con «Apuesta realizada»
  (Winamax) o «Tu apuesta se realizó con éxito» (PokerStars) a la vista pasan a
  OddsHub la cuota y el importe con que se hizo. No dicen el partido, así que
  solo cuentan si aparecen después de abrir el enlace de OddsHub y con una
  cuota cerca de la suya (±15%).
- **Justificante de Retabet (1.68.0):** con «Boleto realizado» a la vista pasan
  a OddsHub la cuota y el «Importe apostado» con que se hizo la apuesta, como en
  Betfair. Solo si es una apuesta simple del partido del enlace (el número del
  evento coincide); el justificante de la apuesta anterior no cuenta.
- **PAF (1.67.0):** su boleto es de Kambi (el mismo que LeoVegas): lee la
  cuota (`mod-KambiBC-betslip-outcome__odds`) y lo que escribes en el importe
  (`mod-KambiBC-stake-input`); reconoce la apuesta por su cuota.
- **Winamax (1.66.0):** lee la cuota junto a la casilla de importe del boleto
  (`basket-stake-input`) y lo que escribes en ella; como Betfair, reconoce la
  apuesta por su cuota (cerca de la de OddsHub).
- **PokerStars (1.66.0):** lo que escribes en el importe (`biglietto_puntata`)
  ya pasa a OddsHub; antes no se veía esa casilla.
1. En OddsHub pulsa el enlace de la casa (en la fila o en "Open … ES" de
   Track bet). La extensión recuerda la cuota justa de esa apuesta y, si es el
   enlace de la fila, abre también su Track bet.
2. En la casa añade la selección al boleto. La extensión busca en el boleto la
   selección de ese mismo partido (por el número de evento del enlace), lee su
   cuota, calcula el stake (Kelly 25 % de 100u, EV máx. 20 %, tope 2u) y
   **copia el importe** al portapapeles, en euros enteros (`12`): parece más
   de jugador normal que `12,3`. Por debajo de 5 € va con un decimal, porque
   ahí un euro es mucho del stake (en Retabet siempre entero: no admite
   decimales). Se quita en Configuración → «Importes en euros enteros», y
   entonces va con un decimal: `12.3` en PokerStars y Betfair, `12,3` en Luckia.
   Lo que pasa a OddsHub es el importe redondeado, el que apuestas.
   Si la cuota del boleto se aleja más de un 35 % de la de OddsHub, se toma
   por otra apuesta (otro mercado) y no se copia. El icono muestra el
   importe (`9€`), `NO` si a esa cuota ya no hay valor, o `?` si el boleto no
   tiene ese partido o la selección está suspendida.
   En Betfair y Luckia, al pulsar el enlace se copia un trozo del nombre del equipo local
   (su primera palabra característica, 5 letras: "Odense", "Perei") para pegarlo
   en el buscador; la tarjeta muestra los dos equipos para copiarlos.
   En Betfair ES (sin la fila de Sportsbook) el enlace de OddsHub solo lleva a la portada (sin partido), así
   que se toma la selección que añades, la de cuota más parecida a la de
   OddsHub si hay varias, y nada si la cuota se aleja más de un 35 %.
   Lo que ya hubiera en el boleto al abrir el enlace se ignora: solo cuenta lo
   que añades después. Si la selección del partido ya estaba, quítala y vuelve
   a añadirla para que se copie.
3. Pega con Ctrl+V en la casilla de importe.
4. Vuelve a OddsHub: Track bet ya tiene la cuota real y el stake apostado.

En la casa la extensión solo **lee** la página: no escribe, no pulsa nada y no
añade nada (la única excepción es **Copiar historial**, y solo cuando lo lanzas
tú desde el icono). Funciona durante 30 minutos desde que pulsas el enlace en OddsHub,
y necesita el valor de la unidad para calcular el importe.

Al actualizar la extensión, las pestañas de OddsHub abiertas se recargan solas
para usar la versión nueva. Si alguna no lo hace, sale un aviso naranja
"recarga la página (F5)".

Si algo no funciona, abre el icono → **⚙️ Configuración → Diagnóstico**: dice en
qué paso se queda. "Copiar diagnóstico" copia los detalles para pasarlos al chat.

## Copiar historial (para BetTracker)
Lo que hacía la extensión aparte de BetTracker, ahora aquí (ya puedes quitar
aquella). Abre **Mis apuestas** en la casa y pulsa el icono. **Cada casa a su
manera**: el icono mira la dirección de la pestaña y enseña solo lo de esa casa.
- **Betfair**: abrir apuestas una a una (desplegar cada tarjeta).
- **Winamax**: pasar páginas copiando cada una.
- **PokerStars**: **Abrir y pasar páginas** — en cada página abre sus apuestas
  una a una (solo se abre una a la vez), las copia y pulsa «página siguiente».
- **Luckia**: **📋 Copiar esta página** abre y copia todas las apuestas de la
  página en la que estás; pasas tú de página y vuelves a pulsar. Cada apuesta es una tarjeta sin «ver detalles» (cerrada no
  enseña selección ni cuota): pulsa cada tarjeta, copia su detalle (debajo, en
  una ventana o en una vista propia), la cierra o vuelve a la lista, y sigue.
  **Abrir y pasar páginas** hace eso en cada página y pasa a la siguiente
  (botón «Siguiente», los números de página «1 2 3 … 7» —pulsa el siguiente
  al actual, que reconoce por su color—, o «Ver más» que añade más debajo: solo abre las nuevas;
  si no lo encuentra, «🎯 Enseñar el botón «página siguiente»»). Copia solo la
  ventana de cada apuesta, que lo tiene todo (la tarjeta cerrada se leería
  como otra apuesta).
  Su historial va dentro de un marco (iframe) de la página: el copiador, el
  guardado de la página y los clics reales entran en ese marco. Si falla, **💾 Guardar la página (.html)** descarga la página limpia (sin
  scripts, estilos ni lo escrito en los campos) para pasársela a Claude.
- Cualquier otra casa: todas las herramientas, y en el icono el orden en que
  probarlas: «Leer esta página»; si salen plegadas, «Empezar» (o
  «Enseñar el botón de desplegar»); si van por páginas, «Pasar páginas y
  copiar»; si nada va, «Guardar la página» para Claude.

Las herramientas:
- **Leer esta página** — le pregunta al tracker qué le falta de esa
  casa, lo lee en la página en la que estás y lo guarda, sin copiar ni pegar
  (hace falta el código del bot en Configuración → BetTracker). Ver 1.99.0.
- **📋 Copiar el texto de las nuevas** — lo mismo a mano: copia las que no
  tenías desde la última vez, para pegarlas en el bot o en /web. Al copiarlas no
  las da por guardadas: cuando las hayas pegado, pulsa **✓ Ya está pegado** en el
  panel. Si no llegas a pegarlas, la próxima vez vuelven a salir. Bajo el botón
  pone la fecha de la última copia pegada, con «olvidar» para empezar de cero.
- **Abrir apuestas una a una (Betfair, Luckia, PokerStars, Retabet…)** — «Desde la nº» y «Cuántas» (la nº 1 es la
  más reciente) → **Empezar**. Despliega cada apuesta y copia su texto.
  «🔢 Numerar» pone el número a cada una; si el desplegable es una flecha,
  «🎯 Enseñar el botón de desplegar» y pulsas en el de una apuesta.
  En casas donde solo se abre una apuesta a la vez (Luckia, PokerStars:
  abrir una cierra la anterior, o sale en una ventana que hay que cerrar) lo
  nota solo y va **una a una**: la abre, copia su texto, la cierra (la
  ventana con su «×»/«Cerrar» o Escape) y pasa a la siguiente. Más lento,
  pero completo; con ventana se acuerda para esa casa.
- **Pasar páginas (Winamax)** — «Cuántas páginas» → **Pasar páginas y
  copiar**, desde la página en la que estés. Si no encuentra el botón,
  «🎯 Enseñar el botón «página siguiente»».

El panel sale arriba a la derecha (no tapa la tarjeta de OddsHub) y al
terminar tiene **Copiar** y **Descargar .txt**: lo pegas en el bot o en /web de
BetTracker. Lleva delante el nombre de la casa (`BETTRACKER_CASA: Betfair`).
Cuando la casa no hace caso a un clic hecho por la extensión, pulsa con un clic
real a través del depurador del navegador: mientras copia sale la barra «se
está depurando este navegador», y se quita al acabar. Lo aprendido en cada casa
se ve y se olvida en Configuración → Copiar historial.

## Configuración
Icono de la extensión → **⚙️ Configuración** (o clic derecho en el icono →
Opciones): todos los ajustes en una página, que se guardan solos al cambiarlos.
El icono solo tiene el interruptor de encendido, el plan de OddsHub, el último
stake calculado y los botones de Casas y saldos y Configuración.
- **General:** extensión activada; abrir Track al pulsar el enlace.
- **Stake:** valor de la unidad (solo si no lo tienes en OddsHub), moneda, EV
  mínimo para apostar (5 % por defecto), EV máximo para el stake (20 %), aviso
  de cuota alta (5). 0 = desactivado.
- **En las casas:** copiar el stake, mostrar la apuesta en la casa, cuadro «En
  juego · Saldo · Leer», ocultar avisos de la DGOJ, Retabet → Madrid, Luckia →
  www.
- **Casas y saldos:** saldos en € o unidades; Bet-Analytix en € o unidades y
  con qué fecha; olvidar las apuestas ya exportadas.
- **Copiar historial:** los botones aprendidos en cada casa, para olvidarlos.
- **Diagnóstico.**

## Instalación
1. Descarga esta carpeta (`oddshub-stake-extension/`).
2. Abre `chrome://extensions` y activa el **Modo desarrollador**.
3. Pulsa **Cargar descomprimida** y elige la carpeta.
4. Recarga oddshub.io/terminal.

## 🔬 Copiar diagnóstico (1.75.0)

Botón del icono de la extensión, para preparar el lector de alertas:

- **En OddsHub:** busca el partido (Ctrl+K), ve a **Matches**, abre el mercado
  (p. ej. Totals) y despliega una línea; entonces pulsa el botón. Copia las
  direcciones `/api/…` que ha pedido la página y la forma de sus datos (con
  algunos valores), más un esquema de lo que hay en pantalla. Las de la cuenta
  (login, usuario, suscripción, pagos) salen sin contenido; nunca emails,
  tokens ni números largos.
- **En Telegram Web** (web.telegram.org), con un canal de alertas abierto:
  el esquema de los últimos mensajes que parecen alertas. Nunca la lista de
  chats ni otros chats.

Se pega a Claude. Solo lee.

## 🔎 Buscar partido en OddsHub (1.76.0)

Botón del popup → página «Buscar en OddsHub». Escribes un equipo (`debreceni`)
y, con una pestaña de OddsHub abierta y tu sesión iniciada, muestra:

- el partido (en directo con marcador y reloj, o la hora de inicio), y otros
  parecidos por si no era ese;
- por cada mercado de líneas (Spread, Totals, los de la primera parte, los de
  cada equipo): las líneas de **Pinnacle** con su cuota justa (sin margen) y las
  de **tus casas** con su cuota, el **EV** de cada lado y el **stake**;
- EV exacto cuando la casa tiene la misma línea que Pinnacle; si no (marcado
  «~»), por modelo, como el bot: normal alrededor de lo que dicen las líneas de
  Pinnacle (±1,2·√puntos que faltan en totales, ±0,85·√puntos en el hándicap).
  En fútbol, solo en las mismas líneas de Pinnacle;
- stake: Kelly 25 % (prematch) o 15 % (directo) sobre 100 u, con tope por EV
  (prematch 3/5/10 u, directo 2/3/5 u para EV de 8–15 %, 15–30 % y más de 30 %),
  solo con EV de 8 % o más. 1 u: la de tu plan de OddsHub;
- «Actualizar cada 15 s» vuelve a leer las cuotas del partido; «Copiar» da el
  resultado en texto para pegárselo a Claude si algo sale raro.

Desde 1.77.0: puedes **pegar la alerta de Telegram entera**. Saca el deporte
del emoji (🏀/⚽; también hay un selector), los dos equipos (`A vs B` o
`A 67:58 B`) y lo que se movió, y busca cada equipo por separado: los nombres
no tienen que ser iguales («Debrecen vs Körmend» encuentra «Debreceni EAC –
BC Kormend»; si el parecido es dudoso lo avisa y ofrece los otros candidatos).
Las casas son tus casas preferidas de OddsHub (sus ajustes), o las de la
extensión si no las encuentra.

Cómo lo lee: inyecta `ohlookup.js` en la pestaña de OddsHub solo al buscar, y
pide lo mismo que pide la propia web (`/api/events?query=…` y
`/api/odds/<id>`), con sus cookies y cabeceras. Solo lee; como mucho cuatro
peticiones por búsqueda y una por actualización. No guarda nada de la sesión.

### 📨 Mandar al bot y seguir (1.78.0)

En «Buscar en OddsHub», con el partido encontrado, el botón manda al bot la
alerta (si la pegaste) con dónde meterla: tus casas con la línea de la alerta,
su EV y el stake según tu `/stake` (lo que ya llevas en la alerta descuenta).
El bot publica un mensaje y lo **edita** cada vez que cambian las cuotas
(cada 15 s se vuelve a leer OddsHub). Sigue 20 min en directo, o hasta el
inicio del partido (máx. 90 min) en prematch; lo paras con «⏹ Parar» en
Telegram o «Dejar de seguir» aquí. Responder a ese mensaje con tu apuesta
(`40€ -12.5 @1.83 betfair`) cuenta en el tope, como en cualquier alerta.

Si en Railway pones `ALERTS_BOT_TOKEN` (un segundo bot creado con @BotFather),
las alertas llegan por ese bot y no por el del tracker: ábrelo y pulsa
Iniciar una vez. Allí, responder a la alerta con lo que has metido cuenta en
su tope (las apuestas se siguen guardando en el tracker como siempre).

Necesita una vez el código del bot: `/extension` en el bot y pegarlo en
⚙️ Configuración → Bot («Probar» comprueba que llega). Ese código solo sirve
para mandarte alertas. La página tiene que seguir abierta (puede estar detrás
de otras pestañas).

## 📡 Alertas en directo (1.82.0)

Botón «📡 Alertas en directo» en el popup: una página de la extensión donde van
saliendo las alertas de la carpeta de Telegram según llegan, la más nueva
arriba, como en el canal. Mientras está abierta, las alertas van ahí (no se
abre una pestaña por alerta, sin límite de 8) y siguen llegando al bot igual.

- Cada tarjeta: 🟢/🔴 como el canal, liga y canal, partido con reloj y
  marcador, 🎯 la línea de Pinnacle (y la de Bet365); debajo tus casas con más
  del 7 % de EV, una línea por casa (la de más EV; a igual EV la principal),
  con EV, stake y **«Apostar ↗»**.
- «Apostar ↗» abre la apuesta en la casa con el enlace que da OddsHub (si no
  da enlace, la casa y te copia el nombre del equipo para buscarlo); la casa
  recibe la apuesta como si la abrieras desde OddsHub (lee el boleto y copia
  el stake).
- Se lee otra vez cada 5 s en directo y cada 15 s antes del partido, hasta 20
  min (en directo), el inicio (prematch, máx. 90 min) o 5 min tras el 🔴.
- Sin línea en tus casas: tarjeta apagada. Sin valor: «miro hasta 2 minutos».
- **No encontrado**: tarjeta en naranja con «🔬 Copiar diagnóstico» (la alerta,
  cómo se leyó, qué se buscó en OddsHub y qué partidos devolvió con lo que
  encajan): pégamelo para ver por qué no lo encuentra.
- «Solo con valor» oculta el resto; «＋ Pegar alerta» para probar una a mano.
- Mejor en su propia ventana: en una pestaña de fondo Chrome la frena (lo dice
  arriba).
- **«Ya no está»** (2.8.0), junto a «Apostar»: quita una cuota que has visto que la
  casa ya no tiene aunque OddsHub la siga dando. Sale también del mensaje del bot.
  PAF y Speedybet, que van en la misma fila, se quitan juntas. Si esa casa tiene
  otra línea con valor, sale esa. Vuelve sola cuando OddsHub da otra cuota para esa
  línea, o con «Volver a poner».

## 📡 Leer alertas de Telegram (1.79.0)

Interruptor en el popup (apagado por defecto). Con **Telegram Web**
(web.telegram.org) y **OddsHub** abiertos en este navegador, cada alerta nueva
de tus canales:

1. se lee de la lista de chats (cuando un canal recibe un mensaje sube arriba
   con su texto: no hace falta tenerlo abierto, vale cualquier carpeta en la
   que estén tus canales, p. ej. «Bet Alert»);
2. abre «Buscar en OddsHub» en una pestaña de fondo, que encuentra el partido
   y lo sigue en el bot (como «Mandar al bot y seguir»), y se cierra sola al
   terminar. Si no lo encuentra, el bot te lo dice igualmente;
3. como mucho 8 a la vez; la misma alerta solo una vez.

Qué lee: solo canales y grupos (nunca chats privados: personas, bots, el
tuyo), solo textos con forma de alerta (`Pinnacle (…)`, `from X to Y`) y solo
los nuevos desde que lo enciendes. No escribe nada en Telegram; solo abre un canal de la carpeta cuando la lista le corta la alerta antes del mercado (ver 1.83.0).

El diagnóstico de Telegram (1.79.0) copia solo el texto de las alertas del
chat abierto (sin la lista de chats, sin spoilers ni códigos).

### Prematch y 🔴 (1.80.0)

- Deja seleccionada en Telegram Web la carpeta **«Drops»** (con todos los
  canales): así todos suben a la lista que se lee.
- Lee todos los formatos: Bet365 prelive (`0:0`, `from X to Y`), Pinnacle
  Late Prematch (`starts in 14m`, `about to start`), Divergence LIVE (`⏱`) y
  Divergence Late Prematch (`⏰ starts in 1m  A vs B`, `Pinnacle (…)`, `Δ`).
  En directo = reloj `⏱`, canal «LIVE» o marcador que no es 0:0. Las de antes
  del partido buscan en todos los partidos (y en directo, por si acaba de empezar).
- **🔴 no es «en directo»**: 🟢 = la diferencia sigue, 🔴 = ya no (en todos
  los canales, también fútbol Divergence Late Prematch). El canal solo
  compara **Bet365** con Pinnacle: tus casas pueden seguir teniendo valor,
  así que con 🔴 se sigue siguiendo **5 minutos como mucho**; el bot pone 🔴
  en lugar de 🟢 al principio del mensaje.
- Una alerta editada (reloj, marcador, «for 2m», el color) no es una nueva:
  no abre otra pestaña.
- (1.80.3) La lista de chats corta los mensajes (~80 caracteres) y la línea
  «Pinnacle (…)» se quedaba fuera: ahora vale cualquier mensaje nuevo de un
  canal que empiece por emoji de deporte y tenga partido (`vs` o marcador).
  Si ese canal es el que tienes abierto, se coge el texto entero de ahí.
- (1.80.4) **Solo la carpeta «Drops»**: lee únicamente con esa carpeta
  seleccionada en Telegram Web y solo los chats de su lista (con «All» u otra
  carpeta seleccionada no lee nada). El nombre se cambia en ⚙️ Configuración →
  Bot. El diagnóstico de Telegram dice qué carpeta ve seleccionada.
- (1.80.7) **Betfair**: OddsHub la da dos veces («Betfair ES» y «Betfair
  Sportsbook») y solo se cogía la ES, que a menudo viene sin líneas. Ahora es
  una casa: cada mercado de la que tenga líneas, la más reciente.
- (1.80.8) Al recargar o actualizar la extensión, el lector se vuelve a meter
  solo en las pestañas de Telegram abiertas (antes había que recargarlas). El
  diagnóstico de Telegram dice si el lector funciona y lo último que ha hecho
  con cada alerta (abierta, repetida, antigua, interruptor apagado…).
- (1.81.1) **Solo se manda lo que tiene valor**: si ninguna de tus casas tiene
  la línea de la alerta, no llega nada a Telegram; si la tiene pero sin valor
  (más del 7 %), se mira 2 minutos y solo se manda si aparece. Una vez
  mandado, el mensaje se sigue actualizando aunque el valor se vaya. Si no
  encuentra el partido en OddsHub, el bot sí lo avisa.
- (1.81.0) Menos espera: el lector mira la lista como mucho cada 50 ms (antes
  esperaba 400 ms sin cambios, y con Telegram moviéndose podía tardar mucho);
  el buscador pide los dos equipos y tus casas de OddsHub a la vez, y manda al
  bot lo que acaba de leer sin volver a leerlo. La línea de estado dice cuánto
  ha tardado desde Telegram («0,9 s desde Telegram»).
- (1.80.9) Indicador: en la esquina de Telegram Web un puntito «🟢 leyendo
  Drops» (📨 unos segundos cuando manda una alerta; ⚪ si la carpeta no está
  seleccionada), sin tapar ni bloquear nada; y en el popup, bajo el
  interruptor, «🟢 En directo: leyendo «Drops»».
- (1.80.9) Mensaje como el del canal: liga, partido con marcador, línea de
  Pinnacle; luego solo las casas con valor, de más a menos EV:
  `Casa · línea @cuota · EV · **stake**`.
- (1.80.7) Mensaje del bot más claro: partido, marcador y a qué va la alerta
  (🎯) arriba; luego una línea por casa con el stake delante; lo que no tiene
  valor junto en «Sin valor»; la alerta original plegada al final.
- Fútbol y hockey con otra línea que la de Pinnacle: goles que faltan como
  Poisson ajustada a los totales de Pinnacle, hándicap como Skellam;
  líneas asiáticas (.25/.75) mitad y mitad (medio ganado / medio devuelto).
  Sale con «~» (modelo).

### 1.82.1 — Nada de cuartos ni mitades

Si Telegram corta la alerta antes de la línea del mercado (nombres largos), antes se
aceptaba cualquier mercado y podían colarse cuartos, mitades o totales de equipo. Ahora,
con o sin mercado, solo valen el **hándicap y el total del partido entero**, tanto en el
bot como en la página «📡 Alertas en directo».

### 1.83.0 — Leer la alerta entera

La lista de chats de Telegram corta cada mensaje a ~80 caracteres. Si el corte deja fuera el
mercado (Total Over…, Handicap 1…), el lector **abre ese canal** (solo canales de la carpeta
«Drops»), lee la alerta entera del chat y **vuelve al chat que tenías abierto**. Si la vista
previa ya trae el mercado, no abre nada.

- Solo con «📡 Leer alertas de Telegram» encendido y la carpeta seleccionada.
- Nunca mientras haces clic o escribes en Telegram (espera 3 s desde tu último clic o tecla),
  ni con la ventana estrecha (< 700 px), porque ahí la lista se esconde al abrir un chat.
- Abrir el canal lo marca como leído, así que esas alertas pueden dejar de avisarte en el móvil.
- Se apaga en ⚙️ Configuración → Bot → «Abrir el canal para leer la alerta entera».
- En el diagnóstico de Telegram verás «abro el canal (cortada)», o «⚠️ no pude leerla entera»
  si Telegram no la mostró en 2,5 s (entonces manda la vista previa, como antes).

### 1.83.1 — El diagnóstico de Telegram ya ve el lector

El diagnóstico de Telegram decía «Lector: NO está funcionando» aunque sí funcionara, porque
miraba desde fuera de la extensión. Ahora mira desde dentro y enseña lo último que ha hecho el
lector («alerta nueva», «abro el canal (cortada)», «→ …»).

### 1.83.2 — El periodo como en el canal

En el mensaje del bot, en «📡 Alertas en directo» y en «Buscar en OddsHub», el periodo sale
como en la alerta de Telegram: «1st Quarter» → **1**, «End of 2nd Quarter» → **Fin 2**,
«Halftime» → **Descanso**. El minuto del fútbol («67'») sale tal cual.

### 1.83.3 — Cuando OddsHub frena (429)

Si OddsHub contesta 429 («demasiadas peticiones»), la alerta ya no se da por «no encontrada»:
se espera (10 s, 20 s, 40 s… hasta 2 min) y se vuelve a buscar. Además se le pide menos: una
lectura a la vez, el marcador de un partido en directo cada 20 s (las cuotas en cada lectura) y,
con muchas alertas abiertas a la vez, cada una un poco menos a menudo.

### 1.84.0 — «📡 Alertas» como un feed

- **Arriba, el feed:** solo las alertas que tienen valor ahora o lo han tenido en los últimos
  2 minutos, la más nueva primero. Tarjetas grandes con lo justo: liga y periodo, partido y
  marcador, qué apostar («🎯 Más · Pinnacle 193,5») y una fila por casa con valor: **casa ·
  línea @cuota · EV · stake · [Apostar]**.
- Las casas **sin valor** quedan plegadas bajo «Sin valor (N)» en cada tarjeta.
- **Abajo, «Sin cuota o sin encontrar»** (plegado; recuerda si lo abres): las que se están
  buscando, esperan valor, no están en OddsHub (con «🔬 Diagnóstico»), no tienen línea en tus
  casas o se quedaron sin valor, una línea cada una.
- Fuera «Solo con valor» y los textos de pie («encontrada en», «leída», «sigo hasta»…). Del bot
  solo se ve algo si falla (🤖❌).

### 1.84.1 — Retabet en «📡 Alertas»

«Apostar» de Retabet: el enlace del partido de OddsHub (`apuestas.retabet.es/…`) se abre en
`madrid.retabet.es/…`, la misma ruta; sin enlace del partido, la portada `madrid.retabet.es/`
(antes `/apuestas`) con el nombre del equipo copiado para el buscador.

### 1.84.2 — Retabet sin enlace al partido

OddsHub suele dar de Retabet solo su página de apuestas (`/apuestas`), no la del partido. Ese
enlace ya no cuenta como «del partido»: «Apostar» abre `madrid.retabet.es/` y copia el nombre del
equipo para pegarlo (Ctrl+V) en el buscador de Retabet, como en Betfair o Luckia.

### 1.85.0 — La tarjeta de la casa en tiempo real

La tarjeta que sale en la casa con la apuesta (cuota de OddsHub, fair, EV, cuota mínima y stake)
ya no se queda con los números del momento del clic: se actualiza sola mientras apuestas.

- **Desde «📡 Alertas»:** la alerta cuyo «Apostar» pulsaste se lee cada 3 s (en directo) y, en
  cuanto cambian la cuota de esa casa o el fair de Pinnacle, la tarjeta de la casa los cambia.
  Pone «🔄 en directo», o «⚠️ ya no está en OddsHub» si la línea desaparece.
- **Desde la página de OddsHub:** mientras la fila pulsada siga en pantalla, se mira cada 1,5 s y
  pasa lo mismo.
- Es la misma apuesta: no se reinicia nada (ni la cuota que escribiste, ni la del boleto) y el
  importe solo se vuelve a copiar si cambia.
- Los 30 minutos de validez cuentan desde la última actualización.

### 1.86.0 — La tarjeta de la casa sigue la línea del boleto

Si tu casa mueve la línea (por ejemplo, Más de 182,5 pasa a Más de 183,5), la tarjeta la lee **del
boleto de la casa**, no de OddsHub, y calcula el fair de Pinnacle para esa línea nueva: EV, cuota
mínima y stake salen de ella. La tarjeta pone «**Línea aquí 183,5** (OddsHub 182,5) · fair …».

- Para eso, «📡 Alertas» manda con la apuesta el fair de Pinnacle de cada línea cercana de ese
  mercado y lado (±15 puntos en totales y ±8 en hándicaps de baloncesto; ±3 y ±2 en goles), y
  lo va actualizando en cada lectura.
- Se lee en el boleto de Retabet, PokerStars, Betfair, Luckia, Winamax, PAF/Speedybet y 888:
  «Más de 183,5», «Over 183.5», «Lakers -6,5», «(-0.5)»…
- Solo para apuestas abiertas desde «📡 Alertas» (desde la página de OddsHub no hay datos de
  Pinnacle para otras líneas).

### 1.86.1 — Saldo de Speedybet

Se lee el saldo de Speedybet del botón de perfil de arriba (`button[data-name="profile-tray-button"]`,
«5,65 €»), igual que en PAF, que usa la misma página de Kambi.

### 1.86.2 — Speedybet no es PAF

El copiador de historial marca la casa por la página en la que estás (la de arriba), no por el
marco donde están las apuestas: el historial de Speedybet viene de las páginas de PAF y salía
como «Paf». El bot, al volver a copiar una apuesta con el mismo número de boleto desde la casa
que dice la extensión, le cambia la casa: copia otra vez el historial de Speedybet y las que
estaban como PAF pasan a Speedybet.

### 1.87.0 — Mandar una alerta al bot de alertas

Una alerta que la extensión no ha leído (de otro canal, del móvil…): reenvíasela al bot de alertas
(o pégala) y la busca en OddsHub como si la hubiera leído en Telegram. El bot la guarda y la
extensión la recoge: con «📡 Alertas» abierta cada 4 s; si no, cada 30 s y abre su pestaña de
búsqueda. Necesita Chrome abierto con OddsHub y el código del bot puesto (⚙️ → Bot). A una alerta
que mandas tú el bot siempre te contesta, aunque ninguna casa tenga la línea o no haya valor.
Permiso nuevo: `alarms` (para mirar cada 30 s).

### 1.88.0 — «¿Dónde está?»: cualquier alerta reenviada

Ahora puedes reenviar al bot de alertas una alerta de cualquier canal (Gamester, Betinum, un
pick suelto…) para saber en qué casas está. Las de BetAlert, que son los canales que ya sigue la
extensión, se siguen en directo como hasta ahora. El resto se busca una sola vez: el bot te
contesta con cada casa que tiene ese mercado, su línea más cercana, la cuota y el EV contra
Pinnacle sin margen, y te dice qué casas no lo tienen. Si no entiende el mercado, te pone las
líneas principales de cada casa. Esas alertas no se siguen ni se editan: en directo solo se
comparan las de los canales fijados. Archivos nuevos: donde.js, donde.html y donde_page.js.

### 1.89.0 — La alerta del bot, más clara

La extensión le manda también al bot la línea principal de Pinnacle en ese momento. El mensaje
dice ahora la línea con la que vino la alerta y en qué casa («📣 Alerta: Más de 179,5 (Bet365) ·
Pinnacle 183»), y la de Pinnacle ahora («📌 Pinnacle ahora: 189,5»), que es con la que se calcula
el EV. Cada casa se escribe entera: «Speedybet · Más de 184,5 @2,04».

### 1.90.0 — La cuota real de la casa manda en «📡 Alertas»

Cuando abres una casa desde una alerta («Apostar»), la cuota que lee el lector de stake en el
boleto sustituye a la de OddsHub para esa casa, mientras OddsHub siga mostrando la antigua (como
mucho 20 min). Si con la cuota real ya no hay valor, la casa sale de la alerta y del mensaje del bot
y pasa a «Sin valor», con la nota de la cuota que decía OddsHub. Si la casa ha movido la línea y ya
no tiene valor, sale igual. Cuando OddsHub se actualiza, vuelve a usarse su cuota.

### 1.91.0 — Historial de Betfair sin apuestas vacías

Un historial largo se lee en trozos. En Betfair, las fechas y la referencia van al final de cada
tarjeta, y el tracker podía cortar justo ahí: el trozo siguiente empezaba con «Realizada … 14:05»
y salía una apuesta vacía, mientras la de verdad perdía su referencia. Ahora el copiador pone una
línea `BETTRACKER_APUESTA` entre apuesta y apuesta, y el tracker solo corta por ahí (después la
quita). Si pegas un historial de Betfair a mano, corta donde empieza cada tarjeta («Simple @ …»
con su estado encima). Además, los enlaces de «📡 Alertas» buscan el enlace de la casa también
un nivel más dentro de lo que devuelve OddsHub.

### 1.92.0 — «Apostar» siempre llevaba a la portada de la casa

Si OddsHub ya no pone el enlace de la casa en cada línea ni en cada mercado, ahora se busca en
cualquier parte de los datos de esa casa para el partido, o en una tabla por casa del partido. Si
aun así sale en la portada, el «Copiar» de «🔎 Buscar en OddsHub» incluye «Claves de OddsHub»:
dónde trae OddsHub enlaces a casas (solo la ruta y la web de la casa, nada de tu cuenta).

### 1.92.1 — El enlace de la casa, por su web

OddsHub pone el enlace al partido en el nombre de la casa (p. ej. pokerstars.es/apuestas-deportivas/
eventos-deportivos/…). Si no está en las líneas ni en los mercados, ahora vale cualquier enlace a la
web de esa casa que venga en la respuesta de OddsHub para el partido.

### 1.93.0 — Las pestañas de cada alerta, por casa

Las pestañas que se abren al llegar una alerta («Buscar en OddsHub») empiezan ahora con un bloque
«Por casa»: la apuesta de la alerta en cada una de tus casas, la mejor primero. Cada línea trae la
cuota de OddsHub, la justa de Pinnacle, una casilla «Cuota ahora» (escribes la que ves en la casa y
el EV y el stake se recalculan al momento), y su botón «Apostar». Si el enlace es solo la portada
de la casa, el botón lo dice. Al abrir la casa desde ahí y poner la apuesta en el boleto, el lector
de stake devuelve la cuota del boleto: rellena la casilla, enseña el stake que ha copiado y se la
pasa al mensaje del bot. Las tablas por mercado siguen debajo, plegadas.

### 1.94.0 — El boleto usa el stake de la alerta

Una apuesta abierta con «Apostar» desde la pestaña de una alerta o desde «📡 Alertas» lleva la regla
de stake de esa página: Kelly del 25 % antes del partido y del 15 % en directo sobre 100 u, con topes
por EV y EV mínimo del 8 %, en euros enteros. La tarjeta de la casa calcula y copia ese stake, el
mismo que enseña la página, y lo indica («stake de alerta»). Lo que abres desde OddsHub sigue con el
plan de OddsHub, sin cambios.

### 1.94.1 — La tarjeta de la casa dice «Alerta»

Con una apuesta abierta desde una alerta, la tarjeta de la casa ya no habla de OddsHub. Pone
«Alerta · Winamax ES» y «Alerta 1.8 · fair…», y el stake del boleto se muestra como «lo que has
puesto tú» en vez de «esto es lo que pasará a OddsHub». Desde OddsHub sigue igual.

### 1.95.0 — Menos «OddsHub nos frena»

Todas las lecturas de la extensión en OddsHub («📡 Alertas», las pestañas de cada alerta, «¿Dónde
está?» y la frescura de Pinnacle del terminal) pasan ahora por un solo control dentro de tu
pestaña de OddsHub:
- una petición cada vez, separadas 0,7 s, y como mucho 40 por minuto entre todas;
- la misma respuesta se comparte unos segundos: varias tarjetas o pestañas del mismo partido
  preguntan una sola vez;
- tras un 429 nadie pregunta hasta que pasa la espera (15 s, y cada vez el doble, hasta 2 min).

Además, todo se lee algo menos a menudo:
- partido en directo, cada 8 s (antes 5), y su marcador cada 45 s;
- prepartido, cada 30 s;
- pestañas de alerta, cada 20 s;
- frescura de Pinnacle del terminal, una fila cada 3 s y cada fila cada 60 s.

### 1.95.1 — Otra línea en el boleto, también en las alertas

Si abres una apuesta desde una pestaña de alerta o desde «📡 Alertas» y la casa la tiene a otra
línea (la alerta decía «Menos de 180,5» y el boleto pone «Menos de 181,5»), esas páginas ya no
la descartan:
- la fila pasa a la línea del boleto, con su cuota y la justa de Pinnacle para esa línea, su EV
  y su stake;
- debajo queda lo que decía OddsHub: «(en el boleto; OddsHub Menos de 180,5)»;
- el bot recibe también esa línea.

Si a esa línea no hay valor, la apuesta sale de la alerta como cuando la cuota baja. La tarjeta
de la casa ya lo hacía («Línea aquí 181,5 … fair 1,68»).

### 1.95.2 — Partidos que acaban de empezar

Una alerta en directo buscaba en OddsHub solo partidos «en directo». Un partido que acaba de
empezar sigue a veces como «por empezar» en OddsHub, y no salía. Si en directo no aparece, ahora
busca también sin ese filtro.

Si no sale nada por ninguno de los dos equipos, el aviso lo dice claro: «OddsHub no tiene ese
partido».

### 1.96.0 — 888Sport y Betfair, una fila por apuesta

OddsHub sacaba cada apuesta de 888 y de Betfair dos veces:
- «888Sport ES» / «Betfair ES», con un enlace a la portada de la casa;
- «888Sport» / «Betfair Sportsbook», con un enlace al partido.

Ahora en el terminal queda solo la fila «ES», y su enlace abre el partido de la otra:
- **888:** 888sport.com pasa a 888sport.es, como ya se hacía.
- **Betfair:** el enlace es el de betfair.com, tal cual. Si en España te lleva a la portada,
  sigue copiando el nombre del equipo para pegarlo en el buscador.

Si no hay fila «ES» de esa apuesta, la otra se sigue viendo. Las pestañas de alerta usan
también ese enlace para «888Sport ES» / «Betfair ES», y marcan «(portada)» cuando el enlace
solo lleva a la portada.

### 1.96.1 — La línea de tu boleto, más clara

Cuando la casa tiene otra línea, la tarjeta lo dice así:
«**Tu boleto: -16,5 → fair 1,80 · EV +2,6 %** (la de la alerta era -15,5)».
Antes ponía «Línea aquí -16.5 (Alerta -15.5) · fair 1.8», y no quedaba claro de qué línea era
ese fair.

### 1.97.0 — «Apostar» en «📡 Alertas» abre también la pestaña del partido

Con «📡 Alertas» abierta, las alertas van a esa página y no abren pestaña propia. Ahora, al pulsar
«Apostar» en una tarjeta:
- se abre la casa, como siempre;
- se abre al lado, en segundo plano, la pestaña del partido (la de «Buscar en OddsHub»), con:
  - cada casa y sus líneas;
  - la justa de cada línea;
  - la casilla de la cuota que ves, con el stake;
  - lo que lee el boleto de esa apuesta.

Si vuelves a pulsar «Apostar» en la misma tarjeta, se usa la misma pestaña. La pestaña lee el
partido directamente, sin buscarlo otra vez.

**Otra línea** (nuevo, en cada casa de esa pestaña): escribe la línea que ves en la casa
(«-16,5», «Más de 181,5») y su cuota, y sale la justa de Pinnacle para esa línea, el EV y el stake.

### 1.98.0 — «📥 Leer apuestas»: todas las casas de una vez

Un botón lee las apuestas nuevas de todas tus casas y las sube al tracker. Está en dos sitios:
- en la extensión: «Leer todas»;
- en la web: Subir → «📥 Leer apuestas». La extensión lo recoge en unos segundos (30 como mucho).

Cómo funciona:
- abre una tras otra la página de «Mis apuestas» de cada casa;
- lee las nuevas y las que se han resuelto, igual que «Copiar apuestas nuevas»;
- las manda al tracker sin copiar ni pegar nada;
- cierra la pestaña y sigue con la siguiente casa.

Cómo sabe hasta dónde leer:
- se para en las apuestas que ya copiaste en este navegador;
- se para también en los boletos que el tracker ya tiene, aunque los subieras a mano o desde otro
  ordenador. Betfair repite su número de cuenta en todos los boletos y no se tiene en cuenta;
- las que estaban sin resolver se vuelven a leer cuando se resuelven.

Una casa solo queda «leída» si se cumplen dos cosas:
- la lectura llegó hasta las que ya tenías (o hasta el final de la lista) sin dejarse ninguna
  cerrada;
- el tracker leyó todas.

Si no, sale ⚠️ en esa casa y la próxima vez se vuelve a leer.

Cada casa aparece en la lista cuando la copias a mano una vez («Copiar apuestas nuevas» → Copiar). Se
guarda esa página y la forma de leerla. También puedes añadir una pestaña abierta en la propia página
de «Leer apuestas».

No inicia sesión ni escribe nada. Si una casa tiene la sesión cerrada, te deja su pestaña abierta y
sigue con las demás. La web enseña cómo va cada casa.

### 2.5.15 — EV mínimo del 10 % con cuota mayor de 3

- **Solo lo de OddsHub** (en las alertas manda su regla): con cuota mayor de 3 hace falta un 10 % de EV; hasta 3, el 5 % de siempre. Por
  debajo, «No apuestes» en la casa y `EV<10` en la tabla. La tarjeta dice las dos cuotas mínimas cuando caen a los dos lados del 3.
  En Configuración → Stake: «EV mínimo con cuota mayor de 3 (%)».
- El tope sigue igual: con más de un 20 % de EV, el stake es el de un 20 %.

### 2.5.14 — «Apostar en segunda casa», y Kambi en una fila también en OddsHub

- **Tabla de OddsHub:** Paf, Speedybet y LeoVegas a la misma apuesta son una fila, la de la mejor cuota, con un botón al lado de su
  enlace para cada una de las otras (con su cuota, si es distinta). El botón hace lo mismo que el enlace de su fila: abre la casa y su Track.
  Si OddsHub repite la misma apuesta muchas veces en la tabla, sale un solo botón por casa (2.11.1).
- **«Apostar en segunda casa»:** al salir el recibo, la tarjeta de la casa ofrece las otras casas con esa apuesta y su cuota. La que
  abres sale con lo que ya llevas descontado, y a OddsHub pasan sumadas aunque cada casa la llame distinto. Si el recibo no se lee, sale en
  cuanto escribes el importe en el boleto («Ya la he metido»): al pulsarlo se apunta lo escrito. También en las alertas.

### 2.5.13 — Una fila para las casas Kambi, y la misma apuesta en varias casas a mano

- **Alertas y «Buscar en OddsHub»:** Paf, Speedybet y LeoVegas a la misma línea salen en una sola fila, con un botón por casa. Si una
  paga distinto, su botón dice la cuota; si la línea es otra, va aparte. El mensaje del bot también las junta (hay que desplegar Railway).
- **Track de OddsHub, «Varias casas»** (al lado del importe en dinero): escribe casa, importe y cuota de cada una y Track recibe el
  total y la cuota media. Lo que ya se leyó viene puesto. Funciona aunque no se haya leído ningún recibo.
- Si escribiste un importe en el boleto de una casa y no se vio su recibo, Track dice cuánto falta, con «Sumar».
- **«La he metido»** en la tarjeta de la casa sale también en las apuestas de OddsHub, no solo en las alertas: importe y cuota, y «Corregir».
- Versus, quitada.

### 2.5.12 — Enlaces de Versus

- Si al abrir una apuesta Versus te deja en su portada, la pestaña pasa sola al partido. Si el enlace no
  dice qué partido es, a sus apuestas.

### 2.5.11 — Versus, y PokerStars en directo

- Versus en las alertas y en «Buscar en OddsHub», y en su página lo mismo que en Sportium (es la misma web): líneas del partido,
  boleto, recibo y saldo (Casas y saldos → «Leer»). Lo que tienes en juego, todavía no.
- **PokerStars, partidos en directo:** su enlace lleva «en-directo», que es como abre. En las alertas y en «Buscar en OddsHub» sale
  ya así; desde la página de OddsHub, la pestaña pasa sola a esa dirección.
- **«Leer todas»** va casa por casa y ya no cierra las pestañas.

### 2.5.10 — Alertas por partido

- **Juntas por partido:** el partido sale una vez, con todas sus alertas debajo. También en «Ya apostadas» y en «Sin cuota o sin encontrar».
- **Orden:** arriba el partido con la alerta más nueva; los partidos en los que ya has apostado bajan debajo de los demás.
- **A la vez = la misma:** dos alertas de la misma apuesta (partido, mercado y lado) con menos de 3 minutos entre ellas cuentan como
  una, sean Soft y Medium o dos del mismo canal, también si la primera ya está apostada: no vuelve a salir ni suena. Más tarde es otra alerta, con su EV.

### 2.5.9 — 888sport: saldo y apuestas abiertas

- «Casas y saldos» → «Leer» también en 888sport: abre su portada, pasa a «Mis apuestas» → «Apuestas abiertas» y guarda el saldo.
- Sin apuestas abiertas, guarda 0 € en juego. Si tienes alguna, guarda solo el saldo y lo dice: falta ver cómo escribe 888 una abierta.

### 2.5.8 — Qué apuesta es, siempre a la vista

- La tarjeta de la casa dice arriba qué hay que apostar: «OVER Más de 155,5 puntos», «UNDER Menos de…» o «HÁNDICAP Dubai +2,5»,
  también cuando OddsHub pide esperar y no hay líneas que enseñar.
- Empieza con las cuotas justas que ya tenía la alerta (y las que «📡 Alertas» va leyendo), sin esperar a OddsHub: lee las líneas de la
  casa y da el stake desde el principio. Pasados 20 s sin datos nuevos en directo, deja de recomendar, como antes.
- «📡 Alertas» y «Buscar en OddsHub» lo dicen igual: la etiqueta y, en cada casa, «Más 155,5» en vez de «155,5».

- PokerStars, tarjetas: con el boleto vacío podía tomar el buscador del partido por la casilla del importe, y copiaba el stake encima de
  «tarjetas». Ya no; y al pulsar un buscador, si el mercado no está a la vista, «tarjetas» se copia otra vez.
- PokerStars, tarjetas: fuera la explicación en amarillo. Queda «Fair en PokerStars ≈ …» en la línea de la cuota mínima.

### 2.5.7 — Alertas: recordatorio de que ya hay apuesta en el partido

- Cada alerta dice si ya tienes una apuesta en ese partido, de cualquier mercado: «📌 Ya tienes apuesta en este partido: Sportium ·
  Dubai +2.5 @1,85 · 16 €». También las abiertas desde OddsHub (6 horas) y en la tarjeta de la casa. Solo lo recuerda: la alerta sale
  y suena igual.
- Otra alerta, aunque sea de la misma línea, es otra apuesta: su stake sale entero, sin descontar lo que pusiste con la anterior. La
  misma alerta en dos casas se sigue sumando.

### 2.5.6 — PokerStars: tarjetas

- «tarjetas» se copia siempre: al pulsar el enlace en OddsHub y cada vez que se abre el partido (antes, una vez por apuesta, y si
  fallaba no lo repetía). Con la apuesta ya en el boleto no, para no quitar el stake copiado.
- El marco verde coge la opción entera, con su cuota, y no se monta con el azul del título.

### 2.5.5 — La segunda casa, abierta desde «Track bet»

- Con la segunda casa abierta desde la ventana de Track («Open PAF ES»), el partido y la apuesta se leían mal y parecía otra apuesta:
  volvía a pedir el stake entero. Ahora los lee bien y, en Paf, Speedybet y LeoVegas, reconoce el partido también por su número.

### 2.5.4 — «Ocultar avisos de la DGOJ» no toca el login

- En Paf y Speedybet el login no sale hasta que se cierra el aviso, y al ocultarlo no se cerraba nunca. Ya no oculta ninguna ventana
  en ellas: la del aviso la intenta cerrar sola y, si la casa no la deja, se queda a la vista para cerrarla tú.
- En las demás, al pulsar «Entrar» no oculta ventanas durante dos minutos, y una con un formulario o un marco dentro no la oculta nunca.

### 2.5.3 — El recibo de Speedybet, y un icono para «Alertas»

- En Paf, Speedybet y LeoVegas, si el recibo no viene como se esperaba, vale con que diga que la apuesta se ha realizado: cuenta lo que
  escribiste en el boleto.
- «Alertas» lleva su icono (una campana) en la pestaña.

### 2.5.2 — La segunda casa ya no pide lo que pusiste en la primera

- Con todo el stake ya puesto en Speedybet, Paf volvía a pedirlo y a copiarlo entero: ahora dice «Ya la tienes puesta».
- El recibo se lee aunque cambies de pestaña antes de que salga; si no se ve, pregunta si metiste lo que escribiste.

### 2.5.1

- «📡 Alertas», desde el menú, va a la que ya está abierta también en Chrome 153 (abría otra).

### 2.5.0 — «Buscar en OddsHub» como «📡 Alertas», y Winamax con todas las líneas

- «Buscar en OddsHub» usa la misma ficha que «📡 Alertas» (`feed.css`, compartido): una fila por casa con valor, con su mejor línea, el EV,
  el stake y «Apostar»; las demás líneas en «Más líneas» y las casas sin valor en «Sin valor» (abierto si no hay ninguna con valor).
- La cuota se escribe en la propia fila. La que abres o cambias se queda a la vista aunque pierda el valor.

- Con la apuesta de una alerta, en el partido de Winamax: pone el total o el hándicap en lista en vez de slider y pulsa «Más selecciones».
  Una vez por apuesta: si lo cierras, así se queda. No pulsa ninguna cuota.
- Mientras una cuota cambia, Winamax escribe la de antes y la nueva: se lee la nueva.

### 2.4.0 — La misma apuesta en dos casas, una sola en OddsHub

- La tarjeta de la segunda casa dice cuánto llevas, dónde y a qué cuota, y tras apostar, el total y la cuota media.
- El Track de OddsHub se rellena con la suma y la cuota media, y no repite lo ya guardado en otro Track.
- Antes había que guardar el Track de la primera casa para que contara; ahora basta con su recibo.

### 2.3.1 — Menos esperas de OddsHub

- El historial de Pinnacle del terminal vuelve a contar en el tope de peticiones que comparte con las alertas (desde la 2.1.0 iba aparte
  y entre los dos se pasaban), y se calla cuando OddsHub pide esperar.
- «OddsHub nos frena» salía también cuando solo estaba llena la cola de la extensión, y lo paraba todo. Ahora esa tarjeta espera su turno y
  las demás siguen. Las peticiones van repartidas en el minuto.
- Las ya apostadas se leen una vez por minuto.
- En una alerta en directo con cuotas de hace más de 30 s, lo dice encima de ellas.

### 2.3.0 — Las apuestas de alertas, solas al tracker

Necesita el tracker de Railway actualizado (`/api/ext/bet`); mientras no lo esté, se guardan aquí y se mandan después.

- **Con recibo** (Betfair, Retabet, PokerStars, Winamax, Paf, Speedybet, Luckia, Sportium): al leerlo, la apuesta de una alerta se guarda
  en el tracker con la cuota, la línea y el importe reales y el tipster de la alerta. Las de OddsHub no: ya van a OddsHub.
- **«La he metido»** en la tarjeta de cualquier casa: línea, cuota e importe ya rellenos, para corregirlos y guardar. Si luego se lee
  el recibo, corrige esa misma apuesta.
- **«📡 Alertas»:** «Ya apostadas» dice si está en el tracker. Lo marcado a mano se guarda con «Poner cuota e importe»;
  «Quitar marca» la quita también del tracker.
- **El pick de la alerta** se guarda también, como al reenviarla al bot del tracker: canal, hora, tipster, partido, mercado y línea. Con «✓ Ya apostada»
  se guarda aunque no pongas la cuota ni el importe, y la apuesta se reconoce al leer el historial de la casa.
- Al leer después el historial de la casa no se repite: se completa con su referencia y su resultado.
- **Una sola regla de stake:** la de `/stake` del bot (banca, Kelly, tramos y EV mínimo) manda también en la extensión.

### 2.2.0 — La tarjeta, en varias casas a la vez

- Cada casa guarda su apuesta: al abrir otra, la tarjeta de la anterior sigue ahí (también al recargar o al volver de
  iniciar sesión). Cerrarla en una casa no la cierra en las demás.
- **Casas abiertas a mano:** al entrar en la página del partido de la última apuesta que has abierto (en los últimos 30 min),
  sale la tarjeta con las cuotas de esa casa y lee su boleto. En listas de partidos o en otro partido, no.

### 2.1.9 — Sportium, entre tus casas

- «📡 Alertas» y «Buscar en OddsHub» miran también las cuotas de Sportium, y salen en las alertas de Telegram. Se quita
  desmarcándola como activa en «Casas y saldos». Si OddsHub no da el enlace del partido, «Apostar» abre Sportium y copia
  un equipo para buscarlo.

### 2.1.8 — Sportium, y las alertas dicen si ya has apostado

- **Sportium:** lee del boleto la línea, la cuota y el importe, y del recibo la apuesta hecha (simples). También las
  líneas de la página del partido y el saldo (Casas y saldos → «Leer»; lo que tienes en juego, todavía no).
- **«Ya apostaste»:** cuando has apostado en un mercado de un partido, las alertas siguientes de ese mercado (el mismo
  lado o el otro, y cualquier línea) lo dicen: «✓ Ya apostaste: Sportium · BC Batumi +29.5 @2,05 · 16 €». Las marcas se
  guardan 36 horas, aunque se recargue la página.
- **La marca se pone sola** en las casas cuyo recibo se lee (Betfair, Retabet, PokerStars, Winamax, Paf, Speedybet,
  Luckia y Sportium), con la cuota y el importe de verdad, si «📡 Alertas» está abierta. Se puede quitar.
- Una alerta nueva de una apuesta ya marcada sale en su propia tarjeta, con el aviso.

### 2.1.7 — Alertas: ya apostada, agrupadas, y «Apostar» en ventana nueva

- **✓ Ya apostada:** en cada alerta. Pasa a «Ya apostadas», deja de sonar y se puede quitar la marca. Es solo una marca
  de esta página: al recargarla se pierde, y no guarda nada en el tracker.
- **Agrupadas:** la misma apuesta (partido, hándicap o total, y lado) de dos canales distintos es una sola tarjeta que
  dice de cuáles viene, aunque la línea varíe un poco. Dos del mismo canal siguen aparte.

En «📡 Alertas», «Apostar» abre una ventana nueva con la casa delante y, en la pestaña de al lado, la página con todas
las cuotas del partido. «📡 Alertas» se queda en su ventana. Otra apuesta de la misma alerta va a esa misma ventana. El
botón «🗗 En ventana nueva» lo cambia a pestañas, como antes.

### 2.1.6 — Paf y Speedybet: mueve el slider

Al pulsar en la tarjeta una línea que no está a la vista, la extensión lleva el slider hasta ella y la señala. Solo
cuando la pulsas tú, y nunca pulsa una cuota. Si no puede, lo dice. El enlace de reserva a Paf (`/betting`) daba 404:
ahora es `/apuestas`.

### 2.1.5 — Paf y Speedybet: abre sola la sección del slider

Al llegar al partido desde una alerta se despliega «Partido» (o «Primer tiempo», si es de la primera parte), que es
donde está el slider. Una vez por apuesta: si la cierras, no la vuelve a abrir. Si la mejor línea no está a la vista,
el recuadro verde señala el slider que hay que mover.

### 2.1.4 — Paf y Speedybet: también las líneas del slider

Su página enseña una línea y un control para cambiarla. La tarjeta las lee todas, sin mover nada, de donde las
saca la propia página (cuotas públicas de Kambi, cada 3 s en directo y sin datos de tu cuenta). Si la mejor no está
a la vista lo dice: «mueve la línea en la página».

### 2.1.3 — líneas en directo de Betfair, Retabet, Paf y Speedybet

La tarjeta de las alertas lee el total y el hándicap de la página del partido, comprobado con el HTML de las tres
plataformas (Paf y Speedybet comparten la suya). Betfair escribe un «+» también en el menos («Menos de +146.5») y se
tomaba por un «más»; de cada mercado suyo solo cuenta la versión marcada. Retabet escribe «+ de» y «- de».
Si OddsHub deja de dar el mercado de la casa un momento, se sigue leyendo el de su página.

### 2.1.2 — sonido en «📡 Alertas»

Suena cuando sale una alerta con valor en alguna de tus casas (no con las que no lo tienen). Varias a la vez,
un solo aviso. Se quita y se pone con el botón 🔔 de arriba.

### 2.1.1 — Betfair: «Volver a la apuesta»

La fila de Betfair usa el enlace de «Betfair Sportsbook», que es de betfair.com, y en betfair.es no se
reconocía como suyo: no salía el botón ni te devolvía al partido al iniciar sesión, y copiaba el equipo para
buscarlo como si no hubiera enlace.

### 2.0.0 — Apostar y Tracker

- La lectura del historial pasa a Tracker, y con ella el permiso de clics reales.
- Configuración → Bot → «Copiar para Tracker» le pasa el código, tus casas y lo aprendido en cada una.
- «Copiar diagnóstico de esta página» también vale en una casa: solo copia cómo se desplaza la página.

### 1.99.5 — Winamax para donde debe

- Una pendiente antigua que sigue abierta en la casa ya no hace bajar hasta el día en que se apostó, y en
  cuanto aparecen todas las que faltaban por resolver, para.
- Si la página no cambia al pasar, o «En curso» enseña las finalizadas, para en vez de seguir.
- «Parar» en la casa para toda la lectura. El panel dice por qué fecha va.

### 1.99.4 — la página vuelve a bajar

Si una casa bloquea la página al sacar un aviso de juego responsable, ocultar el aviso la dejaba sin poder
bajar. Ahora se desbloquea, salvo que haya otra ventana de la casa abierta.

### 1.99.3 — vuelve el aspecto de siempre

Se quita el estilo terminal de la 1.99.2. Lo demás no cambia.

### 1.99.1 — menos texto

Fuera las explicaciones que repetían lo que ya dice cada título o botón en Configuración, Casas y saldos,
Buscar y Alertas. Nada cambia en lo que hace.

### 1.99.0 — «📥 Leer y guardar»: el tracker dice qué falta y contesta por cada apuesta

- **Un solo botón** en «Mis apuestas» de cada casa: «📥 Leer y guardar las nuevas». Lee la página
  en la que estás, la deja abierta y su panel dice cómo ha ido: «12 leídas · 8 nuevas · 2 resueltas ·
  1 ya estaba · 1 sin leer». «📥 Leer apuestas de todas las casas» hace lo mismo con todas, y enseña
  las apuestas una a una con lo que pasó con cada una.
- **Lo que falta lo decide el tracker**, no el navegador. Copiar sin pegar ya no pierde apuestas.
- **Winamax, PokerStars, Paf, Retabet y Luckia** (ordenan por la fecha en que apostaste): lee primero
  las abiertas y luego baja por las resueltas hasta la pendiente más antigua. Así encuentra las que
  se resuelven tarde y salen debajo de otras ya leídas.
- **Betfair** (ordena por la fecha en que se resuelven): baja hasta la última lectura. Si una
  pendiente ya tendría que estar resuelta y no sale, te lo dice. Una apuesta con dos desplegables se
  pulsa una vez (antes la abría y la cerraba, y se copiaba sin partido ni referencia). La que no se
  abre no se guarda a medias: se avisa y sale la próxima vez.
- **Cada casa con su referencia**: Betfair «O/…/…», Winamax «6KTB… / 29…», PokerStars «código de la
  hoja de apuesta», Paf «ID del cupón», Retabet «Nº de boleto», Luckia «PIN». Dos apuestas del mismo
  importe ya no se confunden.
- **La primera vez** lee los últimos 30 días y los compara con lo que tienes. Con «releer 30 días»
  lo repites cuando quieras.
- Necesita el tracker de esta misma versión: con uno anterior lo dice y no lee nada.
- PokerStars: una página siguiente con apuestas iguales por fuera ya no se toma por el final.

Pruebas: en `tests_extension/`, la extensión de verdad en un Chromium contra casas de mentira y el
tracker de verdad (con la IA simulada). `npm install && npm test`.
