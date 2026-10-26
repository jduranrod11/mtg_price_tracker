"""
Las listas en venta de WhatsApp contra la wishlist y contra las tiendas.

Es analítica **aparte** del ranking (decisión del usuario, 2026-10-25): una
oferta de WhatsApp no entra a `fact_precios` ni compite en el carrito, porque
es de otra naturaleza —se coordina por mensaje, se entrega en el metro, la
copia no declara idioma ni estado— y porque su precio no es por carta sino un
factor sobre Card Kingdom. Lo que hace este módulo es ponerla al lado:

* **Precio** de una carta = factor × precio de CK de esa impresión, el que trae
  la propia lista (`src/listas_venta.py`). Un factor de 750 **es** un Dólar
  Efectivo de 750, medido contra el CK que mira el vendedor.
* **Comparación** con la mejor oferta de las tiendas para esa carta, la del
  ranking con los supuestos por defecto (`mejores_de_tiendas`).
* **Frescura**: cuándo se publicó la lista por última vez. Una lista que nadie
  republica en `DIAS_VIGENCIA` deja de mostrarse: lo más probable es que ya no
  esté (los vendedores activos republican casi a diario).
* **Mazos y lotes completos**, que se venden enteros y van en su propia lista.
* **El recordatorio de exportar** (`estado_exportaciones`): los grupos tienen
  mensajes temporales de 7 días, así que lo publicado después de una
  importación se pierde si la siguiente tarda más que eso.

El cruce con la wishlist usa la misma normalización que el filtro estricto de
los extractores (igualdad exacta, nunca subcadena; una carta doble calza por su
nombre completo o por su primera cara). Los tokens de la wishlist no calzan:
las listas los nombran sin la marca " Token" y por ahora no se buscan acá.
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import pandas as pd
from sqlalchemy.engine import Engine

from src.analytics.dolar_efectivo import calcular_benchmark_dolar_efectivo, solo_activas
from src.extractors.base import BaseExtractor

# Una lista que no se republica en este plazo deja de considerarse en venta.
# Es el mismo plazo de los mensajes temporales de los grupos medidos.
DIAS_VIGENCIA = 7
# Los grupos borran los mensajes a los 7 días; se avisa antes, para tener margen.
DIAS_MENSAJES_TEMPORALES = 7
DIAS_AVISO_EXPORTAR = 4

TIPO_CARTAS = "cartas"
TIPO_MAZO = "mazo"

QUERY_LISTAS = """
SELECT l.id AS Lista_ID, l.url AS URL, l.fuente AS Fuente, g.nombre AS Grupo, l.autor AS Autor,
       l.tipo AS Tipo, l.factor_ck AS Factor_CK, l.precio_clp AS Precio_Lote_CLP, l.texto AS Texto,
       l.primera_vez_utc AS Primera_Vez, l.ultima_vez_utc AS Ultima_Vez, l.nombre AS Nombre,
       l.descargada_utc AS Descargada, l.error AS Error
FROM dim_lista_venta l
JOIN dim_grupo_whatsapp g ON g.id = l.grupo_id
"""

QUERY_CARTAS = """
SELECT c.lista_id AS Lista_ID, c.carta_nombre AS Nombre_Lista, c.set_code AS Set_Code,
       c.numero AS Numero, c.foil AS Foil, c.cantidad AS Cantidad, c.ck_usd AS CK_USD
FROM fact_carta_lista_venta c
"""

QUERY_GRUPOS = """
SELECT nombre AS Grupo, importado_utc AS Importado, ultimo_mensaje_utc AS Ultimo_Mensaje, mensajes AS Mensajes
FROM dim_grupo_whatsapp ORDER BY nombre
"""

_FECHAS_LISTA = ("Primera_Vez", "Ultima_Vez", "Descargada")


def _a_utc(serie: pd.Series) -> pd.Series:
    """SQLite devuelve las marcas sin zona (o como texto): son UTC por construcción."""
    return pd.to_datetime(serie, utc=True, format="mixed")


def _normalizar(nombre: str) -> str:
    return BaseExtractor._normalizar_nombre(nombre)


def cargar_listas(engine: Engine, ahora: Optional[datetime] = None, dias: int = DIAS_VIGENCIA) -> pd.DataFrame:
    """Las listas en venta publicadas en los últimos `dias`, con su grupo."""
    df = pd.read_sql_query(QUERY_LISTAS, engine)
    for columna in _FECHAS_LISTA:
        df[columna] = _a_utc(df[columna])
    ahora = ahora or datetime.now(timezone.utc)
    return df[df["Ultima_Vez"] >= pd.Timestamp(ahora - timedelta(days=dias))].reset_index(drop=True)


def cargar_cartas(engine: Engine, listas: pd.DataFrame) -> pd.DataFrame:
    """Las cartas de esas listas, cada una con los datos de su lista."""
    cartas = pd.read_sql_query(QUERY_CARTAS, engine)
    cartas["Foil"] = cartas["Foil"].astype(bool)
    return cartas.merge(listas, on="Lista_ID", how="inner")


def indice_wishlist(wishlist: Dict[str, Optional[str]]) -> Dict[str, str]:
    """Nombre normalizado -> nombre de la wishlist."""
    return {_normalizar(nombre): nombre for nombre in wishlist}


def carta_de_wishlist(nombre_lista: str, indice: Dict[str, str]) -> Optional[str]:
    """La carta de la wishlist que es `nombre_lista`, con la regla del filtro estricto:
    el nombre completo o la primera cara de una doble, nunca la segunda."""
    completo = _normalizar(nombre_lista)
    if completo in indice:
        return indice[completo]
    primera = _normalizar(nombre_lista.split(" // ")[0])
    return indice.get(primera)


def ofertas_en_venta(cartas: pd.DataFrame, wishlist: Dict[str, Optional[str]]) -> pd.DataFrame:
    """Todas las cartas sueltas en venta, con su precio estimado y si están en la wishlist.

    `Precio_CLP` es factor × CK de la impresión; queda vacío si el mensaje no
    dijo el factor o la lista no trae el precio de CK (la oferta igual se muestra:
    saber que la carta está en venta ya sirve). `Carta` es el nombre de la
    wishlist cuando calza (así se cruza con las tiendas) y el de la lista si no.
    """
    columnas = list(cartas.columns) + ["Carta", "En_Wishlist", "Mazo", "Precio_CLP"]
    if cartas.empty:
        return pd.DataFrame(columns=columnas)
    indice = indice_wishlist(wishlist)
    sueltas = cartas[cartas["Tipo"] == TIPO_CARTAS].copy()
    de_wishlist = sueltas["Nombre_Lista"].map(lambda n: carta_de_wishlist(n, indice))
    sueltas["En_Wishlist"] = de_wishlist.notna()
    sueltas["Carta"] = de_wishlist.fillna(sueltas["Nombre_Lista"])
    sueltas["Mazo"] = de_wishlist.map(wishlist)
    sueltas["Precio_CLP"] = (sueltas["Factor_CK"] * sueltas["CK_USD"]).round()
    return sueltas.sort_values(["Carta", "Precio_CLP"], na_position="last").reset_index(drop=True)


def ofertas_de_wishlist(cartas: pd.DataFrame, wishlist: Dict[str, Optional[str]]) -> pd.DataFrame:
    """Las cartas sueltas en venta que están en la wishlist (`ofertas_en_venta` filtrada)."""
    todas = ofertas_en_venta(cartas, wishlist)
    return todas[todas["En_Wishlist"].astype(bool)].reset_index(drop=True)


def mejores_de_tiendas(precios: pd.DataFrame, tasa: float) -> pd.DataFrame:
    """La oferta ganadora de cada carta activa en las tiendas, con los supuestos
    por defecto: es la del carrito sin sliders movidos."""
    columnas = ["Carta", "Tienda", "Precio_Total_CLP", "Dolar_Efectivo", "URL_Oferta"]
    activas = solo_activas(precios) if not precios.empty else precios
    if activas.empty:
        return pd.DataFrame(columns=columnas)
    bench = calcular_benchmark_dolar_efectivo(activas, tasa_ref=tasa)
    if bench.empty:
        return pd.DataFrame(columns=columnas)
    return bench[columnas].drop_duplicates("Carta").reset_index(drop=True)


def comparar_con_tiendas(ofertas: pd.DataFrame, mejores: pd.DataFrame) -> pd.DataFrame:
    """Agrega a cada oferta la mejor de las tiendas para esa carta y cuánto se ahorra.

    `Ahorro_CLP` es positivo cuando WhatsApp sale más barato. Contra el costo
    real de la tienda (con comisión y entrega), porque en WhatsApp la entrega
    suele ser en el metro.
    """
    renombradas = mejores.rename(columns={
        "Tienda": "Tienda_Mejor", "Precio_Total_CLP": "Precio_Tienda", "Dolar_Efectivo": "DE_Tienda",
        "URL_Oferta": "URL_Tienda",
    })
    df = ofertas.merge(renombradas, on="Carta", how="left")
    df["Ahorro_CLP"] = df["Precio_Tienda"] - df["Precio_CLP"]
    return df


def resumen_por_carta(ofertas: pd.DataFrame) -> pd.DataFrame:
    """Una fila por carta de la wishlist: su oferta más barata en WhatsApp y cuántas hay."""
    if ofertas.empty:
        return ofertas
    orden = ofertas.sort_values(["Precio_CLP", "Ultima_Vez"], ascending=[True, False], na_position="last")
    mejor = orden.drop_duplicates("Carta").set_index("Carta")
    mejor["Ofertas"] = ofertas.groupby("Carta").size()
    return mejor.reset_index()


def mazos_en_venta(listas: pd.DataFrame, cartas: pd.DataFrame) -> pd.DataFrame:
    """Los mazos y lotes completos, con su valor en Card Kingdom y su precio.

    El precio es el monto del mensaje o, si vino como factor ("Base Chulane
    ck650"), el factor por el valor de CK del lote.
    """
    mazos = listas[listas["Tipo"] == TIPO_MAZO].copy()
    if mazos.empty:
        return mazos.assign(Cartas=pd.Series(dtype="int"), Valor_CK_USD=pd.Series(dtype="float"),
                            Precio_CLP=pd.Series(dtype="float"))
    de_mazos = cartas[cartas["Lista_ID"].isin(mazos["Lista_ID"])].copy()
    de_mazos["Valor"] = de_mazos["CK_USD"].fillna(0) * de_mazos["Cantidad"]
    totales = de_mazos.groupby("Lista_ID").agg(Cartas=("Cantidad", "sum"), Valor_CK_USD=("Valor", "sum"))
    mazos = mazos.merge(totales, left_on="Lista_ID", right_index=True, how="left")
    mazos["Cartas"] = mazos["Cartas"].fillna(0).astype(int)
    por_factor = (mazos["Factor_CK"] * mazos["Valor_CK_USD"]).round()
    mazos["Precio_CLP"] = mazos["Precio_Lote_CLP"].fillna(por_factor)
    return mazos.sort_values("Ultima_Vez", ascending=False).reset_index(drop=True)


def cargar_grupos(engine: Engine) -> pd.DataFrame:
    df = pd.read_sql_query(QUERY_GRUPOS, engine)
    for columna in ("Importado", "Ultimo_Mensaje"):
        df[columna] = _a_utc(df[columna])
    return df


def estado_exportaciones(grupos: pd.DataFrame, ahora: Optional[datetime] = None) -> List[dict]:
    """Cuándo se importó cada grupo y si toca exportarlo de nuevo.

    Un mensaje publicado justo después de la última importación se borra a los
    `DIAS_MENSAJES_TEMPORALES`: ese es el plazo (`vence`). Se avisa desde
    `DIAS_AVISO_EXPORTAR` para tener margen, y la alerta sube de tono pasado el
    plazo, cuando ya se está perdiendo lo publicado.
    """
    ahora = ahora or datetime.now(timezone.utc)
    estados = []
    for _, g in grupos.iterrows():
        importado = g["Importado"].to_pydatetime()
        dias = (ahora - importado).total_seconds() / 86400
        estados.append({
            "grupo": g["Grupo"],
            "importado": importado,
            "dias": dias,
            "vence": importado + timedelta(days=DIAS_MENSAJES_TEMPORALES),
            "exportar": dias >= DIAS_AVISO_EXPORTAR,
            "perdiendo": dias >= DIAS_MENSAJES_TEMPORALES,
        })
    return estados


def grupos_por_exportar(estados: List[dict]) -> List[dict]:
    """Los grupos que piden exportarse, el más atrasado primero."""
    return sorted((e for e in estados if e["exportar"]), key=lambda e: -e["dias"])
