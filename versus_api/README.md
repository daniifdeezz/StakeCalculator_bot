# API de cuotas de Versus

API privada con las cuotas de **versus.es** para buscarlas rápido. Lee los mismos
ficheros públicos que descarga la web (sin navegador ni iniciar sesión) y guarda
en memoria todos los partidos: tarda unos segundos en la primera consulta y
milisegundos en las siguientes (o 1 s si toca actualizar).

`versus.uk.com` no tiene nada que ver: es una revista de fútbol, sin cuotas.

## Consultas

Todas, menos `/health`, piden la cabecera `X-API-Key`. En `/docs` se pueden ver los parámetros.

| Ruta | Qué da |
|---|---|
| `/cuotas?q=…` | **Búsqueda rápida**: una fila por cuota. Filtros: `mercado`, `seleccion`, `linea`, `deporte`, `competicion`, `directo`, `horas`, `cuota_min`, `limite` |
| `/eventos?q=…` | Partidos (sin cuotas), con los mismos filtros de partido |
| `/eventos/{id}` | Un partido con todos sus mercados |
| `/competiciones?deporte=…` | Competiciones con partidos |
| `/deportes` | Deportes y cuántos eventos tienen |

```bash
curl -H "X-API-Key: $VERSUS_API_KEY" "http://localhost:8000/cuotas?q=palace+arsenal&mercado=total+goles&linea=2.5"
```

- No importan tildes, mayúsculas ni el orden, y basta con el principio de cada
  palabra (`barc real`). No conoce apodos (`barsa`).
- `completo=true` en `/cuotas` añade los mercados de **jugadores**, que Versus
  publica aparte por partido (como mucho 5 partidos por búsqueda; si hay más, la
  respuesta dice `"completo": false`). `/eventos/{id}` ya los trae.
- `cuota: null` es una selección retirada. `actualizado` es la hora de los datos.
- No incluye carreras (caballos, galgos) ni deportes virtuales.

## Arrancar

```bash
pip install -r requirements.txt
```

```bash
VERSUS_API_KEY=una-clave-larga uvicorn app.main:app
```

**Railway:** servicio nuevo del mismo repo con *Root Directory* `/versus_api`,
*Config file path* `/versus_api/railway.json` y *Watch Paths* `/versus_api/**`.
Usa unos 250 MB de memoria.

| Variable | Valor |
|---|---|
| `VERSUS_API_KEY` | obligatoria; sin ella la API no contesta |
| `VERSUS_TTL` | opcional; segundos mínimos entre lecturas de Versus (10; mínimo 5) |
| `BOT_TIMEZONE` | opcional; por defecto `Europe/Madrid` |

## Cómo funciona

Versus publica una foto completa de las cuotas y, cada segundo, los cambios
acumulados desde esa foto. Solo se lee cuando alguien consulta la API: `getmeta` y
unos 3 ficheros, y la foto entera cuando sale una nueva. Si Versus falla más de 2
minutos, la API responde 503 en vez de dar cuotas viejas.

- `app/binbag.py`: lee el formato de los ficheros (LZMA + tablas por columnas).
- `app/store.py`: las cuotas en memoria. `app/client.py`: las descarga y actualiza.
- `app/main.py`: la API. `python -m pytest` pasa las pruebas, sin red.

No es una API oficial: si Versus cambia el formato dejará de funcionar (503 y
`refresh failed` en el registro) hasta adaptarla.

**Uso personal.** Las condiciones de Versus (apartado 20) prohíben reproducir o
distribuir su contenido salvo a título personal: no compartas la clave ni
publiques las cuotas.
