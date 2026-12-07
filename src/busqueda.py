"""Búsqueda puntual: el precio de UNA carta en todas las tiendas, sin la wishlist.

Responde "¿cuánto sale esta carta hoy?" sin tener que agregarla a `dim_wishlist`
y esperar la corrida. Usa los mismos extractores, el mismo filtro estricto y la
misma analítica del Dólar Efectivo que el pipeline, pero **no escribe nada en
la base**: no abre corrida, no toca `dim_cartas` ni `fact_precios`. Lo que sí
lee es configuración (tiendas activas, tasa, condiciones comerciales y
rechazos), porque el precio que importa es el total, como en el ranking.

**El nombre alternativo es el caso que la motivó.** "Dwight Schrute, Hay King"
es la impresión SLD #2165 de `Heliod, Sun-Crowned`: un `flavor_name` de
Scryfall, no una carta propia. Las tiendas la publican de tres formas, todas
medidas el 2026-09-30:

* con el nombre de Oracle y la edición (`Heliod, Sun-Crowned [Secret Lair] -
  Inglés NM Foil #2165` en catlotus), que es lo que hacen casi todas;
* con el nombre alterno **por delante** (`Dwight Schrute, Hay King - Heliod,
  Sun-Crowned [Secret Lair Drop Series]` en paytowin), que buscando solo
  "Heliod" no aparece nunca: el filtro de Shopify se queda con el primer
  segmento del título;
* Card Kingdom lo pone en `variation`, que el extractor no lleva al título; el
  único rastro que sobrevive es la URL (`...-2165-dwight-schrute-hay-king-...`).

Por eso se consulta con **todos** los nombres de la carta —el de Oracle y los
alternos de sus impresiones, que salen de Scryfall— y, cuando se pidió una
impresión concreta, cada oferta se clasifica con lo que la tienda publica:
el nombre alterno, el código de set con el número, o la edición sola. Una
oferta de otra impresión (el Heliod de Theros) no gana el ranking ni el
benchmark, pero se muestra con su motivo, igual que en el Análisis de Mercado.

Scryfall se consulta con `requests` síncrono, como en `src/identidad_tokens.py`:
no es extracción de precios. La extracción sí es la del pipeline, asíncrona.
"""

import asyncio
import json
import re
import threading
import time
import unicodedata
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from typing import ContextManager, Dict, List, Optional, Tuple

import pandas as pd
import requests
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.analytics.dolar_efectivo import (
    CANASTA_CARTAS,
    MOTIVO_IMPRESION,
    MOTIVO_SIN_EDICION,
    TOLERANCIA_PREFERENCIA,
    aplicar_entrega_vendedores,
    calcular_benchmark_dolar_efectivo,
    cargar_elegibilidad,
    cargar_entrega_vendedores,
    marcar_elegibilidad,
)
from src.db.busquedas import guardar_busqueda
from src.db.consultas_tienda import consultas_vigentes, guardar_consultas
from src.db.entregas import entregas_por_tienda
from src.db.veredictos import clave_publicacion, veredictos_de
from src.db.tiendas import listar_tiendas, normalizar_url
from src.extractors.cardkingdom import CardKingdomExtractor
from src.extractors.factory import ExtractorFactory
from src.pipeline import ESTADOS_ACEPTADOS, IDIOMAS_ACEPTADOS, agrupar_tiendas_por_motor
from src.utils.logger import get_logger
from src.utils.parsers import normalizar_edicion, parsear_atributos_carta

logger = get_logger(__name__)

API_SCRYFALL = "https://api.scryfall.com"
CABECERAS_SCRYFALL = {"User-Agent": "mtg-price-tracker/1.0", "Accept": "application/json"}
PAUSA_SCRYFALL = 0.12
TIEMPO_LIMITE_SCRYFALL = 20

# La tienda publica la edición correcta pero no el número de coleccionista, y la
# carta tiene más de una impresión en ese set (Heliod tiene la #214 y la #2165
# en Secret Lair). Puede ser la buscada; no hay cómo saberlo sin abrir el enlace.
MOTIVO_SIN_NUMERO = "impresión sin confirmar"
# Cuánto sirve lo que trajo una tienda para una carta (`cache_consulta_tienda`, 2026-12-06).
# Con la app abierta a amigos, varios buscan la misma carta en la misma tarde: sin memoria,
# cada búsqueda salía a todas las tiendas. Seis horas acotan las visitas a una tienda por
# carta a cuatro por día, sea cual sea la cantidad de gente, y siguen siendo "el precio de
# hoy": los precios de estas tiendas se mueven de un día para otro, no de una hora a otra
# (en Shopify, 160 de 324 variantes cambiaron de precio en seis días, `tiendas.md`). Lo que
# más se mueve es el stock, y para eso el resultado dice de cuándo es.
HORAS_VIGENCIA_CONSULTA = 6
# Las filas viejas se borran al guardar: ya no sirven a nadie.
DIAS_PURGA_CONSULTAS = 2
# Card Kingdom de a uno dentro del proceso: ver `extraer_con_cache`.
_cerrojo_benchmark = threading.Lock()

# Abriste el enlace y dijiste que no es (`dim_oferta_impresion`).
MOTIVO_NO_ES_SEGUN_TU = "otra impresión (según tú)"


class CartaNoEncontrada(LookupError):
    """Scryfall no conoce el nombre buscado, ni con búsqueda aproximada."""


@dataclass(frozen=True)
class ImpresionBuscada:
    """La impresión concreta que se pidió, con lo que la delata en una tienda."""
    set_code: str
    set_nombre: str
    numero: str
    nombre_alterno: Optional[str] = None


@dataclass
class CartaResuelta:
    """Qué carta es, con qué nombres se la busca y, si aplica, qué impresión."""
    nombre: str
    # Los `flavor_name` de las impresiones de la carta ("Dwight Schrute, Hay
    # King"). Alguna tienda titula con ellos por delante, así que se buscan.
    nombres_alternos: List[str] = field(default_factory=list)
    # Solo cuando se pidió por el nombre alterno: buscar "Heliod" a secas es
    # querer cualquier Heliod, y ahí compiten todas las impresiones por precio.
    impresion: Optional[ImpresionBuscada] = None
    # Números de coleccionista de la carta en el set de la impresión buscada,
    # sin el suyo: un "SLD-214" es Heliod en Secret Lair, pero no Dwight.
    otros_numeros: Tuple[str, ...] = ()

    @property
    def consultas(self) -> List[str]:
        """Nombres con los que se sale a las tiendas, sin repetir."""
        vistos: List[str] = []
        for nombre in [self.nombre, *self.nombres_alternos]:
            if nombre and nombre not in vistos:
                vistos.append(nombre)
        return vistos


@dataclass
class Extraccion:
    """Lo que trajeron las tiendas, crudo. Es la parte cara (red) de la
    búsqueda: el dashboard la guarda y vuelve a medir sin salir de nuevo cuando
    cambia un veredicto o un parámetro."""
    registros: List[Dict]
    errores: List[str] = field(default_factory=list)
    benchmark_fecha: Optional[date] = None
    # Tiendas (URL normalizada) que no respondieron completas: un motor que reventó, un fallo
    # definitivo, un abandono. No van a la memoria de la búsqueda.
    incompletas: List[str] = field(default_factory=list)
    # De cuándo es lo más viejo que se usó y de cuántas tiendas salió de la memoria
    # (`extraer_con_cache`). Sin memoria, la consulta es de ahora y ninguna salió de ahí.
    consultada_utc: Optional[datetime] = None
    tiendas_en_memoria: int = 0


@dataclass
class ResultadoBusqueda:
    carta: CartaResuelta
    # Todas las ofertas aceptadas (EN/ES, NM/LP), con `Elegible`,
    # `Motivo_Descarte` y, en las elegibles, su Dólar Efectivo.
    ofertas: pd.DataFrame
    # La que ganaría en el ranking (precio total + preferencia de compra), con su
    # benchmark. None si ninguna oferta local elegible.
    mejor: Optional[pd.Series]
    tasa_usd_clp: float
    benchmark_fecha: Optional[date] = None
    descartadas_idioma_estado: int = 0
    # Motores que reventaron (por ejemplo Card Kingdom sin pricelist): la
    # búsqueda sigue con el resto en vez de perderlo todo.
    errores: List[str] = field(default_factory=list)
    # De cuándo son los precios, si alguna tienda salió de la memoria (`extraer_con_cache`).
    consultada_utc: Optional[datetime] = None
    tiendas_en_memoria: int = 0


# --- Scryfall ----------------------------------------------------------------

def _plano(texto: Optional[str]) -> str:
    """Minúsculas, sin acentos ni separadores: "Dwight Schrute, Hay King" ->
    "dwightschrutehayking". Así calza tanto en un título como en el slug de una
    URL (`...-dwight-schrute-hay-king-foil`)."""
    sin_acentos = unicodedata.normalize("NFKD", texto or "")
    sin_acentos = "".join(c for c in sin_acentos if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", sin_acentos.lower())


def _pedir(sesion: requests.Session, ruta: str, params: dict) -> Optional[dict]:
    """GET a Scryfall con pausa de cortesía. None si responde 404."""
    respuesta = sesion.get(f"{API_SCRYFALL}{ruta}", params=params, timeout=TIEMPO_LIMITE_SCRYFALL)
    time.sleep(PAUSA_SCRYFALL)
    if respuesta.status_code == 404:
        return None
    respuesta.raise_for_status()
    return respuesta.json()


def _impresiones(sesion: requests.Session, carta: dict) -> List[dict]:
    """Todas las impresiones de la carta, por su `oracle_id` (o por nombre exacto
    si la carta no lo trae arriba, como las reversibles)."""
    oracle_id = carta.get("oracle_id")
    consulta = f"oracleid:{oracle_id}" if oracle_id else f'!"{carta["name"]}"'
    impresiones: List[dict] = []
    pagina = _pedir(sesion, "/cards/search", {"q": consulta, "unique": "prints"})
    while pagina:
        impresiones.extend(pagina.get("data", []))
        if not pagina.get("has_more"):
            break
        respuesta = sesion.get(pagina["next_page"], timeout=TIEMPO_LIMITE_SCRYFALL)
        time.sleep(PAUSA_SCRYFALL)
        respuesta.raise_for_status()
        pagina = respuesta.json()
    return impresiones


def resolver_carta(nombre: str, sesion: Optional[requests.Session] = None) -> CartaResuelta:
    """Quién es `nombre` según Scryfall, con todos los nombres con que se busca.

    La búsqueda aproximada (`fuzzy`) acepta tanto el nombre de Oracle como el
    alterno, y con el alterno devuelve justo esa impresión con su
    `flavor_name`: así se sabe que se pidió "Dwight" y no cualquier Heliod.
    """
    sesion = sesion or requests.Session()
    sesion.headers.update(CABECERAS_SCRYFALL)

    carta = _pedir(sesion, "/cards/named", {"fuzzy": nombre})
    if carta is None:
        raise CartaNoEncontrada(f"Scryfall no conoce ninguna carta llamada '{nombre}'.")

    impresiones = _impresiones(sesion, carta)
    return carta_desde_scryfall(nombre, carta, impresiones)


def carta_desde_scryfall(pedido: str, carta: dict, impresiones: List[dict]) -> CartaResuelta:
    """Arma la `CartaResuelta` con las respuestas de Scryfall. Pura, para probarla."""
    nombre = carta["name"]
    alternos: List[str] = []
    for impresion in impresiones:
        alterno = impresion.get("flavor_name")
        if alterno and alterno not in alternos:
            alternos.append(alterno)

    # Se pidió una impresión si lo tipeado se parece más al nombre alterno que
    # al de Oracle. `fuzzy` ya tolera errores, así que la comparación es plana.
    alterno = carta.get("flavor_name")
    pidio_alterno = bool(alterno) and _plano(pedido) != _plano(nombre) and (
        _plano(pedido) == _plano(alterno) or _plano(nombre) not in _plano(pedido)
    )
    if not pidio_alterno:
        return CartaResuelta(nombre=nombre, nombres_alternos=alternos)

    impresion = ImpresionBuscada(
        set_code=carta.get("set", ""),
        set_nombre=carta.get("set_name", ""),
        numero=str(carta.get("collector_number", "")),
        nombre_alterno=alterno,
    )
    otros = tuple(
        str(i.get("collector_number"))
        for i in impresiones
        if i.get("set") == impresion.set_code
        and str(i.get("collector_number")) != impresion.numero
    )
    return CartaResuelta(
        nombre=nombre, nombres_alternos=alternos, impresion=impresion, otros_numeros=otros
    )


# --- Qué impresión es cada oferta ------------------------------------------------

def _edicion_calza(edicion: Optional[str], impresion: ImpresionBuscada) -> bool:
    """Si la edición que publicó la tienda es el set de la impresión.

    Cada tienda nombra Secret Lair distinto: "SLD" (marketplace), "Secret Lair"
    (Card Kingdom, catlotus), "Secret Lair Drop" (cardnexus) y "Secret Lair Drop
    Series" (paytowin), contra el "Secret Lair Drop" de Scryfall. Por eso se
    acepta que una contenga a la otra como prefijo. Aflojar acá es seguro: la
    edición sola nunca confirma la impresión, solo la deja "sin confirmar".
    """
    propia = normalizar_edicion(edicion)
    if not propia:
        return False
    if propia == normalizar_edicion(impresion.set_code):
        return True
    del_set = normalizar_edicion(impresion.set_nombre)
    return bool(del_set) and (propia.startswith(del_set) or del_set.startswith(propia))


def _menciona_numero(texto: str, numero: str, set_code: str, con_set: bool) -> bool:
    """Si `texto` declara ese número de coleccionista.

    `con_set` exige el código del set pegado al número ("SLD-2165", "sld 2165"),
    que es inequívoco; sin él vale el número suelto ("#2165", "-2165-"), que
    solo se usa cuando la edición ya calzó.
    """
    numero = re.escape(numero.lstrip("0") or "0")
    if con_set:
        patron = rf"(?<![a-z0-9]){re.escape(set_code.lower())}[\s\-_/#]*0*{numero}(?![0-9])"
    else:
        patron = rf"(?<![0-9a-z])#?0*{numero}(?![0-9])"
    return re.search(patron, texto.lower()) is not None


def clasificar_impresion(
    titulo: str, edicion: Optional[str], url: Optional[str], carta: CartaResuelta
) -> str:
    """Motivo por el que la oferta NO es la impresión buscada; "" si lo es.

    En orden de qué tan fuerte es la evidencia:
      1. el nombre alterno de la impresión en el título o en la URL;
      2. otro nombre alterno de la misma carta -> otra impresión;
      3. código de set + número ("SLD-2165"), o la edición más el número;
      4. código de set + otro número de la carta en ese set ("sld-214");
      5. la edición sin número -> sin confirmar; sin edición -> sin declarar.
    """
    impresion = carta.impresion
    if impresion is None:
        return ""

    texto = f"{titulo or ''} {url or ''}"
    plano = _plano(texto)
    if impresion.nombre_alterno and _plano(impresion.nombre_alterno) in plano:
        return ""
    for otro in carta.nombres_alternos:
        if otro != impresion.nombre_alterno and _plano(otro) in plano:
            return MOTIVO_IMPRESION

    del_set = _edicion_calza(edicion, impresion)
    if _menciona_numero(texto, impresion.numero, impresion.set_code, con_set=not del_set):
        return ""
    if any(
        _menciona_numero(texto, otro, impresion.set_code, con_set=not del_set)
        for otro in carta.otros_numeros
    ):
        return MOTIVO_IMPRESION
    if del_set:
        return MOTIVO_SIN_NUMERO
    return MOTIVO_SIN_EDICION if not (edicion or "").strip() else MOTIVO_IMPRESION


# --- Extracción y armado -----------------------------------------------------------

async def _extraer(
    motores: Dict[str, Dict], consultas: List[str]
) -> Tuple[List[Dict], List[str]]:
    """Corre los motores en paralelo, como el pipeline, pero sin que uno caído
    se lleve a los demás: Card Kingdom sin pricelist levanta
    `BenchmarkNoDisponible`, y para una consulta suelta eso deja la búsqueda sin
    benchmark, no sin precios."""
    nombres = list(motores)
    resultados = await asyncio.gather(
        *(motores[n]["instancia"].extraer_precios_batch(motores[n]["urls"], consultas) for n in nombres),
        return_exceptions=True,
    )
    filas: List[Dict] = []
    errores: List[str] = []
    for nombre, resultado in zip(nombres, resultados):
        if isinstance(resultado, BaseException):
            logger.error(f"El motor {nombre} falló en la búsqueda puntual: {resultado}")
            errores.append(f"{nombre}: {resultado}")
        else:
            filas.extend(resultado)
    return filas, errores


def condiciones_tiendas(session: Session, persona: Optional[str] = None) -> pd.DataFrame:
    """Comisión, descuento y la entrega de cada tienda para `persona`, por nombre.

    Son las mismas columnas que trae la consulta del snapshot vigente, con el
    mismo criterio de modalidad (`entrega_de`): así `calcular_precio_total`
    da exactamente el total que daría el ranking a esa persona.
    """
    filas = []
    entregas = entregas_por_tienda(session, persona)
    for tienda in listar_tiendas(session):
        entrega = entregas.get(tienda.id)
        filas.append({
            "Tienda": tienda.nombre,
            "_url": normalizar_url(tienda.url_base),
            "Comision_Pct": tienda.comision_pct,
            "Descuento_Pct": tienda.descuento_pct,
            "Descuento_Nota": tienda.descuento_nota,
            "Modalidad_Entrega": entrega.modalidad if entrega else None,
            "Costo_Entrega": float(entrega.costo or 0) if entrega else 0.0,
            "Entrega_Gratis_Desde": entrega.gratis_desde if entrega else None,
            "Plazo_Dias": entrega.plazo_dias if entrega else None,
            "Comuna": entrega.comuna if entrega else None,
        })
    return pd.DataFrame(filas)


def armar_ofertas(
    registros: List[Dict], carta: CartaResuelta, condiciones: pd.DataFrame
) -> Tuple[pd.DataFrame, int]:
    """Del resultado crudo de los extractores al formato del snapshot vigente.

    Aplica el mismo filtro de idioma y estado que la carga del pipeline, y
    junta lo que dos consultas trajeron dos veces (la misma publicación vista
    buscando "Heliod" y buscando "Dwight"). Devuelve también cuántas se
    descartaron por idioma/estado.
    """
    nombre_por_url = dict(zip(condiciones["_url"], condiciones["Tienda"])) if not condiciones.empty else {}
    filas = []
    descartadas = 0
    for registro in registros:
        atributos = parsear_atributos_carta(registro["titulo_tienda"])
        if atributos["estado"] not in ESTADOS_ACEPTADOS or atributos["idioma"] not in IDIOMAS_ACEPTADOS:
            descartadas += 1
            continue
        url_tienda = normalizar_url(registro["tienda_url"])
        filas.append({
            "Carta": carta.nombre,
            "Tienda": nombre_por_url.get(url_tienda, url_tienda.split("//")[-1].replace("www.", "")),
            "Titulo": registro["titulo_tienda"],
            "Edicion": atributos["edicion"],
            "Acabado": atributos["acabado"],
            "Idioma": atributos["idioma"],
            "Estado": atributos["estado"],
            "Variantes": atributos["variantes"],
            "Precio_CLP": float(registro["precio_clp"]),
            "Stock": registro.get("stock"),
            "URL_Oferta": registro.get("url_oferta"),
            "Consulta": registro["carta_nombre"],
            "Clave": clave_publicacion(registro.get("url_oferta"), registro["titulo_tienda"]),
        })

    df = pd.DataFrame(filas)
    if df.empty:
        return df, descartadas

    df = df.drop_duplicates(subset=["Tienda", "Titulo", "Precio_CLP", "URL_Oferta"])
    columnas = [c for c in condiciones.columns if c != "_url"]
    df = df.merge(condiciones[columnas], on="Tienda", how="left")
    return df, descartadas


def marcar_impresion(
    df: pd.DataFrame,
    carta: CartaResuelta,
    veredictos: Optional[Dict[Tuple[str, str], bool]] = None,
) -> pd.DataFrame:
    """Deja fuera del ranking las ofertas que no son la impresión buscada.

    Agrega `Veredicto` (True/False si lo anotaste, None si no) y, donde lo hay,
    manda sobre la clasificación automática en las dos direcciones: abrir el
    enlace es mejor evidencia que cualquier cosa que se lea del título.

    Va encima de `marcar_elegibilidad` (que ya aplicó los rechazos a mano): una
    oferta rechazada sigue rechazada aunque sea la impresión correcta.
    """
    resultado = df.copy()
    resultado["Veredicto"] = None
    if resultado.empty or carta.impresion is None:
        return resultado

    veredictos = veredictos or {}
    for indice, fila in resultado.iterrows():
        veredicto = veredictos.get((fila["Tienda"], fila["Clave"]))
        resultado.at[indice, "Veredicto"] = veredicto
        if not fila["Elegible"]:
            continue
        if veredicto is True:
            motivo = ""
        elif veredicto is False:
            motivo = MOTIVO_NO_ES_SEGUN_TU
        else:
            motivo = clasificar_impresion(fila["Titulo"], fila["Edicion"], fila["URL_Oferta"], carta)
        if motivo:
            resultado.loc[indice, ["Elegible", "Motivo_Descarte"]] = [False, motivo]
    return resultado


# Lo que `calcular_benchmark_dolar_efectivo` agrega a cada oferta y se muestra.
COLUMNAS_MEDIDA = ("Precio_Total_CLP", "CK_USD", "Dolar_Efectivo", "Evaluación", "Comparabilidad")


def dolar_efectivo_por_oferta(
    df: pd.DataFrame, tasa_usd_clp: float, canasta: int, tolerancia: float
) -> pd.DataFrame:
    """El Dólar Efectivo de CADA oferta local elegible, no solo de la ganadora.

    El ranking calcula uno por carta; acá interesa compararlas entre sí. Se
    llama a `calcular_benchmark_dolar_efectivo` con una oferta local por vez y
    todo Card Kingdom, así la cuenta sigue siendo la de la fuente única
    (Reglas #4) y no una copia de la fórmula.
    """
    resultado = df.copy()
    for columna in COLUMNAS_MEDIDA:
        resultado[columna] = None
    if resultado.empty:
        return resultado

    es_ck = df["Tienda"].str.contains("cardkingdom", case=False)
    df_ck = df[es_ck]
    for indice in df.index[~es_ck & df["Elegible"].astype(bool)]:
        medida = calcular_benchmark_dolar_efectivo(
            pd.concat([df.loc[[indice]], df_ck]), tasa_usd_clp, canasta=canasta, tolerancia=tolerancia
        )
        if not medida.empty:
            for columna in COLUMNAS_MEDIDA:
                resultado.at[indice, columna] = medida.iloc[0][columna]
    # Numéricas de verdad: arrancaron en None (object) y una tabla de Streamlit
    # no formatea como número una columna `object`.
    for columna in ("Precio_Total_CLP", "CK_USD", "Dolar_Efectivo"):
        resultado[columna] = pd.to_numeric(resultado[columna], errors="coerce")
    return resultado


def extraer(carta: CartaResuelta, tiendas: List[str], tasa_usd_clp: float) -> Extraccion:
    """Sale a las tiendas con todos los nombres de la carta. La parte de red.

    Corre su propio bucle de eventos (`asyncio.run`): quien la llame desde un
    hilo que ya tiene uno —el dashboard— tiene que hacerlo desde otro hilo.
    """
    inicio = datetime.now(timezone.utc)
    motores = agrupar_tiendas_por_motor(tiendas, tasa_usd_clp)
    registros, errores = asyncio.run(_extraer(motores, carta.consultas))
    benchmark_fecha = next(
        (m["instancia"].pricelist_fecha for m in motores.values()
         if isinstance(m["instancia"], CardKingdomExtractor)),
        None,
    )
    caidos = {e.split(":", 1)[0] for e in errores}
    incompletas = [
        normalizar_url(url) for nombre, motor in motores.items() for url in motor["urls"]
        if nombre in caidos or motor["instancia"].quedo_incompleta(url)
    ]
    # Una tienda sin extractor no respondió nada: tampoco cuenta como "sin stock".
    con_motor = {normalizar_url(u) for m in motores.values() for u in m["urls"]}
    incompletas += [normalizar_url(u) for u in tiendas if normalizar_url(u) not in con_motor]
    return Extraccion(registros, errores, benchmark_fecha, incompletas, consultada_utc=inicio)


def _es_benchmark(url: str) -> bool:
    """Card Kingdom no sale a la red en la búsqueda (índice en RAM del pricelist): no pasa por la memoria."""
    return isinstance(ExtractorFactory.obtener_extractor(url, 1.0), CardKingdomExtractor)


def _solo_de(extraccion: Extraccion, tiendas: set) -> List[dict]:
    """Lo de las tiendas que se preguntaron: lo de las demás ya viene de la memoria."""
    return [r for r in extraccion.registros if normalizar_url(r["tienda_url"]) in tiendas]


def extraer_con_cache(
    carta: CartaResuelta,
    tiendas: List[str],
    tasa_usd_clp: float,
    engine: Engine,
    cerrojo: Optional[ContextManager] = None,
    forzar: bool = False,
    ahora: Optional[datetime] = None,
) -> Extraccion:
    """Como `extraer`, pero cada tienda que ya respondió por esta carta hace menos de
    `HORAS_VIGENCIA_CONSULTA` se toma de la memoria (`cache_consulta_tienda`) y no se le pregunta.

    `cerrojo` es la fila hacia las tiendas de quien llama (la app web): se toma solo si hay que
    salir a la red, y adentro se vuelve a mirar la memoria, porque la búsqueda de adelante pudo
    ser de la misma carta. Así dos personas que buscan lo mismo le preguntan una sola vez a cada
    tienda. Card Kingdom no sale a la red y se resuelve siempre al momento. `forzar` ignora la
    memoria (el administrador que quiere el stock de este minuto).
    """
    urls = {normalizar_url(u): u for u in tiendas}
    benchmark = [u for u in tiendas if _es_benchmark(u)]
    de_red = [n for n, u in urls.items() if u not in benchmark]

    def _memoria() -> Dict[str, Tuple[datetime, List[dict]]]:
        if forzar or not de_red:
            return {}
        desde = (ahora or datetime.now(timezone.utc)) - timedelta(hours=HORAS_VIGENCIA_CONSULTA)
        with Session(engine) as session:
            return consultas_vigentes(session, carta.nombre, carta.consultas, de_red, desde)

    memoria = _memoria()
    red = Extraccion([])
    if not all(n in memoria for n in de_red):
        with cerrojo or nullcontext():
            memoria = _memoria()   # la búsqueda de adelante pudo traer esta misma carta
            faltan = [urls[n] for n in de_red if n not in memoria]
            if faltan:
                red = extraer(carta, faltan, tasa_usd_clp)
                red = replace(red, registros=_solo_de(red, {normalizar_url(u) for u in faltan}))
                # Dentro del turno: la que espera detrás mira la memoria apenas se suelta.
                _guardar_memoria(carta, engine, red, [normalizar_url(u) for u in faltan])
    # Card Kingdom no sale a la red, pero cada instancia carga el pricelist (~65 MB) y, si
    # venció, lo baja: de a uno, aparte de la fila, para no hacer esperar a quien sale de la memoria.
    ck = Extraccion([])
    if benchmark:
        with _cerrojo_benchmark:
            ck = extraer(carta, benchmark, tasa_usd_clp)
        ck = replace(ck, registros=_solo_de(ck, {normalizar_url(u) for u in benchmark}))

    registros = [r for _, (_, filas) in sorted(memoria.items()) for r in filas] + red.registros + ck.registros
    marcas = [m for m, _ in memoria.values()] + [e.consultada_utc for e in (red, ck) if e.consultada_utc]
    return Extraccion(
        registros, red.errores + ck.errores, ck.benchmark_fecha, red.incompletas + ck.incompletas,
        consultada_utc=min(marcas) if marcas else datetime.now(timezone.utc),
        tiendas_en_memoria=len(memoria),
    )


def _guardar_memoria(carta: CartaResuelta, engine: Engine, extraccion: Extraccion, preguntadas: List[str]) -> None:
    """Deja en la memoria lo que cada tienda respondió completo. Un fallo al guardar no tumba la búsqueda."""
    nuevas = {
        n: [r for r in extraccion.registros if normalizar_url(r["tienda_url"]) == n]
        for n in preguntadas if n not in extraccion.incompletas
    }
    if not nuevas:
        return
    try:
        marca = extraccion.consultada_utc or datetime.now(timezone.utc)
        with Session(engine) as session:
            guardar_consultas(
                session, carta.nombre, carta.consultas, nuevas, marca,
                purgar_antes=marca - timedelta(days=DIAS_PURGA_CONSULTAS),
            )
    except Exception as e:  # La memoria es un extra: si no se guarda, la búsqueda igual sirve.
        logger.error(f"No se pudo guardar la memoria de '{carta.nombre}': {e}", exc_info=True)

def medir(
    carta: CartaResuelta,
    extraccion: Extraccion,
    tasa_usd_clp: float,
    engine: Engine,
    canasta: int = CANASTA_CARTAS,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
    persona: Optional[str] = None,
) -> ResultadoBusqueda:
    """Mide lo extraído como lo mediría el ranking. Local y rápido: solo lee
    configuración (condiciones, rechazos, veredictos) y no escribe nada.

    La entrega, los rechazos y los veredictos son los de `persona` (2026-12-07); sin ella, los
    del administrador (el bot, el historial)."""
    with Session(engine) as session:
        condiciones = condiciones_tiendas(session, persona)
        veredictos = (
            veredictos_de(session, carta.nombre, carta.impresion.set_code, carta.impresion.numero, persona)
            if carta.impresion else {}
        )
    df, descartadas = armar_ofertas(extraccion.registros, carta, condiciones)
    if df.empty:
        return ResultadoBusqueda(
            carta, df, None, tasa_usd_clp, extraccion.benchmark_fecha, descartadas,
            list(extraccion.errores), extraccion.consultada_utc, extraccion.tiendas_en_memoria,
        )

    df = aplicar_entrega_vendedores(df, cargar_entrega_vendedores(engine))
    # Los rechazos a mano se respetan si la carta alguna vez estuvo en la
    # wishlist; las impresiones de token no aplican (esto es una carta suelta).
    _, excluidas, _ = cargar_elegibilidad(engine, persona)
    df = marcar_elegibilidad(df, excluidas=excluidas)
    df = marcar_impresion(df, carta, veredictos)

    ganadora = calcular_benchmark_dolar_efectivo(
        df, tasa_usd_clp, canasta=canasta, tolerancia=tolerancia
    )
    mejor = ganadora.iloc[0] if not ganadora.empty else None
    ofertas = dolar_efectivo_por_oferta(df, tasa_usd_clp, canasta, tolerancia)
    return ResultadoBusqueda(
        carta, ofertas, mejor, tasa_usd_clp, extraccion.benchmark_fecha, descartadas,
        list(extraccion.errores), extraccion.consultada_utc, extraccion.tiendas_en_memoria,
    )


def buscar_carta(
    carta: CartaResuelta,
    tiendas: List[str],
    tasa_usd_clp: float,
    engine: Engine,
    canasta: int = CANASTA_CARTAS,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
) -> ResultadoBusqueda:
    """Busca la carta en `tiendas` y la mide como la mediría el ranking.

    No escribe en la base. Por eso tampoco toma el cerrojo de corridas
    (`dim_ejecucion`): convive con una corrida en curso, a costa de sumarle a
    cada tienda unas pocas peticiones más con su pausa de cortesía.
    """
    return medir(
        carta, extraer(carta, tiendas, tasa_usd_clp), tasa_usd_clp, engine, canasta, tolerancia
    )


# --- Historial ---------------------------------------------------------------
# Cada búsqueda queda en `fact_busqueda` con su fecha y la extracción cruda, para
# comparar una búsqueda vieja con una reciente. Se guarda lo crudo y no solo el
# resultado: medir las dos con la configuración de hoy compara el mercado de
# entonces con el de ahora con la misma vara.

def carta_a_dict(carta: CartaResuelta) -> dict:
    impresion = carta.impresion
    return {
        "nombre": carta.nombre,
        "nombres_alternos": list(carta.nombres_alternos),
        "otros_numeros": list(carta.otros_numeros),
        "impresion": None if impresion is None else {
            "set_code": impresion.set_code, "set_nombre": impresion.set_nombre,
            "numero": impresion.numero, "nombre_alterno": impresion.nombre_alterno,
        },
    }


def carta_desde_dict(datos: dict) -> CartaResuelta:
    impresion = datos.get("impresion")
    return CartaResuelta(
        nombre=datos["nombre"],
        nombres_alternos=list(datos.get("nombres_alternos") or []),
        impresion=ImpresionBuscada(**impresion) if impresion else None,
        otros_numeros=tuple(datos.get("otros_numeros") or ()),
    )


def registrar_busqueda(
    session: Session,
    id_busqueda: str,
    origen: str,
    pedido: str,
    carta: CartaResuelta,
    tasa_usd_clp: float,
    tiendas: int,
    inicio: datetime,
    extraccion: Optional[Extraccion] = None,
    resultado: Optional[ResultadoBusqueda] = None,
    error: Optional[str] = None,
) -> None:
    """Guarda la búsqueda en el historial. Sin `extraccion`, queda como fallida.

    El resumen (`mejor_*`) es el de `resultado`, medido en ese momento: sirve
    para listar el historial sin volver a medir cada fila.
    """
    mejor = resultado.mejor if resultado is not None else None
    ofertas = resultado.ofertas if resultado is not None else pd.DataFrame()
    elegibles = int(ofertas["Elegible"].astype(bool).sum()) if "Elegible" in ofertas.columns else None
    impresion = carta.impresion

    def _flotante(valor) -> Optional[float]:
        return None if valor is None or pd.isna(valor) else float(valor)

    guardar_busqueda(
        session,
        id=id_busqueda,
        creada_utc=inicio,
        terminada_utc=datetime.now(timezone.utc),
        origen=origen,
        pedido=pedido,
        carta_nombre=carta.nombre,
        set_code=impresion.set_code if impresion else None,
        numero=impresion.numero if impresion else None,
        carta_json=json.dumps(carta_a_dict(carta), ensure_ascii=False),
        tiendas=tiendas,
        tasa_usd_clp=float(tasa_usd_clp),
        benchmark_fecha=extraccion.benchmark_fecha if extraccion else None,
        estado="fallida" if extraccion is None else "ok",
        error=error,
        registros_json=json.dumps(extraccion.registros, ensure_ascii=False, default=str) if extraccion else None,
        errores_json=json.dumps(extraccion.errores, ensure_ascii=False) if extraccion else None,
        mejor_tienda=mejor.get("Tienda") if mejor is not None else None,
        mejor_precio_total=_flotante(mejor.get("Precio_Total_CLP")) if mejor is not None else None,
        mejor_dolar_efectivo=_flotante(mejor.get("Dolar_Efectivo")) if mejor is not None else None,
        ofertas=elegibles,
    )


def restaurar_busqueda(fila) -> Tuple[CartaResuelta, Optional[Extraccion]]:
    """La carta y la extracción de una fila de `fact_busqueda`, listas para `medir`."""
    carta = carta_desde_dict(json.loads(fila.carta_json))
    if fila.registros_json is None:
        return carta, None
    extraccion = Extraccion(
        registros=json.loads(fila.registros_json),
        errores=json.loads(fila.errores_json or "[]"),
        benchmark_fecha=fila.benchmark_fecha,
    )
    return carta, extraccion
