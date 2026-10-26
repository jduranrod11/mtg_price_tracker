"""
Las ofertas de los grupos de WhatsApp: tus cartas en venta, los mazos completos
y cuándo se exportó cada grupo.

Es una vista aparte del carrito (ver *Ofertas de WhatsApp* en CLAUDE.md): no
compite en el ranking. La lógica vive en `src/analytics/whatsapp.py`; acá solo
se compone y se traduce a JSON.

`alcance=todas` trae todas las cartas sueltas en venta, no solo las de la
wishlist: para mirar qué hay. Solo las de la wishlist se comparan con las
tiendas, porque son las únicas que el pipeline busca.

`privado=true` saca todo lo que identifica a un tercero —quién publicó, su
contacto y el texto del mensaje— y es lo que viaja a la foto del móvil: allá
basta con saber que la carta está en venta y dónde está la lista.
"""

from collections import defaultdict
from typing import List, Literal, Optional

import pandas as pd
from fastapi import APIRouter, Depends

from src.analytics.whatsapp import (
    DIAS_AVISO_EXPORTAR,
    DIAS_MENSAJES_TEMPORALES,
    DIAS_VIGENCIA,
    cargar_cartas,
    cargar_grupos,
    cargar_listas,
    comparar_con_tiendas,
    estado_exportaciones,
    mazos_en_venta,
    mejores_de_tiendas,
    ofertas_en_venta,
)
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.db import WishlistVacia, obtener_wishlist_activa
from src.whatsapp import contacto

router = APIRouter(prefix="/api", tags=["whatsapp"])

WISHLIST = "wishlist"
TODAS = "todas"


def _wishlist(cache: CacheDatos) -> dict:
    def _leer() -> dict:
        with cache.sesiones() as sesion:
            try:
                return obtener_wishlist_activa(sesion)
            except WishlistVacia:
                return {}
    return cache.obtener("wishlist_activa", _leer)


def estado_grupos(cache: CacheDatos) -> List[dict]:
    """Cuándo se importó cada grupo y si toca exportarlo (también lo usa `/api/estado`).

    No se memoriza: la edad se mide contra "ahora", y la consulta es de una fila por grupo.
    """
    return [
        {
            "grupo": e["grupo"],
            "importado": valor_json(e["importado"]),
            "dias": round(e["dias"], 2),
            "vence": valor_json(e["vence"]),
            "exportar": e["exportar"],
            "perdiendo": e["perdiendo"],
        }
        for e in estado_exportaciones(cargar_grupos(cache.engine))
    ]


def _oferta_json(fila: pd.Series, privado: bool) -> dict:
    oferta = {
        "precio": valor_json(fila["Precio_CLP"]),
        "factor": valor_json(fila["Factor_CK"]),
        "ck_usd": valor_json(fila["CK_USD"]),
        "set_code": valor_json(fila["Set_Code"]),
        "numero": valor_json(fila["Numero"]),
        "foil": bool(fila["Foil"]),
        "cantidad": int(fila["Cantidad"]),
        "publicada": valor_json(fila["Ultima_Vez"]),
        "lista": valor_json(fila["Nombre"]),
        "url": fila["URL"],
        "grupo": fila["Grupo"],
        "ahorro": valor_json(fila.get("Ahorro_CLP")),
    }
    if not privado:
        oferta["autor"] = fila["Autor"]
        oferta["contacto"] = contacto(fila["Autor"])
    return oferta


def _mazo_json(fila: pd.Series, privado: bool) -> dict:
    mazo = {
        "nombre": valor_json(fila["Nombre"]),
        "url": fila["URL"],
        "fuente": fila["Fuente"],
        "grupo": fila["Grupo"],
        "publicada": valor_json(fila["Ultima_Vez"]),
        "primera_vez": valor_json(fila["Primera_Vez"]),
        "factor": valor_json(fila["Factor_CK"]),
        "precio_lote": valor_json(fila["Precio_Lote_CLP"]),
        "precio": valor_json(fila["Precio_CLP"]),
        "valor_ck_usd": valor_json(fila["Valor_CK_USD"]),
        "cartas": int(fila["Cartas"]),
        "error": valor_json(fila["Error"]),
    }
    if not privado:
        mazo["autor"] = fila["Autor"]
        mazo["contacto"] = contacto(fila["Autor"])
        mazo["texto"] = valor_json(fila["Texto"])
    return mazo


def ofertas_whatsapp(cache: CacheDatos, privado: bool = False, alcance: str = WISHLIST) -> dict:
    """Todo lo de la vista, como función: la foto del móvil la llama sin pasar por HTTP."""
    def _calcular() -> dict:
        listas = cargar_listas(cache.engine)
        cartas = cargar_cartas(cache.engine, listas)
        wishlist = _wishlist(cache)
        todas = ofertas_en_venta(cartas, wishlist)
        ofertas = todas if alcance == TODAS else todas[todas["En_Wishlist"].astype(bool)]
        tasa = cache.tasa()
        mejores = mejores_de_tiendas(cache.snapshot(), tasa) if tasa else pd.DataFrame(
            columns=["Carta", "Tienda", "Precio_Total_CLP", "Dolar_Efectivo", "URL_Oferta"])
        ofertas = comparar_con_tiendas(ofertas, mejores) if not ofertas.empty else ofertas

        por_carta = defaultdict(list)
        for _, fila in ofertas.iterrows():
            por_carta[fila["Carta"]].append(fila)
        tarjetas = []
        for carta, filas in por_carta.items():
            primera = filas[0]
            tienda: Optional[dict] = None
            if pd.notna(primera.get("Precio_Tienda")):
                tienda = {
                    "tienda": primera["Tienda_Mejor"],
                    "precio_total": valor_json(primera["Precio_Tienda"]),
                    "dolar_efectivo": valor_json(primera["DE_Tienda"]),
                    "url": valor_json(primera["URL_Tienda"]),
                }
            lista = [_oferta_json(f, privado) for f in filas]
            # La más barata primero; las sin precio al final, la más reciente antes.
            lista.sort(key=lambda o: (o["precio"] is None, o["precio"] or 0, -(pd.Timestamp(o["publicada"]).value)))
            mejor = lista[0]
            tarjetas.append({
                "carta": carta,
                "en_wishlist": bool(primera["En_Wishlist"]),
                "mazo": wishlist.get(carta),
                "tienda": tienda,
                "mejor": mejor,
                "ahorro": mejor["ahorro"],
                "ofertas": lista,
            })
        if alcance == TODAS:
            # Para mirar qué hay: las más caras primero, que es donde está la plata.
            tarjetas.sort(key=lambda t: (t["mejor"]["precio"] is None, -(t["mejor"]["precio"] or 0)))
        else:
            # Primero las que más ahorran; después las sin tienda, y las sin precio al final.
            tarjetas.sort(key=lambda t: (t["mejor"]["precio"] is None, -(t["ahorro"] if t["ahorro"] is not None else -1e12)))

        mazos = mazos_en_venta(listas, cartas)
        return {
            "cartas": tarjetas,
            "mazos": [_mazo_json(f, privado) for _, f in mazos.iterrows()],
            "listas": {
                "en_venta": int(len(listas)),
                "sueltas": int((listas["Tipo"] == "cartas").sum()),
                "mazos": int((listas["Tipo"] == "mazo").sum()),
                "sin_bajar": int(listas["Error"].notna().sum()),
                "cartas": int(cartas.loc[cartas["Tipo"] == "cartas", "Cantidad"].sum()) if not cartas.empty else 0,
                # Cuántas cartas distintas hay en venta y cuántas son de la wishlist: los
                # conteos del selector «Mi wishlist / Todas», sin pedir las dos vistas.
                "distintas": int(todas["Carta"].nunique()),
                "de_wishlist": int(todas.loc[todas["En_Wishlist"].astype(bool), "Carta"].nunique()),
            },
        }

    datos = cache.obtener(("whatsapp", privado, alcance), _calcular)
    return {
        **datos,
        "grupos": estado_grupos(cache),
        "dias_vigencia": DIAS_VIGENCIA,
        "dias_aviso": DIAS_AVISO_EXPORTAR,
        "dias_mensajes": DIAS_MENSAJES_TEMPORALES,
    }


@router.get("/whatsapp")
def whatsapp(
    privado: bool = False,
    alcance: Literal["wishlist", "todas"] = WISHLIST,
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """Las cartas en venta en los grupos (tuyas o todas), los mazos completos y el estado de cada grupo."""
    return ofertas_whatsapp(cache, privado, alcance)
