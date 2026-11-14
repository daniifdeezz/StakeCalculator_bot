# OddsHub Stake Cap (extensión de Chrome/Edge/Brave)

Ajusta el stake que calcula OddsHub (Kelly 25 % sobre 100 u) a lo que de verdad
hay que apostar.

## En el terminal
- **EV > 20 %:** el stake se recalcula como si el EV fuera del 20 %
  (stake de OddsHub × 20 / EV), porque esos EV suelen estar inflados.
- **Tope:** después se limita a 2u. Los stakes ajustados salen en naranja.
- **Avisos:** `⚠ EV>20` y `⚠ cuota>5` en rojo. La cuota se deduce de
  `fair × (1 + EV)`.
- **Dinero:** con el valor de la unidad puesto, `stake 2u · 25€`, redondeado a
  un decimal.
- Pasando el ratón por encima se ve el stake original de OddsHub y por qué se
  ha cambiado.

## En la ventana Track bet
- El campo **Stake** se ajusta solo con las mismas reglas (EV 20 % y tope 2u)
  cada vez que OddsHub lo rellena, también al cambiar la cuota. Así se registra
  lo que realmente apuestas.
- La etiqueta muestra `STAKE → 2u · 25€ (OddsHub 4.29u)` y los avisos.
- Si escribes tú un stake, o el dinero en la casilla de debajo, se respeta tal
  cual aunque pase de 2u.

## Enlaces de Retabet
Los enlaces a `apuestas.retabet.es` se abren en `madrid.retabet.es`, con la
misma ruta. Se puede desactivar desde el icono.

## Retabet, PokerStars, Betfair y Luckia: cuota real y stake al portapapeles
1. En OddsHub pulsa el enlace de la casa (en la fila o en "Open … ES" de
   Track bet). La extensión recuerda la cuota justa de esa apuesta y, si es el
   enlace de la fila, abre también su Track bet.
2. En la casa añade la selección al boleto. La extensión busca en el boleto la
   selección de ese mismo partido (por el número de evento del enlace), lee su
   cuota, calcula el stake (Kelly 25 % de 100u, EV máx. 20 %, tope 2u) y
   **copia el importe** al portapapeles: en euros enteros en Retabet (no admite
   decimales) y con dos decimales en PokerStars y Betfair (`2.35`) y Luckia (`2,35`).
   Si la cuota del boleto se aleja más de un 35 % de la de OddsHub, se toma
   por otra apuesta (otro mercado) y no se copia. El icono muestra el
   importe (`9€`), `NO` si a esa cuota ya no hay valor, o `?` si el boleto no
   tiene ese partido o la selección está suspendida.
   En Betfair el enlace de OddsHub solo lleva a la portada (sin partido), así
   que se toma la selección que añades, la de cuota más parecida a la de
   OddsHub si hay varias, y nada si la cuota se aleja más de un 35 %.
   Lo que ya hubiera en el boleto al abrir el enlace se ignora: solo cuenta lo
   que añades después. Si la selección del partido ya estaba, quítala y vuelve
   a añadirla para que se copie.
3. Pega con Ctrl+V en la casilla de importe.
4. Vuelve a OddsHub: Track bet ya tiene la cuota real y el stake apostado.

En la casa la extensión solo **lee** la página: no escribe, no pulsa nada y no
añade nada. Funciona durante 30 minutos desde que pulsas el enlace en OddsHub,
y necesita el valor de la unidad para calcular el importe.

Al actualizar la extensión, las pestañas de OddsHub abiertas se recargan solas
para usar la versión nueva. Si alguna no lo hace, sale un aviso naranja
"recarga la página (F5)".

Si algo no funciona, abre el icono → **Diagnóstico casa de apuestas**: dice en qué
paso se queda. "Copiar diagnóstico" copia los detalles para pasarlos al chat.

## Ajustes (icono de la extensión)
Tope en unidades, valor de 1 unidad y moneda, EV máximo para el stake (0 =
desactivado) y cuota a partir de la que avisa (0 = desactivado).

## Instalación
1. Descarga esta carpeta (`oddshub-stake-extension/`).
2. Abre `chrome://extensions` y activa el **Modo desarrollador**.
3. Pulsa **Cargar descomprimida** y elige la carpeta.
4. Recarga oddshub.io/terminal.
