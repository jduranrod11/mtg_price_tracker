---
paths:
  - "src/api/acceso.py"
  - "src/api/rutas/sesion.py"
  - "scripts/configurar_cuentas.py"
  - "tests/test_cuentas.py"
  - "web/src/lib/sesion*"
  - "web/src/componentes/Entrar.tsx"
  - "web/src/componentes/Solicitudes.tsx"
  - "src/db/solicitudes.py"
  - "tests/test_solicitudes.py"
  - "src/api/rutas/mazos.py"
  - "src/db/propuestas.py"
  - "src/api/vista_previa.py"
  - "web/src/componentes/PropuestasMazo.tsx"
---

# Cuentas: amigos que usan la app en línea

## Pedido y decisiones (2026-12-06)

El usuario pidió «disponibilizar la app en línea para que mis amigos la puedan utilizar». Decidió:

* **Camino inmediato**: la app sigue en su PC y se publica con **Tailscale Funnel** (gratis, HTTPS
  `*.ts.net`). El PC tiene que estar encendido.
* **Login con Google vía Firebase Authentication** (gratis, sin facturación). El mismo login se
  reusa en la migración a Google Cloud (Fase 3 de *Etapa 2* en `compras.md`).
* **Cada amigo ve solo lo suyo**: su colección, sus mazos, sus compras y el carrito de las cartas
  que le faltan. Excepción: los **mazos públicos** que su dueño comparte (*Mazos públicos*, abajo). Los precios, la búsqueda de una carta (una a la vez para amigos) y las imágenes
  son comunes.
* Son pocos amigos, conocidos: por eso la sesión dura 30 días y no hay registro abierto (desde el
  2026-12-07 cualquiera puede *pedir* entrar, pero solo entra con aprobación: *Registro con aprobación*).

## Cómo funciona

* **Entrada**: el front obtiene un ID token de Firebase y lo manda a `POST /api/sesion`.
  `verify_firebase_token` (`google-auth`) exige audiencia = el proyecto, `email_verified` y
  `sign_in_provider == google.com`. Los certificados de Google se cachean 1 h; si no se pueden
  bajar (`TransportError`) responde **503**, no 401.
* **Persona**: el correo se busca en `dim_persona.correo`. Solo entra quien está registrado; el resto
  queda como solicitud pendiente.
* **Cookie** `mtg_sesion`: correo + vencimiento (30 días) firmados con HMAC-SHA256 y el secreto
  de `auth.env`. `HttpOnly`, `SameSite=Lax`, `Secure` salvo pedido local. La firma se compara en
  bytes (`hmac.compare_digest`).
* **`MiddlewareSesion`** (`src/api/acceso.py`) exige sesión en todo `/api` salvo `/api/auth/config`
  y `/api/sesion`. Busca la persona en cada pedido (en threadpool: toca la base), así quitar a
  alguien surte efecto de inmediato.
* **Administrador**: el correo en `administradores` de `auth.env` (Pepe). `RUTAS_DE_ADMINISTRADOR`
  rechaza a los amigos: corridas, pase, reporte, sondeos, whatsapp, salud, evolucion, ajustes
  (salvo cargar e importar un mazo propio, `RUTAS_DE_AMIGO_EN_AJUSTES`),
  `POST /api/personas`, `catalogo.csv`, el historial y las comparaciones de búsquedas.
* **`usuario_de` falla cerrado** con login configurado. Con `request=None` (la foto del móvil,
  `src/movil.py`, llama las rutas como funciones) el usuario es el administrador local.
* **Acotado por persona en cada ruta**: `persona_de`, `exigir_propia`, `_mazo_propio` (escribir un
  mazo), `_mazo_visible` (abrirlo y su análisis: el propio, o uno público); el carrito
  sale por `Necesitan`; `cartas_activas` es de la persona; las filas no traen mazos ni nombres
  ajenos; las ofertas de una carta no traen mazos ajenos; el optimizador lleva la persona en la
  clave de su caché; los comandantes de otros mazos solo se ven si son del mismo dueño; y
  `/api/estado` responde por **lista blanca** a un amigo.
* **Sin `auth.env` la app no pide login y solo atiende pedidos locales**: Host `127.0.0.1` o
  `localhost` y **sin** `X-Forwarded-For`, `X-Forwarded-Host` ni `Tailscale-Funnel-Request`
  (`es_pedido_local`). Si falta `auth.env` y algo llega por Funnel, se rechaza en vez de entrar
  como administrador. El `Host` solo no basta (puede mentir); el guardia fuerte son los
  encabezados del proxy. `auth.env` incompleto **no arranca** el servidor.
* **Con login, `/docs` y `/openapi.json` quedan apagados.**
* **Front** (`web/src/lib/sesion.tsx`, `Entrar.tsx`): pantalla de entrada con Firebase por
  **import dinámico** (la app local no lo baja; ~158 KB aparte); rutas y navegación de
  administrador ocultas a un amigo; «Salir» borra la cookie, hace `signOut` de Firebase y recarga;
  entrar también recarga la página, para que no queden datos de otra sesión en el caché de
  react-query. *Mazos* trae «Importar un mazo» (el panel de Ajustes reusado, con el dueño fijo
  para amigos) y mensajes para quien aún no tiene mazos.
* **Importar o «Volver a importar» como amigo** (`recortar_importacion`, en las dos rutas): el
  resultado no trae nada de la wishlist común (`ya_estaban`, `compartidas`, `apagadas` vacías) y
  `agregadas` son las cartas nuevas **en su mazo** (`nuevas_en_mazo`). Lo destapó Adriano el
  2026-12-06: al actualizar su mazo le aparecían cartas "ya cargadas" de la wishlist de todos.

* **Lo del propio mazo, en *Mazos*** (2026-12-07, pedido del usuario: «solo se pueden borrar mazos
  desde ajustes pero se hace necesario que un usuario normal también pueda hacerlo desde mazos»).
  Revisado qué más quedaba escondido en *Ajustes* para un amigo, se sumaron dos cosas más; las tres
  son rutas de `mazos.py` con `_mazo_propio` (solo sus mazos), con los mismos helpers de *Ajustes*:
  - **Borrar el mazo** (`DELETE /api/mazos/{id}`, `borrar_mazo`), con confirmación. La respuesta no
    trae las cartas que dejan de seguirse para todos. Un mazo armado deja sus copias en la colección.
    Lo que solo pedía ese mazo queda apagado con `apagada_por_mazo`, y volver a importarlo lo
    reactiva solo (decisión del usuario, `catalogo.md`): borrar y reimportar no deja un mazo sin
    buscar.
  - **Pausar o reanudar su búsqueda** (`PATCH /api/mazos/{id}` con `activo`, `cambiar_mazo_activo`):
    sus cartas salen de Comprar sin borrar nada; la vista lo avisa («en pausa»).
  - **«Ya la tengo» carta por carta** (`PUT /api/mazos/{id}/coleccion`, `marcar_en_coleccion` a
    nombre del dueño del mazo): solo cartas del mazo y no básicas. «deshacer» aparece solo si la
    tiene **solo** por una marca a mano (`marcada`, `marcas_de`: sin una copia que cuente); la que
    tiene por una copia se quita desde la colección. Antes un amigo solo podía armar el mazo entero, importar ManaBox o cargar cada
    carta como suelta (lo hizo evidente borrar las 35 marcas viejas de Adriano).
  Lo demás de *Ajustes* sigue siendo del administrador porque afecta a todos: el interruptor de las
  cartas sueltas y los tokens (las de mazo no tienen, 2026-12-07), cambiar el dueño de un mazo,
  qué tiendas se recorren, sus costos, vendedores y tasa.
* **Lo que antes decidía el administrador por todos ahora es de cada uno** (2026-12-07, pedido
  del usuario: «mis decisiones en ajustes no debieran afectar la experiencia de los usuarios»):
  el interruptor de la wishlist ya no decide por los mazos (`catalogo.md`); cada persona elige
  cómo recibe de cada tienda (`costos-compra.md`); y «No es esta» y los veredictos de *Buscar
  carta* son de quien los da (`persona` en `dim_oferta_excluida` y `dim_oferta_impresion`; los
  8 rechazos y 2 veredictos que había quedaron del administrador). Un amigo rechaza y deshace
  desde el panel de la carta (`POST /api/rechazos`, `/api/rechazos/deshacer`); *Ajustes →
  Rechazos* lista solo los del administrador. Consecuencia aceptada: un amigo ve las ofertas
  erróneas que el administrador ya había rechazado (el Demonic Tutor Emeritus de cardnexus, la
  Art Series de Galadriel's Dismissal) hasta que las rechace él. Qué tiendas se recorren sigue
  siendo del administrador (lacripta, en mantención).
  **Con la configuración de quién se mide y a nombre de quién se guarda** lo dice un solo helper,
  `persona_configura` (`acceso.py`): un amigo o «ver como», la suya; cualquier administrador, la
  del administrador (`DUENO_POR_DEFECTO`). Con dos helpers, un segundo administrador guardaba a su
  nombre y medía con el de Pepe (`revisor-reglas`). El costo de un mazo y «La compré» se miden con
  la de su **dueño** o de **quien compra**, aunque mire el administrador; el panel de ofertas, con
  la de quien mira.

* **«Ver como»** (2026-12-07, pedido del usuario: «ver exactamente lo que ve Mari, Adriano, o bien
  Pepe pero no como admin»). Se eligió esto y no un segundo Gmail para Pepe o un interruptor
  admin/usuario: un solo mecanismo cubre las dos cosas. En el menú de la persona, *Ver la app
  como la ve…* deja una cookie `mtg_ver_como` con el nombre (codificado: puede llevar tildes) y
  el middleware atiende el pedido como esa persona **sin permisos de administrador**
  (`aplicar_ver_como`, `Usuario.viendo_como`): los mismos 403, el mismo acotado por persona y la
  misma barra. **Solo se respeta si la sesión de verdad es del administrador**, que ya puede
  todo: por eso no va firmada, y a un amigo que la ponga a mano no le cambia nada. Lo que se
  hace en esa vista queda a nombre de esa persona (lo dice un aviso fijo bajo la barra, con
  «Volver a administrador»). Es cookie de sesión del navegador (sin `max_age`; ojo: si Chrome
  restaura la sesión, sobrevive), y «Salir» y **entrar** la borran. Funciona igual sin `auth.env`
  (el administrador local). `POST /api/sesion/ver-como` exige administrador (o ya estar viendo
  como alguien); `DELETE` la quita. Lo que encontró `revisor-reglas`:
  - **Vale para todas las pestañas a la vez**: una pestaña vieja seguía en la vista anterior y
    escribía a nombre de otra persona. Cambiar de vista (o entrar, o salir) recarga la pestaña y
    avisa a las demás por `BroadcastChannel`; además, cada pestaña vuelve a pedir `/api/sesion`
    al recuperar el foco y se recarga si cambió quién es.
  - `es_persona` se pregunta en cada pedido mientras se ve como alguien: va con un `EXISTS` por
    tabla, no con `listar_personas`.
  - Las cookies no distinguen puerto: una vista activada en el servidor de un worktree
    (`127.0.0.1:<otro puerto>`) rige también en producción en `127.0.0.1:8000`. El aviso la delata.

## Mazos públicos (Fase 4 del feedback, 2026-12-08)

Pedido de los amigos («opción de mazo público/privado»). Decisiones del usuario: **el enlace solo
sirve a quien entró a la app** (nunca sin cuenta: el middleware da 401; la única excepción es la
vista previa, abajo). ~~El costo de completarlo lo ve todo el mundo~~: **cambiado el 2026-12-08**
(abajo, *Compartir con un amigo*).
* `dim_mazo.publico` (privado por defecto). Lo cambia solo su dueño (`PUT /api/mazos/{id}/publico`,
  con `_mazo_propio`); «Compartir» en la página del mazo lo hace público y copia el enlace.
* **Un mazo público ajeno se abre en solo lectura** (`propio: false`) y **se mide con quien mira**
  (`_espectador`): lo que le falta con su colección y sus marcas, y evita mostrar la colección del
  dueño. ~~El costo con su entrega y sus rechazos («¿cuánto me cuesta armarlo?»)~~: desde el
  2026-12-08 quien mira no ve pesos (abajo, *Compartir con un amigo*). Cambia lo de
  arriba («el costo de un mazo se mide con la de su dueño») solo para el que mira un mazo ajeno; el
  dueño y el administrador lo ven como siempre. El administrador también en «Públicos» (mide con el
  dueño, y la tarjeta dice «faltan», no «te faltan»).
* **No se le muestra nada del dueño**: ni `fuente_url` ni la URL de Moxfield del análisis (el enlace
  puede ser privado), ni `armado`/`activo`, ni sus otros mazos en `otros_mazos`/`otra_impresion_en`.
  **Commander Salt solo desde el caché** (`mazo_en_cache`) y sin su `enlace`: consultarlo importa el
  mazo en su sitio desde la URL del dueño, y eso no lo decide otro (`revisor-reglas`).
* «Públicos» (`GET /api/mazos/publicos`) trae los de los demás (sin lista no), con un buscador por
  comandante, mazo o persona en el front.

### Compartir con un amigo (2026-12-08)

El usuario, mirando el mazo de Adriano como usuario: «si un usuario comparte un mazo no es para que
el resto vea cuánto le falta para completarlo en pesos (quizás sí en cartas), ni dónde completarlo»,
y pidió funciones de impacto. Eligió las cuatro propuestas:
* **Sin pesos para quien mira**: el detalle manda `costo: null` y las filas sin precio ni tienda
  (el servidor ni lo calcula). Ve cuántas cartas le faltan con su colección; no ve «Para completarlo»,
  la columna «Para completar» ni «Dónde comprarlo». El dueño lo ve igual que antes.
* **Copiar a mis mazos** (`POST /api/mazos/{id}/copiar`, `copiar_mazo` en `src/mazos.py`): una copia
  privada a nombre de quien mira, «Nombre (de Dueño)», con las secciones e impresiones del original
  y **sin su fuente** (la URL del dueño no se pasa). Entra por `importar_a_wishlist` como un mazo
  pegado; si otra copia tomó el nombre entre medio (dos clics), falla en vez de sincronizarla y
  cambiarle el dueño.
* **Propuestas** (`dim_propuesta_mazo`, `src/db/propuestas.py`): quien mira **ofrece** una carta
  que al dueño le falta y él tiene («yo la tengo»; solo si el dueño marcó **«Que me ofrezcan lo que
  me falta»** al compartir, `dim_mazo.pide_ofertas`, porque revela qué le falta) o **sugiere un
  cambio** (saca, pon, o las dos, con nota de hasta 280). **Solo toca el mazo principal**: `saca`
  sale de ahí (nunca un comandante, ni del maybeboard o el sideboard, que no se juegan), y una `pon`
  que estaba en el maybeboard o el sideboard **se mueve** al principal. La carta que entra pasa por
  el catálogo, la legalidad en Commander, la identidad del comandante y no estar ya en el principal
  (salvo básicas), **otra vez al aceptar** (el comandante pudo cambiar). El dueño **acepta** (un
  cambio se aplica: `aplicar_cambio`) o **descarta**; su tarjeta dice cuántas esperan. Aceptar
  **toma** la propuesta con un UPDATE condicional antes de aplicarla (`tomar`): con dos clics, la
  segunda ya no está pendiente y el cambio no se aplica dos veces. La carta que entra se busca para
  el dueño con `buscar_para_mazo` (`src/db/wishlist.py`, el mismo de cambiar el comandante): se
  reactiva solo si la apagó un mazo borrado, nunca contra el interruptor manual. Quien mira ve solo
  las suyas. Topes: 10 pendientes por persona en un mazo y 30 por mazo; sin duplicados. Un cambio
  aceptado en un mazo de Moxfield se pierde al volver a importar: el panel se lo advierte al dueño.
* **Vista previa del enlace** (`src/api/vista_previa.py`): WhatsApp y Telegram piden `/mazos/{id}`
  sin sesión. De un mazo **público** el index sale con etiquetas Open Graph: **solo el nombre del
  mazo y la imagen del comandante** (`art_crop` del CDN de Scryfall, que no pide login; la
  descripción es un texto fijo, sin los nombres de los comandantes), escapados. Uno privado o
  inexistente recibe el index de siempre: no delata que existe. La API sigue cerrada (401).
  **Consecuencia aceptada al elegirla** (la opción decía «mostrar esas dos cosas sin login»): sin
  cuenta se puede recorrer `/mazos/1…N` y leer el nombre y la imagen de cada mazo público. Se cierra
  con el modo «solo con el enlace». El número va hasta 9 cifras: uno gigante desbordaba SQLite (500).
* **El número en la dirección** (`/mazos/31`): cambiarlo solo abre otro mazo **público**, que ya
  está en «Públicos»; uno privado responde 403. Decisión del usuario: el código al azar llega con un
  modo **«solo con el enlace»** (fuera de «Públicos»), en la deuda.

## Registro con aprobación (2026-12-07)

Pedido del usuario mientras compartía la app: que los amigos entren sin que él les pida el correo
antes, pero que nadie entre sin su aprobación (descartado: cualquier Gmail entra directo, porque la
dirección es pública y cada mazo importado alarga la corrida diaria del PC).

* **Quien entra con un Gmail sin cuenta queda pendiente** (`dim_solicitud_acceso`, migración
  `c4e7a1b9d352`, `src/db/solicitudes.py`). `POST /api/sesion` responde 403 sin cookie con «pidió
  acceso». Pendiente no es entrar: no hay sesión hasta que se aprueba y vuelve a entrar con Google.
* **Aviso por Telegram** al administrador la primera vez (y si se le había quitado el acceso), por
  el chat de las alertas (`avisar_solicitud_por_telegram`, en un hilo; el nombre va escapado). Solo
  la app de producción avisa: `crear_app` lo enchufa cuando usa el motor por defecto, así que la
  suite (que pasa su motor) no puede mandar un Telegram real aunque corra donde está `telegram.env`.
* **Se aprueba o rechaza desde el menú del administrador** (`Solicitudes.tsx`; un número en el
  botón, consultado cada 60 s; `/api/solicitudes`, solo administrador). Aprobar pide el nombre que
  tendrá (sugiere el primero de su cuenta de Google, `nombre_del_token`, leído de un token ya
  verificado): si es el de un dueño sin correo (como Adriano antes de las cuentas), la cuenta pasa a
  ser la suya y ve lo que tenía; si es el de otra cuenta, 422 (no se le roba el acceso a nadie).
* **Si el nombre ya existe, el menú lo dice antes del clic**: «ya existe: esta cuenta verá y editará
  lo suyo», o «ya tiene su cuenta» (y no deja aprobar). El nombre sugerido lo controla quien pide.
* **Una rechazada no entra ni vuelve a avisar**, y queda en la lista por si fue un error (el menú
  muestra las 5 más recientes). Una pendiente cuyo correo se registró a mano se cierra sola.
* Aprobar es un solo commit (persona + solicitud); dos primeros intentos simultáneos del mismo
  correo no dan 500; el nombre de Google se guarda sin caracteres de control; las fechas van en UTC.
* **Tope de 20 pendientes** (`MAXIMO_PENDIENTES`, 429): la dirección es pública.
* Registrar a mano sigue sirviendo (`configurar_cuentas.py`, o «Agregar persona» con correo en el
  menú: así entró Matías el 2026-12-07).

## Operación

`scripts/configurar_cuentas.py`:

* `--proyecto ID --api-key CLAVE --admin CORREO`: escribe `auth.env` con un secreto al azar y le
  pone el correo a Pepe.
* `--persona NOMBRE=CORREO`: da acceso a un amigo. `--quitar NOMBRE`: se lo quita.
* `--rotar-secreto`: invalida todas las sesiones. `--estado`: muestra qué hay configurado.

El administrador también agrega personas con correo desde el menú «quién soy». Pasos del usuario:

1. Proyecto de Firebase con el proveedor Google activado y una app web (`apiKey` y `projectId`
   son públicos).
2. El dominio `ts.net` en *Dominios autorizados* de Firebase Authentication.
3. Tailscale instalado y `tailscale funnel --bg 8000`. **Funnel persiste solo**: queda guardado en
   Tailscale y vuelve al reiniciar el PC (comprobado el 2026-12-08 con `tailscale funnel status`).
4. **Reiniciar el servidor** tras cambiar `auth.env`: se lee al arrancar.

**Arranque automático del servidor (2026-12-08)**: `uv run scripts/servidor.py --instalar` registra
la tarea `MTG Price Tracker - Servidor`, con el mismo guardián que el bot (`src/programacion.py`:
cada 5 minutos con `IgnoreNew`, `pythonw` sin ventana, sin despertar el equipo; la salida en
`servidor.log`, con tope de 5 MB). Si el puerto ya responde (un servidor abierto a mano), el
servicio se retira en silencio y lo toma en el disparo siguiente. `--reiniciar` toma el código y el
front nuevos después de integrar, y **se niega con una corrida viva**: detener la tarea corta lo que
el servidor lanzó (Reglas #8). `--estado` y `--quitar` como los del bot.

## Hallazgos de `revisor-reglas` (ya corregidos, cada uno con su prueba en `tests/test_cuentas.py`)

* **B1** un amigo se apropiaba de un mazo ajeno importando con su nombre o URL: ahora
  `mazo_ajeno` responde 409 sin decir de quién es.
* **B2** el caché del optimizador no separaba por persona.
* **C1** sin `auth.env` la app quedaba abierta a internet como administrador (ver el guardia de
  pedidos locales).
* **C2** las ofertas de una carta traían mazos ajenos. **C3** las búsquedas se encolaban sin
  límite. **C4** el historial de búsquedas mostraba el de todos. **C5** `/docs` era público.
* **C6** no había cómo quitar acceso ni rotar el secreto (`configurar_cuentas.py`).
* **C7** la portada de un amigo llamaba rutas de administrador.
* Tope de largo a los textos pegados (mazos).

## Medido (2026-12-06)

1650 pytest (19 de cuentas) y 98 de Vitest; con el registro con aprobación (2026-12-07), 13 pruebas en
`tests/test_solicitudes.py`; con «Ver como» (2026-12-07), 1670 y 101; con lo
del propio mazo en *Mazos* (2026-12-07), 1698 (36 de cuentas) y 105. Probado en el navegador con un `auth.env` de prueba
sobre una copia de la base: 401 sin sesión, pantalla de entrada en oscuro y a 390 px, vista de
una amiga con 4 secciones, y `/ajustes` la devuelve a la portada.

## Deuda conocida

* **Modo «solo con el enlace»** (pedido el 2026-12-08): un mazo que no sale en «Públicos» y se abre
  con un código al azar en la dirección, no con su número.
* **Sugerencias de cartas para un mazo público** (Fase 4.3): el constructor ya sabe sugerir; falta
  ofrecerlo a quien mira.
* **Una propuesta no avisa**: el dueño la ve al abrir *Mazos*; no llega por Telegram.
* **Copiar no tiene tope**: cada copia hace buscar ~100 cartas más en la corrida diaria (y salen
  como «compartidas» en el *Comprar* del dueño). Es la deuda de abajo, «los mazos de amigos crecen
  la wishlist común», con otra puerta de entrada.
* **Aceptar un cambio no es del todo atómico**: `agregar_a_wishlist` hace commit a mitad de
  `aplicar_cambio` (como en `cambiar_comandantes`). Lo ya validado no falla después, y `tomar` evita
  aplicarlo dos veces.
* **Depende del PC encendido**: el servidor y Funnel ya arrancan solos (arriba, *Operación*), pero
  con el PC apagado o dormido nadie entra. Lo resuelve la nube (`compras.md`, Fase 1).
* **Falta verificar con un pedido real por Funnel** que trae `X-Forwarded-For` y el Host `ts.net`
  (el guardia sin login depende de eso) y que la cookie llega con `Secure`.
* **`fact_busqueda` no tiene persona**: por eso el historial de búsquedas es solo del
  administrador.
* **Los mazos importados por amigos crecen la wishlist común** y la corrida diaria: no hay tope
  por persona más allá del largo del texto.
* ~~Una búsqueda en curso bloquea a todos los amigos~~ (resuelto el 2026-12-06): hacen fila en
  orden de llegada, una búsqueda igual se suma a la que va en curso y lo consultado hace menos de
  6 h no vuelve a las tiendas. Cada amigo, una búsqueda a la vez (429); `actualizar` es del
  administrador. Ver *Memoria y fila* en `busqueda.md`.

## Archivos de este tema

| Archivo | Rol |
|---|---|
| `src/api/acceso.py` | Cookie firmada, `MiddlewareSesion`, `RUTAS_DE_ADMINISTRADOR`, `es_pedido_local`, `usuario_de` |
| `src/api/rutas/sesion.py` | `/api/auth/config`, `POST /api/sesion`, salir, `/api/sesion/ver-como`; `verify_firebase_token` |
| `scripts/configurar_cuentas.py` | Escribe `auth.env`, da y quita acceso, rota el secreto |
| `src/db/solicitudes.py`, `web/src/componentes/Solicitudes.tsx`, `tests/test_solicitudes.py` | Registro con aprobación: solicitudes de acceso |
| `tests/test_cuentas.py` | Las pruebas de cuentas, una por hallazgo, y las de «Ver como» y de compartir |
| `src/db/propuestas.py`, `src/api/vista_previa.py`, `web/src/componentes/PropuestasMazo.tsx` | Compartir con un amigo: propuestas y vista previa del enlace |
| `web/src/lib/sesion.tsx` | Contexto de sesión del front (entrar, salir, administrador, `verComo`) |
| `web/src/componentes/Entrar.tsx` | Pantalla de entrada con Google (Firebase dinámico) |
| `src/api/rutas/{mercado,mazos,coleccion,compras,ajustes,operacion,busqueda,entregas}.py`, `src/db/{personas,mazos}.py`, `src/api/app.py`, `src/movil.py` | Acotan por persona (sus reglas de tema están en su propio archivo de reglas) |
| `web/src/{App,componentes/Layout,componentes/SelectorPersona,paginas/Comprar,paginas/Mazos,paginas/Buscar}.tsx` | Ocultan lo de administrador y usan la sesión |
