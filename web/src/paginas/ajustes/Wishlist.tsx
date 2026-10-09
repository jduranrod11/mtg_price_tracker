// La wishlist: lo que el pipeline sale a buscar. Desactivar una carta la saca
// de las próximas corridas y del carrito ("ya la compré") sin borrar su
// historial; para eso no hay botón de borrar. Apagar un mazo hace lo mismo con
// todas sus cartas de una vez, sin tocar el interruptor de cada una.

import { Download, Plus, Search } from 'lucide-react'
import { useMemo, useState, type FormEvent } from 'react'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Boton, Insignia, Interruptor, PanelLateral, Segmentado } from '../../componentes/ui/base'
import { Bloque, Resultado, claseEntrada } from './comun'

interface FilaWishlist {
  id: number
  carta_nombre: string
  tipo: 'carta' | 'token'
  mazo: string
  generado_por: string
  activa: boolean
  // El interruptor del mazo de la carta (siempre true para un token). La carta
  // se busca solo si los dos están encendidos.
  mazo_activo: boolean
  ficha: string | null
}

interface EstadoMazo {
  nombre: string
  activo: boolean
  cartas: number
  activas: number
}

interface DatosWishlist {
  cartas: FilaWishlist[]
  mazos: string[]
  estado_mazos: EstadoMazo[]
  activas: number
}

const seBusca = (c: FilaWishlist) => c.activa && c.mazo_activo

const TOKENS = '__tokens__'

function Alta({ mazos }: { mazos: string[] }) {
  const [tipo, setTipo] = useState<'carta' | 'token'>('carta')
  const [nombre, setNombre] = useState('')
  const [mazo, setMazo] = useState('')
  const [origen, setOrigen] = useState('')
  const escribir = useEscribirAjuste<{ nombre: string; ya_estaba: boolean; mazo_apagado: boolean }>()

  const enviar = (e: FormEvent) => {
    e.preventDefault()
    escribir.mutate(
      { metodo: 'POST', ruta: 'wishlist', cuerpo: { nombre, tipo, mazo: tipo === 'carta' ? mazo : null, generado_por: tipo === 'token' ? origen : null } },
      { onSuccess: () => { setNombre(''); setOrigen('') } },
    )
  }
  const exito = escribir.data
    ? escribir.data.mazo_apagado
      ? `${escribir.data.nombre} quedó activa, pero su mazo está apagado: no se busca hasta que lo enciendas.`
      : escribir.data.ya_estaba
        ? `${escribir.data.nombre} ya estaba: quedó activa y con el mazo actualizado.`
        : `${escribir.data.nombre} agregada. Entra en la próxima corrida.`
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
              placeholder="Mazo (elige o escribe uno nuevo)" className={`${claseEntrada} w-64`}
            />
            <datalist id="mazos-conocidos">{mazos.map((m) => <option key={m} value={m} />)}</datalist>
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

function ImportarMazo({ abierto, alCerrar }: { abierto: boolean; alCerrar: () => void }) {
  const [url, setUrl] = useState('')
  const [texto, setTexto] = useState('')
  const [nombre, setNombre] = useState('')
  const [elegidas, setElegidas] = useState<string[]>([])
  const [nombreMazo, setNombreMazo] = useState('')
  const cargar = useEscribirAjuste<VistaMazo>()
  const importar = useEscribirAjuste<{ agregadas: string[]; ya_estaban: string[]; omitidas: string[] }>()
  const vista = cargar.data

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
          básicas no se importan y una carta que ya estaba conserva su mazo.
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
            <label className="block">
              <span className="text-xs text-tenue">Guardar con el mazo</span>
              <input value={nombreMazo} onChange={(e) => setNombreMazo(e.target.value)} className={`${claseEntrada} w-full`} />
            </label>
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
              onClick={() => importar.mutate({ metodo: 'POST', ruta: `mazos/${vista.id}/importar`, cuerpo: { secciones: elegidas, nombre_mazo: nombreMazo } })}
            >
              Agregar {total} cartas a la wishlist
            </Boton>
            <Resultado
              error={importar.error}
              exito={importar.data && `${importar.data.agregadas.length} agregada(s), ${importar.data.ya_estaban.length} ya estaban, ${importar.data.omitidas.length} básica(s) omitida(s).`}
            />
          </div>
        )}
      </div>
    </PanelLateral>
  )
}

// Un interruptor por mazo: la forma de sacar (o devolver) un conjunto de cartas
// de las corridas y del carrito con un clic. Encenderlo devuelve cada carta a
// como estaba: la que apagaste por haberla comprado sigue apagada.
export function Mazos({ mazos }: { mazos: EstadoMazo[] }) {
  const escribir = useEscribirAjuste()
  if (!mazos.length) return null
  const encendidos = mazos.filter((m) => m.activo).length
  return (
    <section className="mt-3 rounded-lg border border-borde p-3" aria-label="Mazos">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">Mazos</h3>
        <span className="text-sm text-suave">{encendidos} de {mazos.length} encendidos</span>
      </div>
      <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
        {mazos.map((m) => (
          <li key={m.nombre} className="flex items-center justify-between gap-3 border-b border-borde/60 py-1.5 text-sm">
            <span className="min-w-0">
              <span className={m.activo ? 'block truncate' : 'block truncate text-tenue'}>{m.nombre}</span>
              <span className="text-xs text-tenue">
                {m.activas === m.cartas ? `${m.cartas} cartas` : `${m.activas} de ${m.cartas} cartas activas`}
              </span>
            </span>
            <Interruptor
              activo={m.activo} etiqueta={`${m.activo ? 'Apagar' : 'Encender'} el mazo ${m.nombre}`}
              deshabilitado={escribir.isPending}
              alCambiar={(activo) => escribir.mutate({ metodo: 'PATCH', ruta: 'wishlist/mazos', cuerpo: { mazo: m.nombre, activo } })}
            />
          </li>
        ))}
      </ul>
      <Resultado error={escribir.error} />
    </section>
  )
}

export function Wishlist() {
  const { data } = useAjuste<DatosWishlist>('wishlist')
  const escribir = useEscribirAjuste()
  const [busqueda, setBusqueda] = useState('')
  const [mazo, setMazo] = useState('')
  const [estado, setEstado] = useState<'todas' | 'activas' | 'inactivas'>('todas')
  const [importando, setImportando] = useState(false)

  const visibles = useMemo(() => {
    const texto = busqueda.trim().toLowerCase()
    return (data?.cartas ?? []).filter((c) =>
      (!texto || [c.carta_nombre, c.mazo, c.generado_por].some((v) => v.toLowerCase().includes(texto))) &&
      (!mazo || (mazo === TOKENS ? c.tipo === 'token' : c.mazo === mazo)) &&
      (estado === 'todas' || seBusca(c) === (estado === 'activas')),
    )
  }, [data, busqueda, mazo, estado])

  return (
    <Bloque
      titulo="Wishlist"
      descripcion="Lo que el pipeline sale a buscar. Desactivar una carta la saca de las próximas corridas y del carrito al instante (por ejemplo, porque ya la compraste); su historial de precios queda. Apagar un mazo hace lo mismo con todas sus cartas."
      accion={<Boton icono={<Download className="size-4" />} onClick={() => setImportando(true)}>Importar un mazo</Boton>}
    >
      {data && <Alta mazos={data.mazos} />}
      {data && <Mazos mazos={data.estado_mazos} />}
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
        <Segmentado
          etiqueta="Estado" valor={estado} alCambiar={setEstado}
          opciones={[{ valor: 'todas', etiqueta: 'Todas' }, { valor: 'activas', etiqueta: 'Activas' }, { valor: 'inactivas', etiqueta: 'Inactivas' }]}
        />
        {data && <span className="text-sm text-suave">{data.activas} activas de {data.cartas.length}</span>}
      </div>
      <Resultado error={escribir.error} />
      <div className="max-h-[60vh] overflow-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead className="sticky top-0 bg-superficie text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Carta</th>
              <th className="py-2 pr-2 font-medium">Mazo / generado por</th>
              <th className="py-2 pr-2 text-right font-medium">Activa</th>
            </tr>
          </thead>
          <tbody>
            {visibles.map((c) => (
              <tr key={c.id} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 pr-2">
                  <span className={seBusca(c) ? '' : 'text-tenue'}>{c.carta_nombre}</span>
                  {c.tipo === 'token' && <Insignia tono="info" className="ml-1.5">token</Insignia>}
                  {!c.mazo_activo && <Insignia className="ml-1.5" title="Su mazo está apagado: no se busca aunque la carta esté activa">mazo apagado</Insignia>}
                  {c.ficha && <p className="text-xs text-tenue">{c.ficha}</p>}
                </td>
                <td className="py-1.5 pr-2 text-suave">{c.mazo || c.generado_por || '—'}</td>
                <td className="py-1.5 pr-2 text-right">
                  <Interruptor
                    activo={c.activa} etiqueta={c.activa ? 'Desactivar' : 'Activar'}
                    alCambiar={(activa) => escribir.mutate({ metodo: 'PATCH', ruta: `wishlist/${c.id}`, cuerpo: { activa } })}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && visibles.length === 0 && <p className="py-6 text-center text-sm text-tenue">Ninguna carta coincide con los filtros.</p>}
      </div>
      <ImportarMazo abierto={importando} alCerrar={() => setImportando(false)} />
    </Bloque>
  )
}
