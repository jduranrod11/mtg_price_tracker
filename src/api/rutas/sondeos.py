"""
Sondear un set entero desde la app web: lanzarlo, ver su avance y leer lo guardado.

El sondeo es `scripts/sondear_set.py` lanzado como subproceso, igual que la
corrida (`src/runner.py`): tarda ~20 min y abre su propio `asyncio.run()`. No
escribe en la base; lo que queda son las carpetas de `reportes/sondeo_<set>/`, y
de ahí sale todo lo que se muestra (CLAUDE.md, *Sondear un set entero*).

Es exclusivo con la corrida en las dos direcciones, y no por los datos, que no se
tocan: las dos recorren las mismas tiendas, y juntas serían el doble de carga
contra sitios que limitan por tasa (Arquitectura #5). La corrida programada no
pasa por la API, así que esa sí puede cruzarse con un sondeo.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.operacion import LINEAS_LOG, _corrida_externa, _ejecucion_json, _tiendas, tablero_json
from src.api.serializar import registros, valor_json
from src.cerrojo_sondeo import sondeo_vivo
from src.progreso import analizar_log, marcar_pendientes
from src.runner import PipelineEnCurso, obtener_ejecutor, obtener_ejecutor_sondeo
from src.sondeo_set import (
    CODIGO_SET,
    SUFIJO_PARCIAL,
    carpeta_sondeos,
    leer_meta,
    nombres_fuentes,
    resultados,
    sets_sondeados,
    sondeo_anterior,
    sondeos_guardados,
)

router = APIRouter(prefix="/api/sondeos", tags=["sondeos"])

# Qué se lanzó: vive acá y no en el navegador, para que otra pestaña vea lo mismo.
_lanzado: dict = {"set_code": None, "nombres": []}

COLUMNAS_OFERTA = {
    "Fuente": "fuente", "En_Sistema": "en_sistema", "N": "numero", "Carta": "carta", "Titulo": "titulo",
    "Edicion": "edicion", "Acabado": "acabado", "Idioma": "idioma", "Estado": "estado",
    "Precio_CLP": "precio", "Stock": "stock", "URL": "url", "Motivo": "motivo",
}
COLUMNAS_REFERENCIA = {
    "N": "numero", "Carta": "carta", "Rareza": "rareza", "Reimpresion": "reimpresion",
    "USD_Normal": "usd", "USD_Foil": "usd_foil", "tcgmatch_Ref_CLP": "referencia",
    "tcgmatch_Publicaciones": "publicaciones", "tcgmatch_URL": "url", "Ofertas_Del_Set": "ofertas",
    "Mejor_CLP": "mejor_precio", "Mejor_Fuente": "mejor_fuente", "Mejor_URL": "mejor_url",
}
COLUMNAS_CAMBIO = {
    "N": "numero", "Carta": "carta", "Antes": "antes", "tcgmatch_Ref_CLP": "ahora", "Cambio_Pct": "cambio_pct",
}


def _codigo(set_code: str) -> str:
    codigo = set_code.strip().lower()
    if CODIGO_SET.fullmatch(codigo) is None:
        raise HTTPException(422, f"'{set_code}' no parece un código de set de Scryfall (por ejemplo, mbc).")
    return codigo


class PedidoSondeo(BaseModel):
    set_code: str
    solo_sistema: bool = False


@router.get("")
def sets() -> dict:
    """Los sets con algún sondeo guardado, para elegir sin tipear el código."""
    return {"sets": [
        {"set_code": codigo, "ultimo": sondeos_guardados(codigo)[-1].name} for codigo in sets_sondeados()
    ]}


@router.post("", status_code=202)
def iniciar_sondeo(pedido: PedidoSondeo, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    codigo = _codigo(pedido.set_code)
    if obtener_ejecutor().esta_corriendo() or _corrida_externa(cache) is not None:
        raise HTTPException(409, "Hay una corrida en curso: el sondeo recorre las mismas tiendas. Espera a que termine.")
    if sondeo_vivo() is not None:
        # Uno de consola, o uno de esta app de antes de reiniciarse el servidor:
        # el ejecutor no lo conoce, pero su cerrojo sí (src/cerrojo_sondeo.py).
        raise HTTPException(409, "Ya hay un sondeo en curso (de la consola o de antes de reiniciar la app).")
    urls = [t["url"] for t in _tiendas(cache) if t["activa"]]
    argumentos = [codigo] + (["--solo-sistema"] if pedido.solo_sistema else [])
    try:
        obtener_ejecutor_sondeo().iniciar(argumentos=argumentos)
    except PipelineEnCurso as e:
        raise HTTPException(409, str(e))
    _lanzado.update(set_code=codigo, nombres=nombres_fuentes(urls, externas=not pedido.solo_sistema))
    return avance()


@router.get("/actual")
def avance() -> dict:
    """El avance por fuente, leído del log: el mismo contrato de `src/progreso.py`."""
    ejecutor = obtener_ejecutor_sondeo()
    estado = ejecutor.estado()
    lineas = ejecutor.leer_log()
    progreso = analizar_log(lineas)
    if estado.corriendo:
        progreso = marcar_pendientes(progreso, _lanzado["nombres"])
    return {
        **_ejecucion_json(estado),
        "set_code": _lanzado["set_code"],
        **tablero_json(progreso),
        "log": lineas[-LINEAS_LOG:],
        "lineas_log": len(lineas),
    }


@router.delete("/actual")
def cancelar_sondeo() -> dict:
    """Corta el sondeo. Guarda recién al terminar, así que no deja nada a medias."""
    if not obtener_ejecutor_sondeo().cancelar():
        raise HTTPException(409, "No hay un sondeo lanzado desde la interfaz que cancelar.")
    return avance()


@router.get("/{set_code}")
def detalle(set_code: str, sondeo: Optional[str] = Query(None)) -> dict:
    """Un sondeo guardado (el último, si no se pide otro) contra el completo anterior."""
    codigo = _codigo(set_code)
    guardados = sondeos_guardados(codigo)
    if not guardados:
        raise HTTPException(404, f"No hay sondeos de '{codigo}'.")
    # Se elige de lo que hay, nunca se arma la ruta con lo que llega en la consulta.
    carpeta = next((p for p in guardados if p.name == sondeo), None) if sondeo else guardados[-1]
    if carpeta is None:
        raise HTTPException(404, f"No hay un sondeo '{sondeo}' de '{codigo}'.")

    anterior = sondeo_anterior(codigo, carpeta.name)
    datos = resultados(carpeta, anterior)
    meta = leer_meta(carpeta)
    del_set, cambios = datos["del_set"], datos["cambios"]
    return {
        "set_code": codigo,
        "set_nombre": meta["set_nombre"],
        "sondeo": carpeta.name,
        "parcial": carpeta.name.endswith(SUFIJO_PARCIAL),
        "guardados": [p.name for p in reversed(guardados)],
        "carpeta": str(carpeta_sondeos(codigo) / carpeta.name),
        "cartas": len(datos["referencia"]),
        "cartas_con_oferta": int(del_set["Carta"].nunique()),
        "fichas": datos["fichas"],
        "fichas_con_publicaciones": len(datos["con_publicaciones"]),
        "del_set": registros(del_set, COLUMNAS_OFERTA),
        "dudosas": registros(datos["dudosas"], COLUMNAS_OFERTA),
        "referencia": registros(datos["referencia"], COLUMNAS_REFERENCIA),
        "avisos": meta["avisos"],
        "comparacion": None if cambios is None else _comparacion(anterior.name, cambios),
    }


def _comparacion(contra: str, cambios: dict) -> dict:
    return {
        "contra": contra,
        "nuevas": registros(cambios["nuevas"], COLUMNAS_OFERTA),
        "idas": registros(cambios["idas"], COLUMNAS_OFERTA),
        "mediana_pct": valor_json(cambios["mediana_cambio_pct"]),
        "referencias": registros(cambios["referencias"], COLUMNAS_CAMBIO),
    }
