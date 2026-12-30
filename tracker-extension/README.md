# Tracker (extensión de Chrome/Edge/Brave)

Lee «Mis apuestas» en las casas y las guarda en BetTracker. Va aparte de
[Apostar](../oddshub-stake-extension/): si una casa cambia y deja de leerse, no afecta mientras apuestas.

## Instalar

1. `chrome://extensions` → Modo de desarrollador → «Cargar descomprimida» → esta carpeta.
2. En Apostar: Configuración → Bot → «Copiar para Tracker».
3. En Tracker: Configuración → pégalo en «Código del bot». También vale el código de `/extension`.

## Uso

- **Leer esta página:** en «Mis apuestas» de una casa. Desde entonces esa casa sale en el menú.
- **Leer todas**, o «Leer» en una casa para leer solo esa: abre su página, lee las nuevas, la cierra y vuelve a la pestaña en la que
  estabas. Al lado de cada casa, cuándo se leyó y qué salió.
- **Recuadro:** mientras lee, en la página en la que estés (casas, OddsHub y la web del tracker) dice qué casa va, cuántas quedan, qué
  está haciendo y cuántas nuevas lleva, con «Parar». Al acabar, el resultado y, si era una sola casa, «Deshacer». El icono de la
  extensión lleva también la cuenta (2/5) y el menú lo mismo.
- **Parar:** para todas las casas, y lo que se estaba leyendo no se guarda.
- **No leer nada anterior al:** en «Más opciones». Lo apostado antes de esa fecha no se lee ni se guarda. Una pendiente más antigua que
  ya está en el tracker solo se resuelve si la casa la enseña antes de llegar a esa fecha.

**Abrir panel** abre la página con todas las casas, sin leer nada. En cada una, «Leer», y en «⋯» el resto. Debajo, las apuestas que hay
que mirar; las que ya están, plegadas.

- **Deshacer la última lectura:** quita todo lo que guardó esa lectura y la
  siguiente lo vuelve a leer. También se puede rehacer desde «Deshacer» en la web.
- **Comprobar que no falta ninguna:** la fecha, y el botón para todas las casas, en «Más opciones» de esa página. Abre todas las
  apuestas de cada casa desde hoy hasta esa fecha y las compara con el tracker por su referencia, sin guardar
  nada. Dice cuáles faltan, cuáles siguen pendientes aquí y ya se resolvieron, y cuáles están en la Papelera.
  Las que faltan se pueden guardar desde ahí mismo. Una guardada sin referencia (de una captura) sale como
  «parecida» si coinciden cuota, importe, equipos y fecha: esas míralas tú.
- **Buscar las que no sé leer:** en «Más opciones» del menú (la página en la que estás), en «⋯» (una casa) o en «Más opciones» de la página (todas). Mira las apuestas desde hoy hasta la fecha y dice cuáles no entienden las reglas y por qué: combinada,
  mercado o deporte nuevo, cash out, importes que no cuadran… No guarda nada ni usa la IA. Las casas sin reglas (tienen
  Betfair, Retabet, Paf, Speedybet, Winamax, PokerStars, Luckia y Sportium) también salen. «Copiar para Claude» copia uno o dos ejemplos de cada tipo,
  sin el número de la apuesta.
- **Entrar solo:** en «⋯» de cada casa, apagado si no lo activas. Con la sesión cerrada, espera a que
  Bitwarden (u otro gestor que rellene al cargar la página) ponga usuario y contraseña y pulsa «Entrar» una vez. No
  escribe, guarda ni envía la contraseña: solo mira si el campo está vacío. Si pide SMS, captcha o no entra, lo dice,
  deja la pestaña abierta y no vuelve a intentarlo en esa casa hasta que entres tú o lo reactives.
- **Copiar a mano:** si no quieres usar el código del bot.

Cómo lee cada casa está en el README de Apostar. Las pruebas, en `tests_extension/`.

### 1.6.7
- **Lista de lo leído:** una apuesta en curso sale «pendiente». Antes, si su mercado era «Ganador», ponía «ganador» en verde como si
  estuviera ganada; era solo la etiqueta, en el tracker se guardaba pendiente.

### 1.6.6
- **888sport:** lee su historial («Ver todo tu historial de apuestas») por el número de cada apuesta, y va solo a él si la página guardada no
  enseña ninguna. Antes tomaba el enlace «Más información» del pie por una apuesta. Lee las liquidadas; las abiertas, cuando se resuelven.
- **PokerStars:** un marcador en directo («1 2») o una flecha de la página ya no pasan por números de página: la lista de abiertas se da por
  vista entera. Si no la ve, dice por qué.

### 1.6.5

- Versus, quitada: ya no sale en la lista de casas. Sus apuestas siguen en el tracker.

### 1.6.4

- PokerStars sin apuestas («La sección Mis Apuestas está vacía») ya no da error.

### 1.6.3

- La lista de Winamax dice el partido, lo apostado y cómo acabó (antes, «Reembolsado…» o la fecha de título).

### 1.6.2

- En el menú, «Abrir panel» y un botón «Leer» en cada casa.

### 1.6.1

- **Winamax:** en la lista, cada combinada dice cuántas de sus selecciones ha leído. Y el título de cada apuesta es el partido, no su número.

### 1.6.0

- Menú nuevo, con las casas y cómo acabó cada una, y sin fechas ni opciones sueltas a la vista.
- Recuadro pequeño con lo que hace, en la página en la que estés.
- La página de las casas: un botón «Leer» por casa y el resto en «⋯»; cada apuesta, con su partido, resultado y fecha.

### 1.5.4

- Luckia: pasa sola a «Cerradas». Antes solo lo hacía si en ese momento tenías abiertas y su botón se llamaba como en otras casas.

### 1.5.3

- **Winamax:** abre cada combinada con su icono antes de copiarla, para leer sus selecciones. Solo las que va a guardar.
- **«Releer 30 días»:** baja más, hasta 180 días, si hay combinadas guardadas sin sus selecciones, y las completa. (Necesita el tracker actualizado en Railway.)

### 1.5.2

- **Sportium:** en «una a una», las del historial completo dicen también qué apostaste y el partido.

### 1.5.1

- «Ver estado» y el menú van a la página que está leyendo también en Chrome 153: esa versión no dice la dirección de las páginas de la
  propia extensión, y se abría otra.

### 1.5.0

- **Sportium** (y Versus, que es la misma web): «Copiar» fallaba porque buscaba un desplegable y las recién saldadas ya lo enseñan todo.
  Ahora copia esas y, si hay que mirar más atrás, entra en «Historial de apuestas completo» y abre las demás una por una, sin repetir las
  ya leídas. Si el filtro de fechas («Semana pasada») se queda corto, elige uno más largo; si no puede, avisa. Si no sabe volver de una apuesta a
  la lista, para, guarda lo leído y lo dice.
- **Reglas** (servidor): Winamax, PokerStars, Luckia y Sportium, apuestas simples ya resueltas. Si la casa no dice el deporte y no se deduce
  con seguridad de la liga, los equipos o la línea, esa apuesta va a la IA.

### 1.4.0

- **PokerStars:** pasa de página con su barra de abajo; se quedaba en las primeras.
- **Speedybet:** a veces daba la lista por acabada en las 10 primeras. Su marco puede ser más alto que la lista y se pasaba de largo la última; ahora para en ella.
- **Paf y Speedybet:** abre cada apuesta que copia, pulsando su primera línea, para leer el deporte, la competición y la fecha del partido
  («Baloncesto / NCAAB»). No pulsa ningún botón («Cobrar apuesta» tampoco). Si en dos seguidas no aparece el deporte, deja de abrirlas y
  las copia como están. «Comprobar» no las abre.
- **Reglas** (servidor): el deporte lo dice la apuesta abierta. Mercados nuevos: «Cuotas del partido», «Ganador - Prórroga incluida»,
  «Doble Oportunidad», «Hándicap 3-Way», «Descanso», «Hándicap - 1.ª parte», «Total asiático», «Más Tarjetas», «Marca o da una asistencia»,
  «Ambos Equipos Marcarán», «Pago Anticipado», hockey en tiempo reglamentario, fondo y biatlón, y «Cobro de apuesta confirmado».

### 1.3.1

- «Buscar las que no sé leer» sale siempre en el menú; sin el código del bot, lleva a Configuración.
- **Speedybet:** su lista va en un marco y puede cargar más al bajar la página de fuera: ahora baja la lista, luego esa página y, si no,
  gira la rueda del ratón de verdad (Brave avisa de la depuración un momento).
- **Reglas de Paf y Speedybet** (servidor): pendientes con «Cobrar apuesta», combinadas de varios partidos (de doble a óctuple, con «Cuotas:»),
  «Resultado Final» y «Apuesta sin empate» dentro de ellas. Sueltas, estas dos no dicen si es fútbol o balonmano: siguen yendo a la IA.

### 1.3.0

- «Buscar las que no sé leer» (hace falta el tracker actualizado en Railway).
- Paf, Speedybet y Retabet: si la lista ya lo enseña todo, se copia tal cual, sin desplegar.

### 1.2.0

- «Entrar solo», por casa.

### 1.1.0

- «Comprobar que no falta ninguna» (hace falta el tracker actualizado en Railway).
- Lo que borras en el tracker no vuelve a entrar al leer la casa: se cuenta como «en la Papelera».

### 1.0.2

- «Ver estado» en el cuadro de la casa lleva a la página con lo que lleva leído cada una. El menú va a esa misma
  página si ya está abierta, y al abrirla de nuevo enseña cómo acabó la última lectura.

### 1.0.1

- PokerStars: antes de leer las abiertas comprueba que la lista es esa; si no cambia, no la lee y lo dice.
- PokerStars: «Has ganado…» y «Ganancia:» cuentan como resuelta aunque la lista sea la de abiertas.
- «Parar» y «Deshacer la última lectura».

### 1.0.0

Sale de Apostar (antes OddsHub Stake Cap 1.99.5), con lo de siempre y la fecha «No leer antes de».
