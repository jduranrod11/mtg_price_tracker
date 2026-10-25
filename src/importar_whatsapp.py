"""
Importar un chat exportado de WhatsApp: leerlo, guardar sus listas en venta y bajarlas.

Es lo que corre el bot de Telegram al recibir el archivo y lo que corre
`scripts/importar_whatsapp.py` sobre `chats_whatsapp/`. Los pasos:

1. Leer el `.txt` (o el `.zip`) y quedarse con las listas en venta
   (`src/whatsapp.py`).
2. Anotar el grupo y la hora de la importación (para el recordatorio de
   exportar) y guardar las listas por su URL (`src/db/whatsapp.py`).
3. Bajar las listas de **este** chat que no se bajaron hace poco
   (`HORAS_DESCARGA_FRESCA`), con pausa de cortesía entre una y otra. No se
   bajan las de otros grupos: se actualizan cuando se importe su chat.
4. Armar el resumen: cuántas listas, y qué cartas de la wishlist aparecieron.

El archivo se guarda además en `chats_whatsapp/` (fuera de git: trae nombres y
teléfonos de terceros), con la fecha delante, por si hay que volver a leerlo.
"""
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from src.analytics import cargar_precios_vigentes
from src.analytics.whatsapp import (
    DIAS_VIGENCIA,
    cargar_cartas,
    cargar_listas,
    comparar_con_tiendas,
    mejores_de_tiendas,
    ofertas_de_wishlist,
    resumen_por_carta,
)
from src.db import (
    TasaCambioNoDisponible,
    WishlistVacia,
    guardar_descarga,
    guardar_publicaciones,
    listas_publicadas_desde,
    obtener_tasa_vigente,
    obtener_wishlist_activa,
    registrar_grupo,
)
from src.listas_venta import ListaDescargada, ListaNoDisponible, descargar_lista
from src.whatsapp import TIPO_MAZO, leer_exportacion, listas_en_venta
from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_CHATS = RAIZ_PROYECTO / "chats_whatsapp"

# Pausa entre dos listas bajadas: son sitios de terceros, no tiendas, pero el
# criterio de cortesía es el mismo que en la extracción.
PAUSA_ENTRE_LISTAS = 2.0
# Una lista bajada hace menos que esto no se vuelve a bajar: importar los dos
# grupos seguidos (con vendedores en ambos) no tiene por qué bajarla dos veces.
HORAS_DESCARGA_FRESCA = 6


@dataclass
class ResumenImportacion:
    grupo: str
    mensajes: int
    ultimo_mensaje: Optional[datetime]
    en_venta: int = 0
    mazos: int = 0
    nuevas: int = 0
    bajadas: int = 0
    fallidas: List[Tuple[str, str]] = field(default_factory=list)
    # Una fila por carta de la wishlist encontrada (`resumen_por_carta`), con la
    # mejor tienda al lado (`comparar_con_tiendas`).
    cartas: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def mas_baratas(self) -> int:
        if self.cartas.empty:
            return 0
        return int((self.cartas["Ahorro_CLP"] > 0).sum() + (
            self.cartas["Precio_Tienda"].isna() & self.cartas["Precio_CLP"].notna()
        ).sum())


def _utc(momento: datetime) -> datetime:
    # SQLite devuelve las marcas sin zona: son UTC por construcción.
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def guardar_archivo(nombre_archivo: str, contenido: bytes, carpeta: Path = CARPETA_CHATS,
                    ahora: Optional[datetime] = None) -> Path:
    """Guarda la exportación con la fecha delante ("2026-10-25 WhatsApp Chat with X.txt")."""
    ahora = ahora or datetime.now()
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{ahora:%Y-%m-%d} {Path(nombre_archivo).name}"
    destino.write_bytes(contenido)
    return destino


def bajar_listas(
    sesiones: sessionmaker, urls: List[str], ahora: datetime,
    descargar: Callable[[str, str], ListaDescargada] = descargar_lista,
    dormir: Callable[[float], None] = time.sleep,
) -> Tuple[int, List[Tuple[str, str]]]:
    """Baja las listas vigentes de `urls` que no se bajaron hace poco. Devuelve (bajadas, fallidas)."""
    fresca = ahora - timedelta(hours=HORAS_DESCARGA_FRESCA)
    with sesiones() as sesion:
        pendientes = [
            (l.id, l.url, l.fuente) for l in listas_publicadas_desde(sesion, ahora - timedelta(days=DIAS_VIGENCIA))
            if l.url in urls and (
                l.descargada_utc is None or l.error is not None or _utc(l.descargada_utc) < fresca
            )
        ]
    bajadas, fallidas = 0, []
    for i, (lista_id, url, fuente) in enumerate(pendientes):
        if i:
            dormir(PAUSA_ENTRE_LISTAS)
        try:
            lista = descargar(url, fuente)
        except ListaNoDisponible as e:
            logger.warning(f"WhatsApp: no se pudo bajar {url}: {e}")
            fallidas.append((url, str(e)))
            with sesiones() as sesion:
                guardar_descarga(sesion, lista_id, None, [], error=str(e)[:300], ahora=ahora)
            continue
        with sesiones() as sesion:
            guardar_descarga(sesion, lista_id, lista.nombre, lista.cartas, ahora=ahora)
        bajadas += 1
        logger.info(f"WhatsApp: lista '{lista.nombre}' bajada: {len(lista.cartas)} carta(s).")
    return bajadas, fallidas


def cartas_encontradas(engine: Engine, sesiones: sessionmaker, urls: Optional[List[str]] = None,
                       ahora: Optional[datetime] = None) -> pd.DataFrame:
    """Las cartas de la wishlist en venta (en `urls`, o en todas las listas
    vigentes), una por carta, con la mejor tienda al lado."""
    listas = cargar_listas(engine, ahora)
    if urls is not None:
        listas = listas[listas["URL"].isin(urls)]
    with sesiones() as sesion:
        try:
            wishlist = obtener_wishlist_activa(sesion)
        except WishlistVacia:
            wishlist = {}
        try:
            tasa = obtener_tasa_vigente(sesion)
        except TasaCambioNoDisponible:
            tasa = None
    ofertas = resumen_por_carta(ofertas_de_wishlist(cargar_cartas(engine, listas), wishlist))
    if ofertas.empty:
        return ofertas
    mejores = mejores_de_tiendas(cargar_precios_vigentes(engine), tasa) if tasa else pd.DataFrame(
        columns=["Carta", "Tienda", "Precio_Total_CLP", "Dolar_Efectivo", "URL_Oferta"])
    return comparar_con_tiendas(ofertas, mejores).sort_values(
        "Ahorro_CLP", ascending=False, na_position="last").reset_index(drop=True)


def importar_chat(
    nombre_archivo: str,
    contenido: bytes,
    engine: Optional[Engine] = None,
    sesiones: Optional[sessionmaker] = None,
    descargar: Callable[[str, str], ListaDescargada] = descargar_lista,
    dormir: Callable[[float], None] = time.sleep,
    ahora: Optional[datetime] = None,
    bajar: bool = True,
) -> ResumenImportacion:
    """Importa un chat exportado. Levanta `ExportacionInvalida` si el archivo no lo es.

    `descargar`, `dormir` y `ahora` existen para las pruebas, que no salen a la red.
    """
    if engine is None:
        from src.db import SessionLocal, engine as engine_por_defecto
        engine, sesiones = engine_por_defecto, sesiones or SessionLocal
    sesiones = sesiones or sessionmaker(bind=engine)
    ahora = ahora or datetime.now(timezone.utc)

    exportacion = leer_exportacion(nombre_archivo, contenido)
    en_venta = listas_en_venta(exportacion)
    resumen = ResumenImportacion(
        grupo=exportacion.grupo, mensajes=len(exportacion.mensajes),
        ultimo_mensaje=exportacion.ultimo_mensaje, en_venta=len(en_venta),
        mazos=sum(1 for p in en_venta if p.tipo == TIPO_MAZO),
    )
    with sesiones() as sesion:
        grupo = registrar_grupo(sesion, exportacion.grupo, exportacion.ultimo_mensaje, len(exportacion.mensajes), ahora)
        resumen.nuevas, _ = guardar_publicaciones(sesion, grupo, en_venta)
    logger.info(
        f"WhatsApp: '{exportacion.grupo}' importado: {resumen.mensajes} mensajes, "
        f"{resumen.en_venta} lista(s) en venta ({resumen.nuevas} nueva(s))."
    )

    urls = [p.url for p in en_venta]
    if bajar and urls:
        resumen.bajadas, resumen.fallidas = bajar_listas(sesiones, urls, ahora, descargar, dormir)
    resumen.cartas = cartas_encontradas(engine, sesiones, urls, ahora)
    return resumen
