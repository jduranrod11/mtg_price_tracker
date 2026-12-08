// Mazos: cada mazo como objeto de juego (F3 de `.claude/rules/coleccion-mazos.md`).
// La vista del mazo sigue lo que pidió el usuario: el comandante grande arriba a la
// izquierda, los indicadores a su derecha (costo de completarlo, colores, cartas) y una
// columna para el bracket según varias fuentes, que llega con la F4.
// Marcar un mazo como armado pasa sus cartas a la colección del dueño, en dos pasos.

import {
  ArrowLeft, Check, Copy, CopyPlus, Crown, Download, ExternalLink, Globe, Hammer, Layers, Lock, Pause, Pencil, Play, RefreshCw, Search,
  Shield, Trash2, X,
} from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { urlImagen } from '../api/cliente'
import {
  useAnalisisMazo, useArmarMazo, useBorrarMazo, useCompartirMazo, useCopiarMazo, useVolverAlComandanteDeLaFuente, useCorregirEntrada, useImpresiones, useMarcarLaTengo, useMazo,
  useMazos, useMazosPublicos, usePausarMazo, useReimportarMazo, usePersonas,
} from '../api/consultas'
import { AnalisisDelMazo, PanelBracket } from '../componentes/AnalisisMazo'
import { ArmarMazo } from '../componentes/ArmarMazo'
import { CambiarComandante, ListaAvisos } from '../componentes/CambiarComandante'
import { Concepto } from '../componentes/Concepto'
import { Deckbox } from '../componentes/Deckbox'
import { DondeComprarlo } from '../componentes/DondeComprarlo'
import { ManoDePrueba } from '../componentes/ManoDePrueba'
import { MejorarMazo } from '../componentes/MejorarMazo'
import { AyudarAlDueno, PropuestasParaElDueno } from '../componentes/PropuestasMazo'
import type { DetalleMazo, EntradaMazo, ResultadoArmado, ResumenMazo } from '../api/tipos'
import { Identidad } from '../componentes/Mana'
import { Aviso, Boton, Cargando, Insignia, Segmentado, Tarjeta } from '../componentes/ui/base'
import { clp, entero, hace } from '../lib/formato'
import { useEsAdmin, useSesionSiHay } from '../lib/sesion'
import { ImportarMazo } from './ajustes/Wishlist'

const SECCIONES: Record<string, string> = {
  comandante: 'Comandante', mainboard: 'Mazo principal', sideboard: 'Sideboard', considerando: 'Considerando',
}
const ACABADOS: Record<string, string> = { nonfoil: 'Normal', foil: 'Foil', etched: 'Etched' }
const IDIOMAS = ['en', 'es', 'ja', 'pt', 'de', 'fr', 'it', 'ko', 'ru', 'zhs', 'zht', 'ph']

function EstadoMazo({ mazo }: { mazo: ResumenMazo }) {
  const pausa = !mazo.activo && (
    <Insignia tono="medio" title="Sus cartas no se buscan ni aparecen en Comprar">en pausa</Insignia>
  )
  if (mazo.sin_lista) return <><Insignia tono="medio">sin lista completa</Insignia>{pausa}</>
  return <>
    {mazo.armado
      ? <Insignia tono="bueno" title={`Armado ${hace(mazo.armado)}`}>armado</Insignia>
      : <Insignia>en diseño</Insignia>}
    {pausa}
  </>
}

/** Pausar la búsqueda y borrar el mazo: lo que antes solo estaba en *Ajustes* (pedido del usuario,
 *  2026-12-07: un amigo no entra a *Ajustes*). */
function AccionesDelMazo({ mazo }: { mazo: ResumenMazo }) {
  const pausar = usePausarMazo(mazo.id)
  const borrar = useBorrarMazo(mazo.id)
  const navegar = useNavigate()
  const confirmarBorrado = () => {
    const aviso = mazo.armado
      ? `¿Borrar «${mazo.nombre}»? Sus cartas siguen en la colección (se sacan desde Colección).`
      : `¿Borrar «${mazo.nombre}»? Lo que solo pedía este mazo deja de buscarse.`
    if (window.confirm(aviso)) borrar.mutate(undefined, { onSuccess: () => navegar('/mazos') })
  }
  return (
    <>
      <Boton tamano="sm" variante="fantasma" cargando={pausar.isPending}
             icono={mazo.activo ? <Pause className="size-4" /> : <Play className="size-4" />}
             title={mazo.activo ? 'Sus cartas dejan de buscarse y salen de Comprar; no se borra nada'
                                : 'Sus cartas vuelven a buscarse y a aparecer en Comprar'}
             onClick={() => pausar.mutate(!mazo.activo)}>
        {mazo.activo ? 'Pausar búsqueda' : 'Reanudar búsqueda'}
      </Boton>
      <Boton tamano="sm" variante="fantasma" icono={<Trash2 className="size-4" />} cargando={borrar.isPending}
             onClick={confirmarBorrado}>
        Borrar mazo
      </Boton>
      {(pausar.error ?? borrar.error) && <span className="text-sm text-malo">{(pausar.error ?? borrar.error)?.message}</span>}
    </>
  )
}

/** Llevarse una copia de un mazo compartido para armar la propia versión (2026-12-08): queda
 *  privada, a tu nombre, y se abre de una vez. */
function CopiarAMisMazos({ mazo }: { mazo: ResumenMazo }) {
  const copiar = useCopiarMazo(mazo.id)
  const navegar = useNavigate()
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Boton tamano="sm" icono={<CopyPlus className="size-4" />} cargando={copiar.isPending}
             title="Una copia privada a tu nombre, medida con tu colección, para armar tu versión"
             onClick={() => copiar.mutate(undefined, { onSuccess: (nuevo) => navegar(`/mazos/${nuevo.id}`) })}>
        Copiar a mis mazos
      </Boton>
      {copiar.error && <span className="text-sm text-malo">{copiar.error.message}</span>}
    </div>
  )
}

/** Compartir el mazo (Fase 4): público lo abre cualquiera que entró a la app, sin poder cambiarlo.
 *  Compartirlo copia el enlace de una vez, que es para lo que se comparte. */
function Compartir({ mazo }: { mazo: DetalleMazo }) {
  const compartir = useCompartirMazo(mazo.id)
  const [copiado, setCopiado] = useState<'si' | 'no' | null>(null)
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}/mazos/${mazo.id}`)
      setCopiado('si')
      window.setTimeout(() => setCopiado(null), 2500)
    } catch {
      // Safari no deja copiar después de esperar al servidor (ya no es el toque del usuario).
      setCopiado('no')
    }
  }
  if (!mazo.publico) {
    return (
      <Boton tamano="sm" variante="fantasma" icono={<Globe className="size-4" />} cargando={compartir.isPending}
             title="Lo abre, sin poder cambiarlo, cualquiera que entró a la app"
             onClick={() => compartir.mutate({ publico: true }, { onSuccess: () => void copiar() })}>
        Compartir
      </Boton>
    )
  }
  return (
    <>
      <Boton tamano="sm" icono={copiado === 'si' ? <Check className="size-4" /> : <Copy className="size-4" />} onClick={() => void copiar()}>
        {copiado === 'si' ? 'Enlace copiado' : 'Copiar enlace'}
      </Boton>
      {copiado === 'no' && <span className="text-sm text-suave">No se pudo copiar: toca «Copiar enlace» o comparte la dirección de esta página.</span>}
      <Boton tamano="sm" variante="fantasma" icono={<Lock className="size-4" />} cargando={compartir.isPending}
             onClick={() => compartir.mutate({ publico: false })}>
        Dejar de compartir
      </Boton>
      {/* «Yo la tengo» (2026-12-08): lo decide el dueño, porque muestra qué le falta. */}
      <label className="flex items-center gap-2 text-sm text-suave"
             title="Quien abra el mazo ve cuáles de las cartas que te faltan tiene, y te las puede ofrecer">
        <input type="checkbox" checked={mazo.pide_ofertas} disabled={compartir.isPending}
               onChange={(e) => compartir.mutate({ publico: true, pide_ofertas: e.target.checked })} />
        Que me ofrezcan lo que me falta
      </label>
      {compartir.error && <span className="text-sm text-malo">{compartir.error.message}</span>}
    </>
  )
}

/** «¿La tiene?» de una carta, y el botón para cambiarlo: la marca a mano de siempre, sin impresión. */
function LaTiene({ mazoId, e, propio }: { mazoId: number; e: EntradaMazo; propio: boolean }) {
  const marcar = useMarcarLaTengo(mazoId)
  if (e.basica) return <span className="text-tenue">básica</span>
  // En un mazo ajeno (Fase 4) se dice si la tienes tú, sin botones: no es tuyo.
  if (!propio) {
    return e.la_tiene
      ? <span className="inline-flex items-center gap-1 text-bueno"><Check className="size-3.5" /> la tienes</span>
      : <span className="text-medio">te falta</span>
  }
  const boton = 'rounded px-1.5 py-0.5 text-xs text-tenue hover:bg-superficie-2 hover:text-texto'
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {e.la_tiene
        ? <span className="inline-flex items-center gap-1 text-bueno"><Check className="size-3.5" /> la tiene</span>
        : <span className="text-medio">falta</span>}
      {!e.la_tiene && (
        <button type="button" className={boton} disabled={marcar.isPending}
                onClick={() => marcar.mutate({ carta: e.carta_nombre, la_tiene: true })}
                title="Ya la tiene: deja de faltar en todos los mazos de su dueño">
          ya la tengo
        </button>
      )}
      {e.la_tiene && e.marcada && (
        <button type="button" className={boton} disabled={marcar.isPending}
                onClick={() => marcar.mutate({ carta: e.carta_nombre, la_tiene: false })}
                title="Quita la marca: vuelve a faltar">
          deshacer
        </button>
      )}
      {marcar.error && <span className="text-xs text-malo">{marcar.error.message}</span>}
    </span>
  )
}

/** Las cifras del mazo en una fila y sin cajas, separadas por un filete: se leen de corrido. */
function Cifras({ items }: { items: { etiqueta: ReactNode; valor: string; detalle: string }[] }) {
  return (
    <dl className="grid grid-cols-3 divide-x divide-borde sm:flex">
      {items.map((c, i) => (
        <div key={i} className="min-w-0 px-3 first:pl-0 sm:px-6">
          <dt className="text-xs text-suave">{c.etiqueta}</dt>
          <dd className="cifra text-xl font-semibold sm:text-2xl">{c.valor}</dd>
          <dd className="cifra truncate text-xs text-tenue sm:max-w-64" title={c.detalle}>{c.detalle}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Volver al comandante de la fuente (2026-12-08): solo si se eligió otro a mano y hay de dónde
 *  traerlo. Una lista pegada vuelve pegándola con «Commander», que manda sobre la elección. */
function VolverAlComandante({ mazo }: { mazo: ResumenMazo }) {
  const volver = useVolverAlComandanteDeLaFuente(mazo.id)
  if (!mazo.comandante_elegido || !mazo.fuente_url) return null
  return (
    <>
      <Boton tamano="sm" variante="fantasma" icono={<RefreshCw className="size-4" />} cargando={volver.isPending}
             title="Olvida el comandante elegido a mano y trae la lista de la fuente con su comandante"
             onClick={() => volver.mutate()}>
        Volver al de la fuente
      </Boton>
      {volver.error && <span className="text-sm text-malo">{volver.error.message}</span>}
    </>
  )
}

function Reimportar({ mazo }: { mazo: ResumenMazo }) {
  const reimportar = useReimportarMazo(mazo.id)
  // A un amigo el servidor le deja solo lo de su mazo (`recortar_importacion`, `cuentas.md`).
  const admin = useEsAdmin()
  if (!mazo.fuente_url) return null
  const r = reimportar.data
  const cambios: [string, string[]][] = r ? [
    [admin ? 'Nuevas en la wishlist' : 'Nuevas en el mazo', r.agregadas], ['Salieron del mazo', r.salieron],
    ['Volvieron', r.volvieron], ['También las pide otra persona', r.compartidas],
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
          {cambios.every(([, c]) => c.length === 0) ? <p className="text-sm">{admin ? 'La wishlist no cambió.' : 'El mazo no cambió.'}</p> : (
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

/** Un mazo en la grilla. En «Públicos» (`ajeno`), lo que falta es lo que te falta a ti. */
function TarjetaMazo({ m, ajeno = false, paraTi = ajeno }: { m: ResumenMazo; ajeno?: boolean; paraTi?: boolean }) {
  return (
    <Link to={`/mazos/${m.id}`} className="group block">
      <Tarjeta className="flex gap-4 p-3 pt-4 transition hover:border-acento">
        <Deckbox mazo={m} />
        <div className="min-w-0 space-y-1.5">
          <p className="truncate font-titulo text-lg leading-snug font-semibold" title={m.nombre}>{m.nombre}</p>
          <p className="text-sm text-suave">{ajeno ? `de ${m.dueno}` : m.dueno}</p>
          <div className="flex flex-wrap items-center gap-2">
            {/* Sin su lista no se sabe el comandante: «Incoloro» sería falso. */}
            {!m.sin_lista && <Identidad colores={m.identidad} />}
            {ajeno ? null : <EstadoMazo mazo={m} />}
            {!ajeno && m.publico && <Insignia tono="info">público</Insignia>}
            {!ajeno && (m.propuestas_pendientes ?? 0) > 0 && (
              <Insignia tono="acento" title="Lo que te propusieron tus amigos y espera tu respuesta">
                {m.propuestas_pendientes} {m.propuestas_pendientes === 1 ? 'propuesta' : 'propuestas'}
              </Insignia>
            )}
          </div>
          {!m.sin_lista && (
            <p className="text-sm text-suave">
              {/* «te faltan» solo si se midió con tu colección: el administrador ve lo del dueño. */}
              {entero(m.cartas)} cartas · {m.faltan ? `${paraTi ? 'te faltan' : 'faltan'} ${entero(m.faltan)}` : paraTi ? 'las tienes todas' : 'no falta nada'}
            </p>
          )}
        </div>
      </Tarjeta>
    </Link>
  )
}

/** Los mazos que compartieron los demás (Fase 4), con un buscador por nombre o comandante. */
function MazosPublicos() {
  const { data, isLoading, error } = useMazosPublicos(true)
  const admin = useEsAdmin()
  const [texto, setTexto] = useState('')
  if (isLoading) return <Cargando texto="Cargando los mazos públicos…" />
  if (error) return <Aviso tono="malo" titulo="No se pudieron cargar los mazos públicos">{error.message}</Aviso>
  const buscado = texto.trim().toLowerCase()
  const visibles = (data?.mazos ?? []).filter((m) => !buscado
    || [m.nombre, m.dueno, ...m.comandantes].some((s) => s.toLowerCase().includes(buscado)))
  return (
    <div className="space-y-3">
      <label className="relative block max-w-sm">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" aria-hidden />
        <input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Comandante, mazo o persona"
               aria-label="Buscar entre los mazos públicos"
               className="h-9 w-full rounded-lg border border-borde bg-superficie pr-3 pl-9 text-sm" />
      </label>
      {(data?.mazos.length ?? 0) === 0 ? (
        <Aviso tono="info" titulo="Nadie ha compartido un mazo todavía">
          Abre uno de tus mazos y usa «Compartir»: lo verán todos los que entran a la app, sin poder cambiarlo.
        </Aviso>
      ) : visibles.length === 0 ? (
        <p className="text-sm text-suave">Ningún mazo público calza con «{texto}».</p>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {visibles.map((m) => <TarjetaMazo key={m.id} m={m} ajeno paraTi={!admin} />)}
        </div>
      )}
    </div>
  )
}

export function Mazos() {
  const [vista, setVista] = useState<'mios' | 'publicos'>('mios')
  const { data, isLoading, error } = useMazos()
  const [dueno, setDueno] = useState('Todos')
  const [armando, setArmando] = useState(false)
  const [importando, setImportando] = useState(false)
  const { data: personas } = usePersonas()
  const sesion = useSesionSiHay()
  // Un amigo (`cuentas.md`) importa y arma a su nombre; el administrador elige de quién.
  const fijo = sesion?.usuario && !sesion.usuario.admin ? sesion.usuario.persona : null
  const nombresPersonas = personas?.personas.map((p) => p.nombre) ?? []

  if (isLoading) return <Cargando texto="Cargando los mazos…" />
  if (error) return <Aviso tono="malo" titulo="No se pudieron cargar los mazos">{error.message}</Aviso>
  if (!data) return null

  const duenos = ['Todos', ...Array.from(new Set(data.mazos.map((m) => m.dueno)))]
  // Los mazos con su lista completa primero: los viejos sin lista tapaban a los reales.
  const visibles = data.mazos.filter((m) => dueno === 'Todos' || m.dueno === dueno)
    .sort((a, b) => Number(a.sin_lista) - Number(b.sin_lista))
  const sinLista = data.mazos.filter((m) => m.sin_lista).length

  const selectorVista = (
    <Segmentado etiqueta="Qué mazos" valor={vista} alCambiar={setVista}
                opciones={[{ valor: 'mios', etiqueta: fijo ? 'Mis mazos' : 'Mazos' }, { valor: 'publicos', etiqueta: 'Públicos' }]} />
  )
  if (vista === 'publicos') {
    return <div className="space-y-5">{selectorVista}<MazosPublicos /></div>
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          {selectorVista}
          {/* El administrador elige de quién; un amigo solo tiene los suyos. */}
          {!fijo && <Segmentado etiqueta="De quién" valor={dueno} alCambiar={setDueno} opciones={duenos.map((d) => ({ valor: d, etiqueta: d }))} />}
        </div>
        <div className="flex items-center gap-4">
          <button type="button" onClick={() => setArmando((a) => !a)} aria-expanded={armando}
                  className="inline-flex items-center gap-1.5 text-sm text-acento hover:underline">
            <Hammer className="size-4" /> Armar un mazo
          </button>
          <button type="button" onClick={() => setImportando(true)}
                  className="inline-flex items-center gap-1.5 text-sm text-acento hover:underline">
            <Download className="size-4" /> Importar un mazo
          </button>
        </div>
      </div>
      {armando && (
        <ArmarMazo duenos={fijo ? [fijo] : Array.from(new Set([...nombresPersonas, ...duenos.filter((d) => d !== 'Todos')]))}
                   alCerrar={() => setArmando(false)} />
      )}
      <ImportarMazo abierto={importando} alCerrar={() => setImportando(false)} duenos={nombresPersonas} duenoFijo={fijo} />
      {data.mazos.length === 0 && (
        <Aviso tono="info" titulo="Todavía no tienes mazos">
          Usa «Importar un mazo» con el enlace de Moxfield o Archidekt (o pega la lista). Lo que te falte se
          empieza a buscar en las tiendas desde la próxima actualización diaria. También puedes «Armar un mazo»
          desde un comandante.
        </Aviso>
      )}
      {sinLista > 0 && (
        <Aviso tono="info" titulo={`${sinLista} mazo(s) sin su lista completa`}>
          Son de antes de que el sistema guardara el mazo entero (básicas, cantidades e impresión). Ábrelos y usa
          «Traer su lista completa» para volver a importarlos desde Moxfield.
        </Aviso>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {visibles.map((m) => <TarjetaMazo key={m.id} m={m} />)}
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

// Corregir la impresión de una carta (se cargó otra edición sin querer). Si el mazo está
// armado, su copia en la colección cambia con ella; volver a importar lo respeta.
function EditarEntrada({ mazoId, e, alCerrar }: { mazoId: number; e: EntradaMazo; alCerrar: () => void }) {
  const { data } = useImpresiones(e.carta_nombre)
  const corregir = useCorregirEntrada(mazoId)
  const [scryfallId, setScryfallId] = useState(e.scryfall_id ?? '')
  const [acabado, setAcabado] = useState(e.acabado)
  const [idioma, setIdioma] = useState(e.idioma ?? 'en')
  const [proxy, setProxy] = useState(e.proxy)
  const impresion = data?.impresiones.find((i) => i.scryfall_id === scryfallId) ?? data?.impresiones[0]
  const acabados = impresion?.acabados.length ? impresion.acabados : ['nonfoil']
  const acabadoValido = acabados.includes(acabado) ? acabado : acabados[0]
  const clase = 'h-8 rounded-lg border border-borde bg-superficie px-2'
  return (
    <div className="flex flex-wrap items-center gap-2 py-1">
      <select aria-label={`Impresión de ${e.carta_nombre}`} value={impresion?.scryfall_id ?? ''} onChange={(ev) => setScryfallId(ev.target.value)}
              className={`${clase} max-w-72`}>
        {data?.impresiones.map((i) => (
          <option key={i.scryfall_id} value={i.scryfall_id}>{i.set_nombre} ({i.set_code.toUpperCase()} #{i.numero})</option>
        ))}
      </select>
      <select aria-label="Acabado" value={acabadoValido} onChange={(ev) => setAcabado(ev.target.value)} className={clase}>
        {acabados.map((a) => <option key={a} value={a}>{ACABADOS[a] ?? a}</option>)}
      </select>
      <select aria-label="Idioma" value={idioma} onChange={(ev) => setIdioma(ev.target.value)} className={clase}>
        {IDIOMAS.map((i) => <option key={i}>{i}</option>)}
      </select>
      <label className="inline-flex items-center gap-1"><input type="checkbox" checked={proxy} onChange={(ev) => setProxy(ev.target.checked)} /> proxy</label>
      <Boton tamano="sm" variante="primario" disabled={!impresion} cargando={corregir.isPending}
             onClick={() => impresion && corregir.mutate(
               { entrada: e.id, scryfall_id: impresion.scryfall_id, acabado: acabadoValido, idioma, proxy },
               {
                 onSuccess: (r) => {
                   if (r.copia_movida === false) {
                     window.alert('La carta quedó corregida en el mazo, pero su copia en la colección no calzaba '
                       + '(el mazo cambió después de armarlo). Usa «Actualizar copias» para que la colección lo refleje.')
                   }
                   alCerrar()
                 },
               })}>
        Guardar
      </Boton>
      <Boton tamano="sm" variante="fantasma" onClick={alCerrar}>Cancelar</Boton>
      {corregir.error && <span className="text-malo">{corregir.error.message}</span>}
    </div>
  )
}

function FilaEntrada({ mazoId, e, propio }: { mazoId: number; e: EntradaMazo; propio: boolean }) {
  const [editando, setEditando] = useState(false)
  return (
    <tr className="border-t border-borde">
      <td className="cifra px-3 py-1.5 text-right">{e.cantidad}</td>
      <td className="px-3 py-1.5">
        {e.carta_nombre}
        {e.proxy && <Insignia className="ml-2">proxy</Insignia>}
        {e.otros_mazos.length > 0 && (
          <span className="ml-2 text-xs text-tenue" title={`La misma copia está en: ${e.otros_mazos.join(', ')}`}>
            también en {e.otros_mazos.length === 1 ? e.otros_mazos[0] : `${e.otros_mazos.length} mazos`}
          </span>
        )}
        {e.otra_impresion_en.length > 0 && (
          <span className="ml-2 text-xs text-tenue"
                title={`En otra impresión, en: ${e.otra_impresion_en.join(', ')}. Cuenta como otra copia; si es la misma carta física, corrige la impresión.`}>
            otra impresión en {e.otra_impresion_en.length === 1 ? e.otra_impresion_en[0] : `${e.otra_impresion_en.length} mazos`}
          </span>
        )}
        {editando && <EditarEntrada mazoId={mazoId} e={e} alCerrar={() => setEditando(false)} />}
      </td>
      <td className="px-3 py-1.5 text-suave">
        <span className="inline-flex items-center gap-1">
          {e.set_code ? `${e.set_code.toUpperCase()} #${e.numero ?? ''}` : '—'}
          {e.editada && <Insignia title="Corregida a mano: volver a importar la respeta">editada</Insignia>}
          {propio && !editando && (
            <button type="button" aria-label={`Corregir la impresión de ${e.carta_nombre}`} className="text-tenue hover:text-texto"
                    onClick={() => setEditando(true)}>
              <Pencil className="size-3.5" />
            </button>
          )}
        </span>
      </td>
      <td className="px-3 py-1.5">{ACABADOS[e.acabado] ?? e.acabado}</td>
      <td className="px-3 py-1.5"><LaTiene mazoId={mazoId} e={e} propio={propio} /></td>
      {propio && <td className="cifra px-3 py-1.5 text-right">
        {e.precio_clp !== null ? clp(e.precio_clp) : ''}
        {e.origen_precio === 'card_kingdom' && (
          <Insignia tono="medio" className="ml-1" title="Sin oferta en Chile todavía: Card Kingdom × tasa, como referencia">CK</Insignia>
        )}
        {e.origen_precio === 'local' && e.tienda && <span className="ml-1 text-xs text-tenue">{e.tienda}</span>}
        {e.origen_precio === 'sin_precio' && <span className="text-xs text-tenue">sin precio</span>}
      </td>}
    </tr>
  )
}

function ListaDelMazo({ mazoId, entradas, propio }: { mazoId: number; entradas: EntradaMazo[]; propio: boolean }) {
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
            <th className="px-3 py-2">Acabado</th><th className="px-3 py-2">{propio ? '¿La tiene?' : '¿La tienes?'}</th>{propio && <th className="px-3 py-2 text-right">Para completar</th>}
          </tr>
        </thead>
        {grupos.map(([seccion, filas]) => (
          <tbody key={seccion}>
            <tr><td colSpan={propio ? 6 : 5} className="bg-superficie px-3 py-1.5 text-xs font-medium text-suave">
              {SECCIONES[seccion]} · {entero(filas.reduce((s, e) => s + e.cantidad, 0))}
            </td></tr>
            {filas.map((e) => <FilaEntrada key={e.id} mazoId={mazoId} e={e} propio={propio} />)}
          </tbody>
        ))}
      </table>
    </div>
  )
}

export function Mazo() {
  const { id } = useParams()
  const { data: mazo, isLoading, error } = useMazo(id ? Number(id) : null)
  const analisis = useAnalisisMazo(Number(id), !!mazo && !mazo.sin_lista)
  // Lo que no es tierra, según la curva del análisis: la mano de prueba cuenta tierras con esto.
  const jugables = useMemo(() => analisis.data ? new Set(analisis.data.curva.cartas.map((c) => c.nombre)) : null,
                           [analisis.data])
  const sinCatalogo = useMemo(() => new Set(analisis.data?.sin_catalogo ?? []), [analisis.data])
  const [cambiandoComandante, setCambiandoComandante] = useState(false)

  if (isLoading) return <Cargando texto="Cargando el mazo…" />
  if (error) return <Aviso tono="malo" titulo="No se pudo cargar el mazo">{error.message}</Aviso>
  if (!mazo) return null

  const comandante = mazo.entradas.find((e) => e.seccion === 'comandante')
  const costo = mazo.costo
  // Un mazo público de otro (Fase 4): solo lectura, medido con tu colección.
  const propio = mazo.propio !== false
  return (
    <div className="relative isolate space-y-5">
      {/* El arte del comandante detrás de la cabecera, apagado y fundido con el fondo: cada mazo
          se reconoce de un vistazo, y es lo único decorativo de la página. */}
      {comandante && (
        <div aria-hidden className="pointer-events-none absolute -top-5 right-0 left-[28%] -z-10 h-[30rem] overflow-hidden">
          <img src={urlImagen(comandante.carta_nombre, comandante.set_code, 'art_crop',
                              { id: comandante.scryfall_id, numero: comandante.numero, idioma: comandante.idioma })}
               alt="" className="arte-portada size-full object-cover object-[center_25%]" />
        </div>
      )}
      <Link to="/mazos" className="inline-flex items-center gap-1 text-sm text-suave hover:text-texto">
        <ArrowLeft className="size-4" /> Mazos
      </Link>

      {/* La carta fija a la izquierda (acompaña al bajar) y todo lo demás en una columna ancha:
          antes el bracket era una tercera columna angosta que dejaba un hueco enorme al lado. */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,16rem)_minmax(0,1fr)]">
        {/* top-20 deja pasar el encabezado fijo de la app (como Comprar y Buscar): con top-4 la
            parte de arriba de la carta quedaba tapada al bajar. */}
        <aside className="mx-auto w-full max-w-60 space-y-3 lg:sticky lg:top-20 lg:max-w-none lg:self-start">
          {comandante
            ? <img src={urlImagen(comandante.carta_nombre, comandante.set_code, 'normal',
                                  { id: comandante.scryfall_id, numero: comandante.numero, idioma: comandante.idioma })}
                   alt={comandante.carta_nombre}
                   // La proporción de una carta reserva el espacio: mientras carga, nada salta.
                   className="aspect-[488/680] w-full rounded-xl bg-superficie-2 object-cover shadow-lg transition duration-300 hover:-translate-y-1 hover:shadow-xl motion-reduce:transition-none motion-reduce:hover:translate-y-0" />
            : <Tarjeta className="flex aspect-[5/7] items-center justify-center"><Layers className="size-10 text-tenue" /></Tarjeta>}
          {comandante?.set_code && (
            <p className="text-center text-xs text-tenue">
              {comandante.set_code.toUpperCase()}{comandante.numero ? ` #${comandante.numero}` : ''}{comandante.idioma && comandante.idioma !== 'en' ? ` · ${comandante.idioma}` : ''}
              {comandante.acabado !== 'nonfoil' ? ` · ${comandante.acabado}` : ''}
            </p>
          )}
        </aside>

        <div className="min-w-0 space-y-5">
          <div className="space-y-4">
            <div>
              <h1 className="sombra-titulo text-3xl leading-tight font-semibold sm:text-4xl">{mazo.nombre}</h1>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-suave">
                {mazo.dueno} · {!mazo.sin_lista && <Identidad colores={mazo.identidad} />} {propio && <EstadoMazo mazo={mazo} />}
                {mazo.publico && <Insignia tono="info" title="Lo abre, sin poder cambiarlo, cualquiera que entró a la app">público</Insignia>}
                {mazo.fuente_url && (
                  <a href={mazo.fuente_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-acento hover:underline">
                    fuente <ExternalLink className="size-3.5" />
                  </a>
                )}
              </div>
            </div>
            {!propio && (
              <Aviso tono="info" titulo={`El mazo de ${mazo.dueno}`}
                     accion={!mazo.sin_lista ? <CopiarAMisMazos mazo={mazo} /> : undefined}>
                Lo compartió para que lo veas. Lo que te falta se calcula con tu colección.
              </Aviso>
            )}
            {mazo.sin_lista ? (
              <Aviso tono="info" titulo="Este mazo no tiene su lista completa">
                Es de antes de que el sistema guardara el mazo entero. Tráela desde su fuente.
              </Aviso>
            ) : (
              <Cifras items={[
                // Sin tasa no hay Dólar Efectivo ni referencia (Reglas #3): $0 sería falso. Un mazo
                // ajeno no se cotiza (2026-12-08): se comparte para mostrarlo.
                ...(costo ? [{ etiqueta: <Concepto termino="costo_completar">Para completarlo</Concepto>, valor: mazo.tasa ? clp(costo.total_clp) : '—',
                  detalle: !mazo.tasa ? 'sin tasa de cambio registrada'
                    : costo.referencia_clp ? `${clp(costo.local_clp)} en tiendas · ${clp(costo.referencia_clp)} referencia CK`
                    : 'precios de tiendas chilenas' }] : []),
                { etiqueta: propio ? 'Le faltan' : 'Te faltan', valor: entero(mazo.faltan), detalle: `de ${entero(mazo.distintas)} cartas (sin básicas)` },
                { etiqueta: 'Cartas', valor: entero(mazo.cartas), detalle: 'comandante y mazo principal' },
              ]} />
            )}
            {propio && !mazo.activo && (
              <Aviso tono="medio" titulo="Este mazo está en pausa">
                Sus cartas no se buscan ni aparecen en Comprar. Reanúdalo cuando quieras completarlo.
              </Aviso>
            )}
            {/* Lo que no calza con el comandante (2026-12-07): sin comandante, ilegal o con cartas
                fuera de su identidad. Se dice arriba, con el botón para arreglarlo. */}
            {propio && !cambiandoComandante && (mazo.avisos_comandante?.length ?? 0) > 0 && (
              <Aviso tono={mazo.avisos_comandante!.some((a) => a.gravedad === 'error') ? 'malo' : 'medio'}
                     titulo={mazo.avisos_comandante!.some((a) => a.codigo === 'sin_comandante')
                       ? 'Este mazo no tiene comandante' : 'El comandante no calza con el mazo'}
                     accion={<Boton tamano="sm" icono={<Crown className="size-4" />} onClick={() => setCambiandoComandante(true)}>
                       {mazo.comandantes.length ? 'Cambiar comandante' : 'Elegir comandante'}
                     </Boton>}>
                {mazo.avisos_comandante!.some((a) => a.codigo === 'sin_comandante')
                  ? 'Se importó sin la sección «Commander». Elígelo para ver su identidad, su imagen y el análisis completo.'
                  : <ListaAvisos avisos={mazo.avisos_comandante!} />}
              </Aviso>
            )}
            {propio && <div className="flex flex-wrap items-start gap-2">
              <Reimportar mazo={mazo} />
              {!mazo.sin_lista && (
                <Boton tamano="sm" variante="fantasma" icono={<Crown className="size-4" />}
                       onClick={() => setCambiandoComandante((c) => !c)} aria-expanded={cambiandoComandante}>
                  Cambiar comandante
                </Boton>
              )}
              <VolverAlComandante mazo={mazo} />
              {!mazo.sin_lista && <Compartir mazo={mazo} />}
              <AccionesDelMazo mazo={mazo} />
            </div>}
            {propio && cambiandoComandante && <CambiarComandante mazo={mazo} alCerrar={() => setCambiandoComandante(false)} />}
            {propio && <PropuestasParaElDueno mazo={mazo} />}
            {propio && <Armado mazo={mazo} />}
            {costo && mazo.tasa != null && mazo.tasa > 0 && !mazo.sin_lista && <DondeComprarlo costo={costo} entradas={mazo.entradas} />}
            {!propio && !mazo.sin_lista && <AyudarAlDueno mazo={mazo} />}
          </div>

          {mazo.sin_lista ? (
            <Tarjeta className="space-y-2 p-4">
              <h2 className="flex items-center gap-2 font-medium"><Shield className="size-4 text-acento" /> <Concepto termino="bracket" /></h2>
              <p className="text-sm text-suave">Trae la lista completa del mazo para analizarlo.</p>
            </Tarjeta>
          ) : (
            <PanelBracket analisis={analisis.data} cargando={analisis.isLoading} error={analisis.error} />
          )}
          {analisis.data && <div className="animate-aparecer"><AnalisisDelMazo analisis={analisis.data} /></div>}
          {!mazo.sin_lista && <ManoDePrueba entradas={mazo.entradas} jugables={jugables} sinCatalogo={sinCatalogo} />}
          {propio && !mazo.sin_lista && <MejorarMazo mazoId={mazo.id}
                                           bracketPropio={analisis.data?.bracket.bracket} />}
        </div>
      </div>

      {!mazo.sin_lista && <ListaDelMazo mazoId={mazo.id} entradas={mazo.entradas} propio={propio} />}
    </div>
  )
}
