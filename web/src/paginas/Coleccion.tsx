// Colección: lo que tiene cada persona (Pepe, Mari), cuánto vale a precio de Card Kingdom
// y cómo se importa lo que se escaneó con ManaBox (F2b de `.claude/rules/coleccion-mazos.md`).
// Importar es en dos pasos: la vista previa no escribe nada, y recién "Guardar" la pasa a la
// colección. Volver a importar la misma lista la reemplaza entera.

import clsx from 'clsx'
import { ChevronDown, FileUp, Library, Plus, ScanLine, Search, Send, Share, Trash2, X } from 'lucide-react'
import { type ReactNode, useDeferredValue, useMemo, useState } from 'react'

import {
  type PedidoImportacion, useAgregarCarta, useBorrarLista, useBuscarCartas, useColeccion, useImpresiones, useImportarColeccion,
  usePersonas, useQuitarSuelta,
} from '../api/consultas'
import type { CopiaColeccion, ListaColeccion, ResultadoImportacion } from '../api/tipos'
import { Carpeta } from '../componentes/Carpeta'
import { Concepto } from '../componentes/Concepto'
import { Aviso, Boton, Cargando, Insignia, Segmentado, Tarjeta } from '../componentes/ui/base'
import { clp, entero, hace, usd } from '../lib/formato'
import { usePersonaActiva } from '../lib/persona'
import { VistaCompras } from './Compras'
import { Kpi } from './Comprar'

const ACABADOS: Record<string, string> = { nonfoil: 'Normal', foil: 'Foil', etched: 'Etched' }
// Los códigos de idioma de Scryfall (los que usa ManaBox): la impresión es la inglesa y el idioma va aparte.
const IDIOMAS: Record<string, string> = {
  en: 'Inglés', es: 'Español', ja: 'Japonés', pt: 'Portugués', de: 'Alemán', fr: 'Francés', it: 'Italiano',
  ko: 'Coreano', ru: 'Ruso', zhs: 'Chino simplificado', zht: 'Chino tradicional', ph: 'Phyrexiano',
}
// Con cientos de filas, se dibujan de a tanto.
const POR_PAGINA = 100

// Cómo sacar el archivo de ManaBox (Fase 3, 2026-12-08): antes era una sección aparte, abajo
// del importador, que ocupaba espacio y se leía después de haberse perdido. Ahora va dentro, en
// tres pasos con ícono, y se pliega.
const PASOS_MANABOX = [
  { icono: ScanLine, titulo: 'Escanea', texto: 'En ManaBox, escanea tus cartas: quedan en la colección o en una carpeta.' },
  { icono: Share, titulo: 'Exporta', texto: 'Pestaña Collection (o la carpeta) → menú de arriba a la derecha → Export → CSV.' },
  { icono: Send, titulo: 'Súbelo acá', texto: 'Si exportaste en el teléfono, elígelo directo; si no, pásalo al PC (correo o Drive).' },
]

function ComoExportar() {
  return (
    <details className="group rounded-lg bg-superficie-2/60 px-3 py-2 text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 text-suave hover:text-texto [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-4 transition-transform group-open:rotate-180 motion-reduce:transition-none" aria-hidden />
        Cómo exportar desde ManaBox
      </summary>
      <ol className="mt-2 grid gap-3 sm:grid-cols-3">
        {PASOS_MANABOX.map(({ icono: Icono, titulo, texto }) => (
          <li key={titulo} className="flex gap-2">
            <span className="grid size-8 shrink-0 place-items-center rounded-full bg-acento-suave text-acento">
              <Icono className="size-4" aria-hidden />
            </span>
            <span>
              <span className="block font-medium">{titulo}</span>
              <span className="text-xs text-suave">{texto}</span>
            </span>
          </li>
        ))}
      </ol>
    </details>
  )
}

function ResumenImportacion({ resultado }: { resultado: ResultadoImportacion }) {
  const { cambios } = resultado
  const listas: [string, string[]][] = [
    [`Ya no le faltan a ${resultado.dueno}`, resultado.ya_no_le_faltan],
    ['Dejan de buscarse en las tiendas', resultado.dejan_de_buscarse],
    ['Se siguen buscando porque otra persona las pide', resultado.siguen_buscandose],
    [`Le vuelven a faltar a ${resultado.dueno}`, resultado.le_vuelven_a_faltar],
    ['Vuelven a buscarse en las tiendas', resultado.vuelven_a_buscarse],
  ]
  return (
    <div className="space-y-2 text-sm">
      <p>
        <strong>{entero(cambios.copias)}</strong> copias en {entero(cambios.filas)} filas ({entero(cambios.nuevas)} nuevas,{' '}
        {entero(cambios.quitadas)} quitadas) para la lista «{resultado.lista}» de {resultado.dueno}.
      </p>
      {resultado.sin_catalogo > 0 && (
        <p className="text-suave">
          {resultado.sin_catalogo} filas sin su impresión en el catálogo de Scryfall: quedan con el nombre del archivo.
        </p>
      )}
      {resultado.errores.length > 0 && (
        <ul className="list-disc pl-5 text-malo">
          {resultado.errores.map((e) => <li key={e.linea}>Línea {e.linea}: {e.motivo}</li>)}
        </ul>
      )}
      {listas.filter(([, cartas]) => cartas.length > 0).map(([titulo, cartas]) => (
        <p key={titulo}>
          <span className="font-medium">{titulo} ({cartas.length}):</span> <span className="text-suave">{cartas.join(', ')}</span>
        </p>
      ))}
    </div>
  )
}

function Importar({ dueno }: { dueno: string }) {
  const [texto, setTexto] = useState<string | null>(null)
  const [archivo, setArchivo] = useState<string | null>(null)
  const [arrastrando, setArrastrando] = useState(false)
  const [lista, setLista] = useState('')
  // La vista previa y el pedido exacto que la produjo: "Guardar" manda ese mismo pedido,
  // no lo que diga el formulario después. Cambiar el archivo o la lista la descarta (si no,
  // se podía previsualizar "Todo" y guardar "Todo 2": la colección quedaba contada dos veces).
  const [previa, setPrevia] = useState<{ pedido: PedidoImportacion; resultado: ResultadoImportacion } | null>(null)
  const importar = useImportarColeccion()
  const guardado = importar.data?.guardado ? importar.data : null

  const descartar = () => {
    setPrevia(null)
    importar.reset()
  }
  const elegir = async (archivo: File | undefined) => {
    descartar()
    if (!archivo) return
    // El `accept` del selector no filtra lo que se suelta: un PDF fallaría recién en la vista previa.
    if (!/\.csv$/i.test(archivo.name)) { setArchivo(`${archivo.name}: no es un CSV de ManaBox`); return }
    setTexto(await archivo.text())
    setArchivo(archivo.name)
    setLista(archivo.name.replace(/\.csv$/i, ''))
  }
  const verPrevia = () => {
    if (!texto || !lista.trim()) return
    const pedido = { texto, dueno, lista: lista.trim(), guardar: false }
    importar.mutate(pedido, { onSuccess: (resultado) => setPrevia({ pedido, resultado }) })
  }
  const guardar = () => {
    if (previa) importar.mutate({ ...previa.pedido, guardar: true }, { onSuccess: () => setPrevia(null) })
  }

  return (
    <Tarjeta className="space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-medium"><FileUp className="size-4 text-acento" /> Importar de ManaBox</h2>
      <ComoExportar />
      {/* Zona para soltar o tocar: el `input` de archivo del navegador no se ve igual en ningún lado. */}
      <label onDragOver={(e) => { e.preventDefault(); setArrastrando(true) }} onDragLeave={() => setArrastrando(false)}
             onDrop={(e) => { e.preventDefault(); setArrastrando(false); elegir(e.dataTransfer.files?.[0]) }}
             className={clsx('flex cursor-pointer flex-col items-center gap-1 rounded-xl border-2 border-dashed px-4 py-5 text-center text-sm transition',
                             'focus-within:ring-2 focus-within:ring-acento focus-within:ring-offset-2 focus-within:ring-offset-superficie',
                             arrastrando ? 'border-acento bg-acento-suave' : 'border-borde hover:border-acento/60 hover:bg-superficie-2/50')}>
        <FileUp className="size-6 text-acento" aria-hidden />
        {archivo
          ? <><span className="font-medium break-all">{archivo}</span><span className="text-xs text-suave">Toca para elegir otro</span></>
          : <><span className="font-medium">Elige el CSV de ManaBox</span><span className="text-xs text-suave">o suéltalo acá</span></>}
        <input type="file" accept=".csv,text/csv" aria-label="Archivo CSV de ManaBox"
               onChange={(e) => elegir(e.target.files?.[0])} className="sr-only" />
      </label>
      <div className="flex flex-wrap items-end gap-3">
        <div className="text-sm">
          <span className="mb-1 flex items-center gap-1 text-tenue">
            <label htmlFor={`lista-${dueno}`}>Lista</label> <Concepto termino="lista_coleccion" soloIcono />
          </span>
          <input id={`lista-${dueno}`} value={lista} onChange={(e) => { setLista(e.target.value); descartar() }} aria-label="Nombre de la lista"
                 placeholder="Carpeta roja" className="h-9 w-48 rounded-lg border border-borde bg-superficie px-2" />
        </div>
        <Boton onClick={verPrevia} disabled={!texto || !lista.trim()} cargando={importar.isPending && !previa}>
          Vista previa
        </Boton>
        {previa && (
          <Boton variante="primario" onClick={guardar} cargando={importar.isPending}>
            Guardar en la colección de {dueno}
          </Boton>
        )}
      </div>
      {importar.error && <Aviso tono="malo" titulo="No se pudo importar">{importar.error.message}</Aviso>}
      {previa && (
        <Aviso tono="info" titulo="Vista previa: todavía no se guardó nada">
          <ResumenImportacion resultado={previa.resultado} />
        </Aviso>
      )}
      {guardado && (
        <Aviso tono="bueno" titulo="Importada">
          <ResumenImportacion resultado={guardado} />
        </Aviso>
      )}
    </Tarjeta>
  )
}

// Una carta suelta (F3): se busca por nombre en el catálogo de Scryfall, se elige la
// impresión y entra a la lista «Sueltas» de la persona. Repetirla suma cantidad.
function AgregarCarta({ dueno }: { dueno: string }) {
  const [texto, setTexto] = useState('')
  const [nombre, setNombre] = useState<string | null>(null)
  const [scryfallId, setScryfallId] = useState('')
  const [acabado, setAcabado] = useState('nonfoil')
  const [estado, setEstado] = useState('NM')
  const [idioma, setIdioma] = useState('en')
  const [cantidad, setCantidad] = useState(1)
  const diferido = useDeferredValue(texto)
  const busqueda = useBuscarCartas(nombre ? '' : diferido)
  const { data: impresiones } = useImpresiones(nombre)
  const agregar = useAgregarCarta()

  const impresion = impresiones?.impresiones.find((i) => i.scryfall_id === scryfallId) ?? impresiones?.impresiones[0]
  const acabados = impresion?.acabados.length ? impresion.acabados : ['nonfoil']
  const acabadoValido = acabados.includes(acabado) ? acabado : acabados[0]
  const elegir = (carta: string | null) => {
    setNombre(carta)
    setScryfallId('')
    agregar.reset()
  }

  return (
    <Tarjeta className="space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-medium"><Plus className="size-4 text-acento" /> Agregar una carta</h2>
      {!nombre ? (
        <div className="space-y-2">
          <label className="relative block max-w-sm">
            <Search className="absolute top-2.5 left-2.5 size-4 text-tenue" />
            <input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Nombre de la carta"
                   aria-label="Nombre de la carta a agregar"
                   className="h-9 w-full rounded-lg border border-borde bg-superficie pr-2 pl-8 text-sm" />
          </label>
          {busqueda.error && <p className="text-sm text-malo">{busqueda.error.message}</p>}
          {(busqueda.data?.cartas.length ?? 0) > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {busqueda.data!.cartas.map((c) => (
                <Boton key={c} tamano="sm" variante="fantasma" onClick={() => elegir(c)}>{c}</Boton>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-wrap items-end gap-3 text-sm">
          <div>
            <span className="mb-1 block text-tenue">Carta</span>
            <span className="inline-flex h-9 items-center gap-2 font-medium">
              {nombre}
              <button type="button" aria-label="Elegir otra carta" className="text-tenue hover:text-texto" onClick={() => elegir(null)}>
                <X className="size-4" />
              </button>
            </span>
          </div>
          <label>
            <span className="mb-1 block text-tenue">Impresión</span>
            <select value={impresion?.scryfall_id ?? ''} onChange={(e) => setScryfallId(e.target.value)} aria-label="Impresión"
                    className="h-9 max-w-72 rounded-lg border border-borde bg-superficie px-2">
              {impresiones?.impresiones.map((i) => (
                <option key={i.scryfall_id} value={i.scryfall_id}>
                  {i.set_nombre} ({i.set_code.toUpperCase()} #{i.numero}){i.idioma !== 'en' ? ` · ${i.idioma}` : ''}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="mb-1 block text-tenue">Acabado</span>
            <select value={acabadoValido} onChange={(e) => setAcabado(e.target.value)} aria-label="Acabado"
                    className="h-9 rounded-lg border border-borde bg-superficie px-2">
              {acabados.map((a) => <option key={a} value={a}>{ACABADOS[a] ?? a}</option>)}
            </select>
          </label>
          <label>
            <span className="mb-1 block text-tenue">Idioma</span>
            <select value={idioma} onChange={(e) => setIdioma(e.target.value)} aria-label="Idioma"
                    className="h-9 rounded-lg border border-borde bg-superficie px-2">
              {Object.entries(IDIOMAS).map(([codigo, nombre]) => <option key={codigo} value={codigo}>{nombre}</option>)}
            </select>
          </label>
          <label>
            <span className="mb-1 block text-tenue">Estado</span>
            <select value={estado} onChange={(e) => setEstado(e.target.value)} aria-label="Estado"
                    className="h-9 rounded-lg border border-borde bg-superficie px-2">
              {['NM', 'LP', 'MP', 'HP', 'DM'].map((e) => <option key={e}>{e}</option>)}
            </select>
          </label>
          <label>
            <span className="mb-1 block text-tenue">Cantidad</span>
            <input type="number" min={1} max={999} value={cantidad} aria-label="Cantidad"
                   onChange={(e) => setCantidad(Math.max(1, Number(e.target.value) || 1))}
                   className="h-9 w-20 rounded-lg border border-borde bg-superficie px-2" />
          </label>
          <Boton variante="primario" disabled={!impresion} cargando={agregar.isPending}
                 onClick={() => impresion && agregar.mutate({
                   dueno, scryfall_id: impresion.scryfall_id, acabado: acabadoValido,
                   idioma, estado, cantidad,
                 })}>
            Agregar a la colección de {dueno}
          </Boton>
        </div>
      )}
      {agregar.error && <Aviso tono="malo" titulo="No se pudo agregar">{agregar.error.message}</Aviso>}
      {agregar.data && (
        <p className="text-sm text-bueno">
          {agregar.data.carta}: {entero(agregar.data.cantidad)} en la lista «{agregar.data.lista}» de {dueno}.
        </p>
      )}
    </Tarjeta>
  )
}

function Listas({ dueno, listas }: { dueno: string; listas: ListaColeccion[] }) {
  const borrar = useBorrarLista()
  if (listas.length === 0) return null
  return (
    <div className="flex flex-wrap gap-2 text-sm">
      {listas.map((l) => (
        <span key={`${l.origen}/${l.lista}`} className="inline-flex items-center gap-2 rounded-lg border border-borde bg-superficie px-3 py-1.5">
          <Library className="size-3.5 text-suave" />
          {l.lista} · {entero(l.copias)} copias · {hace(l.importada)}
          <button type="button" aria-label={`Sacar la lista ${l.lista}`} className="text-tenue hover:text-malo"
                  onClick={() => {
                    if (window.confirm(`¿Sacar la lista «${l.lista}» de la colección de ${dueno}?`)) {
                      borrar.mutate({ dueno, lista: l.lista, origen: l.origen })
                    }
                  }}>
            <Trash2 className="size-3.5" />
          </button>
        </span>
      ))}
    </div>
  )
}

// Una copia de un mazo armado puede estar en varios: es la misma carta que se mueve.
function Donde({ copia }: { copia: CopiaColeccion }) {
  const quitar = useQuitarSuelta()
  if (copia.mazos.length > 1) {
    return <span title={copia.mazos.join(', ')}>se mueve entre {copia.mazos.length} mazos</span>
  }
  if (copia.mazos.length === 1) return <span>mazo {copia.mazos[0]}</span>
  return (
    <span className="inline-flex items-center gap-1">
      {copia.lista}
      {copia.origen === 'manual' && (
        <button type="button" aria-label={`Sacar una ${copia.carta_nombre}`} className="text-tenue hover:text-malo"
                onClick={() => { if (window.confirm(`¿Sacar una ${copia.carta_nombre} de las sueltas?`)) quitar.mutate({ id: copia.id, cantidad: 1 }) }}>
          <Trash2 className="size-3.5" />
        </button>
      )}
    </span>
  )
}

type Vista = 'carpeta' | 'tabla'

/** La vista elegida se recuerda en el navegador (no es configuración del sistema). */
function vistaGuardada(): Vista {
  try { return localStorage.getItem('coleccion.vista') === 'tabla' ? 'tabla' : 'carpeta' } catch { return 'carpeta' }
}

function TablaCopias({ copias }: { copias: CopiaColeccion[] }) {
  const [vista, setVista] = useState<Vista>(vistaGuardada)
  const cambiarVista = (v: Vista) => {
    setVista(v)
    try { localStorage.setItem('coleccion.vista', v) } catch { /* sin almacenamiento: no se recuerda */ }
  }
  const [busqueda, setBusqueda] = useState('')
  const [visibles, setVisibles] = useState(POR_PAGINA)
  const diferida = useDeferredValue(busqueda)
  const filtradas = useMemo(() => {
    const texto = diferida.trim().toLowerCase()
    return texto ? copias.filter((c) => c.carta_nombre.toLowerCase().includes(texto)) : copias
  }, [copias, diferida])

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative block w-full max-w-sm">
          <Search className="absolute top-2.5 left-2.5 size-4 text-tenue" />
          <input value={busqueda} onChange={(e) => { setBusqueda(e.target.value); setVisibles(POR_PAGINA) }}
                 placeholder="Buscar una carta" aria-label="Buscar una carta"
                 className="h-9 w-full rounded-lg border border-borde bg-superficie pr-2 pl-8 text-sm" />
        </label>
        <Segmentado etiqueta="Ver la colección como" valor={vista} alCambiar={cambiarVista}
                    opciones={[{ valor: 'carpeta', etiqueta: 'Carpeta' }, { valor: 'tabla', etiqueta: 'Tabla' }]} />
      </div>
      {vista === 'carpeta' ? (
        filtradas.length ? <Carpeta copias={filtradas} />
          : <p className="py-8 text-center text-sm text-suave">Ninguna carta se llama así.</p>
      ) : (<>
      <div className="overflow-x-auto rounded-xl border border-borde">
        <table className="w-full text-sm">
          <thead className="bg-superficie-2 text-left text-xs text-tenue">
            <tr>
              <th className="px-3 py-2">Carta</th><th className="px-3 py-2">Edición</th><th className="px-3 py-2">Acabado</th>
              <th className="px-3 py-2">Idioma</th><th className="px-3 py-2">Estado</th><th className="px-3 py-2">Dónde</th>
              <th className="px-3 py-2 text-right">Cant.</th><th className="px-3 py-2 text-right">Valor</th>
            </tr>
          </thead>
          <tbody>
            {filtradas.slice(0, visibles).map((c) => (
              <tr key={c.id} className="border-t border-borde">
                <td className="px-3 py-1.5">
                  {c.carta_nombre}
                  {c.proxy && <Insignia className="ml-2">proxy</Insignia>}
                </td>
                <td className="px-3 py-1.5 text-suave" title={c.set_nombre}>{c.set_code.toUpperCase()} #{c.numero}</td>
                <td className="px-3 py-1.5">{ACABADOS[c.acabado] ?? c.acabado}</td>
                <td className="px-3 py-1.5 uppercase">{c.idioma}</td>
                <td className="px-3 py-1.5">{c.estado}</td>
                <td className="px-3 py-1.5 text-suave"><Donde copia={c} /></td>
                <td className="cifra px-3 py-1.5 text-right">{c.cantidad}</td>
                <td className="cifra px-3 py-1.5 text-right"
                    title={c.proxy ? 'Un proxy no tiene valor de mercado' : c.precio_usd === null ? 'Sin precio en Card Kingdom' : `${usd(c.precio_usd)} c/u en Card Kingdom`}>
                  {clp(c.valor_clp)}
                  {c.origen_precio === 'nombre' && (
                    <Insignia tono="medio" className="ml-1" title="Card Kingdom no tiene esta impresión: es la más barata con ese nombre">
                      otra impresión
                    </Insignia>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {filtradas.length > visibles && (
        <Boton tamano="sm" onClick={() => setVisibles((v) => v + POR_PAGINA)}>
          Ver {entero(Math.min(POR_PAGINA, filtradas.length - visibles))} más de {entero(filtradas.length)}
        </Boton>
      )}
      </>)}
    </div>
  )
}

type Seccion = 'coleccion' | 'compras'

/** La sección elegida se recuerda en el navegador, como la vista de la carpeta. */
function seccionGuardada(): Seccion {
  try { return localStorage.getItem('coleccion.seccion') === 'compras' ? 'compras' : 'coleccion' } catch { return 'coleccion' }
}

export function Coleccion() {
  const [seccion, setSeccion] = useState<Seccion>(seccionGuardada)
  const cambiarSeccion = (s: Seccion) => {
    setSeccion(s)
    try { localStorage.setItem('coleccion.seccion', s) } catch { /* sin almacenamiento: no se recuerda */ }
  }
  const selector = (
    <Segmentado etiqueta="Sección" valor={seccion} alCambiar={cambiarSeccion}
                opciones={[{ valor: 'coleccion', etiqueta: 'Colección' }, { valor: 'compras', etiqueta: 'Compras' }]} />
  )
  if (seccion === 'compras') {
    return <div className="space-y-5">{selector}<VistaCompras /></div>
  }
  return <ColeccionDe selector={selector} />
}

function ColeccionDe({ selector }: { selector: ReactNode }) {
  const [elegido, setDueno] = useState<string | null>(null)
  const { data: personas } = usePersonas()
  // Sin elegir, la de «quién soy» (la barra): cada uno abre su colección.
  const activa = usePersonaActiva(personas?.personas.map((p) => p.nombre))
  const dueno = elegido ?? activa
  const { data, isLoading, error } = useColeccion(dueno)

  if (isLoading) return <Cargando texto="Cargando la colección…" />
  if (error) return <Aviso tono="malo" titulo="No se pudo cargar la colección">{error.message}</Aviso>
  if (!data) return null

  const resumen = data.resumen[data.dueno] ?? { copias: 0, cartas: 0, listas: 0 }
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        {selector}
        <Segmentado etiqueta="De quién" valor={data.dueno} alCambiar={setDueno}
                    opciones={data.duenos.map((d) => ({ valor: d, etiqueta: d }))} />
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi etiqueta="Copias" valor={entero(resumen.copias)} detalle={`${entero(resumen.listas)} lista(s)`} />
        <Kpi etiqueta="Cartas distintas" valor={entero(resumen.cartas)} />
        <Kpi etiqueta="Valor (Card Kingdom × tasa)" valor={clp(data.valor_clp)}
             detalle={data.tasa ? `a $${entero(data.tasa)} por dólar` : 'sin tasa registrada'} />
        <Kpi etiqueta="Copias sin precio" valor={entero(data.copias_sin_precio)}
             detalle={data.pricelist ? `pricelist del ${data.pricelist.slice(0, 10)}` : 'sin pricelist de Card Kingdom'} />
      </div>

      <Importar key={data.dueno} dueno={data.dueno} />
      <AgregarCarta key={`suelta-${data.dueno}`} dueno={data.dueno} />
      <Listas dueno={data.dueno} listas={data.listas} />

      {data.copias.length === 0 ? (
        <Aviso tono="info" icono={<Library className="size-5" />} titulo={`La colección de ${data.dueno} está vacía`}>
          Importa una exportación de ManaBox para empezar.
        </Aviso>
      ) : (
        <TablaCopias copias={data.copias} />
      )}
    </div>
  )
}
