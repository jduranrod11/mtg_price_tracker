// Piezas compartidas de Ajustes: campos que guardan al salir de ellos (como
// una planilla) y el aviso del resultado de la última escritura.

import clsx from 'clsx'
import { CheckCircle2, XCircle } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'

import { Tarjeta } from '../../componentes/ui/base'

/** Un número que se guarda al salir del campo o con Enter. Vacío = null. */
export function CampoNumero({ valor, alGuardar, etiqueta, prefijo, sufijo, ancho = 'w-24', min = 0, paso = 1 }: {
  valor: number | null; alGuardar: (v: number | null) => void; etiqueta: string
  prefijo?: string; sufijo?: string; ancho?: string; min?: number; paso?: number
}) {
  const [texto, setTexto] = useState(valor === null ? '' : String(valor))
  useEffect(() => setTexto(valor === null ? '' : String(valor)), [valor])

  const guardar = () => {
    const nuevo = texto.trim() === '' ? null : Number(texto)
    if (nuevo !== null && Number.isNaN(nuevo)) return setTexto(valor === null ? '' : String(valor))
    if (nuevo !== valor) alGuardar(nuevo)
  }
  return (
    <label className="inline-flex items-center gap-1 text-sm">
      {prefijo && <span className="text-tenue">{prefijo}</span>}
      <input
        type="number" inputMode="decimal" min={min} step={paso} aria-label={etiqueta} value={texto}
        onChange={(e) => setTexto(e.target.value)} onBlur={guardar}
        onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        className={clsx('cifra h-8 rounded-md border border-borde bg-superficie px-2 text-right outline-none focus:border-acento', ancho)}
      />
      {sufijo && <span className="text-tenue">{sufijo}</span>}
    </label>
  )
}

/** Texto que se guarda al salir del campo o con Enter. */
export function CampoTexto({ valor, alGuardar, etiqueta, ancho = 'w-40', placeholder }: {
  valor: string; alGuardar: (v: string) => void; etiqueta: string; ancho?: string; placeholder?: string
}) {
  const [texto, setTexto] = useState(valor)
  useEffect(() => setTexto(valor), [valor])
  return (
    <input
      aria-label={etiqueta} value={texto} placeholder={placeholder}
      onChange={(e) => setTexto(e.target.value)}
      onBlur={() => texto !== valor && alGuardar(texto)}
      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
      className={clsx('h-8 rounded-md border border-borde bg-superficie px-2 text-sm outline-none focus:border-acento', ancho)}
    />
  )
}

export function Resultado({ error, exito }: { error?: Error | null; exito?: string | null }) {
  if (error) return <p className="flex items-center gap-1.5 text-sm text-malo"><XCircle className="size-4" /> {error.message}</p>
  if (exito) return <p className="flex items-center gap-1.5 text-sm text-bueno"><CheckCircle2 className="size-4" /> {exito}</p>
  return null
}

export function Bloque({ titulo, descripcion, accion, children }: {
  titulo: string; descripcion?: ReactNode; accion?: ReactNode; children: ReactNode
}) {
  return (
    <Tarjeta className="p-4">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl">
          <h2 className="font-semibold">{titulo}</h2>
          {descripcion && <p className="text-sm text-suave">{descripcion}</p>}
        </div>
        {accion}
      </div>
      {children}
    </Tarjeta>
  )
}

export const claseEntrada = 'h-9 rounded-lg border border-borde bg-superficie px-3 text-sm outline-none focus:border-acento'
