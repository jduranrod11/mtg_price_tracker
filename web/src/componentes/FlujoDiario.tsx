// El flujo diario en un solo bloque, arriba del carrito: ¿los precios están al
// día? Si no, el siguiente paso —renovar el pase de Card Kingdom, correr todas
// las tiendas, o las dos cosas encadenadas— está a un clic, y el avance se ve
// ahí mismo sin cambiar de pantalla.

import { AlertTriangle, CheckCircle2, KeyRound, RefreshCw, StopCircle, XCircle } from 'lucide-react'
import { Link } from 'react-router-dom'

import {
  useAvanceCorrida,
  useCancelarCorrida,
  useCancelarRenovacion,
  useIniciarCorrida,
  useRecargarAlTerminar,
  useRenovarPase,
} from '../api/consultas'
import type { Estado } from '../api/tipos'
import { duracion, fechaCorta, haceHoras } from '../lib/formato'
import { Aviso, Boton, Progreso, Tarjeta } from './ui/base'

// Cuánto tiempo después de terminar se sigue mostrando el resultado.
const MINUTOS_RESULTADO = 15

function ErrorAccion({ error }: { error: Error | null }) {
  return error ? <p className="mt-2 text-sm text-malo">{error.message}</p> : null
}

function CorridaEnVivo({ estado }: { estado: Estado }) {
  const { data: avance } = useAvanceCorrida(true)
  const cancelar = useCancelarCorrida()
  const tiendas = avance?.tiendas ?? []
  const fraccion = tiendas.length ? tiendas.reduce((s, t) => s + t.fraccion, 0) / tiendas.length : 0
  const externa = estado.corrida_externa !== null

  return (
    <Tarjeta className="p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <RefreshCw className="size-5 animate-spin text-acento" />
          <div>
            <p className="font-medium">
              Actualizando precios{externa ? ' (corrida programada)' : ''}…
            </p>
            <p className="cifra text-sm text-suave">
              {avance ? (
                <>
                  {avance.resumen.terminadas}/{avance.resumen.total} tiendas listas ·{' '}
                  {avance.resumen.ofertas.toLocaleString('es-CL')} ofertas ·{' '}
                  {duracion(avance.duracion_s)}
                </>
              ) : 'Levantando los extractores…'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/actualizar" className="text-sm text-acento hover:underline">Ver detalle</Link>
          {!externa && (
            <Boton
              tamano="sm" variante="peligro" icono={<StopCircle className="size-4" />}
              cargando={cancelar.isPending} onClick={() => cancelar.mutate()}
            >
              Cancelar
            </Boton>
          )}
        </div>
      </div>
      <Progreso fraccion={fraccion} className="mt-3" />
      {avance?.avance && <p className="mt-2 truncate text-xs text-tenue">{avance.avance}</p>}
    </Tarjeta>
  )
}

function RenovacionEnVivo({ estado }: { estado: Estado }) {
  const cancelar = useCancelarRenovacion()
  return (
    <Aviso
      tono="info"
      icono={<KeyRound className="size-5 animate-pulse" />}
      titulo="Renovando el pase de Card Kingdom…"
      accion={
        <Boton tamano="sm" variante="peligro" cargando={cancelar.isPending} onClick={() => cancelar.mutate()}>
          Cancelar
        </Boton>
      }
    >
      Se abrió Google Chrome en este equipo. Déjalo abierto y, si Cloudflare muestra un desafío,
      resuélvelo ahí ({duracion(estado.renovacion.duracion_s)}).
      {estado.encadenada.pendiente && ' Apenas quede listo se actualizan todas las tiendas.'}
    </Aviso>
  )
}

function ResultadoReciente({ estado }: { estado: Estado }) {
  const { corrida, renovacion } = estado
  const reciente = (fin: string | null) =>
    fin !== null && Date.now() - new Date(fin).getTime() < MINUTOS_RESULTADO * 60_000

  if (corrida.hubo && reciente(corrida.fin)) {
    if (corrida.exitosa)
      return <p className="flex items-center gap-1.5 text-sm text-bueno"><CheckCircle2 className="size-4" /> Precios actualizados en {duracion(corrida.duracion_s)}.</p>
    if (corrida.cancelada)
      return <p className="text-sm text-medio">Actualización cancelada tras {duracion(corrida.duracion_s)}.</p>
    return (
      <p className="flex items-center gap-1.5 text-sm text-malo">
        <XCircle className="size-4" /> La actualización falló (código {corrida.codigo_salida}).{' '}
        <Link to="/actualizar" className="underline">Ver el registro</Link>
      </p>
    )
  }
  if (renovacion.hubo && reciente(renovacion.fin) && renovacion.fallida)
    return (
      <p className="flex items-center gap-1.5 text-sm text-malo">
        <XCircle className="size-4" /> No se pudo renovar el pase; el anterior queda intacto.{' '}
        <Link to="/actualizar" className="underline">Ver el motivo</Link>
      </p>
    )
  return null
}

export function FlujoDiario({ estado }: { estado: Estado }) {
  const corriendo = estado.corrida.corriendo || estado.corrida_externa !== null
  useRecargarAlTerminar(corriendo)
  const iniciar = useIniciarCorrida()
  const renovar = useRenovarPase()

  if (corriendo) return <CorridaEnVivo estado={estado} />
  if (estado.renovacion.corriendo) return <RenovacionEnVivo estado={estado} />

  const { frescura, cache_ck, pase } = estado
  const datos = `Precios de las tiendas ${haceHoras(frescura.datos_horas)}`
  const benchmark = frescura.benchmark_fecha
    ? `benchmark de Card Kingdom del ${fechaCorta(frescura.benchmark_fecha)}`
    : 'sin benchmark de Card Kingdom'

  if (estado.flujo.pase === 'renovar') {
    const motivo = !pase.existe
      ? 'no hay pase guardado'
      : `el pase tiene ${Math.round(pase.horas ?? 0)} h y no duran más de ${pase.vida_horas}`
    return (
      <div className="space-y-2">
        <Aviso
          tono="medio"
          icono={<AlertTriangle className="size-5" />}
          titulo="Los precios están desactualizados"
          accion={
            <div className="flex shrink-0 flex-wrap gap-2">
              <Boton
                variante="primario" icono={<RefreshCw className="size-4" />}
                cargando={renovar.isPending && renovar.variables === true}
                onClick={() => renovar.mutate(true)}
              >
                Renovar pase y actualizar todo
              </Boton>
              <Boton
                variante="secundario" cargando={renovar.isPending && renovar.variables === false}
                onClick={() => renovar.mutate(false)}
              >
                Solo renovar
              </Boton>
            </div>
          }
        >
          {datos}; el pricelist de Card Kingdom en caché es del {fechaCorta(cache_ck.fecha_pricelist)} y{' '}
          {motivo}. Renovarlo abre Chrome en este equipo.
        </Aviso>
        <ErrorAccion error={renovar.error} />
        <ResultadoReciente estado={estado} />
      </div>
    )
  }

  if (estado.flujo.corrida === 'recomendada') {
    return (
      <div className="space-y-2">
        <Aviso
          tono="info"
          icono={<RefreshCw className="size-5" />}
          titulo={`${datos}`}
          accion={
            <Boton
              variante="primario" icono={<RefreshCw className="size-4" />}
              cargando={iniciar.isPending} onClick={() => iniciar.mutate(null)}
            >
              Actualizar todas las tiendas
            </Boton>
          }
        >
          {estado.benchmark_viejo
            ? `El ${benchmark} tiene ${frescura.benchmark_dias} días. `
            : `Con ${benchmark}. `}
          La corrida tarda unos 30 minutos y puedes seguir usando la app mientras tanto.
        </Aviso>
        <ErrorAccion error={iniciar.error} />
        <ResultadoReciente estado={estado} />
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-suave">
      <span className="flex items-center gap-1.5 text-bueno">
        <CheckCircle2 className="size-4" /> Datos al día
      </span>
      <span>{datos} · {benchmark}</span>
      <ResultadoReciente estado={estado} />
    </div>
  )
}
