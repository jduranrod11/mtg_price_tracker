// Los parámetros del ranking (canasta, tolerancia, filtros) son de la vista:
// se recuerdan en este navegador para no volver a moverlos en cada visita.
// No van a la base porque no son configuración del sistema (la comisión o la
// entrega sí lo son y viven en `dim_tiendas`).

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

import type { ParametrosCarrito } from '../api/tipos'

// Los mismos valores por defecto que la analítica (CANASTA_CARTAS,
// TOLERANCIA_PREFERENCIA): la portada sin tocar nada es el ranking oficial.
export const PARAMETROS_POR_DEFECTO: ParametrosCarrito = {
  canasta: 6,
  tolerancia: 0.15,
  incluir_inactivas: false,
  tipo: null,
  mazos: [],
  tiendas: [],
}

const CLAVE = 'mtg.parametros.v1'

function leer(): ParametrosCarrito {
  try {
    const guardado = window.localStorage.getItem(CLAVE)
    if (!guardado) return PARAMETROS_POR_DEFECTO
    return { ...PARAMETROS_POR_DEFECTO, ...JSON.parse(guardado) }
  } catch {
    return PARAMETROS_POR_DEFECTO
  }
}

function guardar(parametros: ParametrosCarrito) {
  try {
    window.localStorage.setItem(CLAVE, JSON.stringify(parametros))
  } catch {
    // Sin almacenamiento (ventana privada): se vive sin recordar.
  }
}

interface ContextoParametros {
  parametros: ParametrosCarrito
  cambiar: (cambios: Partial<ParametrosCarrito>) => void
  restablecer: () => void
  modificados: boolean
}

const Contexto = createContext<ContextoParametros | null>(null)

export function ProveedorParametros({ children }: { children: ReactNode }) {
  const [parametros, setParametros] = useState<ParametrosCarrito>(leer)

  const cambiar = useCallback((cambios: Partial<ParametrosCarrito>) => {
    setParametros((actual) => {
      const nuevos = { ...actual, ...cambios }
      guardar(nuevos)
      return nuevos
    })
  }, [])

  const restablecer = useCallback(() => {
    guardar(PARAMETROS_POR_DEFECTO)
    setParametros(PARAMETROS_POR_DEFECTO)
  }, [])

  const valor = useMemo(
    () => ({
      parametros,
      cambiar,
      restablecer,
      modificados:
        parametros.canasta !== PARAMETROS_POR_DEFECTO.canasta ||
        parametros.tolerancia !== PARAMETROS_POR_DEFECTO.tolerancia,
    }),
    [parametros, cambiar, restablecer],
  )
  return <Contexto.Provider value={valor}>{children}</Contexto.Provider>
}

export function useParametros(): ContextoParametros {
  const contexto = useContext(Contexto)
  if (!contexto) throw new Error('useParametros fuera de ProveedorParametros')
  return contexto
}
