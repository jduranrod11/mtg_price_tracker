// Respuestas de la API armadas a mano para las pruebas del front.
import type { CartaCarrito, Estado } from '../api/tipos'

export function carta(parcial: Partial<CartaCarrito>): CartaCarrito {
  return {
    carta: 'Sol Ring', tipo: 'carta', mazo: 'Sheoldred', generado_por: null, activa: 1,
    tienda: 'paytowin.cl', pedido: 'paytowin.cl', edicion: 'CMM', idioma: 'EN', estado: 'NM',
    acabado: 'Normal', precio: 1000, descuento: 0, comision: 0, entrega_prorrateada: 0,
    precio_total: 1000, precio_ck_clp: 1000, ck_usd: 1, dolar_efectivo: 1000,
    evaluacion: 'sobreprecio', vs_minimo: 0, minimo_periodo: 1000, preferencia: 'preferida',
    comparabilidad: 'exacta', stock: null, url: 'https://www.paytowin.cl/products/sol-ring', ficha: null,
    ...parcial,
  }
}

const ejecucionQuieta = {
  corriendo: false, hubo: false, inicio: null, fin: null, duracion_s: 0, codigo_salida: null,
  cancelada: false, exitosa: false, fallida: false,
}

export function estado(parcial: Partial<Estado> = {}): Estado {
  return {
    ahora: new Date().toISOString(),
    tasa: 950,
    cartas_activas: 149,
    frescura: { tiendas: [], datos_horas: 2, benchmark_fecha: '2026-10-04', benchmark_dias: 0 },
    benchmark_viejo: false,
    dias_benchmark_viejo: 3,
    datos_viejos: false,
    horas_datos_viejos: 20,
    cache_ck: { horas: 2, fecha_pricelist: '2026-10-04', desactualizada: false, horas_frescura: 12 },
    pase: { existe: true, archivo: 'ck_clearance.txt', horas: 2, util: true, vida_horas: 14 },
    corrida: ejecucionQuieta,
    corrida_externa: null,
    renovacion: ejecucionQuieta,
    encadenada: { pendiente: false },
    promociones: [],
    tarea: {
      nombre: 'MTG', existe: false, estado: null, hora: null, proxima: null, ultima: null,
      ultima_fallo: false, ultimo_resultado: null,
    },
    flujo: { pase: 'ok', corrida: 'ok' },
    ...parcial,
  }
}
