---
paths:
  - "src/alertas.py"
  - "src/imagenes_telegram.py"
  - "scripts/enviar_alertas.py"
  - "tests/test_alertas.py"
  - "tests/test_imagenes_telegram.py"
---

# Alertas por Telegram

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

10. **Al cerrar, la corrida avisa por Telegram** (`src/alertas.py`), y el mensaje tiene dos
    mitades: **cómo está el mercado hoy** y **qué cambió** contra el snapshot anterior.
    * **La foto de hoy (`EstadoMercado`) va siempre**, y no es decorativa: sin ella el mensaje
      era *solo* el diff contra ayer, así que un día quieto —o la segunda y la tercera corrida
      del mismo día, que vuelven a comparar contra el mismo ayer— llegaba como una cabecera y
      dos líneas de tiendas. Trae cuántas de las cartas **activas de la wishlist** tienen
      oferta (el total sale de `dim_wishlist`, no de la serie: las que no aparecieron en
      ninguna tienda no dejan fila y son justo las que hay que contar), el semáforo, el
      **lote completo** con su diferencia contra ayer y el **Top `MAXIMO_MEJORES`** por Dólar
      Efectivo.
    * **El top se ordena por Dólar Efectivo, no por precio**, y cada fila dice dónde está
      respecto de su propia historia (`resumen_historico`): `sin cambios en N días` cuando el
      precio nunca se movió, `mínimo en N días` cuando hoy es su piso, o `+X% sobre su
      mínimo`. La distinción importa: "mínimo de 16 días" en un precio que jamás cambió no
      informa nada.
    * **Lo que cambió**: cartas que **cruzaron** a 🟢 hoy y ayer no lo eran (con el Dólar
      Efectivo anterior), **bajas** de costo real sobre `UMBRAL_MOVIMIENTO` que siguen caras,
      cartas que **vuelven a tener oferta** y cartas que **se quedaron sin ella** (se agotaron:
      si estaban en la lista de compra hay que buscarlas en otra parte), tiendas
      **caídas / en baja** (`salud.py`) y el **benchmark viejo** de Card Kingdom
      (`DIAS_BENCHMARK_VIEJO`, en `dolar_efectivo.py` como fuente única para la app web y
      alertas) con la orden de renovar el pase.
    * Compara los **dos últimos snapshots diarios** de `serie_mejor_oferta` con los parámetros
      por defecto (canasta, tolerancia): es el ranking sin sliders movidos. Una segunda corrida
      el mismo día compara contra **ayer**, no contra la corrida de la mañana, así que puede
      repetir avisos; es el precio de que la serie sea diaria. **El mensaje lo dice** en vez de
      dejar que parezca un aviso nuevo: `ejecucion_anterior()` da la corrida previa y, si es
      del mismo día local, se anuncia. Lo mismo con una corrida **acotada** (`modo`), donde las
      tiendas que no se consultaron conservan su snapshot y por definición no aportan cambios.
    * La cabecera dice además con qué **tasa** midió la corrida y de cuándo es el **benchmark**:
      sin eso, dos mensajes de días distintos no se pueden comparar entre sí.
    * Una baja que además cruzó a 🟢 va solo en oportunidades; no se lista dos veces.
    * Las **etiquetas del semáforo** (`EVAL_CONVENIENTE` y compañía, `EVALUACIONES` para el
      orden) viven en `dolar_efectivo.py`. Estaban escritas a mano ahí y copiadas en las
      alertas, que comparan contra "🟢 Conveniente" para saber qué cruzó: dos textos que tenían
      que coincidir sin que nada lo garantizara.
    * El envío es **una petición síncrona con `httpx.Client`** al final de la corrida: no es
      extracción y no aplica la regla de asincronía. Se prueba con `httpx.MockTransport`.
    * Sin `telegram.env` no manda nada y lo anota como INFO: correr sin Telegram es normal. Un
      fallo del envío se registra como ERROR y **no** marca la corrida como fallida, igual que
      el reporte. El pipeline solo lo intenta cuando `generar_reporte_final` es True, así que
      las pruebas del pipeline no llegan ahí.
    * El mensaje es HTML de Telegram (`html.escape` en nombres y URLs), con tope de
      `MAXIMO_POR_SECCION` (8) filas por sección y `LARGO_MAXIMO` (3.900) caracteres, porque
      Telegram corta en 4.096. **El recorte es por líneas enteras**: cortar por caracteres
      partía una etiqueta `<a>` al medio y Telegram rechazaba el mensaje completo con 400, o
      sea que el aviso se perdía entero justo los días con más para contar.
    * **El aviso va como imagen** (2026-10-22, `src/imagenes_telegram.py`) y el texto de arriba
      quedó de respaldo. El usuario lo pidió porque el texto "no se entendía": todas las líneas
      pesaban lo mismo, lo accionable (qué comprar) iba al final y la jerga ("DE $419", "lote",
      "snapshot") no se explicaba. La imagen ordena por importancia: cuántas convienen con la
      barra del semáforo, las mejores con su carta, qué cambió y al pie lo que no pide nada.
      Decisiones que conviene no deshacer:
      - **Una imagen no tiene enlaces**, así que va con una **leyenda corta** (lo que se lee en
        la notificación, `leyenda_corrida`, tope de 1.024) y **botones con URL**
        (`botones_corrida`): comprar las nuevas oportunidades y las mejores (hasta
        `MAXIMO_BOTONES`, 3) y abrir el carrito del móvil.
      - **El Dólar Efectivo se dice en palabras** ("pagas $419 por US$1") y la imagen explica
        el umbral; la sigla no se entendía.
      - **Lo crónico va al pie, chico.** Las tiendas *en baja* aparecían casi todos los días
        (siete el 2026-10-22) y gastaban la atención; destacadas solo quedan la tienda caída y
        el benchmark viejo, que piden hacer algo. Decisión del usuario.
      - **Si la imagen no sale, sale el texto** (`mandar_alerta`): dibujar o mandar la foto que
        falla deja un ERROR y manda `formatear_mensaje`. La alerta no se pierde por la imagen.
      - **Pillow y no una captura de HTML con Chrome**: el bot corre sin consola y abrir un
        navegador por búsqueda sería frágil; además Playwright solo vale en `renovar_pase.py`.
        Tema oscuro fijo con los tokens del front (copiados en `imagenes_telegram.py`; desde el 2026-11-16, la paleta "dorso de carta"), sin emojis (el semáforo son círculos), y a
        escala 2 sobre 540 puntos (1.080 px de ancho), que Telegram muestra sin recomprimir.
      - **La foto del móvil se publica antes que la alerta**, y su URL (la que informa wrangler)
        es la del botón del carrito: así el botón abre los precios de esta corrida.
      - Las imágenes de las cartas salen de `url_imagen` (mismo caché en disco que la app web)
        y se bajan del CDN de Scryfall; una que no baja se dibuja como un hueco. Bajar las cinco
        tarda ~5 s la primera vez.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/alertas.py` | Alertas por Telegram al cerrar la corrida: qué cambió contra el snapshot anterior |
| `src/imagenes_telegram.py` | Las alertas y las respuestas del bot dibujadas como imagen (Pillow) |
| `scripts/enviar_alertas.py` | Prueba el bot, o repite a mano el envío de una corrida |
| `telegram.env` | `bot_token=` y `chat_id=` del bot (fuera de git, por máquina) |
