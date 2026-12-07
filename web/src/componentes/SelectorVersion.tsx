// Qué versión de la carta se quiere (Fase 2, 2026-12-07). Un amigo: «poder elegir la versión de
// la carta estaría choro, busqué una y me salió una de UB». Se elige después de buscar: cambiarla
// vuelve a medir en el servidor sin salir a las tiendas, así que es instantáneo.

import type { VersionCarta } from '../api/tipos'
import { Segmentado } from './ui/base'

type Familia = 'cualquiera' | 'uw' | 'ub' | 'una'

export const ETIQUETA_FAMILIA: Record<'uw' | 'ub', string> = {
  uw: 'Universes Within',
  ub: 'Universes Beyond',
}

export function etiquetaVersion(v: VersionCarta): string {
  return `${v.set_nombre} #${v.numero}${v.nombre ? ` · ${v.nombre}` : ''}${v.ub ? ' · UB' : ''}`
}

export function SelectorVersion({ versiones, version, alCambiar }: {
  versiones: VersionCarta[]
  // "cualquiera", "uw", "ub" o "set:número".
  version: string
  alCambiar: (version: string) => void
}) {
  const hayUb = versiones.some((v) => v.ub)
  const hayUw = versiones.some((v) => !v.ub)
  const familia: Familia = version.includes(':') ? 'una' : (version as Familia)
  // Las familias solo se ofrecen si la carta tiene de las dos: si no, «todas» ya lo dice todo.
  const opciones: { valor: Familia; etiqueta: string }[] = [
    { valor: 'cualquiera', etiqueta: 'Todas' },
    ...(hayUb && hayUw ? [
      { valor: 'uw' as const, etiqueta: ETIQUETA_FAMILIA.uw },
      { valor: 'ub' as const, etiqueta: ETIQUETA_FAMILIA.ub },
    ] : []),
  ]
  if (versiones.length <= 1) return null

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="max-w-full overflow-x-auto">
        <Segmentado
          etiqueta="Versión de la carta" opciones={opciones}
          valor={familia === 'una' ? ('' as Familia) : familia}
          alCambiar={(v) => alCambiar(v)}
        />
      </div>
      <select
        value={familia === 'una' ? version : ''}
        onChange={(e) => alCambiar(e.target.value || 'cualquiera')}
        aria-label="Una impresión en particular"
        className="h-9 min-w-0 max-w-full flex-1 basis-56 rounded-lg border border-borde bg-superficie px-2 text-sm"
      >
        <option value="">Una impresión en particular ({versiones.length})…</option>
        {versiones.map((v) => (
          <option key={`${v.set_code}:${v.numero}`} value={`${v.set_code}:${v.numero}`}>{etiquetaVersion(v)}</option>
        ))}
      </select>
    </div>
  )
}
