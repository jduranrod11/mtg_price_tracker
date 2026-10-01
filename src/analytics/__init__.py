# src/analytics/__init__.py
"""
Módulo de Analítica.
"""
from .dolar_efectivo import (
    CANASTA_CARTAS,
    DIAS_BENCHMARK_VIEJO,
    ORDEN_PREFERENCIA,
    TOLERANCIA_PREFERENCIA,
    UMBRAL_CONVENIENTE,
    UMBRAL_MERCADO,
    a_hora_local,
    MOTIVO_IMPRESION,
    MOTIVO_RECHAZADA,
    MOTIVO_SIN_EDICION,
    aplicar_entrega_vendedores,
    cargar_elegibilidad,
    cargar_entrega_vendedores,
    marcar_elegibilidad,
    solo_activas,
    solo_elegibles,
    cargar_precios_vigentes,
    calcular_benchmark_dolar_efectivo,
    calcular_precio_total,
    elegir_mejor_oferta,
    es_marketplace,
    resumen_carrito,
    top_oportunidades,
    unidad_de_pedido,
    vendedor_de_url,
)
from .historico import (
    DIAS_HISTORIAL,
    UMBRAL_MOVIMIENTO,
    cargar_historial,
    movimientos,
    resumen_historico,
    serie_mejor_oferta,
    snapshots_por_dia,
)
from .salud import (
    DIAGNOSTICO_CAIDA,
    DIAGNOSTICO_EN_BAJA,
    DIAGNOSTICO_SANA,
    cargar_cobertura,
    cobertura_por_dia,
    evaluar_salud,
)
