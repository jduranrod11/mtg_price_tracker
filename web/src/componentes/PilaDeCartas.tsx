// Una pila de cartas como en la mesa: superpuestas, cada una mostrando solo su franja de arriba
// (el nombre y el coste), y al pasar el puntero (o enfocarla) la carta sube completa. Es la vista
// "visual" de un mazo: cabe un tipo entero en una columna y se reconoce cada carta por su arte.
// Una pila larga se reparte en columnas (`lib/pila.ts`). Con el teclado, la pila es **una sola
// parada**: Tab entra y las flechas recorren sus cartas (antes eran ~110 paradas por mazo).

import clsx from 'clsx'
import { useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'

import { urlImagen } from '../api/cliente'
import { moverEn, repartirEnColumnas } from '../lib/pila'

export interface CartaDePila {
  nombre: string
  cantidad?: number
  /** Una etiqueta sobre la franja (el precio, "la tienes"...). */
  marca?: ReactNode
  /** Una carta que hay que comprar se ve con un filete del acento. */
  destacada?: boolean
  /** Lo que se dice de la carta al enfocarla o con el puntero (nombre, precio, porqué). */
  titulo?: string
}

function Carta({ c, enfocable, alEnfocar, refCuerpo }: {
  c: CartaDePila; enfocable: boolean; alEnfocar: () => void; refCuerpo: (el: HTMLDivElement | null) => void
}) {
  const descripcion = c.titulo ?? c.nombre
  return (
    <li className="carta-de-pila" title={descripcion}>
      <div ref={refCuerpo} tabIndex={enfocable ? 0 : -1} onFocus={alEnfocar} role="img" aria-label={descripcion}
           className={clsx('carta-de-pila-cuerpo', c.destacada && 'destacada')}>
        {/* El marco reserva la carta y dice su nombre mientras la imagen no llega (o si falla):
            sin él, la carta se encogía a una línea y la pila se desarmaba. */}
        <div className="marco-de-carta" aria-hidden>
          <span className="truncate">{c.nombre}</span>
        </div>
        <img src={urlImagen(c.nombre, null, 'normal')} alt="" loading="lazy"
             onError={(e) => { e.currentTarget.style.visibility = 'hidden' }}
             className="absolute inset-0 size-full rounded-[4.5%] object-cover" />
        {(c.marca || (c.cantidad ?? 1) > 1) && (
          <span aria-hidden className="cifra absolute top-[4.5%] right-[5%] flex items-center gap-1 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white">
            {(c.cantidad ?? 1) > 1 && <span>×{c.cantidad}</span>}
            {c.marca}
          </span>
        )}
      </div>
    </li>
  )
}

export function PilaDeCartas({ titulo, cartas, encabezado: Encabezado = 'h3' }: {
  titulo: ReactNode; cartas: CartaDePila[]; encabezado?: 'h3' | 'h4'
}) {
  const trozos = repartirEnColumnas(cartas)
  const [activa, setActiva] = useState(0)
  const cuerpos = useRef<(HTMLDivElement | null)[]>([])
  const alTeclear = (e: KeyboardEvent) => {
    const destino = moverEn(activa, cartas.length, e.key)
    if (destino === null) return
    e.preventDefault()
    setActiva(destino)
    cuerpos.current[destino]?.focus()
  }
  let indice = 0
  return (
    // En pantalla ancha las columnas van lado a lado; en el teléfono, una bajo otra (no caben).
    <section className="pila-seccion min-w-0" style={{ '--columnas': trozos.length || 1 } as CSSProperties}>
      <Encabezado className="mb-2 text-sm font-medium">{titulo}</Encabezado>
      <div className="pila-trozos" onKeyDown={alTeclear}>
        {trozos.map((trozo, i) => (
          <ol key={i} className="pila-cartas">
            {trozo.map((c) => {
              const mio = indice++
              return (
                <Carta key={c.nombre} c={c} enfocable={mio === activa} alEnfocar={() => setActiva(mio)}
                       refCuerpo={(el) => { cuerpos.current[mio] = el }} />
              )
            })}
          </ol>
        ))}
      </div>
    </section>
  )
}
