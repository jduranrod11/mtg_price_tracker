// Evolución: ¿y comparado con lo que ha costado? Contexto para decidir, no otro
// semáforo (Reglas #4). Cada punto es el ranking de ese día con los mismos
// supuestos que la portada, así la curva termina en el número del carrito.

import clsx from 'clsx'
import { AlertTriangle, ArrowDownRight, ArrowUpRight, ExternalLink, Minus, Plus, ShieldAlert } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'

import { urlImagen } from '../api/cliente'
import { useDetalleHistorico, useEvolucion, useSalud, useSeries, type ParametrosEvolucion } from '../api/consultas'
import type { Movimiento, ResumenCarta } from '../api/tipos'
import { CartaAsomada } from '../componentes/CartaAsomada'
import { GraficoLineas, MAXIMO_SERIES, Minilinea } from '../componentes/GraficoLineas'
import { ETIQUETA_EVALUACION, Impresion, TONO_EVALUACION } from '../componentes/TablaCarrito'
import { Aviso, Cargando, Insignia, PanelLateral, Progreso, Segmentado, Tarjeta } from '../componentes/ui/base'
import { SeleccionMultiple } from '../componentes/ui/desplegable'
import { clp, entero, fechaCorta, porcentaje, tiendaCorta } from '../lib/formato'
import { useParametros } from '../lib/parametros'

const VENTANAS = [
  { valor: '14', etiqueta: '14 días' },
  { valor: '30', etiqueta: '30 días' },
  { valor: '60', etiqueta: '60 días' },
  { valor: '90', etiqueta: '90 días' },
  { valor: '0', etiqueta: 'Todo' },
]

const UMBRALES = [0.05, 0.1, 0.2, 0.3]

const ICONO_MOVIMIENTO = {
  baja: <ArrowDownRight className="size-4 text-bueno" />,
  alza: <ArrowUpRight className="size-4 text-malo" />,
  nueva: <Plus className="size-4 text-info" />,
  'sin oferta': <Minus className="size-4 text-medio" />,
}

function Seccion({ titulo, descripcion, children, accion }: {
  titulo: string; descripcion?: string; children: ReactNode; accion?: ReactNode
}) {
  return (
    <Tarjeta className="p-4">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">{titulo}</h2>
          {descripcion && <p className="text-sm text-suave">{descripcion}</p>}
        </div>
        {accion}
      </div>
      {children}
    </Tarjeta>
  )
}

function Movimientos({ movimientos, fechas, umbral, alUmbral }: {
  movimientos: Movimiento[]; fechas: string[]; umbral: number; alUmbral: (u: number) => void
}) {
  const conteo = { baja: 0, alza: 0, nueva: 0, 'sin oferta': 0 }
  movimientos.forEach((m) => conteo[m.tipo]++)
  return (
    <Seccion
      titulo="Movimientos desde el snapshot anterior"
      descripcion={fechas.length >= 2
        ? `Del ${fechaCorta(fechas[fechas.length - 2])} al ${fechaCorta(fechas[fechas.length - 1])}. Las bajas primero: son las que hay que mirar antes de que se agoten.`
        : 'Hace falta más de un día con datos para comparar.'}
      accion={
        <label className="flex items-center gap-2 text-sm text-suave">
          Variación mínima
          <select
            value={umbral} onChange={(e) => alUmbral(Number(e.target.value))}
            className="h-8 rounded-md border border-borde bg-superficie px-2 text-sm text-texto"
          >
            {UMBRALES.map((u) => <option key={u} value={u}>{Math.round(u * 100)}%</option>)}
          </select>
        </label>
      }
    >
      <div className="mb-3 flex flex-wrap gap-2 text-sm">
        {(Object.keys(conteo) as Movimiento['tipo'][]).map((t) => (
          <span key={t} className="inline-flex items-center gap-1.5 rounded-lg border border-borde px-2.5 py-1">
            {ICONO_MOVIMIENTO[t]} <span className="cifra font-semibold">{conteo[t]}</span>
            <span className="text-suave">{t === 'sin oferta' ? 'sin oferta' : `${t}s`}</span>
          </span>
        ))}
      </div>
      {movimientos.length === 0 ? (
        <p className="text-sm text-bueno">Sin movimientos sobre el umbral.</p>
      ) : (
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="sticky top-0 bg-superficie text-left text-xs text-tenue">
              <tr className="border-b border-borde">
                <th className="py-2 pr-2 font-medium">Carta</th>
                <th className="py-2 pr-2 font-medium">Tienda</th>
                <th className="py-2 pr-2 text-right font-medium">Antes</th>
                <th className="py-2 pr-2 text-right font-medium">Ahora</th>
                <th className="py-2 pr-2 text-right font-medium">Variación</th>
                <th className="py-2 pr-2 text-right font-medium">Dólar efectivo</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {movimientos.map((m) => (
                <tr key={m.carta} className="border-b border-borde/70 last:border-0">
                  <td className="py-1.5 pr-2"><span className="flex items-center gap-1.5">{ICONO_MOVIMIENTO[m.tipo]} <CartaAsomada nombre={m.carta} /></span></td>
                  <td className="py-1.5 pr-2 text-suave">
                    {m.tienda_anterior && m.tienda && m.tienda_anterior !== m.tienda
                      ? `${tiendaCorta(m.tienda_anterior)} → ${tiendaCorta(m.tienda)}`
                      : tiendaCorta(m.tienda ?? m.tienda_anterior ?? '—')}
                  </td>
                  <td className="cifra py-1.5 pr-2 text-right text-suave">{clp(m.precio_anterior)}</td>
                  <td className="cifra py-1.5 pr-2 text-right">{clp(m.precio_total)}</td>
                  <td className={clsx('cifra py-1.5 pr-2 text-right', m.tipo === 'baja' ? 'text-bueno' : m.tipo === 'alza' ? 'text-malo' : 'text-tenue')}>
                    {porcentaje(m.variacion)}
                  </td>
                  <td className="py-1.5 pr-2 text-right">
                    {m.evaluacion && m.dolar_efectivo !== null && (
                      <Insignia tono={TONO_EVALUACION[m.evaluacion]} className="cifra">{entero(m.dolar_efectivo)}</Insignia>
                    )}
                  </td>
                  <td className="py-1.5 text-right">
                    {m.url && <a href={m.url} target="_blank" rel="noreferrer" className="text-suave hover:text-acento"><ExternalLink className="inline size-4" /></a>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Seccion>
  )
}

function Curvas({ parametros, opciones, porDefecto, umbral }: {
  parametros: ParametrosEvolucion; opciones: string[]; porDefecto: string[]; umbral: number
}) {
  const [elegidas, setElegidas] = useState<string[] | null>(null)
  const seleccion = (elegidas ?? porDefecto).slice(0, MAXIMO_SERIES)
  const { data, isFetching } = useSeries(parametros, seleccion)

  const series = (campo: 'precio_total' | 'dolar_efectivo') =>
    seleccion.map((nombre) => ({
      nombre,
      puntos: (data?.series[nombre] ?? []).map((p) => ({ fecha: p.fecha, valor: p[campo] })),
    }))

  return (
    <Seccion
      titulo="Curvas por carta"
      descripcion={`Por defecto, las ${porDefecto.length} de mejor Dólar Efectivo hoy. Hasta ${MAXIMO_SERIES} a la vez.`}
      accion={
        <SeleccionMultiple
          etiqueta="Cartas" opciones={opciones} seleccion={seleccion}
          alCambiar={(s) => setElegidas(s.slice(0, MAXIMO_SERIES))}
        />
      }
    >
      {seleccion.length === 0 ? (
        <p className="text-sm text-tenue">Elige al menos una carta.</p>
      ) : (
        <div className={clsx('grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-2', isFetching && 'opacity-60 transition')}>
          <div>
            <h3 className="mb-1 text-sm font-medium">Costo real ganador</h3>
            <GraficoLineas series={series('precio_total')} formato={clp} etiqueta="Costo real ganador por día" />
          </div>
          <div>
            <h3 className="mb-1 text-sm font-medium">Dólar efectivo</h3>
            <GraficoLineas
              series={series('dolar_efectivo')} formato={(v) => entero(v)} etiqueta="Dólar efectivo por día"
              referencia={{ valor: umbral, etiqueta: `conveniente < $${umbral}` }}
            />
          </div>
        </div>
      )}
    </Seccion>
  )
}

function Resumen({ resumen, alElegir }: { resumen: ResumenCarta[]; alElegir: (c: string) => void }) {
  const [soloVigentes, setSoloVigentes] = useState(true)
  const filas = soloVigentes ? resumen.filter((r) => r.vigente) : resumen
  const enMinimo = filas.filter((r) => (r.vs_minimo ?? 1) <= 0.005).length

  return (
    <Seccion
      titulo="Resumen del período"
      descripcion={`${enMinimo} de ${filas.length} cartas están hoy en su mínimo del período.`}
      accion={
        <label className="flex items-center gap-2 text-sm text-suave">
          <input type="checkbox" checked={soloVigentes} onChange={(e) => setSoloVigentes(e.target.checked)} className="accent-[var(--acento)]" />
          Solo con oferta hoy
        </label>
      }
    >
      <div className="max-h-[520px] overflow-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="sticky top-0 bg-superficie text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Carta</th>
              <th className="py-2 pr-2 text-right font-medium">Hoy</th>
              <th className="py-2 pr-2 text-right font-medium">Mínimo</th>
              <th className="py-2 pr-2 text-right font-medium">Mediana</th>
              <th className="py-2 pr-2 text-right font-medium">Máximo</th>
              <th className="py-2 pr-2 text-right font-medium">Hoy vs. mín.</th>
              <th className="py-2 pr-2 text-right font-medium">7 días</th>
              <th className="py-2 pr-2 text-right font-medium">Dólar ef.</th>
            </tr>
          </thead>
          <tbody>
            {filas.map((r) => (
              <tr key={r.carta} onClick={() => alElegir(r.carta)} className="cursor-pointer border-b border-borde/70 last:border-0 hover:bg-superficie-2">
                <td className="py-1.5 pr-2">
                  <p className="font-medium"><CartaAsomada nombre={r.carta} enfocable={false} /></p>
                  <p className="text-xs text-tenue">{r.vigente ? tiendaCorta(r.tienda) : `sin oferta desde el ${fechaCorta(r.fecha)}`}</p>
                </td>
                <td className="cifra py-1.5 pr-2 text-right">{clp(r.precio_total)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave" title={`${tiendaCorta(r.tienda_minimo)} · ${fechaCorta(r.fecha_minimo)}`}>{clp(r.minimo)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{clp(r.mediana)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{clp(r.maximo)}</td>
                <td className="cifra py-1.5 pr-2 text-right">
                  {(r.vs_minimo ?? 1) <= 0.005 ? <Insignia tono="bueno">mínimo</Insignia> : porcentaje(r.vs_minimo)}
                </td>
                <td className={clsx('cifra py-1.5 pr-2 text-right', (r.variacion_7d ?? 0) < 0 ? 'text-bueno' : (r.variacion_7d ?? 0) > 0 ? 'text-malo' : 'text-tenue')}>
                  {porcentaje(r.variacion_7d)}
                </td>
                <td className="py-1.5 pr-2 text-right">
                  <Insignia tono={TONO_EVALUACION[r.evaluacion] ?? 'neutro'} className="cifra">
                    {r.dolar_efectivo !== null ? entero(r.dolar_efectivo) : ETIQUETA_EVALUACION.sin_referencia}
                  </Insignia>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Seccion>
  )
}

function DetalleHistorico({ parametros, carta, alCerrar }: {
  parametros: ParametrosEvolucion; carta: string | null; alCerrar: () => void
}) {
  const { data, isLoading } = useDetalleHistorico(parametros, carta)
  if (!carta) return null
  const puntos = data?.puntos ?? []
  const r = data?.resumen
  return (
    <PanelLateral abierto alCerrar={alCerrar} ancho="max-w-3xl" titulo={<h2 className="text-lg font-semibold">{carta}</h2>}>
      {isLoading || !r ? <Cargando /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-5 sm:grid-cols-[160px_minmax(0,1fr)]">
            <img src={urlImagen(carta, puntos[puntos.length - 1]?.edicion)} alt={carta} className="mx-auto w-40 rounded-[8px] shadow" />
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div>
                <p className="text-xs text-tenue">Costo real hoy</p>
                <p className="cifra text-lg font-semibold">{clp(r.precio_total)}</p>
                <p className="cifra text-xs text-suave">{porcentaje(r.variacion_7d)} en 7 días</p>
              </div>
              <div>
                <p className="text-xs text-tenue">Mínimo del período</p>
                <p className="cifra text-lg font-semibold">{clp(r.minimo)}</p>
                <p className="text-xs text-suave">{tiendaCorta(r.tienda_minimo)} · {fechaCorta(r.fecha_minimo)}</p>
              </div>
              <div>
                <p className="text-xs text-tenue">Dólar efectivo hoy</p>
                <p className="cifra text-lg font-semibold">{r.dolar_efectivo !== null ? entero(r.dolar_efectivo) : '—'}</p>
                <p className="cifra text-xs text-suave">mejor visto: {r.mejor_dolar_efectivo !== null ? entero(r.mejor_dolar_efectivo) : '—'}</p>
              </div>
              {!r.vigente && (
                <p className="col-span-3 text-sm text-medio">Sin oferta en el último snapshot: el último dato es del {fechaCorta(r.fecha)}.</p>
              )}
            </div>
          </div>
          <div>
            <h3 className="mb-1 text-sm font-medium">Costo real local contra Card Kingdom (en pesos a la tasa de referencia)</h3>
            <GraficoLineas
              etiqueta="Costo real local contra Card Kingdom"
              formato={clp}
              series={[
                { nombre: 'Costo real local', puntos: puntos.map((p) => ({ fecha: p.fecha, valor: p.precio_total })) },
                { nombre: 'Card Kingdom', puntos: puntos.map((p) => ({ fecha: p.fecha, valor: p.precio_ck_clp })) },
              ]}
            />
          </div>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-tenue">
              <tr className="border-b border-borde">
                <th className="py-2 pr-2 font-medium">Fecha</th>
                <th className="py-2 pr-2 font-medium">Tienda e impresión</th>
                <th className="py-2 pr-2 text-right font-medium">Costo real</th>
                <th className="py-2 pr-2 text-right font-medium">Dólar ef.</th>
              </tr>
            </thead>
            <tbody>
              {[...puntos].reverse().map((p) => (
                <tr key={p.fecha} className="border-b border-borde/70 last:border-0">
                  <td className="cifra py-1.5 pr-2 text-suave">{fechaCorta(p.fecha)}</td>
                  <td className="py-1.5 pr-2">
                    <p>{tiendaCorta(p.tienda)}</p>
                    <Impresion edicion={p.edicion} idioma={p.idioma} estado={p.estado} acabado={p.acabado} />
                  </td>
                  <td className="cifra py-1.5 pr-2 text-right">{clp(p.precio_total)}</td>
                  <td className="py-1.5 pr-2 text-right">
                    <Insignia tono={TONO_EVALUACION[p.evaluacion] ?? 'neutro'} className="cifra">
                      {p.dolar_efectivo !== null ? entero(p.dolar_efectivo) : '—'}
                    </Insignia>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </PanelLateral>
  )
}

function SaludTiendas({ dias }: { dias: number }) {
  const { data, isLoading } = useSalud(dias)
  const porTienda = useMemo(() => {
    const mapa: Record<string, (number | null)[]> = {}
    for (const fila of data?.por_dia ?? []) {
      for (const t of data?.tiendas_grafico ?? []) {
        ;(mapa[t] ??= []).push(typeof fila[t] === 'number' ? (fila[t] as number) : null)
      }
    }
    return mapa
  }, [data])

  if (isLoading || !data) return <Seccion titulo="Salud de las tiendas"><Cargando /></Seccion>
  const caidas = data.tiendas.filter((t) => t.diagnostico === data.diagnosticos?.caida)
  const enBaja = data.tiendas.filter((t) => t.diagnostico === data.diagnosticos?.en_baja)

  return (
    <Seccion
      titulo="Salud de las tiendas"
      descripcion={`Cobertura = cartas con oferta / cartas buscadas. Bajo ${Math.round(data.umbral_cobertura * 100)}% de su referencia (la mediana de sus ${data.ventana_cobertura ?? 10} corridas anteriores), la corrida se descarta como degradada.`}
    >
      <div className="mb-3 space-y-2">
        {caidas.length > 0 && (
          <Aviso tono="malo" icono={<ShieldAlert className="size-5" />} titulo={`Caídas: ${caidas.map((t) => tiendaCorta(t.tienda)).join(', ')}`}>
            Su última corrida quedó bajo el corte; el análisis usa su snapshot anterior.
          </Aviso>
        )}
        {enBaja.length > 0 && (
          <Aviso tono="medio" icono={<AlertTriangle className="size-5" />} titulo={`En baja: ${enBaja.map((t) => `${tiendaCorta(t.tienda)} (${porcentaje(t.tendencia)})`).join(', ')}`}>
            La cobertura viene cayendo: puede ser stock real, o un buscador o HTML que cambió.
          </Aviso>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Tienda</th>
              <th className="py-2 pr-2 font-medium">Diagnóstico</th>
              <th className="py-2 pr-2 text-right font-medium">Cobertura hoy</th>
              <th className="py-2 pr-2 text-right font-medium">Referencia</th>
              <th className="w-40 py-2 pr-2 font-medium">Margen al corte</th>
              <th className="py-2 pr-2 text-right font-medium">Tendencia</th>
              <th className="py-2 pr-2 font-medium">Cobertura por día</th>
            </tr>
          </thead>
          <tbody>
            {data.tiendas.map((t) => (
              <tr key={t.tienda} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 pr-2">{tiendaCorta(t.tienda)}</td>
                <td className="py-1.5 pr-2">
                  <Insignia tono={t.diagnostico === data.diagnosticos?.caida ? 'malo' : t.diagnostico === data.diagnosticos?.en_baja ? 'medio' : 'bueno'}>
                    {t.diagnostico}
                  </Insignia>
                </td>
                <td className="cifra py-1.5 pr-2 text-right">{porcentaje(t.cobertura_actual, false)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{porcentaje(t.referencia_cobertura, false)}</td>
                <td className="py-1.5 pr-2">
                  <div className="flex items-center gap-2">
                    <Progreso fraccion={t.margen ?? 0} tono={(t.margen ?? 1) < 0.7 ? 'medio' : 'bueno'} />
                    <span className="cifra w-9 text-right text-xs text-suave">{t.margen !== null ? t.margen.toFixed(2) : '—'}</span>
                  </div>
                </td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{porcentaje(t.tendencia)}</td>
                <td className="py-1.5 pr-2"><Minilinea valores={porTienda[t.tienda] ?? []} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Seccion>
  )
}

export function Evolucion() {
  const { parametros: supuestos } = useParametros()
  const [ventana, setVentana] = useState('30')
  const [umbral, setUmbral] = useState(0.1)
  const [detalle, setDetalle] = useState<string | null>(null)
  const parametros: ParametrosEvolucion = {
    dias: Number(ventana), canasta: supuestos.canasta, tolerancia: supuestos.tolerancia,
  }
  const { data, error, isLoading, isFetching } = useEvolucion(parametros, umbral)

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmentado etiqueta="Período" opciones={VENTANAS} valor={ventana} alCambiar={setVentana} />
        <p className="text-xs text-tenue">
          Con los supuestos de la portada: {supuestos.canasta} cartas por pedido, {Math.round(supuestos.tolerancia * 100)}% por la preferida.
        </p>
      </div>
      {error && <Aviso tono="malo" titulo="No se pudo cargar la evolución">{error.message}</Aviso>}
      {isLoading && <Cargando texto="Calculando la serie…" />}
      {data && data.fechas.length === 0 && <Aviso titulo="Todavía no hay corridas en ese período." />}
      {data && data.fechas.length > 0 && (
        <div className={clsx('space-y-5', isFetching && 'opacity-70 transition')}>
          <Movimientos movimientos={data.movimientos} fechas={data.fechas} umbral={umbral} alUmbral={setUmbral} />
          <Curvas
            parametros={parametros} opciones={data.resumen.map((r) => r.carta).sort()}
            porDefecto={data.por_defecto} umbral={data.umbral_conveniente}
          />
          <Resumen resumen={data.resumen} alElegir={setDetalle} />
        </div>
      )}
      <SaludTiendas dias={Number(ventana)} />
      <DetalleHistorico parametros={parametros} carta={detalle} alCerrar={() => setDetalle(null)} />
    </div>
  )
}
