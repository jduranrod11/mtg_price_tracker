---
paths:
  - "src/bot_telegram.py"
  - "scripts/bot_telegram.py"
  - "tests/test_bot_telegram.py"
---

# Bot de Telegram

### Bot de Telegram: buscar una carta desde el teléfono

`src/bot_telegram.py` escucha al mismo bot de las alertas: se le escribe el nombre de una
carta ("Sol Ring", o el alterno "Dwight Schrute, Hay King") y responde con la mejor compra,
las ofertas por costo real, las de impresión dudosa y la referencia de Card Kingdom. Es
la búsqueda puntual tal cual (Scryfall, extractores, Dólar Efectivo), así que **no escribe
precios** y convive con una corrida en curso; solo deja la búsqueda en el historial
(`fact_busqueda`, `origen = telegram`), para compararla después desde la app web. **Al
cambiar este código hay que reinstalar el bot** (`--instalar`): la tarea sigue corriendo el
proceso viejo. Decisiones que conviene no deshacer:
* **Long polling (`getUpdates`), no webhook.** El webhook pide una URL pública con HTTPS
  apuntando a este equipo; el long polling solo sale hacia Telegram, como las alertas.
* **Responde solo mientras el equipo está despierto.** Suspendido, el proceso está
  congelado; Telegram retiene los mensajes (hasta 24 h) y el bot los responde al
  despertar, avisando hace cuánto se pidió. No se despierta el equipo para escuchar.
* **Solo atiende al `chat_id` de `telegram.env`.** Cualquiera puede encontrar un bot, y
  cada búsqueda sale a once tiendas: un desconocido no puede usar este equipo contra
  ellas. Los mensajes ajenos se ignoran sin respuesta y quedan como WARNING.
* **Una búsqueda a la vez.** Dos en paralelo duplican la carga sobre las mismas tiendas
  (Arquitectura #5); lo que llega mientras tanto espera en la cola de Telegram.
* **El mensaje se confirma después de responderlo** (el `offset` va en el pedido
  siguiente): si el proceso muere a mitad de una búsqueda, al volver la repite.
* Una búsqueda que revienta se contesta con el tipo del error y el bot sigue; un 401
  (token inválido) sí lo detiene, porque reintentar no lo arregla. Un 409 es otra
  instancia escuchando con el mismo token (la tarea y una consola a la vez).
* **Lo mantiene vivo una tarea del Programador** (`MTG Price Tracker - Bot`,
  `script_registrar_bot` en `src/programacion.py`), separada de la corrida diaria:
  - Disparo **cada 5 minutos** con `-MultipleInstances IgnoreNew` como guardián: si el
    bot corre, el disparo no hace nada; si murió, vuelve. Un disparo `-AtLogOn` no
    relanzaría tras una caída y además exige administrador.
  - **Sin `-WakeToRun`** (sería tener el equipo siempre despierto), sin tope de duración
    y con `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`: por defecto el
    Programador no lanza tareas con batería y mata las que corren al desenchufar.
  - Corre con **`pythonw.exe`**, sin consola, y la salida va a `bot_telegram.log` (se
    acumula entre reinicios, con tope de 5 MB). La redirección se hace **antes** de
    importar `src`, porque el logger toma `sys.stdout` al crearse y con `pythonw` es None.
  - Reinstalar (`--instalar`) detiene la instancia vieja y lanza la nueva: después de
    cambiar el código hay que hacerlo, o sigue corriendo el código anterior.
* **También importa chats de WhatsApp**: un mensaje con documento `.txt`/`.zip` va a
  `atender_chat` en vez de a la búsqueda (ver *Ofertas de WhatsApp*). Baja el archivo con
  `getFile`, rechaza lo que no es `.txt`/`.zip` o pesa más de `MAXIMO_BYTES_CHAT` (10 MB) sin
  bajarlo, y una `ExportacionInvalida` se contesta explicada.
* `escuchar()` baja a WARNING los loggers de los extractores (el avance por carta es ruido
  acá), y eso vale para todo el proceso: las pruebas lo neutralizan para no romper las que
  leen el avance del log.
* **Responde con una imagen** (2026-10-22, `dibujar_busqueda`): la carta de Scryfall (la
  impresión pedida, o la de la mejor compra), la mejor compra en grande con su semáforo y la
  referencia de Card Kingdom, y las ofertas en tabla. Igual que la alerta: leyenda corta
  (`leyenda_busqueda`), botones para ir a comprar (`botones_busqueda`, la mejor primero) y, si
  la imagen falla, el texto de siempre (`formatear_resultado`). La imagen de la carta se baja
  con `portada`, que las pruebas reemplazan para no salir a Scryfall.
* **Usa la misma memoria de búsquedas que la app** (2026-12-06, `extraer_con_cache`, ver
  *Memoria y fila* en `busqueda.md`): si la carta se buscó hace menos de 6 h, no se le vuelve a
  preguntar a cada tienda, y la respuesta lo dice (`nota_memoria`: "Precios de hace 1,6 h").
  **No comparte la fila de la app**: es otro proceso, así que una búsqueda del bot puede salir
  a las tiendas a la vez que una de la app (ya pasaba antes). Tras cambiar su código hay que
  reinstalarlo (`--instalar`) para que el proceso tome lo nuevo.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/bot_telegram.py` | Bot de Telegram: recibe el nombre de una carta y responde con la búsqueda puntual |
| `scripts/bot_telegram.py` | Consola del bot: instalarlo como tarea, su estado, o escuchar en primer plano |
