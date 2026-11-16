// El cuadro del set: cada carta en su número de coleccionista, con el color de su rareza (el
// del símbolo de expansión) y llena si tiene oferta en el sondeo. Se ve de un vistazo qué parte
// del set está a la venta y qué falta, por rareza. Cada casilla con oferta lleva a la mejor.

import clsx from 'clsx'

import type { CartaSondeo } from '../api/tipos'
import { clp, tiendaCorta } from '../lib/formato'

/** Los colores del símbolo de expansión: común negro (aquí gris, por el fondo oscuro), infrecuente
 *  plata, rara oro, mítica rojo anaranjado, especial morado. */
export const RAREZAS: { clave: string; nombre: string; color: string }[] = [
  { clave: 'common', nombre: 'Común', color: '#7d7770' },
  { clave: 'uncommon', nombre: 'Infrecuente', color: '#a9bccb' },
  { clave: 'rare', nombre: 'Rara', color: '#d4ac3a' },
  { clave: 'mythic', nombre: 'Mítica', color: '#e2602a' },
  { clave: 'special', nombre: 'Especial', color: '#9b6fd0' },
]
const COLOR = Object.fromEntries(RAREZAS.map((r) => [r.clave, r.color]))
const NOMBRE = Object.fromEntries(RAREZAS.map((r) => [r.clave, r.nombre]))

/** Por número de coleccionista, como en el set: 2 antes que 10, y "10a" después de "10". */
export function porNumero(a: CartaSondeo, b: CartaSondeo): number {
  return a.numero.localeCompare(b.numero, 'es', { numeric: true })
}

export function CuadroDelSet({ cartas }: { cartas: CartaSondeo[] }) {
  if (!cartas.length) return null
  const ordenadas = [...cartas].sort(porNumero)
  const presentes = RAREZAS.filter((r) => cartas.some((c) => (c.rareza === 'bonus' ? 'special' : c.rareza) === r.clave))
  return (
    <section aria-label="El set, carta por carta" className="rounded-xl border border-borde bg-superficie p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-medium">El set, carta por carta</h3>
        <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-suave">
          {presentes.map((r) => (
            <li key={r.clave} className="flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm" style={{ background: r.color }} /> {r.nombre}
            </li>
          ))}
          <li className="flex items-center gap-1.5"><span className="casilla-set con-oferta h-3 w-4" /> con oferta</li>
          <li className="flex items-center gap-1.5"><span className="casilla-set h-3 w-4" /> sin oferta</li>
        </ul>
      </div>
      <ol className="grid grid-cols-[repeat(auto-fill,minmax(2.6rem,1fr))] gap-1.5">
        {ordenadas.map((c) => {
          const rareza = c.rareza === 'bonus' ? 'special' : c.rareza ?? ''
          const conOferta = c.ofertas > 0
          const titulo = `#${c.numero} ${c.carta} · ${NOMBRE[rareza] ?? (rareza || 'sin rareza')} · `
            + (!conOferta ? 'sin oferta'
              : c.mejor_precio === null ? `${c.ofertas} oferta(s), sin precio`
              : `${c.ofertas} oferta(s), desde ${clp(c.mejor_precio)} en ${tiendaCorta(c.mejor_fuente ?? '')}`)
          const contenido = <span className="cifra">{c.numero}</span>
          const clases = clsx('casilla-set flex h-9 items-center justify-center text-xs', conOferta ? 'con-oferta' : 'text-tenue')
          const estilo = { borderBottomColor: COLOR[rareza] ?? 'var(--borde)' }
          return (
            <li key={c.numero}>
              {conOferta && c.mejor_url
                ? <a href={c.mejor_url} target="_blank" rel="noreferrer" title={titulo} aria-label={titulo}
                     className={clsx(clases, 'hover:brightness-125')} style={estilo}>{contenido}</a>
                : <span role="img" title={titulo} aria-label={titulo} className={clases} style={estilo}>{contenido}</span>}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
