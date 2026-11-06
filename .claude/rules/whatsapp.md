---
paths:
  - "src/whatsapp.py"
  - "src/listas_venta.py"
  - "src/importar_whatsapp.py"
  - "src/correo_whatsapp.py"
  - "src/db/whatsapp.py"
  - "src/analytics/whatsapp.py"
  - "src/api/rutas/whatsapp.py"
  - "scripts/importar_whatsapp.py"
  - "web/src/**/*hatsapp*"
  - "tests/test_*whatsapp*.py"
---

# Ofertas de WhatsApp

## Ofertas de WhatsApp (`src/whatsapp.py` y compañía)

Las cartas más baratas suelen estar en grupos de WhatsApp de compra y venta, no en las tiendas.
Medido el 2026-10-25 sobre una semana de un grupo: 24 listas de venta con precio, 3.035 cartas, y
17 de las 93 cartas activas de la wishlist aparecían, 16 de ellas por debajo de la mejor tienda.
**Es una funcionalidad aparte del flujo normal** (decisión del usuario): no escribe en
`fact_precios`, no compite en el carrito ni en el optimizador, y tiene sus propias tablas.

* **Los chats se exportan a mano** ("Exportar chat", sin archivos, desde el teléfono). WhatsApp no
  tiene API para leer grupos con una cuenta personal y las librerías no oficiales arriesgan que
  baneen el número. Un tercer grupo bloquea la exportación (*privacidad avanzada del chat*) y queda
  fuera. Los archivos van a `chats_whatsapp/`, fuera de git.
* **Lo normal es dejar el chat en un borrador de Gmail** (`src/correo_whatsapp.py`, 2026-10-26).
  El menú de compartir del teléfono no ofrece guardar el archivo, y el flujo anterior tenía ocho
  pasos manuales (borrador de Gmail → abrirlo en el PC → descomprimir → arrastrarlo al bot). Se
  descartaron OneDrive (es la cuenta del trabajo del usuario) y Quick Share (no logró conectar con
  el PC en dos días). El bot lee los **borradores** por IMAP (biblioteca estándar) cada
  `SEGUNDOS_ENTRE_REVISIONES` (5 min), importa los que traen un chat y los manda a la papelera
  (Gmail los guarda 30 días), y responde por Telegram como si el archivo le hubiera llegado.
  Decisiones: **solo borradores** (es donde queda el chat; la bandeja de entrada es correo ajeno a
  esto); un borrador es un chat si su asunto o su adjunto dicen "WhatsApp" y el adjunto es
  `.txt`/`.zip`, y cualquier otro no se toca; las carpetas se buscan por su atributo RFC 6154
  (`\Drafts`, `\Trash`) porque Gmail las nombra en el idioma de la cuenta ("[Gmail]/Borradores");
  la credencial es una **contraseña de aplicación** de Google en `gmail.env`, fuera de git, que da
  acceso al correo completo y no sale de la máquina; si Gmail rechaza la entrada se avisa por
  Telegram **una vez por proceso**, no en cada revisión; un adjunto ilegible no va a la papelera
  (puede ser otra cosa con "WhatsApp" en el asunto) pero no se reintenta. `tests/conftest.py`
  apunta `ARCHIVO_CONFIG` a un archivo inexistente: la suite no puede salir a Gmail aunque la
  máquina tenga `gmail.env`.
* **También se importan mandándole el archivo al bot de Telegram** (`atender_chat`), que lo guarda en
  `chats_whatsapp/` con la fecha delante, lo importa y responde con las cartas de la wishlist en venta
  y su ahorro contra la mejor tienda. Tiene que llegar **como archivo** (📎 → Archivo): si al
  compartir desde WhatsApp Telegram ofrece *Importar chat*, copia los mensajes a un chat de Telegram
  y al bot no le llega nada (le pasó al usuario el 2026-10-25). `scripts/importar_whatsapp.py` hace
  lo mismo desde la consola sobre la carpeta.
* **Los grupos tienen mensajes temporales de 7 días**: lo que no se exporta en ese plazo se pierde.
  Por eso existe el recordatorio, como el del pase de Card Kingdom: `estado_exportaciones` marca un
  grupo desde `DIAS_AVISO_EXPORTAR` (4) días después de su última importación, y pasados los 7 dice
  que ya se están borrando mensajes. Lo muestran la alerta de cada corrida (aviso destacado en la
  imagen, línea en la leyenda), la respuesta del bot al importar otro grupo y la app web. La base es
  `dim_grupo_whatsapp.importado_utc`, que solo avanza si el archivo es al menos tan reciente como lo
  ya importado: reimportar uno viejo no hace creer que el grupo está al día. Un grupo que nunca se
  importó no se recuerda: no se sabe que existe.
* **Un grupo se reconoce por `clave_grupo`** (sin mayúsculas, tildes, puntuación ni espacios), no
  por cómo vino escrito: el nombre del archivo no admite ":" pero la línea "created group" sí, y
  por correo los espacios llegan como guiones bajos (`WhatsApp_Chat_with_…`). El 2026-10-26 eso
  duplicó el grupo de PiedraBruja, y el recordatorio habría pedido exportar para siempre la copia
  que quedó atrás.
* **Lo que se lee son enlaces a listas de ManaBox y Moxfield** (66 de 70 enlaces medidos; las
  imágenes —256 de 549 mensajes— no). ManaBox es la más usada y no tiene API: su página es Astro y
  trae la lista en los `props` de un `<astro-island>` (`[tipo, valor]`). Moxfield va por la misma
  API y el mismo `curl_cffi` que `src/mazos.py`; de ahí se toman mazo principal, comandante y
  compañeros, **no** el sideboard ni el maybeboard ("lo de sideboard está reservado").
* **El precio casi nunca es por carta: es un factor sobre Card Kingdom** ("Vendo CK750" = $750 por
  cada dólar de CK). Las dos fuentes traen el precio de CK de cada impresión y acabado, que es el que
  mira el vendedor, así que el precio estimado es factor × ese CK, sin pasar por el pricelist propio
  ni por la tasa. Un factor **es** un Dólar Efectivo medido contra el CK del vendedor.
* **Reglas del parser** (fijadas con mensajes reales en `tests/test_whatsapp.py`):
  - El rol (venta / cambio / busca) lo da la palabra clave más cercana **antes** del enlace; sin
    ninguna, la primera después. "Vendo o cambio" es venta. Solo se guardan las de venta.
  - El texto propio de un enlace es el que va desde el enlace anterior; si ahí no dice nada, el de
    después. Si el mensaje entero no lo dice, los mensajes vecinos **del mismo autor** dentro de
    `MINUTOS_ADYACENCIA` (15): es común mandar "Vendo a 800ck" y el enlace aparte.
  - Con tramos ("800 CK, y sobre US$50 a CK 750") se toma el factor **más alto**, el de la carta suelta.
  - **Mazos y lotes completos** (mazo, base, precon, lote, pack, o un monto en pesos sin factor) se
    separan: se venden enteros. Un lote con monto propio ("Precon Urza 70k") no hereda el factor de
    los otros enlaces del mensaje.
  - Una lista se identifica por su URL; los vendedores la republican casi a diario. La publicación
    más reciente manda (el factor puede cambiar), pero una republicación sin rol ni precio ("vengo
    ck750", con la errata) no borra lo que ya se sabía.
  - Las líneas del sistema se reconocen porque no tienen ": " tras el autor, **o** porque el "autor"
    trae comillas: `created group "Compra y Venta Magic: The Gathering"` tiene un ": " en el nombre.
  - La fecha se exporta en el formato del teléfono (`10/20/26, 09:06` medido): se detecta día o mes
    primero por los números, y se acepta el reloj de 12 h con su espacio angosto (U+202F).
* **Una lista no republicada en `DIAS_VIGENCIA` (7) deja de considerarse en venta.** Sus cartas se
  reemplazan enteras en cada descarga: una carta que el vendedor sacó de la lista casi siempre está
  vendida. Si la descarga falla, se conservan las de la vez anterior.
* **Se baja solo lo del chat importado**, y no lo bajado hace menos de `HORAS_DESCARGA_FRESCA` (6),
  con `PAUSA_ENTRE_LISTAS` (2 s) entre una y otra: importar dos grupos con vendedores en común no
  baja dos veces la misma lista.
* **El autor es un dato personal de un tercero** (teléfono o nombre de contacto). Se guarda para
  poder escribirle desde la app del PC (`contacto`, enlace `wa.me`) y no viaja a la foto del móvil.
* El cruce con la wishlist es el del filtro estricto (igualdad exacta, nombre completo o primera
  cara). Los tokens de la wishlist no calzan: las listas los nombran sin la marca " Token".
* **En la app web es la pestaña *WhatsApp*** (`/api/whatsapp`, `src/api/rutas/whatsapp.py`): tus
  cartas en venta (la oferta más barata de cada una, con las demás desplegables), cuánto se ahorra
  contra la mejor tienda del carrito (supuestos por defecto, contra el **costo real** con entrega,
  porque en WhatsApp se entrega en el metro), la impresión, **hace cuánto se publicó** y los botones
  para ver la lista y escribirle al vendedor; al lado, los **mazos y lotes completos** con su precio
  (monto del lote o factor × valor CK) y su valor en Card Kingdom. En el carrito, una carta que está
  en venta en un grupo lleva la marca "WhatsApp $X" (verde si sale más barata), sin cambiar el
  ranking. El recordatorio de exportar va en la portada y como un punto en la pestaña
  (`/api/estado` → `whatsapp`). `privado=true` saca autor, contacto y texto del mensaje: es lo que
  usa la foto del móvil.
* **Se pueden ver todas las cartas en venta, no solo las de la wishlist** (2026-10-26, selector
  *Mi wishlist / Todas*, `alcance=todas`): son miles (3.389 distintas medidas), así que van de las
  más caras a las más baratas, con búsqueda y de a 50. Solo las de la wishlist se comparan con las
  tiendas, porque son las únicas que el pipeline busca ahí: a una carta ajena no se le dice
  "ninguna tienda la tiene". `ofertas_en_venta` es la base y `ofertas_de_wishlist` su filtro. El
  móvil sigue mostrando solo las de la wishlist (la vista completa pesa ~3 MB).
* Límites conocidos: las copias no declaran **idioma ni estado**; los binders de Moxfield
  (`/binders/`, uno medido: "a $200 cada una") no se leen; ManaBox no dice qué es su
  `boardCategory`, así que se toman todas sus cartas.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/correo_whatsapp.py` | Toma los chats de WhatsApp de los borradores de Gmail por IMAP (lo corre el bot) |
| `gmail.env` | `usuario=` y `clave_app=` (contraseña de aplicación de Google) para leer los borradores (fuera de git, por máquina) |
| `src/whatsapp.py` | Lee un chat exportado de WhatsApp y reconoce las listas en venta (rol, factor CK, mazo completo) |
| `src/listas_venta.py` | Baja una lista de ManaBox o Moxfield con impresión, cantidad y precio de CK por carta |
| `src/importar_whatsapp.py` | Importación completa de un chat: leer, guardar, bajar las listas y resumir |
| `src/db/whatsapp.py` | Grupos, listas en venta y sus cartas (`dim_grupo_whatsapp`, `dim_lista_venta`, `fact_carta_lista_venta`) |
| `src/analytics/whatsapp.py` | Las listas contra la wishlist y la mejor tienda, mazos completos y el recordatorio de exportar |
| `scripts/importar_whatsapp.py` | Consola de la importación (`--estado`, `--sin-bajar`) |
| `chats_whatsapp/` | Los chats exportados (fuera de git: nombres y teléfonos de terceros) |
