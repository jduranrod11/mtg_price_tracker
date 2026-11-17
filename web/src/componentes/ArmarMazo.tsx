// Armar un mazo desde cero (F5, `constructor.md`, `armar_mazo.py`): se elige el
// comandante, de quién es la colección, si se compra algo y el bracket; el modelo propone las
// 99 con su porqué. No escribe nada hasta "Guardar como mazo", que pasa la lista por el mismo
// importador de Ajustes (queda en diseño y lo que falta entra a la wishlist).

import { Check, Copy, Hammer, Plus, Save, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { urlImagen } from '../api/cliente'
import { useArmarDesdeCero, useComandantes, useGuardarMazoArmado } from '../api/consultas'
import type { DatoEdhrec, MazoArmadoNuevo } from '../api/tipos'
import { clp } from '../lib/formato'
import { CartaAsomada } from './CartaAsomada'
import { PilaDeCartas, type CartaDePila } from './PilaDeCartas'
import { PlanoDeCartas } from './PlanoDeCartas'
import { Identidad, SimboloMana } from './Mana'
import { Aviso, Boton, Insignia, Segmentado, Tarjeta } from './ui/base'

const BRACKETS = [1, 2, 3, 4, 5]

type Vista = 'visual' | 'plano' | 'lista'

/** La vista de las cartas se recuerda en el navegador (no es configuración del sistema). */
function vistaGuardada(): Vista {
  try {
    const v = localStorage.getItem('armar.vista')
    return v === 'lista' || v === 'plano' ? v : 'visual'
  } catch { return 'visual' }
}

/** Las tierras por el color que dan: monocolor en WUBRG, después las de varios colores, las que no
 *  dan color (utilidad) y las básicas al final (son las que más se repiten). */
function tierrasPorColor(tierras: MazoArmadoNuevo['tierras']) {
  const grupos: { clave: string; nombre: string; simbolo?: string; tierras: MazoArmadoNuevo['tierras'] }[] = []
  const agregar = (clave: string, nombre: string, ts: MazoArmadoNuevo['tierras'], simbolo?: string) => {
    if (ts.length) grupos.push({ clave, nombre, simbolo, tierras: [...ts].sort((a, b) => a.nombre.localeCompare(b.nombre)) })
  }
  const noBasicas = tierras.filter((t) => !t.basica)
  const nombres: Record<string, string> = { W: 'Blancas', U: 'Azules', B: 'Negras', R: 'Rojas', G: 'Verdes' }
  for (const c of 'WUBRG') agregar(c, nombres[c], noBasicas.filter((t) => t.da === c), c)
  agregar('varios', 'De varios colores', noBasicas.filter((t) => t.da.length > 1))
  agregar('incoloras', 'Utilidad', noBasicas.filter((t) => !t.da))
  agregar('basicas', 'Básicas', tierras.filter((t) => t.basica))
  return grupos
}
const claseEntrada = 'h-9 rounded-lg border border-borde bg-superficie px-2 text-sm'

function Edhrec({ dato }: { dato?: DatoEdhrec | null }) {
  if (!dato || dato.inclusion === null) return null
  return (
    <span className="cifra text-xs text-tenue" title="EDHREC: en cuántos mazos de su comandante y bracket va">
      {' · '}EDHREC {Math.round(dato.inclusion * 100)}%
    </span>
  )
}

/** Los hechizos por su tipo principal, como se ordena un mazo en la mesa. */
function porTipo(hechizos: MazoArmadoNuevo['hechizos']) {
  const orden = ['Creature', 'Planeswalker', 'Instant', 'Sorcery', 'Artifact', 'Enchantment', 'Battle']
  const nombres: Record<string, string> = {
    Creature: 'Criaturas', Planeswalker: 'Planeswalkers', Instant: 'Instantáneos', Sorcery: 'Conjuros',
    Artifact: 'Artefactos', Enchantment: 'Encantamientos', Battle: 'Batallas', Otro: 'Otros',
  }
  const grupos = new Map<string, MazoArmadoNuevo['hechizos']>()
  for (const h of hechizos) {
    const clave = orden.find((t) => h.tipo.includes(t)) ?? 'Otro'
    grupos.set(clave, [...(grupos.get(clave) ?? []), h])
  }
  return [...orden, 'Otro'].filter((t) => grupos.has(t)).map((t) => ({ nombre: nombres[t], cartas: grupos.get(t)! }))
}

/** Las cartas de mazo por tipo, como pilas o como lista. */
function cartasDe(h: MazoArmadoNuevo['hechizos'][number], dueno: string): CartaDePila {
  const edh = h.edhrec?.inclusion != null ? ` · EDHREC ${Math.round(h.edhrec.inclusion * 100)}%` : ''
  return {
    nombre: h.nombre, destacada: !h.propia,
    marca: h.propia ? <Check className="size-3 text-bueno" /> : clp(h.precio_clp ?? 0),
    titulo: `${h.nombre}${h.propia ? ` · la tiene ${dueno}` : ` · ${clp(h.precio_clp ?? 0)}`}${edh} · ${h.motivo}`,
  }
}

/** Cuántas de cada valor de maná: barras con su número, la más alta llena la altura. */
const ALTO_BARRAS = 80   // px: la barra más alta; el número y el rótulo van aparte

function Curva({ curva, promedio, sinCurva }: { curva: number[]; promedio: number; sinCurva: boolean }) {
  const mayor = Math.max(...curva, 1)
  return (
    <figure className="space-y-2">
      <figcaption className="flex items-baseline justify-between text-sm">
        <span className="font-medium">Curva</span>
        <span className="cifra text-xs text-suave">promedio {promedio.toFixed(2).replace('.', ',')}{sinCurva && ' · sin topes'}</span>
      </figcaption>
      <div className="flex items-end gap-1.5" role="img"
           aria-label={`Curva: ${curva.map((n, i) => `${n} de valor ${i === 7 ? '7 o más' : i}`).join(', ')}`}>
        {curva.map((n, i) => (
          <div key={i} className="flex flex-1 flex-col items-center gap-1">
            <span className="cifra text-[11px] text-suave">{n || ''}</span>
            <div className="w-full rounded-t-[4px] bg-acento/80"
                 style={{ height: Math.max(Math.round((n / mayor) * ALTO_BARRAS), n ? 2 : 0) }} />
            <span className="cifra text-[11px] text-tenue">{i === 7 ? '7+' : i}</span>
          </div>
        ))}
      </div>
    </figure>
  )
}

/** Un rol contra su cuota: la franja es piso–promedio y la barra lo que lleva. */
const TIPOS_ES: Record<string, string> = {
  Creature: 'criaturas', Artifact: 'artefactos', Enchantment: 'encantam.', Instant: 'instantán.', Sorcery: 'conjuros',
  Planeswalker: 'planesw.',
}

/** El nombre de una cuota: los roles tal cual; los tipos y la tribu del arquetipo, en castellano. */
export function nombreDeCuota(rol: string): string {
  if (rol.startsWith('tipo:')) return TIPOS_ES[rol.slice(5)] ?? rol.slice(5)
  if (rol.startsWith('tribu:')) return rol.slice(6)
  return rol
}

function Roles({ roles }: { roles: MazoArmadoNuevo['roles'] }) {
  const tope = Math.max(...roles.map((r) => Math.max(r.cuenta, r.promedio * 1.6)), 1)
  return (
    <figure className="space-y-2">
      <figcaption className="flex items-baseline justify-between text-sm">
        <span className="font-medium">Roles</span>
        <span className="text-xs text-suave">lleva · piso–promedio</span>
      </figcaption>
      <ul className="space-y-2.5">
        {roles.map((r) => (
          <li key={r.rol} className="grid grid-cols-[4.5rem_1fr_6.5rem] items-center gap-2 text-xs">
            <span className="capitalize text-suave">{nombreDeCuota(r.rol)}</span>
            <span className="relative h-2.5 rounded-full bg-superficie-2" role="img"
                  aria-label={`${nombreDeCuota(r.rol)}: ${r.cuenta}; piso ${r.piso}, promedio ${r.promedio}${r.cuenta < r.piso ? ', bajo el piso' : ''}`}>
              <span className="absolute inset-y-0 rounded-full bg-acento-suave ring-1 ring-acento/30"
                    style={{ left: `${(r.piso / tope) * 100}%`, width: `${((r.promedio - r.piso) / tope) * 100}%` }} />
              <span className={`absolute inset-y-[3px] left-0 rounded-full ${r.cuenta < r.piso ? 'bg-malo' : 'bg-bueno'}`}
                    style={{ width: `${(Math.min(r.cuenta, tope) / tope) * 100}%` }} />
            </span>
            <span className="cifra text-right" aria-hidden>
              <strong className={r.cuenta < r.piso ? 'text-malo' : 'text-texto'}>{r.cuenta}</strong>
              <span className="text-tenue"> · {r.piso}–{r.promedio}</span>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  )
}

function Resultado({ mazo, alPedir, presupuesto, alElegirArquetipo }: {
  mazo: MazoArmadoNuevo; alPedir: (nombre: string) => void; presupuesto: number | null
  alElegirArquetipo: (slug: string) => void
}) {
  const [copiado, setCopiado] = useState(false)
  const [nombre, setNombre] = useState(`${mazo.comandantes[0]} (armado)`)
  const [vista, setVista] = useState<Vista>(vistaGuardada)
  const guardar = useGuardarMazoArmado()
  const grupos = useMemo(() => porTipo(mazo.hechizos), [mazo.hechizos])
  const selector = (mazo.arquetipos?.length ?? 0) > 0 && (
    <SelectorDeArquetipo arquetipos={mazo.arquetipos ?? []} actual={mazo.arquetipo?.slug ?? 'ninguno'}
                         tribu={mazo.arquetipo?.tribu ?? null} alElegir={alElegirArquetipo} />
  )
  // Sin mazo también se ofrece otro arquetipo: el que se eligió puede pedir más cartas de las que hay.
  if (!mazo.ok) return <div className="space-y-3">{selector}<Aviso tono="medio" titulo="Sin mazo">{mazo.motivo}</Aviso></div>
  const comandante = mazo.comandantes[0]
  const propias = mazo.hechizos.filter((h) => h.propia).length
  const total = mazo.hechizos.length
  const cuentaTierras = mazo.tierras.reduce((s, t) => s + t.cantidad, 0)
  const cambiarVista = (v: Vista) => {
    setVista(v)
    try { localStorage.setItem('armar.vista', v) } catch { /* sin almacenamiento: no se recuerda */ }
  }
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(mazo.texto)
      setCopiado(true)
    } catch { /* sin portapapeles: el texto sigue en "Guardar" */ }
  }
  const avisos = [
    mazo.aviso_combos,
    (mazo.combos_evitados ?? 0) > 0
      && `Se evitaron ${mazo.combos_evitados} combo(s) que el bracket ${mazo.bracket_objetivo} no admite (de dos cartas, o tempranos en el 3).`,
    mazo.aviso_arquetipo,
    mazo.juego?.aviso,
    mazo.regimen === 'cedh' && `Bracket 4 casi cEDH: ${comandante} tiene ${mazo.entradas_cedh ?? 0} entradas en torneos de EDHTop16, así que se arma como sus listas: ${cuentaTierras} tierras, más tutores y curva más baja.`,
    mazo.aviso_regimen,
    mazo.sin_curva && 'Con estas cartas no alcanzó para la curva (pocas baratas o muchas caras): se armó sin ella.',
    mazo.fijas_fuera.length > 0 && `No entraron: ${mazo.fijas_fuera.map((f) => `${f.nombre} (${f.motivo})`).join('; ')}.`,
    mazo.game_changers_fuera.length > 0 && `Fuera por el tope de Game Changers: ${mazo.game_changers_fuera.join(', ')}.`,
    presupuesto !== null && mazo.costo_clp > presupuesto
      && 'Con la entrega de cada pedido pasa el presupuesto: el modelo la reparte por carta.',
  ].filter(Boolean) as string[]
  return (
    <div className="animate-aparecer space-y-5">
      {selector}
      {/* Cabecera: el arte del comandante detrás, como en la vista de un mazo. */}
      <div className="relative isolate overflow-hidden rounded-xl border border-borde bg-superficie-2/40 p-4">
        <div aria-hidden className="pointer-events-none absolute inset-y-0 right-0 left-[30%] -z-10">
          <img src={urlImagen(comandante, null, 'art_crop')} alt="" className="arte-portada size-full object-cover object-[center_25%]" />
        </div>
        <div className="flex flex-wrap gap-5">
          <img src={urlImagen(comandante, null, 'normal')} alt={comandante}
               className="aspect-[488/680] w-28 rounded-[4.5%] shadow-[0_10px_30px_rgba(0,0,0,0.45)] sm:w-40" />
          <div className="min-w-[14rem] flex-1 space-y-3">
            <div>
              <p className="flex flex-wrap items-center gap-2">
                <span className="sombra-titulo font-titulo text-2xl leading-tight font-semibold break-words sm:text-3xl">{comandante}</span>
                <Identidad colores={mazo.identidad} />
              </p>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-suave">
                <Insignia>{mazo.cartas} cartas</Insignia>
                <Insignia tono="acento">bracket {mazo.bracket_objetivo}</Insignia>
                {mazo.bracket_estimado && mazo.bracket_estimado.bracket !== mazo.bracket_objetivo && (
                  <Insignia tono="medio" title="Con las reglas de los brackets, sin combos (se ven al guardarlo)">
                    estimado {mazo.bracket_estimado.bracket} {mazo.bracket_estimado.nombre}
                  </Insignia>
                )}
                <span>temas: {mazo.temas.map((t) => t.nombre).join(', ') || 'ninguno claro'}</span>
              </p>
            </div>
            <dl className="grid max-w-xl grid-cols-2 gap-4 sm:grid-cols-3">
              <div>
                <dt className="text-xs text-suave">Ya las tiene {mazo.dueno}</dt>
                <dd className="cifra text-2xl font-semibold">{propias}<span className="text-base text-tenue"> de {total}</span></dd>
              </div>
              {mazo.modo === 'presupuesto' && (
                <div>
                  <dt className="text-xs text-suave">Comprar el resto</dt>
                  <dd className="cifra text-2xl font-semibold">{clp(mazo.costo_clp)}</dd>
                </div>
              )}
              <div>
                <dt className="text-xs text-suave">Tierras</dt>
                <dd className="cifra text-2xl font-semibold">{cuentaTierras}</dd>
              </div>
            </dl>
            {/* Lo propio y lo que hay que comprar, en una barra. */}
            <div className="max-w-xl space-y-1">
              <div className="flex h-2 overflow-hidden rounded-full bg-superficie-2" role="img"
                   aria-label={`${propias} de ${total} hechizos propios`}>
                <span className="bg-bueno" style={{ width: `${(propias / Math.max(total, 1)) * 100}%` }} />
                <span className="bg-acento" style={{ width: `${((total - propias) / Math.max(total, 1)) * 100}%` }} />
              </div>
              <p className="flex gap-4 text-xs text-suave">
                <span><span className="mr-1 inline-block size-2 rounded-full bg-bueno" />de {mazo.dueno}</span>
                <span><span className="mr-1 inline-block size-2 rounded-full bg-acento" />por comprar</span>
                {mazo.edhrec && (
                  <a href={mazo.edhrec.enlace} target="_blank" rel="noreferrer" className="ml-auto text-acento hover:underline"
                     title={mazo.juego?.fuente ? `Señal de juego: ${mazo.juego.fuente}` : 'EDHREC, a la vista'}>
                    EDHREC: {mazo.edhrec.mazos.toLocaleString('es-CL')} mazos en bracket {mazo.edhrec.bracket}
                  </a>
                )}
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1fr_1fr_1.2fr]">
        <Curva curva={mazo.curva} promedio={mazo.curva_promedio} sinCurva={mazo.sin_curva} />
        <Roles roles={mazo.roles} />
        <div className="space-y-3">
          <PedirCarta alPedir={alPedir} />
          {avisos.map((a) => <p key={a} className="text-xs text-medio">{a}</p>)}
          {(mazo.combos?.length ?? 0) > 0 && (
            <div className="text-xs text-suave">
              <p className="font-medium text-texto">Combos completos (Commander Spellbook)</p>
              <ul className="mt-1 space-y-0.5">
                {mazo.combos!.map((c) => (
                  <li key={c.cartas.join('+')}>
                    {c.enlace ? <a href={c.enlace} target="_blank" rel="noreferrer" className="text-acento hover:underline">{c.cartas.join(' + ')}</a>
                      : c.cartas.join(' + ')}
                    {c.produce.length > 0 && <> · {c.produce.join(', ')}</>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-borde pt-4">
        <p className="text-sm text-suave">
          <span className="font-medium text-texto">Las 99</span> · el puntero (o Tab y las flechas) sube cada carta; su porqué, en Lista
        </p>
        <Segmentado etiqueta="Ver las cartas como" valor={vista} alCambiar={cambiarVista}
                    opciones={[{ valor: 'visual', etiqueta: 'Visual' }, { valor: 'plano', etiqueta: 'Plano' }, { valor: 'lista', etiqueta: 'Lista' }]} />
      </div>

      {vista === 'visual' ? (
        <div className="isolate grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] items-start gap-x-4 gap-y-6">
          {grupos.map((g) => (
            <PilaDeCartas key={g.nombre} titulo={<>{g.nombre} <span className="cifra text-tenue">({g.cartas.length})</span></>}
                          cartas={g.cartas.map((h) => cartasDe(h, mazo.dueno))} />
          ))}
          {/* Las tierras, el tipo con más cartas, a todo el ancho y por el color que dan. */}
          <section className="col-span-full space-y-2">
            <h3 className="text-sm font-medium">Tierras <span className="cifra text-tenue">({cuentaTierras})</span></h3>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] items-start gap-x-4 gap-y-6">
              {tierrasPorColor(mazo.tierras).map((g) => (
                <PilaDeCartas key={g.clave} encabezado="h4"
                              titulo={<span className="inline-flex items-center gap-1 text-suave">
                                {g.simbolo && <SimboloMana color={g.simbolo} tamano="size-3.5" />}{g.nombre}{' '}
                                <span className="cifra text-tenue">({g.tierras.reduce((s, t) => s + t.cantidad, 0)})</span>
                              </span>}
                              cartas={g.tierras.map((t) => ({ nombre: t.nombre, cantidad: t.cantidad, destacada: !t.propia,
                                                               titulo: `${t.nombre} · ${t.propia ? t.motivo : `${clp(t.precio_clp ?? 0)} · ${t.motivo}`}` }))} />
              ))}
            </div>
          </section>
        </div>
      ) : vista === 'plano' ? (
        <PlanoDeCartas cartas={mazo.hechizos.map((h) => ({ nombre: h.nombre, valor: h.valor,
                                                           pips: h.pips, destacada: !h.propia }))} />
      ) : (
        <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-4">
          {grupos.map((g) => (
            <div key={g.nombre}>
              <p className="mb-1 text-sm font-medium">{g.nombre} ({g.cartas.length})</p>
              <ul className="space-y-0.5 text-sm">
                {g.cartas.map((h) => (
                  <li key={h.nombre} title={h.motivo}>
                    <CartaAsomada nombre={h.nombre} enfocable={false} />
                    {h.propia ? <Check className="ml-1 inline size-3.5 text-bueno" aria-label={`la tiene ${mazo.dueno}`} />
                      : <span className="cifra ml-1 text-xs text-suave">{clp(h.precio_clp ?? 0)}</span>}
                    <Edhrec dato={h.edhrec} />
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <div>
            <p className="mb-1 text-sm font-medium">Tierras ({cuentaTierras})</p>
            <ul className="space-y-0.5 text-sm">
              {mazo.tierras.map((t) => (
                <li key={t.nombre} title={t.motivo}>
                  {t.cantidad > 1 && <span className="cifra mr-1">{t.cantidad}</span>}
                  {t.basica ? t.nombre : <CartaAsomada nombre={t.nombre} enfocable={false} />}
                  {!t.propia && <span className="cifra ml-1 text-xs text-suave">{clp(t.precio_clp ?? 0)}</span>}
                  <Edhrec dato={t.edhrec} />
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Guardar, siempre a mano al bajar por las pilas. */}
      <div className="-mx-4 -mb-4 flex flex-wrap items-end gap-3 border-t border-borde bg-superficie/95 px-4 py-3 backdrop-blur lg:sticky lg:bottom-0 lg:z-30">
        <Boton tamano="sm" icono={copiado ? <Check className="size-4" /> : <Copy className="size-4" />} onClick={copiar}>
          {copiado ? 'Lista copiada' : 'Copiar lista'}
        </Boton>
        <label className="text-xs text-tenue">
          Nombre del mazo
          <input value={nombre} onChange={(e) => setNombre(e.target.value)} className={`${claseEntrada} mt-1 block w-72 max-w-full`} />
        </label>
        <Boton tamano="sm" variante="primario" icono={<Save className="size-4" />} cargando={guardar.isPending}
               disabled={!nombre.trim() || guardar.isSuccess}
               onClick={() => guardar.mutate({ texto: mazo.texto, nombre: nombre.trim(), dueno: mazo.dueno })}>
          Guardar como mazo de {mazo.dueno}
        </Boton>
        {guardar.isSuccess && <span className="text-sm text-bueno">Guardado en diseño. <Link to="/mazos" className="underline">Verlo en la lista</Link>; lo que falta ya está en la wishlist.</span>}
        {guardar.error && <span className="text-sm text-malo">{guardar.error.message}</span>}
      </div>
    </div>
  )
}

/** Una carta que el usuario quiere sí o sí: se vuelve a armar con ella. */
function PedirCarta({ alPedir }: { alPedir: (nombre: string) => void }) {
  const [carta, setCarta] = useState('')
  return (
    <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); if (carta.trim()) { alPedir(carta.trim()); setCarta('') } }}>
      <span className="text-suave">¿Falta alguna?</span>
      <input value={carta} onChange={(e) => setCarta(e.target.value)} placeholder="Zulaport Cutthroat"
             aria-label="Carta que quieres en el mazo" className={`${claseEntrada} w-64`} />
      <Boton tamano="sm" type="submit" icono={<Plus className="size-4" />} disabled={!carta.trim()}>Agregarla y volver a armar</Boton>
    </form>
  )
}

/** El arquetipo con que se arma: los de EDHREC para el comandante, con cuántos mazos lo juegan. El
 *  mazo sale con la forma del mazo promedio de ese comandante en ese arquetipo. */
export function SelectorDeArquetipo({ arquetipos, actual, tribu, alElegir }: {
  arquetipos: { slug: string; nombre: string; mazos: number }[]; actual: string; tribu: string | null
  alElegir: (slug: string) => void
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label className="text-xs text-tenue">
        Arquetipo
        <select value={actual} onChange={(e) => alElegir(e.target.value)} aria-label="Arquetipo"
                className={`${claseEntrada} mt-1 block`}>
          {arquetipos.map((a) => (
            <option key={a.slug} value={a.slug}>{a.nombre} · {a.mazos.toLocaleString('es-CL')} mazos</option>
          ))}
          <option value="ninguno">Sin arquetipo (plantilla del bracket)</option>
        </select>
      </label>
      {tribu && <span className="mt-4 text-xs text-suave">Tribu: {tribu}. El mazo pide una densidad mínima de la tribu.</span>}
    </div>
  )
}

export function ArmarMazo({ duenos, alCerrar }: { duenos: string[]; alCerrar: () => void }) {
  const [comandante, setComandante] = useState('')
  const [dueno, setDueno] = useState(duenos.includes('Pepe') ? 'Pepe' : duenos[0] ?? 'Pepe')
  const [modo, setModo] = useState<'coleccion' | 'presupuesto'>('coleccion')
  const [presupuesto, setPresupuesto] = useState(50000)
  const [bracket, setBracket] = useState(3)
  const [fijas, setFijas] = useState<string[]>([])
  const [arquetipo, setArquetipo] = useState<string | null>(null)
  const sugerencias = useComandantes(comandante)
  const armar = useArmarDesdeCero()
  const pedir = (extra: string[] = fijas, tipo: string | null = arquetipo) => armar.mutate({
    comandante: comandante.trim(), dueno, bracket_objetivo: bracket,
    presupuesto_clp: modo === 'presupuesto' ? presupuesto : null, fijas: extra, arquetipo: tipo,
  })
  return (
    <Tarjeta className="space-y-4 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><Hammer className="size-4 text-acento" /> Armar un mazo</h2>
          <p className="text-sm text-suave">Las 99 para un comandante, con lo que ya tienes o con un presupuesto. No se guarda hasta que lo pidas.</p>
        </div>
        <button type="button" onClick={alCerrar} aria-label="Cerrar" className="rounded-lg p-1 text-suave hover:bg-superficie-2"><X className="size-4" /></button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-tenue">
          Comandante
          <input value={comandante} onChange={(e) => setComandante(e.target.value)} list="comandantes-armar"
                 placeholder="K'rrik, Teysa Karlov…" aria-label="Comandante" className={`${claseEntrada} mt-1 block w-72`} />
          <datalist id="comandantes-armar">
            {(sugerencias.data?.comandantes ?? []).map((c) => <option key={c} value={c} />)}
          </datalist>
        </label>
        <label className="text-xs text-tenue">
          Colección de
          <select value={dueno} onChange={(e) => setDueno(e.target.value)} aria-label="Dueño" className={`${claseEntrada} mt-1 block`}>
            {(duenos.length ? duenos : ['Pepe']).map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
        <Segmentado etiqueta="Con qué cartas" valor={modo} alCambiar={setModo}
                    opciones={[{ valor: 'coleccion', etiqueta: 'Solo mi colección' }, { valor: 'presupuesto', etiqueta: 'Con presupuesto' }]} />
        {modo === 'presupuesto' && (
          <label className="text-xs text-tenue">
            Presupuesto (CLP)
            <input type="number" min={1000} step={5000} value={presupuesto} onChange={(e) => setPresupuesto(Number(e.target.value))}
                   aria-label="Presupuesto" className={`${claseEntrada} cifra mt-1 block w-32`} />
          </label>
        )}
        <label className="text-xs text-tenue">
          Bracket
          <select value={bracket} onChange={(e) => setBracket(Number(e.target.value))} aria-label="Bracket objetivo"
                  className={`${claseEntrada} mt-1 block`}>
            {BRACKETS.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </label>
        <Boton variante="primario" icono={<Hammer className="size-4" />} cargando={armar.isPending}
               disabled={!comandante.trim()} onClick={() => { setArquetipo(null); pedir(fijas, null) }}>
          Armar
        </Boton>
      </div>
      {fijas.length > 0 && (
        <p className="text-xs text-suave">
          Pedidas: {fijas.join(', ')}
          <button type="button" className="ml-2 text-acento hover:underline" onClick={() => { setFijas([]); pedir([]) }}>soltarlas</button>
        </p>
      )}
      {armar.isPending && <p className="text-sm text-suave">Armando: unos segundos con tu colección, unos más con presupuesto (cotiza cada carta).</p>}
      {armar.error && <Aviso tono="malo" titulo="No se pudo armar">{armar.error.message}</Aviso>}
      {armar.data && !armar.isPending && (
        <Resultado mazo={armar.data} presupuesto={modo === 'presupuesto' ? presupuesto : null}
                   alPedir={(n) => { const nuevas = [...new Set([...fijas, n])]; setFijas(nuevas); pedir(nuevas) }}
                   alElegirArquetipo={(slug) => { setArquetipo(slug); pedir(fijas, slug) }} />
      )}
    </Tarjeta>
  )
}
