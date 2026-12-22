# Tracker (extensión de Chrome/Edge/Brave)

Lee «Mis apuestas» en las casas y las guarda en BetTracker. Va aparte de
[Apostar](../oddshub-stake-extension/): si una casa cambia y deja de leerse, no afecta mientras apuestas.

## Instalar

1. `chrome://extensions` → Modo de desarrollador → «Cargar descomprimida» → esta carpeta.
2. En Apostar: Configuración → Bot → «Copiar para Tracker».
3. En Tracker: Configuración → pégalo en «Código del bot». También vale el código de `/extension`.

## Uso

- **Leer y guardar las nuevas:** en «Mis apuestas» de una casa.
- **Leer apuestas de todas las casas:** abre cada una, lee y la cierra.
- **No leer antes de:** lo apostado antes de esa fecha no se lee ni se guarda. Una pendiente más antigua que
  ya está en el tracker solo se resuelve si la casa la enseña antes de llegar a esa fecha.
- **Copiar a mano:** si no quieres usar el código del bot.

Cómo lee cada casa está en el README de Apostar. Las pruebas, en `tests_extension/`.

### 1.0.0

Sale de Apostar (antes OddsHub Stake Cap 1.99.5), con lo de siempre y la fecha «No leer antes de».
