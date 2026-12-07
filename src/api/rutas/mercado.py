"""
Qué comprar: el carrito ordenado por Dólar Efectivo, las ofertas de una carta
y el optimizador de pedido.

Acá no se calcula nada de negocio: se compone lo que ya hace la analítica
(`src/analytics`, fuente única, Reglas #4) con los parámetros que manda el front
—canasta, tolerancia, filtros—, igual que hacía la pestaña de Análisis.
"""

from datetime import datetime
from typing import List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.analytics import (
    a_hora_local,
    CANASTA_CARTAS,
    DIAS_HISTORIAL,
    TOLERANCIA_PREFERENCIA,
    UMBRAL_CONVENIENTE,
    UMBRAL_MERCADO,
    calcular_benchmark_dolar_efectivo,
    calcular_precio_total,
    resumen_carrito,
    solo_activas,
    unidad_de_pedido,
)
from src.analytics.dolar_efectivo import (
    EVAL_CONVENIENTE,
    EVAL_MERCADO,
    EVAL_SIN_REFERENCIA,
    EVAL_SOBREPRECIO,
    ORDEN_PREFERENCIA,
    es_marketplace,
    vendedor_de_url,
)
from src.analytics.optimizador import optimizar_pedido
from src.api.acceso import Usuario, persona_configura, usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import registros, valor_json
from src.db import TIPO_CARTA, TIPO_TOKEN, clave_oferta, excluir_oferta, listar_wishlist, separar_mazos
from src.db.exclusiones import reactivar_oferta
from src.db.wishlist import DUENO_POR_DEFECTO

router = APIRouter(prefix="/api", tags=["mercado"])

# El semáforo viaja como código y no como la etiqueta con emoji: la etiqueta es
# presentación y la decide el front. Sale de las constantes de la analítica,
# así que un cambio de texto allá no rompe el contrato.
CODIGO_EVALUACION = {
    EVAL_CONVENIENTE: "conveniente",
    EVAL_MERCADO: "mercado",
    EVAL_SOBREPRECIO: "sobreprecio",
    EVAL_SIN_REFERENCIA: "sin_referencia",
}

COLUMNAS_CARTA = {
    "Carta": "carta",
    "Tipo": "tipo",
    "Mazo": "mazo",
    # A quiénes les falta ("Yo,Pedro"): con dos o más, la carta es compartida.
    "Necesitan": "necesitan",
    "Generado_Por": "generado_por",
    "Activa": "activa",
    "Tienda": "tienda",
    "Pedido": "pedido",
    "Edicion": "edicion",
    "Idioma": "idioma",
    "Estado": "estado",
    "Acabado": "acabado",
    "Precio_CLP": "precio",
    "Descuento_CLP": "descuento",
    "Comision_CLP": "comision",
    "Entrega_Prorrateada_CLP": "entrega_prorrateada",
    "Precio_Total_CLP": "precio_total",
    "Precio_CK_CLP": "precio_ck_clp",
    "CK_USD": "ck_usd",
    "Dolar_Efectivo": "dolar_efectivo",
    "Evaluacion": "evaluacion",
    "Vs_Minimo_Pct": "vs_minimo",
    "Min_Periodo": "minimo_periodo",
    "Preferencia": "preferencia",
    "Comparabilidad": "comparabilidad",
    "Stock": "stock",
    "URL_Oferta": "url",
}

COLUMNAS_OFERTA = {
    "Tienda": "tienda",
    "Pedido": "pedido",
    "Edicion": "edicion",
    "Idioma": "idioma",
    "Estado": "estado",
    "Acabado": "acabado",
    "Precio_CLP": "precio",
    "Precio_Total_CLP": "precio_total",
    "Stock": "stock",
    "URL_Oferta": "url",
    "Elegible": "elegible",
    "Motivo_Descarte": "motivo_descarte",
    "Es_Benchmark": "es_benchmark",
}

COLUMNAS_PEDIDO = {
    "Tienda": "pedido",
    "Cartas": "cartas",
    "Subtotal_CLP": "subtotal",
    "Entrega_CLP": "entrega",
    "Total_CLP": "total",
}


def _tasa_o_409(cache: CacheDatos) -> float:
    tasa = cache.tasa()
    if tasa is None:
        # Sin tasa no hay Dólar Efectivo (Reglas #3), pero el front tiene que
        # poder decirlo y mandar a registrarla, no reventar.
        raise HTTPException(409, "No hay tasa CLP/USD vigente: regístrala en Ajustes.")
    return tasa


def _filtrar(
    df: pd.DataFrame,
    incluir_inactivas: bool,
    tipo: Optional[str],
    mazos: List[str],
    tiendas: List[str],
    persona: Optional[str] = None,
) -> pd.DataFrame:
    filtrado = df if incluir_inactivas else solo_activas(df)
    if persona is not None:
        # Un amigo ve las cartas que le faltan a él (`Necesitan`, por coma), no la wishlist de todos.
        filtrado = filtrado[filtrado["Necesitan"].fillna("").map(
            lambda valor: persona in [p.strip() for p in str(valor).split(",")])]
    if tipo in (TIPO_CARTA, TIPO_TOKEN):
        filtrado = filtrado[filtrado["Tipo"] == tipo]
    if mazos:
        # Una carta puede estar en varios mazos ("Urtet · Mazo de Pedro"): entra
        # si alguno de los suyos está elegido.
        elegidos = set(mazos)
        filtrado = filtrado[filtrado["Mazo"].map(lambda valor: bool(elegidos & set(separar_mazos(valor))))]
    if tiendas:
        # Card Kingdom no se filtra nunca: es el benchmark, no una tienda donde
        # se compre, y sacarlo dejaría todas las cartas sin referencia.
        filtrado = filtrado[
            filtrado["Tienda"].isin(tiendas)
            | filtrado["Tienda"].str.contains("cardkingdom", case=False)
        ]
    return filtrado


def _mazo_visible(request: Request, cache: CacheDatos, mazo: object) -> Optional[str]:
    """Los mazos de una carta que ve quien pide: un amigo, solo los suyos (`cuentas.md`)."""
    persona = _de_amigo(usuario_de(request))
    if persona is None:
        return valor_json(mazo)
    propios = _mazos_propios(cache, persona)
    return " · ".join(m for m in separar_mazos(mazo if isinstance(mazo, str) else None) if m in propios) or None


def _de_amigo(usuario: Usuario) -> Optional[str]:
    """La persona a la que se acota el mercado: un amigo; None para el administrador."""
    return persona_configura(usuario)


def _solo_lo_suyo(cartas: List[dict], persona: str, propios: set) -> None:
    """Un amigo no ve los mazos ni los nombres de los demás en sus filas (`cuentas.md`)."""
    for fila in cartas:
        fila["necesitan"] = persona
        fila["mazo"] = " · ".join(m for m in separar_mazos(fila.get("mazo")) if m in propios) or None


def _ordenar_por_dolar_efectivo(df: pd.DataFrame) -> pd.DataFrame:
    """De mejor a peor Dólar Efectivo; las sin referencia al final, por precio."""
    return df.sort_values(
        ["Dolar_Efectivo", "Precio_Total_CLP"], ascending=True, na_position="last"
    ).reset_index(drop=True)


@router.get("/carrito")
def carrito(
    request: Request,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    incluir_inactivas: bool = False,
    tipo: Optional[str] = Query(None, pattern=f"^({TIPO_CARTA}|{TIPO_TOKEN})$"),
    mazo: List[str] = Query(default_factory=list),
    tienda: List[str] = Query(default_factory=list),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """La mejor oferta de cada carta, ordenada por Dólar Efectivo, y sus pedidos. Para un amigo,
    solo las cartas que le faltan a él (`cuentas.md`)."""
    tasa = _tasa_o_409(cache)
    persona = _de_amigo(usuario_de(request))
    propios = _mazos_propios(cache, persona) if persona is not None else set()
    if persona is not None:
        incluir_inactivas = False
    df = cache.snapshot(persona)
    base_filtros = df if incluir_inactivas else solo_activas(df)
    if persona is not None:
        base_filtros = _filtrar(df, False, None, [], [], persona)
    filtrado = _filtrar(df, incluir_inactivas, tipo, mazo, tienda, persona)

    bench = (
        calcular_benchmark_dolar_efectivo(filtrado, tasa_ref=tasa, canasta=canasta, tolerancia=tolerancia)
        if not filtrado.empty else pd.DataFrame()
    )

    pedidos = pd.DataFrame()
    if not bench.empty:
        # Contexto del período: cuánto está hoy sobre el mínimo del mes. No
        # cambia el orden ni el semáforo (los umbrales son estáticos, Reglas #4).
        resumen = cache.resumen(DIAS_HISTORIAL, tasa, canasta, tolerancia, persona)
        if not resumen.empty:
            bench = bench.merge(resumen[["Carta", "Min_Periodo", "Vs_Minimo_Pct"]], on="Carta", how="left")
        bench["Pedido"] = unidad_de_pedido(bench)
        bench["Evaluacion"] = bench["Evaluación"].map(CODIGO_EVALUACION)
        bench = _ordenar_por_dolar_efectivo(bench)
        pedidos = resumen_carrito(bench)

    fichas = cache.fichas()
    cartas = registros(bench, COLUMNAS_CARTA)
    for fila in cartas:
        fila["ficha"] = fichas.get(fila["carta"])
    if persona is not None:
        _solo_lo_suyo(cartas, persona, propios)

    total = pedidos[pedidos["Tienda"] == "TOTAL"] if not pedidos.empty else pd.DataFrame()
    por_pedido = pedidos[pedidos["Tienda"] != "TOTAL"] if not pedidos.empty else pd.DataFrame()

    conteo = {codigo: 0 for codigo in CODIGO_EVALUACION.values()}
    for fila in cartas:
        if fila["evaluacion"] in conteo:
            conteo[fila["evaluacion"]] += 1

    vendedores = {}
    if not bench.empty:
        del_marketplace = bench[es_marketplace(bench)]
        vendedores = del_marketplace["URL_Oferta"].map(vendedor_de_url).dropna().value_counts().to_dict()

    locales = base_filtros[~base_filtros["Tienda"].str.contains("cardkingdom", case=False)] if not base_filtros.empty else base_filtros
    return {
        "tasa": tasa,
        "parametros": {
            "canasta": canasta,
            "tolerancia": tolerancia,
            "incluir_inactivas": incluir_inactivas,
            "tipo": tipo,
            "mazos": mazo,
            "tiendas": tienda,
        },
        "umbrales": {"conveniente": UMBRAL_CONVENIENTE, "mercado": UMBRAL_MERCADO},
        "dias_historial": DIAS_HISTORIAL,
        "cartas": cartas,
        "pedidos": registros(por_pedido, COLUMNAS_PEDIDO),
        "total": registros(total, COLUMNAS_PEDIDO)[0] if not total.empty else None,
        "conteo_evaluacion": conteo,
        "cartas_activas": _cartas_activas(cache) if persona is None else _cartas_activas_de(cache, persona),
        "vendedores_marketplace": {
            "cartas": int(sum(vendedores.values())),
            "vendedores": len(vendedores),
            "sueltos": sum(1 for n in vendedores.values() if n == 1),
        },
        "opciones": {
            "mazos": sorted(
                {m for valor in base_filtros["Mazo"].dropna().unique() for m in separar_mazos(valor)
                 if persona is None or m in propios}
            ) if not base_filtros.empty else [],
            "tiendas": sorted(locales["Tienda"].unique()) if not locales.empty else [],
        },
        "orden_preferencia": [f"{i}/{e}" for (i, e), _ in sorted(ORDEN_PREFERENCIA.items(), key=lambda x: x[1])],
    }


def _mazos_propios(cache: CacheDatos, persona: str) -> set:
    from src.db.models import Mazo

    with cache.sesiones() as sesion:
        return {m.nombre for m in sesion.query(Mazo).filter(Mazo.dueno == persona)}


def _cartas_activas_de(cache: CacheDatos, persona: str) -> int:
    """Las cartas que se buscan porque le faltan a esta persona: el denominador de un amigo."""
    from src.db.wishlist import membresias

    with cache.sesiones() as sesion:
        suyas = membresias(sesion)
        return sum(1 for w in listar_wishlist(sesion, solo_activas=True)
                   if any(m.dueno == persona and m.pendiente for m in suyas.get(w.carta_nombre, [])))


def _cartas_activas(cache: CacheDatos) -> int:
    """Cuántas cartas activas tiene la wishlist: el denominador de "N con oferta"."""
    def _contar() -> int:
        with cache.sesiones() as sesion:
            return len(listar_wishlist(sesion, solo_activas=True))
    return cache.obtener("cartas_activas", _contar)


@router.get("/cartas/{nombre}/ofertas")
def ofertas_de_carta(
    request: Request,
    nombre: str,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """Todas las ofertas vigentes de una carta, también las que no pueden ganar.

    Las que están fuera del ranking se muestran con su motivo: una oferta que
    desaparece sin explicación parece un filtro roto (Reglas #4). Con la entrega y los rechazos
    de quien mira (2026-12-07).
    """
    df = cache.snapshot(_de_amigo(usuario_de(request)))
    ofertas = df[df["Carta"] == nombre]
    if ofertas.empty:
        raise HTTPException(404, f"No hay ofertas vigentes de '{nombre}'.")

    es_ck = ofertas["Tienda"].str.contains("cardkingdom", case=False)
    locales = calcular_precio_total(ofertas[~es_ck].copy(), canasta=canasta)
    referencia = ofertas[es_ck].copy()
    referencia["Precio_Total_CLP"] = referencia["Precio_CLP"]
    todas = pd.concat([locales, referencia], ignore_index=True)
    todas["Es_Benchmark"] = todas["Tienda"].str.contains("cardkingdom", case=False)
    todas["Pedido"] = unidad_de_pedido(todas)
    todas = todas.sort_values(["Es_Benchmark", "Precio_Total_CLP"])

    primera = ofertas.iloc[0]
    return {
        "carta": nombre,
        "tipo": valor_json(primera.get("Tipo")),
        "mazo": _mazo_visible(request, cache, primera.get("Mazo")),
        "generado_por": valor_json(primera.get("Generado_Por")),
        "ficha": cache.fichas().get(nombre),
        "tasa": cache.tasa(),
        "ofertas": registros(todas, COLUMNAS_OFERTA),
    }


class Rechazo(BaseModel):
    carta: str
    tienda: str
    url: Optional[str] = None
    edicion: Optional[str] = None
    idioma: Optional[str] = None
    estado: Optional[str] = None
    precio: Optional[float] = Field(None, ge=0)


def _quien_decide(request: Request) -> str:
    """De quién es un rechazo: la misma persona con cuya configuración se mide (`persona_configura`)."""
    return persona_configura(usuario_de(request)) or DUENO_POR_DEFECTO


@router.post("/rechazos", status_code=201)
def rechazar_oferta(rechazo: Rechazo, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """«No es esta»: la oferta deja de competir **para quien la rechaza**, también en las corridas
    ya cargadas. Desde el 2026-12-07 es de cada persona (decisión del usuario)."""
    etiqueta = (
        f"{rechazo.edicion or 's/ edición'} · {rechazo.idioma or ''} {rechazo.estado or ''} · "
        f"${(rechazo.precio or 0):,.0f}".replace(",", ".")
    )
    with cache.sesiones() as sesion:
        excluir_oferta(
            sesion,
            carta_nombre=rechazo.carta,
            tienda=rechazo.tienda,
            clave=clave_oferta(rechazo.url, rechazo.edicion),
            etiqueta=etiqueta,
            persona=_quien_decide(request),
        )
    # La vigía también lo vería, pero así el próximo pedido no depende de eso.
    cache.invalidar()
    return {"ok": True, "etiqueta": etiqueta}


@router.post("/rechazos/deshacer")
def deshacer_rechazo(rechazo: Rechazo, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Vuelve a dejar competir una oferta que **esta persona** había rechazado."""
    with cache.sesiones() as sesion:
        cambio = reactivar_oferta(sesion, _quien_decide(request), rechazo.carta, rechazo.tienda,
                                  clave_oferta(rechazo.url, rechazo.edicion))
    if not cambio:
        raise HTTPException(404, "No tenías rechazada esa oferta.")
    cache.invalidar()
    return {"ok": True}


@router.get("/optimizador")
def optimizador(
    request: Request,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    max_pedidos: Optional[int] = Query(None, ge=1),
    incluir_inactivas: bool = False,
    tipo: Optional[str] = Query(None, pattern=f"^({TIPO_CARTA}|{TIPO_TOKEN})$"),
    mazo: List[str] = Query(default_factory=list),
    tienda: List[str] = Query(default_factory=list),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """En qué pedidos comprar qué para pagar lo menos posible (MILP exacto, Reglas #7). Para un
    amigo, con las cartas que le faltan a él."""
    tasa = _tasa_o_409(cache)
    persona = _de_amigo(usuario_de(request))
    filtrado = _filtrar(cache.snapshot(persona), incluir_inactivas and persona is None, tipo, mazo, tienda, persona)

    def _resolver():
        bench = calcular_benchmark_dolar_efectivo(filtrado, tasa_ref=tasa, canasta=canasta, tolerancia=tolerancia)
        es_ck = filtrado["Tienda"].str.contains("cardkingdom", case=False)
        locales = calcular_precio_total(filtrado[~es_ck].copy())
        posibles = int(unidad_de_pedido(locales).nunique()) if not locales.empty else 0
        tope = None if max_pedidos is None or max_pedidos >= posibles else max_pedidos
        return optimizar_pedido(locales, tolerancia=tolerancia, max_pedidos=tope, df_ranking=bench), posibles

    # Medio segundo de HiGHS por pedido: se memoriza por parámetros, igual que la serie.
    # La persona va en la clave: el caché es uno para todos (lo encontró `revisor-reglas`).
    clave = ("optimizador", persona, canasta, round(tolerancia, 4), max_pedidos, incluir_inactivas and persona is None,
             tipo, tuple(sorted(mazo)), tuple(sorted(tienda)))
    resultado, posibles = cache.obtener(clave, _resolver)

    pedidos = resultado.pedidos
    return {
        "factible": not resultado.asignacion.empty,
        "optimo": resultado.optimo,
        "total": valor_json(resultado.total),
        "total_ranking": valor_json(resultado.total_ranking),
        "ahorro": valor_json(resultado.ahorro),
        "cambios": resultado.cambios,
        "pedidos_posibles": posibles,
        "sin_oferta": list(resultado.sin_oferta),
        "pedidos": registros(pedidos[pedidos["Tienda"] != "TOTAL"] if not pedidos.empty else pedidos, COLUMNAS_PEDIDO),
        "asignacion": registros(resultado.asignacion, {
            "Pedido": "pedido",
            "Pedido_Ranking": "pedido_ranking",
            "Carta": "carta",
            "Edicion": "edicion",
            "Idioma": "idioma",
            "Estado": "estado",
            "Acabado": "acabado",
            "Precio_Efectivo_CLP": "precio_efectivo",
            "Sobreprecio_CLP": "sobreprecio",
            "Cambio": "cambio",
            "URL_Oferta": "url",
        }),
    }


COLUMNAS_CATALOGO = [
    "Carta", "Tipo", "Mazo", "Tienda", "Vendedor", "Edicion", "Idioma", "Estado", "Acabado",
    "Precio_CLP", "Stock", "URL_Oferta", "Elegible", "Motivo_Descarte", "Fecha_Registro",
]


@router.get("/catalogo.csv")
def catalogo_csv(
    incluir_inactivas: bool = False,
    tipo: Optional[str] = Query(None, pattern=f"^({TIPO_CARTA}|{TIPO_TOKEN})$"),
    mazo: List[str] = Query(default_factory=list),
    tienda: List[str] = Query(default_factory=list),
    cache: CacheDatos = Depends(obtener_cache),
) -> Response:
    """Todas las ofertas vigentes (no solo las ganadoras), con los mismos filtros del carrito."""
    df = _filtrar(cache.snapshot(), incluir_inactivas, tipo, mazo, tienda)
    df = df[[c for c in COLUMNAS_CATALOGO if c in df.columns]].copy()
    if "Fecha_Registro" in df.columns:
        df["Fecha_Registro"] = a_hora_local(df["Fecha_Registro"]).dt.strftime("%Y-%m-%d %H:%M")
    nombre = f"catalogo_vigente_{datetime.now():%Y-%m-%d}.csv"
    return Response(
        # BOM para que Excel lea bien los acentos.
        df.to_csv(index=False).encode("utf-8-sig"), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )
