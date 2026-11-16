// Una pila de cartas como en la mesa: superpuestas, cada una mostrando solo su franja de arriba
// (el nombre y el coste), y al pasar el puntero (o enfocarla) la carta sube completa. Es la vista
// "visual" de un mazo: cabe un tipo entero en una columna y se reconoce cada carta por su arte.
// Una pila larga se reparte en columnas de a lo más `POR_COLUMNA`, lado a lado.

import clsx from 'clsx'
import type { CSSProperties, ReactNode } from 'react'

import { urlImagen } from '../api/cliente'

export const POR_COLUMNA = 16

export interface CartaDePila {
  nombre: string
  cantidad?: number
  /** Una etiqueta sobre la franja (el precio, "la tienes"...). */
  marca?: ReactNode
  /** Una carta que hay que comprar se ve con un filete del acento. */
  destacada?: boolean
  titulo?: string
}

function Carta({ c }: { c: CartaDePila }) {
  return (
    <li className="carta-de-pila" title={c.titulo ?? c.nombre}>
      <div tabIndex={0} className={clsx('carta-de-pila-cuerpo', c.destacada && 'destacada')}>
        {/* El marco reserva la carta y dice su nombre mientras la imagen no llega (o si falla):
            sin él, la carta se encogía a una línea y la pila se desarmaba. */}
        <div className="marco-de-carta" aria-hidden>
          <span className="truncate">{c.nombre}</span>
        </div>
        <img src={urlImagen(c.nombre, null, 'normal')} alt={c.nombre} loading="lazy"
             onError={(e) => { e.currentTarget.style.visibility = 'hidden' }}
             className="absolute inset-0 size-full rounded-[4.5%] object-cover" />
        {(c.marca || (c.cantidad ?? 1) > 1) && (
          <span className="cifra absolute top-[4.5%] right-[5%] flex items-center gap-1 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white">
            {(c.cantidad ?? 1) > 1 && <span>×{c.cantidad}</span>}
            {c.marca}
          </span>
        )}
      </div>
    </li>
  )
}

export function PilaDeCartas({ titulo, cartas }: { titulo: ReactNode; cartas: CartaDePila[] }) {
  const columnas = Math.max(1, Math.ceil(cartas.length / POR_COLUMNA))
  // Repartidas en columnas parejas: 44 artefactos son 3 de 15, 15 y 14.
  const porColumna = Math.ceil(cartas.length / columnas)
  const trozos = Array.from({ length: columnas }, (_, i) => cartas.slice(i * porColumna, (i + 1) * porColumna))
  return (
    // En pantalla ancha las columnas van lado a lado; en el teléfono, una bajo otra (no caben).
    <section className="pila-seccion min-w-0" style={{ '--columnas': columnas } as CSSProperties}>
      <h3 className="mb-2 text-sm font-medium">{titulo}</h3>
      <div className="pila-trozos">
        {trozos.map((trozo, i) => (
          <ol key={i} className="pila-cartas">
            {trozo.map((c) => <Carta key={c.nombre} c={c} />)}
          </ol>
        ))}
      </div>
    </section>
  )
}
