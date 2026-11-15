---
name: diagnosticar-corrida
description: Diagnostica las corridas del pipeline del MTG Price Tracker en un solo paso — qué corridas cerraron, cuáles murieron sin cerrar (proceso muerto), qué dice el Programador de tareas, la cobertura por tienda contra su referencia (degradadas), y los avisos y errores del log agrupados por tienda y tipo, con las tiendas abandonadas y dónde se detuvo cada una. Úsala siempre que el usuario sospeche que algo falló o se ve raro ("falló la corrida", "no corrió anoche", "una tienda salió en cero", "los precios están viejos", "¿por qué no llegó la alerta?", "la app muestra datos de hace días"), antes de proponer cualquier arreglo en extractores o en la programación, y antes de tocar src/ o la base, para saber si hay una corrida viva. Solo lee.
---

# Diagnosticar una corrida

Una corrida falla de formas que no se ven desde un solo lugar: la base dice `en_curso`
cuando el proceso ya murió, el Programador de tareas guarda un código de salida que nadie
mira, la cobertura baja de una tienda la esconde la app (sigue con su corrida anterior) y
`tracker.log` mezcla las líneas de todos los procesos, pruebas incluidas. Esta skill junta
esas fuentes en un informe.

## Correr el diagnóstico

Desde la raíz del proyecto:

```bash
D=.claude/skills/diagnosticar-corrida/scripts/diagnosticar.py
uv run python $D                            # panorama: corridas, tarea, última cobertura y su log
uv run python $D --corrida 20261114_220002  # una corrida en particular (p. ej. una que murió)
uv run python $D --tienda reino             # acota cobertura y log a una tienda
uv run python $D --sin-tarea                # sin consultar el Programador (PowerShell, ~1 s)
uv run python $D --precheck                 # una línea por cosa rara de las últimas 26 h
```

`--precheck` es el filtro de la automatización de Orca que revisa la corrida diaria: sale con
**0 solo si hay algo raro** (al revés de lo habitual) y con 1 si no hay novedades o la corrida
sigue en marcha. Sirve también a mano, como resumen de una línea por problema. Qué cuenta como
raro está en `.claude/rules/agentes.md` (fase 3).

Tarda ~2 s. Si el informe sugiere `--corrida <id>` al final, es porque hay una corrida muerta
sin cobertura: su log es lo único que la explica, así que conviene correrlo.

El informe trae cuatro secciones:
1. **Corridas recientes**, en hora local, con `VIVA` / `MUERTA sin cerrar` para las `en_curso`
   (por su proceso, con la misma regla que el cerrojo), cuándo cerró la última completa y qué
   días quedaron sin una.
2. **Tarea programada**: estado, próxima, y el **código de salida traducido** de la última, con
   las últimas líneas de su log si falló.
3. **Cobertura** de la corrida: cartas con oferta por tienda contra su referencia (mediana de
   las 10 anteriores), las degradadas (que la app ignora) y la salud a 30 días. Todo sale de
   `src/analytics/salud.py`: no hay una segunda versión de la regla.
4. **Log**: eventos de la corrida y del equipo (sondeos, pase, cancelaciones), tiendas
   abandonadas con su motivo, dónde se quedó cada tienda que no terminó, y avisos y errores
   agrupados por tienda y firma (el código HTTP se conserva).

## De dónde sale el log, y cuándo desconfiar

El script prefiere la **salida propia del proceso**: `ultima_corrida_programada.log` para la
tarea y `ultima_ejecucion.log` para lo que lanza la app web. Esas no se mezclan, pero se
sobrescriben con la corrida siguiente. Si la corrida ya no está ahí, lee `tracker.log`, que
comparten todos los procesos (corridas, sondeos, el bot, `pytest`). Para una corrida que no
cerró, lo corta en su última señal de vida y lo advierte con `!`. Cuando el informe diga que
el log está mezclado, trata los avisos como pistas, no como prueba.

## Leer los síntomas

| Lo que muestra | Lo que suele ser | Dónde seguir |
|---|---|---|
| `MUERTA sin cerrar` + tarea con `0xC000013A` | Se cerró la ventana o llegó Ctrl+C: casi siempre el usuario cancelándola (lo confirmó el 2026-11-14), no una falla. Desde ese día una cancelación queda `fallida` y anotada en el log, así que una `MUERTA` nueva sí es rara | Preguntar antes de suponer una falla; `corridas.md` (#9) |
| `MUERTA` sin un solo avance de tienda | Murió o se colgó al lanzar los extractores | El log propio del proceso; `src/pipeline.py` |
| Una tienda `0/N` + `Redirect response 301` | La tienda se mudó de dominio o de plataforma | `tiendas.md`, `cambiar_url_tienda`, la skill `consultar-base` |
| `No se reconoce el listado…` en racha | La tienda cambió de diseño | `extractores.md` (racha de formato) |
| `Bloqueo HTTP 429` en varias tiendas de una plataforma | Límite de tasa de la plataforma (Shopify, Jumpseller) | `extractores.md` #5, `tiendas.md` |
| `Bloqueo HTTP 403` masivo | La huella anti-Cloudflare dejó de servir | `extractores.md` #4: no tocar sin medir |
| `ReadTimeout` / `ConnectError` en una tienda | Tienda caída o DNS (`getaddrinfo failed`) | Probar su home a mano, con pausa |
| Abandonada `por tiempo` | Tienda lenta pero viva | `SEGUNDOS_MAXIMOS_POR_CARTA` en `extractores.md` |
| `DEGRADADA` sin errores en el log | Bajó el stock o cambió la wishlist (mazos apagados) | `dolar-efectivo.md` #2; `cartas_buscadas` vs corridas anteriores |
| Días sin corrida completa | La tarea no está corriendo o muere: ver su código | `uv run scripts/programar_corrida.py --estado` |

Antes de opinar sobre la causa de fondo, lee la regla del tema (lo pide `CLAUDE.md`): casi todo
lo que aparece acá ya pasó alguna vez y está medido ahí.

## Al informar

Empieza por la conclusión, en una frase ("la corrida de las 19:00 murió a los 4 s, la mataron
desde fuera"). Después la evidencia que la sostiene: las líneas del informe que importan, no el
informe entero. Distingue lo verificado (lo dice la base o el log propio) de lo inferido (lo
sugiere un log mezclado). Si hay una corrida **viva**, dilo primero: mientras corra no se edita
`src/` ni se escribe en la base.

Este diagnóstico solo lee. Arreglar (cerrar a mano una `en_curso`, cambiar una URL, reprogramar
la tarea) es otra decisión, y se consulta antes.
