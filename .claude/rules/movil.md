---
paths:
  - "src/movil.py"
  - "scripts/publicar_movil.py"
  - "web/movil/**"
  - "web/src/movil/**"
  - "tests/test_movil.py"
---

# Foto para el móvil

## Foto para el móvil (`src/movil.py` + `web/src/movil/`)

El teléfono (un Samsung S23) ve **la portada *Comprar* de solo lectura**, con el filtro por
mazo, sin depender de que el PC esté despierto. Se evaluó y se descartó (2026-10-19): la app
nativa, llevar la extracción al teléfono (pase de Cloudflare, `curl_cffi`, corridas de 30 min)
o a un servidor (el pase va atado a la IP, Reglas #1), exponer la API por Tailscale (con el
PC suspendido no hay nada que ver), y llevar al móvil *Buscar*, *Evolución* y *Ajustes*. La
búsqueda puntual desde el teléfono ya la cubre el bot.

* **Es una foto, no una conexión.** Al cerrar cada corrida (junto a las alertas, solo si
  `generar_reporte_final`) `publicar_foto` arma `datos.json` y lo sube con el front compilado
  (`web/dist-movil`) como assets estáticos de un **Worker de Cloudflare** (`palta`, en
  `palta.mtg-price-tracker.workers.dev`), protegido con **contraseña**. La app es una PWA
  instalable que solo lee ese archivo y dice siempre de cuándo es.
* **La foto se arma con las mismas funciones de las rutas** (`carrito`, `optimizador`,
  `ofertas_de_carta`, llamadas como funciones con un `CacheDatos` propio): es el mismo
  contrato JSON que consume el front, y la analítica sigue siendo la fuente única (Reglas #4).
* **Una vista precalculada por mazo**, más "Todo" y "Tokens". Filtrar la tabla en el teléfono
  sería gratis, pero los pedidos (envío gratis por subtotal) y el optimizador dependen del
  conjunto de cartas, y recalcularlos allá duplicaría la analítica. Por eso no hay selección
  de varios mazos ni filtro por tienda (filtrar por tienda cambia la oferta ganadora).
* **Supuestos por defecto** (canasta y tolerancia), como las alertas. Los ajustes del sistema
  —comisión, entrega, rechazos, mazos apagados— viajan dentro de la foto, así que el móvil los
  ve **con el retraso de una corrida**; para verlos antes, `scripts/publicar_movil.py`.
* **Las imágenes van resueltas** en la foto (`url_imagen`, la misma de `/api/imagen` con su
  caché en disco), porque allá no hay servidor. Solo la versión `normal`; la `small` la deriva
  el front cambiando el segmento de la URL (`usarResolverImagen` en `web/src/api/cliente.ts`).
* Medida el 2026-10-19 con la base real: 11 vistas, 89 cartas, **1,2 MB (95 KB comprimida)**,
  ~25 s de armado.
* **Las ofertas de WhatsApp van en la foto** (`whatsapp`, la misma `ofertas_whatsapp` de la API con
  `privado=True`), **sin datos de terceros**: ni autor, ni teléfono, ni texto del mensaje (decisión
  del usuario, 2026-10-25: desde el teléfono basta con saber que la carta está en venta). Hay una
  prueba que busca el teléfono en el JSON entero. El móvil marca la carta en el carrito, muestra la
  sección *En venta en WhatsApp* filtrada por el mazo de la vista (los mazos completos solo en
  *Todo*) y el recordatorio de exportar, **recalculado contra la hora del teléfono**: la foto puede
  tener un día y el plazo de los mensajes sigue corriendo. Las imágenes de esas cartas se resuelven
  por la impresión que se vende. El campo es opcional: una foto anterior no rompe la app, así que
  no hizo falta subir `VERSION_FOTO`.
* **La contraseña la pide el propio Worker** (`web/movil/worker.js`, HTTP Basic Auth: el cuadro
  nativo del navegador), no Cloudflare Access: Access pidió registrar una tarjeta aunque el plan
  sea gratis, y el usuario prefirió no hacerlo (2026-10-19). Decisiones:
  - El script corre **antes** que los archivos (`assets.run_worker_first`); sin eso los archivos
    se sirven directo y la contraseña no protege nada.
  - Es el secret `CLAVE` del Worker. Va en `cloudflare.env` (`clave=`) y se sube en cada
    publicación con `--secrets-file`, desde una carpeta temporal que se borra al terminar. Sin
    `clave=` local no se toca el secret (sirve si se cargó en el panel). **Sin secret el Worker
    responde 503 a todo**: mejor cerrado que abierto por olvido.
  - Compara resúmenes SHA-256 byte a byte, en tiempo constante. El usuario del cuadro da igual.
  - Es más débil que Access (una contraseña fija, sin límite de intentos): tiene que ser larga.
* **Service worker con red primero** (`web/movil/publico/sw.js`): sin señal muestra la última
  foto guardada y la app lo avisa (`X-Foto-Guardada`). **Con conexión no toca las
  navegaciones**: es el navegador el que muestra el cuadro de la contraseña ante un 401, y una
  respuesta que pasa por el service worker podría llegar como página de error sin cuadro. La
  página para abrir sin señal se guarda al instalarlo y con cada foto nueva. Un `datos.json`
  con 401 es que el navegador olvidó la contraseña, y la app pide recargar. El manifest va con
  `crossorigin="use-credentials"`: sin credenciales da 401 y Chrome no ofrece instalar la app.
* **Workers, no Pages, y sin `wrangler.jsonc`.** Se diseñó para Cloudflare Pages, pero el
  2026-10-19 Pages ya era parte de Workers: `wrangler pages project create` no solo creó el
  proyecto, sino que generó un `wrangler.jsonc`, registró el subdominio `workers.dev` de la
  cuenta y **publicó la carpeta `publicacion_movil` sin protección y sin preguntar**. Por eso
  `subir` genera la configuración (`configuracion_wrangler`) en una carpeta temporal y la pasa
  con `--config`: un archivo de configuración en el repo wrangler lo encuentra subiendo
  carpetas y lo usaría en cualquier comando. No volver a usar los comandos `wrangler pages`.
* **Las *Preview URLs* van apagadas** (`preview_urls: false`): cada versión tendría una
  dirección propia, y no hay motivo para tenerlas.
* **Se publica antes que la alerta de Telegram**, y su URL es la del botón *Abrir el
  carrito* de la alerta. Para una alerta mandada a mano (`enviar_alertas.py`) el botón sale
  de `url=` en `cloudflare.env`, si está.
* Se despliega con la sesión de `npm --prefix web exec -- wrangler login` o, si
  `cloudflare.env` lo trae, con un `api_token`. Sin
  `cloudflare.env` no publica nada (INFO); un fallo es ERROR y **no** marca la corrida como
  fallida. Si cambia el front del móvil hay que recompilarlo (`npm run build:movil` o
  `publicar_movil.py --compilar`): la corrida sube lo que haya en `web/dist-movil`.
* Tailwind compila la app del móvil con otra raíz (`movil/`), así que `index.css` declara
  `@source "."`: sin eso el móvil salía sin la mayoría de las clases.
* **Comparte el diseño de la app** (paleta, Spectral e IBM Plex Sans; *Diseño* en `app-web.md`):
  `web/src/movil/main.tsx` carga las mismas fuentes, y el `theme-color` de `movil/index.html` y
  el manifiesto copian `--fondo`.
* `VERSION_FOTO` (Python) y su copia en `web/src/movil/foto.ts` tienen que coincidir; si el
  formato cambia, se suben las dos y la app pide recargar en vez de dibujar algo roto.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/movil.py` | La foto para el móvil: arma `datos.json` con las rutas de la API y la publica en un Worker de Cloudflare |
| `scripts/publicar_movil.py` | Consola de la foto: publicarla a mano, compilando antes (`--compilar`) o sin subir (`--local`) |
| `web/movil/` + `web/src/movil/` | La app del móvil (PWA de solo lectura): `index.html`, manifest, service worker e íconos; el código en `src/movil/` |
| `cloudflare.env` | `worker=` donde se publica la foto, `clave=` (la contraseña del sitio) y, opcional, `api_token=` / `account_id=` y `url=` (para el botón del carrito de una alerta mandada a mano) (fuera de git, por máquina) |
