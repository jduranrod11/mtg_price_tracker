// Menú desplegable anclado a un botón, y la selección múltiple con búsqueda
// que lo usa para los filtros de mazo y tienda.

import clsx from 'clsx'
import { Check, ChevronDown } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

export function Desplegable({ boton, children, alineacion = 'izquierda', ancho = 'w-72' }: {
  boton: (abierto: boolean, alternar: () => void) => ReactNode
  children: (cerrar: () => void) => ReactNode
  alineacion?: 'izquierda' | 'derecha'
  ancho?: string
}) {
  const [abierto, setAbierto] = useState(false)
  const contenedor = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!abierto) return
    const alClic = (e: MouseEvent) => {
      // Un globo (`Concepto`) abierto desde adentro vive en un portal: tocarlo no es tocar afuera.
      const t = e.target as Element
      if (!contenedor.current?.contains(t) && !t.closest?.('[data-globo]')) setAbierto(false)
    }
    const alTeclear = (e: KeyboardEvent) => e.key === 'Escape' && setAbierto(false)
    document.addEventListener('mousedown', alClic)
    document.addEventListener('keydown', alTeclear)
    return () => {
      document.removeEventListener('mousedown', alClic)
      document.removeEventListener('keydown', alTeclear)
    }
  }, [abierto])

  return (
    <div className="relative" ref={contenedor}>
      {boton(abierto, () => setAbierto((a) => !a))}
      {abierto && (
        <div
          className={clsx(
            'absolute z-30 mt-1.5 rounded-xl border border-borde bg-superficie p-2 shadow-xl',
            alineacion === 'derecha' ? 'right-0' : 'left-0',
            ancho,
          )}
        >
          {children(() => setAbierto(false))}
        </div>
      )}
    </div>
  )
}

export function BotonFiltro({ etiqueta, activos, abierto, alternar }: {
  etiqueta: string; activos: number; abierto: boolean; alternar: () => void
}) {
  return (
    <button
      type="button"
      onClick={alternar}
      aria-expanded={abierto}
      className={clsx(
        'inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-sm transition',
        activos ? 'border-acento/40 bg-acento-suave text-acento' : 'border-borde bg-superficie text-suave hover:text-texto',
      )}
    >
      {etiqueta}
      {activos > 0 && <span className="rounded bg-acento px-1.5 text-xs font-semibold text-acento-texto">{activos}</span>}
      <ChevronDown className="size-3.5" />
    </button>
  )
}

export function SeleccionMultiple({ etiqueta, opciones, seleccion, alCambiar, formatear = (v) => v }: {
  etiqueta: string
  opciones: string[]
  seleccion: string[]
  alCambiar: (seleccion: string[]) => void
  formatear?: (valor: string) => string
}) {
  const [filtro, setFiltro] = useState('')
  const visibles = useMemo(
    () => opciones.filter((o) => formatear(o).toLowerCase().includes(filtro.trim().toLowerCase())),
    [opciones, filtro, formatear],
  )
  const elegidas = new Set(seleccion)

  return (
    <Desplegable
      boton={(abierto, alternar) => (
        <BotonFiltro etiqueta={etiqueta} activos={seleccion.length} abierto={abierto} alternar={alternar} />
      )}
    >
      {() => (
        <div>
          {opciones.length > 8 && (
            <input
              autoFocus
              value={filtro}
              onChange={(e) => setFiltro(e.target.value)}
              placeholder="Filtrar…"
              className="mb-2 h-8 w-full rounded-md border border-borde bg-superficie-2 px-2 text-sm outline-none focus:border-acento"
            />
          )}
          <ul className="max-h-72 overflow-y-auto">
            {visibles.map((opcion) => {
              const marcada = elegidas.has(opcion)
              return (
                <li key={opcion}>
                  <button
                    type="button"
                    onClick={() =>
                      alCambiar(marcada ? seleccion.filter((s) => s !== opcion) : [...seleccion, opcion])
                    }
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-superficie-2"
                  >
                    <span
                      className={clsx(
                        'flex size-4 shrink-0 items-center justify-center rounded border',
                        marcada ? 'border-acento bg-acento text-acento-texto' : 'border-borde',
                      )}
                    >
                      {marcada && <Check className="size-3" strokeWidth={3} />}
                    </span>
                    <span className="truncate">{formatear(opcion)}</span>
                  </button>
                </li>
              )
            })}
            {visibles.length === 0 && <li className="px-2 py-3 text-sm text-tenue">Sin coincidencias.</li>}
          </ul>
          {seleccion.length > 0 && (
            <button
              type="button"
              onClick={() => alCambiar([])}
              className="mt-1 w-full rounded-md px-2 py-1.5 text-left text-sm text-suave hover:bg-superficie-2"
            >
              Quitar filtro
            </button>
          )}
        </div>
      )}
    </Desplegable>
  )
}
