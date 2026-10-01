"""
Dashboard del MTG Price Tracker.

Cinco pestañas:

* "Análisis de Mercado": lo que muestra el pipeline.
* "Buscar carta": una carta suelta en todas las tiendas, sin la wishlist
  (ver `src/busqueda.py`).
* "Evolución": lo mismo, pero en el tiempo (ver `src/analytics/historico.py`).
* "Actualizar precios": lo dispara, como subproceso (ver `src/runner.py`).
* "Administración": lo que lo alimenta —wishlist y tasa de cambio—, escrito
  siempre a través de los helpers de `src.db` y nunca con SQL suelto.

Las dos últimas existen para que operar el tracker no obligue a abrir una
consola.
"""
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import List, Optional

import pandas as pd
import requests
import streamlit as st

from src.db import (
    MODALIDADES,
    TIPO_CARTA,
    TIPO_TOKEN,
    SessionLocal,
    agregar_a_wishlist,
    aplicar_cambios_activa,
    aplicar_cambios_exclusiones,
    aplicar_cambios_impresiones,
    borrar_impresiones,
    clave_oferta,
    excluir_oferta,
    fichas_de_tokens,
    aplicar_cambios_veredictos,
    guardar_identidad,
    listar_exclusiones,
    listar_impresiones,
    tokens_sin_identidad,
    aplicar_cambios_activa_tiendas,
    aplicar_cambios_condiciones_tiendas,
    aplicar_cambios_entregas,
    aplicar_cambios_vendedores,
    engine,
    guardar_entrega,
    listar_entregas,
    listar_tiendas,
    listar_vendedores,
    historial_tasas,
    listar_wishlist,
    normalizar_url,
    obtener_tasa_vigente,
    registrar_tasa,
    tiendas_sin_entrega,
)
from src.progreso import (
    BUSCANDO,
    EN_ESPERA,
    TERMINADA,
    ProgresoCorrida,
    ProgresoTienda,
    analizar_log,
    marcar_pendientes,
)
from src.utils.tokens import consulta_token, es_token
from src.runner import (
    CACHE_CARD_KINGDOM,
    HORAS_FRESCURA_CK,
    LOG_ULTIMA_EJECUCION,
    PipelineEnCurso,
    antiguedad_cache_ck,
    fecha_pricelist_cache,
    obtener_ejecutor,
    obtener_ejecutor_pase,
    resumir_avance,
)
from src.extractors.cardkingdom import ARCHIVO_CLEARANCE, HORAS_VIDA_PASE, leer_pase
from src.programacion import LOG_CORRIDA_PROGRAMADA, NOMBRE_TAREA, estado_tarea
from src.mazos import (
    SECCIONES,
    SECCIONES_POR_DEFECTO,
    MazoNoDisponible,
    descargar_mazo,
    importar_a_wishlist,
    parsear_texto,
)
from src.identidad_tokens import TokenNoIdentificado, identificar, identificar_varios
from src.analytics.optimizador import optimizar_pedido
import src.busqueda as busqueda_puntual
from src.analytics import (
    CANASTA_CARTAS,
    MOTIVO_IMPRESION,
    MOTIVO_RECHAZADA,
    MOTIVO_SIN_EDICION,
    calcular_precio_total,
    DIAS_BENCHMARK_VIEJO,
    DIAS_HISTORIAL,
    TOLERANCIA_PREFERENCIA,
    UMBRAL_CONVENIENTE,
    UMBRAL_MOVIMIENTO,
    es_marketplace,
    unidad_de_pedido,
    vendedor_de_url,
    a_hora_local,
    cargar_cobertura,
    cargar_historial,
    cargar_precios_vigentes,
    calcular_benchmark_dolar_efectivo,
    cobertura_por_dia,
    evaluar_salud,
    movimientos,
    resumen_carrito,
    resumen_historico,
    serie_mejor_oferta,
    solo_activas,
    top_oportunidades,
    DIAGNOSTICO_CAIDA,
    DIAGNOSTICO_EN_BAJA,
)
from reporte_oportunidades import generar_reporte
from src.utils.logger import get_logger

logger = get_logger(__name__)

APP_VERSION = "1.0.0"
UMBRAL_FRESCURA_HORAS = 48  # A partir de cuántas horas sin actualizar avisamos que una tienda quedó atrás


def _fecha_benchmark_vigente(df: pd.DataFrame) -> Optional[date]:
    """De cuándo es el pricelist detrás de las filas vigentes de Card Kingdom.

    Sale de `Benchmark_Fecha` de esas filas (la corrida vigente de CK la
    guarda). None si no hay filas de CK o si la corrida es anterior a que se
    registrara la fecha.
    """
    if df.empty or 'Benchmark_Fecha' not in df.columns:
        return None
    fechas = df.loc[df['Tienda'].str.contains('cardkingdom'), 'Benchmark_Fecha'].dropna()
    if fechas.empty:
        return None
    return pd.Timestamp(fechas.iloc[0]).date()

# 1. Configuración de la página
st.set_page_config(page_title="MTG Price Tracker", layout="wide", page_icon="🧙‍♂️")

def _vendedores_del_marketplace(df_benchmark: pd.DataFrame) -> dict:
    """Cuántas cartas aporta cada vendedor del marketplace en esta selección.

    Vacío si no hay ninguna: el aviso solo tiene sentido cuando el carrito
    quedó repartido entre gente distinta.
    """
    if df_benchmark.empty or 'URL_Oferta' not in df_benchmark.columns:
        return {}

    marketplace = df_benchmark[es_marketplace(df_benchmark)]
    if marketplace.empty:
        return {}

    vendedores = marketplace['URL_Oferta'].map(vendedor_de_url).dropna()
    return vendedores.value_counts().to_dict()


@st.cache_data(ttl=60)
def load_data() -> pd.DataFrame:
    # Rescata la última ejecución INDEPENDIENTE de cada tienda (CLAUDE.md #2)
    try:
        return cargar_precios_vigentes(engine)
    except Exception as e:
        logger.error(f"Error cargando base de datos: {e}", exc_info=True)
        st.error(f"Error cargando base de datos: {e}")
        return pd.DataFrame()

@st.cache_data(ttl=60)
def load_historial(dias: Optional[int]) -> pd.DataFrame:
    """Todas las corridas sanas de los últimos `dias` (`None` = toda la historia)."""
    try:
        return cargar_historial(engine, dias=dias)
    except Exception as e:
        logger.error(f"Error cargando el historial de precios: {e}", exc_info=True)
        st.error(f"Error cargando el historial de precios: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=60)
def load_serie(dias: Optional[int], tasa_ref: float, canasta: int, tolerancia: float) -> pd.DataFrame:
    """La serie diaria del ranking, con los mismos parámetros que la vista.

    Se cachea aparte del historial crudo porque cambiar la canasta o la
    tolerancia en la barra lateral recalcula la serie pero no vuelve a leer la
    base.
    """
    return serie_mejor_oferta(
        load_historial(dias), tasa_ref=tasa_ref, canasta=canasta, tolerancia=tolerancia,
    )


@st.cache_data(ttl=60)
def load_cobertura(dias: Optional[int]) -> pd.DataFrame:
    """Cobertura por corrida y tienda de los últimos `dias` (`None` = todo)."""
    try:
        return cargar_cobertura(engine, dias=dias)
    except Exception as e:
        logger.error(f"Error cargando la cobertura por corrida: {e}", exc_info=True)
        st.error(f"Error cargando la cobertura por corrida: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=60)
def load_tasa_referencia() -> float:
    """Tasa CLP/USD vigente según `dim_tasa_cambio`, la misma que usó el pipeline
    al convertir el benchmark de Card Kingdom (CLAUDE.md #3)."""
    with SessionLocal() as session:
        return obtener_tasa_vigente(session)


@st.cache_data(ttl=60)
def _fichas_tokens() -> dict:
    """Qué es cada token ("Plant 0/2"), para mostrarlo junto a su nombre.

    Sale de `dim_wishlist.ficha`, que escribe la identificación con Scryfall.
    """
    with SessionLocal() as session:
        return fichas_de_tokens(session)


def refrescar_caches() -> None:
    """Invalida los datos cacheados tras escribir en la base.

    Sin esto, cambiar la tasa en Administración dejaba a la pestaña de Análisis
    comparando contra la anterior hasta que venciera el TTL de 60 s.
    """
    load_data.clear()
    load_historial.clear()
    load_serie.clear()
    load_cobertura.clear()
    load_tasa_referencia.clear()
    _fichas_tokens.clear()


# --- Mensajes que sobreviven al rerun -------------------------------------
# `st.success()` seguido de `st.rerun()` no se alcanza a leer: el rerun descarta
# la pantalla que acababa de dibujar el mensaje, así que en la práctica parpadea
# y desaparece. Los mensajes se guardan acá y se dibujan al principio del rerun
# siguiente, donde quedan fijos hasta la próxima interacción.
CLAVE_FLASH = "_mensajes_pendientes"

# Cada sección los muestra donde ocurrió la acción y no arriba de todo: después
# de agregar una carta la página está scrolleada a la altura del formulario, y
# un mensaje al tope de la app queda fuera de pantalla.
_RENDER_POR_TIPO = {
    "success": st.success,
    "info": st.info,
    "warning": st.warning,
    "error": st.error,
}


def _flash(seccion: str, tipo: str, texto: str) -> None:
    """Encola un mensaje para mostrarlo después del rerun, en su sección."""
    pendientes = st.session_state.setdefault(CLAVE_FLASH, {})
    pendientes.setdefault(seccion, []).append((tipo, texto))


def _mostrar_flash(seccion: str) -> None:
    """Dibuja y consume los mensajes encolados para una sección.

    Cada mensaje sale por dos vías: el recuadro fijo, que se queda hasta la
    próxima interacción, y un toast de 10 s (`duration="long"`, contra los 4 s
    del default) en la esquina, que sigue visible aunque la grilla esté
    scrolleada lejos del recuadro. El toast se emite acá y no en el manejador
    de la acción justamente porque un `st.rerun()` posterior se lo llevaría.
    """
    pendientes = st.session_state.get(CLAVE_FLASH, {})
    for tipo, texto in pendientes.pop(seccion, []):
        _RENDER_POR_TIPO.get(tipo, st.info)(texto)
        st.toast(texto, duration="long")


def _refrescar_datos() -> None:
    """Callback del botón de refresco: limpia cachés y deja constancia."""
    refrescar_caches()
    _flash("global", "info", "🔄 Datos recargados desde la base.")


df = load_data()

# Sin tasa no hay análisis posible, pero SÍ hay administración: antes esto era
# un `st.stop()` que dejaba al usuario sin la única pantalla donde puede
# registrar la primera tasa.
try:
    TASA_REFERENCIA: Optional[float] = load_tasa_referencia()
except Exception as e:
    logger.error(f"No hay tasa CLP/USD vigente: {e}", exc_info=True)
    TASA_REFERENCIA = None

col_titulo, col_refrescar = st.columns([5, 1])
with col_titulo:
    st.title("🧙‍♂️ MTG Price Tracker - Mercado Secundario")
with col_refrescar:
    st.write("")
    st.button(
        "🔄 Refrescar datos",
        on_click=_refrescar_datos,
        width="stretch",
        help="Limpia el caché (60s) y vuelve a consultar la base de datos. Útil justo después de correr `uv run main.py`.",
    )

# --- SESIÓN HTTP REUTILIZABLE PARA SCRYFALL (evita reabrir conexión en cada carta) ---
_scryfall_session = requests.Session()

# --- FUNCIÓN PARA OBTENER IMÁGENES DE SCRYFALL ---
def _primera_imagen(card_data: dict) -> Optional[str]:
    """La imagen `normal` de una carta de Scryfall, o la de su primera cara."""
    if 'image_uris' in card_data:
        return card_data['image_uris'].get('normal')
    if 'card_faces' in card_data:  # Soporte para cartas de doble cara
        return card_data['card_faces'][0].get('image_uris', {}).get('normal')
    return None


def _imagen_token(carta_nombre: str, edicion: Optional[str]) -> Optional[str]:
    """Imagen de un token o emblema, que `named?exact=` no encuentra.

    La wishlist lo guarda con la marca ("Bird Token"), pero Scryfall lo llama
    pelado ("Bird") y con `t:token`; los emblemas sí llevan la palabra
    ("Ral, Crackling Wit Emblem", `t:emblem`). Se intenta primero con la
    edición de la tienda y, si no calza, cualquier impresión.
    """
    nombre = consulta_token(carta_nombre)
    if carta_nombre.lower().endswith(" emblem"):
        nombre, tipo = carta_nombre, "emblem"
    else:
        tipo = "token"

    consultas = [f'!"{nombre}" t:{tipo}']
    if edicion:
        consultas.insert(0, f'!"{nombre}" t:{tipo} set:"{edicion}"')

    for query in consultas:
        url = f"https://api.scryfall.com/cards/search?q={urllib.parse.quote_plus(query)}"
        res = _scryfall_session.get(url, timeout=5)
        if res.status_code == 200 and res.json().get('data'):
            imagen = _primera_imagen(res.json()['data'][0])
            if imagen:
                return imagen
    return None


@st.cache_data(ttl=86400) # Cacheamos por 24 hrs para que la app vuele y no saturar Scryfall
def get_scryfall_image_url(carta_nombre: str, edicion: str = None) -> str:
    try:
        if es_token(carta_nombre):
            imagen = _imagen_token(carta_nombre, edicion)
            if imagen:
                return imagen

        if edicion:
            # 1. Intentamos buscar la carta exacta por Nombre y Edición
            query = f'!"{carta_nombre}" set:"{edicion}"'
            url = f"https://api.scryfall.com/cards/search?q={urllib.parse.quote_plus(query)}"
            res = _scryfall_session.get(url, timeout=5)
            if res.status_code == 200:
                data = res.json()
                if data.get('data'):
                    card_data = data['data'][0] # Tomamos el primer match
                    if 'image_uris' in card_data:
                        return card_data['image_uris'].get('normal')
                    elif 'card_faces' in card_data: # Soporte para cartas de doble cara
                        return card_data['card_faces'][0]['image_uris'].get('normal')

        # 2. Fallback: Si no hay edición, o la API no encontró el match exacto de la edición,
        # pedimos la imagen por defecto usando el endpoint rápido 'named'
        safe_name = urllib.parse.quote_plus(carta_nombre)
        return f"https://api.scryfall.com/cards/named?exact={safe_name}&format=image&version=normal"
    except Exception as e:
        # 3. Fallback de emergencia
        logger.warning(f"Fallo consultando imagen en Scryfall para '{carta_nombre}' [{edicion}]: {e}")
        safe_name = urllib.parse.quote_plus(carta_nombre)
        return f"https://api.scryfall.com/cards/named?exact={safe_name}&format=image&version=normal"

# ---------------------------------------------------------------------------
# PESTAÑA DE ANÁLISIS DE MERCADO
# ---------------------------------------------------------------------------

# Filtro por tipo de entrada. `None` = no filtrar.
FILTROS_TIPO = {"Cartas y tokens": None, "Solo cartas": TIPO_CARTA, "Solo tokens": TIPO_TOKEN}


# Los sliders de costos y preferencia viven en la barra lateral, que es global:
# la pestaña de Evolución lee sus valores por estas claves para calcular la
# serie con los mismos parámetros que el ranking.
CLAVE_CANASTA = "canasta_cartas"
CLAVE_TOLERANCIA = "tolerancia_pct"


def _parametros_ranking() -> tuple:
    """(canasta, tolerancia) vigentes en la barra lateral, o los por defecto."""
    canasta = int(st.session_state.get(CLAVE_CANASTA, CANASTA_CARTAS))
    tolerancia = st.session_state.get(CLAVE_TOLERANCIA, int(round(TOLERANCIA_PREFERENCIA * 100))) / 100
    return canasta, tolerancia


def _contexto_historico(tasa_referencia: float) -> pd.DataFrame:
    """Resumen del período por carta, para pegarle contexto al ranking de hoy."""
    canasta, tolerancia = _parametros_ranking()
    serie = load_serie(DIAS_HISTORIAL, tasa_referencia, canasta, tolerancia)
    if serie.empty:
        return pd.DataFrame(columns=['Carta', 'Min_Periodo', 'Vs_Minimo_Pct'])
    return resumen_historico(serie)[['Carta', 'Min_Periodo', 'Vs_Minimo_Pct']]


MOTIVOS_LEGIBLES = {
    MOTIVO_IMPRESION: "🚫 otra impresión",
    MOTIVO_SIN_EDICION: "❔ impresión sin declarar",
    MOTIVO_RECHAZADA: "🚫 rechazada por ti",
    "": "",
}


def _rechazar_ofertas(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    """Persiste los tildes de «No es esta» de la tabla de ofertas."""
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return

    filas = filas_visibles.to_dict("records")
    rechazadas = []
    with SessionLocal() as session:
        for posicion, cambio in cambios.items():
            if not cambio.get("Rechazar") or posicion >= len(filas):
                continue
            fila = filas[posicion]
            excluir_oferta(
                session,
                carta_nombre=fila["Carta"],
                tienda=fila["Tienda"],
                clave=clave_oferta(fila.get("URL_Oferta"), fila.get("Edicion")),
                etiqueta=f"{fila.get('Edicion') or 's/ edición'} · {fila.get('Idioma')} "
                         f"{fila.get('Estado')} · ${fila.get('Precio_CLP', 0):,.0f}".replace(",", "."),
            )
            rechazadas.append(f"{fila['Carta']} en {fila['Tienda']}")

    if rechazadas:
        _flash(
            "ofertas", "success",
            f"🚫 Rechazada(s) {len(rechazadas)}: {', '.join(rechazadas[:3])}"
            f"{'…' if len(rechazadas) > 3 else ''}. Dejan de competir, también en las "
            "corridas ya cargadas. Se deshace en **Administración → Ofertas rechazadas**.",
        )
        refrescar_caches()


def _render_ofertas_de_la_carta(df_filtrado: pd.DataFrame, carta: str) -> None:
    """Todas las ofertas de la carta seleccionada, con el rechazo a mano.

    Existe por los tokens: el nombre no identifica al token (hay Plants 0/1,
    0/2 y 1/1), así que hay que poder mirar las ofertas una por una y decir
    "esta no es". Las que ya están fuera se muestran igual, con el motivo: una
    oferta que desaparece sin explicación parece un filtro roto.
    """
    ofertas = df_filtrado[df_filtrado['Carta'] == carta].copy()
    if ofertas.empty:
        return

    ficha = _fichas_tokens().get(carta)
    titulo = f"🔍 Ofertas de {carta}" + (f" — {ficha}" if ficha else "")
    with st.expander(f"{titulo} ({len(ofertas)})"):
        _mostrar_flash("ofertas")
        if ficha:
            st.caption(
                "La ficha sale de Scryfall. Las impresiones que valen se declaran en "
                "**Administración → Tokens**; acá se rechaza una oferta suelta."
            )

        if 'Motivo_Descarte' not in ofertas.columns:
            ofertas['Motivo_Descarte'] = ""
        ofertas['Estado_Oferta'] = ofertas['Motivo_Descarte'].map(
            lambda m: MOTIVOS_LEGIBLES.get(m, m)
        )
        ofertas['Rechazar'] = False
        ofertas = ofertas.sort_values('Precio_CLP')

        columnas = ['Tienda', 'Edicion', 'Idioma', 'Estado', 'Acabado', 'Precio_CLP',
                    'Estado_Oferta', 'Rechazar', 'URL_Oferta', 'Carta']
        visibles = ofertas[[c for c in columnas if c in ofertas.columns]]

        clave_editor = f"editor_ofertas_{carta}"
        st.data_editor(
            visibles,
            key=clave_editor, hide_index=True, width="stretch", num_rows="fixed",
            disabled=[c for c in visibles.columns if c != 'Rechazar'],
            column_config={
                "Carta": None,
                "Precio_CLP": st.column_config.NumberColumn("Precio", format="$%d"),
                "Estado_Oferta": st.column_config.TextColumn(
                    "Fuera del ranking",
                    help="Vacío = compite normalmente. Las demás se muestran pero no pueden ganar.",
                ),
                "Rechazar": st.column_config.CheckboxColumn(
                    "🚫 No es esta",
                    help="La saca del ranking y del carrito, para siempre y hacia atrás. "
                         "Se deshace en Administración.",
                ),
                "URL_Oferta": st.column_config.LinkColumn("Ver", display_text="Abrir"),
            },
            on_change=_rechazar_ofertas,
            args=(clave_editor, visibles),
        )


def _render_optimizador(
    df_filtrado: pd.DataFrame, df_benchmark: pd.DataFrame, df_resumen: pd.DataFrame, tolerancia: float
) -> None:
    """La combinación de pedidos que minimiza el total, contra el carrito carta por carta."""
    with st.expander("🧮 Optimizador de pedido: ¿en qué pedidos compro qué para pagar menos?"):
        st.caption(
            "El carrito de arriba elige la mejor oferta **carta por carta** y después suma los "
            "despachos. Acá se resuelve el conjunto: a veces conviene pagar un poco más por una "
            "carta en otra tienda si con eso su pedido alcanza el envío gratis o se evita abrir "
            "un pedido nuevo. Es exacto (programación entera) sobre todas las ofertas vigentes "
            "de las cartas filtradas, con la misma preferencia de compra de la barra lateral."
        )
        is_ck = df_filtrado['Tienda'].str.contains('cardkingdom', case=False)
        df_local = calcular_precio_total(df_filtrado[~is_ck].copy())
        n_pedidos_ranking = max(len(df_resumen) - 1, 1)
        # El tope arranca sin restricción: todos los pedidos posibles.
        pedidos_posibles = max(int(unidad_de_pedido(df_local).nunique()), 2) if not df_local.empty else 2
        tope = st.slider(
            "Máximo de pedidos distintos", min_value=1, max_value=pedidos_posibles,
            value=pedidos_posibles,
            help="Coordinar con veinte vendedores no es gratis aunque el despacho lo sea. "
                 "Bajar el tope muestra cuánto cuesta la comodidad.",
        )
        with st.spinner("Optimizando..."):
            resultado = optimizar_pedido(
                df_local, tolerancia=tolerancia,
                max_pedidos=None if tope >= pedidos_posibles else tope,
                df_ranking=df_benchmark,
            )

        if resultado.asignacion.empty:
            st.warning(
                f"No hay forma de comprar las {len(resultado.sin_oferta)} cartas en {tope} "
                "pedido(s): subí el tope."
            )
            return

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total optimizado", _clp(resultado.total),
                  delta=f"{-resultado.ahorro:+,.0f} vs. carta por carta".replace(",", "."),
                  delta_color="inverse")
        c2.metric("Carta por carta", _clp(resultado.total_ranking))
        c3.metric("Pedidos", len(resultado.pedidos) - 1, delta=f"{len(resultado.pedidos) - 1 - n_pedidos_ranking:+d}",
                  delta_color="inverse")
        c4.metric("Cartas que cambian de pedido", resultado.cambios)
        if not resultado.optimo:
            st.caption("⚠️ El solver no cerró con óptimo probado; la asignación es la mejor encontrada.")

        col_pedidos, col_cambios = st.columns([1, 2])
        with col_pedidos:
            st.markdown("**Pedidos**")
            st.dataframe(
                resultado.pedidos, width="stretch", hide_index=True,
                column_config={
                    "Tienda": st.column_config.TextColumn("Pedido"),
                    "Cartas": st.column_config.NumberColumn("Cartas", format="%d"),
                    "Subtotal_CLP": st.column_config.NumberColumn("Subtotal", format="$%d"),
                    "Entrega_CLP": st.column_config.NumberColumn("Entrega", format="$%d"),
                    "Total_CLP": st.column_config.NumberColumn("Total", format="$%d"),
                },
            )
        with col_cambios:
            st.markdown("**Qué cambia respecto del carrito carta por carta**")
            cambios = resultado.asignacion[resultado.asignacion['Cambio']]
            if cambios.empty:
                st.success("Nada: el carrito carta por carta ya es el óptimo.")
            else:
                st.dataframe(
                    cambios[['Carta', 'Pedido_Ranking', 'Pedido', 'Idioma', 'Estado',
                             'Precio_Efectivo_CLP', 'Sobreprecio_CLP', 'URL_Oferta']],
                    width="stretch", hide_index=True,
                    column_config={
                        "Pedido_Ranking": st.column_config.TextColumn("Antes"),
                        "Pedido": st.column_config.TextColumn("Ahora"),
                        "Precio_Efectivo_CLP": st.column_config.NumberColumn("Precio", format="$%d"),
                        "Sobreprecio_CLP": st.column_config.NumberColumn(
                            "Paga de más", format="$%d",
                            help="Cuánto más cara es esta copia que la más barata de la carta. "
                                 "Se compensa con el despacho que ahorra el pedido.",
                        ),
                        "URL_Oferta": st.column_config.LinkColumn("Comprar", display_text="Ir a la oferta"),
                    },
                )

        st.markdown("**Lista de compra completa**")
        st.dataframe(
            resultado.asignacion[['Pedido', 'Carta', 'Edicion', 'Idioma', 'Estado', 'Acabado',
                                  'Precio_Efectivo_CLP', 'Cambio', 'URL_Oferta']],
            width="stretch", hide_index=True, height=300,
            column_config={
                "Precio_Efectivo_CLP": st.column_config.NumberColumn("Precio", format="$%d"),
                "Cambio": st.column_config.CheckboxColumn("Cambió", disabled=True),
                "URL_Oferta": st.column_config.LinkColumn("Comprar", display_text="Ir a la oferta"),
            },
        )
        st.download_button(
            "⬇️ Descargar lista de compra (CSV)",
            data=resultado.asignacion.to_csv(index=False).encode('utf-8-sig'),
            file_name=f"lista_compra_{datetime.now():%Y-%m-%d}.csv", mime="text/csv",
        )


def render_analisis_mercado(df: pd.DataFrame, tasa_referencia: float) -> None:
    """Todo el análisis del mercado: filtros, frescura, Top 5 y catálogo vigente."""
    # --- Filtros Laterales ---
    st.sidebar.header("Filtros de Búsqueda")

    # Los tokens no tienen mazo, así que el filtro de mazo no los alcanza: se
    # separan con el suyo. `Tipo` viene de `dim_cartas` y vale carta | token.
    tipo_seleccionado = st.sidebar.radio(
        "Qué mostrar",
        options=list(FILTROS_TIPO),
        horizontal=True,
        help="Los tokens y emblemas no pertenecen a un mazo: los genera cualquier carta con el efecto.",
    )

    # Una carta desactivada en la wishlist (ya comprada, o ya no se busca) sale de
    # todo lo que es para comprar, Top 5 incluido. El snapshot vigente de una
    # tienda puede ser de antes de desactivarla, así que no basta con que las
    # próximas corridas ya no la busquen. `df` completo sigue alimentando la
    # frescura por tienda, que no depende de qué cartas se miran.
    incluir_inactivas = st.sidebar.toggle(
        "Incluir cartas inactivas", value=False,
        help="Las cartas desactivadas en Administración → Wishlist (por ejemplo, porque ya "
             "las compraste) no se muestran para comprar. Actívalo para verlas igual.",
    )
    df_catalogo = df if incluir_inactivas else solo_activas(df)
    ocultas = df['Carta'].nunique() - df_catalogo['Carta'].nunique()
    if ocultas:
        st.sidebar.caption(f"💤 {ocultas} carta(s) inactiva(s) oculta(s).")

    mazos_disponibles = sorted(df_catalogo['Mazo'].dropna().unique())
    mazos_seleccionados = st.sidebar.multiselect("Filtrar por Mazo", options=mazos_disponibles)

    cartas_seleccionadas = st.sidebar.multiselect("Filtrar por Carta", options=sorted(df_catalogo['Carta'].unique()))
    tiendas_seleccionadas = st.sidebar.multiselect("Filtrar por Tienda", options=sorted(df_catalogo['Tienda'].unique()))

    st.sidebar.header("Costos de compra")
    canasta_cartas = st.sidebar.slider(
        "Cartas por pedido", min_value=1, max_value=20, value=CANASTA_CARTAS,
        key=CLAVE_CANASTA,
        help="El despacho se cobra por pedido, así que su peso por carta depende de cuántas "
             "compres juntas. Con 1 se ve el peor caso: comprar la carta sola.",
    )
    st.sidebar.caption(
        "El Dólar Efectivo se calcula sobre el costo real (precio + comisión + envío "
        "prorrateado). Los montos por tienda se editan en **Administración**."
    )

    st.sidebar.header("Preferencia de compra")
    tolerancia_pct = st.sidebar.slider(
        "Cuánto pagar de más por la preferida", min_value=0, max_value=100,
        value=int(round(TOLERANCIA_PREFERENCIA * 100)), step=5, format="%d%%",
        key=CLAVE_TOLERANCIA,
        help="Entre las ofertas de una carta se prefiere inglés antes que español, y NM "
             "antes que LP. Este tope dice cuánto más cara puede ser la preferida para "
             "que igual gane. Con 0% manda siempre el precio.",
    )
    st.sidebar.caption(
        "Orden: 🇬🇧 EN/NM → EN/LP → 🇪🇸 ES/NM → ES/LP. El acabado (foil o normal) no "
        "entra: entre esos dos gana el más barato."
    )

    # Aplicar filtros secuencialmente
    df_filtrado = df_catalogo.copy()
    if FILTROS_TIPO[tipo_seleccionado] is not None:
        df_filtrado = df_filtrado[df_filtrado['Tipo'] == FILTROS_TIPO[tipo_seleccionado]]
    if mazos_seleccionados:
        df_filtrado = df_filtrado[df_filtrado['Mazo'].isin(mazos_seleccionados)]
    if cartas_seleccionadas:
        df_filtrado = df_filtrado[df_filtrado['Carta'].isin(cartas_seleccionadas)]
    if tiendas_seleccionadas:
        df_filtrado = df_filtrado[df_filtrado['Tienda'].isin(tiendas_seleccionadas)]

    # --- Métricas Generales ---
    col1, col2, col3 = st.columns(3)
    col1.metric("Cartas Buscadas", df_filtrado['Carta'].nunique())
    col2.metric("Tiendas Extraídas", df_filtrado['Tienda'].nunique())
    col3.metric("Ofertas Activas (Último Stock)", len(df_filtrado))

    # --- Frescura de los datos por tienda (CLAUDE.md #2: cada tienda corre independiente) ---
    # `Fecha_Registro` llega en UTC con zona explícita: la antigüedad se calcula
    # contra un "ahora" también en UTC y solo se convierte a local para mostrarla.
    ultima_actualizacion = df.groupby('Tienda')['Fecha_Registro'].max().reset_index()
    ultima_actualizacion['Horas desde la última extracción'] = (
        (pd.Timestamp.now(tz='UTC') - ultima_actualizacion['Fecha_Registro']).dt.total_seconds() / 3600
    )
    ultima_actualizacion['Fecha_Registro'] = a_hora_local(ultima_actualizacion['Fecha_Registro'])

    # Card Kingdom es la excepción: su "extracción" es leer el pricelist en
    # caché, así que la fecha que importa es la del pricelist (`Benchmark_Fecha`
    # de su corrida vigente) y no la de la corrida. Con el pase de Cloudflare
    # vencido el pipeline sigue con el caché viejo (Reglas #1) y esta tabla lo
    # mostraba como recién actualizado con precios de dos semanas atrás.
    benchmark_fecha = _fecha_benchmark_vigente(df)
    es_ck = ultima_actualizacion['Tienda'].str.contains('cardkingdom')
    if benchmark_fecha is not None and es_ck.any():
        pricelist_utc = pd.Timestamp(benchmark_fecha, tz='UTC')
        ultima_actualizacion.loc[es_ck, 'Fecha_Registro'] = a_hora_local(pd.Series([pricelist_utc])).iloc[0]
        ultima_actualizacion.loc[es_ck, 'Horas desde la última extracción'] = (
            (pd.Timestamp.now(tz='UTC') - pricelist_utc).total_seconds() / 3600
        )
        dias_benchmark = (pd.Timestamp.now(tz='UTC') - pricelist_utc).days
        if dias_benchmark > DIAS_BENCHMARK_VIEJO:
            st.warning(
                f"📅 El benchmark de Card Kingdom es del **{benchmark_fecha:%d-%m-%Y}** "
                f"({dias_benchmark} días): el pase de Cloudflare venció y las corridas siguen "
                "con el pricelist en caché. Renuévalo en **Actualizar precios** "
                "(*Renovar el pase ahora*) y vuelve a correr el pipeline."
            )
        else:
            st.caption(f"📅 Benchmark de Card Kingdom: pricelist del {benchmark_fecha:%d-%m-%Y}.")

    # Promociones vigentes: el ranking ya las descuenta, pero hay que saber
    # que están ahí, porque el precio de la etiqueta no las muestra y el código
    # hay que ingresarlo al comprar.
    if 'Descuento_Pct' in df.columns:
        promos = (
            df.loc[df['Descuento_Pct'].fillna(0) > 0, ['Tienda', 'Descuento_Pct', 'Descuento_Nota']]
            .drop_duplicates('Tienda')
        )
        for _, promo in promos.iterrows():
            nota = f" — {promo['Descuento_Nota']}" if pd.notna(promo['Descuento_Nota']) and promo['Descuento_Nota'] else ""
            st.info(
                f"🎟️ **{promo['Tienda']}** tiene un **{promo['Descuento_Pct']:g}% de descuento** "
                f"vigente{nota}. Ya está descontado en el costo real y el ranking; se edita en "
                "**Administración**."
            )

    tiendas_desactualizadas = ultima_actualizacion[ultima_actualizacion['Horas desde la última extracción'] > UMBRAL_FRESCURA_HORAS]
    if not tiendas_desactualizadas.empty:
        lista_tiendas = ", ".join(tiendas_desactualizadas['Tienda'])
        st.warning(f"⚠️ Llevan más de {UMBRAL_FRESCURA_HORAS}h sin actualizarse: {lista_tiendas}")

    with st.expander("🕒 Última actualización por tienda"):
        st.caption(
            "Para Card Kingdom la fecha es la del pricelist con el que se midió, no la de la "
            "corrida: es lo único que dice de cuándo son sus precios."
        )
        st.dataframe(
            ultima_actualizacion.rename(columns={'Fecha_Registro': 'Última extracción'}),
            width="stretch", hide_index=True,
            column_config={
                "Horas desde la última extracción": st.column_config.NumberColumn(format="%.1f h"),
            },
        )

    st.divider()

    # --- TOP 5 OPORTUNIDADES DEL DÍA (global, no depende de los filtros laterales) ---
    col_titulo_top5, col_accion_top5 = st.columns([4, 1])
    with col_titulo_top5:
        st.subheader("🥇 Top 5 Oportunidades del Día (Dólar Efectivo)")
        st.caption("Ranking global de todo el catálogo rastreado hoy. No se ve afectado por los filtros laterales.")
    with col_accion_top5:
        if st.button("🔄 Generar reporte", width="stretch"):
            with st.spinner("Generando reporte..."):
                ruta_reporte = generar_reporte(engine=engine)
            if ruta_reporte:
                st.success(f"Reporte guardado en `{ruta_reporte}`")
            else:
                st.warning("No hay datos suficientes todavía para generar el reporte.")

    df_benchmark_global = calcular_benchmark_dolar_efectivo(
        df_catalogo, tasa_ref=tasa_referencia, canasta=canasta_cartas,
        tolerancia=tolerancia_pct / 100,
    )
    df_top5 = top_oportunidades(df_benchmark_global, n=5)

    if df_top5.empty:
        st.info("Todavía no hay suficientes precios locales y de Card Kingdom para calcular oportunidades.")
    else:
        cols_top5 = st.columns(len(df_top5))
        for rank, (col, (_, row)) in enumerate(zip(cols_top5, df_top5.iterrows()), start=1):
            with col:
                img_url = get_scryfall_image_url(row['Carta'], row['Edicion'])
                st.image(img_url, width="stretch")
                st.markdown(f"**#{rank} · {row['Carta']}**")
                st.caption(f"{row['Tienda']} — {row['Edicion'] or 'Edición no especificada'}")
                ahorro_pct = (tasa_referencia - row['Dolar_Efectivo']) / tasa_referencia * 100
                st.metric(
                    "Dólar Efectivo",
                    f"${row['Dolar_Efectivo']:,.0f}".replace(',', '.'),
                    delta=f"{ahorro_pct:+.1f}% vs. ${tasa_referencia:,.0f}",
                )
                st.caption(row['Evaluación'])
                # Solo se avisa cuando la comparación arrastra un sesgo: si es
                # exacta, decirlo en cada carta es ruido.
                if row.get('Comparabilidad', 'exacta') != 'exacta':
                    st.caption(f"⚠️ Comparación {row['Comparabilidad']}")
                # El enlace solo existe si la tienda lo publica y si la oferta
                # se extrajo después de que se empezara a guardar. Un NULL de la
                # base llega como NaN, que para Python es verdadero: hay que
                # preguntarle a pandas, o `st.link_button` revienta con un float.
                if pd.notna(row.get('URL_Oferta')) and row['URL_Oferta']:
                    st.link_button("🛒 Ver oferta", row['URL_Oferta'], width="stretch")

    reporte_hoy = Path("reportes") / f"oportunidades_{datetime.now().strftime('%Y-%m-%d')}.md"
    if reporte_hoy.exists():
        st.download_button(
            "📄 Descargar reporte Markdown de hoy",
            data=reporte_hoy.read_text(encoding='utf-8'),
            file_name=reporte_hoy.name,
            mime="text/markdown",
        )

    st.divider()

    st.subheader("🏆 Oportunidades de Compra vs. Mercado (Card Kingdom)")

    df_benchmark = calcular_benchmark_dolar_efectivo(
        df_filtrado, tasa_ref=tasa_referencia, canasta=canasta_cartas,
        tolerancia=tolerancia_pct / 100,
    )

    if not df_benchmark.empty:
        # Contexto del período: cuánto está hoy por sobre el mínimo del mes. No
        # cambia el ranking ni el umbral, solo dice si el precio de hoy es
        # además el mejor que se ha visto.
        df_benchmark = df_benchmark.merge(_contexto_historico(tasa_referencia), on='Carta', how='left')

        # El carrito totaliza pedidos reales: el envío se paga una vez por
        # tienda, no prorrateado como en la comparación carta a carta.
        df_resumen = resumen_carrito(df_benchmark)

        # --- MAQUETACIÓN INTERACTIVA ---
        col_img, col_data_resumen, col_data_detalle = st.columns([1, 1.2, 3])

        # 1. Reservamos el espacio visual para la imagen a la izquierda
        img_placeholder = col_img.empty()

        with col_data_resumen:
            st.markdown("**🛒 Carrito Optimizado**")
            st.dataframe(
                df_resumen,
                width="stretch", hide_index=True,
                column_config={
                    "Tienda": st.column_config.TextColumn("Pedido / Resumen"),
                    "Cartas": st.column_config.NumberColumn("Cartas", format="%d"),
                    "Subtotal_CLP": st.column_config.NumberColumn("Subtotal", format="$%d"),
                    "Entrega_CLP": st.column_config.NumberColumn("Entrega", format="$%d"),
                    "Total_CLP": st.column_config.NumberColumn("Total a Pagar", format="$%d"),
                },
            )
            st.caption(
                "Una fila por **pedido**, no por tienda. La entrega se cuenta una vez por "
                "pedido, como en la vida real, y se descuenta si el subtotal alcanza su "
                "umbral de gratis."
            )

            # El marketplace agrega decenas de vendedores bajo un dominio y cada
            # uno es un pedido suyo. Contarlo acá es el aviso de que un carrito
            # barato puede significar coordinar con veinte personas.
            vendedores = _vendedores_del_marketplace(df_benchmark)
            if vendedores:
                sueltos = sum(1 for n in vendedores.values() if n == 1)
                st.warning(
                    f"🧩 **{sum(vendedores.values())} de esas cartas vienen de "
                    f"{len(vendedores)} vendedores distintos** del marketplace, y "
                    f"{sueltos} de ellos te venden una sola. Cada uno es un pedido "
                    "aparte: su despacho y su coordinación."
                )

        with col_data_detalle:
            st.markdown("**📊 Haz clic en una fila para ver la carta**")
            columnas_mostrar = [
                'Carta', 'Tienda', 'Edicion', 'Idioma', 'Estado', 'Precio_CLP',
                'Precio_Total_CLP', 'CK_USD', 'Dolar_Efectivo', 'Evaluación',
                'Vs_Minimo_Pct', 'Preferencia', 'Comparabilidad', 'Stock', 'URL_Oferta',
            ]

            # Usamos st.column_config para formatear el dataframe en vez de .style
            # ya que es el método oficial recomendado para tablas interactivas
            config_columnas = {
                "Precio_CLP": st.column_config.NumberColumn(
                    "Precio", format="$%d CLP", help="Precio publicado en la tienda."
                ),
                "Precio_Total_CLP": st.column_config.NumberColumn(
                    "Costo real", format="$%d CLP",
                    help=f"Precio + comisión + entrega repartida entre {canasta_cartas} cartas. "
                         "Es la base del Dólar Efectivo.",
                ),
                "CK_USD": st.column_config.NumberColumn(
                    "CK_USD", format="$%.2f",
                    help="Precio de Card Kingdom de la MISMA impresión: igual acabado e "
                         "igual estado que la copia local.",
                ),
                "Preferencia": st.column_config.TextColumn(
                    "Elegida por",
                    help="'preferida' = es la mejor según tu orden de compra (inglés antes "
                         "que español, NM antes que LP). 'más barata' = existía una mejor "
                         "pero se pasaba del tope de sobreprecio de la barra lateral.",
                ),
                "Comparabilidad": st.column_config.TextColumn(
                    "Comparación",
                    help="'exacta' = mismo acabado y estado. El pricelist de Card Kingdom es "
                         "solo en inglés, así que una copia local en español se compara "
                         "cruzada y acá queda declarado.",
                ),
                "Dolar_Efectivo": st.column_config.NumberColumn("Dolar_Efectivo", format="$%d CLP"),
                "Vs_Minimo_Pct": st.column_config.NumberColumn(
                    f"vs. mín. {DIAS_HISTORIAL}d", format="%+.0f%%",
                    help=f"Cuánto está el costo real de hoy por sobre el mínimo de los últimos "
                         f"{DIAS_HISTORIAL} días. 0% = hoy es el mínimo del período. "
                         "La historia completa está en la pestaña Evolución.",
                ),
                # Vacío cuando la tienda no publica la cantidad: es "no lo
                # sabemos", no cero (ver el grano de `fact_precios`).
                "Stock": st.column_config.NumberColumn(
                    "Stock", format="%d",
                    help="Copias de esta oferta. Vacío = la tienda no publica la cantidad.",
                ),
                "URL_Oferta": st.column_config.LinkColumn(
                    "Comprar", display_text="Ir a la oferta",
                    help="Enlace a la publicación exacta que da este precio.",
                ),
            }

            df_tabla = df_benchmark[columnas_mostrar].copy()
            df_tabla['Vs_Minimo_Pct'] = df_tabla['Vs_Minimo_Pct'] * 100

            # 2. Dibujamos la tabla con on_select="rerun"
            event = st.dataframe(
                df_tabla,
                width="stretch",
                hide_index=True,
                on_select="rerun",           # <-- Activa la interactividad
                selection_mode="single-row", # <-- Solo permite seleccionar una carta a la vez
                column_config=config_columnas
            )

        # 3. Lógica para determinar qué carta inyectar en el espacio reservado
        if event.selection.rows:
            # Si hay un clic activo, tomamos el índice de la fila seleccionada
            fila_idx = event.selection.rows[0]
            carta_actual = df_benchmark.iloc[fila_idx]['Carta']
            edicion_actual = df_benchmark.iloc[fila_idx]['Edicion']
        else:
            # Si no hay clic, mostramos la primera carta de la tabla por defecto
            carta_actual = df_benchmark.iloc[0]['Carta']
            edicion_actual = df_benchmark.iloc[0]['Edicion']

        # 4. Inyectamos la imagen correspondiente en el contenedor izquierdo
        img_url = get_scryfall_image_url(carta_actual, edicion_actual)
        img_placeholder.image(img_url, width="stretch")

        _render_ofertas_de_la_carta(df_filtrado, carta_actual)

        _render_optimizador(df_filtrado, df_benchmark, df_resumen, tolerancia_pct / 100)

    st.divider()

    col_titulo_catalogo, col_descarga_catalogo = st.columns([4, 1])
    with col_titulo_catalogo:
        st.subheader("📋 Catálogo Vigente Completo")
    df_display = df_filtrado.copy()
    df_display['Fecha_Registro'] = a_hora_local(df_display['Fecha_Registro']).dt.strftime('%Y-%m-%d %H:%M')
    with col_descarga_catalogo:
        st.write("")
        st.download_button(
            "⬇️ Descargar CSV",
            data=df_display.to_csv(index=False).encode('utf-8-sig'),
            file_name=f"catalogo_vigente_{datetime.now().strftime('%Y-%m-%d')}.csv",
            mime="text/csv",
            width="stretch",
        )

    st.dataframe(
        df_display,
        width="stretch", hide_index=True,
        column_config={
            "Precio_CLP": st.column_config.NumberColumn("Precio_CLP", format="$%d CLP"),
            "Stock": st.column_config.NumberColumn("Stock", format="%d"),
            "URL_Oferta": st.column_config.LinkColumn("Comprar", display_text="Ir a la oferta"),
        },
    )

    st.divider()
    st.caption(
        f"MTG Price Tracker v{APP_VERSION} · Tasa de referencia CLP/USD: {tasa_referencia:,.0f} · "
        f"Datos vigentes al {a_hora_local(df['Fecha_Registro']).max().strftime('%Y-%m-%d %H:%M')} (hora local)"
    )

# ---------------------------------------------------------------------------
# PESTAÑA DE EVOLUCIÓN
# ---------------------------------------------------------------------------
# La serie no agrega un criterio de decisión —los umbrales son estáticos—, sino
# contexto: si el precio de hoy es además el mejor que se ha visto. Se calcula
# con los mismos parámetros de la barra lateral que el ranking, para que la
# curva termine exactamente en el número que muestra Análisis.

# Ventanas que ofrece el selector. `None` es toda la historia.
VENTANAS_HISTORIAL = {"14 días": 14, "30 días": 30, "60 días": 60, "90 días": 90, "Todo": None}
# Cuántas cartas se grafican por defecto: las de mejor Dólar Efectivo hoy.
CARTAS_GRAFICO_DEFECTO = 5


def _clp(valor) -> str:
    return f"${valor:,.0f}".replace(',', '.')


def _formato_pct(valor) -> str:
    return "" if pd.isna(valor) else f"{valor * 100:+.0f}%"


def _render_movimientos(serie: pd.DataFrame) -> None:
    fechas = sorted(serie['Fecha'].unique())
    if len(fechas) < 2:
        st.info("Hace falta más de un snapshot para detectar movimientos.")
        return

    umbral_pct = st.slider(
        "Variación mínima para contar como movimiento", min_value=5, max_value=50,
        value=int(round(UMBRAL_MOVIMIENTO * 100)), step=5, format="%d%%",
        help="Compara el costo real ganador de cada carta entre los dos últimos snapshots.",
    )
    df_mov = movimientos(serie, umbral=umbral_pct / 100)
    st.caption(
        f"Entre el snapshot del **{fechas[-2]:%d-%m-%Y}** y el del **{fechas[-1]:%d-%m-%Y}**. "
        "Las bajas van primero: son las que hay que mirar antes de que se agoten."
    )
    if df_mov.empty:
        st.success("Sin movimientos por encima del umbral.")
        return

    conteo = df_mov['Tipo_Movimiento'].value_counts()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("📉 Bajas", int(conteo.get('baja', 0)))
    c2.metric("📈 Alzas", int(conteo.get('alza', 0)))
    c3.metric("🆕 Con oferta nueva", int(conteo.get('nueva', 0)))
    c4.metric("🚫 Sin oferta", int(conteo.get('sin oferta', 0)))

    st.dataframe(
        df_mov.assign(Variacion_Pct=df_mov['Variacion_Pct'] * 100),
        width="stretch", hide_index=True,
        column_config={
            "Tipo_Movimiento": st.column_config.TextColumn("Movimiento"),
            "Tienda_Anterior": st.column_config.TextColumn("Tienda antes"),
            "Tienda": st.column_config.TextColumn("Tienda ahora"),
            "Precio_Anterior": st.column_config.NumberColumn("Costo real antes", format="$%d CLP"),
            "Precio_Total_CLP": st.column_config.NumberColumn("Costo real ahora", format="$%d CLP"),
            "Variacion_Pct": st.column_config.NumberColumn("Variación", format="%+.0f%%"),
            "Dolar_Efectivo": st.column_config.NumberColumn("Dólar Efectivo", format="$%d CLP"),
            "URL_Oferta": st.column_config.LinkColumn("Comprar", display_text="Ir a la oferta"),
        },
    )


def _grafico_lineas(serie: pd.DataFrame, columna: str, referencia: Optional[float] = None,
                    etiqueta_referencia: str = "") -> None:
    """Una línea por carta; opcionalmente una horizontal de referencia."""
    ancho = serie.pivot_table(index='Fecha', columns='Carta', values=columna, aggfunc='first')
    ancho.index = pd.to_datetime(ancho.index)
    if referencia is not None:
        ancho[etiqueta_referencia] = referencia
    st.line_chart(ancho, width="stretch")


def _render_curvas(serie: pd.DataFrame, resumen: pd.DataFrame) -> None:
    vigentes = resumen[resumen['Vigente']].sort_values('Dolar_Efectivo')
    por_defecto = list(vigentes['Carta'].head(CARTAS_GRAFICO_DEFECTO))
    seleccion = st.multiselect(
        "Cartas a graficar", options=sorted(serie['Carta'].unique()), default=por_defecto,
        help="Por defecto, las de mejor Dólar Efectivo hoy.",
    )
    if not seleccion:
        st.info("Elige al menos una carta.")
        return
    sub = serie[serie['Carta'].isin(seleccion)]

    col_precio, col_dolar = st.columns(2)
    with col_precio:
        st.markdown("**Costo real ganador (CLP)**")
        _grafico_lineas(sub, 'Precio_Total_CLP')
    with col_dolar:
        st.markdown("**Dólar Efectivo**")
        _grafico_lineas(sub, 'Dolar_Efectivo', referencia=UMBRAL_CONVENIENTE,
                        etiqueta_referencia=f"Umbral conveniente (${UMBRAL_CONVENIENTE})")


def _render_resumen_periodo(resumen: pd.DataFrame, dias_etiqueta: str) -> None:
    solo_vigentes = st.checkbox(
        "Solo cartas con oferta en el último snapshot", value=True,
        help="Las retiradas de la wishlist, o sin oferta hoy, conservan su historia pero su "
             "precio actual es el de la última vez que se vieron.",
    )
    df = resumen[resumen['Vigente']] if solo_vigentes else resumen
    df = df.sort_values(['Vs_Minimo_Pct', 'Dolar_Efectivo'])

    en_minimo = int((df['Vs_Minimo_Pct'].fillna(1) <= 0.0).sum())
    st.caption(
        f"**{en_minimo} de {len(df)}** cartas están hoy en su mínimo del período ({dias_etiqueta})."
    )
    st.dataframe(
        df.assign(
            Vs_Minimo_Pct=df['Vs_Minimo_Pct'] * 100,
            Variacion_Pct=df['Variacion_Pct'] * 100,
        ).drop(columns=['Vigente', 'Tipo']),
        width="stretch", hide_index=True,
        column_config={
            "Tienda": st.column_config.TextColumn("Tienda hoy"),
            "Fecha": st.column_config.DateColumn("Último dato", format="DD-MM-YYYY"),
            "Precio_Total_CLP": st.column_config.NumberColumn("Costo real hoy", format="$%d CLP"),
            "Dolar_Efectivo": st.column_config.NumberColumn("Dólar Efectivo hoy", format="$%d CLP"),
            "Min_Periodo": st.column_config.NumberColumn("Mínimo", format="$%d CLP"),
            "Fecha_Min": st.column_config.DateColumn("Fecha del mínimo", format="DD-MM-YYYY"),
            "Tienda_Min": st.column_config.TextColumn("Tienda del mínimo"),
            "Mediana_Periodo": st.column_config.NumberColumn("Mediana", format="$%d CLP"),
            "Max_Periodo": st.column_config.NumberColumn("Máximo", format="$%d CLP"),
            "Vs_Minimo_Pct": st.column_config.NumberColumn("Hoy vs. mínimo", format="%+.0f%%"),
            "Variacion_Pct": st.column_config.NumberColumn("Variación 7d", format="%+.0f%%"),
            "Dolar_Efectivo_Min": st.column_config.NumberColumn("Mejor Dólar Efectivo", format="$%d CLP"),
            "Dias": st.column_config.NumberColumn("Días con dato", format="%d"),
        },
    )


def _render_detalle_carta(serie: pd.DataFrame, resumen: pd.DataFrame) -> None:
    opciones = sorted(serie['Carta'].unique())
    carta = st.selectbox("Carta", options=opciones)
    sub = serie[serie['Carta'] == carta].sort_values('Fecha')
    fila = resumen.set_index('Carta').loc[carta]

    col_img, col_metricas = st.columns([1, 3])
    with col_img:
        st.image(get_scryfall_image_url(carta, sub.iloc[-1]['Edicion']), width="stretch")
    with col_metricas:
        m1, m2, m3 = st.columns(3)
        m1.metric(
            "Costo real hoy", _clp(fila['Precio_Total_CLP']),
            delta=f"{_formato_pct(fila['Variacion_Pct'])} en 7 días" if pd.notna(fila['Variacion_Pct']) else None,
            delta_color="inverse",
        )
        m2.metric(
            "Mínimo del período", _clp(fila['Min_Periodo']),
            delta=f"{fila['Tienda_Min']} · {fila['Fecha_Min']:%d-%m}", delta_color="off",
        )
        m3.metric(
            "Dólar Efectivo hoy",
            _clp(fila['Dolar_Efectivo']) if pd.notna(fila['Dolar_Efectivo']) else "Sin Ref.",
            delta=f"mejor visto: {_clp(fila['Dolar_Efectivo_Min'])}" if pd.notna(fila['Dolar_Efectivo_Min']) else None,
            delta_color="off",
        )
        if not fila['Vigente']:
            st.warning(f"Sin oferta en el último snapshot: el último dato es del {fila['Fecha']:%d-%m-%Y}.")

        # Local contra Card Kingdom convertido: las dos curvas que forman el
        # Dólar Efectivo, para ver cuál de las dos se movió.
        ancho = sub.set_index(pd.to_datetime(sub['Fecha']))[['Precio_Total_CLP', 'Precio_CK_CLP']]
        ancho = ancho.rename(columns={
            'Precio_Total_CLP': 'Costo real local',
            'Precio_CK_CLP': 'Card Kingdom (CLP a la tasa de referencia)',
        })
        st.line_chart(ancho, width="stretch")

    st.dataframe(
        sub[['Fecha', 'Tienda', 'Edicion', 'Idioma', 'Estado', 'Acabado', 'Precio_CLP',
             'Precio_Total_CLP', 'CK_USD', 'Dolar_Efectivo', 'Evaluación', 'Comparabilidad', 'URL_Oferta']]
        .iloc[::-1],
        width="stretch", hide_index=True,
        column_config={
            "Fecha": st.column_config.DateColumn("Fecha", format="DD-MM-YYYY"),
            "Precio_CLP": st.column_config.NumberColumn("Precio", format="$%d CLP"),
            "Precio_Total_CLP": st.column_config.NumberColumn("Costo real", format="$%d CLP"),
            "CK_USD": st.column_config.NumberColumn("CK_USD", format="$%.2f"),
            "Dolar_Efectivo": st.column_config.NumberColumn("Dólar Efectivo", format="$%d CLP"),
            "URL_Oferta": st.column_config.LinkColumn("Comprar", display_text="Ir a la oferta"),
        },
    )


def _render_salud_tiendas(dias: Optional[int]) -> None:
    """Cobertura por tienda y corrida: ver venir una tienda que se está rompiendo."""
    df_cob = load_cobertura(dias)
    if df_cob.empty:
        st.info("Todavía no hay corridas con cobertura registrada en ese período.")
        return
    salud = evaluar_salud(df_cob)

    caidas = salud[salud['Diagnostico'] == DIAGNOSTICO_CAIDA]['Tienda'].tolist()
    en_baja = salud[salud['Diagnostico'] == DIAGNOSTICO_EN_BAJA]
    if caidas:
        st.error(
            f"🚨 **Caídas**: {', '.join(caidas)}. Su última corrida quedó bajo el corte de "
            "cobertura y el análisis está usando su snapshot anterior (Reglas #2)."
        )
    if not en_baja.empty:
        detalle = ", ".join(
            f"{fila['Tienda']} ({fila['Tendencia_Pct'] * 100:+.0f}%)" for _, fila in en_baja.iterrows()
        )
        st.warning(
            f"📉 **En baja**: {detalle}. La cobertura viene cayendo de punta a punta del "
            "período. Puede ser stock real, pero también un buscador o un HTML que cambió: "
            "conviene revisar el log de esas tiendas antes de que lleguen al corte."
        )
    if not caidas and en_baja.empty:
        st.success("Todas las tiendas responden como de costumbre.")

    st.caption(
        "**Cobertura** = cartas con oferta / cartas buscadas en esa corrida. **Margen** = "
        "cobertura actual / mejor cobertura de la tienda; por debajo de 0,5 la corrida se "
        "descarta como degradada. **Tendencia** = últimos tres días con corrida contra los "
        "primeros tres del período."
    )
    st.dataframe(
        salud.assign(
            Cobertura_Actual=salud['Cobertura_Actual'] * 100,
            Mejor_Cobertura=salud['Mejor_Cobertura'] * 100,
            Mediana_Cobertura=salud['Mediana_Cobertura'] * 100,
            Tendencia_Pct=salud['Tendencia_Pct'] * 100,
        ),
        width="stretch", hide_index=True,
        column_config={
            "Diagnostico": st.column_config.TextColumn("Diagnóstico"),
            "Ultima_Corrida": st.column_config.DateColumn("Última corrida", format="DD-MM-YYYY"),
            "Cobertura_Actual": st.column_config.NumberColumn("Cobertura hoy", format="%.0f%%"),
            "Mejor_Cobertura": st.column_config.NumberColumn("Mejor", format="%.0f%%"),
            "Mediana_Cobertura": st.column_config.NumberColumn("Mediana", format="%.0f%%"),
            "Margen": st.column_config.ProgressColumn("Margen al corte", min_value=0, max_value=1, format="%.2f"),
            "Tendencia_Pct": st.column_config.NumberColumn("Tendencia", format="%+.0f%%"),
            "Corridas": st.column_config.NumberColumn("Corridas", format="%d"),
            "Descartadas": st.column_config.NumberColumn("Descartadas", format="%d",
                                                         help="Corridas del período que quedaron bajo el corte."),
        },
    )

    st.markdown("**Cobertura por día**")
    st.line_chart(cobertura_por_dia(df_cob), width="stretch")


def render_evolucion(tasa_referencia: float) -> None:
    """Series históricas: movimientos, curvas, resumen del período y detalle por carta."""
    st.subheader("📉 Evolución de precios")
    st.caption(
        "Cada punto es el ranking de ese día, calculado con la misma canasta y preferencia "
        "de la barra lateral. Una tienda que no corrió ese día aporta su último snapshot "
        "sano, igual que en Análisis."
    )

    etiqueta_ventana = st.radio(
        "Período", options=list(VENTANAS_HISTORIAL), index=1, horizontal=True,
    )
    dias = VENTANAS_HISTORIAL[etiqueta_ventana]
    canasta, tolerancia = _parametros_ranking()

    with st.spinner("Calculando la serie..."):
        serie = load_serie(dias, tasa_referencia, canasta, tolerancia)
    if serie.empty:
        st.info("Todavía no hay corridas en ese período.")
        return
    resumen = resumen_historico(serie)

    st.markdown("### 🔔 Movimientos desde el snapshot anterior")
    _render_movimientos(serie)

    st.divider()
    st.markdown("### 📈 Curvas por carta")
    _render_curvas(serie, resumen)

    st.divider()
    st.markdown("### 📊 Resumen del período")
    _render_resumen_periodo(resumen, etiqueta_ventana.lower())

    st.divider()
    st.markdown("### 🔍 Detalle de una carta")
    _render_detalle_carta(serie, resumen)

    st.divider()
    st.markdown("### 🩺 Salud de las tiendas")
    _render_salud_tiendas(dias)


# ---------------------------------------------------------------------------
# PESTAÑA DE ADMINISTRACIÓN
# ---------------------------------------------------------------------------
# Cada operación abre y cierra su propia sesión con `with SessionLocal()`: son
# escrituras puntuales disparadas por un clic, no una unidad de trabajo larga,
# y dejar una sesión viva entre reruns de Streamlit termina en objetos
# desprendidos o en un lock de SQLite tomado por una pestaña olvidada.

# Una sola barra suelta en el nombre es el error que hace desaparecer una carta
# del seguimiento sin aviso: las dobles y split se escriben con ` // `.
_BARRA_SIMPLE = re.compile(r"(?<!/)/(?!/)")

# Opciones de los filtros de la grilla. `None` = no filtrar por ese criterio.
TODOS_LOS_MAZOS = "Todos los mazos"
GRUPO_TOKENS = "🎟️ Tokens y emblemas"
ETIQUETAS_TIPO = {TIPO_CARTA: "Carta", TIPO_TOKEN: "Token o emblema"}
FILTROS_ESTADO = {"Todas": None, "Solo activas": True, "Solo inactivas": False}


def _hoy_utc() -> date:
    """Hoy en UTC: la misma vara con la que `obtener_tasa_vigente` resuelve la
    vigencia y con la que se numeran las corridas (`ejecucion_id`)."""
    return datetime.now(timezone.utc).date()


def _leer_wishlist() -> pd.DataFrame:
    """Wishlist completa, sin caché.

    A propósito no pasa por `st.cache_data`: son ~120 filas y el editor tiene
    que mostrar el efecto de cada cambio en el rerun siguiente, no cuando
    venza un TTL.
    """
    with SessionLocal() as session:
        return pd.DataFrame(
            [
                {
                    "id": fila.id,
                    "carta_nombre": fila.carta_nombre,
                    "tipo": fila.tipo,
                    "mazo": fila.mazo or "",
                    "generado_por": fila.generado_por or "",
                    "activa": bool(fila.activa),
                }
                for fila in listar_wishlist(session)
            ],
            columns=["id", "carta_nombre", "tipo", "mazo", "generado_por", "activa"],
        )


def _aplicar_cambios_activa(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    """Callback del `st.data_editor`: lee las ediciones y las persiste.

    Corre antes del rerun, así que cuando la grilla se vuelve a dibujar ya
    está leyendo la base escrita.
    """
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return

    # `to_dict("records")` conserva el orden dibujado, que es contra lo que
    # el editor reporta las posiciones editadas.
    with SessionLocal() as session:
        activadas, desactivadas = aplicar_cambios_activa(
            session, cambios, filas_visibles.to_dict("records")
        )

    if activadas:
        _flash("wishlist", "success", f"✅ Reactivada(s): {', '.join(activadas)}")
    if desactivadas:
        _flash(
            "wishlist",
            "warning",
            f"💤 Fuera de las próximas corridas y del análisis de compra: {', '.join(desactivadas)}",
        )

    if activadas or desactivadas:
        logger.info(
            f"Wishlist editada desde el dashboard: {len(activadas)} activada(s), "
            f"{len(desactivadas)} desactivada(s)."
        )
        # `activa` también decide qué se ofrece para comprar en el Análisis
        # (`solo_activas`), y eso se lee del snapshot cacheado.
        refrescar_caches()


def _mazos_conocidos(wishlist: pd.DataFrame) -> List[str]:
    """Mazos ya usados en la wishlist, ordenados y sin vacíos."""
    if wishlist.empty:
        return []
    return sorted({m for m in wishlist["mazo"] if m})


# Mazo bajado o pegado, a la espera de que el usuario elija qué secciones
# importar. Vive en `session_state` porque la descarga y el alta son dos clics
# distintos, con un rerun en el medio.
CLAVE_MAZO_IMPORTADO = "_mazo_importado"


def _render_importar_mazo() -> None:
    """Carga un mazo entero a la wishlist desde Moxfield, Archidekt o una lista pegada."""
    with st.expander("📥 Importar un mazo completo", expanded=CLAVE_MAZO_IMPORTADO in st.session_state):
        st.caption(
            "Pega el enlace público de **Moxfield** o **Archidekt**, o la lista exportada en "
            "texto (`1 Sol Ring`, con encabezados `Sideboard` / `Maybeboard` opcionales). "
            "Después eliges qué secciones entran. Las tierras básicas no se importan."
        )
        col_url, col_boton = st.columns([4, 1])
        url = col_url.text_input("Enlace del mazo", placeholder="https://moxfield.com/decks/…", key="_mazo_url")
        texto = st.text_area("…o pega la lista", height=120, key="_mazo_texto",
                             placeholder="Commander\n1 Frodo, Adventurous Hobbit\nDeck\n1 Sol Ring\nSideboard\n1 Naturalize")
        nombre_pegado = st.text_input("Nombre del mazo (si pegas la lista)", key="_mazo_nombre_texto")
        with col_boton:
            st.write("")
            st.write("")
            cargar = st.button("Cargar mazo", width="stretch")

        if cargar:
            try:
                with st.spinner("Bajando el mazo..."):
                    if url.strip():
                        st.session_state[CLAVE_MAZO_IMPORTADO] = descargar_mazo(url)
                    elif texto.strip():
                        st.session_state[CLAVE_MAZO_IMPORTADO] = parsear_texto(
                            texto, nombre=nombre_pegado.strip() or "Mazo pegado"
                        )
                    else:
                        st.warning("Pega un enlace o una lista.")
            except MazoNoDisponible as e:
                st.error(str(e))
            except Exception as e:
                logger.error(f"Fallo importando el mazo: {e}", exc_info=True)
                st.error(f"No se pudo cargar el mazo: {e}")

        mazo = st.session_state.get(CLAVE_MAZO_IMPORTADO)
        if mazo is None:
            return

        por_seccion = mazo.por_seccion()
        st.markdown(f"**{mazo.nombre}** · {mazo.fuente} · {len(mazo.cartas)} cartas")
        nombre_mazo = st.text_input(
            "Guardar con el mazo", value=mazo.nombre, key="_mazo_nombre_final",
            help="Es el valor de la columna Mazo en la wishlist. Se puede reutilizar uno existente.",
        )
        elegidas = []
        cols = st.columns(len(SECCIONES))
        for col, (clave, etiqueta) in zip(cols, SECCIONES.items()):
            cantidad = len(por_seccion.get(clave, []))
            if col.checkbox(f"{etiqueta} ({cantidad})", value=clave in SECCIONES_POR_DEFECTO,
                            disabled=cantidad == 0, key=f"_mazo_sec_{clave}") and cantidad:
                elegidas.append(clave)

        vista = pd.DataFrame(
            [{"Sección": SECCIONES[c.seccion], "Carta": c.nombre, "Cantidad": c.cantidad}
             for c in mazo.cartas if c.seccion in elegidas]
        )
        st.dataframe(vista, width="stretch", hide_index=True, height=240)

        col_ok, col_cancelar = st.columns([1, 1])
        if col_ok.button(f"➕ Agregar {len(vista)} cartas a la wishlist", width="stretch",
                         disabled=vista.empty, type="primary"):
            try:
                with SessionLocal() as session:
                    resultado = importar_a_wishlist(session, mazo, secciones=elegidas, nombre_mazo=nombre_mazo)
                refrescar_caches()
                detalle = f"{len(resultado.agregadas)} agregada(s)"
                if resultado.ya_estaban:
                    detalle += f", {len(resultado.ya_estaban)} ya estaba(n) y conservan su mazo"
                if resultado.omitidas:
                    detalle += f", {len(resultado.omitidas)} tierra(s) básica(s) omitida(s)"
                _flash("wishlist", "success", f"📥 Mazo **{nombre_mazo}** importado: {detalle}.")
                del st.session_state[CLAVE_MAZO_IMPORTADO]
                st.rerun()
            except Exception as e:
                logger.error(f"Fallo dando de alta el mazo: {e}", exc_info=True)
                st.error(f"No se pudo importar: {e}")
        if col_cancelar.button("Descartar", width="stretch"):
            del st.session_state[CLAVE_MAZO_IMPORTADO]
            st.rerun()


def _render_gestor_wishlist() -> None:
    st.subheader("📚 Catálogo de cartas (wishlist)")
    st.caption(
        "Lo que el pipeline sale a buscar en cada corrida. Es la tabla `dim_wishlist`: "
        "desactivar una carta la saca de las próximas corridas sin borrar su historial de precios."
    )

    try:
        wishlist = _leer_wishlist()
    except Exception as e:
        logger.error(f"No se pudo leer la wishlist: {e}", exc_info=True)
        st.error(
            f"No se pudo leer `dim_wishlist`: {e}\n\n"
            "Si la tabla no existe todavía, corre `uv run alembic upgrade head`."
        )
        return

    # --- Alta de cartas y tokens ---
    with st.form("form_agregar_carta", clear_on_submit=True):
        st.markdown("**➕ Agregar carta o token al catálogo**")
        # Dentro de un formulario los widgets no reaccionan entre sí hasta el
        # envío, así que Mazo y Generado por se muestran siempre: cuál se usa
        # lo decide el tipo al guardar.
        tipo_nuevo = st.radio(
            "Tipo",
            options=list(ETIQUETAS_TIPO),
            format_func=ETIQUETAS_TIPO.get,
            horizontal=True,
            help=(
                "Un token o emblema no pertenece a un mazo: lo genera cualquier carta con el "
                "efecto. Se escribe pelado ('Bird', 'Elephant // Zombie') y queda guardado con "
                "la marca ('Bird Token'); un emblema va con su nombre completo "
                "('Ral, Crackling Wit Emblem')."
            ),
        )
        col_nombre, col_mazo, col_origen = st.columns([2, 1, 1])
        nombre_nuevo = col_nombre.text_input(
            "Nombre de la carta o token",
            placeholder="Sol Ring",
            help=(
                "Exactamente como en Scryfall, que es como la guardan las tiendas. "
                "Las dobles y split van con ` // `: 'Malakir Rebirth // Malakir Mire'."
            ),
        )
        generado_por_nuevo = col_origen.text_input(
            "Generado por (solo tokens)",
            placeholder="Swan Song",
            help="Qué cartas producen el token. Es informativo: sirve para saber por qué está en la lista.",
        )
        # Combobox en vez de texto libre: al escribir filtra los mazos que ya
        # existen en la tabla, pero `accept_new_options` deja igual crear uno
        # nuevo. Tipear el mazo a mano invitaba a "Zhulodok, Void Gorger" y
        # "Zhulodok Void Gorger" conviviendo como dos grupos distintos.
        mazo_nuevo = col_mazo.selectbox(
            "Mazo",
            options=_mazos_conocidos(wishlist),
            index=None,
            accept_new_options=True,
            placeholder="Elige o escribe uno nuevo...",
            help="Con qué mazo se agrupa en el dashboard. Escribe para filtrar los que ya existen.",
        )
        agregar = st.form_submit_button("Agregar al catálogo", width="stretch")

    _mostrar_flash("wishlist")

    if agregar:
        nombre_limpio = nombre_nuevo.strip()
        # El selectbox devuelve None si no se eligió ni escribió nada.
        mazo_limpio = (mazo_nuevo or "").strip() or None
        generado_por_limpio = (generado_por_nuevo or "").strip() or None

        if not nombre_limpio:
            st.error("El nombre de la carta no puede ir vacío.")
        elif _BARRA_SIMPLE.search(nombre_limpio):
            # Con una sola barra el nombre no calza con ninguna tienda y la
            # carta se pierde en silencio: mejor frenarla acá.
            st.error(
                f"`{nombre_limpio}` tiene una barra simple. Las cartas dobles y split se "
                "escriben con ` // ` (doble barra con espacios), como en Scryfall; con una "
                "sola barra no calza con ninguna tienda y la carta desaparece del seguimiento."
            )
        else:
            try:
                with SessionLocal() as session:
                    entrada = agregar_a_wishlist(
                        session, nombre_limpio, mazo_limpio, activa=True,
                        tipo=tipo_nuevo, generado_por=generado_por_limpio,
                    )
                    # Un token se guarda canonizado ("Bird" -> "Bird Token"):
                    # el nombre que se reporta es el que quedó en la base.
                    nombre_guardado = entrada.carta_nombre
                ya_estaba = nombre_guardado in set(wishlist["carta_nombre"])

                if ya_estaba:
                    texto = f"✅ `{nombre_guardado}` ya estaba en el catálogo: quedó activa y con el mazo actualizado."
                else:
                    texto = f"✅ `{nombre_guardado}` agregada al catálogo. Entra en la próxima corrida del pipeline."
                _flash("wishlist", "success", texto)
                logger.info(
                    f"Entrada agregada a la wishlist desde el dashboard: '{nombre_guardado}' "
                    f"({tipo_nuevo}, {mazo_limpio or generado_por_limpio})."
                )
                st.rerun()
            except Exception as e:
                logger.error(f"No se pudo agregar '{nombre_limpio}' a la wishlist: {e}", exc_info=True)
                st.error(f"No se pudo agregar la carta: {e}")

    # --- Grilla editable ---
    if wishlist.empty:
        st.info(
            "El catálogo está vacío: el pipeline abortaría con `WishlistVacia`. "
            "Agrega cartas con el formulario, o siembra las 117 iniciales con "
            "`uv run scripts/sembrar_catalogo.py`."
        )
        return

    activas = int(wishlist["activa"].sum())
    tokens = int((wishlist["tipo"] == TIPO_TOKEN).sum())
    st.metric(
        "Cartas activas", f"{activas} / {len(wishlist)}",
        help=f"{tokens} de las {len(wishlist)} entradas son tokens o emblemas." if tokens else None,
    )

    col_busqueda, col_mazo_filtro, col_estado = st.columns([2, 1.4, 1])
    busqueda = col_busqueda.text_input(
        "Buscar en el catálogo",
        placeholder="Filtra por nombre, mazo o carta que lo genera...",
        key="busqueda_wishlist",
    ).strip()
    # Los tokens entran al filtro de mazo como un grupo más: no tienen mazo,
    # pero es donde uno va a buscarlos.
    mazo_filtro = col_mazo_filtro.selectbox(
        "Filtrar por mazo",
        options=[TODOS_LOS_MAZOS, *_mazos_conocidos(wishlist), GRUPO_TOKENS],
        key="filtro_mazo_wishlist",
    )
    estado_filtro = col_estado.selectbox(
        "Estado",
        options=list(FILTROS_ESTADO),
        key="filtro_estado_wishlist",
        help="Las inactivas no se buscan en la próxima corrida.",
    )

    filas_visibles = wishlist
    if busqueda:
        patron = busqueda.lower()
        filas_visibles = filas_visibles[
            filas_visibles["carta_nombre"].str.lower().str.contains(patron, regex=False)
            | filas_visibles["mazo"].str.lower().str.contains(patron, regex=False)
            | filas_visibles["generado_por"].str.lower().str.contains(patron, regex=False)
        ]
    if mazo_filtro == GRUPO_TOKENS:
        filas_visibles = filas_visibles[filas_visibles["tipo"] == TIPO_TOKEN]
    elif mazo_filtro != TODOS_LOS_MAZOS:
        filas_visibles = filas_visibles[filas_visibles["mazo"] == mazo_filtro]
    if FILTROS_ESTADO[estado_filtro] is not None:
        filas_visibles = filas_visibles[filas_visibles["activa"] == FILTROS_ESTADO[estado_filtro]]

    if filas_visibles.empty:
        st.info("Ninguna carta coincide con los filtros aplicados.")
        return

    filas_visibles = filas_visibles.reset_index(drop=True)

    if len(filas_visibles) != len(wishlist):
        st.caption(f"Mostrando {len(filas_visibles)} de {len(wishlist)} cartas.")

    # La clave del editor incluye los tres filtros: al cambiar cualquiera
    # cambian las posiciones de las filas, y un widget con la misma clave
    # arrastraría `edited_rows` viejo y aplicaría el toggle sobre la carta
    # equivocada.
    clave_editor = f"editor_wishlist::{busqueda.lower()}::{mazo_filtro}::{estado_filtro}"

    st.data_editor(
        filas_visibles,
        key=clave_editor,
        hide_index=True,
        width="stretch",
        num_rows="fixed",  # Las altas van por el formulario, con validación de nombre.
        disabled=["id", "carta_nombre", "tipo", "mazo", "generado_por"],
        column_config={
            "id": None,  # Clave interna, no aporta nada en pantalla.
            "carta_nombre": st.column_config.TextColumn("Carta", width="large"),
            "tipo": st.column_config.TextColumn("Tipo", width="small"),
            "mazo": st.column_config.TextColumn("Mazo", width="medium"),
            "generado_por": st.column_config.TextColumn(
                "Generado por", width="medium",
                help="Solo tokens: qué cartas lo producen.",
            ),
            "activa": st.column_config.CheckboxColumn(
                "Activa",
                help="Destildar la saca de las próximas corridas; su historial de precios queda intacto.",
                default=True,
            ),
        },
        on_change=_aplicar_cambios_activa,
        args=(clave_editor, filas_visibles),
    )
    st.caption(
        "Marca o desmarca **Activa** para incluir o excluir una carta del próximo `uv run main.py`. "
        "Para cambiarle el mazo o las cartas que generan un token, vuelve a agregarla con el "
        "formulario de arriba."
    )


def _render_gestor_tasa() -> None:
    st.subheader("💵 Tasa de cambio CLP/USD")
    st.caption(
        "Con esta tasa el pipeline convierte a pesos el benchmark en dólares de Card Kingdom. "
        "Es la tabla `dim_tasa_cambio`: cada valor queda con su fecha de vigencia y el histórico "
        "ya cargado no se recalcula."
    )

    try:
        with SessionLocal() as session:
            historial = [
                {"Vigente desde": t.fecha_vigencia, "Tasa CLP/USD": t.valor_clp}
                for t in historial_tasas(session)
            ]
            tasa_actual = obtener_tasa_vigente(session) if historial else None
    except Exception as e:
        logger.error(f"No se pudo leer el historial de tasas: {e}", exc_info=True)
        st.error(
            f"No se pudo leer `dim_tasa_cambio`: {e}\n\n"
            "Si la tabla no existe todavía, corre `uv run alembic upgrade head`."
        )
        return

    col_vigente, col_form = st.columns([1, 2])

    with col_vigente:
        if tasa_actual is None:
            st.error("Sin tasa registrada")
            st.caption("El pipeline aborta con `TasaCambioNoDisponible` hasta que registres una.")
        else:
            desde = historial[-1]["Vigente desde"]
            st.metric("Tasa vigente hoy", f"${tasa_actual:,.0f}".replace(",", "."))
            st.caption(f"Vigente desde el {desde.isoformat()} · {len(historial)} valor(es) en el historial")

    with col_form:
        hoy = _hoy_utc()
        ya_hay_de_hoy = any(t["Vigente desde"] == hoy for t in historial)

        with st.form("form_tasa", clear_on_submit=False):
            st.markdown(f"**💾 Registrar la tasa de hoy ({hoy.isoformat()}, UTC)**")
            nuevo_valor = st.number_input(
                "Tasa CLP/USD",
                min_value=1.0,
                max_value=10_000.0,
                value=float(tasa_actual) if tasa_actual else 800.0,
                step=10.0,
                format="%.2f",
                help="Cuántos pesos vale un dólar para efectos del benchmark.",
            )
            if ya_hay_de_hoy:
                st.caption("⚠️ Ya hay una tasa registrada para hoy: guardar la corrige en vez de duplicarla.")
            guardar = st.form_submit_button("Guardar tasa", width="stretch")

    _mostrar_flash("tasa")

    if guardar:
        try:
            with SessionLocal() as session:
                registrar_tasa(session, hoy, float(nuevo_valor))

            # La pestaña de Análisis compara contra esta tasa: sin limpiar el
            # caché seguiría usando la anterior hasta que venza el TTL.
            refrescar_caches()

            verbo = "corregida" if ya_hay_de_hoy else "registrada"
            _flash(
                "tasa",
                "success",
                f"💵 Tasa {verbo}: ${nuevo_valor:,.0f} vigente desde el {hoy.isoformat()}. ".replace(",", ".")
                + "Los precios ya cargados conservan la tasa con que se convirtieron.",
            )
            logger.info(f"Tasa CLP/USD {verbo} desde el dashboard: {nuevo_valor} vigente {hoy}.")
            st.rerun()
        except Exception as e:
            logger.error(f"No se pudo registrar la tasa: {e}", exc_info=True)
            st.error(f"No se pudo registrar la tasa: {e}")

    if historial:
        with st.expander("🕒 Historial de tasas"):
            st.dataframe(
                pd.DataFrame(historial).iloc[::-1],  # La más reciente arriba.
                width="stretch",
                hide_index=True,
                column_config={
                    "Tasa CLP/USD": st.column_config.NumberColumn(format="$%.2f"),
                },
            )
            st.caption(
                "Se registra una fila por fecha de vigencia; la tasa aplicable a un día es la "
                "más reciente que no sea posterior a ese día."
            )


def _aplicar_cambios_tiendas(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    """Callback de la grilla de tiendas: toggles de `activa` y condiciones comerciales.

    Las dos cosas llegan en el mismo `edited_rows`, y cada helper se queda con
    las columnas que le tocan.
    """
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return

    filas = filas_visibles.to_dict("records")
    with SessionLocal() as session:
        activadas, desactivadas = aplicar_cambios_activa_tiendas(session, cambios, filas)
        condiciones, errores = aplicar_cambios_condiciones_tiendas(session, cambios, filas)

    if condiciones:
        _flash(
            "tiendas",
            "success",
            f"💰 Condiciones actualizadas ({len(condiciones)}): el Dólar Efectivo se "
            "recalcula con los costos nuevos, también sobre las corridas ya cargadas.",
        )
        # Los costos entran en el cálculo: sin esto la pestaña de Análisis sigue
        # mostrando el ranking viejo hasta que venza el TTL de 60 s.
        refrescar_caches()

    for error in errores:
        _flash("tiendas", "warning", f"⚠️ Valor rechazado — {error}")

    if activadas:
        _flash("tiendas", "success", f"✅ Vuelven a consultarse: {', '.join(activadas)}")
    if desactivadas:
        _flash(
            "tiendas",
            "warning",
            f"💤 Ya no se consultan: {', '.join(desactivadas)}. Su historial de precios queda intacto.",
        )

    if activadas or desactivadas:
        logger.info(
            f"Tiendas editadas desde el dashboard: {len(activadas)} activada(s), "
            f"{len(desactivadas)} desactivada(s)."
        )


def _render_gestor_tiendas() -> None:
    st.subheader("🏪 Tiendas rastreadas")
    st.caption(
        "Qué tiendas recorre el pipeline. Es la tabla `dim_tiendas`: desactivar una la saca "
        "de todas las corridas —hasta que la vuelvas a activar— sin borrar los precios que ya "
        "trajo. Para saltarse una sola vez, usa el selector de la pestaña **Actualizar precios**."
    )

    try:
        tiendas = _leer_tiendas()
    except Exception as e:
        logger.error(f"No se pudieron leer las tiendas: {e}", exc_info=True)
        st.error(
            f"No se pudo leer `dim_tiendas`: {e}\n\n"
            "Si la columna `activa` no existe todavía, corre `uv run alembic upgrade head`."
        )
        return

    _mostrar_flash("tiendas")

    if tiendas.empty:
        st.info(
            "No hay tiendas registradas: el pipeline abortaría. Siémbralas con "
            "`uv run scripts/sembrar_catalogo.py`."
        )
        return

    st.metric("Tiendas activas", f"{int(tiendas['activa'].sum())} / {len(tiendas)}")

    clave_editor = "editor_tiendas"
    st.data_editor(
        tiendas,
        key=clave_editor,
        hide_index=True,
        width="stretch",
        num_rows="fixed",  # Agregar una tienda exige además su extractor: no va por acá.
        disabled=["id", "nombre", "url_base"],
        column_config={
            "id": None,
            "nombre": st.column_config.TextColumn("Tienda", width="medium"),
            "url_base": st.column_config.LinkColumn("URL", width="large"),
            "activa": st.column_config.CheckboxColumn(
                "Se consulta",
                help="Destildar la saca de las próximas corridas; sus precios ya cargados quedan.",
                default=True,
            ),
            "comision_pct": st.column_config.NumberColumn(
                "Comisión",
                help="Porcentaje que el comprador paga SOBRE el precio publicado (5 = 5%). "
                     "Cero si ya viene incluida en el precio.",
                format="%.1f%%", min_value=0, max_value=100, step=0.5, default=0,
            ),
            "descuento_pct": st.column_config.NumberColumn(
                "Descuento",
                help="Promoción vigente SOBRE el precio publicado (15 = 15%). Se aplica antes "
                     "que la comisión. Vuelve a cero cuando termina: re-evalúa también lo ya cargado.",
                format="%.1f%%", min_value=0, max_value=100, step=0.5, default=0,
            ),
            "descuento_nota": st.column_config.TextColumn(
                "Código / nota",
                help="Cómo se obtiene el descuento: el código promocional, o hasta cuándo dura.",
                width="medium",
            ),
        },
        on_change=_aplicar_cambios_tiendas,
        args=(clave_editor, tiendas),
    )
    st.caption(
        "La **comisión** y el **descuento** entran en el Dólar Efectivo: el indicador se calcula "
        f"sobre el costo total (precio − descuento + comisión + entrega repartida entre "
        f"{CANASTA_CARTAS} cartas), no sobre el precio de la etiqueta. Los costos de **entrega** se editan más abajo. Como son "
        "configuración y no historial, editarlos re-evalúa también las corridas ya cargadas.\n\n"
        "Sumar una tienda nueva no se hace desde acá: además de la fila necesita un extractor "
        "para su tecnología en `src/extractors/` y su dominio en `ExtractorFactory`."
    )


def _leer_entregas() -> pd.DataFrame:
    """Modalidades de entrega con el nombre de su tienda. Sin caché: son pocas filas."""
    with SessionLocal() as session:
        tiendas = {t.id: t.nombre for t in listar_tiendas(session)}
        filas = [
            {
                "id": e.id,
                "tienda": tiendas.get(e.tienda_id, str(e.tienda_id)),
                "modalidad": MODALIDADES.get(e.modalidad, e.modalidad),
                "costo": float(e.costo or 0),
                "gratis_desde": e.gratis_desde,
                "plazo_dias": e.plazo_dias,
                "comuna": e.comuna,
                "preferida": bool(e.preferida),
            }
            for e in listar_entregas(session)
        ]

    return pd.DataFrame(
        filas,
        columns=["id", "tienda", "modalidad", "costo", "gratis_desde",
                 "plazo_dias", "comuna", "preferida"],
    ).astype({"preferida": bool})


def _aplicar_cambios_entregas(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    """Callback de la grilla de entregas."""
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return

    filas = filas_visibles.to_dict("records")
    with SessionLocal() as session:
        aplicados, errores = aplicar_cambios_entregas(session, cambios, filas)

    if aplicados:
        _flash(
            "entregas",
            "success",
            f"\U0001F69A Entrega actualizada ({len(aplicados)}): el Dolar Efectivo se recalcula "
            "con el costo nuevo, tambien sobre las corridas ya cargadas.",
        )
        # Entra en el cálculo: sin esto la pestaña de Análisis sigue mostrando
        # el ranking viejo hasta que venza el TTL de 60 s.
        refrescar_caches()

    for error in errores:
        _flash("entregas", "warning", f"\u26A0\uFE0F Valor rechazado - {error}")


def _render_gestor_entregas() -> None:
    st.subheader("\U0001F69A Como llega la carta")
    st.caption(
        "Cada forma de recibir la carta es una fila, con su costo. La marcada como "
        "**preferida** es la que usa el Dolar Efectivo; si ninguna lo esta, gana la mas "
        "barata. Por eso una tienda que prefiere el retiro y no lo cobra compite con entrega "
        "cero, en vez de arrastrar un despacho que no vas a pagar."
    )

    _mostrar_flash("entregas")

    tiendas = _leer_tiendas()
    if tiendas.empty:
        return

    with st.expander("\u2795 Agregar o actualizar una modalidad"):
        with st.form("form_entrega", clear_on_submit=True):
            col_tienda, col_modalidad = st.columns(2)
            nombre_tienda = col_tienda.selectbox("Tienda", options=tiendas["nombre"].tolist())
            etiqueta_modalidad = col_modalidad.selectbox(
                "Modalidad", options=list(MODALIDADES.values())
            )

            col_costo, col_gratis, col_plazo = st.columns(3)
            costo = col_costo.number_input("Costo", min_value=0, step=500, value=0)
            gratis_desde = col_gratis.number_input(
                "Gratis desde", min_value=0, step=1000, value=0,
                help="Monto de compra desde el cual no se cobra. Cero = nunca.",
            )
            plazo = col_plazo.number_input("Plazo (dias)", min_value=0, max_value=365, value=0)

            col_comuna, col_preferida = st.columns([2, 1])
            comuna = col_comuna.text_input("Comuna", placeholder="Providencia")
            preferida = col_preferida.checkbox(
                "Preferida", help="La que usa el Dolar Efectivo. Solo una por tienda."
            )

            if st.form_submit_button("Guardar", width="stretch"):
                # El selectbox muestra la etiqueta; la base guarda la clave.
                modalidad = next(k for k, v in MODALIDADES.items() if v == etiqueta_modalidad)
                tienda_id = int(tiendas.loc[tiendas["nombre"] == nombre_tienda, "id"].iloc[0])
                try:
                    with SessionLocal() as session:
                        guardar_entrega(
                            session, tienda_id, modalidad,
                            costo=float(costo),
                            gratis_desde=float(gratis_desde) or None,
                            plazo_dias=int(plazo) or None,
                            comuna=comuna,
                            preferida=preferida,
                        )
                    refrescar_caches()
                    _flash(
                        "entregas", "success",
                        f"\U0001F69A {nombre_tienda}: {etiqueta_modalidad} guardada.",
                    )
                    st.rerun()
                except Exception as e:
                    logger.error(f"No se pudo guardar la entrega: {e}", exc_info=True)
                    st.error(f"No se pudo guardar la modalidad: {e}")

    with SessionLocal() as session:
        pendientes = tiendas_sin_entrega(session)
    if pendientes:
        st.warning(
            "Sin modalidad declarada, asi que se comparan como si la entrega fuera gratis "
            f"y quedan favorecidas en el ranking: {', '.join(pendientes)}."
        )

    entregas = _leer_entregas()
    if entregas.empty:
        st.info("Todavia no hay ninguna modalidad registrada.")
        return

    clave_editor = "editor_entregas"
    st.data_editor(
        entregas,
        key=clave_editor,
        hide_index=True,
        width="stretch",
        num_rows="fixed",  # Las altas van por el formulario, que valida la modalidad.
        disabled=["id", "tienda", "modalidad"],
        column_config={
            "id": None,
            "tienda": st.column_config.TextColumn("Tienda", width="medium"),
            "modalidad": st.column_config.TextColumn("Modalidad", width="medium"),
            "costo": st.column_config.NumberColumn(
                "Costo",
                help="Por PEDIDO, no por carta: se prorratea entre las cartas de la canasta.",
                format="$%d", min_value=0, step=500, default=0,
            ),
            "gratis_desde": st.column_config.NumberColumn(
                "Gratis desde",
                help="Monto de compra desde el cual no se cobra. Vacio = nunca.",
                format="$%d", min_value=0, step=1000,
            ),
            "plazo_dias": st.column_config.NumberColumn(
                "Plazo", help="Dias habiles estimados.", format="%d d",
                min_value=0, max_value=365,
            ),
            "comuna": st.column_config.TextColumn("Comuna", width="small"),
            "preferida": st.column_config.CheckboxColumn(
                "Preferida",
                help="La modalidad con la que se compara esta tienda. Solo una por tienda.",
                default=False,
            ),
        },
        on_change=_aplicar_cambios_entregas,
        args=(clave_editor, entregas),
    )


def _leer_vendedores(df: pd.DataFrame) -> pd.DataFrame:
    """Vendedores del marketplace: los guardados en `dim_vendedor_entrega` más
    los vistos en el snapshot vigente que todavía no tienen condición propia.

    Los vistos van con `id` vacío y con la condición de la tienda que hoy se les
    aplica, para que editar esa fila sea darlos de alta.
    """
    with SessionLocal() as session:
        tiendas = {t.id: t.nombre for t in listar_tiendas(session)}
        guardados = {
            (v.tienda_id, v.vendedor): {
                "id": v.id, "tienda_id": v.tienda_id, "vendedor": v.vendedor,
                "modalidad": MODALIDADES.get(v.modalidad, v.modalidad),
                "costo": float(v.costo or 0), "gratis_desde": v.gratis_desde,
                "plazo_dias": v.plazo_dias, "comuna": v.comuna, "nota": v.nota,
                "cartas": 0, "propia": True, "quitar": False,
            }
            for v in listar_vendedores(session)
        }
    ids_por_nombre = {nombre: tid for tid, nombre in tiendas.items()}

    if not df.empty and 'Vendedor' in df.columns:
        vistos = df[df['Vendedor'].notna()]
        conteo = vistos.groupby(['Tienda', 'Vendedor'])['Carta'].nunique()
        for (tienda, vendedor), cartas in conteo.items():
            tid = ids_por_nombre.get(tienda)
            if tid is None:
                continue
            clave = (tid, vendedor)
            if clave in guardados:
                guardados[clave]["cartas"] = int(cartas)
                continue
            fila_tienda = vistos[(vistos['Tienda'] == tienda) & (vistos['Vendedor'] == vendedor)].iloc[0]
            guardados[clave] = {
                "id": None, "tienda_id": tid, "vendedor": vendedor,
                "modalidad": MODALIDADES.get(fila_tienda.get('Modalidad_Entrega'), fila_tienda.get('Modalidad_Entrega')),
                "costo": float(fila_tienda.get('Costo_Entrega') or 0),
                "gratis_desde": fila_tienda.get('Entrega_Gratis_Desde'),
                "plazo_dias": fila_tienda.get('Plazo_Dias'), "comuna": fila_tienda.get('Comuna'),
                "nota": None, "cartas": int(cartas), "propia": False, "quitar": False,
            }

    columnas = ["id", "tienda_id", "vendedor", "cartas", "propia", "modalidad", "costo",
                "gratis_desde", "plazo_dias", "comuna", "nota", "quitar"]
    filas = sorted(guardados.values(), key=lambda f: (not f["propia"], -f["cartas"], f["vendedor"]))
    tabla = pd.DataFrame(filas, columns=columnas).astype({"propia": bool, "quitar": bool})
    # Las columnas de texto llegan como NaN (float) cuando todas están vacías,
    # y el editor rechaza editar texto sobre un float.
    for columna in ("comuna", "nota", "modalidad"):
        tabla[columna] = tabla[columna].where(tabla[columna].notna(), None).astype(object)
    for columna in ("gratis_desde", "plazo_dias", "costo"):
        tabla[columna] = pd.to_numeric(tabla[columna], errors="coerce")
    return tabla


def _aplicar_cambios_vendedores(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return
    filas = filas_visibles.to_dict("records")
    with SessionLocal() as session:
        aplicados, errores = aplicar_cambios_vendedores(session, cambios, filas)
    if aplicados:
        _flash(
            "vendedores", "success",
            f"🧩 Vendedores actualizados ({len(aplicados)}): el costo real y el optimizador "
            "ya usan la condición propia, también sobre las corridas ya cargadas.",
        )
        refrescar_caches()
    for error in errores:
        _flash("vendedores", "warning", f"⚠️ Valor rechazado - {error}")


def _render_gestor_vendedores(df: pd.DataFrame) -> None:
    st.subheader("🧩 Vendedores del marketplace")
    st.caption(
        "En marketplace.scry.cl cada vendedor es un pedido aparte, y la fila de la tienda "
        "es el **peor caso** ($4.000 por vendedor). Acá se afina vendedor por vendedor a "
        "medida que se les compra: edita la fila de uno visto y queda con condición "
        "**propia**; marca *Quitar* para que vuelva a la de la tienda."
    )
    _mostrar_flash("vendedores")

    vendedores = _leer_vendedores(df)
    if vendedores.empty:
        st.info("Todavía no hay vendedores del marketplace en el snapshot vigente.")
        return
    propios = int(vendedores['propia'].sum())
    st.caption(f"{len(vendedores)} vendedores vistos · {propios} con condición propia.")

    clave_editor = "editor_vendedores"
    st.data_editor(
        vendedores,
        key=clave_editor, hide_index=True, width="stretch", num_rows="fixed", height=360,
        disabled=["id", "tienda_id", "vendedor", "cartas", "propia"],
        column_config={
            "id": None, "tienda_id": None,
            "vendedor": st.column_config.TextColumn("Vendedor", width="medium"),
            "cartas": st.column_config.NumberColumn("Cartas hoy", format="%d",
                                                    help="Cartas de la wishlist que vende en el snapshot vigente."),
            "propia": st.column_config.CheckboxColumn("Propia", help="Tiene condición propia guardada."),
            "modalidad": st.column_config.SelectboxColumn("Modalidad", options=list(MODALIDADES.values()), required=True),
            "costo": st.column_config.NumberColumn("Costo", format="$%d", min_value=0, step=500),
            "gratis_desde": st.column_config.NumberColumn("Gratis desde", format="$%d", min_value=0, step=1000),
            "plazo_dias": st.column_config.NumberColumn("Plazo", format="%d d", min_value=0, max_value=365),
            "comuna": st.column_config.TextColumn("Comuna", width="small"),
            "nota": st.column_config.TextColumn("Nota", width="medium",
                                                help="Cómo se coordina: 'entrega en PiedraBruja los sábados'."),
            "quitar": st.column_config.CheckboxColumn("Quitar", help="Borra la condición propia."),
        },
        on_change=_aplicar_cambios_vendedores,
        args=(clave_editor, vendedores),
    )


def _leer_tokens_wishlist() -> pd.DataFrame:
    """Tokens activos con su ficha y cuántas impresiones tienen declaradas."""
    with SessionLocal() as session:
        filas = [
            {
                "carta_nombre": w.carta_nombre,
                "generado_por": w.generado_por or "",
                "ficha": w.ficha or "",
            }
            for w in listar_wishlist(session, solo_activas=True)
            if w.tipo == TIPO_TOKEN
        ]
        impresiones = listar_impresiones(session)

    aceptadas, totales = {}, {}
    for impresion in impresiones:
        totales[impresion.carta_nombre] = totales.get(impresion.carta_nombre, 0) + 1
        if impresion.aceptada:
            aceptadas[impresion.carta_nombre] = aceptadas.get(impresion.carta_nombre, 0) + 1

    for fila in filas:
        fila["impresiones"] = (
            f"{aceptadas.get(fila['carta_nombre'], 0)} de {totales[fila['carta_nombre']]}"
            if fila["carta_nombre"] in totales else "—"
        )
    return pd.DataFrame(filas, columns=["carta_nombre", "ficha", "generado_por", "impresiones"])


def _identificar_tokens(tokens: List[tuple]) -> None:
    """Le pregunta a Scryfall quiénes son y guarda lo que encuentre."""
    with st.spinner(f"Preguntándole a Scryfall por {len(tokens)} token(s)…"):
        identificados, fallidos = identificar_varios(tokens)
        with SessionLocal() as session:
            for identidad in identificados:
                guardar_identidad(session, identidad)

    for identidad in identificados:
        _flash(
            "tokens", "success",
            f"🔎 **{identidad.carta_nombre}** → {identidad.ficha} · "
            f"{len(identidad.impresiones)} impresión(es) aceptada(s). "
            "El ranking y el benchmark ya solo miran esas, también hacia atrás."
            + (
                " Hay una **carta con el mismo nombre**: en las tiendas locales solo "
                "cuenta la edición del set de tokens, porque la del set principal "
                "puede ser la carta."
                if identidad.homonima else ""
            ),
        )
    for nombre, motivo in fallidos:
        _flash("tokens", "warning", f"⚠️ **{nombre}**: {motivo}")
    if identificados:
        refrescar_caches()


def _aplicar_cambios_impresiones(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return
    filas = filas_visibles.to_dict("records")
    with SessionLocal() as session:
        aceptadas, apagadas = aplicar_cambios_impresiones(session, cambios, filas)
    if aceptadas or apagadas:
        detalle = []
        if aceptadas:
            detalle.append(f"aceptada(s): {', '.join(aceptadas)}")
        if apagadas:
            detalle.append(f"apagada(s): {', '.join(apagadas)}")
        _flash("tokens", "success", f"🎴 Impresiones actualizadas — {'; '.join(detalle)}.")
        refrescar_caches()


def _render_gestor_tokens() -> None:
    """Qué impresión es cada token: el problema de los Plant 0/1, 0/2 y 1/1."""
    st.subheader("🎴 Tokens: cuál es el que buscas")
    st.caption(
        "El nombre de un token no lo identifica: **Plant** son el 0/1 de Zendikar, el 0/2 "
        "de Ixalan y el 1/1 de Karlov Manor, y el ranking se queda con el más barato. "
        "Scryfall los distingue a partir de la carta que los genera, y las tiendas publican "
        "la edición: declarada la impresión, las demás quedan fuera del ranking y del "
        "benchmark (se siguen viendo, con el motivo)."
    )
    _mostrar_flash("tokens")

    tokens = _leer_tokens_wishlist()
    if tokens.empty:
        st.info("No hay tokens activos en la wishlist.")
        return

    st.dataframe(
        tokens, width="stretch", hide_index=True,
        column_config={
            "carta_nombre": st.column_config.TextColumn("Token"),
            "ficha": st.column_config.TextColumn("Qué es", width="medium"),
            "generado_por": st.column_config.TextColumn("Generado por", width="medium"),
            "impresiones": st.column_config.TextColumn(
                "Impresiones", help="Aceptadas de declaradas. '—' = compite por precio, como antes."
            ),
        },
    )

    with SessionLocal() as session:
        faltantes = [(w.carta_nombre, w.generado_por) for w in tokens_sin_identidad(session)]

    col_faltan, col_uno, col_accion = st.columns([2, 2, 1])
    with col_faltan:
        if faltantes:
            if st.button(
                f"🔎 Identificar los {len(faltantes)} que faltan",
                width="stretch", type="primary", key="identificar_faltantes",
            ):
                _identificar_tokens(faltantes)
                st.rerun()
        else:
            st.caption("✅ Todos los tokens activos están identificados.")

    with col_uno:
        elegido = st.selectbox(
            "Volver a identificar", options=list(tokens["carta_nombre"]),
            key="token_a_identificar", label_visibility="collapsed",
            placeholder="Elige un token…", index=None,
        )
    with col_accion:
        if st.button("🔄 Rehacer", width="stretch", disabled=not elegido, key="reidentificar"):
            fila = tokens[tokens["carta_nombre"] == elegido].iloc[0]
            _identificar_tokens([(elegido, fila["generado_por"])])
            st.rerun()

    with SessionLocal() as session:
        impresiones = [
            {
                "id": i.id, "carta_nombre": i.carta_nombre, "set_code": i.set_code,
                "set_nombre": i.set_nombre or "", "padre": i.padre_code or "",
                "numero": i.numero or "", "aceptada": bool(i.aceptada),
            }
            for i in listar_impresiones(session)
        ]
    if not impresiones:
        return

    tabla = pd.DataFrame(impresiones).astype({"aceptada": bool})
    st.caption(
        "Cada fila es una impresión que **sí** es el token. Destilda una para excluirla "
        "(por ejemplo, una reimpresión que no quieres) sin perder el resto."
    )
    clave_editor = "editor_impresiones"
    st.data_editor(
        tabla, key=clave_editor, hide_index=True, width="stretch", num_rows="fixed",
        disabled=["id", "carta_nombre", "set_code", "set_nombre", "padre", "numero"],
        column_config={
            "id": None,
            "carta_nombre": st.column_config.TextColumn("Token"),
            "set_code": st.column_config.TextColumn("Set", help="Como lo escriben el marketplace, catlotus y magic4ever."),
            "set_nombre": st.column_config.TextColumn("Nombre del set", help="Como lo escribe oasisgames."),
            "padre": st.column_config.TextColumn("Set padre", help="Como lo escribe Card Kingdom."),
            "numero": st.column_config.TextColumn("N.º"),
            "aceptada": st.column_config.CheckboxColumn("Aceptada"),
        },
        on_change=_aplicar_cambios_impresiones,
        args=(clave_editor, tabla),
    )


def _aplicar_cambios_exclusiones(clave_editor: str, filas_visibles: pd.DataFrame) -> None:
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    if not cambios:
        return
    filas = filas_visibles.to_dict("records")
    with SessionLocal() as session:
        reactivadas, rechazadas = aplicar_cambios_exclusiones(session, cambios, filas)
    if reactivadas:
        _flash("rechazos", "success", f"↩️ Vuelven a competir: {', '.join(reactivadas)}.")
    if rechazadas:
        _flash("rechazos", "success", f"🚫 Vuelven a quedar fuera: {', '.join(rechazadas)}.")
    if reactivadas or rechazadas:
        refrescar_caches()


def _render_gestor_rechazos() -> None:
    """Las ofertas rechazadas a mano, para poder deshacerlo."""
    st.subheader("🚫 Ofertas rechazadas")
    st.caption(
        "Lo que marcaste como *«no es esta»* en el ranking. Destilda **Activa** para que "
        "vuelva a competir; como toda la configuración, re-evalúa también las corridas "
        "ya cargadas."
    )
    _mostrar_flash("rechazos")

    with SessionLocal() as session:
        filas = [
            {
                "id": e.id, "carta_nombre": e.carta_nombre, "tienda": e.tienda,
                "etiqueta": e.etiqueta or "", "clave": e.clave,
                "motivo": e.motivo or "", "activa": bool(e.activa),
            }
            for e in listar_exclusiones(session)
        ]
    if not filas:
        st.info(
            "Todavía no rechazaste ninguna oferta. Se hace desde **Análisis de Mercado**: "
            "elige la carta y abre *Ofertas de…*."
        )
        return

    tabla = pd.DataFrame(filas).astype({"activa": bool})
    clave_editor = "editor_rechazos"
    st.data_editor(
        tabla, key=clave_editor, hide_index=True, width="stretch", num_rows="fixed",
        disabled=["id", "carta_nombre", "tienda", "etiqueta", "clave", "motivo"],
        column_config={
            "id": None, "clave": None,
            "carta_nombre": st.column_config.TextColumn("Carta"),
            "tienda": st.column_config.TextColumn("Tienda"),
            "etiqueta": st.column_config.TextColumn("Oferta", width="medium",
                                                    help="Cómo se veía cuando la rechazaste."),
            "motivo": st.column_config.TextColumn("Motivo"),
            "activa": st.column_config.CheckboxColumn("Activa", help="Destilda para que vuelva a competir."),
        },
        on_change=_aplicar_cambios_exclusiones,
        args=(clave_editor, tabla),
    )


def render_administracion() -> None:
    """Pestaña de administración: lo que alimenta al pipeline."""
    st.info(
        "Los cambios de esta pestaña se aplican sobre la base al instante, pero los precios "
        "recién se actualizan en la próxima corrida del pipeline (`uv run main.py`).",
        icon="ℹ️",
    )

    _render_gestor_wishlist()
    _render_importar_mazo()
    st.divider()
    _render_gestor_tokens()
    st.divider()
    _render_gestor_rechazos()
    st.divider()
    _render_gestor_tiendas()
    st.divider()
    _render_gestor_entregas()
    st.divider()
    _render_gestor_vendedores(df)
    st.divider()
    _render_gestor_tasa()


# ---------------------------------------------------------------------------
# PESTAÑA DE ACTUALIZACIÓN DE PRECIOS
# ---------------------------------------------------------------------------
# El pipeline corre como subproceso (ver `src/runner.py`), así que esta pestaña
# solo lo dispara y mira. Mientras corre, el avance se refresca con un
# `st.fragment(run_every=...)`, que vuelve a dibujar ese bloque solo y no la
# app entera: un rerun completo cada dos segundos tiraría abajo los filtros y
# la selección de la pestaña de Análisis.

INTERVALO_REFRESCO = "2s"
LINEAS_LOG_VISIBLES = 25

# Para avisar el fin de cada corrida una sola vez y no quedar en bucle de reruns.
CLAVE_CORRIDA_AVISADA = "_corrida_avisada"

# Lo mismo para la renovación del pase, que es el otro subproceso que la
# interfaz lanza y también termina entre dos refrescos del bloque en vivo.
CLAVE_PASE_AVISADO = "_pase_avisado"

# El registro del asistente del pase son cuatro o cinco líneas, no mil como el
# de una corrida: se muestra entero y sin toggle.
LINEAS_LOG_PASE = 8

# Última foto de los contadores, para mostrar cuánto entró desde el refresco
# anterior. Es el "efecto de avance" del marcador.
CLAVE_PROGRESO_PREVIO = "_progreso_previo"


def _formatear_duracion(segundos: float) -> str:
    minutos, resto = divmod(int(segundos), 60)
    return f"{minutos}m {resto:02d}s" if minutos else f"{resto}s"


def _avisar_fin_si_corresponde(estado) -> bool:
    """Deja encolado el resultado de la corrida. True si había algo que avisar.

    Se dispara una sola vez por corrida (se recuerda por su hora de inicio):
    sin esa marca, el aviso se volvería a encolar en cada refresco y la página
    quedaría recargándose sola para siempre.
    """
    if estado.corriendo or not estado.hubo_corrida:
        return False

    marca = estado.inicio.isoformat()
    if st.session_state.get(CLAVE_CORRIDA_AVISADA) == marca:
        return False
    st.session_state[CLAVE_CORRIDA_AVISADA] = marca

    # Los precios nuevos los escribió otro proceso: sin esto, la pestaña de
    # Análisis seguiría mostrando el snapshot viejo hasta que venza el TTL.
    refrescar_caches()

    duracion = _formatear_duracion(estado.duracion_segundos)
    if estado.cancelada:
        _flash("ejecucion", "warning", f"🛑 Actualización cancelada tras {duracion}.")
    elif estado.exitosa:
        _flash("ejecucion", "success", f"✅ Precios actualizados en {duracion}.")
    else:
        _flash(
            "ejecucion",
            "error",
            f"❌ La actualización falló tras {duracion} (código {estado.codigo_salida}). "
            "Revisa el registro de abajo.",
        )
    return True


def _avisar_fin_renovacion_si_corresponde(estado) -> bool:
    """Encola el resultado de la renovación del pase. True si había qué avisar.

    Mismo mecanismo (y misma razón) que `_avisar_fin_si_corresponde`: sin la
    marca por corrida, el aviso se volvería a encolar en cada refresco. Acá no
    hace falta `refrescar_caches()`, porque una renovación no toca la base: lo
    único que cambia es `ck_clearance.txt`, que se lee del disco en cada rerun.
    """
    if estado.corriendo or not estado.hubo_corrida:
        return False

    marca = estado.inicio.isoformat()
    if st.session_state.get(CLAVE_PASE_AVISADO) == marca:
        return False
    st.session_state[CLAVE_PASE_AVISADO] = marca

    if estado.cancelada:
        _flash("pase", "warning", "🛑 Renovación cancelada. El pase anterior queda intacto.")
    elif estado.exitosa:
        _flash(
            "pase",
            "success",
            "🔐 Pase renovado. La próxima corrida bajará el pricelist fresco de Card Kingdom.",
        )
    else:
        # El motivo lo escribió el asistente en su log (sin Chrome, ventana
        # cerrada, desafío sin resolver), y el bloque de abajo lo muestra.
        _flash(
            "pase",
            "error",
            "❌ No se pudo renovar el pase. El anterior queda intacto: mira el detalle de abajo.",
        )
    return True


def _leer_tiendas() -> pd.DataFrame:
    """Tiendas con su estado. Sin caché, como la wishlist: son 11 filas."""
    with SessionLocal() as session:
        return pd.DataFrame(
            [
                {
                    "id": t.id,
                    "nombre": t.nombre,
                    "url_base": t.url_base,
                    "activa": bool(t.activa),
                    "comision_pct": float(t.comision_pct or 0),
                    "descuento_pct": float(t.descuento_pct or 0),
                    "descuento_nota": t.descuento_nota or "",
                }
                for t in listar_tiendas(session)
            ],
            columns=["id", "nombre", "url_base", "activa", "comision_pct", "descuento_pct", "descuento_nota"],
        # Sin el astype, una tabla vacía deja `activa` en dtype object y el
        # filtro booleano devuelve un DataFrame (0, 0): se pierden las columnas
        # y cualquier acceso posterior revienta con KeyError.
        ).astype({"activa": bool})


TARJETAS_POR_FILA = 3

# Prefijo de las llaves de session_state que guardan qué tiendas entran en la
# próxima corrida. Vive en session_state y no en la base a propósito: es una
# decisión de esta corrida, no configuración (eso es `dim_tiendas.activa`).
CLAVE_INCLUIR = "incluir_tienda::"

_ICONO_ESTADO = {
    EN_ESPERA: "🕒",
    BUSCANDO: "🔎",
    TERMINADA: "✅",
}


def _clave_incluir(nombre: str) -> str:
    return f"{CLAVE_INCLUIR}{nombre}"


def _incluida(nombre: str) -> bool:
    """Si la tienda entra en la próxima corrida. Por defecto, sí."""
    return st.session_state.get(_clave_incluir(nombre), True)


def _sembrar_inclusion(nombre: str) -> str:
    """Deja el interruptor inicializado en session_state y devuelve su llave.

    El valor se siembra ANTES de crear el widget en vez de pasarlo por
    `value=`: mezclar las dos vías hace que Streamlit avise que la llave tiene
    default y además se escribe por session_state, y el atajo
    "Todas"/"Ninguna" necesita justamente escribirla.
    """
    clave = _clave_incluir(nombre)
    st.session_state.setdefault(clave, True)
    return clave


def _marcar_todas(nombres: List[str], valor: bool) -> None:
    """Callback de los atajos 'Todas' / 'Ninguna'."""
    for nombre in nombres:
        st.session_state[_clave_incluir(nombre)] = valor


def _tarjeta_en_espera(tienda: pd.Series) -> None:
    """Tarjeta de una tienda antes de arrancar: estado y si entra o no."""
    nombre = tienda["nombre"]
    incluida = _incluida(nombre)

    clave = _sembrar_inclusion(nombre)

    with st.container(border=True):
        st.markdown(f"{'🕒' if incluida else '⏸️'} **{nombre}**")
        # Barra en cero: deja el mismo alto que la tarjeta en marcha, así el
        # tablero no salta de tamaño cuando arranca la corrida.
        st.progress(0.0, text="En espera" if incluida else "Se salta esta corrida")
        st.toggle(
            "Incluir",
            key=clave,
            help="Solo afecta a esta corrida. Para excluirla siempre, desactívala en Administración.",
        )


def _tarjeta_inactiva(tienda: pd.Series) -> None:
    """Tienda apagada en `dim_tiendas`: se muestra, pero no participa."""
    with st.container(border=True):
        st.markdown(f"🚫 **{tienda['nombre']}**")
        st.progress(0.0, text="Desactivada")
        st.caption("Se reactiva en **Administración**.")


def _tarjeta_en_curso(progreso: ProgresoTienda, incluida: bool) -> None:
    """Tarjeta con el avance en vivo de una tienda."""
    if not incluida:
        with st.container(border=True):
            st.markdown(f"⏸️ **{progreso.nombre}**")
            st.progress(0.0, text="Fuera de esta corrida")
            st.caption("—")
        return

    icono = _ICONO_ESTADO.get(progreso.estado, "🔎")
    if progreso.bloqueos and progreso.estado != TERMINADA:
        icono = "⚠️"

    with st.container(border=True):
        st.markdown(f"{icono} **{progreso.nombre}**")

        if progreso.estado == TERMINADA:
            etiqueta = f"{progreso.total} de {progreso.total} · listo"
        elif progreso.total:
            etiqueta = f"{progreso.buscadas} de {progreso.total} cartas"
        else:
            etiqueta = "Conectando…"
        st.progress(progreso.fraccion, text=etiqueta)

        st.caption(
            f"🃏 **{progreso.cartas_con_stock}** con stock · 🏷️ **{progreso.ofertas}** ofertas"
        )
        if progreso.bloqueos:
            # El 429 es la señal de que la tienda nos está frenando: se muestra
            # porque explica por qué esa tarjeta avanza más lento que el resto.
            st.caption(f"⚠️ {progreso.bloqueos} bloqueo(s) 429 — reintentando con backoff")


def _render_tablero_tiendas(
    tiendas: pd.DataFrame,
    corrida: Optional[ProgresoCorrida] = None,
) -> None:
    """Dibuja una tarjeta por tienda, en espera o con su avance en vivo."""
    activas = tiendas[tiendas["activa"]]
    inactivas = tiendas[~tiendas["activa"]]
    en_curso = corrida is not None

    filas = list(activas.itertuples(index=False)) + list(inactivas.itertuples(index=False))

    for inicio in range(0, len(filas), TARJETAS_POR_FILA):
        columnas = st.columns(TARJETAS_POR_FILA)
        for columna, fila in zip(columnas, filas[inicio : inicio + TARJETAS_POR_FILA]):
            datos = pd.Series(fila._asdict())
            with columna:
                if not datos["activa"]:
                    _tarjeta_inactiva(datos)
                elif en_curso:
                    progreso = corrida.tiendas.get(datos["nombre"]) or ProgresoTienda(
                        nombre=datos["nombre"]
                    )
                    _tarjeta_en_curso(progreso, incluida=_incluida(datos["nombre"]))
                else:
                    _tarjeta_en_espera(datos)


def _render_seleccion_tiendas(tiendas: pd.DataFrame) -> Optional[List[str]]:
    """Tablero en espera + atajos. Devuelve None si van todas las activas.

    Reemplaza al `multiselect`: el mismo tablero que después muestra el avance
    sirve para elegir, así la pantalla no cambia de forma al arrancar.
    """
    if tiendas.empty:
        st.error(
            "No hay tiendas registradas en `dim_tiendas`: no hay nada que consultar. "
            "Siémbralas con `uv run scripts/sembrar_catalogo.py`."
        )
        return []

    activas = tiendas[tiendas["activa"]]
    if activas.empty:
        st.error(
            "Todas las tiendas están desactivadas: el pipeline abortaría. "
            "Reactiva alguna en la pestaña **Administración**."
        )
        return []

    nombres_activos = list(activas["nombre"])
    incluidas = [n for n in nombres_activos if _incluida(n)]

    encabezado, atajo_todas, atajo_ninguna = st.columns([3, 1, 1])
    with encabezado:
        st.markdown(f"**Tiendas de esta corrida** — {len(incluidas)} de {len(nombres_activos)}")
    atajo_todas.button(
        "Todas",
        width="stretch",
        on_click=_marcar_todas,
        args=(nombres_activos, True),
    )
    atajo_ninguna.button(
        "Ninguna",
        width="stretch",
        on_click=_marcar_todas,
        args=(nombres_activos, False),
    )

    _render_tablero_tiendas(tiendas)

    if not incluidas:
        st.warning("No hay ninguna tienda seleccionada: la corrida no tendría nada que consultar.")
        return []

    if len(incluidas) == len(nombres_activos):
        # Sin recorte: se deja que el pipeline lea las activas de la base, que
        # es lo mismo que hace `uv run main.py` a secas.
        return None

    return [
        normalizar_url(url)
        for url in activas[activas["nombre"].isin(incluidas)]["url_base"]
    ]


def _render_resumen_corrida(estado, corrida: ProgresoCorrida, total_tiendas: int) -> None:
    """Marcador global de la corrida, con el delta desde el refresco anterior.

    El delta es el "efecto de avance": cada dos segundos muestra cuántas cartas
    y ofertas nuevas entraron, que es lo que hace visible que algo se mueve
    cuando una tienda tarda en cambiar de número.
    """
    previo = st.session_state.get(CLAVE_PROGRESO_PREVIO) or {}
    actual = {"cartas": corrida.cartas_con_stock, "ofertas": corrida.ofertas}
    st.session_state[CLAVE_PROGRESO_PREVIO] = actual

    def _delta(clave: str) -> Optional[str]:
        diferencia = actual[clave] - previo.get(clave, actual[clave])
        return f"+{diferencia}" if diferencia > 0 else None

    col_tiempo, col_tiendas, col_cartas, col_ofertas = st.columns(4)
    col_tiempo.metric("⏱️ Transcurrido", _formatear_duracion(estado.duracion_segundos))
    col_tiendas.metric("🏪 Tiendas listas", f"{corrida.terminadas}/{total_tiendas}")
    col_cartas.metric("🃏 Cartas con stock", corrida.cartas_con_stock, delta=_delta("cartas"))
    col_ofertas.metric("🏷️ Ofertas", corrida.ofertas, delta=_delta("ofertas"))


def _render_chequeos_previos() -> None:
    """Lo que el pipeline necesita antes de salir a la red.

    Se muestra antes del botón porque las tres condiciones se pueden arreglar
    desde la pestaña de Administración, y descubrirlas después de diez minutos
    de corrida es la peor forma de enterarse.
    """
    col_cartas, col_tasa, col_ck = st.columns(3)

    try:
        with SessionLocal() as session:
            activas = len(listar_wishlist(session, solo_activas=True))
    except Exception as e:
        logger.error(f"No se pudo contar la wishlist: {e}", exc_info=True)
        activas = None

    with col_cartas:
        if activas:
            st.metric("Cartas a buscar", activas)
        else:
            st.metric("Cartas a buscar", "—")
            st.error("Sin cartas activas: el pipeline abortaría. Cárgalas en **Administración**.")

    with col_tasa:
        if TASA_REFERENCIA is None:
            st.metric("Tasa CLP/USD", "—")
            st.error("Sin tasa vigente: el pipeline abortaría. Regístrala en **Administración**.")
        else:
            st.metric("Tasa CLP/USD", f"${TASA_REFERENCIA:,.0f}".replace(",", "."))

    with col_ck:
        horas = antiguedad_cache_ck()
        fecha_pricelist = fecha_pricelist_cache()
        # El pricelist se baja solo, pero necesita el pase de Cloudflare: sin él
        # el extractor ni lo intenta y se queda con el caché anterior. Y un pase
        # que existe no es un pase que sirva: está medido que no llegan a las
        # 14 h, así que uno viejo va a dar 403 y la corrida seguirá con el caché.
        pase = leer_pase()
        edad_pase = pase.horas_desde_emision() if pase else None
        pase_util = pase is not None and (edad_pase is None or edad_pase <= HORAS_VIDA_PASE)
        renovar = "Renuévalo con el botón de abajo antes de correr."
        if pase is None:
            aviso_pase = f" No hay pase en `{ARCHIVO_CLEARANCE.name}`, así que no puede refrescarlo solo."
        elif not pase_util:
            aviso_pase = (
                f" El pase de `{ARCHIVO_CLEARANCE.name}` tiene {edad_pase:.0f} h y no duran más "
                f"de {HORAS_VIDA_PASE}: va a dar 403 y se seguirá con este caché. {renovar}"
            )
        else:
            aviso_pase = ""

        # La fecha del pricelist es la que dice de cuándo son los precios de
        # referencia; la antigüedad del archivo solo dice cuándo se bajó.
        etiqueta = f"pricelist del {fecha_pricelist:%d-%m-%Y}" if fecha_pricelist else None

        if horas is None:
            st.metric("Caché Card Kingdom", "ausente")
            st.warning(
                f"Falta `{CACHE_CARD_KINGDOM.name}`. Sin él no hay benchmark y todas las "
                f"cartas quedan en ⚪ Sin Ref.{aviso_pase}"
            )
        elif horas > HORAS_FRESCURA_CK:
            st.metric("Caché Card Kingdom", f"{horas:.0f} h", help=etiqueta)
            if etiqueta:
                st.caption(f"📅 {etiqueta[0].upper()}{etiqueta[1:]}.")
            if pase_util:
                st.info(
                    f"Supera las {HORAS_FRESCURA_CK} h: el extractor lo bajará solo "
                    "al arrancar la corrida."
                )
            else:
                st.warning(f"Supera las {HORAS_FRESCURA_CK} h.{aviso_pase}")
        else:
            st.metric("Caché Card Kingdom", f"{horas:.1f} h", help=etiqueta)
            if etiqueta:
                st.caption(f"📅 {etiqueta[0].upper()}{etiqueta[1:]}.")

    # Fuera de la columna: el bloque del pase necesita el ancho completo, y es
    # la acción que arregla el único de los tres chequeos que no se resuelve en
    # Administración.
    _render_pase_ck(
        pase,
        pase_util,
        cache_desactualizada=horas is None or horas > HORAS_FRESCURA_CK,
    )


def _tienda_benchmark(tiendas: pd.DataFrame) -> Optional[pd.Series]:
    """La fila de Card Kingdom en `dim_tiendas`, o None si no está.

    Se reconoce por el dominio, como el resto de la app (deuda conocida: con un
    segundo benchmark haría falta un flag en `dim_tiendas`).
    """
    if tiendas.empty:
        return None
    candidatas = tiendas[tiendas["url_base"].str.contains("cardkingdom", case=False, na=False)]
    return None if candidatas.empty else candidatas.iloc[0]


def _boton_solo_benchmark() -> None:
    """Corrida acotada a Card Kingdom: baja el pricelist y recarga el benchmark.

    Es el paso que sigue a renovar el pase y por eso está acá y no escondido en
    el selector de tiendas: con el pase recién minteado, una corrida de una sola
    tienda actualiza el benchmark en un minuto en vez de recorrer las once.
    """
    tiendas = _leer_tiendas()
    ck = _tienda_benchmark(tiendas)
    if ck is None or not bool(ck["activa"]):
        return

    ejecutor = obtener_ejecutor()
    if ejecutor.esta_corriendo():
        return

    if not st.button(
        "⬇️ Bajar el pricelist y actualizar solo Card Kingdom",
        key="corrida_solo_benchmark",
        width="stretch",
        help="Corre el pipeline acotado a esta tienda, como `uv run main.py --tienda`.",
    ):
        return

    # El tablero de avance dibuja lo que digan los interruptores, así que hay
    # que dejarlos en sintonía o mostraría a las once tiendas esperando su turno
    # en una corrida que consulta una. Se pueden escribir acá porque los widgets
    # todavía no existen en este rerun: `_render_seleccion_tiendas` va después.
    for nombre in tiendas["nombre"]:
        st.session_state[_clave_incluir(nombre)] = nombre == ck["nombre"]

    try:
        ejecutor.iniciar(tiendas=[normalizar_url(ck["url_base"])])
        st.session_state.pop(CLAVE_CORRIDA_AVISADA, None)
        st.session_state.pop(CLAVE_PROGRESO_PREVIO, None)
        st.rerun()
    except PipelineEnCurso as e:
        st.warning(str(e))
    except Exception as e:
        logger.error(f"No se pudo lanzar la corrida del benchmark: {e}", exc_info=True)
        st.error(f"No se pudo lanzar la corrida: {e}")


@st.fragment(run_every=INTERVALO_REFRESCO)
def _render_renovacion_en_vivo() -> None:
    """Avance del asistente del pase mientras la ventana de Chrome está abierta.

    Se refresca solo, como el bloque de la corrida, porque el asistente no
    devuelve nada hasta que Cloudflare emite la cookie: sin esto la pantalla se
    quedaría congelada hasta que el usuario tocara algo.
    """
    ejecutor = obtener_ejecutor_pase()
    estado = ejecutor.estado()

    if not estado.corriendo:
        _avisar_fin_renovacion_si_corresponde(estado)
        st.rerun()
        return

    with st.container(border=True):
        st.markdown("**🔐 Renovando el pase de Card Kingdom…**")
        st.info(
            "Se abrió una ventana de Google Chrome en el equipo que corre el tablero. "
            "Déjala abierta: si Cloudflare muestra un desafío, resuélvelo ahí. El asistente "
            "comprueba que el pase sirva y recién entonces escribe el archivo.",
            icon="🌐",
        )
        st.caption(f"⏱️ {_formatear_duracion(estado.duracion_segundos)} esperando el pase.")

        if (lineas := ejecutor.leer_log(ultimas_lineas=LINEAS_LOG_PASE)):
            st.code("\n".join(lineas), language="log", wrap_lines=True)

        # Cerrar la ventana es la salida limpia —el asistente lo detecta y se
        # rinde sin tocar el archivo—; el botón es el plan B, y al matar el
        # proceso a la mala puede dejar el Chrome abierto.
        if st.button("🛑 Cancelar la renovación", key="cancelar_renovacion", width="stretch"):
            ejecutor.cancelar()
            st.rerun()


def _render_pase_ck(pase, pase_util: bool, cache_desactualizada: bool) -> None:
    """Estado del pase de Cloudflare y el botón que lo renueva.

    Es la única acción de la app que abre un navegador, y sigue siendo
    semiasistida (CLAUDE.md, Reglas #1): no hay forma de saltarse el Managed
    Challenge. Lo que cambia con el botón es solo quién escribe el comando, no
    el flujo — y el botón es justamente la garantía de que hay alguien mirando
    la pantalla, que era el motivo de no encadenarlo a la corrida.
    """
    ejecutor = obtener_ejecutor_pase()

    if ejecutor.esta_corriendo():
        # El bloque en vivo dibuja su propio recuadro: el contenedor tiene que
        # vivir DENTRO del fragmento para que se redibuje con él.
        _render_renovacion_en_vivo()
        return

    _avisar_fin_renovacion_si_corresponde(ejecutor.estado())

    with st.container(border=True):
        st.markdown("**🔐 Pase de Cloudflare de Card Kingdom**")
        _mostrar_flash("pase")

        edad = pase.horas_desde_emision() if pase else None
        if pase is None:
            st.caption(f"No hay pase en `{ARCHIVO_CLEARANCE.name}`: el pricelist no se puede bajar.")
        elif edad is None:
            st.caption("Hay pase, pero sin fecha de emisión: se sabrá si sirve al usarlo.")
        elif pase_util:
            st.caption(f"Pase emitido hace {edad:.0f} h (no duran más de {HORAS_VIDA_PASE}).")
        else:
            st.caption(f"Pase emitido hace {edad:.0f} h: vencido, va a dar 403.")

        # Llave explícita: sin ella, Streamlit deriva la identidad del widget de
        # sus parámetros, y `type` cambia con el estado del pase. Un pase que
        # vence (o que se renueva) entre el dibujo y el clic cambiaba el botón
        # de identidad y el clic se perdía sin decir nada.
        if st.button(
            "🔐 Renovar el pase ahora",
            key="renovar_pase",
            type="primary" if not pase_util else "secondary",
            width="stretch",
        ):
            try:
                ejecutor.iniciar()
                # Se olvida el aviso de la renovación anterior, para que el fin
                # de ESTA se anuncie aunque la previa ya se hubiera avisado.
                st.session_state.pop(CLAVE_PASE_AVISADO, None)
                st.rerun()
            except PipelineEnCurso as e:
                st.warning(str(e))
            except Exception as e:
                logger.error(f"No se pudo lanzar la renovación del pase: {e}", exc_info=True)
                st.error(f"No se pudo lanzar la renovación: {e}")

        st.caption(
            "Abre Google Chrome en este equipo y espera a que Cloudflare emita el pase "
            "(hasta 3 min; casi siempre son segundos). Si aparece un desafío, resuélvelo en "
            "esa ventana. Es lo mismo que `uv run scripts/renovar_pase.py`."
        )

        # Con el pase vencido la corrida no bajaría nada, así que el atajo solo
        # aparece cuando de verdad va a traer un pricelist nuevo.
        if pase_util and cache_desactualizada:
            _boton_solo_benchmark()

        _render_registro_renovacion(ejecutor)


def _render_registro_renovacion(ejecutor) -> None:
    """Salida de la última renovación, solo si terminó mal.

    Cuando sale bien no hay nada que leer —el archivo ya está escrito—, pero
    cuando falla el motivo está justamente ahí: sin Chrome instalado, ventana
    cerrada antes de tiempo o un desafío que nunca se resolvió.
    """
    estado = ejecutor.estado()
    if not estado.hubo_corrida or estado.exitosa:
        return
    if (lineas := ejecutor.leer_log(ultimas_lineas=LINEAS_LOG_PASE)):
        st.code("\n".join(lineas), language="log", wrap_lines=True)


@st.cache_data(ttl=300)
def load_estado_tarea():
    """Consulta el Programador de tareas (un PowerShell, ~1 s): se cachea porque
    el estado cambia una vez al día y la pestaña se redibuja a cada clic."""
    return estado_tarea()


def _render_corrida_programada() -> None:
    """Si el tracker corre solo cada día, y cómo le fue la última vez."""
    tarea = load_estado_tarea()
    if not tarea.existe:
        st.info(
            "⏰ **Sin corrida programada.** Para que los precios se actualicen solos cada día: "
            "`uv run scripts/programar_corrida.py --hora 08:00`. El pase de Card Kingdom se "
            "renueva aparte, con el botón de arriba, porque abre un navegador."
        )
        return

    proxima = f", próxima el {tarea.proxima:%d-%m %H:%M}" if tarea.proxima else ""
    if tarea.estado == "Disabled":
        st.warning(f"⏰ La tarea *{NOMBRE_TAREA}* está **deshabilitada** en el Programador de tareas.")
    elif tarea.ultima_fallo:
        st.error(
            f"⏰ Corrida programada a las {tarea.hora}{proxima}. **La última, el "
            f"{tarea.ultima:%d-%m %H:%M}, falló** (código {tarea.ultimo_resultado}): revisa "
            f"`{LOG_CORRIDA_PROGRAMADA.name}`."
        )
    elif tarea.ultima:
        st.caption(
            f"⏰ Corrida programada todos los días a las {tarea.hora}{proxima}. "
            f"La última corrió el {tarea.ultima:%d-%m %H:%M} y terminó bien."
        )
    else:
        st.caption(f"⏰ Corrida programada todos los días a las {tarea.hora}{proxima}. Todavía no corrió.")


def _render_registro(lineas: List[str], *, clave: str, abierto_por_defecto: bool) -> None:
    """Salida de la corrida, con el final a la vista.

    Se abre con un toggle y no con un `st.expander` a propósito. El bloque en
    vivo es un `st.fragment(run_every=...)`: se vuelve a dibujar cada
    INTERVALO_REFRESCO, y en cada pasada el expander re-aplica su `expanded`,
    así que el registro se cerraba solo cada dos segundos, justo mientras el
    usuario lo estaba leyendo (que es cuando llegan líneas nuevas). Un toggle
    es un widget: su estado vive en `st.session_state` bajo `clave` y sobrevive
    a los reruns del fragmento.
    """
    if not lineas:
        st.caption("Todavía no hay salida que mostrar.")
        return

    # `value` solo manda la primera vez: si la clave ya está en session_state,
    # Streamlit respeta lo que eligió el usuario y el registro queda abierto.
    abierto = st.toggle(
        f"📜 Registro de la corrida ({len(lineas)} líneas)",
        value=abierto_por_defecto,
        key=clave,
        help="Queda abierto mientras siguen llegando líneas.",
    )
    if not abierto:
        return

    st.code("\n".join(lineas[-LINEAS_LOG_VISIBLES:]), language="log", wrap_lines=True)
    st.download_button(
        "⬇️ Descargar registro completo",
        data="\n".join(lineas).encode("utf-8"),
        file_name=LOG_ULTIMA_EJECUCION.name,
        mime="text/plain",
        key=f"{clave}_descarga",
    )


@st.fragment(run_every=INTERVALO_REFRESCO)
def _render_corrida_en_vivo() -> None:
    """Bloque que se auto-refresca mientras el pipeline corre."""
    ejecutor = obtener_ejecutor()
    estado = ejecutor.estado()

    if not estado.corriendo:
        # Terminó entre dos refrescos: se sale del modo "en vivo" con un rerun
        # de toda la app, para que el resto de las pestañas vea los datos nuevos.
        _avisar_fin_si_corresponde(estado)
        st.rerun()
        return

    lineas = ejecutor.leer_log()
    tiendas = _leer_tiendas()
    corrida = marcar_pendientes(
        analizar_log(lineas),
        [n for n in tiendas[tiendas["activa"]]["nombre"] if _incluida(n)],
    )

    _render_resumen_corrida(estado, corrida, total_tiendas=len(corrida.tiendas))

    avance = resumir_avance(lineas)
    st.caption(f"🔎 {avance}" if avance else "🔎 Levantando los extractores…")

    _render_tablero_tiendas(tiendas, corrida)

    if st.button("🛑 Cancelar la actualización", width="stretch"):
        ejecutor.cancelar()
        st.rerun()

    _render_registro(lineas, clave="registro_en_vivo", abierto_por_defecto=False)


def render_actualizacion_precios() -> None:
    """Pestaña para disparar el pipeline sin pasar por la consola."""
    st.subheader("🔄 Actualización de precios")
    st.caption(
        "Corre el mismo pipeline que `uv run main.py`: recorre las tiendas, carga los precios "
        "en `fact_precios` y genera el reporte del día."
    )

    ejecutor = obtener_ejecutor()
    estado = ejecutor.estado()

    if estado.corriendo:
        _render_corrida_en_vivo()
        return

    # Si la corrida terminó mientras el usuario miraba otra pestaña (o antes de
    # recargar la página), el resultado se encola igual acá.
    _avisar_fin_si_corresponde(estado)
    _mostrar_flash("ejecucion")

    _render_chequeos_previos()
    _render_corrida_programada()

    tiendas = _leer_tiendas()
    seleccion = _render_seleccion_tiendas(tiendas)

    st.info(
        "Tarda varios minutos: las tiendas se consultan en paralelo, pero dentro de cada una "
        "las cartas van de a una con pausas de cortesía. Puedes seguir usando el dashboard "
        "mientras corre, e incluso cerrar la pestaña: la corrida sigue en el servidor.",
        icon="⏱️",
    )

    # Una corrida lanzada en medio de la renovación leería el pase viejo: el
    # extractor de Card Kingdom lo lee al arrancar, mucho antes de que la
    # ventana de Chrome haya terminado de mintear el nuevo.
    renovando = obtener_ejecutor_pase().esta_corriendo()
    if renovando:
        st.caption("⏸️ Esperando a que termine la renovación del pase.")

    puede_lanzar = seleccion != [] and not renovando
    if st.button(
        "🚀 Actualizar precios ahora",
        type="primary",
        width="stretch",
        disabled=not puede_lanzar,
    ):
        try:
            ejecutor.iniciar(tiendas=seleccion)
            # Se borra la marca del aviso anterior para que el fin de ESTA
            # corrida se anuncie aunque la previa ya se hubiera avisado.
            st.session_state.pop(CLAVE_CORRIDA_AVISADA, None)
            st.session_state.pop(CLAVE_PROGRESO_PREVIO, None)
            st.rerun()
        except PipelineEnCurso as e:
            st.warning(str(e))
        except Exception as e:
            logger.error(f"No se pudo lanzar la actualización: {e}", exc_info=True)
            st.error(f"No se pudo lanzar la actualización: {e}")

    if estado.hubo_corrida:
        inicio_local = estado.inicio.astimezone()
        st.caption(
            f"Última corrida desde la interfaz: {inicio_local.strftime('%Y-%m-%d %H:%M')} "
            f"(hora local) · duró {_formatear_duracion(estado.duracion_segundos)}"
        )
        _render_registro(
            ejecutor.leer_log(),
            clave="registro_terminada",
            abierto_por_defecto=estado.fallida,
        )


# ---------------------------------------------------------------------------
# PESTAÑA DE BÚSQUEDA PUNTUAL
# ---------------------------------------------------------------------------
# Una carta en todas las tiendas, sin pasar por la wishlist (`src/busqueda.py`).
# La extracción es la parte cara (red, ~10-60 s) y se guarda en la sesión; la
# medición es local y se rehace en cada rerun, así un veredicto o un slider se
# reflejan al instante sin volver a salir a las tiendas.

CLAVE_BUSQUEDA = "busqueda_puntual"
# Sube con cada búsqueda y con cada veredicto guardado: es parte de la llave del
# editor. `edited_rows` es acumulativo y va por POSICIÓN, y un veredicto reordena
# la tabla (la oferta confirmada sube a competir): sin llave nueva, la próxima
# edición se aplicaría a la fila que quedó en esa posición.
CLAVE_VERSION_BUSQUEDA = "busqueda_puntual_version"

VEREDICTO_AUTOMATICO = "automático"
VEREDICTO_SI = "✅ es esta"
VEREDICTO_NO = "🚫 no es esta"
_VEREDICTO_A_VALOR = {VEREDICTO_AUTOMATICO: None, VEREDICTO_SI: True, VEREDICTO_NO: False}

SITUACION_LEGIBLE = {
    busqueda_puntual.MOTIVO_SIN_NUMERO: "❔ sin confirmar: abre el enlace",
    busqueda_puntual.MOTIVO_NO_ES_SEGUN_TU: "🚫 otra impresión (según tú)",
    MOTIVO_IMPRESION: "🚫 otra impresión",
    MOTIVO_SIN_EDICION: "❔ impresión sin declarar",
    MOTIVO_RECHAZADA: "🚫 rechazada por ti",
}


def _situacion(fila: pd.Series) -> str:
    if fila["Elegible"]:
        return "✅ es esta (según tú)" if fila.get("Veredicto") is True else "✅ compite"
    return SITUACION_LEGIBLE.get(fila["Motivo_Descarte"], fila["Motivo_Descarte"])


def _ejecutar_busqueda(nombre: str, urls: List[str], tasa_referencia: float) -> None:
    """Resuelve el nombre en Scryfall y sale a las tiendas."""
    try:
        carta = busqueda_puntual.resolver_carta(nombre)
    except busqueda_puntual.CartaNoEncontrada as e:
        _flash("busqueda", "error", str(e))
        return
    except requests.RequestException as e:
        _flash("busqueda", "error", f"No se pudo consultar Scryfall: {e}")
        return

    # En otro hilo: `extraer` corre su propio `asyncio.run`, y el hilo del script
    # de Streamlit no garantiza estar libre de un bucle de eventos.
    with st.spinner(f"Buscando {' / '.join(carta.consultas)} en {len(urls)} tienda(s)…"):
        with ThreadPoolExecutor(max_workers=1) as hilo:
            extraccion = hilo.submit(busqueda_puntual.extraer, carta, urls, tasa_referencia).result()

    st.session_state[CLAVE_BUSQUEDA] = {"carta": carta, "extraccion": extraccion, "tiendas": len(urls)}
    st.session_state[CLAVE_VERSION_BUSQUEDA] = st.session_state.get(CLAVE_VERSION_BUSQUEDA, 0) + 1


def _guardar_veredictos(clave_editor: str, filas_visibles: pd.DataFrame, carta) -> None:
    """Persiste lo elegido en la columna «¿Es esta impresión?»."""
    cambios = st.session_state.get(clave_editor, {}).get("edited_rows", {})
    valores = {
        posicion: _VEREDICTO_A_VALOR[cambio["Veredicto_Texto"]]
        for posicion, cambio in cambios.items()
        if cambio.get("Veredicto_Texto") in _VEREDICTO_A_VALOR
    }
    if valores:
        with SessionLocal() as session:
            anotadas = aplicar_cambios_veredictos(
                session, carta.nombre, carta.impresion.set_code, carta.impresion.numero,
                valores, filas_visibles.to_dict("records"),
            )
        _flash(
            "busqueda", "success",
            f"Anotado ({', '.join(anotadas)}). Vale para las próximas búsquedas de esta impresión.",
        )
    st.session_state[CLAVE_VERSION_BUSQUEDA] = st.session_state.get(CLAVE_VERSION_BUSQUEDA, 0) + 1


def _imagen_impresion(carta) -> str:
    if carta.impresion:
        i = carta.impresion
        return (f"https://api.scryfall.com/cards/{urllib.parse.quote(i.set_code)}/"
                f"{urllib.parse.quote(i.numero)}?format=image&version=normal")
    return get_scryfall_image_url(carta.nombre)


def _render_resultado_busqueda(guardada: dict, tasa_referencia: float) -> None:
    carta = guardada["carta"]
    canasta, tolerancia = _parametros_ranking()
    resultado = busqueda_puntual.medir(
        carta, guardada["extraccion"], tasa_referencia, engine, canasta=canasta, tolerancia=tolerancia
    )

    col_imagen, col_datos = st.columns([1, 3])
    with col_imagen:
        st.image(_imagen_impresion(carta), width="stretch")
    with col_datos:
        if carta.impresion:
            i = carta.impresion
            st.markdown(f"### {i.nombre_alterno}\n**{carta.nombre}** · {i.set_nombre} "
                        f"({i.set_code.upper()}) #{i.numero}")
            st.caption("Pediste esta impresión: las demás se muestran, pero no compiten.")
        else:
            st.markdown(f"### {carta.nombre}")
            st.caption("Cualquier impresión: compiten todas, como en el ranking.")
        st.caption(
            f"Se buscó como: {' · '.join(carta.consultas)} — en {guardada['tiendas']} tienda(s). "
            f"Canasta {canasta}, tolerancia {tolerancia:.0%} (los sliders de la barra lateral)."
        )

        for error in resultado.errores:
            st.warning(f"Un motor falló y la búsqueda siguió sin él: {error}")
        if resultado.benchmark_fecha is None:
            st.warning("Sin pricelist de Card Kingdom: no hay Dólar Efectivo.")
        elif (date.today() - resultado.benchmark_fecha).days > DIAS_BENCHMARK_VIEJO:
            st.warning(f"El pricelist de Card Kingdom es del {resultado.benchmark_fecha:%d-%m-%Y}: "
                       "renueva el pase en **Actualizar precios**.")

        mejor = resultado.mejor
        if mejor is None:
            st.info("Ninguna oferta de esta impresión en stock (EN/ES, NM/LP)."
                    if carta.impresion else "Ninguna tienda la tiene en stock (EN/ES, NM/LP).")
        else:
            m1, m2, m3 = st.columns(3)
            m1.metric("Mejor compra", _clp(mejor["Precio_Total_CLP"]), help="Precio + comisión + entrega prorrateada.")
            m2.metric("Dónde", mejor["Tienda"], f"{mejor['Idioma']}/{mejor['Estado']} {mejor['Acabado']}",
                      delta_color="off")
            de = mejor["Dolar_Efectivo"]
            m3.metric("Dólar Efectivo", "—" if pd.isna(de) else f"{de:,.0f}".replace(",", "."),
                      mejor["Evaluación"], delta_color="off")

    _mostrar_flash("busqueda")
    df = resultado.ofertas
    if df.empty:
        return

    es_ck = df["Tienda"].str.contains("cardkingdom", case=False)
    locales = df[~es_ck].copy()
    locales["Situacion"] = locales.apply(_situacion, axis=1)
    locales["_orden"] = locales["Motivo_Descarte"].map(
        lambda m: 0 if not m else (1 if m == busqueda_puntual.MOTIVO_SIN_NUMERO else 2)
    )
    locales = locales.sort_values(["_orden", "Precio_Total_CLP", "Precio_CLP"])

    otras = int((locales["_orden"] == 2).sum())
    if otras and not st.toggle(f"Mostrar las {otras} oferta(s) de otras impresiones", key="busqueda_ver_otras"):
        locales = locales[locales["_orden"] < 2]

    locales["Veredicto_Texto"] = locales["Veredicto"].map(
        lambda v: VEREDICTO_SI if v is True else (VEREDICTO_NO if v is False else VEREDICTO_AUTOMATICO)
    )
    columnas = ["Tienda", "Edicion", "Idioma", "Estado", "Acabado", "Precio_CLP", "Precio_Total_CLP",
                "Dolar_Efectivo", "Evaluación", "Stock", "Situacion", "Veredicto_Texto", "URL_Oferta",
                "Clave", "Titulo"]
    visibles = locales[columnas].reset_index(drop=True)
    editable = carta.impresion is not None

    clave_editor = f"editor_busqueda_{st.session_state.get(CLAVE_VERSION_BUSQUEDA, 0)}"
    st.data_editor(
        visibles,
        key=clave_editor, hide_index=True, width="stretch", num_rows="fixed",
        disabled=[c for c in visibles.columns if not (editable and c == "Veredicto_Texto")],
        column_config={
            "Edicion": "Edición",
            "Precio_CLP": st.column_config.NumberColumn("Precio", format="$%d"),
            "Precio_Total_CLP": st.column_config.NumberColumn(
                "Total", format="$%d", help="Precio + comisión + entrega prorrateada."),
            "Dolar_Efectivo": st.column_config.NumberColumn("Dólar Efectivo", format="%d"),
            "Situacion": st.column_config.TextColumn(
                "Situación", help="Solo las ✅ compiten por la mejor compra y entran al Dólar Efectivo."),
            "Veredicto_Texto": st.column_config.SelectboxColumn(
                "¿Es esta impresión?", options=list(_VEREDICTO_A_VALOR),
                help="Abre el enlace y dilo: manda sobre la clasificación automática y se "
                     "recuerda para las próximas búsquedas.",
            ) if editable else None,
            "URL_Oferta": st.column_config.LinkColumn("Ver", display_text="Abrir"),
            "Clave": None,
            "Titulo": st.column_config.TextColumn("Título en la tienda"),
        },
        on_change=_guardar_veredictos if editable else None,
        args=(clave_editor, visibles, carta) if editable else None,
    )

    ck = df[es_ck & df["Elegible"].astype(bool)].sort_values("Precio_CLP").drop_duplicates(["Acabado", "Estado"])
    with st.expander(f"Referencia Card Kingdom ({len(ck)})"):
        if ck.empty:
            st.caption("Card Kingdom no tiene precio para esta impresión.")
        else:
            ck = ck.assign(USD=ck["Precio_CLP"] / tasa_referencia).sort_values(["Acabado", "Estado"])
            st.dataframe(
                ck[["Acabado", "Estado", "USD", "Precio_CLP", "Stock", "URL_Oferta"]],
                hide_index=True, width="stretch",
                column_config={
                    "USD": st.column_config.NumberColumn("USD", format="$%.2f"),
                    "Precio_CLP": st.column_config.NumberColumn("CLP", format="$%d"),
                    "URL_Oferta": st.column_config.LinkColumn("Ver", display_text="Abrir"),
                },
            )
            st.caption("La más barata por acabado y estado: es contra la que se mide el Dólar Efectivo.")

    if resultado.descartadas_idioma_estado:
        st.caption(f"{resultado.descartadas_idioma_estado} oferta(s) descartadas por idioma o estado "
                   "(solo EN/ES, NM/LP, como en la carga).")


def render_busqueda_carta(tasa_referencia: float) -> None:
    st.subheader("🔎 Buscar una carta")
    st.caption(
        "Su precio hoy en todas las tiendas, sin agregarla a la wishlist ni escribir nada en la base. "
        "Acepta el nombre de Oracle (cualquier impresión) o el alternativo de una impresión "
        "(\"Dwight Schrute, Hay King\" es la Secret Lair #2165 de Heliod, Sun-Crowned)."
    )
    with SessionLocal() as session:
        activas = {t.nombre: normalizar_url(t.url_base) for t in listar_tiendas(session, solo_activas=True)}

    with st.form("form_busqueda"):
        nombre = st.text_input(
            "Carta", placeholder="Heliod, Sun-Crowned · Dwight Schrute, Hay King", key="busqueda_nombre"
        )
        elegidas = st.multiselect(
            "Tiendas", options=list(activas), default=list(activas), key="busqueda_tiendas"
        )
        buscar = st.form_submit_button("Buscar", type="primary", key="busqueda_buscar")

    if buscar:
        if not nombre.strip():
            _flash("busqueda", "warning", "Escribe el nombre de una carta.")
        elif not elegidas:
            _flash("busqueda", "warning", "Elige al menos una tienda.")
        else:
            _ejecutar_busqueda(nombre.strip(), [activas[t] for t in elegidas], tasa_referencia)

    guardada = st.session_state.get(CLAVE_BUSQUEDA)
    if guardada is None:
        _mostrar_flash("busqueda")
        return
    _render_resultado_busqueda(guardada, tasa_referencia)


# ---------------------------------------------------------------------------
# LAYOUT PRINCIPAL
# ---------------------------------------------------------------------------
_mostrar_flash("global")

tab_analisis, tab_busqueda, tab_evolucion, tab_actualizar, tab_admin = st.tabs(
    ["📈 Análisis de Mercado", "🔎 Buscar carta", "📉 Evolución", "🔄 Actualizar precios",
     "⚙️ Administración"]
)

with tab_analisis:
    if TASA_REFERENCIA is None:
        st.error(
            "No hay ninguna tasa CLP/USD registrada en `dim_tasa_cambio`, así que no se puede "
            "calcular el Dólar Efectivo. Regístrala en la pestaña **Administración** "
            "(o corre `uv run scripts/sembrar_catalogo.py`)."
        )
    elif df.empty:
        st.warning("La base de datos está vacía o no existe. Ejecuta el pipeline (`uv run main.py`) primero.")
    else:
        render_analisis_mercado(df, TASA_REFERENCIA)

with tab_busqueda:
    if TASA_REFERENCIA is None:
        st.info("La búsqueda necesita una tasa CLP/USD: regístrala en **Administración**.")
    else:
        render_busqueda_carta(TASA_REFERENCIA)

with tab_evolucion:
    if TASA_REFERENCIA is None or df.empty:
        st.info("La evolución necesita al menos una corrida cargada y una tasa de referencia.")
    else:
        render_evolucion(TASA_REFERENCIA)

with tab_actualizar:
    render_actualizacion_precios()

with tab_admin:
    render_administracion()
