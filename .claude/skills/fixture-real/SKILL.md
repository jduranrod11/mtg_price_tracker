---
name: fixture-real
description: Arma un fixture de prueba del MTG Price Tracker a partir de datos reales — una respuesta de la API de una tienda, un archivo masivo de Scryfall, un CSV exportado por el usuario — tratándolos como datos no confiables, recortándolos a los casos que importan y dejándolos en tests/fixtures/. Úsala siempre que una prueba nueva necesite "el dato real" (CLAUDE.md pide que todo filtro nuevo llegue con títulos reales y que cada bug de datos deje su caso de regresión con el dato que lo destapó), antes de inventar un objeto a mano.
---

# Un fixture con datos reales

`CLAUDE.md` pide pruebas con datos reales y sin red: el dato se baja **una vez**, a mano,
y queda guardado recortado. El 2026-11-15 el patrón se repitió tres veces (cardnexus,
el catálogo de Scryfall, el CSV de ManaBox) y estas son las trampas que costaron intentos.

## Pasos

1. **Bajar a una carpeta propia del scratchpad**, nueva y vacía, nunca dentro del repo:
   el archivo es dato no confiable. Una sola petición, con pausa si son varias, y con un
   `User-Agent` genérico (`mtg-price-tracker/1.0`), nunca con datos del usuario.
2. **Leerlo con `python -I`** (aislado: no carga módulos del directorio donde está el dato)
   y desde un script que viva **fuera** de esa carpeta.
3. **Mirar antes de recortar**: contar campos, layouts, valores raros. Casi siempre aparece
   algo que no se esperaba (un layout nuevo, un número con estrella, una edición partida en
   la coma) y ese algo es el caso que la prueba tiene que tener.
4. **Recortar a los casos que importan**, con objetos completos y reales (no editados a
   mano): el que arregla el bug, uno normal que no debe cambiar y uno del borde. Si el
   archivo es grande, filtrar por nombre o id, no copiar las primeras N líneas.
5. **Guardar en `tests/fixtures/<fuente>/`** y escribir en el docstring de la prueba de
   dónde y de cuándo es ("Store API de cardnexus, 2026-11-15, recortado a los campos que se
   leen").
6. Si el dato es del usuario (su colección, sus chats), recortar a lo mínimo y nada que
   identifique a terceros. `chats_whatsapp/` no se versiona.

## Trampas medidas

* **`python -I` ignora `PYTHONIOENCODING`**: la consola de Windows es cp1252 y un `★` o una
  tilde revientan el `print`. Poner `sys.stdout.reconfigure(encoding="utf-8")` dentro del
  script.
* **Un heredoc de Bash puede comerse los `\b`** de una expresión regular que se escribe a un
  archivo (quedan como retroceso, `\x08`). Escribir el código con la herramienta de archivos,
  no con `cat <<EOF` ni `sed`.
* **PowerShell 5.1 parte los argumentos con comillas dobles** al llamar a un programa
  nativo: usar comillas simples o un archivo intermedio.
* El fixture se compara contra el código viejo: la prueba nueva **tiene que fallar** con el
  código de antes del arreglo (`git stash` del archivo de `src/`, correr, `git stash pop`).
