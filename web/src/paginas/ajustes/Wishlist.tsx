// La wishlist: lo que el pipeline sale a buscar. Una carta puede estar en varios
// mazos, de varias personas (2026-11-08), y se busca mientras a alguien le
// falte. "Ya la tengo" es de cada persona: marcar tu copia no apaga la que
// necesita el mazo de un amigo. El interruptor de la carta es "no seguirla",
// para todos. Nada se borra: el historial de precios queda.

import { Check, Download, Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import { useMemo, useState, type FormEvent } from 'react'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Boton, Insignia, Interruptor, PanelLateral, Segmentado } from '../../componentes/ui/base'
import { Bloque, Resultado, claseEntrada } from './comun'

interface MazoDeCarta {
  mazo: string
  dueno: string
  // false: "salió del mazo" al volver a importarlo.
  en_mazo: boolean
  mazo_activo: boolean
  // El mazo la pide hoy: está en él, el mazo está encendido y a su dueño le falta.
  pendiente: boolean
}

interface FilaWishlist {
  id: number
  carta_nombre: string
  tipo: 'carta' | 'token'
  // Los mazos que la piden, en una línea.
  mazo: string
  mazos: MazoDeCarta[]
  // Quiénes ya la tienen.
  la_tienen: string[]
  generado_por: string
  // Seguirla o no, para todos.
  activa: boolean
  // Si de verdad se busca: activa y pendiente para alguien (o sin mazos).
  buscada: boolean
  ficha: string | null
}

interface EstadoMazo {
  id: number
  nombre: string
  dueno: string
  activo: boolean
  fuente_url: string | null
  cartas: number
  pendientes: number
  salieron: number
}

interface DatosWishlist {
  cartas: FilaWishlist[]
  mazos: string[]
  estado_mazos: EstadoMazo[]
  duenos: string[]
  activas: number
  compartidas: number
}

interface ResultadoImportacion {
  mazo: string
  dueno: string
  sincronizado: boolean
  agregadas: string[]
  ya_estaban: string[]
  omitidas: string[]
  salieron: string[]
  volvieron: string[]
  apagadas: string[]
  reactivadas?: string[]
  compartidas: string[]
}

const TOKENS = '__tokens__'

// A quiénes les falta la carta todavía.
export const lesFalta = (c: FilaWishlist) => [...new Set(c.mazos.filter((m) => m.pendiente).map((m) => m.dueno))]
// Las personas con la carta en algún mazo: a cada una se le puede marcar "la tiene".
const duenosDe = (c: FilaWishlist) => [...new Set(c.mazos.filter((m) => m.en_mazo).map((m) => m.dueno))]

function Personas({ duenos, id }: { duenos: string[]; id: string }) {
  return <datalist id={id}>{duenos.map((d) => <option key={d} value={d} />)}</datalist>
}

function Alta({ mazos, duenos }: { mazos: string[]; duenos: string[] }) {
  const [tipo, setTipo] = useState<'carta' | 'token'>('carta')
  const [nombre, setNombre] = useState('')
  const [mazo, setMazo] = useState('')
  const [dueno, setDueno] = useState('')
  const [origen, setOrigen] = useState('')
  const escribir = useEscribirAjuste<{ nombre: string; ya_estaba: boolean; buscada: boolean; mazo_apagado: boolean }>()

  const enviar = (e: FormEvent) => {
    e.preventDefault()
    escribir.mutate(
      {
        metodo: 'POST', ruta: 'wishlist',
        cuerpo: {
          nombre, tipo, mazo: tipo === 'carta' ? mazo : null, dueno: tipo === 'carta' && dueno ? dueno : null,
          generado_por: tipo === 'token' ? origen : null,
        },
      },
      { onSuccess: () => { setNombre(''); setOrigen('') } },
    )
  }
  const d = escribir.data
  const exito = d
    ? d.mazo_apagado
      ? `${d.nombre} quedó en el mazo, pero el mazo está apagado: no se busca hasta que lo enciendas.`
      : !d.buscada
        ? `${d.nombre} quedó en el mazo, pero su dueño ya la tiene: no se busca.`
        : d.ya_estaba
          ? `${d.nombre} ya estaba: ahora también está en ese mazo.`
          : `${d.nombre} agregada. Entra en la próxima corrida.`
    : null

  return (
    <form onSubmit={enviar} className="space-y-2 rounded-lg border border-borde bg-superficie-2 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmentado
          etiqueta="Tipo" valor={tipo} alCambiar={setTipo}
          opciones={[{ valor: 'carta', etiqueta: 'Carta' }, { valor: 'token', etiqueta: 'Token o emblema' }]}
        />
        <input
          value={nombre} onChange={(e) => setNombre(e.target.value)} required aria-label="Nombre"
          placeholder={tipo === 'carta' ? 'Nombre exacto, como en Scryfall (Malakir Rebirth // Malakir Mire)' : 'Bird · Elephant // Zombie · Ral, Crackling Wit Emblem'}
          className={`${claseEntrada} min-w-[260px] flex-1`}
        />
        {tipo === 'carta' ? (
          <>
            <input
              value={mazo} onChange={(e) => setMazo(e.target.value)} list="mazos-conocidos" aria-label="Mazo"
              placeholder="Mazo (elige o escribe uno nuevo)" className={`${claseEntrada} w-56`}
            />
            <datalist id="mazos-conocidos">{mazos.map((m) => <option key={m} value={m} />)}</datalist>
            <input
              value={dueno} onChange={(e) => setDueno(e.target.value)} list="duenos-alta" aria-label="Dueño"
              placeholder="Dueño de un mazo nuevo (Pepe)" className={`${claseEntrada} w-44`} disabled={!mazo.trim()}
            />
            <Personas duenos={duenos} id="duenos-alta" />
          </>
        ) : (
          <input
            value={origen} onChange={(e) => setOrigen(e.target.value)} aria-label="Generado por"
            placeholder="Generado por (Swan Song)" className={`${claseEntrada} w-64`}
          />
        )}
        <Boton type="submit" variante="primario" icono={<Plus className="size-4" />} cargando={escribir.isPending} disabled={!nombre.trim()}>
          Agregar
        </Boton>
      </div>
      <Resultado error={escribir.error} exito={exito} />
    </form>
  )
}

interface VistaMazo {
  id: string
  nombre: string
  fuente: string
  secciones: { clave: string; etiqueta: string; por_defecto: boolean; cartas: { nombre: string; cantidad: number }[] }[]
}

/** Para un amigo (`cuentas.md`): su mazo y nada de la wishlist común. */
function resumenParaAmigo(r: ResultadoImportacion): string {
  // El servidor deja en `agregadas` solo las cartas nuevas en su mazo (`recortar_importacion`).
  const cambios = r.sincronizado
    ? `${r.agregadas.length} nueva(s) en el mazo` + (r.salieron.length ? `, ${r.salieron.length} salieron` : '')
    : `${r.agregadas.length} carta(s)`
  return `${r.mazo} ${r.sincronizado ? 'actualizado' : 'importado'}: ${cambios}. `
    + 'Las que te falten se buscan en las tiendas desde la próxima actualización diaria.'
}

function resumenImportacion(r: ResultadoImportacion): string {
  const partes = [
    `${r.mazo} (${r.dueno}) ${r.sincronizado ? 'sincronizado' : 'importado'}: ${r.agregadas.length} nueva(s) en la wishlist`,
    `${r.ya_estaban.length} ya estaban (ahora también en este mazo)`,
  ]
  if (r.salieron.length) partes.push(`${r.salieron.length} salieron del mazo`)
  if (r.volvieron.length) partes.push(`${r.volvieron.length} volvieron`)
  if (r.omitidas.length) partes.push(`${r.omitidas.length} básica(s) omitida(s)`)
  return partes.join(', ') + '.'
}

/** Cargar un mazo de Moxfield o Archidekt (o pegado). Con `duenoFijo` (un amigo, `cuentas.md`) no se
 * pregunta de quién es: el servidor lo importa a su nombre de todos modos. */
export function ImportarMazo({ abierto, alCerrar, duenos, duenoFijo }: {
  abierto: boolean; alCerrar: () => void; duenos: string[]; duenoFijo?: string | null
}) {
  const [url, setUrl] = useState('')
  const [texto, setTexto] = useState('')
  const [nombre, setNombre] = useState('')
  const [elegidas, setElegidas] = useState<string[]>([])
  const [nombreMazo, setNombreMazo] = useState('')
  const [dueno, setDueno] = useState('')
  const cargar = useEscribirAjuste<VistaMazo>()
  const importar = useEscribirAjuste<ResultadoImportacion>()
  const vista = cargar.data
  const r = importar.data

  const alCargar = () =>
    cargar.mutate(
      { metodo: 'POST', ruta: 'mazos', cuerpo: { url: url || null, texto: texto || null, nombre } },
      {
        onSuccess: (v) => {
          setElegidas(v.secciones.filter((s) => s.por_defecto && s.cartas.length).map((s) => s.clave))
          setNombreMazo(v.nombre)
        },
      },
    )
  const total = vista?.secciones.filter((s) => elegidas.includes(s.clave)).reduce((n, s) => n + s.cartas.length, 0) ?? 0

  return (
    <PanelLateral abierto={abierto} alCerrar={alCerrar} titulo={<h2 className="text-lg font-semibold">Importar un mazo completo</h2>}>
      <div className="space-y-3 text-sm">
        <p className="text-suave">
          Pega el enlace público de <strong>Moxfield</strong> o <strong>Archidekt</strong>, o la lista exportada
          (<code>1 Sol Ring</code>, con encabezados <code>Sideboard</code> / <code>Maybeboard</code> opcionales). Las tierras
          básicas no se importan.{' '}
          {duenoFijo
            ? 'Volver a importar el mismo enlace actualiza el mazo.'
            : 'Una carta que ya estaba queda también en este mazo, y volver a importar el mismo enlace lo sincroniza: lo que salió queda marcado, no se borra.'}
        </p>
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://moxfield.com/decks/…" aria-label="Enlace del mazo" className={`${claseEntrada} w-full`} />
        <textarea
          value={texto} onChange={(e) => setTexto(e.target.value)} rows={6} aria-label="Lista del mazo"
          placeholder={'Commander\n1 Frodo, Adventurous Hobbit\nDeck\n1 Sol Ring'}
          className="w-full rounded-lg border border-borde bg-superficie p-3 font-mono text-xs outline-none focus:border-acento"
        />
        <input value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder="Nombre del mazo (si pegas la lista)" className={`${claseEntrada} w-full`} />
        <Boton icono={<Download className="size-4" />} cargando={cargar.isPending} disabled={!url.trim() && !texto.trim()} onClick={alCargar}>
          Cargar mazo
        </Boton>
        <Resultado error={cargar.error} />

        {vista && (
          <div className="space-y-3 border-t border-borde pt-3">
            <p><strong>{vista.nombre}</strong> · {vista.fuente}</p>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="block">
                <span className="text-xs text-tenue">Guardar con el mazo</span>
                <input value={nombreMazo} onChange={(e) => setNombreMazo(e.target.value)} className={`${claseEntrada} w-full`} />
              </label>
              {!duenoFijo && <label className="block">
                <span className="text-xs text-tenue">De quién es</span>
                <input
                  value={dueno} onChange={(e) => setDueno(e.target.value)} list="duenos-importar" placeholder="Pepe"
                  aria-label="Dueño del mazo" className={`${claseEntrada} w-full`}
                />
                <Personas duenos={duenos} id="duenos-importar" />
              </label>}
            </div>
            <div className="flex flex-wrap gap-3">
              {vista.secciones.map((s) => (
                <label key={s.clave} className="flex items-center gap-2">
                  <input
                    type="checkbox" disabled={!s.cartas.length} checked={elegidas.includes(s.clave)}
                    onChange={(e) => setElegidas(e.target.checked ? [...elegidas, s.clave] : elegidas.filter((c) => c !== s.clave))}
                    className="accent-[var(--acento)]"
                  />
                  {s.etiqueta} ({s.cartas.length})
                </label>
              ))}
            </div>
            <ul className="max-h-56 overflow-y-auto rounded-lg border border-borde p-2 text-xs">
              {vista.secciones.filter((s) => elegidas.includes(s.clave)).flatMap((s) =>
                s.cartas.map((c) => <li key={`${s.clave}-${c.nombre}`} className="py-0.5">{c.cantidad} {c.nombre} <span className="text-tenue">· {s.etiqueta}</span></li>),
              )}
            </ul>
            <Boton
              variante="primario" cargando={importar.isPending} disabled={!total || !nombreMazo.trim()}
              onClick={() => importar.mutate({
                metodo: 'POST', ruta: `mazos/${vista.id}/importar`,
                cuerpo: { secciones: elegidas, nombre_mazo: nombreMazo, dueno: duenoFijo ?? (dueno.trim() || null) },
              })}
            >
              {duenoFijo ? `Importar ${total} cartas` : `Agregar ${total} cartas a la wishlist`}
            </Boton>
            <Resultado error={importar.error} exito={r && (duenoFijo ? resumenParaAmigo(r) : resumenImportacion(r))} />
            {!duenoFijo && r && r.compartidas.length > 0 && (
              <div className="rounded-lg border border-medio/30 bg-medio-suave p-2 text-xs">
                <p className="font-medium">También le faltan a otra persona ({r.compartidas.length}): hay que comprar una por cada una, o avisar.</p>
                <p className="mt-1 text-suave">{r.compartidas.join(' · ')}</p>
              </div>
            )}
            {!duenoFijo && r && (r.reactivadas?.length ?? 0) > 0 && (
              <p className="text-xs text-suave">
                Vuelven a buscarse (las había apagado un mazo borrado): {r.reactivadas?.join(' · ')}
              </p>
            )}
            {!duenoFijo && r && r.apagadas.length > 0 && (
              <p className="text-xs text-suave">
                Apagadas para todos (no se buscan aunque este mazo las pida): {r.apagadas.join(' · ')}
              </p>
            )}
          </div>
        )}
      </div>
    </PanelLateral>
  )
}

// Una fila de la lista de mazos: su interruptor, su dueño (editable) y borrarlo.
// Borrar pide confirmación ahí mismo: no se deshace, y las cartas que solo
// estaban en ese mazo quedan sin seguir (no se borran ni pierden su historial).
function FilaMazo({ mazo: m, duenos }: { mazo: EstadoMazo; duenos: string[] }) {
  const escribir = useEscribirAjuste()
  const borrar = useEscribirAjuste<{ mazo: string; cartas: number; sin_mazo: string[] }>()
  const [editando, setEditando] = useState(false)
  const [dueno, setDueno] = useState(m.dueno)
  const [confirmando, setConfirmando] = useState(false)
  const ocupado = escribir.isPending || borrar.isPending
  const idLista = `duenos-mazo-${m.id}`

  const guardarDueno = (e: FormEvent) => {
    e.preventDefault()
    if (!dueno.trim() || dueno.trim() === m.dueno) { setEditando(false); return }
    escribir.mutate(
      { metodo: 'PATCH', ruta: 'wishlist/mazos', cuerpo: { mazo: m.nombre, dueno: dueno.trim() } },
      { onSuccess: () => setEditando(false) },
    )
  }

  return (
    <li className="border-b border-borde/60 py-1.5 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="min-w-0 flex-1">
          <span className={m.activo ? 'block truncate' : 'block truncate text-tenue'}>
            {m.nombre}{!editando && <span className="text-xs text-tenue"> · {m.dueno}</span>}
          </span>
          {editando ? (
            <form onSubmit={guardarDueno} className="mt-1 flex items-center gap-1">
              <input
                value={dueno} onChange={(e) => setDueno(e.target.value)} list={idLista} autoFocus
                aria-label={`Dueño del mazo ${m.nombre}`} className={`${claseEntrada} h-7 w-36 text-xs`}
              />
              <Personas duenos={duenos} id={idLista} />
              <button type="submit" disabled={ocupado} aria-label="Guardar dueño" className="rounded p-1 text-bueno hover:bg-superficie-2">
                <Check className="size-4" />
              </button>
              <button type="button" onClick={() => { setEditando(false); setDueno(m.dueno) }} aria-label="Cancelar" className="rounded p-1 text-tenue hover:bg-superficie-2">
                <X className="size-4" />
              </button>
            </form>
          ) : (
            <span className="text-xs text-tenue">
              {m.pendientes === m.cartas ? `${m.cartas} cartas` : `le faltan ${m.pendientes} de ${m.cartas}`}
              {m.salieron > 0 && ` · ${m.salieron} salieron`}
            </span>
          )}
        </span>
        {!editando && !confirmando && (
          <>
            <button
              type="button" onClick={() => setEditando(true)} disabled={ocupado}
              aria-label={`Cambiar el dueño del mazo ${m.nombre}`} title="Cambiar el dueño"
              className="rounded p-1 text-tenue hover:bg-superficie-2 hover:text-texto"
            >
              <Pencil className="size-4" />
            </button>
            <button
              type="button" onClick={() => setConfirmando(true)} disabled={ocupado}
              aria-label={`Borrar el mazo ${m.nombre}`} title="Borrar el mazo"
              className="rounded p-1 text-tenue hover:bg-malo-suave hover:text-malo"
            >
              <Trash2 className="size-4" />
            </button>
          </>
        )}
        <Interruptor
          activo={m.activo} etiqueta={`${m.activo ? 'Apagar' : 'Encender'} el mazo ${m.nombre}`}
          deshabilitado={ocupado}
          alCambiar={(activo) => escribir.mutate({ metodo: 'PATCH', ruta: 'wishlist/mazos', cuerpo: { mazo: m.nombre, activo } })}
        />
      </div>
      {confirmando && (
        <div className="mt-1.5 rounded-lg border border-malo/30 bg-malo-suave p-2 text-xs">
          <p>
            ¿Borrar <strong>{m.nombre}</strong>? Sale su lista de cartas; las que solo estaban en este mazo quedan sin
            seguir (no se borran ni pierden su historial). Lo que cada persona ya tiene se mantiene.
          </p>
          <div className="mt-1.5 flex gap-2">
            <Boton
              variante="peligro" tamano="sm" icono={<Trash2 className="size-4" />} cargando={borrar.isPending}
              onClick={() => borrar.mutate({ metodo: 'DELETE', ruta: `wishlist/mazos/${m.id}` })}
            >
              Borrar el mazo
            </Boton>
            <Boton tamano="sm" variante="fantasma" onClick={() => setConfirmando(false)} disabled={borrar.isPending}>
              Cancelar
            </Boton>
          </div>
        </div>
      )}
      <Resultado error={escribir.error ?? borrar.error} />
    </li>
  )
}

// Un interruptor por mazo: la forma de sacar (o devolver) un conjunto de cartas
// de las corridas y del carrito con un clic. Encenderlo devuelve cada carta a
// como estaba: la que su dueño ya tiene sigue sin pedirse.
export function Mazos({ mazos, duenos = [] }: { mazos: EstadoMazo[]; duenos?: string[] }) {
  if (!mazos.length) return null
  const encendidos = mazos.filter((m) => m.activo).length
  return (
    <section className="mt-3 rounded-lg border border-borde p-3" aria-label="Mazos">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">Mazos</h3>
        <span className="text-sm text-suave">{encendidos} de {mazos.length} encendidos</span>
      </div>
      <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
        {mazos.map((m) => <FilaMazo key={m.id} mazo={m} duenos={duenos} />)}
      </ul>
    </section>
  )
}

// Los mazos de la carta y, por persona, si ya la tiene: el "ya la compré" de cada uno.
function MazosDeCarta({ carta, alMarcar, ocupado }: {
  carta: FilaWishlist; alMarcar: (dueno: string, laTiene: boolean) => void; ocupado: boolean
}) {
  if (!carta.mazos.length) return <span className="text-suave">{carta.generado_por || '—'}</span>
  return (
    <div className="space-y-1">
      <p className="text-suave">
        {carta.mazos.map((m, i) => (
          <span key={m.mazo} className={m.pendiente ? '' : 'text-tenue'} title={
            !m.en_mazo ? 'Salió del mazo al volver a importarlo' : !m.mazo_activo ? 'El mazo está apagado' : m.pendiente ? `A ${m.dueno} le falta` : `${m.dueno} ya la tiene`
          }>
            {i > 0 && ' · '}
            <span className={m.en_mazo ? '' : 'line-through'}>{m.mazo}</span>
            <span className="text-xs text-tenue"> ({m.dueno})</span>
          </span>
        ))}
      </p>
      <div className="flex flex-wrap gap-1">
        {duenosDe(carta).map((d) => {
          const laTiene = carta.la_tienen.includes(d)
          return (
            <button
              key={d} type="button" disabled={ocupado} aria-pressed={laTiene}
              onClick={() => alMarcar(d, !laTiene)}
              title={laTiene ? `Marcar que a ${d} le falta` : `Marcar que ${d} ya la tiene`}
              className={laTiene
                ? 'rounded-md bg-bueno-suave px-1.5 py-0.5 text-xs font-medium text-bueno'
                : 'rounded-md border border-borde px-1.5 py-0.5 text-xs text-suave hover:border-acento'}
            >
              {d}: {laTiene ? 'la tiene' : 'le falta'}
            </button>
          )
        })}
      </div>
    </div>
  )
}

export function Wishlist() {
  const { data } = useAjuste<DatosWishlist>('wishlist')
  const escribir = useEscribirAjuste()
  const [busqueda, setBusqueda] = useState('')
  const [mazo, setMazo] = useState('')
  const [persona, setPersona] = useState('')
  const [estado, setEstado] = useState<'todas' | 'activas' | 'inactivas'>('todas')
  const [importando, setImportando] = useState(false)

  const visibles = useMemo(() => {
    const texto = busqueda.trim().toLowerCase()
    return (data?.cartas ?? []).filter((c) =>
      (!texto || [c.carta_nombre, c.mazo, c.generado_por, ...c.mazos.map((m) => m.mazo)].some((v) => v.toLowerCase().includes(texto))) &&
      (!mazo || (mazo === TOKENS ? c.tipo === 'token' : c.mazos.some((m) => m.mazo === mazo))) &&
      (!persona || lesFalta(c).includes(persona)) &&
      (estado === 'todas' || c.buscada === (estado === 'activas')),
    )
  }, [data, busqueda, mazo, persona, estado])

  const marcar = (c: FilaWishlist, dueno: string, laTiene: boolean) =>
    escribir.mutate({ metodo: 'PUT', ruta: `wishlist/${c.id}/coleccion`, cuerpo: { dueno, la_tiene: laTiene } })

  return (
    <Bloque
      titulo="Wishlist"
      descripcion="Lo que el pipeline sale a buscar. Una carta puede estar en mazos de varias personas y se busca mientras a alguien le falte: marca «la tiene» a quien ya la compró y deja de pedirse por sus mazos, pero no por los de los demás. El interruptor de la carta la deja de seguir para todos; su historial de precios queda. Apagar un mazo saca todas sus cartas de una vez."
      accion={<Boton icono={<Download className="size-4" />} onClick={() => setImportando(true)}>Importar un mazo</Boton>}
    >
      {data && <Alta mazos={data.mazos} duenos={data.duenos} />}
      {data && <Mazos mazos={data.estado_mazos} duenos={data.duenos} />}
      <div className="my-3 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" />
          <input value={busqueda} onChange={(e) => setBusqueda(e.target.value)} placeholder="Filtrar por nombre, mazo o carta que lo genera…" className={`${claseEntrada} w-full pl-9`} />
        </div>
        <select value={mazo} onChange={(e) => setMazo(e.target.value)} aria-label="Mazo" className={claseEntrada}>
          <option value="">Todos los mazos</option>
          {data?.mazos.map((m) => <option key={m} value={m}>{m}</option>)}
          <option value={TOKENS}>Tokens y emblemas</option>
        </select>
        {data && data.duenos.length > 1 && (
          <select value={persona} onChange={(e) => setPersona(e.target.value)} aria-label="Le falta a" className={claseEntrada}>
            <option value="">Le falte a quien sea</option>
            {data.duenos.map((d) => <option key={d} value={d}>Le falta a {d}</option>)}
          </select>
        )}
        <Segmentado
          etiqueta="Estado" valor={estado} alCambiar={setEstado}
          opciones={[{ valor: 'todas', etiqueta: 'Todas' }, { valor: 'activas', etiqueta: 'Se buscan' }, { valor: 'inactivas', etiqueta: 'No se buscan' }]}
        />
        {data && (
          <span className="text-sm text-suave">
            {data.activas} se buscan de {data.cartas.length}
            {data.compartidas > 0 && ` · ${data.compartidas} compartidas`}
          </span>
        )}
      </div>
      <Resultado error={escribir.error} />
      <div className="max-h-[60vh] overflow-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead className="sticky top-0 bg-superficie text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Carta</th>
              <th className="py-2 pr-2 font-medium">Mazos (y quién la tiene) / generado por</th>
              <th className="py-2 pr-2 text-right font-medium">Seguir</th>
            </tr>
          </thead>
          <tbody>
            {visibles.map((c) => {
              const faltan = lesFalta(c)
              return (
                <tr key={c.id} className="border-b border-borde/70 align-top last:border-0">
                  <td className="py-1.5 pr-2">
                    <span className={c.buscada ? '' : 'text-tenue'}>{c.carta_nombre}</span>
                    {c.tipo === 'token' && <Insignia tono="info" className="ml-1.5">token</Insignia>}
                    {faltan.length > 1 && (
                      <Insignia tono="medio" className="ml-1.5" title={`Le falta a ${faltan.join(' y ')}: una por persona, o avisar.`}>compartida</Insignia>
                    )}
                    {!c.buscada && c.mazos.length > 0 && (
                      <Insignia className="ml-1.5" title="Ningún mazo encendido la pide: sus dueños ya la tienen, o sus mazos están apagados">no se pide</Insignia>
                    )}
                    {c.ficha && <p className="text-xs text-tenue">{c.ficha}</p>}
                  </td>
                  <td className="py-1.5 pr-2">
                    <MazosDeCarta carta={c} ocupado={escribir.isPending} alMarcar={(d, laTiene) => marcar(c, d, laTiene)} />
                  </td>
                  <td className="py-1.5 pr-2 text-right">
                    {/* Una carta de mazo no tiene interruptor: se busca mientras a alguien le falte
                        (2026-12-07); cada persona la marca «ya la tengo» en la columna de mazos. */}
                    {c.mazos.length === 0 ? (
                      <Interruptor
                        activo={c.activa} etiqueta={c.activa ? 'Dejar de seguir' : 'Seguir'}
                        alCambiar={(activa) => escribir.mutate({ metodo: 'PATCH', ruta: `wishlist/${c.id}`, cuerpo: { activa } })}
                      />
                    ) : (
                      <span className="text-xs text-tenue" title="Se busca mientras a alguien le falte en un mazo encendido">por sus mazos</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {data && visibles.length === 0 && <p className="py-6 text-center text-sm text-tenue">Ninguna carta coincide con los filtros.</p>}
      </div>
      <ImportarMazo abierto={importando} alCerrar={() => setImportando(false)} duenos={data?.duenos ?? []} />
    </Bloque>
  )
}
