// Las cartas de un conjunto del análisis (una barra de la curva, una casilla del plano), en el
// globo que se abre al pasar o tocar (Fase 3, idea del usuario: antes era una línea de texto).
// El tamaño se calibra por cuántas son, para que una barra de 25 cartas no tape la página:
// pocas van como cartas que se leen, unas cuantas como miniaturas y muchas como lista con su
// ilustración. Cada imagen se pide recién al abrir el globo, y con `loading="lazy"`.

import clsx from 'clsx'

import { urlImagen } from '../api/cliente'

export interface CartaDelConjunto {
  nombre: string
  cantidad?: number
  comandante?: boolean
  /** Hay que comprarla (armar un mazo). */
  destacada?: boolean
}

// Distintas, no copias: es lo que ocupa lugar.
export const HASTA_CARTAS = 6
export const HASTA_MINIATURAS = 12

export type FormaConjunto = 'cartas' | 'miniaturas' | 'lista'

export function formaDelConjunto(n: number): FormaConjunto {
  return n <= HASTA_CARTAS ? 'cartas' : n <= HASTA_MINIATURAS ? 'miniaturas' : 'lista'
}

/** El ancho del globo según la forma: tres cartas legibles, cuatro miniaturas o dos columnas. */
export function anchoDelConjunto(n: number): string {
  const forma = formaDelConjunto(n)
  // Una sola carta, grande: es la que se quiere leer.
  if (forma === 'cartas') return n === 1 ? 'w-56' : n === 2 ? 'w-80' : 'w-[22rem]'
  return forma === 'miniaturas' ? 'w-[22rem]' : 'w-[28rem]'
}

function Marcas({ carta }: { carta: CartaDelConjunto }) {
  return (
    <>
      {(carta.cantidad ?? 1) > 1 && <span className="cifra text-tenue"> ×{carta.cantidad}</span>}
      {carta.comandante && <span className="text-acento"> · comandante</span>}
      {carta.destacada && <span className="text-acento"> · por comprar</span>}
    </>
  )
}

export function CartasDelConjunto({ cartas }: { cartas: CartaDelConjunto[] }) {
  if (cartas.length === 0) return <p className="text-suave">Ninguna carta.</p>
  const forma = formaDelConjunto(cartas.length)
  const ordenadas = [...cartas].sort((a, b) => Number(!!b.comandante) - Number(!!a.comandante) || a.nombre.localeCompare(b.nombre, 'es'))

  if (forma === 'lista') {
    return (
      <ul className="grid max-h-[60vh] grid-cols-1 gap-x-3 gap-y-1.5 overflow-y-auto pr-1 sm:grid-cols-2">
        {ordenadas.map((c) => (
          <li key={c.nombre} className="flex min-w-0 items-center gap-2">
            <img src={urlImagen(c.nombre, null, 'art_crop')} alt="" loading="lazy"
                 className={clsx('h-7 w-10 shrink-0 rounded-[3px] bg-superficie-2 object-cover', c.destacada && 'ring-1 ring-acento')} />
            <span className="min-w-0 truncate text-xs" title={c.nombre}>{c.nombre}<Marcas carta={c} /></span>
          </li>
        ))}
      </ul>
    )
  }
  return (
    // En la hoja del teléfono el ancho es la pantalla: una o dos cartas no se estiran a todo lo ancho.
    <ul className={clsx('mx-auto grid gap-2', forma === 'cartas'
      ? (cartas.length === 1 ? 'max-w-52 grid-cols-1' : cartas.length === 2 ? 'max-w-80 grid-cols-2' : 'grid-cols-3')
      : 'grid-cols-4')}>
      {ordenadas.map((c) => (
        <li key={c.nombre} className="min-w-0">
          <img src={urlImagen(c.nombre, null, 'normal')} alt={c.nombre} title={c.nombre} loading="lazy"
               className={clsx('aspect-[488/680] w-full rounded-[4.5%] bg-superficie-2 shadow',
                               c.destacada && 'ring-2 ring-acento')} />
          {/* La miniatura no se lee: el nombre va abajo. La carta grande ya lo trae impreso. */}
          {(forma === 'miniaturas' || (c.cantidad ?? 1) > 1 || c.comandante || c.destacada) && (
            <p className="mt-0.5 truncate text-[11px] text-suave" title={c.nombre}>
              {forma === 'miniaturas' && c.nombre}<Marcas carta={c} />
            </p>
          )}
        </li>
      ))}
    </ul>
  )
}
