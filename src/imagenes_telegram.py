"""
Las alertas de la corrida y las respuestas del bot, dibujadas como imagen.

El mensaje de texto decía todo, pero no se entendía: todas las líneas pesaban
lo mismo, la respuesta ("qué compro hoy") quedaba al final, y la jerga del
sistema ("DE $419", "lote", "snapshot") había que traducirla de memoria. Una
imagen permite jerarquía: lo importante grande y arriba, el detalle chico y al
pie, y el semáforo como color en vez de un emoji perdido en la línea.

Lo que la imagen **no** puede es llevar enlaces, y comprar es para lo que sirve
el aviso. Por eso va siempre con una leyenda corta y botones con URL, que arman
`src/alertas.py` y `src/bot_telegram.py`; este módulo solo dibuja.

Decisiones que conviene no deshacer:

* **Pillow y no una captura de HTML con Chrome.** El bot corre sin consola
  desde el Programador de tareas, y abrir un navegador por cada búsqueda es
  frágil y lento; además Playwright solo tiene permiso en `renovar_pase.py`.
* **Tema oscuro fijo**, con los mismos tokens del tema oscuro de
  `web/src/index.css`. Una imagen no se adapta al tema del teléfono, y una
  clara de noche encandila; una oscura sobre el chat claro se lee bien.
* **Sin emojis en la imagen.** Las fuentes de emoji a color no se dibujan bien
  con Pillow; el semáforo son círculos con el color del front.
* **Se dibuja al doble** (`ESCALA`) sobre un ancho lógico de `ANCHO` puntos:
  Telegram muestra la foto al ancho de la burbuja, y a escala 1 el texto chico
  se ve borroso en una pantalla densa.
* **Las funciones de dibujo son puras**: reciben las imágenes de las cartas ya
  descargadas (o None, y dibujan un hueco). La descarga va aparte
  (`imagenes_de_cartas`, `imagen_de_busqueda`), para que las pruebas no salgan
  a la red.
"""
import io
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import httpx
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from src.alertas import (
    Alertas,
    _clp,
    _contexto_minimo,
    _fecha_corta,
    _momento_corrida,
    aviso_exportar,
)
from src.analytics.dolar_efectivo import (
    EVAL_CONVENIENTE,
    EVAL_MERCADO,
    EVAL_SIN_REFERENCIA,
    EVAL_SOBREPRECIO,
    EVALUACIONES,
    DIAS_BENCHMARK_VIEJO,
    MOTIVO_IMPRESION,
    UMBRAL_CONVENIENTE,
    UMBRAL_MERCADO,
)
from src.analytics.historico import UMBRAL_MOVIMIENTO
from src.busqueda import MOTIVO_SIN_NUMERO, ResultadoBusqueda
from src.db.ejecuciones import SELECCION as MODO_ACOTADO
from src.utils.logger import get_logger
from src.utils.parsers import marco_de

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

ANCHO = 540
ESCALA = 2
MARGEN = 20
# Alto máximo del lienzo antes de recortarlo al contenido. Sobra con holgura:
# las secciones tienen tope de filas.
ALTO_MAXIMO = 2400

# Filas por sección. La imagen es para mirarla en el teléfono de un vistazo;
# el detalle completo está en la app.
MAXIMO_CAMBIOS = 6
MAXIMO_OFERTAS = 6
MAXIMO_DUDOSAS = 3

TIEMPO_DESCARGA = 10
HEADERS_SCRYFALL = {"User-Agent": "MTGPriceTracker/1.0", "Accept": "*/*"}

# Tokens del tema oscuro de `web/src/index.css` (paleta "dorso de carta" del 2026-11-16, ver
# *Diseño* en `app-web.md`): si cambian allá, se copian aquí.
FONDO = "#14110e"
SUPERFICIE = "#1c1814"
SUPERFICIE_2 = "#241f1a"
BORDE = "#352e26"
TEXTO = "#eee7dc"
SUAVE = "#b4a897"
TENUE = "#85796b"
ACENTO = "#82a9e2"
ACENTO_SUAVE = "#1c2533"
BUENO = "#4ade80"
BUENO_SUAVE = "#15251a"
MEDIO = "#fbbf24"
MEDIO_SUAVE = "#2b2211"
MALO = "#f87171"
MALO_SUAVE = "#2e1715"
INFO = "#7cc4d4"
INFO_SUAVE = "#142629"
MARCA = "#d4a85a"

COLOR_EVALUACION = {
    EVAL_CONVENIENTE: BUENO,
    EVAL_MERCADO: MEDIO,
    EVAL_SOBREPRECIO: MALO,
    EVAL_SIN_REFERENCIA: TENUE,
}
FONDO_EVALUACION = {
    EVAL_CONVENIENTE: BUENO_SUAVE,
    EVAL_MERCADO: MEDIO_SUAVE,
    EVAL_SOBREPRECIO: MALO_SUAVE,
    EVAL_SIN_REFERENCIA: SUPERFICIE_2,
}
# Cómo se dice cada color en la leyenda de la barra: en plural y en minúscula.
NOMBRE_EVALUACION = {
    EVAL_CONVENIENTE: "conveniente",
    EVAL_MERCADO: "mercado",
    EVAL_SOBREPRECIO: "sobreprecio",
    EVAL_SIN_REFERENCIA: "sin referencia",
}

DIAS_SEMANA = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]

ESTADO_CORRIDA = {
    "ok": ("Terminó bien", BUENO),
    "parcial": ("Parcial: alguna tienda no trajo nada", MEDIO),
    "fallida": ("Falló", MALO),
    "en_curso": ("Todavía en curso", INFO),
}

# Las fuentes del sistema (Windows) y la de la marca, la misma Cinzel que
# empaqueta el front. Sin ellas se cae a la fuente de Pillow: fea, pero legible.
_DIR_FUENTES = Path("C:/Windows/Fonts")
FUENTES = {
    "regular": _DIR_FUENTES / "segoeui.ttf",
    "semi": _DIR_FUENTES / "seguisb.ttf",
    "negrita": _DIR_FUENTES / "segoeuib.ttf",
    "cursiva": _DIR_FUENTES / "segoeuii.ttf",
    "marca": RAIZ_PROYECTO / "web" / "node_modules" / "@fontsource" / "cinzel" / "files"
             / "cinzel-latin-700-normal.woff",
}
ARCHIVO_MEDALLON = RAIZ_PROYECTO / "marca" / "medallon-1024.png"


# --- Lienzo -------------------------------------------------------------------

@lru_cache(maxsize=None)
def _fuente(estilo: str, tamano: float) -> ImageFont.FreeTypeFont:
    pixeles = round(tamano * ESCALA)
    ruta = FUENTES.get(estilo)
    if estilo == "marca" and (ruta is None or not ruta.exists()):
        ruta = FUENTES["negrita"]
    try:
        return ImageFont.truetype(str(ruta), pixeles)
    except OSError:
        return ImageFont.load_default(pixeles)


class _Lienzo:
    """Un lienzo en puntos lógicos (`ANCHO` de ancho), dibujado a `ESCALA`.

    `dibujar = False` lo vuelve un medidor: las mismas funciones que dibujan
    una sección sirven para saber cuánto mide antes de pintarle el fondo.
    """

    def __init__(self) -> None:
        self.img = Image.new("RGB", (ANCHO * ESCALA, ALTO_MAXIMO * ESCALA), FONDO)
        self.pincel = ImageDraw.Draw(self.img)
        self.dibujar = True

    @staticmethod
    def _p(valor: float) -> int:
        return round(valor * ESCALA)

    def ancho(self, texto: str, fuente: ImageFont.FreeTypeFont) -> float:
        return fuente.getlength(texto) / ESCALA

    def recortar(self, texto: str, fuente: ImageFont.FreeTypeFont, ancho_max: float) -> str:
        """El texto entero si cabe; si no, cortado con '…'."""
        if self.ancho(texto, fuente) <= ancho_max:
            return texto
        while texto and self.ancho(texto + "…", fuente) > ancho_max:
            texto = texto[:-1]
        return texto.rstrip() + "…"

    def envolver(self, texto: str, fuente: ImageFont.FreeTypeFont, ancho_max: float) -> List[str]:
        lineas: List[str] = []
        actual = ""
        for palabra in texto.split():
            candidata = f"{actual} {palabra}".strip()
            if actual and self.ancho(candidata, fuente) > ancho_max:
                lineas.append(actual)
                actual = palabra
            else:
                actual = candidata
        if actual:
            lineas.append(actual)
        return lineas

    def texto(
        self, x: float, y: float, texto: str, fuente: ImageFont.FreeTypeFont, color: str,
        ancla: str = "la", ancho_max: Optional[float] = None,
    ) -> float:
        """Escribe y devuelve el ancho escrito."""
        if ancho_max is not None:
            texto = self.recortar(texto, fuente, ancho_max)
        if self.dibujar:
            self.pincel.text((self._p(x), self._p(y)), texto, font=fuente, fill=color, anchor=ancla)
        return self.ancho(texto, fuente)

    def parrafo(
        self, x: float, y: float, texto: str, fuente: ImageFont.FreeTypeFont, color: str,
        ancho_max: float, interlinea: float, max_lineas: Optional[int] = None,
    ) -> float:
        """Escribe en varias líneas y devuelve el alto ocupado."""
        lineas = self.envolver(texto, fuente, ancho_max)
        if max_lineas and len(lineas) > max_lineas:
            lineas = lineas[:max_lineas]
            lineas[-1] = self.recortar(lineas[-1] + " …", fuente, ancho_max)
        for i, linea in enumerate(lineas):
            self.texto(x, y + i * interlinea, linea, fuente, color)
        return len(lineas) * interlinea

    def caja(
        self, x0: float, y0: float, x1: float, y1: float, color: str,
        radio: float = 12, borde: Optional[str] = None,
    ) -> None:
        if self.dibujar:
            self.pincel.rounded_rectangle(
                (self._p(x0), self._p(y0), self._p(x1), self._p(y1)), radius=self._p(radio),
                fill=color, outline=borde, width=self._p(1) if borde else 0,
            )

    def punto(self, x: float, y: float, radio: float, color: str) -> None:
        if self.dibujar:
            self.pincel.ellipse(
                (self._p(x - radio), self._p(y - radio), self._p(x + radio), self._p(y + radio)),
                fill=color,
            )

    def linea(self, x0: float, y0: float, x1: float, y1: float, color: str) -> None:
        if self.dibujar:
            self.pincel.line((self._p(x0), self._p(y0), self._p(x1), self._p(y1)), fill=color, width=self._p(1))

    def imagen(self, im: Image.Image, x: float, y: float, ancho: float, alto: float, radio: float) -> None:
        if not self.dibujar:
            return
        tamano = (self._p(ancho), self._p(alto))
        ajustada = im.convert("RGB").resize(tamano, Image.Resampling.LANCZOS)
        mascara = Image.new("L", tamano, 0)
        ImageDraw.Draw(mascara).rounded_rectangle((0, 0, *tamano), radius=self._p(radio), fill=255)
        self.img.paste(ajustada, (self._p(x), self._p(y)), mascara)

    def hueco_de_carta(self, x: float, y: float, ancho: float, alto: float, radio: float) -> None:
        """Lo que va donde iría la imagen de una carta que no se pudo bajar."""
        self.caja(x, y, x + ancho, y + alto, SUPERFICIE_2, radio, borde=BORDE)

    def seccion(self, y: float, contenido: Callable[[float], float], relleno: float = 16) -> float:
        """Un panel con fondo: mide el contenido, pinta el fondo y lo dibuja encima.

        `contenido(y)` dibuja desde `y` y devuelve el alto ocupado. Devuelve la
        `y` donde termina el panel.
        """
        self.dibujar = False
        alto = contenido(y + relleno)
        self.dibujar = True
        self.caja(MARGEN, y, ANCHO - MARGEN, y + alto + 2 * relleno, SUPERFICIE, borde=BORDE)
        contenido(y + relleno)
        return y + alto + 2 * relleno

    def png(self, alto: float) -> bytes:
        recorte = self.img.crop((0, 0, ANCHO * ESCALA, self._p(min(alto, ALTO_MAXIMO))))
        salida = io.BytesIO()
        recorte.save(salida, format="PNG", optimize=True)
        return salida.getvalue()


@lru_cache(maxsize=1)
def _sello() -> Optional[Image.Image]:
    """El retrato del medallón, recortado en círculo: a 48 puntos el texto
    grabado del medallón sería ruido (por eso existe el sello del front)."""
    try:
        medallon = Image.open(ARCHIVO_MEDALLON).convert("RGB")
    except OSError:
        return None
    lado = medallon.width
    centro, radio = lado / 2, lado * 0.33
    retrato = medallon.crop((round(centro - radio), round(centro - radio), round(centro + radio), round(centro + radio)))
    return retrato


def _pegar_sello(lienzo: _Lienzo, x: float, y: float, lado: float) -> None:
    sello = _sello()
    if sello is None or not lienzo.dibujar:
        return
    lienzo.punto(x + lado / 2, y + lado / 2, lado / 2, MARCA)
    interior = lado - 4
    tamano = (lienzo._p(interior), lienzo._p(interior))
    ajustado = sello.resize(tamano, Image.Resampling.LANCZOS)
    mascara = Image.new("L", tamano, 0)
    ImageDraw.Draw(mascara).ellipse((0, 0, *tamano), fill=255)
    lienzo.img.paste(ajustado, (lienzo._p(x + 2), lienzo._p(y + 2)), mascara)


# --- Piezas comunes ---------------------------------------------------------------

def _texto_evaluacion(evaluacion) -> str:
    """"🟢 Conveniente" -> "Conveniente": en la imagen el color ya es el semáforo."""
    if not isinstance(evaluacion, str) or not evaluacion:
        return "Sin referencia"
    return evaluacion.split(" ", 1)[-1]


def _color(evaluacion) -> str:
    return COLOR_EVALUACION.get(evaluacion, TENUE)


def _por_dolar(dolar_efectivo) -> str:
    """El Dólar Efectivo dicho en palabras: la sigla 'DE' no se entendía."""
    if dolar_efectivo is None or pd.isna(dolar_efectivo):
        return "sin precio de referencia"
    return f"pagas {_clp(dolar_efectivo)} por US$1"


def impresion_corta(fila) -> str:
    """"SLD EN/NM Foil": edición, idioma/estado y el acabado solo si es foil."""
    idioma = fila.get("Idioma")
    idioma = {"Inglés": "EN", "Español": "ES"}.get(idioma, idioma)
    partes = []
    edicion = fila.get("Edicion")
    if isinstance(edicion, str) and edicion:
        partes.append(edicion)
    if isinstance(idioma, str) and isinstance(fila.get("Estado"), str):
        partes.append(f"{idioma}/{fila['Estado']}")
    if fila.get("Acabado") == "Foil":
        partes.append("Foil")
    return " ".join(partes)


def _etiqueta(lienzo: _Lienzo, x: float, y: float, texto: str, color: str = TENUE) -> None:
    lienzo.texto(x, y, texto.upper(), _fuente("semi", 11), color)


def _aviso(lienzo: _Lienzo, y: float, texto: str, color: str, fondo: str) -> float:
    """Una franja de color con una frase: lo que pide hacer algo."""
    fuente = _fuente("semi", 13)
    ancho = ANCHO - 2 * MARGEN - 40
    lineas = lienzo.envolver(texto, fuente, ancho)
    alto = len(lineas) * 19 + 20
    lienzo.caja(MARGEN, y, ANCHO - MARGEN, y + alto, fondo, radio=10)
    lienzo.punto(MARGEN + 16, y + 20, 4, color)
    for i, linea in enumerate(lineas):
        lienzo.texto(MARGEN + 30, y + 10 + i * 19, linea, fuente, color)
    return y + alto


def _pie(lienzo: _Lienzo, y: float, partes: Iterable[str]) -> float:
    fuente = _fuente("regular", 11.5)
    for parte in partes:
        y += lienzo.parrafo(MARGEN + 4, y, parte, fuente, TENUE, ANCHO - 2 * MARGEN - 8, 17)
        y += 4
    return y


# --- La corrida -------------------------------------------------------------------

def _encabezado_corrida(lienzo: _Lienzo, alertas: Alertas) -> float:
    c = alertas.corrida
    _pegar_sello(lienzo, MARGEN, MARGEN, 52)
    x = MARGEN + 66
    lienzo.texto(x, MARGEN + 1, "MTG PRICE TRACKER", _fuente("marca", 13), MARCA)

    momento = _momento_corrida(c.ejecucion_id)
    cuando = (
        f"Corrida del {DIAS_SEMANA[momento.weekday()]} {momento:%d-%m} · {momento:%H:%M}"
        if momento else f"Corrida {c.ejecucion_id}"
    )
    lienzo.texto(x, MARGEN + 19, cuando, _fuente("semi", 19), TEXTO)

    texto_estado, color_estado = ESTADO_CORRIDA.get(c.estado or "", (c.estado or "", SUAVE))
    detalles = [texto_estado] if texto_estado else []
    if c.tiendas_pedidas:
        acotada = " (acotada)" if c.modo == MODO_ACOTADO else ""
        detalles.append(f"{c.tiendas_con_datos or 0} de {c.tiendas_pedidas} tiendas{acotada}")
    if c.duracion_min is not None:
        detalles.append(f"{c.duracion_min:.0f} min")
    if detalles:
        lienzo.punto(x + 4, MARGEN + 52, 4, color_estado)
        lienzo.texto(x + 14, MARGEN + 44, " · ".join(detalles), _fuente("regular", 12.5), SUAVE)
    return MARGEN + 68


def _hoy(lienzo: _Lienzo, alertas: Alertas, y0: float) -> float:
    """Para comprar hoy: cuántas convienen, la barra del semáforo y qué significa."""
    m = alertas.mercado
    x, ancho = MARGEN + 16, ANCHO - 2 * MARGEN - 32
    y = y0
    _etiqueta(lienzo, x, y, "Para comprar hoy")
    y += 20

    if not m.hay_datos:
        alto = lienzo.parrafo(
            x, y, "Ninguna carta de la wishlist tiene oferta en el último snapshot.",
            _fuente("semi", 15), SUAVE, ancho, 21,
        )
        return y + alto - y0

    convenientes = m.por_evaluacion.get(EVAL_CONVENIENTE, 0)
    numero = str(convenientes)
    fuente_numero = _fuente("negrita", 40)
    ancho_numero = lienzo.texto(x, y - 6, numero, fuente_numero, BUENO if convenientes else SUAVE)
    tx = x + ancho_numero + 12
    titulo = "carta a buen precio" if convenientes == 1 else "cartas a buen precio"
    lienzo.texto(tx, y + 2, titulo, _fuente("semi", 17), TEXTO)
    seguidas = f" · {m.cartas_seguidas} en la wishlist" if m.cartas_seguidas else ""
    diferencia = ""
    if m.cartas_con_oferta_anterior is not None and m.fecha_anterior is not None:
        delta = m.cartas_con_oferta - m.cartas_con_oferta_anterior
        if delta:
            diferencia = f" ({delta:+d})"
    lienzo.texto(
        tx, y + 26, f"de {m.cartas_con_oferta} con oferta{diferencia}{seguidas}",
        _fuente("regular", 12.5), SUAVE,
    )
    y += 56

    # La barra del semáforo: cada color, proporcional a cuántas cartas tiene.
    total = sum(m.por_evaluacion.values())
    if total:
        lienzo.caja(x, y, x + ancho, y + 10, SUPERFICIE_2, radio=5)
        cursor = x
        tramos = [(e, m.por_evaluacion.get(e, 0)) for e in EVALUACIONES if m.por_evaluacion.get(e, 0)]
        for i, (evaluacion, n) in enumerate(tramos):
            largo = ancho * n / total
            fin = x + ancho if i == len(tramos) - 1 else cursor + largo
            if fin - cursor >= 1:
                lienzo.caja(cursor, y, max(fin, cursor + 3), y + 10, _color(evaluacion), radio=3)
            cursor = fin + 2 if i < len(tramos) - 1 else fin
        y += 20

        cx = x
        fuente = _fuente("regular", 12)
        for evaluacion, n in tramos:
            leyenda = f"{n} {NOMBRE_EVALUACION.get(evaluacion, _texto_evaluacion(evaluacion).lower())}"
            if cx + 12 + lienzo.ancho(leyenda, fuente) > x + ancho:
                cx, y = x, y + 18
            lienzo.punto(cx + 4, y + 9, 4, _color(evaluacion))
            cx += 12 + lienzo.texto(cx + 12, y, leyenda, fuente, SUAVE) + 14
        y += 24

    y += lienzo.parrafo(
        x, y,
        f"Conveniente: pagas menos de {_clp(UMBRAL_CONVENIENTE)} por cada US$1 que la carta vale en "
        f"Card Kingdom. Mercado: hasta {_clp(UMBRAL_MERCADO)}.",
        _fuente("regular", 11.5), TENUE, ancho, 16,
    )

    if m.costo_total is not None:
        y += 8
        lienzo.linea(x, y, x + ancho, y, BORDE)
        y += 10
        ancho_lote = lienzo.texto(x, y, "Todo lo que tiene oferta: ", _fuente("regular", 12.5), SUAVE)
        ancho_lote += lienzo.texto(x + ancho_lote, y, _clp(m.costo_total), _fuente("semi", 12.5), TEXTO)
        if m.costo_total_anterior and m.fecha_anterior is not None:
            diferencia = m.costo_total - m.costo_total_anterior
            if abs(diferencia) >= 1:
                signo, color = ("+", MALO) if diferencia > 0 else ("−", BUENO)
                lienzo.texto(
                    x + ancho_lote + 8, y, f"{signo}{_clp(abs(diferencia))} vs. {_fecha_corta(m.fecha_anterior)}",
                    _fuente("semi", 12.5), color,
                )
        y += 18
    return y - y0


def _mejores(lienzo: _Lienzo, alertas: Alertas, imagenes: Dict[str, Optional[Image.Image]], y0: float) -> float:
    """Las de mejor Dólar Efectivo, con su imagen: la lista de compra del día."""
    mejores = alertas.mercado.mejores
    x, derecha = MARGEN + 16, ANCHO - MARGEN - 16
    _etiqueta(lienzo, x, y0, "Las mejores de hoy")
    lienzo.texto(derecha, y0, "menos pesos por cada dólar", _fuente("regular", 11), TENUE, ancla="ra")
    y = y0 + 22
    ancho_img, alto_img = 50, 70
    for i, (_, fila) in enumerate(mejores.iterrows()):
        if i:
            lienzo.linea(x, y - 7, derecha, y - 7, BORDE)
        imagen = imagenes.get(fila["Carta"])
        if imagen is not None:
            lienzo.imagen(imagen, x, y, ancho_img, alto_img, 3)
        else:
            lienzo.hueco_de_carta(x, y, ancho_img, alto_img, 3)

        color = _color(fila.get("Evaluación"))
        precio = _clp(fila["Precio_Total_CLP"])
        ancho_precio = lienzo.texto(derecha, y + 2, precio, _fuente("negrita", 16), TEXTO, ancla="ra")
        tx = x + ancho_img + 12
        lienzo.texto(tx, y + 2, str(fila["Carta"]), _fuente("semi", 15), TEXTO,
                     ancho_max=derecha - tx - ancho_precio - 12)

        detalle = " · ".join(p for p in (str(fila["Tienda"]), impresion_corta(fila)) if p)
        lienzo.texto(tx, y + 25, detalle, _fuente("regular", 12.5), SUAVE, ancho_max=derecha - tx)

        lienzo.punto(tx + 4, y + 52, 4, color)
        ancho_de = lienzo.texto(tx + 13, y + 44, _por_dolar(fila.get("Dolar_Efectivo")), _fuente("semi", 12.5), color)
        contexto = _contexto_minimo(fila).lstrip(" ·")
        if contexto:
            en_minimo = contexto.startswith("mínimo") or contexto.startswith("primer")
            lienzo.texto(tx + 13 + ancho_de + 10, y + 44, contexto, _fuente("regular", 12),
                         ACENTO if en_minimo else TENUE, ancho_max=derecha - (tx + 13 + ancho_de + 10))
        y += alto_img + 14
    return y - 14 - y0


def _filas_de_cambios(alertas: Alertas) -> List[Tuple[str, str, str, str, str]]:
    """(color, carta, precio, qué pasó, dónde), en el orden en que importan."""
    filas = []
    for _, r in alertas.nuevas_oportunidades.iterrows():
        antes = (
            f"antes pagabas {_clp(r['Dolar_Efectivo_Anterior'])} por US$1"
            if pd.notna(r.get("Dolar_Efectivo_Anterior")) else "ayer no tenía oferta"
        )
        filas.append((BUENO, str(r["Carta"]), _clp(r["Precio_Total_CLP"]),
                      f"Ahora conveniente ({antes})", str(r["Tienda"])))
    for _, r in alertas.bajas.iterrows():
        filas.append((INFO, str(r["Carta"]), _clp(r["Precio_Total_CLP"]),
                      f"Bajó {abs(r['Variacion_Pct']) * 100:.0f}% · sigue en "
                      f"{_texto_evaluacion(r.get('Evaluación')).lower()}", str(r["Tienda"])))
    for _, r in alertas.vuelven.iterrows():
        filas.append((ACENTO, str(r["Carta"]), _clp(r["Precio_Total_CLP"]),
                      "Volvió a tener oferta", str(r["Tienda"])))
    for _, r in alertas.sin_oferta.iterrows():
        tenia = f"la tenía {r['Tienda_Anterior']}" if pd.notna(r.get("Tienda_Anterior")) else "ninguna tienda la tiene"
        precio = f" a {_clp(r['Precio_Anterior'])}" if pd.notna(r.get("Precio_Anterior")) else ""
        filas.append((MALO, str(r["Carta"]), "—", f"Se agotó: {tenia}{precio}", ""))
    return filas


def _cambios(lienzo: _Lienzo, alertas: Alertas, y0: float) -> float:
    m = alertas.mercado
    x, derecha = MARGEN + 16, ANCHO - MARGEN - 16
    desde = f"Desde el {_fecha_corta(m.fecha_anterior)}" if m.fecha_anterior is not None else "Desde ayer"
    _etiqueta(lienzo, x, y0, desde)
    y = y0 + 22

    conteos = [
        (len(alertas.nuevas_oportunidades), "nuevas a buen precio", BUENO, BUENO_SUAVE),
        (len(alertas.bajas), "bajaron", INFO, INFO_SUAVE),
        (len(alertas.vuelven), "volvieron", ACENTO, ACENTO_SUAVE),
        (len(alertas.sin_oferta), "se agotaron", MALO, MALO_SUAVE),
    ]
    conteos = [c for c in conteos if c[0]]
    if not conteos:
        alto = lienzo.parrafo(
            x, y, f"Sin cambios: nada cruzó a conveniente ni se movió más del "
                  f"{UMBRAL_MOVIMIENTO * 100:.0f}%.",
            _fuente("regular", 13), SUAVE, derecha - x, 19,
        )
        return y + alto - y0

    cx = x
    fuente = _fuente("semi", 12.5)
    for n, texto, color, fondo in conteos:
        rotulo = f"{n} {texto}"
        ancho = lienzo.ancho(rotulo, fuente) + 20
        if cx + ancho > derecha:
            cx, y = x, y + 32
        lienzo.caja(cx, y, cx + ancho, y + 24, fondo, radio=12)
        lienzo.texto(cx + 10, y + 4, rotulo, fuente, color)
        cx += ancho + 8
    y += 36

    filas = _filas_de_cambios(alertas)
    for color, carta, precio, que, donde in filas[:MAXIMO_CAMBIOS]:
        lienzo.punto(x + 4, y + 10, 4, color)
        ancho_precio = lienzo.texto(derecha, y, precio, _fuente("semi", 14), TEXTO, ancla="ra")
        lienzo.texto(x + 14, y, carta, _fuente("semi", 14), TEXTO, ancho_max=derecha - x - 14 - ancho_precio - 12)
        detalle = f"{que} · {donde}" if donde else que
        lienzo.texto(x + 14, y + 20, detalle, _fuente("regular", 12), color, ancho_max=derecha - x - 14)
        y += 44
    if len(filas) > MAXIMO_CAMBIOS:
        lienzo.texto(x + 14, y, f"… y {len(filas) - MAXIMO_CAMBIOS} cambios más", _fuente("regular", 12), TENUE)
        y += 18
    else:
        y -= 6
    return y - y0


def _pie_corrida(alertas: Alertas) -> List[str]:
    """Lo que hay que saber para leer la imagen, pero no pide hacer nada."""
    c, m = alertas.corrida, alertas.mercado
    partes = []
    vara = []
    if c.tasa_usd_clp:
        vara.append(f"Dólar a {_clp(c.tasa_usd_clp)}")
    if c.benchmark_fecha is not None:
        vara.append(f"precios de Card Kingdom del {_fecha_corta(c.benchmark_fecha)}")
    if vara:
        partes.append(" · ".join(vara) + ".")

    anterior = _momento_corrida(c.anterior_id) if c.anterior_id else None
    actual = _momento_corrida(c.ejecucion_id)
    if anterior and actual and anterior.date() == actual.date():
        contra = f" contra el {_fecha_corta(m.fecha_anterior)}" if m.fecha_anterior is not None else ""
        partes.append(
            f"Hoy ya hubo otra corrida ({anterior:%H:%M}): los cambios se miden{contra} y pueden repetir "
            "lo ya avisado."
        )
    if c.modo == MODO_ACOTADO:
        partes.append("Corrida acotada: las tiendas que no se consultaron conservan su último snapshot.")
    if alertas.tiendas_en_baja:
        en_baja = ", ".join(
            f"{t} {'+' if v > 0 else '−'}{abs(v) * 100:.0f}%" for t, v in alertas.tiendas_en_baja.items()
        )
        partes.append(f"Tiendas que encuentran menos cartas que al inicio del período: {en_baja}.")
    return partes


def dibujar_corrida(alertas: Alertas, imagenes: Optional[Dict[str, Optional[Image.Image]]] = None) -> bytes:
    """La alerta de una corrida como PNG.

    `imagenes` va de carta a su imagen ya descargada (`imagenes_de_cartas`);
    una carta sin imagen se dibuja con un hueco.
    """
    imagenes = imagenes or {}
    lienzo = _Lienzo()
    y = _encabezado_corrida(lienzo, alertas) + 12

    if alertas.tiendas_caidas:
        y = _aviso(
            lienzo, y, f"Tienda caída: {', '.join(alertas.tiendas_caidas)}. Sus precios son los de su "
                       "última corrida sana.", MALO, MALO_SUAVE,
        ) + 10
    if alertas.dias_benchmark is not None and alertas.dias_benchmark > DIAS_BENCHMARK_VIEJO:
        y = _aviso(
            lienzo, y, f"Los precios de Card Kingdom tienen {alertas.dias_benchmark} días. Renueva el "
                       "pase desde Actualizar en la app.", MEDIO, MEDIO_SUAVE,
        ) + 10
    for e in alertas.whatsapp_por_exportar:
        color, fondo = (MALO, MALO_SUAVE) if e["perdiendo"] else (MEDIO, MEDIO_SUAVE)
        y = _aviso(lienzo, y, aviso_exportar(e), color, fondo) + 10

    y = lienzo.seccion(y, lambda yy: _hoy(lienzo, alertas, yy)) + 12
    if not alertas.mercado.mejores.empty:
        y = lienzo.seccion(y, lambda yy: _mejores(lienzo, alertas, imagenes, yy)) + 12
    if alertas.mercado.fecha_anterior is not None:
        y = lienzo.seccion(y, lambda yy: _cambios(lienzo, alertas, yy)) + 12
    y = _pie(lienzo, y + 2, _pie_corrida(alertas))
    return lienzo.png(y + MARGEN - 4)


# --- La carta buscada ---------------------------------------------------------------

def _alcance(resultado: ResultadoBusqueda) -> str:
    impresion = resultado.carta.impresion
    if impresion is None:
        return "Cualquier impresión"
    alterno = f" · «{impresion.nombre_alterno}»" if impresion.nombre_alterno else ""
    return f"{impresion.set_code.upper()} #{impresion.numero}{alterno}"


def separar_ofertas(resultado: ResultadoBusqueda) -> Dict[str, pd.DataFrame]:
    """Las ofertas separadas como las cuenta la respuesta: las que compiten,
    las de impresión dudosa, las que no compiten y la referencia de CK."""
    df = resultado.ofertas
    if df.empty:
        vacio = df.iloc[0:0]
        return {"candidatas": vacio, "dudosas": vacio, "otras": vacio, "ck": vacio}
    es_ck = df["Tienda"].str.contains("cardkingdom", case=False)
    elegible = df["Elegible"].astype(bool)
    locales = df[~es_ck]
    return {
        "candidatas": locales[elegible[~es_ck]].sort_values("Precio_Total_CLP"),
        "dudosas": locales[locales["Motivo_Descarte"] == MOTIVO_SIN_NUMERO].sort_values("Precio_CLP"),
        "otras": locales[~elegible[~es_ck] & (locales["Motivo_Descarte"] != MOTIVO_SIN_NUMERO)],
        # La más barata por acabado, estado y marco (contra esa mide el benchmark: una Showcase
        # contra la Showcase, Reglas #4), primero la normal y la NM.
        "ck": (
            df[es_ck & elegible].assign(Marco=lambda d: d["Variantes"].map(marco_de) if "Variantes" in d else "")
            .sort_values("Precio_CLP")
            .drop_duplicates(["Acabado", "Estado", "Marco"])
            .sort_values(["Acabado", "Estado"], key=lambda c: c.map(_ORDEN_REFERENCIA).fillna(9))
        ),
    }


_ORDEN_REFERENCIA = {"Normal": 0, "Foil": 1, "NM": 0, "LP": 1}


def con_decimales(valor: float) -> str:
    """Dos decimales en formato chileno: 1234.5 -> "1.234,50"."""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def referencias_ck(resultado: ResultadoBusqueda, ck: pd.DataFrame) -> str:
    return " · ".join(
        f"{o['Marco'] + ' ' if o.get('Marco') else ''}{'Foil ' if o['Acabado'] == 'Foil' else ''}{o['Estado']} "
        f"US${con_decimales(o['Precio_CLP'] / resultado.tasa_usd_clp)}"
        for _, o in ck.iterrows()
    )


def _mejor_compra(
    lienzo: _Lienzo, resultado: ResultadoBusqueda, partes: Dict[str, pd.DataFrame],
    imagen: Optional[Image.Image], y0: float,
) -> float:
    """La imagen de la carta y, al lado, la respuesta: dónde comprarla."""
    x = MARGEN + 16
    ancho_img, alto_img = 170, 237
    if imagen is not None:
        lienzo.imagen(imagen, x, y0, ancho_img, alto_img, 9)
    else:
        lienzo.hueco_de_carta(x, y0, ancho_img, alto_img, 9)

    cx, derecha = x + ancho_img + 16, ANCHO - MARGEN - 16
    ancho = derecha - cx
    y = y0
    mejor = resultado.mejor
    candidatas = partes["candidatas"]

    if mejor is None:
        _etiqueta(lienzo, cx, y, "Mejor compra")
        y += 20
        mensaje = (
            "Ninguna tienda la tiene en stock (EN/ES, NM/LP)." if resultado.ofertas.empty
            else "Ninguna oferta de esta impresión en las tiendas."
        )
        y += lienzo.parrafo(cx, y, mensaje, _fuente("semi", 15), SUAVE, ancho, 21)
    else:
        _etiqueta(lienzo, cx, y, "Mejor compra", BUENO if mejor.get("Evaluación") == EVAL_CONVENIENTE else TENUE)
        y += 16
        lienzo.texto(cx, y, _clp(mejor["Precio_Total_CLP"]), _fuente("negrita", 30), TEXTO)
        y += 42
        if round(mejor["Precio_Total_CLP"]) != round(mejor["Precio_CLP"]):
            lienzo.texto(cx, y, f"{_clp(mejor['Precio_CLP'])} publicado + comisión y entrega",
                         _fuente("regular", 11.5), TENUE, ancho_max=ancho)
            y += 18
        lienzo.texto(cx, y, str(mejor["Tienda"]), _fuente("semi", 15), TEXTO, ancho_max=ancho)
        y += 21
        lienzo.texto(cx, y, impresion_corta(mejor), _fuente("regular", 12.5), SUAVE, ancho_max=ancho)
        y += 26

        evaluacion = mejor.get("Evaluación") or EVAL_SIN_REFERENCIA
        rotulo = _texto_evaluacion(evaluacion)
        fuente = _fuente("semi", 12.5)
        ancho_pastilla = lienzo.ancho(rotulo, fuente) + 30
        lienzo.caja(cx, y, cx + ancho_pastilla, y + 24, FONDO_EVALUACION.get(evaluacion, SUPERFICIE_2), radio=12)
        lienzo.punto(cx + 12, y + 12, 4, _color(evaluacion))
        lienzo.texto(cx + 22, y + 4, rotulo, fuente, _color(evaluacion))
        y += 30
        lienzo.texto(cx, y, _por_dolar(mejor.get("Dolar_Efectivo")), _fuente("regular", 12.5), SUAVE, ancho_max=ancho)
        y += 20

        notas = []
        # La preferencia (idioma y estado) solo se nombra cuando le ganó a una
        # más barata: si además es la más barata, no hay qué explicar.
        if not candidatas.empty and mejor["Precio_Total_CLP"] > candidatas["Precio_Total_CLP"].min():
            notas.append("Preferida sobre una más barata por idioma o estado.")
        if mejor.get("Comparabilidad") not in (None, "exacta"):
            notas.append(f"Comparada con Card Kingdom: {mejor['Comparabilidad']}.")
        for nota in notas:
            y += lienzo.parrafo(cx, y, nota, _fuente("cursiva", 11.5), TENUE, ancho, 16)

    y += 6
    _etiqueta(lienzo, cx, y, "Card Kingdom")
    y += 17
    referencia = referencias_ck(resultado, partes["ck"]) or "sin precio para esta impresión"
    y += lienzo.parrafo(cx, y, referencia, _fuente("semi", 12.5), TEXTO if not partes["ck"].empty else TENUE,
                        ancho, 18)
    return max(y - y0, alto_img)


def _tabla_ofertas(
    lienzo: _Lienzo, filas: pd.DataFrame, mejor: Optional[pd.Series], y0: float,
    titulo: str, subtitulo: str, con_medida: bool, maximo: int,
) -> float:
    x, derecha = MARGEN + 16, ANCHO - MARGEN - 16
    _etiqueta(lienzo, x, y0, f"{titulo} ({len(filas)})")
    lienzo.texto(derecha, y0, subtitulo, _fuente("regular", 11), TENUE, ancla="ra")
    y = y0 + 24
    col_precio, col_tienda, col_impresion = x + 92, x + 106, x + 266
    fuente = _fuente("semi", 13.5)
    for _, o in filas.head(maximo).iterrows():
        es_mejor = (
            mejor is not None and o["Tienda"] == mejor["Tienda"]
            and o.get("URL_Oferta") == mejor.get("URL_Oferta")
            and o["Precio_Total_CLP"] == mejor["Precio_Total_CLP"]
        )
        if es_mejor:
            lienzo.caja(x - 8, y - 6, derecha + 8, y + 22, ACENTO_SUAVE, radio=8)
        precio = o["Precio_Total_CLP"] if con_medida else o["Precio_CLP"]
        color = _color(o.get("Evaluación")) if con_medida else TENUE
        lienzo.punto(x + 4, y + 8, 4, color)
        lienzo.texto(col_precio, y, _clp(precio), fuente, TEXTO, ancla="ra")
        lienzo.texto(col_tienda, y, str(o["Tienda"]), _fuente("regular", 13), TEXTO,
                     ancho_max=col_impresion - col_tienda - 8)
        ancho_medida = 0.0
        if con_medida and pd.notna(o.get("Dolar_Efectivo")):
            ancho_medida = lienzo.texto(derecha, y + 1, f"{_clp(o['Dolar_Efectivo'])}/US$1",
                                        _fuente("regular", 12), color, ancla="ra")
        lienzo.texto(col_impresion, y + 1, impresion_corta(o), _fuente("regular", 12), SUAVE,
                     ancho_max=derecha - col_impresion - ancho_medida - 8)
        y += 28
    if len(filas) > maximo:
        lienzo.texto(col_tienda, y, f"… y {len(filas) - maximo} más", _fuente("regular", 12), TENUE)
        y += 20
    return y - 8 - y0


def dibujar_busqueda(
    resultado: ResultadoBusqueda, imagen: Optional[Image.Image] = None,
    pedido_hace_min: Optional[float] = None, minutos_atraso: float = 5,
) -> bytes:
    """La respuesta del bot a una búsqueda como PNG. `imagen` es la de la carta."""
    partes = separar_ofertas(resultado)
    lienzo = _Lienzo()
    x = MARGEN
    _etiqueta(lienzo, x + 2, MARGEN, "Búsqueda", MARCA)
    y = MARGEN + 18
    y += lienzo.parrafo(x + 2, y, resultado.carta.nombre, _fuente("negrita", 22), TEXTO,
                        ANCHO - 2 * MARGEN, 30, max_lineas=2)
    lienzo.texto(x + 2, y + 2, _alcance(resultado), _fuente("regular", 13), SUAVE, ancho_max=ANCHO - 2 * MARGEN)
    y += 30

    if pedido_hace_min is not None and pedido_hace_min >= minutos_atraso:
        y = _aviso(lienzo, y, f"Pedida hace {duracion(pedido_hace_min)}: el equipo no estaba despierto.",
                   INFO, INFO_SUAVE) + 10
    for error in resultado.errores:
        y = _aviso(lienzo, y, error, MEDIO, MEDIO_SUAVE) + 10

    y = lienzo.seccion(y, lambda yy: _mejor_compra(lienzo, resultado, partes, imagen, yy)) + 12
    if not partes["candidatas"].empty:
        y = lienzo.seccion(y, lambda yy: _tabla_ofertas(
            lienzo, partes["candidatas"], resultado.mejor, yy, "Ofertas", "total con comisión y entrega",
            con_medida=True, maximo=MAXIMO_OFERTAS,
        )) + 12
    if not partes["dudosas"].empty:
        y = lienzo.seccion(y, lambda yy: _tabla_ofertas(
            lienzo, partes["dudosas"], None, yy, "Puede ser esta impresión", "sin número: abre el enlace",
            con_medida=False, maximo=MAXIMO_DUDOSAS,
        )) + 12

    pie = []
    otras = partes["otras"]
    if not otras.empty:
        de_otra = int((otras["Motivo_Descarte"] == MOTIVO_IMPRESION).sum())
        detalle = f", {de_otra} de otra impresión" if de_otra else ""
        pie.append(f"{len(otras)} oferta(s) más no compiten{detalle}.")
    fecha = resultado.benchmark_fecha.strftime("%d-%m") if resultado.benchmark_fecha else "sin pricelist"
    pie.append(f"Dólar a {con_decimales(resultado.tasa_usd_clp)} · precios de Card Kingdom del {fecha}.")
    y = _pie(lienzo, y + 2, pie)
    return lienzo.png(y + MARGEN - 4)


def duracion(minutos: float) -> str:
    if minutos < 60:
        return f"{minutos:.0f} min"
    return f"{minutos / 60:.1f} h".replace(".", ",")


# --- Bajar las imágenes de las cartas ---------------------------------------------

def bajar_imagen(url: str, transporte=None) -> Optional[Image.Image]:
    """Una imagen de Scryfall. None si no se pudo: la tarjeta se dibuja igual.

    Si Scryfall pidió esperar (429) y la URL es el respaldo que apunta a su API, no se baja:
    sería otro pedido a la API en plena pausa, desde la misma IP (`app-web.md`, Reglas #5)."""
    from src.api.rutas import imagenes as rutas_imagenes   # diferido: arrastra FastAPI

    if url.startswith(rutas_imagenes.RESPALDO) and rutas_imagenes.en_pausa():
        logger.warning("Scryfall pidió esperar: la imagen va sin carta esta vez.")
        return None
    try:
        with httpx.Client(timeout=TIEMPO_DESCARGA, follow_redirects=True,
                          headers=HEADERS_SCRYFALL, transport=transporte) as cliente:
            respuesta = cliente.get(url)
        respuesta.raise_for_status()
        imagen = Image.open(io.BytesIO(respuesta.content))
        imagen.load()
        return imagen
    except (httpx.HTTPError, OSError) as e:
        logger.warning(f"No se pudo bajar la imagen {url}: {e}")
        return None


def imagenes_de_cartas(filas: pd.DataFrame) -> Dict[str, Optional[Image.Image]]:
    """Carta -> imagen de la impresión de su oferta, por el mismo camino (y el
    mismo caché en disco) que las imágenes de la app web."""
    # Import diferido: las rutas arrastran FastAPI, y el pipeline importa las
    # alertas aunque no las mande.
    from src.api.rutas.imagenes import url_imagen

    imagenes: Dict[str, Optional[Image.Image]] = {}
    for _, fila in filas.iterrows():
        carta = fila["Carta"]
        if carta in imagenes:
            continue
        edicion = fila.get("Edicion") if isinstance(fila.get("Edicion"), str) else None
        try:
            imagenes[carta] = bajar_imagen(url_imagen(carta, edicion, "normal"))
        except Exception as e:  # noqa: BLE001 — una imagen no tumba la alerta
            logger.warning(f"No se pudo resolver la imagen de '{carta}': {e}")
            imagenes[carta] = None
    return imagenes


def imagen_de_busqueda(resultado: ResultadoBusqueda) -> Optional[Image.Image]:
    """La imagen de la carta buscada: la impresión pedida si se pidió una, si no
    la de la mejor compra, que es la que se va a comprar."""
    impresion = resultado.carta.impresion
    if impresion is not None:
        # Scryfall redirige directo a la imagen de ese set y número.
        return bajar_imagen(
            f"https://api.scryfall.com/cards/{impresion.set_code.lower()}/{impresion.numero}"
            "?format=image&version=normal"
        )
    from src.api.rutas.imagenes import url_imagen

    edicion = None
    if resultado.mejor is not None and isinstance(resultado.mejor.get("Edicion"), str):
        edicion = resultado.mejor["Edicion"]
    return bajar_imagen(url_imagen(resultado.carta.nombre, edicion, "normal"))
