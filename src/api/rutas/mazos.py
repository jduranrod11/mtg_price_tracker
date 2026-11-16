"""
Los mazos como objeto de juego: su lista completa, qué tiene el dueño, cuánto cuesta
completarlos y la marca de "armado" (F3 de `.claude/rules/coleccion-mazos.md`).

La lógica vive en `src/coleccion.py` (armar), `src/analytics/costo_mazo.py` (el costo) y
`src/db/` (lo que se lee y escribe); acá se compone. El vínculo de los mazos con la
wishlist (encender, apagar, dueño, borrar) sigue en *Ajustes* (`ajustes.py`).
"""
from dataclasses import asdict
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src import commander_salt, spellbook
from src.analytics.consistencia import probabilidades
from src.analytics import analisis_mazo
from src.analytics.costo_mazo import costo_de_completar
from src.analytics.valor_coleccion import cargar_indice
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.coleccion import SECCIONES_ARMADAS, armar_mazo, corregir_entrada, desarmar_mazo
from src.db import coleccion as db_coleccion
from src.db import catalogo as db_catalogo
from src.db import mazos as db_mazos
from src.db.models import Mazo
from src.db.wishlist import quien_la_tiene
from src.mazos import (
    SECCIONES_POR_DEFECTO,
    MazoEnConflicto,
    MazoNoDisponible,
    descargar_mazo,
    es_tierra_basica,
    importar_a_wishlist,
)

router = APIRouter(prefix="/api/mazos", tags=["mazos"])

_ORDEN_COLORES = "WUBRG"


def _identidad(nombres: List[str]) -> Optional[str]:
    """La identidad de color de los comandantes, según el catálogo.

    `None` es "no se sabe" (sin catálogo, o sin comandante): "" sería incoloro, y no lo es.
    """
    sesion = db_catalogo.sesion_si_hay_catalogo() if nombres else None
    if sesion is None:
        return None
    try:
        colores = set()
        for nombre in nombres:
            carta = db_catalogo.carta_por_nombre(sesion, nombre)
            colores |= set(carta.identidad_color if carta is not None else "")
        return "".join(c for c in _ORDEN_COLORES if c in colores)
    finally:
        sesion.close()


def _resumen(mazo: Mazo, entradas: list, tiene: set) -> Dict:
    jugadas = [e for e in entradas if e.seccion in SECCIONES_ARMADAS]
    sin_basicas = [e for e in jugadas if not es_tierra_basica(e.carta_nombre)]
    faltan = [e for e in sin_basicas if (mazo.dueno, e.carta_nombre) not in tiene]
    comandantes = [e.carta_nombre for e in jugadas if e.seccion == "comandante"]
    return {
        "id": mazo.id,
        "nombre": mazo.nombre,
        "dueno": mazo.dueno,
        "activo": bool(mazo.activo),
        "fuente_url": mazo.fuente_url,
        "armado": mazo.armado_utc,
        "comandantes": comandantes,
        "cartas": sum(e.cantidad for e in jugadas),
        "distintas": len(sin_basicas),
        "faltan": len(faltan),
        # Un mazo de antes de la F3 no tiene su lista completa hasta volver a importarlo.
        "sin_lista": not entradas,
    }


@router.get("")
def listar(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        tiene = quien_la_tiene(sesion)
        mazos = [_resumen(m, db_mazos.entradas_de(sesion, m.id), tiene)
                 for m in sesion.query(Mazo).order_by(Mazo.dueno, Mazo.nombre)]
    for m in mazos:
        m["identidad"] = _identidad(m["comandantes"])
    return valor_json({"mazos": mazos})


@router.get("/{mazo_id}")
def detalle(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Un mazo: comandante(s), indicadores, el costo de completarlo y su lista con lo que falta."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        entradas = db_mazos.entradas_de(sesion, mazo_id)
        tiene = quien_la_tiene(sesion)
        resumen = _resumen(mazo, entradas, tiene)
        usadas = db_coleccion.mazos_por_impresion(sesion, mazo.dueno)
        por_nombre: Dict[str, List[str]] = {}
        for (nombre_carta, _, _), mazos in usadas.items():
            por_nombre.setdefault(nombre_carta, []).extend(mazos)
        lista = [{
            "id": e.id, "editada": bool(e.editada),
            # Los otros mazos armados con esta misma copia (impresión y acabado): la va moviendo.
            "otros_mazos": [m for m in usadas.get((e.carta_nombre, e.scryfall_id, e.acabado), []) if m != mazo.nombre],
            # Y los que tienen la misma carta en otra impresión: otra copia, salvo que se corrija.
            "otra_impresion_en": sorted(
                set(por_nombre.get(e.carta_nombre, []))
                - set(usadas.get((e.carta_nombre, e.scryfall_id, e.acabado), [])) - {mazo.nombre}),
            "seccion": e.seccion, "carta_nombre": e.carta_nombre, "cantidad": e.cantidad,
            "scryfall_id": e.scryfall_id, "set_code": e.set_code, "numero": e.numero,
            "acabado": e.acabado, "idioma": e.idioma, "proxy": e.proxy,
            "basica": es_tierra_basica(e.carta_nombre),
            "la_tiene": (mazo.dueno, e.carta_nombre) in tiene,
        } for e in entradas]
    resumen["identidad"] = _identidad(resumen["comandantes"])
    faltantes = [
        {k: f[k] for k in ("carta_nombre", "cantidad", "scryfall_id", "acabado")}
        for f in lista if f["seccion"] in SECCIONES_ARMADAS and not f["basica"] and not f["la_tiene"]
    ]
    tasa = cache.tasa()
    costo = costo_de_completar(faltantes, cache.snapshot(), tasa, cargar_indice())
    # Por entrada: la misma carta en dos impresiones tiene dos referencias de Card Kingdom.
    precios = {(c["carta_nombre"], c["scryfall_id"], c["acabado"]): c for c in costo["cartas"]}
    for fila in lista:
        precio = precios.get((fila["carta_nombre"], fila["scryfall_id"], fila["acabado"])) if not fila["la_tiene"] else None
        # Lo que cuesta completar esa fila: el precio de una copia por las que faltan.
        fila["precio_clp"] = precio["precio_clp"] * fila["cantidad"] if precio and precio["precio_clp"] is not None else None
        fila["origen_precio"] = precio["origen_precio"] if precio else None
        fila["tienda"] = precio["tienda"] if precio else None
    return valor_json({**resumen, "tasa": tasa, "costo": {k: v for k, v in costo.items() if k != "cartas"},
                       "entradas": lista})


class Armado(BaseModel):
    armado: bool
    guardar: bool = True


@router.post("/{mazo_id}/armado")
def cambiar_armado(mazo_id: int, pedido: Armado, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Marca el mazo como armado (sus cartas pasan a la colección del dueño) o lo vuelve a diseño.

    Con `armado` y sin `guardar` es la vista previa: dice qué entraría, sin escribir nada.
    Volver a "en diseño" no tiene vista previa (el front lo confirma), así que sin
    `guardar` se rechaza en vez de borrar.
    """
    if not pedido.armado and not pedido.guardar:
        raise HTTPException(status_code=422, detail="Volver a en diseño no tiene vista previa: manda guardar=true.")
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    try:
        with cache.sesiones() as sesion:
            if pedido.armado:
                resultado = armar_mazo(sesion, mazo_id, sesion_catalogo, guardar=pedido.guardar)
                respuesta = {**resultado.__dict__,
                             "errores": [{"linea": l, "motivo": m} for l, m in resultado.errores]}
            else:
                respuesta = {"sacadas": desarmar_mazo(sesion, mazo_id)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        if sesion_catalogo is not None:
            sesion_catalogo.close()
    if pedido.guardar or not pedido.armado:
        cache.invalidar()
    return valor_json({"armado": pedido.armado, "guardado": pedido.guardar, **respuesta})


@router.post("/{mazo_id}/reimportar")
def reimportar(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Vuelve a bajar el mazo de su URL (Moxfield, Archidekt) y lo sincroniza.

    Para los mazos de antes de la F3, que no tienen su lista completa, y para traer los
    cambios de Moxfield. Usa las secciones con que se importó (más comandante y principal):
    si no, lo que se trajo del sideboard pasaba a "salió del mazo" y dejaba de buscarse. Un
    mazo armado no cambia su colección: es una foto hasta que se vuelva a armar.
    """
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        nombre, dueno, url = mazo.nombre, mazo.dueno, mazo.fuente_url
        secciones = set(SECCIONES_POR_DEFECTO) | db_mazos.secciones_de(sesion, mazo_id)
    if not url:
        raise HTTPException(status_code=422, detail="Este mazo no tiene URL de origen: impórtalo de nuevo desde Ajustes.")
    try:
        descargado = descargar_mazo(url)
    except MazoNoDisponible as e:
        raise HTTPException(status_code=502, detail=str(e))
    with cache.sesiones() as sesion:
        try:
            resultado = importar_a_wishlist(sesion, descargado, secciones, nombre_mazo=nombre, dueno=dueno)
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
    cache.invalidar()
    return asdict(resultado)


class Correccion(BaseModel):
    scryfall_id: str
    acabado: str = Field(pattern="^(nonfoil|foil|etched)$")
    idioma: str = Field("en", min_length=2, max_length=3)
    proxy: bool = False


@router.post("/{mazo_id}/entradas/{entrada_id}")
def corregir(mazo_id: int, entrada_id: int, pedido: Correccion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Corrige la impresión de una carta del mazo; si está armado, también su copia."""
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        with cache.sesiones() as sesion:
            resultado = corregir_entrada(sesion, mazo_id, entrada_id, sesion_catalogo, pedido.scryfall_id,
                                         pedido.acabado, pedido.idioma, pedido.proxy)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        sesion_catalogo.close()
    cache.invalidar()
    return valor_json(resultado)



@router.get("/{mazo_id}/analisis")
def analisis(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """El análisis del mazo (F4): roles contra la plantilla, curva, colores y el bracket según
    cada fuente, cada una con sus razones. Aparte del detalle porque consulta Commander
    Spellbook (unos segundos la primera vez; después, de su caché)."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        jugadas = [(e.carta_nombre, e.cantidad, e.seccion) for e in db_mazos.entradas_de(sesion, mazo_id)
                   if e.seccion in SECCIONES_ARMADAS]
        moxfield = {"estimado": mazo.bracket_moxfield, "declarado": mazo.bracket_declarado,
                    "url": mazo.fuente_url if mazo.fuente_url and "moxfield" in mazo.fuente_url else None}
        moxfield_o_archidekt = (mazo.fuente_url if mazo.fuente_url
                                and ("moxfield" in mazo.fuente_url or "archidekt" in mazo.fuente_url) else None)
    if not jugadas:
        raise HTTPException(status_code=422, detail="El mazo no tiene su lista completa: tráela desde su fuente.")
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        cartas = {}
        for nombre, _, _ in jugadas:
            carta = db_catalogo.carta_por_nombre(sesion_catalogo, nombre)
            if carta is None and " // " in nombre:
                carta = db_catalogo.carta_por_nombre(sesion_catalogo, nombre.split(" // ")[0])
            cartas[nombre] = carta
        etiquetas = db_catalogo.etiquetas_con_ancestros(sesion_catalogo, {c.oracle_id for c in cartas.values() if c})
        fichas = [analisis_mazo.ficha(n, q, s, cartas[n], etiquetas.get(cartas[n].oracle_id, set()))
                  for n, q, s in jugadas if cartas[n] is not None]
        comandantes = [cartas[n] for n, _, s in jugadas if s == "comandante" and cartas[n] is not None]
        # Sin comandante (un mazo pegado sin su sección) no se sabe la identidad: None, no incoloro.
        identidad = ("".join(c for c in _ORDEN_COLORES if any(c in (k.identidad_color or "") for k in comandantes))
                     if comandantes else None)
    finally:
        sesion_catalogo.close()
    comandantes_q = [(n, q) for n, q, s in jugadas if s == "comandante"]
    principal_q = [(n, q) for n, q, s in jugadas if s != "comandante"]
    resumen_spellbook = spellbook.consultar(comandantes_q, principal_q)
    combos = spellbook.combos_de(resumen_spellbook) if resumen_spellbook is not None else None
    de_dos = [c for c in (combos or []) if c.dos_cartas and c.relevante
              and all(any(f.nombre == n for f in fichas) for n in c.cartas)]
    consistencia = probabilidades(fichas, de_dos)
    propio = analisis_mazo.analizar(fichas, identidad or "", combos, consistencia)
    # Commander Salt: su lectura del mazo (crea o actualiza el mazo en su sitio, decisión del
    # usuario) y lo que llevan los mazos del mismo comandante en el bracket estimado.
    salt = (commander_salt.consultar_mazo(moxfield_o_archidekt, spellbook.clave_mazo(comandantes_q, principal_q))
            if moxfield_o_archidekt else None)
    estadisticas = (commander_salt.consultar_estadisticas(salt["comandante"], propio["bracket"]["bracket"])
                    if salt and salt.get("comandante") else None)
    if salt and estadisticas:
        propio["plantilla"] = {
            "fuente": "commander_salt",
            # El separador de miles va aparte: el nombre del comandante lleva coma ("Atraxa, Praetors' Voice").
            "detalle": f"{estadisticas['mazos']:,}".replace(",", ".")
                       + f" mazos de {comandantes_q[0][0]} en bracket {estadisticas['bracket']}",
            "filas": analisis_mazo.contra_su_comandante(salt["categorias"], estadisticas["promedios"],
                                                        propio["tierras"]["cuenta"], estadisticas.get("tierras"),
                                                        commander_salt.CATEGORIAS),
        }
    else:
        motivo = ("" if salt is None else
                  f": Commander Salt no tiene suficientes mazos de {comandantes_q[0][0] if comandantes_q else 'este comandante'}"
                  f" en bracket {propio['bracket']['bracket']}")
        propio["plantilla"] = {"fuente": "command_zone", "detalle": f"plantilla de The Command Zone (2023){motivo}",
                               "filas": [r for r in propio["roles"] if r["objetivo"]]}
    return valor_json({
        **propio,
        "identidad": identidad,
        "sin_catalogo": sorted(n for n, c in cartas.items() if c is None),
        "fuentes": {
            "spellbook": None if resumen_spellbook is None else {
                k: resumen_spellbook[k] for k in ("etiqueta", "nombre", "game_changers", "tierras_masivas", "turnos_extra")
            } | {"combos": len(resumen_spellbook["combos"])},
            "moxfield": moxfield,
            "commander_salt": None if salt is None else {
                k: salt[k] for k in ("bracket", "bracket_continuo", "poder", "salt", "arquetipo", "categoria", "resena",
                                     "criterios", "razones", "subirlo", "bajarlo", "combos", "enlace")
            },
        },
        "combos": [{"cartas": c.cartas, "produce": c.produce, "dos_cartas": c.dos_cartas, "relevante": c.relevante,
                    "enlace": c.enlace} for c in (combos or [])],
    })
