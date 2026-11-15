// Mazos: cada mazo como objeto de juego (F3 de `.claude/rules/coleccion-mazos.md`).
// La vista del mazo sigue lo que pidió el usuario: el comandante grande arriba a la
// izquierda, los indicadores a su derecha (costo de completarlo, colores, cartas) y una
// columna para el bracket según varias fuentes, que llega con la F4.
// Marcar un mazo como armado pasa sus cartas a la colección del dueño, en dos pasos.

import { ArrowLeft, Check, Download, ExternalLink, Layers, RefreshCw, Shield, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { urlImagen } from '../api/cliente'
import { useArmarMazo, useMazo, useMazos, useReimportarMazo } from '../api/consultas'
import type { DetalleMazo, EntradaMazo, ResultadoArmado, ResumenMazo } from '../api/tipos'
import { Aviso, Boton, Cargando, Insignia, Segmentado, Tarjeta } from '../componentes/ui/base'
import { clp, entero, hace } from '../lib/formato'
import { Kpi } from './Comprar'

const COLORES: Record<string, { nombre: string; clase: string }> = {
  W: { nombre: 'Blanco', clase: 'bg-amber-50 text-amber-900 border-amber-300' },
  U: { nombre: 'Azul', clase: 'bg-sky-200 text-sky-900 border-sky-400' },
  B: { nombre: 'Negro', clase: 'bg-zinc-700 text-zinc-50 border-zinc-500' },
  R: { nombre: 'Rojo', clase: 'bg-red-300 text-red-950 border-red-500' },
  G: { nombre: 'Verde', clase: 'bg-emerald-300 text-emerald-950 border-emerald-500' },
}
const SECCIONES: Record<string, string> = {
  comandante: 'Comandante', mainboard: 'Mazo principal', sideboard: 'Sideboard', considerando: 'Considerando',
}
const ACABADOS: Record<string, string> = { nonfoil: 'Normal', foil: 'Foil', etched: 'Etched' }

function Identidad({ colores }: { colores: string | null }) {
  if (colores === null) return null
  if (!colores) return <span className="text-sm text-tenue">Incoloro</span>
  return (
    <span className="inline-flex gap-1">
      {colores.split('').map((c) => (
        <span key={c} title={COLORES[c]?.nombre ?? c}
              className={`inline-flex size-6 items-center justify-center rounded-full border text-xs font-bold ${COLORES[c]?.clase ?? ''}`}>
          {c}
        </span>
      ))}
    </span>
  )
}

function EstadoMazo({ mazo }: { mazo: ResumenMazo }) {
  if (mazo.sin_lista) return <Insignia tono="medio">sin lista completa</Insignia>
  return mazo.armado
    ? <Insignia tono="bueno" title={`Armado ${hace(mazo.armado)}`}>armado</Insignia>
    : <Insignia>en diseño</Insignia>
}

function Reimportar({ mazo }: { mazo: ResumenMazo }) {
  const reimportar = useReimportarMazo(mazo.id)
  if (!mazo.fuente_url) return null
  const r = reimportar.data
  const cambios: [string, string[]][] = r ? [
    ['Nuevas en la wishlist', r.agregadas], ['Salieron del mazo', r.salieron], ['Volvieron', r.volvieron],
    ['También las pide otra persona', r.compartidas],
  ] : []
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Boton tamano="sm" icono={<RefreshCw className="size-4" />} cargando={reimportar.isPending}
               onClick={() => reimportar.mutate()}>
          {mazo.sin_lista ? 'Traer su lista completa' : 'Volver a importar'}
        </Boton>
        {reimportar.error && <span className="text-sm text-malo">{reimportar.error.message}</span>}
      </div>
      {r && (
        <Aviso tono="bueno" titulo={`Importado: ${entero(r.entradas)} filas en su lista`}>
          {cambios.every(([, c]) => c.length === 0) ? <p className="text-sm">La wishlist no cambió.</p> : (
            <div className="space-y-1 text-sm">
              {cambios.filter(([, c]) => c.length > 0).map(([titulo, c]) => (
                <p key={titulo}><span className="font-medium">{titulo} ({c.length}):</span> <span className="text-suave">{c.join(', ')}</span></p>
              ))}
            </div>
          )}
          {mazo.armado && <p className="mt-1 text-sm text-suave">Está armado: su colección no cambia hasta que actualices sus copias.</p>}
        </Aviso>
      )}
    </div>
  )
}

// --- La lista de mazos -----------------------------------------------------------------

export function Mazos() {
  const { data, isLoading, error } = useMazos()
  const [dueno, setDueno] = useState('Todos')

  if (isLoading) return <Cargando texto="Cargando los mazos…" />
  if (error) return <Aviso tono="malo" titulo="No se pudieron cargar los mazos">{error.message}</Aviso>
  if (!data) return null

  const duenos = ['Todos', ...Array.from(new Set(data.mazos.map((m) => m.dueno)))]
  const visibles = data.mazos.filter((m) => dueno === 'Todos' || m.dueno === dueno)
  const sinLista = data.mazos.filter((m) => m.sin_lista).length

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmentado etiqueta="De quién" valor={dueno} alCambiar={setDueno} opciones={duenos.map((d) => ({ valor: d, etiqueta: d }))} />
        <Link to="/ajustes/wishlist" className="inline-flex items-center gap-1.5 text-sm text-acento hover:underline">
          <Download className="size-4" /> Importar un mazo
        </Link>
      </div>
      {sinLista > 0 && (
        <Aviso tono="info" titulo={`${sinLista} mazo(s) sin su lista completa`}>
          Son de antes de que el sistema guardara el mazo entero (básicas, cantidades e impresión). Ábrelos y usa
          «Traer su lista completa» para volver a importarlos desde Moxfield.
        </Aviso>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {visibles.map((m) => (
          <Link key={m.id} to={`/mazos/${m.id}`} className="block">
            <Tarjeta className="flex gap-3 p-3 transition hover:border-acento">
              {m.comandantes[0]
                ? <img src={urlImagen(m.comandantes[0], null, 'small')} alt="" className="h-28 w-20 shrink-0 rounded-md object-cover" loading="lazy" />
                : <div className="flex h-28 w-20 shrink-0 items-center justify-center rounded-md bg-superficie-2"><Layers className="size-6 text-tenue" /></div>}
              <div className="min-w-0 space-y-1.5">
                <p className="truncate font-medium" title={m.nombre}>{m.nombre}</p>
                <p className="text-sm text-suave">{m.dueno}</p>
                <div className="flex flex-wrap items-center gap-2">
                  {/* Sin su lista no se sabe el comandante: «Incoloro» sería falso. */}
                  {!m.sin_lista && <Identidad colores={m.identidad} />}<EstadoMazo mazo={m} />
                </div>
                {!m.sin_lista && (
                  <p className="text-sm text-suave">{entero(m.cartas)} cartas · {m.faltan ? `faltan ${entero(m.faltan)}` : 'no falta nada'}</p>
                )}
              </div>
            </Tarjeta>
          </Link>
        ))}
      </div>
    </div>
  )
}

// --- Un mazo ------------------------------------------------------------------------------

function ResumenArmado({ resultado }: { resultado: ResultadoArmado }) {
  const c = resultado.cambios
  return (
    <div className="space-y-1 text-sm">
      {c && <p><strong>{entero(c.copias)}</strong> copias pasan a la colección de {resultado.dueno}, en la lista «{resultado.lista}».</p>}
      {(resultado.sin_catalogo ?? 0) > 0 && (
        <p className="text-suave">{resultado.sin_catalogo} sin impresión en la fuente: se usó la más reciente de esa carta.</p>
      )}
      {(resultado.ya_no_le_faltan?.length ?? 0) > 0 && (
        <p><span className="font-medium">Ya no le faltan ({resultado.ya_no_le_faltan!.length}):</span>{' '}
          <span className="text-suave">{resultado.ya_no_le_faltan!.join(', ')}</span></p>
      )}
      {(resultado.errores?.length ?? 0) > 0 && (
        <ul className="list-disc pl-5 text-malo">{resultado.errores!.map((e) => <li key={e.linea}>{e.motivo}</li>)}</ul>
      )}
    </div>
  )
}

function Armado({ mazo }: { mazo: DetalleMazo }) {
  const armar = useArmarMazo(mazo.id)
  const [previa, setPrevia] = useState<ResultadoArmado | null>(null)

  if (mazo.sin_lista) return null
  const verPrevia = () => armar.mutate({ armado: true, guardar: false }, { onSuccess: setPrevia })
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {mazo.armado ? (
          <>
            <Check className="size-4 text-bueno" /> Armado {hace(mazo.armado)}: sus cartas están en la colección de {mazo.dueno}.
            <Boton tamano="sm" variante="fantasma" cargando={armar.isPending && !previa}
                   onClick={() => { if (window.confirm('¿Volver a «en diseño»? Sus copias salen de la colección.')) armar.mutate({ armado: false, guardar: true }) }}>
              Volver a en diseño
            </Boton>
            <Boton tamano="sm" variante="fantasma" cargando={armar.isPending && !previa} onClick={verPrevia}
                   title="Si el mazo cambió, actualiza sus copias (primero ves qué cambia)">
              Actualizar copias
            </Boton>
          </>
        ) : (
          <Boton tamano="sm" icono={<Shield className="size-4" />} cargando={armar.isPending && !previa} onClick={verPrevia}>
            Lo tengo armado
          </Boton>
        )}
        {previa && (
          <>
            <Boton tamano="sm" variante="primario" cargando={armar.isPending}
                   onClick={() => armar.mutate({ armado: true, guardar: true }, { onSuccess: () => setPrevia(null) })}>
              {mazo.armado ? 'Actualizar sus copias' : `Pasar a la colección de ${mazo.dueno}`}
            </Boton>
            <Boton tamano="sm" variante="fantasma" icono={<X className="size-4" />} onClick={() => setPrevia(null)}>Cancelar</Boton>
          </>
        )}
      </div>
      {previa && <Aviso tono="info" titulo="Vista previa: todavía no se guardó nada"><ResumenArmado resultado={previa} /></Aviso>}
      {armar.error && <Aviso tono="malo" titulo="No se pudo">{armar.error.message}</Aviso>}
    </div>
  )
}

function FilaEntrada({ e }: { e: EntradaMazo }) {
  return (
    <tr className="border-t border-borde">
      <td className="cifra px-3 py-1.5 text-right">{e.cantidad}</td>
      <td className="px-3 py-1.5">
        {e.carta_nombre}
        {e.proxy && <Insignia className="ml-2">proxy</Insignia>}
      </td>
      <td className="px-3 py-1.5 text-suave">{e.set_code ? `${e.set_code.toUpperCase()} #${e.numero ?? ''}` : '—'}</td>
      <td className="px-3 py-1.5">{ACABADOS[e.acabado] ?? e.acabado}</td>
      <td className="px-3 py-1.5">
        {e.basica ? <span className="text-tenue">básica</span>
          : e.la_tiene ? <span className="inline-flex items-center gap-1 text-bueno"><Check className="size-3.5" /> la tiene</span>
          : <span className="text-medio">falta</span>}
      </td>
      <td className="cifra px-3 py-1.5 text-right">
        {e.precio_clp !== null ? clp(e.precio_clp) : ''}
        {e.origen_precio === 'card_kingdom' && (
          <Insignia tono="medio" className="ml-1" title="Sin oferta en Chile todavía: Card Kingdom × tasa, como referencia">CK</Insignia>
        )}
        {e.origen_precio === 'local' && e.tienda && <span className="ml-1 text-xs text-tenue">{e.tienda}</span>}
        {e.origen_precio === 'sin_precio' && <span className="text-xs text-tenue">sin precio</span>}
      </td>
    </tr>
  )
}

function ListaDelMazo({ entradas }: { entradas: EntradaMazo[] }) {
  const grupos = useMemo(() => {
    const porSeccion = new Map<string, EntradaMazo[]>()
    for (const e of entradas) porSeccion.set(e.seccion, [...(porSeccion.get(e.seccion) ?? []), e])
    return Object.keys(SECCIONES).filter((s) => porSeccion.has(s)).map((s) => [s, porSeccion.get(s)!] as const)
  }, [entradas])
  return (
    <div className="overflow-x-auto rounded-xl border border-borde">
      <table className="w-full text-sm">
        <thead className="bg-superficie-2 text-left text-xs text-tenue">
          <tr>
            <th className="px-3 py-2 text-right">Cant.</th><th className="px-3 py-2">Carta</th><th className="px-3 py-2">Edición</th>
            <th className="px-3 py-2">Acabado</th><th className="px-3 py-2">¿La tiene?</th><th className="px-3 py-2 text-right">Para completar</th>
          </tr>
        </thead>
        {grupos.map(([seccion, filas]) => (
          <tbody key={seccion}>
            <tr><td colSpan={6} className="bg-superficie px-3 py-1.5 text-xs font-medium text-suave">
              {SECCIONES[seccion]} · {entero(filas.reduce((s, e) => s + e.cantidad, 0))}
            </td></tr>
            {filas.map((e) => <FilaEntrada key={`${e.carta_nombre}/${e.scryfall_id}/${e.acabado}`} e={e} />)}
          </tbody>
        ))}
      </table>
    </div>
  )
}

export function Mazo() {
  const { id } = useParams()
  const { data: mazo, isLoading, error } = useMazo(id ? Number(id) : null)

  if (isLoading) return <Cargando texto="Cargando el mazo…" />
  if (error) return <Aviso tono="malo" titulo="No se pudo cargar el mazo">{error.message}</Aviso>
  if (!mazo) return null

  const comandante = mazo.entradas.find((e) => e.seccion === 'comandante')
  const costo = mazo.costo
  return (
    <div className="space-y-5">
      <Link to="/mazos" className="inline-flex items-center gap-1 text-sm text-suave hover:text-texto">
        <ArrowLeft className="size-4" /> Mazos
      </Link>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,18rem)_minmax(0,1fr)_minmax(0,16rem)]">
        <div>
          {comandante
            ? <img src={urlImagen(comandante.carta_nombre, comandante.set_code, 'normal')} alt={comandante.carta_nombre}
                   className="w-full rounded-xl shadow-lg" />
            : <Tarjeta className="flex aspect-[5/7] items-center justify-center"><Layers className="size-10 text-tenue" /></Tarjeta>}
        </div>

        <div className="space-y-4">
          <div>
            <h1 className="text-xl font-semibold">{mazo.nombre}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-suave">
              {mazo.dueno} · {!mazo.sin_lista && <Identidad colores={mazo.identidad} />} <EstadoMazo mazo={mazo} />
              {mazo.fuente_url && (
                <a href={mazo.fuente_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-acento hover:underline">
                  fuente <ExternalLink className="size-3.5" />
                </a>
              )}
            </div>
          </div>
          {mazo.sin_lista ? (
            <Aviso tono="info" titulo="Este mazo no tiene su lista completa">
              Es de antes de que el sistema guardara el mazo entero. Tráela desde su fuente.
            </Aviso>
          ) : (
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
              {/* Sin tasa no hay Dólar Efectivo ni referencia (Reglas #3): $0 sería falso. */}
              <Kpi etiqueta="Para completarlo" valor={mazo.tasa ? clp(costo.total_clp) : '—'}
                   detalle={!mazo.tasa ? 'sin tasa de cambio registrada'
                     : costo.referencia_clp ? `${clp(costo.local_clp)} en tiendas · ${clp(costo.referencia_clp)} referencia CK`
                     : 'precios de tiendas chilenas'} />
              <Kpi etiqueta="Le faltan" valor={entero(mazo.faltan)} detalle={`de ${entero(mazo.distintas)} cartas (sin básicas)`} />
              <Kpi etiqueta="Cartas" valor={entero(mazo.cartas)} detalle="comandante y mazo principal" />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2"><Reimportar mazo={mazo} /></div>
          <Armado mazo={mazo} />
          {costo.pedidos.length > 0 && (
            <p className="text-sm text-suave">
              Pedidos: {costo.pedidos.map((p) => `${p.Tienda} ${clp(p.Total_CLP)}`).join(' · ')}
            </p>
          )}
        </div>

        <Tarjeta className="space-y-2 p-4">
          <h2 className="flex items-center gap-2 font-medium"><Shield className="size-4 text-acento" /> Bracket</h2>
          <p className="text-sm text-suave">
            Llega con la F4: el estimado propio con sus razones, al lado de Commander Spellbook y otras fuentes.
          </p>
        </Tarjeta>
      </div>

      {!mazo.sin_lista && <ListaDelMazo entradas={mazo.entradas} />}
    </div>
  )
}
