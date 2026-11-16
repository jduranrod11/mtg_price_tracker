// La colección como carpeta de nueve bolsillos: dos páginas abiertas en pantalla ancha, una en
// el teléfono. Las más valiosas van primero, como se arma una carpeta de verdad; las foil
// brillan (el acabado es información). Se pasa de página con los botones o las flechas.

import clsx from 'clsx'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useState, type KeyboardEvent } from 'react'

import { urlImagen } from '../api/cliente'
import type { CopiaColeccion } from '../api/tipos'
import { clp, entero } from '../lib/formato'
import { BOLSILLOS, ordenarParaCarpeta, paginasDe } from '../lib/carpeta'

const ACABADO: Record<string, string> = { foil: 'foil', etched: 'etched' }

function useAncha(): boolean {
  const consulta = '(min-width: 1024px)'
  const [ancha, setAncha] = useState(() => typeof window !== 'undefined' && !!window.matchMedia?.(consulta).matches)
  useEffect(() => {
    const mq = window.matchMedia?.(consulta)
    if (!mq) return
    const alCambiar = () => setAncha(mq.matches)
    mq.addEventListener('change', alCambiar)
    return () => mq.removeEventListener('change', alCambiar)
  }, [])
  return ancha
}

function Bolsillo({ copia }: { copia: CopiaColeccion | undefined }) {
  if (!copia) return <div className="bolsillo aspect-[488/680]" aria-hidden />
  const brilla = Object.prototype.hasOwnProperty.call(ACABADO, copia.acabado)
  // Lo mismo que marca la tabla: sin esa impresión en Card Kingdom, el valor es el de la más barata.
  const aproximado = copia.origen_precio === 'nombre'
  // Lo primero que se dice al pie: que se mueve entre mazos (la misma copia física), el acabado,
  // si es proxy, o el set.
  const pie = copia.mazos.length > 1 ? `${copia.mazos.length} mazos`
    : brilla ? ACABADO[copia.acabado] : copia.proxy ? 'proxy' : copia.set_code.toUpperCase()
  const titulo = `${copia.carta_nombre} · ${copia.set_code.toUpperCase()} #${copia.numero}`
    + `${brilla ? ` · ${ACABADO[copia.acabado]}` : ''} · ${copia.idioma.toUpperCase()} ${copia.estado}`
    + `${copia.mazos.length ? ` · en ${copia.mazos.join(', ')}` : copia.lista ? ` · ${copia.lista}` : ''}`
  return (
    <figure className="min-w-0" title={titulo}>
      <div className="bolsillo relative aspect-[488/680] overflow-hidden">
        <img src={urlImagen(copia.carta_nombre, copia.set_code, 'normal',
                            { id: copia.scryfall_id, numero: copia.numero, idioma: copia.idioma })}
             alt={copia.carta_nombre} loading="lazy" className="size-full rounded-[4.5%] object-cover" />
        {brilla && <span aria-hidden className="brillo-foil rounded-[4.5%]" />}
        {copia.cantidad > 1 && (
          <span className="cifra absolute top-1.5 right-1.5 rounded-md bg-black/70 px-1.5 text-xs font-semibold text-white">×{copia.cantidad}</span>
        )}
      </div>
      <figcaption className="cifra mt-1 flex items-center justify-between gap-1 px-0.5 text-xs">
        <span className="truncate text-suave"
              title={copia.mazos.length > 1 ? `Se mueve entre ${copia.mazos.join(', ')}` : undefined}>{pie}</span>
        <span className={copia.valor_clp ? 'text-texto' : 'text-tenue'}
              title={aproximado ? 'Card Kingdom no tiene esta impresión: es la más barata con ese nombre' : undefined}>
          {copia.proxy ? '—' : `${aproximado ? '≈ ' : ''}${clp(copia.valor_clp)}`}
        </span>
      </figcaption>
    </figure>
  )
}

function Pagina({ copias, numero }: { copias: (CopiaColeccion | undefined)[]; numero: number }) {
  return (
    <section aria-label={`Página ${numero}`} className="pagina-carpeta grid grid-cols-3 gap-2 p-3 sm:gap-3 sm:p-4">
      {copias.map((c, i) => <Bolsillo key={c?.id ?? `vacio-${i}`} copia={c} />)}
    </section>
  )
}

export function Carpeta({ copias }: { copias: CopiaColeccion[] }) {
  const ancha = useAncha()
  const porPliego = ancha ? 2 : 1
  const paginas = useMemo(() => paginasDe(ordenarParaCarpeta(copias)), [copias])
  const [pliego, setPliego] = useState(0)
  const [sentido, setSentido] = useState<'adelante' | 'atras'>('adelante')
  const total = Math.max(1, Math.ceil(paginas.length / porPliego))
  const actual = Math.min(pliego, total - 1)
  // Si cambia la búsqueda o el ancho, vuelve a la primera página. Por una firma y no por el
  // arreglo: la colección se vuelve a pedir sola (caché) y no por eso hay que cerrar la carpeta.
  const firma = `${copias.length}:${copias[0]?.id ?? ''}:${porPliego}`
  useEffect(() => { setPliego(0) }, [firma])

  const ir = (delta: number) => {
    const destino = Math.max(0, Math.min(total - 1, actual + delta))
    if (destino === actual) return
    setSentido(delta > 0 ? 'adelante' : 'atras')
    setPliego(destino)
  }
  const alTeclear = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight') { e.preventDefault(); ir(1) }
    if (e.key === 'ArrowLeft') { e.preventDefault(); ir(-1) }
  }

  const primera = actual * porPliego
  const visibles = paginas.slice(primera, primera + porPliego)
  const desde = primera * BOLSILLOS + 1
  const hasta = Math.min((primera + porPliego) * BOLSILLOS, copias.length)
  return (
    <div className="space-y-3">
      <div
        tabIndex={0} onKeyDown={alTeclear} role="region" aria-roledescription="carpeta"
        aria-label={`Carpeta: cartas ${desde} a ${hasta} de ${copias.length}. Flechas para pasar de página.`}
        // El ancho acotado hace que un pliego (dos páginas, 3 filas) quepa en una pantalla de 900 px.
        className="carpeta mx-auto max-w-[60rem] rounded-2xl p-2 outline-none focus-visible:ring-2 focus-visible:ring-acento sm:p-3"
      >
        <div key={`${actual}-${porPliego}`} data-sentido={sentido}
             className={clsx('pasar-pagina grid gap-0', porPliego === 2 && 'grid-cols-2')}>
          {visibles.map((pagina, i) => (
            <Pagina key={primera + i} copias={pagina} numero={primera + i + 1} />
          ))}
        </div>
      </div>
      <div className="flex items-center justify-center gap-3 text-sm">
        <button type="button" onClick={() => ir(-1)} disabled={actual === 0} aria-label="Página anterior"
                className="rounded-lg border border-borde bg-superficie p-1.5 text-suave hover:text-texto disabled:opacity-40">
          <ChevronLeft className="size-4" />
        </button>
        <span className="cifra text-suave">
          {porPliego === 2 && visibles.length === 2 ? `Páginas ${primera + 1}–${primera + 2}` : `Página ${primera + 1}`} de {entero(paginas.length)}
        </span>
        <button type="button" onClick={() => ir(1)} disabled={actual >= total - 1} aria-label="Página siguiente"
                className="rounded-lg border border-borde bg-superficie p-1.5 text-suave hover:text-texto disabled:opacity-40">
          <ChevronRight className="size-4" />
        </button>
      </div>
    </div>
  )
}
