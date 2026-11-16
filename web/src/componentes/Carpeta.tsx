// La colección como carpeta de nueve bolsillos: dos páginas abiertas en pantalla ancha, una en
// el teléfono. Las más valiosas van primero, como se arma una carpeta de verdad; las foil
// brillan (el acabado es información). Se pasa de página con los botones o las flechas, y la
// hoja gira sobre el lomo: por delante la página que se va, por detrás la que llega.

import clsx from 'clsx'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useState, type AnimationEvent, type KeyboardEvent, type ReactNode } from 'react'

import { urlImagen } from '../api/cliente'
import type { CopiaColeccion } from '../api/tipos'
import { clp, entero } from '../lib/formato'
import { BOLSILLOS, ordenarParaCarpeta, paginasDe } from '../lib/carpeta'

const ACABADO: Record<string, string> = { foil: 'foil', etched: 'etched' }
type Pagina = (CopiaColeccion | undefined)[]
const PAGINA_VACIA: Pagina = Array.from({ length: BOLSILLOS }, () => undefined)

function useConsulta(consulta: string): boolean {
  const [calza, setCalza] = useState(() => typeof window !== 'undefined' && !!window.matchMedia?.(consulta).matches)
  useEffect(() => {
    const mq = window.matchMedia?.(consulta)
    if (!mq) return
    const alCambiar = () => setCalza(mq.matches)
    mq.addEventListener('change', alCambiar)
    return () => mq.removeEventListener('change', alCambiar)
  }, [consulta])
  return calza
}

function urlDe(copia: CopiaColeccion): string {
  return urlImagen(copia.carta_nombre, copia.set_code, 'normal', { id: copia.scryfall_id, numero: copia.numero, idioma: copia.idioma })
}

function Bolsillo({ copia }: { copia: CopiaColeccion | undefined }) {
  // El brillo foil espera a la carta: sobre el bolsillo vacío se veía un arcoíris suelto.
  const [cargada, setCargada] = useState(false)
  // Una carta ya en caché (al terminar de girar la hoja) no vuelve a aparecer de a poco.
  const yaEsta = (img: HTMLImageElement | null) => { if (img?.complete && img.naturalWidth && !cargada) setCargada(true) }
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
        <img src={urlDe(copia)}
             alt={copia.carta_nombre} ref={yaEsta} onLoad={() => setCargada(true)}
             className={clsx('size-full rounded-[4.5%] object-cover transition-opacity duration-300',
                             cargada ? 'opacity-100' : 'opacity-0')} />
        {brilla && cargada && <span aria-hidden className="brillo-foil rounded-[4.5%]" />}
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

/** `lado` decide las esquinas redondeadas y la sombra del lomo. */
function Hoja({ copias, numero, lado, oculta }: {
  copias: Pagina; numero: number | null; lado: 'izq' | 'der' | 'sola'; oculta?: boolean
}) {
  return (
    <section aria-label={numero ? `Página ${numero}` : undefined} aria-hidden={oculta || undefined}
             className={clsx('pagina-carpeta grid grid-cols-3 gap-2 p-3 sm:gap-3 sm:p-4', lado)}>
      {copias.map((c, i) => <Bolsillo key={c?.id ?? `vacio-${i}`} copia={c} />)}
    </section>
  )
}

interface Vuelta { sentido: 'adelante' | 'atras'; destino: number }

export function Carpeta({ copias }: { copias: CopiaColeccion[] }) {
  const ancha = useConsulta('(min-width: 1024px)')
  const quieta = useConsulta('(prefers-reduced-motion: reduce)')
  const porPliego = ancha ? 2 : 1
  const paginas = useMemo(() => paginasDe(ordenarParaCarpeta(copias)), [copias])
  const [pliego, setPliego] = useState(0)
  const [vuelta, setVuelta] = useState<Vuelta | null>(null)
  const total = Math.max(1, Math.ceil(paginas.length / porPliego))
  const actual = Math.min(pliego, total - 1)
  // Si cambia la búsqueda o el ancho, vuelve a la primera página. Por una firma y no por el
  // arreglo: la colección se vuelve a pedir sola (caché) y no por eso hay que cerrar la carpeta.
  const firma = `${copias.length}:${copias[0]?.id ?? ''}:${porPliego}`
  useEffect(() => { setPliego(0); setVuelta(null) }, [firma])

  // Las páginas vecinas se piden de antemano: al girar la hoja, la que llega ya tiene sus cartas
  // (si no, el reverso de la hoja mostraba bolsillos vacíos). Son a lo más 36 imágenes, en caché.
  useEffect(() => {
    for (const vecino of [actual + 1, actual - 1]) {
      if (vecino < 0 || vecino >= total) continue
      for (const p of paginas.slice(vecino * porPliego, vecino * porPliego + porPliego)) {
        for (const c of p) if (c) new Image().src = urlDe(c)
      }
    }
  }, [actual, total, porPliego, paginas])

  const ir = (delta: number) => {
    if (vuelta) return // una hoja a la vez
    const destino = Math.max(0, Math.min(total - 1, actual + delta))
    if (destino === actual) return
    if (quieta) setPliego(destino)
    else setVuelta({ sentido: delta > 0 ? 'adelante' : 'atras', destino })
  }
  const terminarVuelta = (e: AnimationEvent) => {
    // La sombra de cada cara también es una animación: solo cuenta la de la hoja.
    if (!vuelta || !e.animationName.startsWith('hoja-')) return
    setPliego(vuelta.destino)
    setVuelta(null)
  }
  const alTeclear = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight') { e.preventDefault(); ir(1) }
    if (e.key === 'ArrowLeft') { e.preventDefault(); ir(-1) }
  }

  const pagina = (i: number): Pagina => paginas[i] ?? PAGINA_VACIA
  const existe = (i: number): number | null => (paginas[i] ? i + 1 : null)
  const primera = actual * porPliego
  const desde = primera * BOLSILLOS + 1
  const hasta = Math.min((primera + porPliego) * BOLSILLOS, copias.length)

  // Lo que se ve debajo de la hoja que gira, y las dos caras de esa hoja.
  // Las páginas llevan su número de clave: la que sigue a la vista no se vuelve a montar.
  let base: ReactNode
  let hoja: ReactNode = null
  if (porPliego === 2) {
    const [vi, vd] = [primera, primera + 1]
    if (!vuelta) {
      base = <><Hoja key={vi} copias={pagina(vi)} numero={existe(vi)} lado="izq" /><Hoja key={vd} copias={pagina(vd)} numero={existe(vd)} lado="der" /></>
    } else {
      const [ni, nd] = [vuelta.destino * 2, vuelta.destino * 2 + 1]
      const adelante = vuelta.sentido === 'adelante'
      // Adelante: la página derecha gira hacia la izquierda; por detrás trae la nueva izquierda.
      base = adelante
        ? <><Hoja key={vi} copias={pagina(vi)} numero={existe(vi)} lado="izq" /><Hoja key={nd} copias={pagina(nd)} numero={existe(nd)} lado="der" /></>
        : <><Hoja key={ni} copias={pagina(ni)} numero={existe(ni)} lado="izq" /><Hoja key={vd} copias={pagina(vd)} numero={existe(vd)} lado="der" /></>
      hoja = (
        <div className={clsx('hoja-que-gira', adelante ? 'adelante' : 'atras')} onAnimationEnd={terminarVuelta}>
          <div className="cara">
            <Hoja copias={pagina(adelante ? vd : vi)} numero={null} lado={adelante ? 'der' : 'izq'} oculta />
          </div>
          <div className="cara reverso">
            <Hoja copias={pagina(adelante ? ni : nd)} numero={null} lado={adelante ? 'izq' : 'der'} oculta />
          </div>
        </div>
      )
    }
  } else if (!vuelta) {
    base = <Hoja copias={pagina(primera)} numero={existe(primera)} lado="sola" />
  } else {
    // En el teléfono: adelante, la página se va girando y deja ver la siguiente; atrás, la
    // anterior vuelve girando encima de la actual.
    const adelante = vuelta.sentido === 'adelante'
    base = <Hoja copias={pagina(adelante ? vuelta.destino : primera)} numero={null} lado="sola" />
    hoja = (
      <div className={clsx('hoja-que-gira sola', adelante ? 'adelante' : 'atras')} onAnimationEnd={terminarVuelta}>
        <div className="cara"><Hoja copias={pagina(adelante ? primera : vuelta.destino)} numero={null} lado="sola" oculta /></div>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <div
        tabIndex={0} onKeyDown={alTeclear} role="region" aria-roledescription="carpeta"
        aria-label={`Carpeta: cartas ${desde} a ${hasta} de ${copias.length}. Flechas para pasar de página.`}
        // El ancho acotado hace que un pliego (dos páginas, 3 filas) quepa en una pantalla de 900 px.
        className="carpeta mx-auto max-w-[60rem] rounded-2xl p-2 outline-none focus-visible:ring-2 focus-visible:ring-acento sm:p-3"
      >
        <div className={clsx('libro relative grid gap-0', porPliego === 2 && 'grid-cols-2')}>
          {base}
          {hoja}
        </div>
      </div>
      <div className="flex items-center justify-center gap-3 text-sm">
        <button type="button" onClick={() => ir(-1)} disabled={actual === 0} aria-label="Página anterior"
                className="rounded-lg border border-borde bg-superficie p-1.5 text-suave hover:text-texto disabled:opacity-40">
          <ChevronLeft className="size-4" />
        </button>
        <span className="cifra text-suave">
          {porPliego === 2 && paginas[primera + 1] ? `Páginas ${primera + 1}–${primera + 2}` : `Página ${primera + 1}`} de {entero(paginas.length)}
        </span>
        <button type="button" onClick={() => ir(1)} disabled={actual >= total - 1} aria-label="Página siguiente"
                className="rounded-lg border border-borde bg-superficie p-1.5 text-suave hover:text-texto disabled:opacity-40">
          <ChevronRight className="size-4" />
        </button>
      </div>
    </div>
  )
}
