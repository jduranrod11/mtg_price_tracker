// El análisis de un mazo (F4 de `.claude/rules/coleccion-mazos.md`): la columna del bracket
// con cada fuente y sus razones (el desacuerdo entre fuentes es parte del valor: los brackets
// son una conversación) y, abajo, roles contra los mazos del mismo comandante, curva,
// colores y combos. El cálculo vive en `src/analytics/`; acá solo se muestra.

import clsx from 'clsx'
import { ExternalLink, Shield } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import type { AnalisisMazo as Analisis, CartaCurva, RolMazo, TextoSalt } from '../api/tipos'
import { anchoDelConjunto, CartasDelConjunto } from './CartasDelConjunto'
import { Concepto } from './Concepto'
import { PlanoDeCartas } from './PlanoDeCartas'
import { Globo, useGlobo } from './ui/globo'
import { SimboloMana } from './Mana'
import { Aviso, Cargando, Insignia, Segmentado, Tarjeta } from './ui/base'

const TONO_ESTADO: Record<string, 'bueno' | 'medio' | 'malo'> = { ok: 'bueno', bajo: 'medio', alto: 'medio' }
const porcentaje = (p: number | undefined): string => `${Math.round((p ?? 0) * 100)}%`
const decimal = (n: number | null, digitos = 1): string => (n === null ? '—' : n.toFixed(digitos).replace('.', ','))

// --- El bracket: una escala con cada fuente y fichas que muestran el detalle de a una --------
// Antes era una columna angosta que se alargaba con las razones de Commander Salt y dejaba
// un hueco enorme al lado (lo vio el usuario el 2026-11-16).

type FuenteBracket = 'propio' | 'salt' | 'moxfield' | 'spellbook'
const NOMBRES_BRACKET = ['Exhibition', 'Core', 'Upgraded', 'Optimized', 'cEDH']

interface Marcador { clave: string; nombre: string; valor: number; color: string; hueco?: boolean }

function EscalaBracket({ marcadores }: { marcadores: Marcador[] }) {
  // Los marcadores entran desde la izquierda: se ve el movimiento hacia su lugar.
  const [listo, setListo] = useState(false)
  useEffect(() => {
    const id = requestAnimationFrame(() => setListo(true))
    return () => cancelAnimationFrame(id)
  }, [])
  const posicion = (v: number) => `${((Math.min(Math.max(v, 1), 5) - 1) / 4) * 100}%`
  const texto = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(2).replace('.', ','))
  // Los que caen en el mismo punto (Propio 3 y Moxfield 3) van juntos, con los nombres unidos.
  const grupos: Marcador[][] = []
  for (const m of marcadores) {
    const grupo = grupos.find((g) => Math.abs(g[0].valor - m.valor) < 0.15)
    if (grupo) grupo.push(m)
    else grupos.push([m])
  }
  return (
    <div className="px-4 pt-1 pb-2" role="img"
         aria-label={marcadores.map((m) => `${m.nombre} ${texto(m.valor)}`).join(', ')}>
      <div className="relative h-12">
        <div className="absolute top-7 right-0 left-0 h-1.5 rounded-full bg-superficie-2" />
        {[1, 2, 3, 4, 5].map((n) => (
          <div key={n} className="absolute top-6 h-3.5 w-px bg-borde" style={{ left: posicion(n) }} />
        ))}
        {grupos.map((grupo, i) => (
          <div key={grupo.map((m) => m.clave).join('-')}
               className="sin-movimiento-reducido absolute top-0 -translate-x-1/2 transition-[left] duration-700 ease-out"
               style={{ left: listo ? posicion(grupo[0].valor) : '0%', transitionDelay: `${i * 90}ms` }}
               title={grupo.map((m) => `${m.nombre}: ${texto(m.valor)}`).join(' · ')}>
            <span className="mb-0.5 block text-center text-[10px] whitespace-nowrap text-suave">{grupo.map((m) => m.nombre).join(' · ')}</span>
            <span className="flex justify-center gap-0.5">
              {grupo.map((m) => (
                <span key={m.clave} className="block size-3.5 rounded-full border-2"
                      style={{ borderColor: m.color, background: m.hueco ? 'var(--superficie)' : m.color }} />
              ))}
            </span>
          </div>
        ))}
      </div>
      <div className="relative h-4 text-[10px] text-tenue">
        {NOMBRES_BRACKET.map((nombre, i) => (
          <span key={nombre} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: posicion(i + 1) }}>
            {i + 1} {nombre}
          </span>
        ))}
      </div>
    </div>
  )
}

function FichaFuente({ clave, activa, titulo, valor, detalle, alElegir }: {
  clave: FuenteBracket; activa: boolean; titulo: string; valor: string; detalle?: string; alElegir: () => void
}) {
  return (
    <button type="button" role="tab" id={`ficha-${clave}`} aria-selected={activa} aria-controls="panel-bracket"
            tabIndex={activa ? 0 : -1} onClick={alElegir}
            className={`rounded-lg border px-3 py-2 text-left transition hover:-translate-y-0.5 hover:shadow-sm motion-reduce:transition-none motion-reduce:hover:translate-y-0 ${
              activa ? 'border-acento bg-acento-suave' : 'border-borde bg-superficie'}`}>
      <span className="block text-xs text-suave">{titulo}</span>
      <span className="block text-xl font-semibold">{valor}</span>
      {detalle && <span className="block truncate text-xs text-tenue" title={detalle}>{detalle}</span>}
    </button>
  )
}

function ListaSalt({ titulo, textos }: { titulo: string; textos: TextoSalt[] }) {
  if (textos.length === 0) return null
  return (
    <div>
      <p className="text-xs font-medium text-suave">{titulo}</p>
      <ul className="mt-0.5 space-y-0.5 text-xs text-tenue">
        {textos.map((t) => <li key={t.id ?? t.titulo}><span className="text-suave">{t.titulo}:</span> {t.por_que}</li>)}
      </ul>
    </div>
  )
}

export function PanelBracket({ analisis, cargando, error }: { analisis?: Analisis; cargando: boolean; error?: Error | null }) {
  const [fuente, setFuente] = useState<FuenteBracket>('propio')
  return (
    <Tarjeta className="space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-medium"><Shield className="size-4 text-acento" /> <Concepto termino="bracket" /></h2>
      {cargando && <Cargando texto="Consultando Commander Spellbook y Commander Salt…" />}
      {error && <p className="text-sm text-malo">{error.message}</p>}
      {analisis && <ContenidoBracket analisis={analisis} fuente={fuente} setFuente={setFuente} />}
    </Tarjeta>
  )
}

function ContenidoBracket({ analisis, fuente, setFuente }: {
  analisis: Analisis; fuente: FuenteBracket; setFuente: (f: FuenteBracket) => void
}) {
  const { bracket, fuentes } = analisis
  const sb = fuentes.spellbook
  const mx = fuentes.moxfield
  const cs = fuentes.commander_salt
  const marcadores: Marcador[] = [
    { clave: 'propio', nombre: 'Propio', valor: bracket.bracket, color: 'var(--serie-1)' },
    ...(cs?.bracket_continuo != null ? [{ clave: 'salt', nombre: 'Salt', valor: cs.bracket_continuo, color: 'var(--serie-2)' }] : []),
    ...(mx.estimado ? [{ clave: 'mox', nombre: 'Moxfield', valor: mx.estimado, color: 'var(--serie-3)' }] : []),
    ...(mx.declarado && mx.declarado !== mx.estimado
      ? [{ clave: 'decl', nombre: 'Declarado', valor: mx.declarado, color: 'var(--serie-3)', hueco: true }] : []),
  ]
  return (
    <div className="space-y-3">
      <EscalaBracket marcadores={marcadores} />
      {/* Pestañas con el patrón ARIA: flechas, Inicio y Fin mueven entre fichas. */}
      <div role="tablist" aria-label="Fuentes del bracket" className="grid grid-cols-2 gap-2 xl:grid-cols-4"
           onKeyDown={(e) => {
             const orden: FuenteBracket[] = ['propio', 'salt', 'moxfield', 'spellbook']
             const i = orden.indexOf(fuente)
             const siguiente = e.key === 'ArrowRight' ? orden[(i + 1) % 4] : e.key === 'ArrowLeft' ? orden[(i + 3) % 4]
               : e.key === 'Home' ? orden[0] : e.key === 'End' ? orden[3] : null
             if (siguiente) {
               e.preventDefault()
               setFuente(siguiente)
               document.getElementById(`ficha-${siguiente}`)?.focus()
             }
           }}>
        <FichaFuente clave="propio" activa={fuente === 'propio'} alElegir={() => setFuente('propio')} titulo="Estimado propio"
                     valor={`${bracket.bracket} ${bracket.nombre}`} detalle={`${bracket.razones.length} razón(es)`} />
        <FichaFuente clave="salt" activa={fuente === 'salt'} alElegir={() => setFuente('salt')} titulo="Commander Salt"
                     valor={cs?.bracket ? String(cs.bracket) : '—'}
                     detalle={cs ? `${decimal(cs.bracket_continuo, 2)} · poder ${decimal(cs.poder)}` : 'sin lectura'} />
        <FichaFuente clave="moxfield" activa={fuente === 'moxfield'} alElegir={() => setFuente('moxfield')} titulo="Moxfield"
                     valor={mx.estimado ? String(mx.estimado) : '—'} detalle={mx.declarado ? `declarado ${mx.declarado}` : undefined} />
        <FichaFuente clave="spellbook" activa={fuente === 'spellbook'} alElegir={() => setFuente('spellbook')} titulo="Commander Spellbook"
                     valor={sb ? sb.nombre : '—'} detalle={sb ? `${sb.combos} combo(s)` : 'no respondió'} />
      </div>
      {/* La clave reinicia la animación al cambiar de ficha. */}
      <div key={fuente} id="panel-bracket" role="tabpanel" aria-labelledby={`ficha-${fuente}`} tabIndex={0}
           className="animate-aparecer rounded-lg bg-superficie-2 p-3 text-xs">
        {fuente === 'propio' && (
          <div className="space-y-1.5">
            <ul className="space-y-1">
              {bracket.razones.map((r) => (
                <li key={r.motivo} className="flex gap-1.5"><Insignia>{r.bracket}</Insignia><span className="text-suave">{r.motivo}</span></li>
              ))}
            </ul>
            {bracket.nota && <p className="text-tenue">{bracket.nota}</p>}
            <p className="text-tenue">Reglas de Wizards, versión {bracket.version}.</p>
          </div>
        )}
        {fuente === 'salt' && (cs ? (
          <div className="space-y-2">
            <p className="text-suave">
              Bracket {cs.bracket} ({decimal(cs.bracket_continuo, 2)} en su escala continua) · poder {decimal(cs.poder)} de 10
              {cs.arquetipo ? ` · ${cs.arquetipo}` : ''}
              {cs.enlace && (
                <> · <a href={cs.enlace} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-acento hover:underline">
                  ver en su sitio <ExternalLink className="size-3" /></a></>
              )}
            </p>
            <div className="grid gap-3 md:grid-cols-2">
              <ListaSalt titulo="Lo que lo sube" textos={cs.razones} />
              <div className="space-y-2">
                <ListaSalt titulo="Qué lo llevaría más arriba" textos={cs.subirlo} />
                <ListaSalt titulo="Qué lo bajaría" textos={cs.bajarlo} />
              </div>
            </div>
            {cs.resena && <p className="text-tenue italic">“{cs.resena}”</p>}
          </div>
        ) : <p className="text-suave">Commander Salt lee solo mazos de Moxfield o Archidekt; para este no hay lectura (o no respondió).</p>)}
        {fuente === 'moxfield' && (
          <p className="text-suave">
            {!mx.url ? 'Solo para mazos importados de Moxfield.'
              : mx.estimado || mx.declarado
                ? <>El estimado de Moxfield es {mx.estimado ?? '—'}{mx.declarado ? `; el dueño lo declaró ${mx.declarado}` : ''}.{' '}
                    <a href={mx.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-acento hover:underline">
                      ver el mazo <ExternalLink className="size-3" /></a></>
                : 'Vuelve a importar el mazo para traer su bracket.'}
          </p>
        )}
        {fuente === 'spellbook' && (
          <p className="text-suave">
            {sb ? `Commander Spellbook usa una escala propia (Exhibition, Core, Oddball, Powerful, Spicy, Ruthless): lo lee "${sb.nombre}". `
              + `Encontró ${sb.combos} combo(s) y ${sb.game_changers.length} Game Changer(s); los combos están abajo, en el análisis.`
              : 'Commander Spellbook no respondió.'}
          </p>
        )}
      </div>
    </div>
  )
}

function FilaRol({ rol }: { rol: RolMazo }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <>
      <tr className="border-t border-borde">
        <td className="px-3 py-1.5">
          <button type="button" className="text-left hover:underline" onClick={() => setAbierto(!abierto)}
                  aria-expanded={abierto} disabled={rol.cartas.length === 0}>
            {rol.nombre}
          </button>
        </td>
        <td className="cifra px-3 py-1.5 text-right">{rol.cuenta}</td>
        <td className="cifra px-3 py-1.5 text-right text-suave">{rol.objetivo === null ? '—' : decimal(rol.objetivo)}</td>
        <td className="px-3 py-1.5 text-suave">{rol.rango ?? '—'}</td>
        <td className="px-3 py-1.5">{rol.estado && <Insignia tono={TONO_ESTADO[rol.estado]}>{rol.estado}</Insignia>}</td>
      </tr>
      {abierto && (
        <tr><td colSpan={5} className="px-3 pb-2 text-xs text-suave">{rol.cartas.join(', ')}</td></tr>
      )}
    </>
  )
}

// --- La curva, separada por color, tipo o permanentes --------------------------------------
// Colores de la paleta categórica de la app (`--serie-N`, orden fijo validado para daltonismo):
// cada color de maná va a la ranura de tono más parecido, en el orden de las ranuras para que
// los vecinos del apilado sigan separados. La identidad la llevan la leyenda (con los
// símbolos de maná) y el detalle de cada segmento, nunca el color solo.

type Modo = 'total' | 'color' | 'tipo' | 'permanente' | 'plano'
interface Serie { clave: string; nombre: string; color: string; simbolo?: string }

const SERIES: Record<Exclude<Modo, 'total' | 'plano'>, Serie[]> = {
  color: [
    { clave: 'U', nombre: 'Azul', color: 'var(--serie-1)', simbolo: 'U' },
    { clave: 'R', nombre: 'Rojo', color: 'var(--serie-2)', simbolo: 'R' },
    { clave: 'G', nombre: 'Verde', color: 'var(--serie-3)', simbolo: 'G' },
    { clave: 'W', nombre: 'Blanco', color: 'var(--serie-4)', simbolo: 'W' },
    { clave: 'M', nombre: 'Multicolor', color: 'var(--serie-5)' },
    { clave: 'B', nombre: 'Negro', color: 'var(--serie-7)', simbolo: 'B' },
    { clave: 'C', nombre: 'Incoloro', color: 'var(--tenue)', simbolo: 'C' },
  ],
  tipo: ['Criatura', 'Planeswalker', 'Batalla', 'Artefacto', 'Encantamiento', 'Instantáneo', 'Conjuro', 'Otro']
    .map((t, i) => ({ clave: t, nombre: t, color: `var(--serie-${i + 1})` })),
  permanente: [
    { clave: 'si', nombre: 'Permanentes', color: 'var(--serie-1)' },
    { clave: 'no', nombre: 'No permanentes', color: 'var(--serie-2)' },
  ],
}

function serieDe(carta: CartaCurva, modo: Exclude<Modo, 'total'>): string {
  if (modo === 'tipo') return carta.tipo
  if (modo === 'permanente') return carta.permanente ? 'si' : 'no'
  if (carta.colores.length === 0) return 'C'
  return carta.colores.length > 1 ? 'M' : carta.colores
}

interface Seleccion { valor: number; serie: Serie | null; cartas: CartaCurva[] }

function Curva({ analisis }: { analisis: Analisis }) {
  const [modo, setModo] = useState<Modo>('color')
  const [seleccion, setSeleccion] = useState<Seleccion | null>(null)
  const [tabla, setTabla] = useState(false)
  // Las cartas de la barra en un globo (Fase 3): antes eran una línea de texto bajo el gráfico.
  const globo = useGlobo()
  const series = modo === 'total' || modo === 'plano' ? [{ clave: 'todas', nombre: 'Cartas', color: 'var(--acento)' }] : SERIES[modo]
  const columnas = useMemo(() => Array.from({ length: 8 }, (_, valor) => {
    const deEsta = analisis.curva.cartas.filter((c) => c.valor === valor)
    return {
      valor,
      total: deEsta.reduce((s, c) => s + c.cantidad, 0),
      segmentos: series.map((serie) => {
        const cartas = modo === 'total' ? deEsta : deEsta.filter((c) => serieDe(c, modo) === serie.clave)
        return { serie, cartas, cuenta: cartas.reduce((s, c) => s + c.cantidad, 0) }
      }).filter((s) => s.cuenta > 0),
    }
  }), [analisis.curva.cartas, modo, series])
  const presentes = series.filter((s) => columnas.some((c) => c.segmentos.some((g) => g.serie.clave === s.clave)))
  const maximo = Math.max(1, ...columnas.map((c) => c.total))
  const etiqueta = (v: number) => (v === 7 ? '7+' : String(v))

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-suave">Curva (sin tierras) · promedio {decimal(analisis.curva.promedio, 2)}</p>
        <Segmentado etiqueta="Separar la curva por" valor={modo} alCambiar={(m) => { setModo(m); setSeleccion(null); globo.cerrar() }}
                    opciones={[{ valor: 'color', etiqueta: 'Color' }, { valor: 'tipo', etiqueta: 'Tipo' },
                               { valor: 'permanente', etiqueta: 'Permanentes' }, { valor: 'total', etiqueta: 'Total' },
                               { valor: 'plano', etiqueta: 'Plano' }]} />
      </div>
      {modo === 'plano' && (
        <PlanoDeCartas cartas={analisis.curva.cartas.filter((c) => !c.comandante)
          .map((c) => ({ nombre: c.nombre, valor: c.valor, pips: c.pips, cantidad: c.cantidad }))} />
      )}
      {modo !== 'total' && modo !== 'plano' && (
        <ul className="mb-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-suave" aria-label="Leyenda">
          {presentes.map((s) => (
            <li key={s.clave} className="inline-flex items-center gap-1">
              <span className="inline-block size-2.5 rounded-sm" style={{ background: s.color }} />
              {s.simbolo && <SimboloMana color={s.simbolo} tamano="size-3.5" />}
              {s.nombre}
            </li>
          ))}
        </ul>
      )}
      {modo === 'plano' ? null : tabla ? (
        <table className="w-full text-xs">
          <thead className="text-left text-tenue">
            <tr><th className="py-1">Valor de maná</th>{presentes.map((s) => <th key={s.clave} className="py-1 text-right">{s.nombre}</th>)}</tr>
          </thead>
          <tbody>
            {columnas.map((c) => (
              <tr key={c.valor} className="border-t border-borde">
                <td className="py-1">{etiqueta(c.valor)}</td>
                {presentes.map((s) => (
                  <td key={s.clave} className="cifra py-1 text-right">
                    {c.segmentos.find((g) => g.serie.clave === s.clave)?.cuenta ?? ''}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="flex h-36 items-end gap-1.5" role="img"
             aria-label={columnas.map((c) => `${etiqueta(c.valor)}: ${c.total}`).join(', ')}>
          {columnas.map((c) => (
            <div key={c.valor} className="flex h-full flex-1 flex-col items-center justify-end gap-1">
              <span className="text-xs text-tenue">{c.total || ''}</span>
              {/* De arriba hacia abajo: el último segmento queda en la base. 2px de separación entre segmentos. */}
              <div className="flex w-full flex-col-reverse gap-[2px] transition-[height] duration-500 ease-out motion-reduce:transition-none" style={{ height: `${(c.total / maximo) * 100}px` }}>
                {c.segmentos.map((g, i) => {
                  const elegir = () => setSeleccion({ valor: c.valor, serie: modo === 'total' ? null : g.serie, cartas: g.cartas })
                  const activo = globo.abierto && seleccion?.valor === c.valor && (seleccion.serie?.clave ?? 'todas') === (modo === 'total' ? 'todas' : g.serie.clave)
                  return (
                    <button key={g.serie.clave} type="button"
                            aria-label={`${etiqueta(c.valor)} · ${g.serie.nombre}: ${g.cuenta}`}
                            {...globo.disparador}
                            aria-expanded={activo}
                            onMouseEnter={(e) => { elegir(); globo.disparador.onMouseEnter(e) }}
                            onFocus={(e) => { elegir(); globo.disparador.onFocus(e) }}
                            onClick={(e) => { elegir(); globo.disparador.onClick(e) }}
                            className={clsx('w-full min-h-[3px] outline-offset-1 transition-[filter] hover:brightness-110',
                                            i === c.segmentos.length - 1 && 'rounded-t', activo && 'outline-2 outline-texto')}
                            style={{ flexGrow: g.cuenta, flexBasis: 0, background: g.serie.color }} />
                  )
                })}
              </div>
              <span className="text-xs text-suave">{etiqueta(c.valor)}</span>
            </div>
          ))}
        </div>
      )}
      {/* El plano trae su leyenda, su tabla y su texto: lo de la curva sobra. */}
      {modo !== 'plano' && (
      <div className="mt-2 flex items-start justify-between gap-2">
          <p className="text-xs text-suave">Pasa sobre una barra, o tócala, para ver sus cartas.</p>
          <button type="button" className="shrink-0 text-xs text-acento hover:underline" onClick={() => setTabla(!tabla)}>
            {tabla ? 'Ver gráfico' : 'Ver tabla'}
          </button>
        </div>
      )}
      {/* El globo va en un portal que el lector de pantalla no alcanza con Tab: los nombres se
          anuncian acá al enfocar una barra, como antes de la Fase 3. */}
      <p className="sr-only" aria-live="polite">
        {seleccion && globo.abierto ? `${etiqueta(seleccion.valor)} de maná${seleccion.serie ? `, ${seleccion.serie.nombre}` : ''}: ${seleccion.cartas.map((c) => c.nombre).join(', ')}` : ''}
      </p>
      {seleccion && (
        <Globo control={globo} hoja ancho={anchoDelConjunto(seleccion.cartas.length)}
               titulo={`${etiqueta(seleccion.valor)} de maná${seleccion.serie ? ` · ${seleccion.serie.nombre}` : ''}: ${seleccion.cartas.reduce((s, c) => s + c.cantidad, 0)}`}>
          <p className="mb-2 font-medium text-texto max-sm:hidden">
            {etiqueta(seleccion.valor)} de maná{seleccion.serie ? ` · ${seleccion.serie.nombre}` : ''}
            <span className="cifra font-normal text-tenue"> · {seleccion.cartas.reduce((s, c) => s + c.cantidad, 0)} carta{seleccion.cartas.reduce((s, c) => s + c.cantidad, 0) === 1 ? '' : 's'}</span>
          </p>
          <CartasDelConjunto cartas={seleccion.cartas} />
        </Globo>
      )}
    </div>
  )
}

function Colores({ analisis }: { analisis: Analisis }) {
  if (analisis.identidad === null) {
    return <p className="text-sm text-suave">El mazo no tiene comandante: no se sabe su identidad de color.</p>
  }
  if (analisis.colores.length === 0) {
    return <p className="text-sm text-suave">Comandante incoloro: el mazo no tiene requisitos de color.</p>
  }
  return (
    <div className="space-y-1.5">
      <p className="text-sm text-suave">Lo que piden los costes contra las fuentes (tierras y ramp)</p>
      {analisis.colores.map((c) => (
        <div key={c.color} className="flex items-center gap-2 text-sm">
          <SimboloMana color={c.color} />
          <div className="h-2 flex-1 overflow-hidden rounded bg-superficie-2">
            <div className="h-full bg-acento/70" style={{ width: `${c.porcentaje}%` }} />
          </div>
          <span className="w-56 shrink-0 text-right whitespace-nowrap text-suave">{c.porcentaje}% de los símbolos · {c.fuentes} fuentes</span>
        </div>
      ))}
    </div>
  )
}

export function AnalisisDelMazo({ analisis }: { analisis: Analisis }) {
  const { plantilla } = analisis
  const consistencia = analisis.bracket.consistencia
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Análisis</h2>
      {analisis.sin_catalogo.length > 0 && (
        <Aviso tono="info" titulo={analisis.sin_catalogo.length === 1
          ? '1 carta no está en el catálogo de Scryfall'
          : `${analisis.sin_catalogo.length} cartas no están en el catálogo de Scryfall`}>
          {/* Una lista y no una frase con comas: muchos nombres llevan coma («Kefka, Court Mage»). */}
          No entran al análisis. Revisa cómo están escritas:
          <ul className="mt-1 list-disc pl-5">
            {analisis.sin_catalogo.map((n) => <li key={n}>{n}</li>)}
          </ul>
        </Aviso>
      )}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">
        <Tarjeta className="p-4">
          <p className="mb-2 text-sm text-suave">
            {plantilla.fuente === 'commander_salt'
              ? <>Contra {plantilla.detalle} <span className="text-tenue">(Commander Salt; sus categorías)</span></>
              : <>Contra la {plantilla.detalle}</>}
          </p>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-tenue">
              <tr>
                <th className="px-3 py-1">Rol</th><th className="px-3 py-1 text-right">Este mazo</th>
                <th className="px-3 py-1 text-right">{plantilla.fuente === 'commander_salt' ? 'Promedio' : 'Plantilla'}</th>
                <th className="px-3 py-1">Rango</th><th className="px-3 py-1" />
              </tr>
            </thead>
            <tbody>{plantilla.filas.map((r) => <FilaRol key={r.clave} rol={r} />)}</tbody>
          </table>
        </Tarjeta>
        <Tarjeta className="space-y-5 p-4">
          <Curva analisis={analisis} />
          <Colores analisis={analisis} />
        </Tarjeta>
      </div>
      {analisis.combos.length > 0 && (
        <Tarjeta className="p-4">
          <p className="mb-1 text-sm text-suave">Combos según Commander Spellbook</p>
          <p className="mb-2 text-xs text-tenue">
            Con lo que el mazo roba y busca, tiene algún combo de dos cartas armado al turno 4 en el {porcentaje(consistencia['4'])} de
            las partidas simuladas y al turno 6 en el {porcentaje(consistencia['6'])}.
          </p>
          <ul className="space-y-2 text-sm">
            {analisis.combos.map((c) => (
              <li key={c.cartas.join('+')}>
                <span className="font-medium">{c.cartas.join(' + ')}</span>
                {c.dos_cartas && <Insignia tono="medio" className="ml-2">de dos cartas</Insignia>}
                {c.enlace && <a href={c.enlace} target="_blank" rel="noreferrer" className="ml-2 inline-flex text-acento"><ExternalLink className="size-3.5" /></a>}
                <p className="text-xs text-tenue">{c.produce.slice(0, 3).join(' · ')}</p>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}
    </div>
  )
}
