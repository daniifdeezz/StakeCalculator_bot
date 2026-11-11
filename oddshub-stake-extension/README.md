# OddsHub Stake Cap (extensión de Chrome/Edge/Brave)

Cambia el `stake X.XXu` del terminal de oddshub.io (Kelly 25 % sobre 100 u que ya
calcula la web) por la cifra a apostar con tope: `min(X.XX, 2)`.

- Los stakes que pasan del tope se ven como `2u` en naranja. Al pasar el ratón,
  se ve el valor original de OddsHub.
- Se actualiza solo cuando el terminal refresca filas o cuotas.
- Desde el icono de la extensión puedes cambiar el tope o desactivarla.
- Si pones el valor de 1 unidad (y la moneda), añade el dinero a apostar:
  `stake 2u · 25€`. Con el valor vacío o a 0 solo muestra unidades.
- En la ventana **Track bet** añade la cifra a la etiqueta del campo Stake
  (`STAKE → 2u · 25€`) y la recalcula al cambiar la cuota o el stake. No
  modifica el valor del campo.
- Con el valor de la unidad puesto, bajo el campo Stake de **Track bet** sale
  una casilla de dinero: escribe lo que has apostado de verdad (p. ej. `5`) y
  rellena el Stake con las unidades equivalentes.

## Instalación

1. Descarga esta carpeta (`oddshub-stake-extension/`).
2. Abre `chrome://extensions` y activa el **Modo desarrollador**.
3. Pulsa **Cargar descomprimida** y elige la carpeta.
4. Recarga oddshub.io/terminal.
