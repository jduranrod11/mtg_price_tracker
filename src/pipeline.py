"""
Orquestación del pipeline de extracción y carga.

Es el único lugar donde vive el "cómo" del proceso: determinar qué motor
atiende cada tienda, lanzarlos en paralelo, sincronizar las dimensiones y
volcar los hechos en `fact_precios`.

El "qué" ya no vive en el código: el catálogo de cartas sale de `dim_wishlist`,
las tiendas de `dim_tiendas` (las que tienen `activa`) y la tasa CLP/USD de
`dim_tasa_cambio`. `main.py` quedó como puro punto de entrada.
"""

import asyncio
import os
import urllib.parse
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import insert
from sqlalchemy.orm import Session

from src.db import (
    Base,
    Carta,
    CorridaTienda,
    HistorialPrecio,
    SessionLocal,
    SinTiendasActivas,
    TasaCambioNoDisponible,
    Tienda,
    WishlistVacia,
    abrir_ejecucion,
    cerrar_ejecucion,
    engine,
    obtener_tasa_vigente,
    obtener_tiendas_activas,
    obtener_wishlist_activa,
    resolver_seleccion,
    tipos_wishlist,
)
from src import cerrojo_sondeo
from src.db import ejecuciones as estados_corrida
from src.extractors.base import BaseExtractor
from src.extractors.cardkingdom import BenchmarkNoDisponible, CardKingdomExtractor
from src.extractors.factory import ExtractorFactory
from src.utils.logger import get_logger
from src.utils.parsers import parsear_atributos_carta

logger = get_logger(__name__)

# Semilla de `dim_tiendas`: las tiendas que existían antes de que la lista se
# mudara a la base. Ya NO es lo que se recorre —eso lo decide el flag `activa`
# de la tabla—, solo el punto de partida para una base nueva
# (`scripts/sembrar_catalogo.py`). El motor de cada una lo elige
# `ExtractorFactory` por dominio, así que agregar una acá no alcanza si su
# tecnología no está soportada.
TIENDAS_SEMILLA: List[str] = [
    "https://www.oasisgames.cl",
    "https://www.paytowin.cl",
    "https://cardnexus.cl",
    "https://huntercardtcg.com",  # se siembra inactiva: bajó el stock hasta nuevo aviso
    "https://www.catlotus.cl",
    "https://www.reino-eldrazi.cl",
    "https://www.magic4ever.cl",
    "https://www.cartasmagicsur.cl",
    "https://rhysticbazaar.cl",
    "https://gamequest.cl",
    "https://marketplace.scry.cl",  # marketplace: agrega el stock de decenas de vendedores
    "https://lacripta.cl",
    "https://www.cartaslafortaleza.cl",
    "https://gameofmagicsingles.cl",
    "https://www.tiendalacomarca.cl",
    "https://www.cardkingdom.com",
]

# Solo se cargan copias jugables y en un idioma que el mercado local cotiza:
# una carta japonesa o dañada distorsiona el Dólar Efectivo del mazo.
ESTADOS_ACEPTADOS = frozenset({"NM", "LP"})
IDIOMAS_ACEPTADOS = frozenset({"EN", "ES"})


def generar_run_id() -> str:
    """Identificador de corrida en UTC (`YYYYMMDD_HHMMSS`).

    UTC, igual que `fecha_extraccion`: el orden lexicográfico de este id es el
    criterio cronológico de las consultas analíticas y con hora local el cambio
    de horario de verano podría romper la monotonía.
    """
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def sincronizar_dimensiones(
    session: Session,
    tiendas_target: List[str],
    cartas_target: Dict[str, str],
) -> None:
    """Deja `dim_tiendas` y `dim_cartas` alineadas con el catálogo objetivo.

    Lee las dos dimensiones completas de una sola vez en lugar de preguntar por
    cada fila: son tablas de decenas de filas, cargarlas enteras cuesta dos
    consultas y evita ~180 `SELECT` por corrida.
    """
    logger.info("Sincronizando dimensiones (Tiendas y Cartas) en la BD...")

    urls_existentes = {url.rstrip("/") for (url,) in session.query(Tienda.url_base).all()}
    nuevas_tiendas = 0
    for url in tiendas_target:
        if url.rstrip("/") in urls_existentes:
            continue
        nombre_limpio = urllib.parse.urlparse(url).netloc.replace("www.", "")
        session.add(Tienda(nombre=nombre_limpio, url_base=url))
        nuevas_tiendas += 1

    # El tipo (carta o token) vive en la wishlist, no en el `{nombre: mazo}`
    # que recorre el resto del pipeline; se consulta acá para que `dim_cartas`
    # lo herede. Un nombre que no está en la wishlist (una corrida acotada a
    # mano, las pruebas) es una carta.
    tipos = tipos_wishlist(session, cartas_target.keys())

    cartas_existentes = {carta.nombre: carta for carta in session.query(Carta).all()}
    nuevas_cartas = 0
    for nombre, mazo in cartas_target.items():
        carta_db = cartas_existentes.get(nombre)
        if carta_db is None:
            session.add(Carta(nombre=nombre, mazo=mazo, tipo=tipos[nombre]))
            nuevas_cartas += 1
        else:
            carta_db.mazo = mazo  # Actualiza el mazo por si cambiaste la carta de mazo
            carta_db.tipo = tipos[nombre]

    session.commit()
    logger.info(
        f"Dimensiones sincronizadas: {nuevas_tiendas} tienda(s) y {nuevas_cartas} carta(s) nuevas."
    )


def agrupar_tiendas_por_motor(
    tiendas_target: List[str],
    tasa_usd_clp: float,
) -> Dict[str, Dict[str, Any]]:
    """Asigna cada tienda a su extractor y agrupa las que comparten motor.

    Una sola instancia por motor atiende todas sus tiendas, porque el patrón de
    concurrencia ("tiendas en paralelo / cartas en serie") vive dentro de
    `BaseExtractor.extraer_precios_batch`.

    `tasa_usd_clp` se resuelve una vez por corrida y baja hasta el extractor de
    Card Kingdom: es el único que cotiza en USD y necesita convertir.
    """
    logger.info("Determinando motor de extracción por tienda...")
    tiendas_por_extractor: Dict[str, Dict[str, Any]] = {}

    for url in tiendas_target:
        extractor: Optional[BaseExtractor] = ExtractorFactory.obtener_extractor(url, tasa_usd_clp)
        if extractor is None:
            logger.warning(f"No hay extractor configurado para la tienda: {url}")
            continue

        ext_name = extractor.__class__.__name__
        if ext_name not in tiendas_por_extractor:
            tiendas_por_extractor[ext_name] = {"instancia": extractor, "urls": []}
        tiendas_por_extractor[ext_name]["urls"].append(url)

    return tiendas_por_extractor


def _fecha_benchmark(tiendas_por_extractor: Dict[str, Dict[str, Any]]) -> Optional[date]:
    """De cuándo es el pricelist con el que Card Kingdom midió esta corrida.

    None si Card Kingdom no participó (corrida acotada a otras tiendas).
    """
    for datos in tiendas_por_extractor.values():
        if isinstance(datos["instancia"], CardKingdomExtractor):
            return datos["instancia"].pricelist_fecha
    return None


async def ejecutar_todos_los_motores(
    tiendas_por_extractor: Dict[str, Dict[str, Any]],
    cartas_nombres: List[str],
) -> List[Dict]:
    """Lanza todos los motores a la red simultáneamente y aplana sus resultados."""
    tareas = []
    for ext_name, ext_data in tiendas_por_extractor.items():
        logger.info(f"Preparando motor {ext_name} para {len(ext_data['urls'])} tiendas...")
        tareas.append(ext_data["instancia"].extraer_precios_batch(ext_data["urls"], cartas_nombres))

    resultados_agrupados = await asyncio.gather(*tareas)

    return [item for sublist in resultados_agrupados for item in sublist]


def _precargar_dimensiones(session: Session) -> Tuple[Dict[str, int], Dict[str, int]]:
    """Trae las claves subrogadas de ambas dimensiones a diccionarios en RAM.

    Antes la carga resolvía `tienda_id` y `carta_id` con un `SELECT` por fila
    (~19.000 consultas por corrida). Las dimensiones son chicas y estables
    dentro de una corrida, así que se leen una vez y se indexan en memoria.

    Las URLs se indexan sin la barra final porque `BaseExtractor` la recorta al
    construir cada resultado y `dim_tiendas` la guarda tal como se escribió.
    """
    mapa_tiendas = {
        url.rstrip("/"): tienda_id
        for url, tienda_id in session.query(Tienda.url_base, Tienda.id).all()
    }
    mapa_cartas = {
        nombre: carta_id for nombre, carta_id in session.query(Carta.nombre, Carta.id).all()
    }

    logger.info(
        f"Dimensiones precargadas en memoria: {len(mapa_tiendas)} tiendas, {len(mapa_cartas)} cartas."
    )
    return mapa_tiendas, mapa_cartas


def _agregar_al_grano(filas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Colapsa las ofertas indistinguibles al grano declarado de `fact_precios`.

    El grano es "una oferta por corrida, tienda, impresión y precio", así que
    acá solo se juntan filas idénticas en todos esos campos: dos vendedores del
    marketplace con la misma carta al mismo precio, o una tienda que lista una
    fila por copia. Lo que queda es una fila con `stock` sumado.

    Las mismas cartas a **precios distintos** siguen siendo filas separadas: son
    ofertas distintas, y aplanarlas al mínimo borraría la dispersión de precios
    que es justamente lo que hace falta para saber si el mejor precio es una
    ganga aislada o el precio de mercado.
    """
    agrupadas: Dict[tuple, Dict[str, Any]] = {}

    for fila in filas:
        clave = (
            fila["tienda_id"], fila["carta_id"], fila["edicion"], fila["idioma"],
            fila["acabado"], fila["estado"], fila["variantes"], fila["precio_clp"],
        )
        previa = agrupadas.get(clave)

        if previa is None:
            agrupadas[clave] = fila
        else:
            previa["stock"] = _sumar_stock(previa["stock"], fila["stock"])
            # La URL de la primera gana: son ofertas equivalentes y la del
            # marketplace apunta a un vendedor concreto, así que da igual cuál,
            # pero conservar una es mejor que quedarse sin ninguna.
            previa["url_oferta"] = previa["url_oferta"] or fila["url_oferta"]

    return list(agrupadas.values())


def _sumar_stock(a: Optional[int], b: Optional[int]) -> Optional[int]:
    """Suma dos cantidades tratando None como "no declarado", no como cero."""
    if a is None:
        return b
    if b is None:
        return a
    return a + b


def cargar_precios(session: Session, datos_extraidos: List[Dict], run_id: str) -> int:
    """Transforma los títulos de tienda en hechos y los inserta en `fact_precios`.

    Devuelve la cantidad de filas insertadas. Resuelve las claves contra los
    diccionarios precargados y emite un único INSERT masivo, en vez de un
    `session.add()` con dos `SELECT` por registro.

    Las ofertas indistinguibles se agregan antes de insertar
    (`_agregar_al_grano`): el índice único de `fact_precios` las rechazaría, y
    rechazar el INSERT masivo entero por un duplicado perdería la corrida.
    """
    logger.info("Aplicando transformaciones RegEx y cargando a la base de datos...")
    mapa_tiendas, mapa_cartas = _precargar_dimensiones(session)

    filas: List[Dict[str, Any]] = []
    descartados_filtro = 0
    descartados_sin_dimension = 0

    for registro in datos_extraidos:
        atributos = parsear_atributos_carta(registro["titulo_tienda"])

        if (
            atributos["estado"] not in ESTADOS_ACEPTADOS
            or atributos["idioma"] not in IDIOMAS_ACEPTADOS
        ):
            descartados_filtro += 1
            logger.debug(
                f"Descartado por estado/idioma ({atributos['estado']}/{atributos['idioma']}): "
                f"{registro['titulo_tienda']}"
            )
            continue

        tienda_id = mapa_tiendas.get(registro["tienda_url"].rstrip("/"))
        carta_id = mapa_cartas.get(registro["carta_nombre"])

        # Antes esto reventaba con AttributeError sobre None y tumbaba la corrida
        # entera; un registro huérfano solo debe perderse a sí mismo.
        if tienda_id is None or carta_id is None:
            descartados_sin_dimension += 1
            logger.warning(
                "Registro sin dimensión en la BD, se omite: "
                f"tienda={registro['tienda_url']!r} carta={registro['carta_nombre']!r}"
            )
            continue

        filas.append(
            {
                "ejecucion_id": run_id,
                "carta_id": carta_id,
                "tienda_id": tienda_id,
                "edicion": atributos["edicion"],
                "idioma": atributos["idioma"],
                "acabado": atributos["acabado"],
                "estado": atributos["estado"],
                "variantes": atributos["variantes"],
                "precio_clp": registro["precio_clp"],
                # Los extractores viejos no los traían: `.get` los deja en None,
                # que en la tabla significa "la tienda no lo publica".
                "stock": registro.get("stock"),
                "url_oferta": registro.get("url_oferta"),
            }
        )

    agregadas = _agregar_al_grano(filas)
    colapsadas = len(filas) - len(agregadas)

    # Un solo INSERT por lotes: `insert()` de ORM aplica igual el default de
    # `fecha_extraccion`, así que la marca de tiempo sigue siendo UTC.
    if agregadas:
        session.execute(insert(HistorialPrecio), agregadas)
    session.commit()

    logger.info(
        f"Carga a la base de datos exitosa: {len(agregadas)} filas insertadas, "
        f"{colapsadas} ofertas idénticas agregadas por stock, "
        f"{descartados_filtro} descartadas por estado/idioma, "
        f"{descartados_sin_dimension} sin dimensión asociada."
    )
    return len(agregadas)


def registrar_cobertura(
    session: Session,
    datos_extraidos: List[Dict],
    run_id: str,
    tiendas_target: List[str],
    cartas_buscadas: int,
) -> Dict[str, int]:
    """Anota en `fact_corrida_tienda` cuántas cartas trajo cada tienda.

    Se recorre `tiendas_target` y no los datos extraídos a propósito: una tienda
    que no devolvió **nada** es justamente la que hay que registrar con cero, y
    si solo miráramos los resultados no aparecería ninguna fila suya.

    No hace falta instrumentar los extractores: la cobertura sale de contar las
    cartas distintas por tienda sobre lo que ya devolvieron.

    Devuelve `{url de tienda: cartas con oferta}`, que el pipeline usa para
    cerrar la corrida.
    """
    mapa_tiendas, _ = _precargar_dimensiones(session)

    cartas_por_tienda: Dict[str, set] = {}
    ofertas_por_tienda: Dict[str, int] = {}
    for registro in datos_extraidos:
        url = registro["tienda_url"].rstrip("/")
        cartas_por_tienda.setdefault(url, set()).add(registro["carta_nombre"])
        ofertas_por_tienda[url] = ofertas_por_tienda.get(url, 0) + 1

    filas: List[Dict[str, Any]] = []
    cobertura: Dict[str, int] = {}

    for url_bruta in tiendas_target:
        url = url_bruta.rstrip("/")
        tienda_id = mapa_tiendas.get(url)
        con_oferta = len(cartas_por_tienda.get(url, ()))
        cobertura[url] = con_oferta

        if tienda_id is None:
            logger.warning(f"Sin fila en `dim_tiendas` para {url!r}: no se registra su cobertura.")
            continue

        filas.append({
            "ejecucion_id": run_id,
            "tienda_id": tienda_id,
            "cartas_buscadas": cartas_buscadas,
            "cartas_con_oferta": con_oferta,
            "ofertas": ofertas_por_tienda.get(url, 0),
        })

    if filas:
        session.execute(insert(CorridaTienda), filas)
    session.commit()

    degradadas = [url for url, n in cobertura.items() if n == 0]
    if degradadas:
        logger.warning(
            f"Tiendas sin una sola carta en esta corrida: {', '.join(sorted(degradadas))}."
        )

    return cobertura


def _generar_reporte_del_dia() -> None:
    """Dispara el reporte de oportunidades sobre los datos recién cargados.

    Import diferido a propósito: `reporte_oportunidades` vive en la raíz del
    repo, fuera del paquete `src`, así que importarlo a nivel de módulo ataría
    la importabilidad de `src.pipeline` a que la raíz esté en `sys.path`.
    """
    logger.info("Generando reporte de oportunidades del día...")
    try:
        from reporte_oportunidades import generar_reporte

        generar_reporte(engine=engine)
    except Exception as e:
        # Un fallo en el reporte no debe marcar como fallida la extracción/carga.
        logger.error(f"No se pudo generar el reporte de oportunidades: {e}", exc_info=True)


def _enviar_alertas(run_id: str, url_movil: Optional[str] = None) -> None:
    """Avisa por Telegram lo que cambió con esta corrida (`src/alertas.py`).

    Igual que el reporte: un fallo acá no marca como fallida una extracción y
    carga que ya terminaron bien. Sin `telegram.env` no manda nada.
    """
    try:
        from src.alertas import enviar_alertas_de_corrida

        enviar_alertas_de_corrida(engine, run_id, url_movil=url_movil)
    except Exception as e:
        logger.error(f"No se pudieron enviar las alertas por Telegram: {e}", exc_info=True)


def _publicar_foto_movil() -> Optional[str]:
    """Publica en Cloudflare la foto del carrito para el móvil (`src/movil.py`).

    Igual que las alertas: un fallo acá no marca como fallida una corrida que ya
    cargó bien. Sin `cloudflare.env` no publica nada. Devuelve dónde quedó.
    """
    try:
        from src.movil import publicar_foto

        return publicar_foto(engine)
    except Exception as e:
        logger.error(f"No se pudo publicar la foto para el móvil: {e}", exc_info=True)
        return None


def _mantener_base() -> None:
    """Estadísticas del planificador, respaldo y, una vez al mes, revisión de índices.

    Va al final, cuando la foto y las alertas ya salieron: nada de esto puede
    atrasarlas. Cada paso falla por su cuenta y ninguno marca como fallida una
    corrida que ya cargó (`src/db/respaldo.py`, `src/db/indices.py`).
    """
    from src.db import indices, respaldo

    pasos = (
        ("actualizar las estadísticas de la base", lambda: indices.actualizar_estadisticas(engine)),
        ("respaldar la base", lambda: respaldo.respaldar_motor(engine)),
        ("revisar los índices", lambda: indices.revisar_si_toca(engine)),
    )
    for descripcion, paso in pasos:
        try:
            paso()
        except Exception as e:
            logger.error(f"No se pudo {descripcion}: {e}", exc_info=True)


def _marcar_fallida(session: Session, run_id: str, corrida_abierta: bool) -> None:
    """Deja la corrida como `fallida` sin tapar el error que la tumbó.

    Si el cierre falla también, se anota y se sigue: perder el estado de la
    corrida es malo, pero enmascarar la excepción original con una de la base
    dejaría el problema real fuera del log.
    """
    if not corrida_abierta:
        return

    try:
        cerrar_ejecucion(session, run_id, estado=estados_corrida.FALLIDA)
    except Exception as e:
        logger.error(f"No se pudo marcar la corrida {run_id} como fallida: {e}")


def ejecutar_pipeline(
    tiendas_target: Optional[List[str]] = None,
    cartas_target: Optional[Dict[str, str]] = None,
    generar_reporte_final: bool = True,
    forzar: bool = False,
) -> str:
    """Corre el pipeline completo: extracción, carga y reporte del día.

    Sin argumentos, todo sale de la base: las tiendas con `activa` en
    `dim_tiendas`, el catálogo de `dim_wishlist` y la tasa de `dim_tasa_cambio`.
    `tiendas_target` y `cartas_target` existen para acotar una corrida puntual
    —el selector del dashboard, o una prueba— sin tocar la configuración.

    El disparo es exclusivo **entre procesos**: si `dim_ejecucion` tiene una
    corrida `en_curso` viva (su proceso existe, o sin PID registrado, menos de
    `HORAS_CORRIDA_VIVA`), se aborta con `CorridaEnCurso` antes de tocar la red.
    La corrida guarda su PID para eso. Hace falta porque la corrida
    programada y la del dashboard no se conocen entre sí. `forzar` lo salta,
    para cuando se sabe que esa `en_curso` es el rastro de una corrida muerta.

    La corrida queda registrada en `dim_ejecucion` con la tasa que usó y cómo
    terminó. Ese registro se abre **después** de resolver la configuración (sin
    tasa no hay corrida que registrar) y **antes** de salir a la red, porque
    `fact_precios.ejecucion_id` es clave foránea contra esa tabla.

    Devuelve el `ejecucion_id` de la corrida.
    """
    run_id = generar_run_id()
    logger.info(f"=== INICIANDO PIPELINE MTG TRACKER | RUN ID: {run_id} ===")

    # Solo para arrancar una base nueva: el dueño del esquema es Alembic
    # (`uv run alembic upgrade head`). No sustituye a las migraciones.
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    corrida_abierta = False

    try:
        # Ambas lecturas van antes de tocar la red: si falta el catálogo o la
        # tasa, la corrida aborta sin haber molestado a ninguna tienda.
        # Una selección explícita se valida contra `dim_tiendas`: así un dominio
        # mal tipeado falla acá y no después de diez minutos de corrida.
        if tiendas_target is None:
            tiendas_target = obtener_tiendas_activas(session)
            modo = estados_corrida.COMPLETA
        else:
            tiendas_target = resolver_seleccion(session, tiendas_target)
            modo = estados_corrida.SELECCION
            logger.info(f"Corrida acotada a {len(tiendas_target)} tienda(s) por selección explícita.")
        if cartas_target is None:
            cartas_target = obtener_wishlist_activa(session)
        tasa_usd_clp = obtener_tasa_vigente(session)
        logger.info(f"Tasa CLP/USD vigente para esta corrida: {tasa_usd_clp}")

        # Un sondeo vivo recorre las mismas tiendas: se espera a que termine.
        # La corrida programada y la consola no pasan por la API, que ya los
        # hacía excluyentes solo entre lo que ella lanza (src/cerrojo_sondeo.py).
        if not forzar:
            cerrojo_sondeo.esperar_sondeo()

        viva = estados_corrida.corrida_en_curso(session)
        if viva is not None and not forzar:
            motivo = (
                f"su proceso {viva.pid} sigue vivo" if viva.pid is not None
                else f"empezó hace menos de {estados_corrida.HORAS_CORRIDA_VIVA} h"
            )
            raise estados_corrida.CorridaEnCurso(
                f"La corrida {viva.ejecucion_id} sigue en curso ({motivo}). "
                "Si sabes que murió, repite con --forzar."
            )

        abrir_ejecucion(session, run_id, tasa_usd_clp, len(tiendas_target), modo, pid=os.getpid())
        corrida_abierta = True

        sincronizar_dimensiones(session, tiendas_target, cartas_target)

        tiendas_por_extractor = agrupar_tiendas_por_motor(tiendas_target, tasa_usd_clp)

        logger.info("Lanzando todos los extractores a la red simultáneamente...")
        datos_extraidos = asyncio.run(
            ejecutar_todos_los_motores(tiendas_por_extractor, list(cartas_target.keys()))
        )

        filas_cargadas = cargar_precios(session, datos_extraidos, run_id)

        # La salud por tienda, que es donde el daño ocurre de verdad: una que
        # respondió a medias avanza igual su snapshot vigente. Queda en
        # `fact_corrida_tienda` y la analítica la usa para descartarla.
        cobertura = registrar_cobertura(
            session, datos_extraidos, run_id, tiendas_target, len(cartas_target)
        )
        tiendas_con_datos = sum(1 for n in cobertura.values() if n > 0)

        cerrar_ejecucion(
            session, run_id,
            tiendas_con_datos=tiendas_con_datos,
            filas_cargadas=filas_cargadas,
            benchmark_fecha=_fecha_benchmark(tiendas_por_extractor),
        )

        if generar_reporte_final:
            _generar_reporte_del_dia()
            # La foto va antes que la alerta: el botón "Abrir el carrito" de
            # la alerta tiene que llevar a los precios de esta corrida.
            url_movil = _publicar_foto_movil()
            _enviar_alertas(run_id, url_movil)
            _mantener_base()

    except (
        WishlistVacia, SinTiendasActivas, TasaCambioNoDisponible, BenchmarkNoDisponible,
        estados_corrida.CorridaEnCurso,
    ) as e:
        # Faltan datos de configuración o el benchmark, o ya hay otra corrida:
        # no hay corrida posible y hay que enterarse ahora. Se propaga para que
        # el proceso termine con código de salida distinto de cero y el
        # programador lo marque como fallido, en vez de anotarlo en el log y
        # salir "exitoso" sin haber hecho nada.
        logger.error(f"Falta un insumo crítico, se aborta la corrida: {e}")
        session.rollback()
        _marcar_fallida(session, run_id, corrida_abierta)
        raise
    except Exception as e:
        logger.error(f"Fallo crítico en el pipeline: {e}", exc_info=True)
        session.rollback()
        _marcar_fallida(session, run_id, corrida_abierta)
    finally:
        session.close()
        logger.info("=== PIPELINE FINALIZADO ===")

    return run_id
