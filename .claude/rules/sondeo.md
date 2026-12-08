---
paths:
  - "src/sondeo_set.py"
  - "scripts/sondear_set.py"
  - "src/api/rutas/sondeos.py"
  - "web/src/paginas/Sondeos*"
  - "tests/test_sondeo_set.py"
  - "tests/test_api_sondeos.py"
  - "src/cerrojo_sondeo.py"
  - "tests/test_cerrojo_sondeo.py"
---

# Sondeo de un set

### Sondear un set entero sin agregarlo a la wishlist

`scripts/sondear_set.py <set>` (lógica en `src/sondeo_set.py`) responde "¿ya hay copias de este
set en venta en Chile?" para un set recién salido. Nació con Mystery Booster Commander (`mbc`,
2026-11-01), y no se metió en la wishlist porque Card Kingdom todavía no lo listaba (sin
benchmark no hay Dólar Efectivo), el pipeline no empareja la edición y 80 cartas más alargaban
la corrida diaria y llenaban el carrito de cartas que no se compran. Decisiones:
* **No escribe en la base**, como la búsqueda puntual: ni precios, ni corrida, ni historial.
  Cada sondeo deja `referencia.csv`, `ofertas.csv` y `resumen.txt` en
  `reportes/sondeo_<set>/<fecha_hora>/` y se compara con el sondeo **completo** anterior; uno
  acotado con `--carta` se guarda con sufijo `_parcial` y no sirve de base.
* **Una carta nueva se reconoce por el nombre; una reimpresión exige set y número**
  (`clasificar_impresion`). Lo decide el `reprint` de Scryfall, no la unicidad del nombre:
  `Oracle of the Alpha` es la #64 de `mbc` y también de Mystery Booster 2, y en el primer sondeo
  las tres copias de MB2 (~$190.000) salían como del set. paytowin rotula el Mystery Booster de
  2019 como "[Mystery Booster]", prefijo del nombre del set: queda como dudosa, no como del set.
* **Recorre también tiendas fuera del sistema** (mapeo del 2026-10-06): metagame, inekosingles y
  gamehub (WooCommerce), afkstore (Shopify) y chronomagic (Jumpseller) con los extractores del
  proyecto; zendicard por
  su búsqueda HTML (la Store API da 403); y las listas de WhatsApp vigentes. chronomagic corre
  **después** de las tiendas del sistema, porque el límite de Jumpseller es de la plataforma
  (Arquitectura #5). Quedan fuera untap (no tenía la edición cargada), cardindex y tcgcard (solo
  por `/api/`, prohibido en su robots) y gamingplace (Cloudflare).
  **piedrabruja se quitó el 2026-11-06.** Desde el 2026-11-05 `/products.json` responde 429 con
  `Retry-After: 60` desde la primera petición y sigue igual tras esperar tres veces lo pedido, y
  `/collections/all` da lo mismo, en su JSON y en su HTML. El camino alterno no sirve:
  `/search/suggest.json` responde 200, pero su búsqueda es difusa y no trae la carta aunque venda
  singles (`Ekthi` trae Pokémon y Dixit, `Rhystic Study` sobres y fundas). En los cuatro sondeos
  guardados de `mbc` no aportó una sola oferta: dos terminaron en el 429 y los otros dos no dejaron
  aviso de falla. Volver a agregarla pide que `/products.json` responda de nuevo, no insistir contra
  el 429.
* **tcgmatch da la referencia en pesos y avisa cuando aparecen publicaciones.** La página del
  set (`/cartas/magic/<slug>`) trae en `__NEXT_DATA__` solo las primeras 24 fichas; el resto lo
  pide el navegador a `/api/`, prohibido en su robots. Las fichas (`/producto/catalogo/<id>`)
  sí están permitidas y sus ids son correlativos, así que `ids_por_sondear` completa los grupos
  de ids vistos (medido en `mbc`: 80 de 80). El `price` del ld+json existe aun sin stock: es la
  referencia de mercado (TCGplayer a ~$881 por dólar); lo que dice si hay copias es
  `availability`.
* Tarda ~20 min con 80 cartas, casi todo en las tiendas del sistema; los extractores van
  callados salvo con `-v`.
* **En la app web es la pestaña *Sondear set*** (`src/api/rutas/sondeos.py`, `web/src/paginas/Sondeos.tsx`,
  2026-11-05): un botón, el avance por fuente y lo guardado, con su comparación contra el sondeo
  anterior. La consola y la app leen lo mismo (`resultados`). Decisiones:
  - **Es `scripts/sondear_set.py -v` como subproceso**, con un ejecutor propio y su log
    (`obtener_ejecutor_sondeo`, `ultimo_sondeo.log`), por las mismas razones que la corrida (Reglas
    #6). El `-v` no es para leerlo: las líneas de avance de los extractores son el contrato que
    dibuja el tablero (`src/progreso.py`). Las fuentes que no son extractores (tcgmatch,
    zendicard) emiten esas mismas líneas con los helpers de `BaseExtractor`.
  - **Es exclusivo con la corrida en las dos direcciones**, y no por los datos, que no se tocan:
    recorren las mismas tiendas, y juntas serían el doble de carga (Arquitectura #5).
  - **Y lo es también fuera de la app** (`src/cerrojo_sondeo.py`, 2026-11-07). Antes la corrida
    programada y la consola no sabían de un sondeo vivo: ese día un sondeo lanzado desde la app
    (10:23 a 11:16) corrió en paralelo con la corrida programada pendiente (10:27), y desde las
    12:47 Shopify bloqueó la IP el resto del día. Ahora el sondeo deja `sondeo_en_curso.json`
    con su PID mientras dura (juzgado por proceso vivo, como el cerrojo de corridas: un archivo de
    un sondeo muerto no bloquea). Una corrida que lo encuentra **espera** a que termine, hasta
    `MINUTOS_ESPERA_SONDEO` (45), y después corre igual: abortar perdería la corrida del día.
    `--forzar` no espera. Un sondeo por consola con una corrida viva se niega (es opcional y se
    repite después), y la app no lanza una corrida con un sondeo de consola vivo.
  - **El ejecutor vive en el proceso del servidor**: si se reinicia con un sondeo andando, el
    sondeo termina y guarda, pero la app deja de ver su avance. Ya no deja lanzar otro: el
    cerrojo (`sondeo_en_curso.json`) lo sigue viendo.
  - **El código del set llega escrito a mano** y va a un argumento del subproceso y al nombre de una
    carpeta: se valida contra `CODIGO_SET`. Un `sondeo` viejo se elige de la lista de lo guardado;
    nunca se arma la ruta con lo que llega en la consulta.
  - **Se guarda recién al terminar**: cancelar no deja nada a medias. `meta.json` guarda el nombre
    del set y los avisos; los sondeos anteriores no lo tienen y se leen igual.

* **`_edicion_calza` es de la búsqueda puntual** (`src/busqueda.py`) y se aflojó el 2026-12-07 para
  elegir la versión (ver `busqueda.md`): quita "Universes Beyond:", "Variants", "Decks" y
  "Eternal-Legal", y acepta un nombre de set largo contenido en la edición. También clasifica el
  sondeo.
* Las cartas del set van con su **nombre oficial** (una doble por su cara de adelante,
  `catalogo.md`); las listas de WhatsApp quedan como las escribió el vendedor y se cruzan también
  por su primera cara.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/sondeo_set.py` | Sondeo de un set entero en las tiendas del sistema, tiendas externas y WhatsApp, sin escribir en la base |
| `scripts/sondear_set.py` | Consola del sondeo (`--comparar`, `--solo-sistema`, `--carta`); deja CSV en `reportes/sondeo_<set>/`. También lo lanza la pestaña *Sondear set* |
