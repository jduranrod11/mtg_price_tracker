"""
Módulo de Base de Datos.
Centraliza los modelos, la gestión de sesiones y las consultas de configuración
(wishlist y tasa de cambio), que dejaron de ser constantes en el código.
"""
from .models import (
    Base,
    Busqueda,
    Carta,
    CartaListaVenta,
    CorridaTienda,
    Ejecucion,
    GrupoWhatsapp,
    HistorialPrecio,
    ListaVenta,
    OfertaExcluida,
    OfertaImpresion,
    TasaCambio,
    TokenImpresion,
    Tienda,
    TiendaEntrega,
    VendedorEntrega,
    Wishlist,
)
from .session import engine, SessionLocal, get_session
from .busquedas import guardar_busqueda, listar_busquedas, obtener_busqueda
from .ejecuciones import (
    HORAS_CORRIDA_VIVA,
    CorridaEnCurso,
    abrir_ejecucion,
    cerrar_corridas_cortadas,
    cerrar_ejecucion,
    corrida_en_curso,
    ejecucion_anterior,
    evaluar_estado,
    listar_ejecuciones,
    obtener_ejecucion,
)
from .impresiones import (
    alias_de_impresion,
    alias_locales_por_token,
    alias_por_token,
    aplicar_cambios_impresiones,
    borrar_impresiones,
    fichas_de_tokens,
    guardar_identidad,
    listar_impresiones,
    tokens_sin_identidad,
)
from .exclusiones import (
    MOTIVO_NO_ES_ESTA,
    aplicar_cambios_exclusiones,
    clave_oferta,
    claves_excluidas,
    excluir_oferta,
    listar_exclusiones,
)
from .veredictos import (
    aplicar_cambios_veredictos,
    clave_publicacion,
    guardar_veredicto,
    listar_veredictos,
    veredictos_de,
)
from .entregas import (
    ENTREGA_EDITABLE,
    MODALIDADES,
    ModalidadDesconocida,
    aplicar_cambios_entregas,
    eliminar_entrega,
    entrega_preferida,
    guardar_entrega,
    listar_entregas,
    tiendas_sin_entrega,
)
from .vendedores import (
    VENDEDOR_EDITABLE,
    aplicar_cambios_vendedores,
    eliminar_vendedor,
    guardar_vendedor,
    listar_vendedores,
)
from .tasas import (
    TasaCambioNoDisponible,
    historial_tasas,
    obtener_tasa_vigente,
    registrar_tasa,
)
from .tiendas import (
    CONDICIONES_EDITABLES,
    SinTiendasActivas,
    aplicar_cambios_activa_tiendas,
    aplicar_cambios_condiciones_tiendas,
    listar_tiendas,
    normalizar_url,
    obtener_tiendas_activas,
    registrar_tienda,
    resolver_seleccion,
)
from .wishlist import (
    DUENO_POR_DEFECTO,
    SEPARADOR_MAZOS,
    TIPO_CARTA,
    TIPO_TOKEN,
    TIPOS,
    MembresiaCarta,
    WishlistVacia,
    agregar_a_wishlist,
    buscar_para_mazo,
    aplicar_cambios_activa,
    asegurar_mazo,
    borrar_mazo,
    cambiar_dueno_mazo,
    cambiar_mazo_activo,
    coleccion_de,
    desactivar_carta,
    listar_duenos,
    listar_mazos,
    listar_wishlist,
    marcar_en_coleccion,
    mazos_apagados,
    mazos_de,
    membresias,
    obtener_wishlist_activa,
    poner_en_mazo,
    se_busca,
    separar_mazos,
    tipos_wishlist,
    validar_dueno,
)
from .whatsapp import (
    guardar_descarga,
    guardar_publicaciones,
    listar_grupos,
    listas_publicadas_desde,
    registrar_grupo,
)
