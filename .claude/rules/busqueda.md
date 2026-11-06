---
paths:
  - "src/busqueda.py"
  - "src/db/busquedas.py"
  - "src/db/veredictos.py"
  - "src/api/rutas/busqueda.py"
  - "scripts/buscar_carta.py"
  - "tests/test_busqueda.py"
  - "tests/test_api_busqueda.py"
  - "tests/test_veredictos.py"
---

# Búsqueda puntual de una carta

### Buscar una sola carta sin agregarla a la wishlist

`scripts/buscar_carta.py` (lógica en `src/busqueda.py`) responde "¿cuánto sale esta carta
hoy?" con los mismos extractores, el mismo filtro estricto y la misma analítica que el
pipeline, pero **no escribe precios**: no abre corrida, no toca `dim_cartas` ni `fact_precios`,
y por eso tampoco toma el cerrojo de `dim_ejecucion`. Lo único que deja es su propio registro
en el historial (ver más abajo). Sí lee configuración (tiendas activas,
tasa, comisión, entrega, rechazos a mano) porque el número que importa es el total.

* **El nombre se resuelve en Scryfall** (`/cards/named?fuzzy=`), que acepta errores de
  tipeo y también el **nombre alternativo** de una impresión (`flavor_name`): "Dwight
  Schrute, Hay King" es la Secret Lair #2165 de `Heliod, Sun-Crowned`, no una carta propia.
* **Se consulta con todos los nombres de la carta** —el de Oracle y los alternos de sus
  impresiones—, y hace falta: medido el 2026-09-30, casi todas las tiendas la publican como
  `Heliod, Sun-Crowned [Secret Lair] ... #2165`, pero paytowin la titula `Dwight Schrute,
  Hay King - Heliod, Sun-Crowned [Secret Lair Drop Series]`, y el filtro de Shopify se queda
  con el primer segmento: buscando solo "Heliod" no aparece nunca. Card Kingdom lo pone en
  `variation`, que el extractor no lleva al título; sobrevive en la URL.
* **Pedir el nombre alterno es pedir esa impresión.** Cada oferta se clasifica con lo que
  publica la tienda (`clasificar_impresion`): el nombre alterno en título o URL, o código de
  set + número (`SLD-2165`, `#2165` con la edición correcta) la confirman; otro número de la
  carta en el mismo set (`sld-214`) u otro set la descartan; la edición correcta **sin
  número** queda como `impresión sin confirmar` y se muestra aparte, sin competir (mismo
  criterio que un token sin edición declarada). El benchmark se filtra igual, así que el
  Dólar Efectivo se mide contra la #2165 de Card Kingdom y no contra la #214, más barata.
* Pedir el nombre de Oracle es "cualquier impresión": compiten todas, como en el ranking.
* El Dólar Efectivo de **cada** oferta sale de `calcular_benchmark_dolar_efectivo` llamado
  oferta por oferta, no de una copia de la fórmula (Reglas #4).
* Un motor que revienta (Card Kingdom sin pricelist) deja la búsqueda sin benchmark, no sin
  precios: a diferencia del pipeline, acá no se aborta.
* **Tus veredictos mandan sobre la clasificación** (`dim_oferta_impresion`, `src/db/veredictos.py`).
  La edición sin número no se resuelve leyendo: hay que abrir el enlace. Lo que respondes
  ("es esta" / "no es esta") se guarda por **carta + impresión + tienda + publicación** y
  manda en las dos direcciones. No va en `dim_oferta_excluida` porque esa es por carta:
  rechazar el SLD #214 de paytowin ahí lo sacaría también buscando "cualquier Heliod", donde
  sí vale. La publicación se identifica por la URL **sin query** (en Shopify NM y foil son
  `?variant=` del mismo producto, una sola impresión) y, sin URL, por el título (catlotus),
  porque la edición sola no distingue la #214 de la #2165. Volver a "automático" borra la
  fila. Primer caso real (2026-09-30): paytowin `heliod-sun-crowned-secret-lair-drop-series`
  es la #214 y cardnexus `heliod-sun-crowned-5` es la #2165.
* **Cada búsqueda queda en el historial** (`fact_busqueda`, `registrar_busqueda`), con su
  fecha y hora, desde la app web y desde el bot (`origen`), para comparar una búsqueda vieja con
  una reciente. Decisiones que conviene no deshacer:
  - Se guarda la **extracción cruda** (`registros_json`), no solo el resultado: comparar mide las
    dos búsquedas **con la configuración de hoy** (veredictos, comisión, entrega, canasta), así
    que la diferencia es del mercado y no de la vara. El resumen `mejor_*` es el de ese momento y
    sirve solo para listar sin volver a medir.
  - Se compara solo **la misma carta y la misma impresión pedida** (`carta_nombre` + `set_code` +
    `numero`): "Dwight Schrute" y "cualquier Heliod" son preguntas distintas.
  - La oferta se reconoce entre búsquedas por tienda + publicación (`Clave`) + idioma, estado y
    acabado; solo entran las que compiten (elegibles, sin Card Kingdom).
  - En la app web, la búsqueda queda en el historial **antes** de marcarse como lista, y una
    búsqueda vieja se reabre desde la base aunque el servidor se haya reiniciado.
  - Si guardarla falla, la búsqueda igual responde (ERROR al log): el historial es un extra.
* **Por Telegram, escribiéndole el nombre al bot** (`src/bot_telegram.py`, ver *Bot de
  Telegram*): la misma `buscar_carta`, respondida en un mensaje.
* **En la app web es *Buscar carta*** (`src/api/rutas/busqueda.py`). La búsqueda se separa en
  `extraer` (red, ~10-60 s, en un hilo propio porque abre su `asyncio.run`) y `medir` (local),
  que se rehace en cada consulta: un veredicto o los supuestos de la portada (canasta,
  tolerancia) se ven al instante sin volver a las tiendas. No es un subproceso como el
  pipeline porque no escribe precios y tarda segundos, no minutos. La API importa el módulo
  como `busqueda_puntual` y lo llama por atributo, que es lo que permite a las pruebas
  reemplazar Scryfall y las tiendas.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/busqueda.py` | Búsqueda puntual de una carta en todas las tiendas, sin wishlist y sin escribir en la base |
| `scripts/buscar_carta.py` | Consola de la búsqueda puntual (`--tienda`, `--todas`, `--canasta`) |
| `src/db/busquedas.py` | Historial de búsquedas puntuales (`fact_busqueda`): guardar, listar y reabrir |
| `src/db/veredictos.py` | Si una publicación es o no una impresión concreta, según el usuario (`dim_oferta_impresion`) |
