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
  - "tests/test_memoria_busqueda.py"
  - "src/db/consultas_tienda.py"
  - "tests/test_versiones_busqueda.py"
  - "tests/fixtures/versiones/**"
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
* Pedir el nombre de Oracle es "cualquier impresión": compiten todas, como en el ranking. Desde el
  2026-12-07 la versión se puede cambiar después de buscar (ver *Elegir la versión*).
* El Dólar Efectivo de **cada** oferta sale de `calcular_benchmark_dolar_efectivo` llamado
  oferta por oferta, no de una copia de la fórmula (Reglas #4).
* Un motor que revienta (Card Kingdom sin pricelist) deja la búsqueda sin benchmark, no sin
  precios: a diferencia del pipeline, acá no se aborta.
* **Tus veredictos mandan sobre la clasificación** (`dim_oferta_impresion`, `src/db/veredictos.py`).
  **Desde el 2026-12-07 son de cada persona** (columna `persona`; los de antes, del administrador),
  como los rechazos y la entrega: `medir(persona=...)` mide con los de quien mira, y cualquier
  persona puede darlos (decisión del usuario: «corresponde que cada uno decida»). El bot y el
  resumen del historial miden con los del administrador.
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

### Memoria y fila: varias personas buscando a la vez (2026-12-06)

Con la app abierta a amigos, el usuario pidió que las búsquedas no se superpongan ni le manden
muchas peticiones a la vez a las tiendas. Antes había un `Lock` global y a un amigo se le
respondía 409 si había cualquier búsqueda en curso; y cada búsqueda salía a todas las tiendas
aunque la misma carta se hubiera buscado un minuto antes. Ahora (`extraer_con_cache` en
`src/busqueda.py`, `FilaTiendas` en la ruta):

* **Memoria por carta y tienda** (`cache_consulta_tienda`, `src/db/consultas_tienda.py`): lo que
  trajo cada tienda para cada carta sirve **6 h** (`HORAS_VIGENCIA_CONSULTA`) a cualquiera, desde
  la app y desde el bot (vive en la base, así que también sobrevive a un reinicio). Seis horas
  acotan a cuatro visitas por día cada carta en cada tienda, haya la gente que haya, y siguen
  siendo "el precio de hoy": los precios de estas tiendas se mueven de un día para otro. Lo que
  más cambia es el stock, y por eso el resultado dice de cuándo son los precios (`consultada`).
  - Va **por tienda**, no por búsqueda: si una tienda faltó, solo a esa se le vuelve a preguntar.
  - **Solo se guarda lo completo** (`Extraccion.incompletas`, `BaseExtractor.quedo_incompleta`):
    un motor que reventó, un fallo definitivo, una página sin formato o un abandono no se
    recuerdan como "sin stock" durante 6 h.
  - La fila responde a una pregunta: si cambian los nombres consultados (`consultas`), no se usa.
  - **Card Kingdom no pasa por la memoria**: no sale a la red (índice en RAM) y es el benchmark.
  - El administrador puede saltarla («Consultar de nuevo», `actualizar`); un amigo no.
  - El historial (`fact_busqueda`) sigue guardando lo usado, venga de la memoria o no.
* **Fila en orden de llegada** (`FilaTiendas`): una búsqueda a la vez sale a la red, como antes,
  pero las demás esperan su turno y ven cuántas tienen adelante (`en_cola`, `posicion`), en vez
  del 409. Un `Lock` no garantiza el orden ni da la posición. **Solo hace fila lo que va a la
  red**: si todo está en la memoria, responde al momento; y al tocarle el turno vuelve a mirarla,
  porque la de adelante pudo ser la misma carta.
* **Una búsqueda igual a una en curso se suma a esa** (misma carta, impresión y tiendas): dos
  personas buscando lo mismo le preguntan una sola vez a cada tienda.
* **Topes para amigos**: una búsqueda a la vez por persona (429) y hasta `MAXIMO_EN_FILA` (8)
  esperando (503). El administrador no tiene tope.
* No toca la corrida diaria: la búsqueda sigue conviviendo con ella como antes.

## Elegir la versión (2026-12-07)

Un amigo buscó una carta y le salió la de Universes Beyond. En *Buscar carta* la versión se elige
**después** de buscar (`GET /api/busquedas/{id}?version=`, `?v=` en la URL del front): «cualquiera»,
`uw` (Universes Within: lo que no es UB), `ub` o una impresión (`set:número`). No cambia qué se le
pregunta a las tiendas (`consultas`), solo cómo se clasifica cada oferta, así que es instantáneo y
no gasta la memoria ni la fila. `carta_para_version` arma la carta; la pedida se devuelve tal cual.
* **Las versiones salen de las impresiones que ya se pedían** a Scryfall (`versiones_de`), ahora
  con `include_extras` (sin eso faltaban las de los World Championship Decks: Ancient Tomb de Kai
  Budde). Fuera lo digital y las Art Series. Viajan con el historial (`carta_json`); una búsqueda
  guardada antes no las trae: su versión pedida sigue sirviendo y `uw`/`ub` responden 422.
* **Universes Beyond se lee de `promo_types`** ("universesbeyond"), no del sello
  (`security_stamp`): medido ese día, las comunes de Spider-Man (SPM) no llevan sello y hay Secret
  Lair no UB con el triángulo.
* **El nombre impreso** es el `flavor_name` o, en inglés, el `printed_name` ("Rick, Steadfast
  Leader" es la Secret Lair de Greymond; "Balin's Tomb", la LTC de Ancient Tomb).
* **Con `uw`/`ub`** (`clasificar_version`), de la evidencia más fuerte a la más débil: el nombre
  impreso en título o URL (la URL de Card Kingdom dice "balins-tomb"), el set con su número, el set
  solo, el código de set con el número. Si todas las impresiones posibles son del grupo, compite;
  si ninguna, "otra impresión"; si hay de las dos (una Secret Lair sin número) o el set no es de
  la carta, "sin confirmar", aparte. Con «una impresión» se usa `clasificar_impresion`, como con
  el nombre alterno, y los veredictos van por esa impresión (`version` en el cuerpo).
* **`_edicion_calza` se aflojó** (la usa también el sondeo): quita "Universes Beyond:" y los
  sufijos "Variants", "Decks" y "Eternal-Legal", y acepta un nombre de set de 12 o más caracteres
  contenido en la edición. Medido con las ofertas reales de Mystic Confluence: Card Kingdom escribe
  "The Lord of the Rings: Tales of Middle-earth Commander Decks" y "Marvel Eternal-Legal",
  paytowin "Marvel Universe: Eternal-Legal", y Scryfall "Tales of Middle-earth Commander" y
  "Marvel Universe". "Commander Decks" a secas no se recorta (calzaría con todos los Commander).
* **Referencia aproximada de Card Kingdom** (`_referencia_aproximada`, autorizado por el usuario
  el 2026-12-07): Card Kingdom casi nunca publica el número, y elegir "Commander Masters #108"
  dejaba la búsqueda sin Dólar Efectivo. Con una impresión elegida (o pedida por el nombre
  alterno), si **ninguna** fila de Card Kingdom queda confirmada, vuelven las del set correcto sin
  número, marcadas (`Referencia_Aproximada`; "aprox." en la referencia). Las tiendas sin confirmar
  siguen sin competir, y lo de otro número u otro set sigue fuera. **No con `uw`/`ub`**: ahí
  "sin confirmar" también es un set ajeno o una Secret Lair de las dos familias, y medido con los
  fixtures la referencia caía en una Expedition o en The List (lo encontró `revisor-reglas`).
* La imagen es la de la versión elegida; con «todas», la impresión más reciente que no es UB.

## El marco de cada oferta (2026-12-07)

Con el benchmark por marco (Reglas #4, `dolar-efectivo.md`), cada oferta trae `marco` (Showcase,
Borderless, Extended Art, Retro o "") y `comparabilidad`; la tabla muestra el marco junto a la
impresión y "aprox., otro marco" cuando Card Kingdom no lo tiene. La *Referencia Card Kingdom*
agrupa por acabado, estado **y marco**: es contra lo que se mide. Lo mismo el bot
(`imagenes_telegram.py`) y `scripts/buscar_carta.py`. Lo destapó un amigo con una Icetill
Explorer Showcase foil medida contra la normal.

**Una doble se busca por su nombre oficial**, la cara de adelante (`carta_desde_scryfall`,
`catalogo.md` *Nombre oficial*): el completo perdía tiendalacomarca en Shopify.

## Deuda conocida (actualizar al resolverla)

* **El historial no guarda de dónde salieron los precios.** `fact_busqueda` no tiene
  `consultada_utc` ni `tiendas_en_memoria`: una búsqueda reabierta dice que sus precios son de
  cuando terminó, y comparar dos búsquedas de menos de 6 h sale "igual" sin advertir que la
  segunda salió de la memoria (por eso la prueba de comparar pide `actualizar`).
* **El tope de 8 en fila (503) cuenta solo las que ya entraron a la fila**, así que varios
  pedidos a la vez pueden pasarlo por poco; y rechaza también la que saldría entera de la memoria.
* **El bot no hace la fila de la app** (otro proceso): ver `bot-telegram.md`.
* **El historial y comparar no saben de versiones**: comparan la impresión pedida al buscar, no
  la que se está mirando, y el resumen del historial se mide con la pedida.
* **Con una impresión elegida, Card Kingdom aproximado puede ser de otra del mismo set**: las dos
  de Commander Masters (#108 y la #492 de "Variants") quedan como referencia si su título no
  declara el marco.
* **Los nombres impresos no se consultan en las tiendas**: `consultas` lleva los `flavor_name`,
  no los `printed_name`; una tienda que titule "Rick, Steadfast Leader" no aparece.
* **«Consultar de nuevo» repite contra todas las tiendas activas**, aunque la búsqueda original
  se hubiera acotado a algunas.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/busqueda.py` | Búsqueda puntual de una carta en todas las tiendas, sin wishlist y sin escribir en la base |
| `scripts/buscar_carta.py` | Consola de la búsqueda puntual (`--tienda`, `--todas`, `--canasta`) |
| `src/db/busquedas.py` | Historial de búsquedas puntuales (`fact_busqueda`): guardar, listar y reabrir |
| `src/db/consultas_tienda.py` | Memoria de la búsqueda por carta y tienda (`cache_consulta_tienda`): leer lo vigente y reemplazar |
| `src/db/veredictos.py` | Si una publicación es o no una impresión concreta, según el usuario (`dim_oferta_impresion`) |
| `tests/test_versiones_busqueda.py`, `tests/fixtures/versiones/` | Elegir la versión, con impresiones reales de Scryfall y ofertas reales de las tiendas (2026-12-07) |
