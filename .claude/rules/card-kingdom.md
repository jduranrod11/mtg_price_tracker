---
paths:
  - "tests/test_cartas_dobles.py"
  - "src/extractors/cardkingdom.py"
  - "scripts/renovar_pase.py"
  - "src/runner.py"
  - "src/api/rutas/operacion.py"
  - "tests/test_cardkingdom_pase.py"
  - "tests/test_renovar_pase.py"
  - "tests/test_benchmark_fecha.py"
---

# Card Kingdom: pricelist y pase de Cloudflare

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

1. **Card Kingdom (HITL acotado al pase de Cloudflare):** Card Kingdom tiene protección
   Cloudflare extrema. `CardKingdomExtractor` **NO** hace web scraping, ni abre navegadores,
   ni consulta la web de la tienda: resuelve todas las búsquedas contra un índice en RAM
   construido desde `ck_pricelist_cache.json`. La única salida a la red permitida es la API
   pública oficial de pricelist, y solo cuando el caché supera las 12 horas
   (`HORAS_CACHE_FRESCA`).

   **El pricelist ya se descarga solo**; lo que queda manual es el *pase*. El endpoint
   responde con un **Managed Challenge** (`cf-mitigated: challenge`) a todo cliente cuya
   huella TLS no sea la de un navegador real. Está medido, y no hace falta volver a
   probarlo: 403 con httpx en HTTP/2 y en HTTP/1.1, con headers de Chrome 124 coherentes y
   sin ellos, con el `curl` del sistema, con `curl_cffi` imitando Chrome 124/120/110,
   Safari 17 y Edge, y también desde una IP de EE.UU. (o sea que **no es geografía**).
   Tampoco hay host alterno: `www`, `sealed_pricelist` y la v1 dan 403 igual.

   Lo que sí funciona es un **`cf_clearance` minteado a mano en el navegador**, guardado en
   `ck_clearance.txt` (fuera de git, es por máquina) junto al User-Agent que lo emitió:

   ```
   cf_clearance=<valor de la cookie, DevTools → Application → Cookies>
   user_agent=<navigator.userAgent exacto de ese Chrome>
   ```

   Copiarlo a mano ya no hace falta: `uv run scripts/renovar_pase.py` abre el navegador,
   cosecha el pase y escribe el archivo con la cookie, el User-Agent que la minteó y un
   `emitido_en`. Es **semiasistido** a propósito y no automático: no hay forma de saltarse
   el Managed Challenge, que es lo que esta misma regla documenta. El script es la única
   parte del repo que abre un navegador y **no** es backend de extracción, así que no lo
   alcanza la prohibición de Playwright del stack; el pipeline sigue sin navegadores.
   Tampoco está encadenado a la corrida **programada**: esa corre sola, y abrir una ventana
   ahí sería intrusivo y se colgaría si nadie mira.

   **Lo que sí hay en la app web es un botón que lo lanza** (portada y *Actualizar*), y no
   contradice lo anterior: un clic es justamente la garantía de
   que hay alguien mirando la pantalla, que era el motivo de no encadenarlo. El flujo no
   cambia —sigue abriendo Chrome y sigue siendo semiasistido—, cambia quién escribe el
   comando. Detalles que conviene no deshacer:
   * Se lanza como **subproceso** (`obtener_ejecutor_pase`, el mismo ejecutor del pipeline
     con otro comando y otro log), nunca dentro del servidor: el asistente espera hasta tres
     minutos a que Cloudflare emita la cookie, y la API **síncrona** de Playwright ni siquiera
     arranca en un hilo con un bucle de asyncio.
   * Va por un ejecutor **aparte** del de la corrida: son dos procesos que pueden convivir,
     y compartir el singleton haría que lanzar uno cancelara el seguimiento del otro.
   * Mientras renueva, lanzar una corrida responde 409: leería el pase viejo, porque el
     extractor lo lee al arrancar. El botón **"Renovar pase y actualizar todo"** encadena las
     dos cosas del lado del servidor y lanza la corrida recién cuando el pase quedó bien (ver
     *App web*).
   * Al terminar bien, aparece un atajo que corre el pipeline **acotado a Card Kingdom**
     (`--tienda`), que es el paso que sigue: bajar el pricelist y recargar el benchmark sin
     recorrer las once tiendas. Solo se muestra si el pase sirve y el caché pasó las 12 h,
     o sea cuando la corrida de verdad va a traer algo nuevo. El tablero de avance se dibuja
     con las tiendas que pidió la corrida (la API las recuerda), así que muestra solo CK.
   * Cerrar la ventana de Chrome es la salida limpia —el asistente lo detecta y se rinde sin
     tocar el archivo—; el botón de cancelar mata el proceso y puede dejar el Chrome abierto.

   **Las tres condiciones de abajo son todas necesarias, y las tres están medidas.** Se
   descubrieron una por una haciendo fallar el asistente, así que conviene no "simplificar"
   ninguna:

   * **Mintear en `api.cardkingdom.com`, no en `www`.** La cookie dice `.cardkingdom.com`,
     lo que invita a pensar que cubre toda la zona, pero no: un pase minteado en `www`
     recibe 403 en `api` **incluso desde el mismo navegador que lo emitió**. El clearance
     va por host. Se abre la raíz del host y no la URL del pricelist solo para no volcar
     65 MB en la ventana.
   * **Quedarse con la cookie de `.cardkingdom.com`.** La visita deja **dos** cookies
     llamadas `cf_clearance`, y la de `.cloudflare.com` —la plataforma del desafío— viene
     primero en la lista del navegador. Tomar la primera daba un 403 idéntico al de una
     cookie vencida, con un pase de 17 segundos de vida.
   * **Chrome de verdad (`channel="chrome"`) y sin las flags de automatización.** Con el
     Chromium que trae Playwright el desafío de `api` **no pasa nunca**: queda en 403 por
     más que se espere. Con el Chrome instalado, `--disable-blink-features=
     AutomationControlled` e `ignore_default_args=["--enable-automation"]`
     (o sea `navigator.webdriver = false`), se resuelve solo en segundos.

   Lo que **no** era problema, contra lo que se sospechó: la huella TLS. Un pase minteado
   en Chrome 151 lo acepta `curl_cffi` con su perfil `chrome` sin ajustes, lo que confirma
   la nota de más arriba sobre que las versiones no necesitan coincidir.
   Antes de escribir el archivo, el asistente **recarga el host y exige un 200**: una cookie
   que existe no es un pase que funcione, y cambiar un pase vencido por otro que nunca
   sirvió es peor que no tocar nada.

   Cloudflare ata el pase a la terna **IP + User-Agent + huella TLS**, y por eso la descarga
   va con `curl_cffi` (`PERFIL_TLS`) y no con httpx. La huella **no** necesita coincidir
   exactamente con la versión del navegador: un pase de Chrome 152 se aceptó con la huella de
   Chrome 150. Ojo con las **comillas**: `navigator.userAgent` en la consola imprime el string
   entrecomillado, y copiado tal cual el pase da un 403 idéntico al de una cookie vencida
   (`leer_pase` las saca, y hay una prueba que lo fija). Si cambia tu IP, el pase muere aunque
   no haya expirado.

   Las 12 horas **no son un vencimiento**: si la descarga falla —sin pase, con el pase vencido
   o por un error de red— se sigue usando el caché viejo con un WARNING que dice su antigüedad.
   Descartar un pricelist perfectamente utilizable por haber pasado las 12 h dejaba el día
   entero sin benchmark, que es justo lo que la regla quiere evitar. Los precios de referencia
   no se mueven en horas. El caché se escribe de forma **atómica** (`.parcial` + `os.replace`):
   son ~65 MB y escribir sobre el archivo definitivo dejaba un JSON truncado si la corrida se
   cortaba, perdiendo además el caché anterior, que servía.

   **Cada corrida guarda de cuándo es el pricelist con el que midió** (`dim_ejecucion.
   benchmark_fecha`, el `meta.created_at` del archivo, solo el día porque la hora viene sin
   zona). Hacía falta porque `fecha_extraccion` de las filas de CK dice cuándo corrió el
   pipeline, no de cuándo son los precios: el 2026-09-15 el dashboard mostraba a
   cardkingdom.com como recién actualizado con un pricelist del 2026-08-30, tras dos
   semanas de 403 silenciosos (cada corrida lo anotaba como WARNING en el log y nada más).
   La analítica lo expone como `Benchmark_Fecha`; en la frescura de la app web la fila de
   Card Kingdom usa esa fecha y no la de la corrida, con aviso si pasa de
   `DIAS_BENCHMARK_VIEJO` (3). *Actualizar* muestra además la fecha del pricelist en
   caché (`fecha_pricelist_cache`, que lee solo la cabecera del archivo) y la edad del pase:
   `leer_pase` ahora devuelve `emitido_en`, y un pase de más de `HORAS_VIDA_PASE` (14 h,
   medidas) se anuncia como vencido antes de lanzar la corrida, en vez de prometer que "el
   extractor lo bajará solo". El backfill de la migración salió de `tracker.log`: descargas
   el 2026-08-29 22:50 y el 2026-08-30 15:55, y 403 en todo lo posterior.

   Si aun así el índice queda vacío, `extraer_precios_batch` levanta `BenchmarkNoDisponible`
   y el pipeline **aborta con código de salida distinto de cero**, igual que ante una
   configuración incompleta: nunca se escribe un día entero sin benchmark (todas las cartas
   quedarían en "⚪ Sin Ref." con el run marcado como exitoso).

   **MTGJSON no sirve como reemplazo, y está medido.** Su `AllPricesToday.json` trae precios de
   Card Kingdom para ~97.500 impresiones, a diario, sin Cloudflare, pero **solo un precio por
   acabado**: no tiene `nm_price`/`ex_price`, ni stock, ni URL. El LP tampoco se puede
   reconstruir: el ratio EX/NM es 0,80 en el 95% de los casos, pero el 5% restante **no son
   cartas baratas sino caras** (mediana US$30, p99 US$950, hasta US$8.100). Estimar
   `EX = 0,8 × NM` subestimaría el benchmark hasta en US$810 justo en las cartas más valiosas,
   reintroduciendo el sesgo "parece oportunidad por estar gastada" que la Regla #4 eliminó.

   El pricelist trae, por impresión, `is_foil` y `condition_values` con precio y cantidad de
   cada condición. Se cargan **dos filas por impresión**: NM (`nm_price`, con `price_retail`
   de respaldo) y LP (`ex_price`), porque EX es el equivalente de LP en la escala del proyecto.
   VG y G no se cargan: el pipeline no acepta MP ni peor y serían filas muertas.

   **Las publicaciones "Not Tournament Legal" no entran al índice** (2026-11-17; AUTORIZADO por
   el usuario, que respondió "Constructor y benchmark" a una pregunta que nombraba las Reglas #1
   y #4). Son las que CK marca así en `variation` o `edition`: 2.924 publicaciones (World
   Championships 1.247, 30th Anniversary 594, Collectors Ed 301, Collectors Ed Intl 301, Mystery
   Booster/The List 242, Mystery Booster 2 128, Secret Lair 18, Mystery Booster Commander 10).
   El helper es `no_legal_en_torneo` (`src/extractors/cardkingdom.py`); se aplica al índice del
   extractor (benchmark) y al precio por nombre de `valor_coleccion`. **El precio por impresión
   exacta se conserva**: una copia así que alguien tenga vale lo que vale. Por qué: 31 de las
   1.092 cartas de la wishlist tenían como no foil más barato de CK una no legal, y el
   benchmark salía absurdamente bajo. Underground Sea US$399,99 (30th Anniversary) contra
   US$1.499,99 legal; Volcanic Island 349,99/1.099,99; Badlands 279,99/699,99 (Collectors Ed);
   Metalworker 27,99/229,99 (World Championships); Chrome Mox 59,99/199,99 (lo destapó el
   usuario: el constructor mostraba Chrome Mox muy barato). No se deshace.

## Cartas dobles (2026-12-07)

Card Kingdom nombra con las dos caras **solo las cartas split** («Dusk // Dawn», 129 en el
pricelist); las dobles, las modales y las de aventura van solo por su cara de adelante («Malakir
Rebirth», «Brazen Borrower»). La wishlist las trae con su nombre completo (Moxfield, Scryfall), y
**ninguna de las dobles de la wishlist tenía benchmark**: medido ese día, «Malakir Rebirth //
Malakir Mire» sin filas de Card Kingdom y «Malakir Rebirth» con 4. Ahora, si el nombre completo no
está en el índice, `_fetch_single_card` busca la primera cara (igualdad exacta, la regla de
`_nombre_coincide`). La cara de atrás nunca. Prueba con publicaciones reales del pricelist en
`tests/test_cartas_dobles.py`.

## El marco en el título (2026-12-07)

El título que arma `_fetch_single_card` lleva al final **la palabra del marco** de la
`variation` (Showcase, Borderless, Extended Art, Retro; `marcos_en_texto`), para el benchmark por
marco (Reglas #4, `dolar-efectivo.md`). La `variation` entera no: "0362 - Japan Showcase" se
leería como japonesa. Medido ese día sobre el pricelist: 16.321 de 152.490 publicaciones legales
traen marco, sin falsos positivos ("Retro" es siempre "Retro Frame"), y agregarlo no cambia
idioma, estado, acabado ni edición en ninguno de los ~32.600 títulos.

## Deuda conocida (actualizar al resolverla)

* **Lista manual de ediciones vetadas** (opcional): el usuario prefirió por ahora solo la
  exclusión automática de "Not Tournament Legal" (2026-11-17).

* **El pipeline no distingue el etched del foil de Card Kingdom** (lo vio `revisor-reglas` el
  2026-11-15, al revisar la F2b de `coleccion-mazos.md`). El pricelist marca los dos con
  `is_foil = "true"` y los separa por la `variation` ("Foil Etched"), pero `_fetch_single_card`
  arma el título solo con `is_foil`: Damn MH2 Retro Frame da dos ofertas con el mismo título
  "... - EN NM Foil" (desde el 2026-12-07, "... Foil Retro" las dos), una a US$4,99 (foil) y otra
  a US$3,99 (etched). Choca con "el benchmark
  es del mismo acabado" (Reglas #4). El valor de la colección (`valor_coleccion._acabado_ck`)
  ya los separa; el pipeline no se tocó. Arreglarlo cambia el benchmark: pide autorización.

* **El pase de Cloudflare de Card Kingdom dura menos de un día.** Ya hay una medición: el
  pase minteado el 2026-08-29 a las 22:46 dio 403 (`cf-mitigated=challenge`) en la corrida
  del 2026-08-30 a las 12:46, o sea que no llegó a las 14 h. No alcanza para saber si el
  vencimiento es de horas o si lo mató un cambio de IP, pero sí para descartar que aguante
  días. Por eso existe `scripts/renovar_pase.py`, que ahora estampa `emitido_en` en el
  archivo: con dos o tres renovaciones anotadas se va a poder decir si el pase vence por
  tiempo o si lo mata un cambio de IP, que es la pregunta que sigue abierta. Mientras tanto
  el respaldo funciona: la corrida sigue con el caché anterior y un WARNING que dice su
  antigüedad (Reglas de Negocio #1), así que un pase vencido cuesta frescura del benchmark,
  no la corrida.
  El ciclo completo está verificado de punta a punta el 2026-08-30: el asistente minteó el
  pase y el pipeline bajó el pricelist fresco (72,7 MB) por su camino normal.
  *Lo que sigue sin saberse* es si el pase muere por tiempo o por cambio de IP, y eso lo va
  a responder `emitido_en` con un par de renovaciones anotadas.
  **Desde entonces no se renovó**: las siete corridas entre el 2026-09-01 y el 2026-09-15
  recibieron 403 y midieron contra el pricelist del 2026-08-30. Por eso ahora la fecha del
  benchmark se guarda por corrida y la app web la muestra (Reglas #1).

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `ck_clearance.txt` | Pase de Cloudflare para bajar el pricelist de CK (fuera de git, por máquina) |
| `scripts/renovar_pase.py` | Asistente semiasistido que mintea `ck_clearance.txt` en el navegador; también lo lanza el botón de la app web |
