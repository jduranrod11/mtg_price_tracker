// Operar el tracker en detalle: de cuándo es cada dato, el pase de Card
// Kingdom, la corrida programada y el tablero en vivo por tienda. La portada
// ya resuelve el caso diario; esto es para mirar de cerca o acotar la corrida.

import clsx from 'clsx'
import {
  AlertTriangle, CalendarClock, CheckCircle2, Database, Download, FileText, KeyRound, Pause, RefreshCw, Search, StopCircle,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { useState, type ReactNode } from 'react'

import {
  useAvanceCorrida,
  useCancelarCorrida,
  useCancelarRenovacion,
  useEstado,
  useGenerarReporte,
  useIniciarCorrida,
  useRecargarAlTerminar,
  useRenovacion,
  useRenovarPase,
  useReporte,
  useTiendas,
} from '../api/consultas'
import type { AvanceCorrida, Estado, ProgresoTienda, Tienda } from '../api/tipos'
import { Aviso, Boton, Cargando, Insignia, Progreso, Tarjeta } from '../componentes/ui/base'
import { duracion, fechaCorta, fechaHora, haceHoras, tiendaCorta } from '../lib/formato'

function Indicador({ icono, titulo, valor, detalle, tono }: {
  icono: ReactNode; titulo: string; valor: string; detalle?: ReactNode; tono: 'bueno' | 'medio' | 'malo'
}) {
  const color = { bueno: 'text-bueno', medio: 'text-medio', malo: 'text-malo' }[tono]
  return (
    <Tarjeta className="p-4">
      <div className="flex items-center gap-2 text-sm text-suave">
        <span className={color}>{icono}</span> {titulo}
      </div>
      <p className="mt-1 text-lg font-semibold">{valor}</p>
      {detalle && <div className="text-xs text-tenue">{detalle}</div>}
    </Tarjeta>
  )
}

function ChequeosPrevios({ estado }: { estado: Estado }) {
  if (estado.tasa && estado.cartas_activas > 0) return null
  return (
    <Aviso tono="malo" icono={<AlertTriangle className="size-5" />} titulo="La corrida abortaría">
      {!estado.tasa && <>No hay tasa CLP/USD vigente: regístrala en <Link to="/ajustes/tasa" className="underline">Ajustes</Link>. </>}
      {estado.cartas_activas === 0 && <>No hay cartas activas en la wishlist: cárgalas en <Link to="/ajustes/wishlist" className="underline">Ajustes</Link>.</>}
    </Aviso>
  )
}

function Reporte() {
  const { data } = useReporte()
  const generar = useGenerarReporte()
  return (
    <Tarjeta className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div>
        <h2 className="flex items-center gap-2 font-semibold"><FileText className="size-4" /> Reporte del día</h2>
        <p className="text-sm text-suave">
          El Top 5 de oportunidades en Markdown, el mismo que deja cada corrida en <code>reportes/</code>.
          Regenéralo si cambiaste la tasa o una condición de tienda.
        </p>
        {generar.error && <p className="mt-1 text-sm text-malo">{generar.error.message}</p>}
      </div>
      <div className="flex gap-2">
        <Boton cargando={generar.isPending} onClick={() => generar.mutate()}>{data?.existe ? 'Regenerar' : 'Generar'}</Boton>
        {data?.existe && (
          <a href="/api/reporte/descarga" className="inline-flex h-10 items-center gap-2 rounded-lg bg-acento px-4 text-sm font-medium text-acento-texto hover:brightness-110">
            <Download className="size-4" /> Descargar
          </a>
        )}
      </div>
    </Tarjeta>
  )
}

function Indicadores({ estado }: { estado: Estado }) {
  const { frescura, cache_ck, pase, tarea } = estado
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Indicador
        icono={<Database className="size-4" />} titulo="Precios de las tiendas"
        valor={haceHoras(frescura.datos_horas)}
        tono={estado.datos_viejos ? 'medio' : 'bueno'}
        detalle={`Se proponen de nuevo pasadas ${estado.horas_datos_viejos} h`}
      />
      <Indicador
        icono={<CalendarClock className="size-4" />} titulo="Benchmark Card Kingdom"
        valor={frescura.benchmark_fecha ? fechaCorta(frescura.benchmark_fecha) : 'sin datos'}
        tono={estado.benchmark_viejo ? 'malo' : cache_ck.desactualizada ? 'medio' : 'bueno'}
        detalle={cache_ck.horas !== null
          ? `Caché bajado ${haceHoras(cache_ck.horas)} (pricelist del ${fechaCorta(cache_ck.fecha_pricelist)})`
          : 'No hay caché del pricelist'}
      />
      <Indicador
        icono={<KeyRound className="size-4" />} titulo="Pase de Cloudflare"
        valor={!pase.existe ? 'no hay' : pase.horas === null ? 'sin fecha' : pase.util ? `${Math.round(pase.horas)} h` : 'vencido'}
        tono={pase.util ? 'bueno' : cache_ck.desactualizada ? 'malo' : 'medio'}
        detalle={`No duran más de ${pase.vida_horas} h; solo hace falta si el caché pasó las ${cache_ck.horas_frescura} h`}
      />
      <Indicador
        icono={<RefreshCw className="size-4" />} titulo="Corrida programada"
        valor={!tarea.existe ? 'no hay' : tarea.estado === 'Disabled' ? 'deshabilitada' : `a las ${tarea.hora}`}
        tono={!tarea.existe || tarea.estado === 'Disabled' ? 'medio' : tarea.ultima_fallo ? 'malo' : 'bueno'}
        detalle={!tarea.existe
          ? <>Prográmala con <code>uv run scripts/programar_corrida.py</code></>
          : tarea.ultima
            ? `Última: ${fechaHora(tarea.ultima)}${tarea.ultima_fallo ? ` · falló (código ${tarea.ultimo_resultado})` : ' · bien'}`
            : 'Todavía no corrió'}
      />
    </div>
  )
}

function PanelPase({ estado }: { estado: Estado }) {
  const corriendo = estado.renovacion.corriendo
  const { data: renovacion } = useRenovacion(corriendo)
  const renovar = useRenovarPase()
  const cancelar = useCancelarRenovacion()
  const iniciar = useIniciarCorrida()
  const { data: tiendas } = useTiendas()
  const ck = tiendas?.find((t) => t.activa && t.url.includes('cardkingdom'))
  // Con el pase vencido la corrida no bajaría nada: el atajo solo aparece
  // cuando de verdad va a traer un pricelist nuevo.
  const atajoCk = ck && estado.pase.util && estado.cache_ck.desactualizada && !estado.corrida.corriendo && !corriendo
  const mostrarLog = corriendo || (renovacion?.hubo && renovacion.fallida)

  return (
    <Tarjeta className="p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold"><KeyRound className="size-4" /> Pase de Card Kingdom</h2>
          <p className="text-sm text-suave">
            Abre Google Chrome en este equipo y espera a que Cloudflare emita el pase (casi siempre
            segundos). Es lo mismo que <code>uv run scripts/renovar_pase.py</code>.
          </p>
        </div>
        {corriendo ? (
          <Boton variante="peligro" icono={<StopCircle className="size-4" />} cargando={cancelar.isPending} onClick={() => cancelar.mutate()}>
            Cancelar
          </Boton>
        ) : (
          <div className="flex gap-2">
            <Boton
              variante={estado.flujo.pase === 'renovar' ? 'primario' : 'secundario'}
              cargando={renovar.isPending && renovar.variables === false}
              disabled={estado.corrida.corriendo}
              onClick={() => renovar.mutate(false)}
            >
              Renovar el pase
            </Boton>
            <Boton
              variante="secundario"
              cargando={renovar.isPending && renovar.variables === true}
              disabled={estado.corrida.corriendo}
              onClick={() => renovar.mutate(true)}
            >
              Renovar y actualizar todo
            </Boton>
          </div>
        )}
      </div>
      {renovar.error && <p className="mt-2 text-sm text-malo">{renovar.error.message}</p>}
      {atajoCk && (
        <div className="mt-3 flex flex-wrap items-center gap-3 rounded-lg bg-acento-suave px-3 py-2 text-sm">
          <span>El pase sirve y el pricelist en caché está vencido.</span>
          <Boton tamano="sm" variante="primario" cargando={iniciar.isPending} onClick={() => iniciar.mutate([ck.nombre])}>
            Bajar el pricelist y actualizar solo Card Kingdom
          </Boton>
          {iniciar.error && <span className="text-malo">{iniciar.error.message}</span>}
        </div>
      )}
      {corriendo && (
        <p className="mt-3 flex items-center gap-2 text-sm text-info">
          <RefreshCw className="size-4 animate-spin" /> Esperando el pase · {duracion(estado.renovacion.duracion_s)}
          {estado.encadenada.pendiente && ' · al terminar se actualizan todas las tiendas'}
        </p>
      )}
      {mostrarLog && renovacion && renovacion.log.length > 0 && (
        <pre className="mt-3 max-h-48 overflow-auto rounded-lg bg-superficie-2 p-3 text-xs text-suave">
          {renovacion.log.join('\n')}
        </pre>
      )}
    </Tarjeta>
  )
}

/**
 * Cada tienda es una carta en la mesa: derecha mientras busca y **girada** cuando termina, como
 * una carta que ya hizo lo suyo este turno. Se lee de un vistazo cuántas faltan.
 */
export function TarjetaTienda({ progreso }: { progreso: ProgresoTienda }) {
  const terminada = progreso.estado === 'terminada'
  return (
    <div className="rounded-lg border border-borde p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span aria-hidden className={`dorso-mini shrink-0 ${terminada ? 'girada' : ''}`} />
          <p className="truncate text-sm font-medium">{tiendaCorta(progreso.nombre)}</p>
        </div>
        {terminada ? (
          <CheckCircle2 className="size-4 shrink-0 text-bueno" />
        ) : progreso.bloqueos ? (
          <span title={`${progreso.bloqueos} bloqueo(s) 429: reintentando con backoff`}><AlertTriangle className="size-4 shrink-0 text-medio" /></span>
        ) : progreso.estado === 'buscando' ? (
          <Search className="size-4 shrink-0 animate-pulse text-acento" />
        ) : (
          <Pause className="size-4 shrink-0 text-tenue" />
        )}
      </div>
      <Progreso fraccion={progreso.fraccion} tono={terminada ? 'bueno' : progreso.bloqueos ? 'medio' : 'acento'} className="mt-2" />
      <p className="cifra mt-1.5 text-xs text-suave">
        {terminada
          ? `${progreso.total} cartas · listo`
          : progreso.total ? `${progreso.buscadas} de ${progreso.total} cartas` : 'Conectando…'}
      </p>
      <p className="cifra text-xs text-tenue">
        {progreso.cartas_con_stock} con stock · {progreso.ofertas} ofertas
      </p>
      {progreso.estado === 'buscando' && progreso.ultima_carta && (
        <p className="truncate text-xs text-tenue" title={progreso.ultima_carta}>
          buscando <span className="font-titulo text-suave italic">{progreso.ultima_carta}</span>
        </p>
      )}
    </div>
  )
}

export function Registro({ avance }: { avance: Pick<AvanceCorrida, 'fallida' | 'log' | 'lineas_log'> }) {
  const [abierto, setAbierto] = useState(avance.fallida)
  if (!avance.log.length) return null
  return (
    <div className="mt-4">
      <button type="button" onClick={() => setAbierto((a) => !a)} className="text-sm text-acento hover:underline">
        {abierto ? 'Ocultar' : 'Ver'} registro ({avance.lineas_log} líneas)
      </button>
      <a href="/api/corridas/actual/registro" className="ml-4 text-sm text-acento hover:underline">Descargar completo</a>
      {abierto && (
        <pre className="mt-2 max-h-80 overflow-auto rounded-lg bg-superficie-2 p-3 text-xs leading-relaxed text-suave">
          {avance.log.join('\n')}
        </pre>
      )}
    </div>
  )
}

function Seleccion({ tiendas, elegidas, alCambiar }: {
  tiendas: Tienda[]; elegidas: Set<string>; alCambiar: (s: Set<string>) => void
}) {
  const activas = tiendas.filter((t) => t.activa)
  return (
    <div>
      <div className="mb-2 flex items-center gap-3 text-sm">
        <span className="text-suave">{elegidas.size} de {activas.length} tiendas</span>
        <button type="button" className="text-acento hover:underline" onClick={() => alCambiar(new Set(activas.map((t) => t.nombre)))}>Todas</button>
        <button type="button" className="text-acento hover:underline" onClick={() => alCambiar(new Set())}>Ninguna</button>
      </div>
      <div className="flex flex-wrap gap-2">
        {tiendas.map((t) => {
          const marcada = elegidas.has(t.nombre)
          return (
            <button
              key={t.nombre}
              type="button"
              disabled={!t.activa}
              title={t.activa ? undefined : 'Desactivada: se reactiva en Ajustes'}
              onClick={() => {
                const nuevas = new Set(elegidas)
                if (marcada) nuevas.delete(t.nombre)
                else nuevas.add(t.nombre)
                alCambiar(nuevas)
              }}
              className={clsx(
                'rounded-full border px-3 py-1 text-sm transition',
                !t.activa && 'cursor-not-allowed border-dashed border-borde text-tenue line-through',
                t.activa && marcada && 'border-acento/50 bg-acento-suave text-acento',
                t.activa && !marcada && 'border-borde text-suave hover:text-texto',
              )}
            >
              {tiendaCorta(t.nombre)}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function PanelCorrida({ estado }: { estado: Estado }) {
  const corriendo = estado.corrida.corriendo || estado.corrida_externa !== null
  useRecargarAlTerminar(corriendo)
  const { data: avance } = useAvanceCorrida(corriendo)
  const { data: tiendas } = useTiendas()
  const iniciar = useIniciarCorrida()
  const cancelar = useCancelarCorrida()
  const [elegidas, setElegidas] = useState<Set<string> | null>(null)

  const activas = (tiendas ?? []).filter((t) => t.activa)
  const seleccion = elegidas ?? new Set(activas.map((t) => t.nombre))
  const todas = seleccion.size === activas.length

  return (
    <Tarjeta className="p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold"><RefreshCw className="size-4" /> Corrida de precios</h2>
          <p className="text-sm text-suave">
            El mismo pipeline que <code>uv run main.py</code>: tiendas en paralelo, cartas de a una con
            pausas de cortesía. Unos 30 minutos; puedes cerrar la pestaña y sigue en el servidor.
          </p>
        </div>
        {corriendo ? (
          estado.corrida_externa === null && (
            <Boton variante="peligro" icono={<StopCircle className="size-4" />} cargando={cancelar.isPending} onClick={() => cancelar.mutate()}>
              Cancelar
            </Boton>
          )
        ) : (
          <Boton
            variante="primario" icono={<RefreshCw className="size-4" />}
            cargando={iniciar.isPending}
            disabled={seleccion.size === 0 || estado.renovacion.corriendo}
            onClick={() => iniciar.mutate(todas ? null : [...seleccion])}
          >
            {todas ? 'Actualizar todas las tiendas' : `Actualizar ${seleccion.size} tienda${seleccion.size === 1 ? '' : 's'}`}
          </Boton>
        )}
      </div>
      {iniciar.error && <p className="mt-2 text-sm text-malo">{iniciar.error.message}</p>}
      {estado.renovacion.corriendo && !corriendo && (
        <p className="mt-2 text-sm text-suave">Esperando a que termine la renovación del pase.</p>
      )}

      {corriendo && avance ? (
        <div className="mt-4">
          <div className="cifra mb-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <span>⏱ {duracion(avance.duracion_s)}</span>
            <span>{avance.resumen.terminadas}/{avance.resumen.total} tiendas listas</span>
            <span>{avance.resumen.cartas_con_stock} cartas con stock</span>
            <span>{avance.resumen.ofertas.toLocaleString('es-CL')} ofertas</span>
            {avance.origen === 'externa' && <Insignia tono="info">corrida programada</Insignia>}
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {avance.tiendas.map((t) => <TarjetaTienda key={t.nombre} progreso={t} />)}
          </div>
          {avance.avance && <p className="mt-3 truncate text-xs text-tenue">{avance.avance}</p>}
          <Registro avance={avance} />
        </div>
      ) : (
        <div className="mt-4">
          {tiendas ? <Seleccion tiendas={tiendas} elegidas={seleccion} alCambiar={setElegidas} /> : <Cargando />}
          {avance?.hubo && (
            <div className="mt-4 border-t border-borde pt-3 text-sm text-suave">
              Última corrida desde la app: {fechaHora(avance.inicio)} · {duracion(avance.duracion_s)} ·{' '}
              {avance.exitosa ? <span className="text-bueno">terminó bien</span>
                : avance.cancelada ? <span className="text-medio">cancelada</span>
                  : <span className="text-malo">falló (código {avance.codigo_salida})</span>}
              <Registro avance={avance} />
            </div>
          )}
        </div>
      )}
    </Tarjeta>
  )
}

function Frescura({ estado }: { estado: Estado }) {
  return (
    <Tarjeta className="p-4">
      <h2 className="mb-2 font-semibold">Última actualización por tienda</h2>
      <ul className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
        {estado.frescura.tiendas.map((t) => (
          <li key={t.tienda} className="flex justify-between gap-3 border-b border-borde/60 py-1">
            <span className="truncate">{tiendaCorta(t.tienda)}{t.benchmark && <span className="text-tenue"> · pricelist</span>}</span>
            <span className={clsx('cifra shrink-0', t.atrasada ? 'text-medio' : 'text-suave')}>
              {/* El pricelist trae solo el día: "hace 23 h" sería una precisión que no existe. */}
              {t.benchmark ? `del ${fechaCorta(estado.frescura.benchmark_fecha ?? t.ultima)}` : haceHoras(t.horas)}
            </span>
          </li>
        ))}
      </ul>
    </Tarjeta>
  )
}

export function Actualizar() {
  const { data: estado, error } = useEstado()
  if (error) return <Aviso tono="malo" titulo="No se pudo leer el estado">{error.message}</Aviso>
  if (!estado) return <Cargando />
  return (
    <div className="space-y-5">
      <ChequeosPrevios estado={estado} />
      <Indicadores estado={estado} />
      <PanelCorrida estado={estado} />
      <PanelPase estado={estado} />
      <Reporte />
      <Frescura estado={estado} />
    </div>
  )
}
