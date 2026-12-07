"""
Lógica de negocio de "Dólar Efectivo".

Compara el precio local (CLP) de cada carta contra el benchmark internacional
de Card Kingdom (USD) para determinar el tipo de cambio implícito que se está
pagando en cada tienda local. Es la fuente única de esta lógica: tanto
la app web (`src/api`) como `reporte_oportunidades.py` la reutilizan para no divergir
en los umbrales/tasa de cambio (CLAUDE.md, Reglas de Negocio Críticas #3).
"""
import re
from datetime import datetime
from typing import Dict, Optional, Set, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.db.entregas import entregas_por_tienda, es_del_administrador
from src.db.exclusiones import clave_oferta, claves_excluidas
from src.db.impresiones import alias_locales_por_token, alias_por_token
from src.db.models import Tienda
from src.db.wishlist import SEPARADOR_MAZOS
from src.utils.parsers import marco_de, normalizar_edicion

# Umbrales de evaluación del Dólar Efectivo (CLAUDE.md #4): fuente única para
# dashboard y reportes. La tasa CLP/USD contra la que se compara NO vive acá:
# es un dato con historial, se lee de `dim_tasa_cambio` y entra como parámetro
# `tasa_ref`, para que cada vista declare con qué tasa está comparando.
UMBRAL_CONVENIENTE = 800
UMBRAL_MERCADO = 850

# A partir de cuántos días el pricelist de Card Kingdom se considera viejo. Los
# precios de referencia no se mueven en horas (Reglas #1), pero sí en semanas.
# Lo usan el dashboard (aviso en la tabla de frescura) y las alertas (renovar
# el pase).
DIAS_BENCHMARK_VIEJO = 3

# Cuántas cartas se asumen por pedido al prorratear la entrega (CLAUDE.md,
# Reglas de Negocio #7). Se cobra por PEDIDO, no por carta: cargarle los $4.000
# completos a cada carta supondría un pedido de una sola, y no cargarlos hace
# ganar siempre a la tienda con el despacho más caro. Seis es el
# tamaño típico de un pedido de reposición de mazo; las vistas pueden pasar otro.
CANASTA_CARTAS = 6

# Preferencia de compra entre ofertas de la misma carta: el idioma manda sobre
# el estado, así que una EN/LP se prefiere a una ES/NM. Sale de cómo compra el
# usuario, no de una regla de mercado.
#
# El **acabado no entra a propósito**. Foil y Normal compiten solo por precio.
# Hay foils poco comunes que sí valdrían una preferencia, pero son un puñado de
# casos y modelarlos pedía distinguir "foil normal" de "foil especial", que es
# un dato que ninguna tienda publica de forma parseable.
#
# Lo que no esté en la tabla (un idioma que `parsear_atributos_carta` no
# reconoce, un estado raro) cae al final: se prefiere lo conocido.
ORDEN_PREFERENCIA = {
    ("EN", "NM"): 0,
    ("EN", "LP"): 1,
    ("ES", "NM"): 2,
    ("ES", "LP"): 3,
}
_RANGO_DESCONOCIDO = max(ORDEN_PREFERENCIA.values()) + 1

# Cuánto más caro puede ser la oferta preferida para que igual gane, como
# fracción del precio de la más barata de esa carta.
#
# Sin tolerancia la preferencia sale carísima en los casos extremos y gratis en
# la mayoría, que es justo el problema: medido sobre el snapshot del 2026-08-30,
# aplicarla sin límite cambiaba 11 de 76 cartas por $12.125 CLP, pero cinco de
# esas once costaban menos de $200 y tres costaban entre $1.840 y $5.092
# (`Tribute to the World Tree`: +32% por pasar de ES/NM a EN/NM). Con 15% se
# quedan los cambios baratos y se descartan los tres caros.
#
# Es configuración y no historial: el dashboard lo mueve en vivo con un slider,
# y mover el número re-evalúa también las corridas ya cargadas.
TOLERANCIA_PREFERENCIA = 0.15

# marketplace.scry.cl no es una tienda sino decenas de vendedores bajo un mismo
# dominio, y **cada vendedor es un pedido aparte**: su propio despacho, su
# propio umbral de envío gratis y su propia coordinación. Tratarlos como una
# sola tienda le regalaba una ventaja que ninguna tienda real tiene, y no es
# menor: medido el 2026-08-30, 54 de las 76 cartas ganadoras salían de ahí,
# repartidas entre 27 vendedores distintos, 16 de los cuales vendían UNA carta.
# Se contaban como un pedido con un despacho.
DOMINIO_MARKETPLACE = "marketplace.scry.cl"

# El vendedor no está en `fact_precios` —no hay columna— pero sí en la URL de la
# oferta (`marketplace.scry.cl/<vendedor>/<carta>`), en el 100% de las filas del
# snapshot medido. Se recupera de ahí en vez de migrar el esquema, porque es un
# dato de presentación del marketplace y no un hecho nuevo.
_VENDEDOR_EN_URL = re.compile(r"//(?:www\.)?" + DOMINIO_MARKETPLACE.replace(".", r"\.") + r"/([^/?#]+)")

# Cuántas cartas se asumen por pedido **a un mismo vendedor** del marketplace.
# No se puede usar `CANASTA_CARTAS`: la canasta modela un pedido a una tienda
# con catálogo, y a un vendedor suelto no se le compran seis cartas. La mediana
# medida es 1 (16 de 27 vendedores aportaban una sola carta) y el promedio 2.
# Se elige 1, que es el peor caso y el más común a la vez.
CANASTA_MARKETPLACE = 1

# Columnas de condiciones comerciales que aportan `dim_tiendas` (la comisión) y
# `dim_tienda_entrega` (el costo de recibir la carta). Si el DataFrame no las
# trae (por ejemplo, uno armado a mano en las pruebas), la tienda se trata como
# si no cobrara nada extra.
_COLUMNAS_CONDICIONES = ("Costo_Entrega", "Entrega_Gratis_Desde", "Comision_Pct", "Descuento_Pct")

# Cobertura mínima que se le exige a la corrida de una tienda para tomarla como
# su snapshot vigente, medida contra la MEDIANA de las `VENTANA_COBERTURA`
# corridas anteriores de esa misma tienda (`fact_corrida_tienda`). Por debajo
# de eso la corrida se descarta y manda la anterior sana.
#
# Es contra su propia historia y no contra las demás tiendas porque una tienda
# chica tiene cobertura baja de forma legítima; lo que delata un bloqueo o un
# buscador caído es que *se le derrumbe respecto de sí misma*. La mitad es
# deliberadamente permisivo: el costo de descartar de más es mostrar precios de
# ayer, y el de descartar de menos es que desaparezcan cartas sin aviso.
UMBRAL_COBERTURA = 0.5

# Cuántas corridas anteriores forman la vara. Antes la vara era la MEJOR
# cobertura de toda la historia, y eso supone que la wishlist cambia de tamaño
# pero no de contenido: el 2026-10-31 una corrida con tres mazos encendidos
# (staples que toda tienda tiene: Sol Ring, shocklands, fetchlands) dejó
# récords de 50/87 en cartaslafortaleza y 56/87 en gamequest. Apagados esos
# mazos, su cobertura normal (10/73, 20/73) quedó bajo la mitad del récord, y
# desde entonces ninguna corrida suya era "sana": el carrito siguió con los
# precios del 31-10 y las alertas las daban por caídas. La mediana de las
# últimas 10 absorbe una corrida atípica y sigue la wishlist que hay, y sobre el
# historial completo detecta las mismas caídas reales (cardnexus 2026-08-30,
# marketplace 2026-09-18 a 22, lacripta 2026-10-22) sin ninguna de las falsas.
VENTANA_COBERTURA = 10

# Estados de corrida cuyos datos no pueden ser el snapshot vigente de nadie.
# `historica` (las anteriores a `dim_ejecucion`) sí entra: es lo único que hay
# para ese período y no hay motivo para sospechar de ella.
ESTADOS_NO_VIGENTES = ("fallida", "en_curso")


def construir_query_precios_vigentes(umbral_cobertura: float = UMBRAL_COBERTURA) -> str:
    """Arma la consulta del snapshot vigente para un umbral de cobertura dado.

    Es una función y no una constante porque el umbral entra interpolado: son
    floats de este módulo, nunca entrada de usuario, y SQLite no acepta
    parámetros dentro de un CTE con ventana de forma portable.
    """
    return _construir_query_precios(umbral_cobertura, solo_vigentes=True)


def construir_query_precios_historicos(
    umbral_cobertura: float = UMBRAL_COBERTURA, desde_ejecucion: Optional[str] = None
) -> str:
    """La misma consulta, pero con **todas** las corridas sanas y no solo la última.

    Es la base de la serie histórica (`src.analytics.historico`): comparte con
    el snapshot vigente el criterio de qué corrida es utilizable —estado y
    cobertura—, porque una corrida que no representa a la tienda hoy tampoco la
    representaba ese día. Cada fila trae además de qué corrida es
    (`Ejecucion`, `Fecha_Corrida`) y con qué tasa se convirtió (`Tasa_Corrida`).

    `desde_ejecucion` acota por prefijo de `ejecucion_id` (`YYYYMMDD...`), que
    es cronológico por construcción; llega ya formateado desde el código, nunca
    del usuario.
    """
    return _construir_query_precios(
        umbral_cobertura, solo_vigentes=False, desde_ejecucion=desde_ejecucion
    )


def _construir_query_precios(
    umbral_cobertura: float, solo_vigentes: bool, desde_ejecucion: Optional[str] = None
) -> str:
    estados = ", ".join(f"'{estado}'" for estado in ESTADOS_NO_VIGENTES)
    if desde_ejecucion is not None and not re.fullmatch(r"[0-9_]+", desde_ejecucion):
        raise ValueError(f"desde_ejecucion inválido: {desde_ejecucion!r}")
    filtro_desde = (
        f"AND p.ejecucion_id >= '{desde_ejecucion}'" if desde_ejecucion else ""
    )

    # En modo vigente cada tienda aporta solo su última corrida usable; en modo
    # histórico aporta todas, y la corrida pasa a ser parte del grano.
    join_corridas = (
        """JOIN UltimaExtraccionPorTienda ue
            ON p.tienda_id = ue.tienda_id
            AND p.ejecucion_id = ue.last_run"""
        if solo_vigentes else
        """JOIN CorridasUsables cu
            ON p.tienda_id = cu.tienda_id
            AND p.ejecucion_id = cu.ejecucion_id"""
    )
    particion_corrida = "" if solo_vigentes else "ejecucion_id, "
    columnas_corrida = "" if solo_vigentes else (
        "ejecucion_id AS Ejecucion, inicio_utc AS Fecha_Corrida, tasa_usd_clp AS Tasa_Corrida,"
    )

    return f"""
    WITH Cobertura AS (
        -- La cobertura de cada corrida de cada tienda, numerada en orden. Se usa
        -- la RAZÓN y no la cantidad para que agrandar la wishlist no haga ver
        -- como degradadas a todas las corridas viejas.
        SELECT tienda_id, ejecucion_id,
               CAST(cartas_con_oferta AS REAL) / cartas_buscadas AS ratio,
               ROW_NUMBER() OVER (PARTITION BY tienda_id ORDER BY ejecucion_id) AS n
        FROM fact_corrida_tienda
        WHERE cartas_buscadas > 0
    ),
    CoberturasPrevias AS (
        -- Las {VENTANA_COBERTURA} corridas anteriores de la misma tienda, ordenadas
        -- por cobertura para sacar la mediana (SQLite no tiene MEDIAN).
        SELECT c.tienda_id, c.ejecucion_id, c.ratio, p.ratio AS ratio_previa,
               ROW_NUMBER() OVER (
                   PARTITION BY c.tienda_id, c.ejecucion_id ORDER BY p.ratio
               ) AS k,
               COUNT(*) OVER (PARTITION BY c.tienda_id, c.ejecucion_id) AS total
        FROM Cobertura c
        JOIN Cobertura p
          ON p.tienda_id = c.tienda_id
         AND p.n BETWEEN c.n - {VENTANA_COBERTURA} AND c.n - 1
    ),
    CoberturaReferencia AS (
        SELECT tienda_id, ejecucion_id, MAX(ratio) AS ratio,
               AVG(CASE WHEN k IN ((total + 1) / 2, (total + 2) / 2)
                        THEN ratio_previa END) AS mediana_previa
        FROM CoberturasPrevias
        GROUP BY tienda_id, ejecucion_id
    ),
    CorridasDegradadas AS (
        -- Bajo el corte contra la mediana de sus corridas recientes. La primera
        -- corrida de una tienda no tiene contra qué compararse y entra.
        SELECT ejecucion_id, tienda_id
        FROM CoberturaReferencia
        WHERE ratio < {umbral_cobertura} * mediana_previa
        UNION
        -- Cero cartas en una tienda que alguna vez trajo algo es una caída aunque
        -- dure: sin esto, tras media ventana de corridas en cero la mediana
        -- también es cero y la caída pasaría por normal.
        SELECT c.ejecucion_id, c.tienda_id
        FROM Cobertura c
        WHERE c.ratio = 0
          AND EXISTS (
              SELECT 1 FROM Cobertura p
              WHERE p.tienda_id = c.tienda_id AND p.n < c.n AND p.ratio > 0
          )
    ),
    CorridasUsables AS (
        -- Una corrida entra si terminó en un estado utilizable y si, para ESTA
        -- tienda, no quedó degradada. Las corridas anteriores a
        -- `fact_corrida_tienda` no tienen cobertura registrada y por lo tanto
        -- no se pueden juzgar: entran.
        SELECT p.ejecucion_id, p.tienda_id
        FROM fact_precios p
        JOIN dim_ejecucion e ON e.ejecucion_id = p.ejecucion_id
        WHERE e.estado NOT IN ({estados})
          {filtro_desde}
          AND NOT EXISTS (
              SELECT 1 FROM CorridasDegradadas d
              WHERE d.ejecucion_id = p.ejecucion_id AND d.tienda_id = p.tienda_id
          )
        GROUP BY p.ejecucion_id, p.tienda_id
    ),
    UltimaExtraccionPorTienda AS (
        SELECT tienda_id, MAX(ejecucion_id) AS last_run
        FROM CorridasUsables
        GROUP BY tienda_id
    ),
    Membresias AS (
        -- Cada carta en cada mazo (2026-11-08: una carta puede estar en varios, de
        -- varias personas). Pendiente: está en el mazo, el mazo está encendido y a
        -- su dueño le falta: no la marcó a mano (`dim_coleccion`) ni tiene una copia
        -- que no sea proxy (`dim_copia`, importada de ManaBox, 2026-11-15). Una copia
        -- por persona. Es la misma regla que `src.db.wishlist.quien_la_tiene`/`se_busca`.
        SELECT
            mc.carta_nombre, mz.nombre AS mazo, mz.dueno, mc.en_mazo,
            CASE WHEN mc.en_mazo = 1 AND mz.activo = 1 AND NOT EXISTS (
                SELECT 1 FROM dim_coleccion co
                WHERE co.dueno = mz.dueno AND co.carta_nombre = mc.carta_nombre
            ) AND NOT EXISTS (
                SELECT 1 FROM dim_copia cp
                WHERE cp.dueno = mz.dueno AND cp.carta_nombre = mc.carta_nombre
                  AND cp.proxy = 0 AND cp.cantidad > 0
            ) THEN 1 ELSE 0 END AS pendiente
        FROM dim_mazo_carta mc
        JOIN dim_mazo mz ON mz.id = mc.mazo_id
    ),
    MazosPorCarta AS (
        SELECT
            carta_nombre,
            SUM(pendiente) AS pendientes,
            GROUP_CONCAT(CASE WHEN pendiente = 1 THEN mazo END, '{SEPARADOR_MAZOS}') AS mazos_pendientes,
            GROUP_CONCAT(CASE WHEN en_mazo = 1 THEN mazo END, '{SEPARADOR_MAZOS}') AS mazos,
            -- A quiénes les falta: con dos o más, la carta es "compartida" y hay
            -- que comprar una por persona (o avisarle al otro).
            GROUP_CONCAT(DISTINCT CASE WHEN pendiente = 1 THEN dueno END) AS necesitan
        FROM Membresias
        GROUP BY carta_nombre
    ),
    EntregaPreferida AS (
        -- Con qué modalidad se compara cada tienda: la marcada como preferida
        -- y, a falta de una, la más barata. Mismo criterio que
        -- `src.db.entregas.entrega_preferida`. Una tienda sin ninguna modalidad
        -- declarada queda fuera de este CTE y el LEFT JOIN la trata como si la
        -- entrega fuera gratis, que es lo que hacía antes de existir la tabla.
        SELECT
            tienda_id, modalidad, costo, gratis_desde, plazo_dias, comuna,
            ROW_NUMBER() OVER (
                PARTITION BY tienda_id ORDER BY preferida DESC, costo ASC, id ASC
            ) AS orden
        FROM dim_tienda_entrega
    ),
    PreciosVigentes AS (
        SELECT
            p.id,
            p.ejecucion_id,
            e.inicio_utc,
            e.tasa_usd_clp,
            c.nombre AS Carta,
            -- Los mazos que la piden; si ya no la pide ninguno, en los que está.
            COALESCE(mp.mazos_pendientes, mp.mazos) AS Mazo,
            mp.necesitan AS Necesitan,
            -- carta | token. Un token no tiene mazo: lo genera cualquier carta
            -- con el efecto, y eso es lo que dice `Generado_Por` (texto libre
            -- de la wishlist, informativo).
            c.tipo AS Tipo,
            w.generado_por AS Generado_Por,
            -- Si la carta se sigue buscando HOY. Es configuración, no historial:
            -- una carta comprada deja de ofrecerse también en las corridas ya
            -- cargadas. Sin fila en la wishlist no se busca. Si es de algún mazo,
            -- pendiente para alguien, sin mirar su interruptor (que desde el
            -- 2026-12-07 no decide por los mazos de nadie); una carta sin mazos
            -- (suelta, token) depende solo de su interruptor. Igual que `se_busca`.
            CASE WHEN w.carta_nombre IS NOT NULL
                      AND ((mp.carta_nombre IS NULL AND COALESCE(w.activa, 0) = 1)
                           OR mp.pendientes > 0)
                 THEN 1 ELSE 0 END AS Activa,
            t.nombre AS Tienda,
            p.edicion AS Edicion,
            p.acabado AS Acabado,
            p.idioma AS Idioma,
            p.estado AS Estado,
            p.variantes AS Variantes,
            p.precio_clp,
            p.stock,
            p.url_oferta,
            p.fecha_extraccion,
            -- De cuándo es el pricelist de Card Kingdom que midió esa corrida.
            -- Para las tiendas locales es solo el contexto de la corrida; para
            -- la fila de CK es LA fecha de sus precios, que `fecha_extraccion`
            -- no dice (Reglas #1: con el pase vencido se sigue con el caché).
            e.benchmark_fecha,
            -- Condiciones comerciales de la tienda: constantes dentro de cada
            -- grupo, porque dependen solo de `Tienda`.
            t.comision_pct AS Comision_Pct,
            t.descuento_pct AS Descuento_Pct,
            t.descuento_nota AS Descuento_Nota,
            ep.modalidad AS Modalidad_Entrega,
            COALESCE(ep.costo, 0) AS Costo_Entrega,
            ep.gratis_desde AS Entrega_Gratis_Desde,
            ep.plazo_dias AS Plazo_Dias,
            ep.comuna AS Comuna
        FROM fact_precios p
        JOIN dim_cartas c ON p.carta_id = c.id
        JOIN dim_tiendas t ON p.tienda_id = t.id
        LEFT JOIN dim_wishlist w ON w.carta_nombre = c.nombre
        LEFT JOIN MazosPorCarta mp ON mp.carta_nombre = c.nombre
        LEFT JOIN dim_ejecucion e ON e.ejecucion_id = p.ejecucion_id
        LEFT JOIN EntregaPreferida ep ON ep.tienda_id = t.id AND ep.orden = 1
        {join_corridas}
        -- Una tienda desactivada no compite, ni hoy ni en la historia: su último
        -- snapshot sano sigue siendo "el vigente" para siempre (huntercardtcg,
        -- desactivada sin singles, ganaba cartas el 2026-10-04 con precios de
        -- 45 días). Es configuración y no historial, como la comisión: apagarla
        -- re-evalúa también lo ya cargado, y volver a activarla lo recupera.
        WHERE COALESCE(t.activa, 1) = 1
    ),
    OfertaMasBarata AS (
        -- El grano de `fact_precios` incluye el precio, así que una misma
        -- impresión puede traer varias ofertas. La fila que sobrevive es la más
        -- barata, y con ella viajan SU stock y SU enlace: tomarlos de una fila
        -- cualquiera del grupo mandaría a comprar a otro precio.
        -- En el marketplace el grupo es además POR VENDEDOR (la URL lleva al
        -- vendedor y cada uno es un pedido aparte, Reglas #7): quedarse con el
        -- más barato por impresión dejaba a los demás invisibles para el
        -- optimizador de pedido y para las condiciones por vendedor. El
        -- ranking no cambia, porque sigue tomando el mínimo.
        SELECT
            pv.*,
            ROW_NUMBER() OVER (
                PARTITION BY {particion_corrida}Carta, Mazo, Tienda, Edicion, Acabado, Idioma, Estado, Variantes,
                    CASE WHEN Tienda LIKE '%{DOMINIO_MARKETPLACE}%' THEN COALESCE(url_oferta, '') ELSE '' END
                ORDER BY precio_clp ASC, url_oferta IS NULL ASC, id ASC
            ) AS orden_precio,
            MAX(fecha_extraccion) OVER (
                PARTITION BY {particion_corrida}Carta, Mazo, Tienda, Edicion, Acabado, Idioma, Estado, Variantes
            ) AS Fecha_Registro
        FROM PreciosVigentes pv
    )
    SELECT
        {columnas_corrida}
        Carta, Mazo, Necesitan, Tipo, Generado_Por, Activa, Tienda, Edicion, Acabado, Idioma, Estado, Variantes,
        Comision_Pct, Descuento_Pct, Descuento_Nota, Modalidad_Entrega, Costo_Entrega, Entrega_Gratis_Desde,
        Plazo_Dias, Comuna,
        precio_clp AS Precio_CLP,
        stock AS Stock,
        url_oferta AS URL_Oferta,
        Fecha_Registro,
        benchmark_fecha AS Benchmark_Fecha
    FROM OfertaMasBarata
    WHERE orden_precio = 1
    ORDER BY
        {"" if solo_vigentes else "Ejecucion ASC, "}Carta ASC, Precio_CLP ASC
"""


QUERY_PRECIOS_VIGENTES = construir_query_precios_vigentes()


QUERY_ENTREGA_VENDEDORES = """
    SELECT t.nombre AS Tienda, v.vendedor AS Vendedor, v.modalidad AS Modalidad_Entrega,
           v.costo AS Costo_Entrega, v.gratis_desde AS Entrega_Gratis_Desde,
           v.plazo_dias AS Plazo_Dias, v.comuna AS Comuna
    FROM dim_vendedor_entrega v
    JOIN dim_tiendas t ON t.id = v.tienda_id
"""

_COLUMNAS_ENTREGA = ['Modalidad_Entrega', 'Costo_Entrega', 'Entrega_Gratis_Desde', 'Plazo_Dias', 'Comuna']


# --- Qué ofertas pueden ganar ----------------------------------------------
# Dos cosas dejan a una oferta fuera del ranking sin sacarla del detalle, y las
# dos son configuración (re-evalúan el pasado, como la tasa o la entrega):
#
#  * **No es esa impresión.** El nombre de un token agrupa cartas distintas
#    ("Plant Token" son el 0/1 de Zendikar, el 0/2 de Ixalan y el 1/1 de Karlov
#    Manor) y el ranking se quedaba con el más barato, o sea con el que no era.
#    `dim_token_impresion` dice cuáles sirven; ver `src/db/impresiones.py`.
#  * **La rechazaste a mano** (`dim_oferta_excluida`), que es la salida para lo
#    que ninguna regla cubre.
#
# Se marcan en vez de borrarse: la oferta sigue visible en el detalle, con el
# motivo al lado. Una oferta descartada en silencio parece un filtro roto.
MOTIVO_IMPRESION = "otra impresión"
MOTIVO_SIN_EDICION = "impresión sin declarar"
# Un token que se llama igual que una carta, publicado con el set de la carta:
# puede ser el token (el set padre) o la carta misma, y no hay cómo saberlo.
MOTIVO_HOMONIMA = "puede ser la carta homónima"
MOTIVO_RECHAZADA = "rechazada a mano"


def _alias_de_oferta(edicion, estricta: bool = False) -> set:
    """Los textos con los que se puede reconocer la edición de una oferta.

    Es el texto normalizado y, además, cada parte de una edición compuesta:
    Card Kingdom publica "Mystery Booster/The List", que es un solo campo con
    dos sets adentro y nunca calzaría entero contra un alias de Scryfall.
    `estricta` conserva la palabra "tokens" (ver `normalizar_edicion`).
    """
    texto = str(edicion or "")
    partes = [texto, *texto.split("/")]
    return {
        alias for alias in (normalizar_edicion(p, estricta=estricta) for p in partes) if alias
    }


def marcar_elegibilidad(
    df: pd.DataFrame,
    alias_por_token: Optional[Dict[str, set]] = None,
    excluidas: Optional[Set[Tuple[str, str, str]]] = None,
    alias_locales: Optional[Dict[str, set]] = None,
) -> pd.DataFrame:
    """Agrega `Elegible` y `Motivo_Descarte` a un snapshot de ofertas.

    `Elegible` es quién puede **ganar** el ranking. El detalle las sigue
    mostrando todas, porque saber que existe un Plant a $300 que no es el tuyo
    es información, y que desaparezca sin explicación es un misterio.

    Una oferta de un token con impresiones declaradas queda:
      * elegible si su edición calza con alguna impresión aceptada;
      * `otra impresión` si calza con ninguna;
      * `impresión sin declarar` si la tienda no publicó edición — no se puede
        saber si es la correcta, y comprar el token equivocado es justo lo que
        se está evitando. Se muestra, pero no gana.

    Sin impresiones declaradas para ese nombre, todo queda elegible: la tabla
    es una restricción que se agrega token por token, no un requisito.

    `alias_locales` trae, para los tokens **homónimos de una carta**, los alias
    que valen fuera de Card Kingdom: solo el set de tokens. El set padre del
    token es el de la carta (`BLB` para el token de Coruscation Mage), y las
    tiendas que publican los tokens pelados lo usan para la carta. Card Kingdom
    sigue midiéndose con todos, porque su índice de tokens exige la palabra
    "Token" en el producto. Lo que calza solo por el padre queda como
    `puede ser la carta homónima`.
    """
    resultado = df.copy()
    if resultado.empty:
        resultado['Elegible'] = pd.Series(dtype=bool)
        resultado['Motivo_Descarte'] = pd.Series(dtype=object)
        return resultado

    resultado['Elegible'] = True
    resultado['Motivo_Descarte'] = ""

    # El benchmark se reconoce por el dominio, como en `calcular_benchmark_dolar_efectivo`.
    es_benchmark = (
        resultado['Tienda'].astype(str).str.contains('cardkingdom', case=False)
        if 'Tienda' in resultado.columns
        else pd.Series(False, index=resultado.index)
    )
    alias_locales = alias_locales or {}

    # El motivo se decide en Python puro y se escribe una sola vez al final.
    # Asignar fila por fila con `.loc` costaba ~1,5 ms por fila: sobre el
    # historial de 30 días (8.200 filas de tokens el 2026-10-04) eran 13 de los
    # 16 s que tardaba en cargar. Las ediciones se repiten mucho, así que sus
    # alias se calculan una vez por texto.
    motivos = resultado['Motivo_Descarte'].to_numpy(dtype=object).copy()
    cartas = resultado['Carta'].to_numpy(dtype=object)
    ediciones = (
        resultado['Edicion'].to_numpy(dtype=object)
        if 'Edicion' in resultado.columns else np.full(len(resultado), None, dtype=object)
    )
    benchmark = es_benchmark.to_numpy(dtype=bool)
    alias_calculados: Dict[Tuple[str, bool], set] = {}

    def _alias(edicion, estricta: bool = False) -> set:
        if not isinstance(edicion, str):
            return _alias_de_oferta(edicion, estricta=estricta)
        clave = (edicion, estricta)
        if clave not in alias_calculados:
            alias_calculados[clave] = _alias_de_oferta(edicion, estricta=estricta)
        return alias_calculados[clave]

    for carta, alias in (alias_por_token or {}).items():
        locales = alias_locales.get(carta)
        for posicion in np.flatnonzero(cartas == carta):
            edicion = ediciones[posicion]
            propios = _alias(edicion)
            if not propios:
                motivos[posicion] = MOTIVO_SIN_EDICION
            elif not (propios & alias):
                motivos[posicion] = MOTIVO_IMPRESION
            elif locales is not None and not benchmark[posicion] and not (
                _alias(edicion, estricta=True) & locales
            ):
                motivos[posicion] = MOTIVO_HOMONIMA

    resultado['Motivo_Descarte'] = motivos
    resultado['Elegible'] = motivos == ""

    if excluidas:
        claves = [
            (carta, tienda, clave_oferta(url, edicion))
            for carta, tienda, url, edicion in zip(
                resultado['Carta'],
                resultado['Tienda'],
                resultado.get('URL_Oferta', pd.Series([None] * len(resultado), index=resultado.index)),
                resultado.get('Edicion', pd.Series([None] * len(resultado), index=resultado.index)),
            )
        ]
        rechazada = pd.Series([clave in excluidas for clave in claves], index=resultado.index)
        resultado.loc[rechazada, 'Elegible'] = False
        resultado.loc[rechazada, 'Motivo_Descarte'] = MOTIVO_RECHAZADA

    return resultado


def solo_elegibles(df: pd.DataFrame) -> pd.DataFrame:
    """Las ofertas que pueden ganar. Todas, si el snapshot no trae la marca."""
    if 'Elegible' not in df.columns:
        return df
    return df[df['Elegible'].fillna(True).astype(bool)]


def solo_activas(df: pd.DataFrame) -> pd.DataFrame:
    """Las ofertas de cartas que siguen activas en la wishlist.

    Desactivar una carta es la forma de decir "ya la compré" o "ya no la busco":
    sacarla de las próximas corridas no alcanza, porque el snapshot vigente de
    cada tienda es su última corrida sana y puede ser de antes de desactivarla.
    Las vistas de compra (ranking, carrito, optimizador, reporte, alertas) filtran
    con esto; la serie histórica no, porque la historia de la carta sigue siendo
    cierta. Sin la columna devuelve todo, como `solo_elegibles`.
    """
    if 'Activa' not in df.columns:
        return df
    return df[df['Activa'].fillna(0).astype(bool)]


def cargar_elegibilidad(
    engine: Engine, persona: Optional[str] = None,
) -> Tuple[Dict[str, set], Set[Tuple[str, str, str]], Dict[str, set]]:
    """Lee de la base las reglas: impresiones aceptadas, rechazos y la vara
    local de los tokens homónimos. Va en el orden de `marcar_elegibilidad`.
    Los rechazos son los de `persona` (por defecto, el administrador)."""
    with Session(engine) as session:
        return alias_por_token(session), claves_excluidas(session, persona), alias_locales_por_token(session)


def cargar_entrega_persona(engine: Engine, persona: Optional[str]) -> pd.DataFrame:
    """La entrega con que se le compara cada tienda a una persona (`src.db.entregas.entrega_de`).

    Vacío para el administrador: la consulta del snapshot ya trae la suya (`preferida`).
    """
    if es_del_administrador(persona):
        return pd.DataFrame(columns=['Tienda', *_COLUMNAS_ENTREGA])
    with Session(engine) as session:
        nombres = {t.id: t.nombre for t in session.query(Tienda)}
        filas = [
            {"Tienda": nombres.get(tienda_id), "Modalidad_Entrega": e.modalidad,
             "Costo_Entrega": float(e.costo or 0), "Entrega_Gratis_Desde": e.gratis_desde,
             "Plazo_Dias": e.plazo_dias, "Comuna": e.comuna}
            for tienda_id, e in entregas_por_tienda(session, persona).items() if e is not None
        ]
    return pd.DataFrame(filas, columns=['Tienda', *_COLUMNAS_ENTREGA])


def aplicar_entrega_persona(df: pd.DataFrame, condiciones: pd.DataFrame) -> pd.DataFrame:
    """Reemplaza la entrega de cada tienda por la que eligió la persona (2026-12-07).

    Va **antes** de `aplicar_entrega_vendedores`: lo declarado por un vendedor del marketplace
    sigue mandando sobre la condición de la tienda. Una tienda sin modalidades declaradas (Card
    Kingdom, Reglas #7) no está en `condiciones` y no se toca.
    """
    if df.empty or condiciones is None or condiciones.empty:
        return df
    resultado = df.copy()
    propias = condiciones.drop_duplicates('Tienda').set_index('Tienda')
    con_eleccion = resultado['Tienda'].isin(propias.index)
    if not con_eleccion.any():
        return resultado
    valores = propias.reindex(resultado.loc[con_eleccion, 'Tienda'])
    for columna in _COLUMNAS_ENTREGA:
        nuevos = valores[columna]
        if columna in ('Costo_Entrega', 'Entrega_Gratis_Desde', 'Plazo_Dias'):
            nuevos = pd.to_numeric(nuevos, errors='coerce').astype(float)
            if columna not in resultado.columns or resultado[columna].dtype == object:
                resultado[columna] = pd.to_numeric(resultado.get(columna), errors='coerce')
        elif columna in resultado.columns:
            resultado[columna] = resultado[columna].astype(object)
        resultado.loc[con_eleccion, columna] = nuevos.to_numpy()
    return resultado


def cargar_entrega_vendedores(engine: Engine) -> pd.DataFrame:
    """Condiciones de entrega declaradas por vendedor (`dim_vendedor_entrega`)."""
    return pd.read_sql_query(QUERY_ENTREGA_VENDEDORES, engine)


def aplicar_entrega_vendedores(df: pd.DataFrame, condiciones: pd.DataFrame) -> pd.DataFrame:
    """Reemplaza la entrega de la tienda por la del vendedor, donde se declaró.

    Es el zoom por vendedor del marketplace: la fila de `dim_tienda_entrega`
    del marketplace es el peor caso ($4.000 por vendedor) y esta tabla lo afina
    vendedor por vendedor. Agrega la columna `Vendedor` (desde la URL, igual
    que `unidad_de_pedido`) a todas las filas; un vendedor sin condición propia
    conserva la de la tienda.
    """
    resultado = df.copy()
    if resultado.empty:
        resultado['Vendedor'] = pd.Series(dtype="object")
        return resultado
    urls = resultado['URL_Oferta'] if 'URL_Oferta' in resultado.columns else pd.Series(None, index=resultado.index)
    resultado['Vendedor'] = pd.Series(
        [vendedor_de_url(u) if m else None for u, m in zip(urls, es_marketplace(resultado))],
        index=resultado.index, dtype="object",
    )
    if condiciones is None or condiciones.empty:
        return resultado

    propias = condiciones.set_index(['Tienda', 'Vendedor'])
    claves = pd.MultiIndex.from_arrays([resultado['Tienda'], resultado['Vendedor']])
    con_condicion = claves.isin(propias.index)
    if not con_condicion.any():
        return resultado
    valores = propias.reindex(claves[con_condicion])
    for columna in _COLUMNAS_ENTREGA:
        if columna not in valores.columns:
            continue
        nuevos = valores[columna]
        if columna in ('Costo_Entrega', 'Entrega_Gratis_Desde', 'Plazo_Dias'):
            # NULL de la base llega como None y no entra en una columna float.
            nuevos = pd.to_numeric(nuevos, errors='coerce').astype(float)
            if columna not in resultado.columns or resultado[columna].dtype == object:
                resultado[columna] = pd.to_numeric(resultado.get(columna), errors='coerce')
        elif columna in resultado.columns:
            resultado[columna] = resultado[columna].astype(object)
        resultado.loc[con_condicion, columna] = nuevos.to_numpy()
    return resultado


def cargar_precios_vigentes(
    engine: Engine, umbral_cobertura: float = UMBRAL_COBERTURA, persona: Optional[str] = None,
) -> pd.DataFrame:
    """Trae el último snapshot **sano** de precios de cada tienda (independiente
    entre sí, CLAUDE.md, Reglas de Negocio Críticas #2).

    "Sano" es la parte nueva: una corrida en la que la tienda se derrumbó
    —bloqueo, buscador caído— ya no se convierte en su snapshot vigente. Manda
    la última que sí tuvo cobertura normal, aunque sea de ayer. Mostrar precios
    de ayer avisa (el panel de frescura ya lo hace); perder cartas, no.

    `Fecha_Registro` sale siempre como UTC con zona explícita: SQLite guarda la
    marca sin zona y quien la consuma no tiene cómo saber que es UTC, que es
    justo lo que hacía que el dashboard le sumara horas de antigüedad falsa.

    Con `persona`, el snapshot es **el que ve ella** (2026-12-07): su entrega en cada tienda y
    sus rechazos. Sin persona, el del administrador (corrida, alertas, reporte, móvil).
    """
    df = pd.read_sql_query(construir_query_precios_vigentes(umbral_cobertura), engine)

    if 'Fecha_Registro' in df.columns:
        df['Fecha_Registro'] = pd.to_datetime(df['Fecha_Registro'], utc=True)

    df = aplicar_entrega_persona(df, cargar_entrega_persona(engine, persona))
    df = aplicar_entrega_vendedores(df, cargar_entrega_vendedores(engine))
    return marcar_elegibilidad(df, *cargar_elegibilidad(engine, persona))


def a_hora_local(fechas: pd.Series) -> pd.Series:
    """Convierte marcas UTC a la zona horaria del equipo, solo para presentarlas."""
    zona_local = datetime.now().astimezone().tzinfo
    return fechas.dt.tz_convert(zona_local)


def es_marketplace(df: pd.DataFrame) -> pd.Series:
    """Qué filas vienen del marketplace, donde cada vendedor es un pedido aparte."""
    if 'Tienda' not in df.columns:
        return pd.Series(False, index=df.index)
    return df['Tienda'].astype(str).str.contains(DOMINIO_MARKETPLACE, case=False, na=False)


def vendedor_de_url(url) -> Optional[str]:
    """El vendedor del marketplace que publica esa oferta, o None.

    Sale de la URL porque `fact_precios` no tiene dónde guardarlo. Si el
    marketplace cambia el formato de sus enlaces esto devuelve None y cada
    oferta vuelve a contarse por separado, que es el lado seguro del error:
    sobreestima los pedidos en vez de volver a regalarle el despacho.
    """
    if not isinstance(url, str):
        return None
    encontrado = _VENDEDOR_EN_URL.search(url)
    return encontrado.group(1) if encontrado else None


def unidad_de_pedido(df: pd.DataFrame) -> pd.Series:
    """Con quién se hace cada pedido: la tienda, o el vendedor si es marketplace.

    Es la clave por la que se agrupa un carrito. Para una tienda normal es su
    dominio; para el marketplace, `marketplace.scry.cl · <vendedor>`, porque
    comprarle a dos vendedores del mismo sitio son dos transacciones.
    """
    tiendas = df['Tienda'].astype(str)
    if not es_marketplace(df).any():
        return tiendas

    vendedores = df['URL_Oferta'].map(vendedor_de_url) if 'URL_Oferta' in df.columns else None
    if vendedores is None:
        return tiendas

    # Sin vendedor identificable se cae a la tienda: es el comportamiento viejo
    # para esa fila, no un pedido fantasma.
    etiqueta = tiendas + " · " + vendedores.fillna("")
    return etiqueta.where(es_marketplace(df) & vendedores.notna(), tiendas)


def calcular_precio_total(
    df: pd.DataFrame,
    canasta: int = CANASTA_CARTAS,
    canasta_marketplace: int = CANASTA_MARKETPLACE,
) -> pd.DataFrame:
    """Agrega el costo real de comprar cada carta: precio + comisión + entrega.

    Devuelve una copia con cuatro columnas nuevas:

    * `Descuento_CLP`: lo que la tienda rebaja sobre el precio publicado
      (`descuento_pct`), en una promoción puntual con código. Se aplica
      **primero**, y la comisión sobre lo que queda.
    * `Comision_CLP`: lo que la tienda suma sobre el precio publicado
      (`comision_pct`). Es el caso del marketplace, donde el 5% lo paga el
      comprador y no está en la etiqueta.
    * `Entrega_Prorrateada_CLP`: el costo de recibir la carta, repartido entre
      `canasta` cartas.
    * `Precio_Total_CLP`: la suma de todo, que es sobre lo que se calcula el
      Dólar Efectivo.

    El costo de entrega es el de la **modalidad preferida** de la tienda
    (`dim_tienda_entrega`), no siempre el despacho: una tienda que prefiere el
    retiro y no lo cobra entra al ranking con entrega cero, que era justo lo que
    el viejo `retiro_en_tienda` no lograba porque era informativo.

    El prorrateo es un supuesto explícito, no un dato: la entrega se cobra una
    vez por pedido, así que su peso por carta depende de cuántas se compren
    juntas. Con `canasta=1` se obtiene el peor caso (comprar la carta sola).

    La entrega gratis se resuelve con la misma canasta: si comprar `canasta`
    cartas a este precio ya supera `Entrega_Gratis_Desde`, no se cobra. Es una
    estimación —el pedido real mezcla cartas de precios distintos—, pero usa el
    único dato disponible en la fila.

    Un DataFrame sin las columnas de condiciones (las pruebas arman filas a
    mano) se trata como una tienda que no cobra nada extra, así que
    `Precio_Total_CLP` queda igual a `Precio_CLP`.
    """
    resultado = df.copy()
    if resultado.empty:
        for columna in ("Descuento_CLP", "Comision_CLP", "Entrega_Prorrateada_CLP", "Precio_Total_CLP"):
            resultado[columna] = pd.Series(dtype="float64")
        return resultado

    canasta = max(int(canasta), 1)
    canasta_marketplace = max(int(canasta_marketplace), 1)

    for columna in _COLUMNAS_CONDICIONES:
        if columna not in resultado.columns:
            resultado[columna] = np.nan

    precio_lista = resultado["Precio_CLP"].astype(float)
    costo_entrega = resultado["Costo_Entrega"].fillna(0).astype(float)
    comision_pct = resultado["Comision_Pct"].fillna(0).astype(float)
    descuento_pct = resultado["Descuento_Pct"].fillna(0).astype(float)
    umbral_gratis = resultado["Entrega_Gratis_Desde"].astype(float)

    # El descuento va primero y la comisión sobre lo rebajado: es lo que cobra
    # una tienda con código promocional. De acá en adelante `precio` es lo que
    # se paga por la carta, y con eso se mide también el envío gratis.
    resultado["Descuento_CLP"] = precio_lista * descuento_pct / 100
    precio = precio_lista - resultado["Descuento_CLP"]
    resultado["Comision_CLP"] = precio * comision_pct / 100

    # La canasta no es la misma para todos: al marketplace no se le puede
    # repartir el despacho entre seis cartas, porque cada vendedor es un pedido
    # suyo y a un vendedor suelto se le compran una o dos.
    canasta_fila = np.where(es_marketplace(resultado), canasta_marketplace, canasta)

    # Sin umbral declarado (NaN) la entrega se cobra siempre: la comparación
    # con NaN da False, que es justo lo que queremos.
    hay_entrega_gratis = (precio * canasta_fila) >= umbral_gratis
    resultado["Entrega_Prorrateada_CLP"] = np.where(
        hay_entrega_gratis, 0.0, costo_entrega / canasta_fila
    )

    resultado["Precio_Total_CLP"] = (
        precio + resultado["Comision_CLP"] + resultado["Entrega_Prorrateada_CLP"]
    )
    return resultado


# Etiquetas del semáforo. Estaban escritas a mano en la función de abajo y
# copiadas en las alertas, que las comparan para saber qué cruzó a conveniente:
# dos textos que tenían que coincidir sin que nada lo garantizara.
EVAL_CONVENIENTE = "🟢 Conveniente"
EVAL_MERCADO = "🟡 Mercado"
EVAL_SOBREPRECIO = "🔴 Sobreprecio"
EVAL_SIN_REFERENCIA = "⚪ Sin Ref."

# De lo más comprable a lo que no se puede evaluar. Es el orden en que se
# muestran los conteos.
EVALUACIONES = (EVAL_CONVENIENTE, EVAL_MERCADO, EVAL_SOBREPRECIO, EVAL_SIN_REFERENCIA)


def _evaluar_oportunidad(row, umbral_conveniente: float, umbral_mercado: float) -> str:
    if pd.isna(row['CK_USD']) or row['CK_USD'] == 0:
        return EVAL_SIN_REFERENCIA
    if row['Dolar_Efectivo'] < umbral_conveniente:
        return EVAL_CONVENIENTE
    if row['Dolar_Efectivo'] <= umbral_mercado:
        return EVAL_MERCADO
    return EVAL_SOBREPRECIO


# Idioma del catálogo de Card Kingdom: es una tienda de Estados Unidos y su
# pricelist publica solo impresiones en inglés.
IDIOMA_BENCHMARK = "EN"


def _comparabilidad(df: pd.DataFrame, uso_respaldo: pd.Series) -> pd.Series:
    """Contra qué se terminó comparando cada carta.

    El benchmark ideal es la misma impresión: mismo acabado y mismo estado. Como
    no siempre existe, la columna dice cuándo la comparación es exacta y cuándo
    arrastra un sesgo, en vez de dejar que el número parezca igual de sólido en
    todos los casos.
    """
    salvedades = []
    sin_marco = df['_sin_marco'] if '_sin_marco' in df else pd.Series(False, index=df.index)
    for distinto_idioma, respaldo, falta_marco in zip(df['Idioma'] != IDIOMA_BENCHMARK, uso_respaldo, sin_marco):
        notas = []
        if falta_marco:
            notas.append("sin marco equivalente")
        if respaldo:
            notas.append("sin impresión equivalente")
        if distinto_idioma:
            notas.append("idioma distinto")
        salvedades.append(" + ".join(notas) if notas else "exacta")

    return pd.Series(salvedades, index=df.index, dtype="object")


def calcular_benchmark_dolar_efectivo(
    df: pd.DataFrame,
    tasa_ref: float,
    umbral_conveniente: float = UMBRAL_CONVENIENTE,
    umbral_mercado: float = UMBRAL_MERCADO,
    canasta: int = CANASTA_CARTAS,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
) -> pd.DataFrame:
    """Calcula el Dólar Efectivo por carta: el mejor costo local total (CLP)
    dividido por el precio de Card Kingdom en USD (convertido con `tasa_ref`).

    "Mejor" se resuelve sobre `Precio_Total_CLP` —precio + comisión + entrega
    prorrateada—, no sobre la etiqueta: comparar por precio publicado elegía
    sistemáticamente a la tienda con el despacho más caro.

    Y no es solo el más barato: entre las ofertas que caben en un `tolerancia`
    por ciento sobre el mínimo de esa carta, gana la mejor de
    `ORDEN_PREFERENCIA` (inglés antes que español, NM antes que LP). El precio
    sigue mandando cuando la diferencia es grande. La columna `Preferencia`
    declara cuál de los dos criterios ganó en cada fila.

    **El benchmark es de la misma impresión que la carta local**: se busca el
    precio más barato de Card Kingdom con el mismo `Acabado` y el mismo `Estado`.
    Antes se tomaba la impresión más barata de la carta, cualquiera fuera, y eso
    metía un sesgo con dirección conocida: una copia local LP o en español vale
    menos que el NM inglés contra el que se la medía, así que su Dólar Efectivo
    salía artificialmente bajo y aparecía como oportunidad **por estar gastada**.
    Con una foil pasaba lo contrario y quedaba castigada.

    Lo que no se puede emparejar es el **idioma**: el pricelist de Card Kingdom
    es solo en inglés. Ahí se conserva la comparación cruzada —es mejor que
    quedarse sin referencia— y la columna `Comparabilidad` lo declara.

    Los costos se aplican **solo a las tiendas locales**. El precio de Card
    Kingdom es el benchmark de valor de mercado de la carta, no una compra que
    se vaya a hacer: sumarle la entrega lo convertiría en otra cosa y movería el
    indicador entero.

    Devuelve un DataFrame vacío si no hay precios locales con los que comparar.
    """
    is_ck = df['Tienda'].str.contains('cardkingdom', case=False)
    # El benchmark tiene el mismo problema que el ranking: el Plant más barato
    # de Card Kingdom puede ser otro Plant. Se mide contra las impresiones que
    # son el token, o el Dólar Efectivo compara dos cartas distintas.
    df_ck = solo_elegibles(df[is_ck]).copy()
    df_local = calcular_precio_total(df[~is_ck].copy(), canasta=canasta)

    df_local_min = (
        elegir_mejor_oferta(df_local, tolerancia=tolerancia).copy()
        if not df_local.empty else pd.DataFrame()
    )

    if df_local_min.empty:
        return pd.DataFrame()

    df_benchmark = _emparejar_benchmark(df_local_min, df_ck)

    df_benchmark['CK_USD'] = df_benchmark['Precio_CK_CLP'] / tasa_ref
    # La misma cuenta que `dolar_efectivo_de` (una compra suelta), vectorizada: si cambia una,
    # cambia la otra.
    df_benchmark['Dolar_Efectivo'] = np.where(
        (df_benchmark['CK_USD'] > 0) & df_benchmark['CK_USD'].notna(),
        df_benchmark['Precio_Total_CLP'] / df_benchmark['CK_USD'],
        np.nan
    )
    df_benchmark['Evaluación'] = df_benchmark.apply(
        _evaluar_oportunidad, axis=1, umbral_conveniente=umbral_conveniente, umbral_mercado=umbral_mercado
    )
    return df_benchmark


def rango_preferencia(df: pd.DataFrame) -> pd.Series:
    """Posición de cada oferta en `ORDEN_PREFERENCIA`. Más bajo es mejor."""
    idiomas = df['Idioma'] if 'Idioma' in df.columns else pd.Series("", index=df.index)
    estados = df['Estado'] if 'Estado' in df.columns else pd.Series("", index=df.index)
    return pd.Series(
        [ORDEN_PREFERENCIA.get((i, e), _RANGO_DESCONOCIDO) for i, e in zip(idiomas, estados)],
        index=df.index,
    )


def elegir_mejor_oferta(
    df_local: pd.DataFrame, tolerancia: float = TOLERANCIA_PREFERENCIA
) -> pd.DataFrame:
    """Una fila por carta: la mejor del ranking entre las que caben en el presupuesto.

    El presupuesto de cada carta es el precio de su oferta **más barata** más un
    `tolerancia` por ciento. Dentro de eso gana la mejor posición de
    `ORDEN_PREFERENCIA`, y a igual posición vuelve a mandar el precio.

    Así una copia en español solo gana cuando la inglesa cuesta desproporcio-
    nadamente más: con la tolerancia por defecto, `Nature's Lore` pasa a la
    inglesa porque cuesta $20 más, y `Tribute to the World Tree` se queda en la
    española porque la inglesa cuesta 32% más.

    Con `tolerancia = 0` queda el comportamiento anterior salvo por el desempate:
    entre dos ofertas al mismo precio ahora gana la preferida, que antes se
    resolvía por el orden de las filas.

    La columna **`Preferencia`** dice qué pasó, para que una elección rara no
    parezca un error: `preferida` cuando ganó la mejor del ranking, y
    `más barata` cuando la preferida existía pero se pasaba del presupuesto.
    """
    if df_local.empty:
        return df_local

    # Una oferta no elegible no puede ganar ni mover el presupuesto: si entrara
    # al mínimo, un Plant que no es el tuyo a $300 dejaría fuera de la
    # tolerancia al que sí lo es. Ver `marcar_elegibilidad`.
    df = solo_elegibles(df_local).copy()
    if df.empty:
        return df

    df['_rango'] = rango_preferencia(df)

    minimo = df.groupby('Carta')['Precio_Total_CLP'].transform('min')
    df['_techo'] = minimo * (1 + tolerancia)
    # `<=` con un margen: el techo sale de una multiplicación en punto flotante
    # y una oferta exactamente en el límite no puede quedar afuera por eso.
    candidatas = df[df['Precio_Total_CLP'] <= df['_techo'] * (1 + 1e-9)]

    mejores = (
        candidatas.sort_values(['_rango', 'Precio_Total_CLP'])
        .groupby('Carta', sort=False)
        .head(1)
    )

    # ¿Había algo mejor en el ranking que se quedó afuera por precio?
    mejor_posible = df.groupby('Carta')['_rango'].transform('min')
    mejores = mejores.assign(
        Preferencia=np.where(
            mejores['_rango'] <= mejor_posible.loc[mejores.index],
            "preferida",
            "más barata",
        )
    )
    return mejores.drop(columns=['_rango', '_techo'])


def _emparejar_benchmark(df_local_min: pd.DataFrame, df_ck: pd.DataFrame) -> pd.DataFrame:
    """Le pega a cada carta local el precio de Card Kingdom con el que se compara.

    Dos pasadas: primero la impresión equivalente (mismo acabado y estado) y,
    solo si no existe, la más barata de esa carta. El respaldo evita perder la
    referencia —una carta sin benchmark queda en "⚪ Sin Ref." y desaparece del
    ranking—, pero queda anotado en `Comparabilidad` para no confundir una
    comparación exacta con una aproximada.

    La **edición** sigue sin emparejarse: Card Kingdom la nombra completa
    ("2013 Core Set") y las tiendas locales por código ("M13"), así que todavía
    no hay forma de cruzarlas (deuda conocida).

    **El marco sí** (2026-12-07, Reglas #4, autorizado por el usuario): una oferta
    que declara Showcase, Borderless, Extended Art o Retro se mide contra Card
    Kingdom **del mismo marco**, en las dos pasadas. Antes una Icetill Explorer
    Showcase foil se medía contra la normal foil (US$34,99 contra US$149,99 de su
    marco) y parecía un sobreprecio de cuatro veces. Sin marco declarado (muchas
    tiendas no lo publican), como siempre: contra cualquiera.

    **Si Card Kingdom no tiene ese marco, se mide como siempre y se declara**
    ("sin marco equivalente"). La primera versión la dejaba sin referencia, y
    `revisor-reglas` midió que Card Kingdom muchas veces sí tiene la carta pero
    no escribe el marco (toda la edición lo tiene, o lo llama de otra forma):
    170 ofertas de 80 cartas perdían la referencia y 5 ganadoras salían del
    ranking, entre ellas una Mox Diamond de Stronghold "Retro" que CK publica
    como Stronghold a secas. Perder la referencia es peor (como con el idioma).
    """
    columnas_llave = ['Carta', 'Acabado', 'Estado']

    if df_ck.empty:
        df_benchmark = df_local_min.copy()
        df_benchmark['Precio_CK_CLP'] = np.nan
        df_benchmark['Comparabilidad'] = "sin benchmark"
        return df_benchmark

    def _marcos(df: pd.DataFrame) -> pd.Series:
        if 'Variantes' not in df:
            return pd.Series("", index=df.index, dtype="object")
        return df['Variantes'].map(marco_de).astype("object")

    df_ck = df_ck.assign(_marco=_marcos(df_ck))
    equivalente = (
        df_ck.groupby(columnas_llave)['Precio_CLP'].min()
        .rename('Precio_CK_CLP').reset_index()
    )
    respaldo = (
        df_ck.groupby('Carta')['Precio_CLP'].min()
        .rename('_ck_respaldo').reset_index()
    )
    equivalente_marco = (
        df_ck[df_ck['_marco'] != ""].groupby(columnas_llave + ['_marco'])['Precio_CLP'].min()
        .rename('_ck_marco').reset_index()
    )
    respaldo_marco = (
        df_ck[df_ck['_marco'] != ""].groupby(['Carta', '_marco'])['Precio_CLP'].min()
        .rename('_ck_marco_respaldo').reset_index()
    )

    df_benchmark = df_local_min.assign(_marco=_marcos(df_local_min))
    df_benchmark = df_benchmark.merge(equivalente, on=columnas_llave, how='left')
    df_benchmark = df_benchmark.merge(respaldo, on='Carta', how='left')
    df_benchmark = df_benchmark.merge(equivalente_marco, on=columnas_llave + ['_marco'], how='left')
    df_benchmark = df_benchmark.merge(respaldo_marco, on=['Carta', '_marco'], how='left')

    # Con marco y Card Kingdom con ese marco: contra él. Si no lo tiene, como siempre, declarado.
    con_marco = (df_benchmark['_marco'] != "") & df_benchmark['_ck_marco_respaldo'].notna()
    df_benchmark['_sin_marco'] = (df_benchmark['_marco'] != "") & ~con_marco & df_benchmark['_ck_respaldo'].notna()
    exacto = df_benchmark['Precio_CK_CLP'].where(~con_marco, df_benchmark['_ck_marco'])
    aproximado = df_benchmark['_ck_respaldo'].where(~con_marco, df_benchmark['_ck_marco_respaldo'])
    uso_respaldo = exacto.isna() & aproximado.notna()
    df_benchmark['Precio_CK_CLP'] = exacto.fillna(aproximado)
    df_benchmark['Comparabilidad'] = _comparabilidad(df_benchmark, uso_respaldo)

    return df_benchmark.drop(columns=['_ck_respaldo', '_ck_marco', '_ck_marco_respaldo', '_marco', '_sin_marco'])


def resumen_carrito(df_benchmark: pd.DataFrame) -> pd.DataFrame:
    """Lo que costaría comprar de verdad la selección, tienda por tienda.

    Acá la entrega **no** va prorrateada: en un pedido real se paga una sola vez
    por tienda, sin importar cuántas cartas lleve. El prorrateo de
    `calcular_precio_total` existe para poder comparar cartas sueltas entre
    tiendas; para totalizar un carrito el costo verdadero es el del pedido.

    Por eso la entrega gratis también se evalúa acá con el subtotal real de la
    tienda, no con la canasta estimada.

    **Una fila por PEDIDO, no por tienda.** En el marketplace cada vendedor es
    un pedido suyo —su despacho, su umbral de envío gratis, su coordinación—,
    así que agrupar por dominio juntaba decenas de transacciones en una y le
    cobraba un solo despacho. Medido el 2026-08-30: 54 cartas de 27 vendedores
    aparecían como un pedido. Ver 27 filas es incómodo, y esa incomodidad es
    justamente el dato que faltaba.

    Devuelve una fila por pedido —subtotal, entrega y total— más una fila `TOTAL`.
    """
    columnas = ['Tienda', 'Cartas', 'Subtotal_CLP', 'Entrega_CLP', 'Total_CLP']
    if df_benchmark.empty:
        return pd.DataFrame(columns=columnas)

    df = df_benchmark.copy()
    for columna in ('Comision_CLP', 'Costo_Entrega', 'Entrega_Gratis_Desde'):
        if columna not in df.columns:
            df[columna] = np.nan

    if 'Descuento_CLP' not in df.columns:
        df['Descuento_CLP'] = 0.0
    df['_subtotal'] = (
        df['Precio_CLP'].astype(float)
        - df['Descuento_CLP'].fillna(0).astype(float)
        + df['Comision_CLP'].fillna(0).astype(float)
    )
    df['_pedido'] = unidad_de_pedido(df)

    filas = []
    for tienda, grupo in df.groupby('_pedido', sort=False):
        subtotal = float(grupo['_subtotal'].sum())
        # Las condiciones son constantes por tienda: cualquier fila del grupo sirve.
        costo_entrega = float(grupo['Costo_Entrega'].fillna(0).iloc[0])
        umbral = grupo['Entrega_Gratis_Desde'].iloc[0]

        gratis = pd.notna(umbral) and subtotal >= float(umbral)
        entrega = 0.0 if gratis else costo_entrega

        filas.append({
            'Tienda': tienda,
            'Cartas': int(len(grupo)),
            'Subtotal_CLP': subtotal,
            'Entrega_CLP': entrega,
            'Total_CLP': subtotal + entrega,
        })

    resumen = pd.DataFrame(filas, columns=columnas)
    resumen.loc[len(resumen)] = {
        'Tienda': 'TOTAL',
        'Cartas': int(resumen['Cartas'].sum()),
        'Subtotal_CLP': resumen['Subtotal_CLP'].sum(),
        'Entrega_CLP': resumen['Entrega_CLP'].sum(),
        'Total_CLP': resumen['Total_CLP'].sum(),
    }
    return resumen


def top_oportunidades(df_benchmark: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """Las N mejores oportunidades del día: menor Dólar Efectivo con referencia
    válida de Card Kingdom, de mejor a peor."""
    if df_benchmark.empty:
        return df_benchmark

    validas = df_benchmark[df_benchmark['CK_USD'].notna() & (df_benchmark['CK_USD'] > 0)]
    return validas.sort_values('Dolar_Efectivo', ascending=True).head(n)


def dolar_efectivo_de(costo_clp: Optional[float], ck_usd: Optional[float]) -> Optional[float]:
    """Cuántos pesos se pagan por cada dólar de valor de mercado: la misma cuenta de
    `calcular_benchmark_dolar_efectivo`, para un costo suelto (una compra registrada, o la suma de
    varias). Sin referencia válida, None."""
    if costo_clp is None or ck_usd is None or pd.isna(costo_clp) or pd.isna(ck_usd) or ck_usd <= 0:
        return None
    return float(costo_clp) / float(ck_usd)


def _igual(serie: pd.Series, valor: object) -> pd.Series:
    """Igualdad que toma NaN, None y "" como lo mismo (una oferta sin edición o sin enlace)."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor == "":
        return serie.isna() | (serie.astype(str) == "")
    return serie.astype(str) == str(valor)


def medir_oferta(
    df: pd.DataFrame,
    carta: str,
    tienda: str,
    url: Optional[str],
    edicion: Optional[str],
    idioma: Optional[str],
    estado: Optional[str],
    acabado: Optional[str],
    precio: float,
    tasa_ref: float,
    canasta: int = CANASTA_CARTAS,
) -> Optional[dict]:
    """El Dólar Efectivo de **una oferta** del snapshot, la que se compró (`compras.md`).

    Es la misma medición que el ranking (costo real con `calcular_precio_total` y la referencia
    de Card Kingdom del mismo acabado y estado con `_emparejar_benchmark`), aplicada a la oferta
    elegida y no a la ganadora: quien compra puede elegir otra impresión, otro idioma u otra
    tienda. La oferta se reconoce por tienda, enlace, impresión y precio publicado (redondeado);
    si ya no está en el snapshot, None. Las de Card Kingdom no se compran acá (Reglas #7).
    """
    ofertas = df[df['Carta'] == carta]
    if ofertas.empty:
        return None
    es_ck = ofertas['Tienda'].str.contains('cardkingdom', case=False)
    locales = ofertas[~es_ck]
    mascara = (
        (locales['Tienda'] == tienda)
        & _igual(locales['URL_Oferta'], url)
        & _igual(locales['Edicion'], edicion)
        & _igual(locales['Idioma'], idioma)
        & _igual(locales['Estado'], estado)
        & _igual(locales['Acabado'], acabado)
        & (locales['Precio_CLP'].round() == round(precio))
    )
    if not mascara.any():
        return None
    con_total = calcular_precio_total(locales.copy(), canasta=canasta)
    fila = con_total.loc[[mascara[mascara].index[0]]]
    medida = _emparejar_benchmark(fila, solo_elegibles(ofertas[es_ck]).copy()).iloc[0]
    precio_ck = medida['Precio_CK_CLP']
    ck_usd = float(precio_ck) / tasa_ref if pd.notna(precio_ck) and tasa_ref else None
    costo = float(medida['Precio_Total_CLP'])
    return {
        "tienda": tienda,
        "pedido": str(unidad_de_pedido(fila).iloc[0]),
        "precio": float(medida['Precio_CLP']),
        "costo_real": costo,
        "precio_ck_clp": float(precio_ck) if pd.notna(precio_ck) else None,
        "ck_usd": ck_usd,
        "dolar_efectivo": dolar_efectivo_de(costo, ck_usd),
        "comparabilidad": str(medida['Comparabilidad']),
    }
