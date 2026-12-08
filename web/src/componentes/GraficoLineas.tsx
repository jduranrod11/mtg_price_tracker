// Gráfico de líneas en SVG, sin librería: una serie por carta, eje de tiempo
// diario y un solo eje Y (dos medidas distintas van en dos gráficos, nunca en
// dos ejes). La cruz guía busca la fecha más cercana y el tooltip lista todas
// las series en esa fecha. Colores en orden fijo (`--serie-N`): siguen a la
// carta según su posición en la selección, no a su ranking.

import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'

export interface Serie {
  nombre: string
  puntos: { fecha: string; valor: number | null }[]
}

const MARGEN_BASE = { arriba: 12, derecha: 16, abajo: 26, izquierda: 64 }
// Con rótulos al final de las líneas se reserva lugar a la derecha para ellos.
const ANCHO_ROTULOS = 124
export const MAXIMO_SERIES = 8

export function colorSerie(indice: number): string {
  return `var(--serie-${(indice % MAXIMO_SERIES) + 1})`
}

function dia(fecha: string): number {
  return new Date(`${fecha.slice(0, 10)}T12:00:00`).getTime()
}

/** Marcas "redondas" para el eje Y: 1, 2 o 5 por una potencia de diez. */
function marcas(minimo: number, maximo: number, cantidad = 4): number[] {
  if (minimo === maximo) {
    const margen = Math.abs(minimo) * 0.1 || 1
    minimo -= margen
    maximo += margen
  }
  const paso0 = (maximo - minimo) / cantidad
  const potencia = 10 ** Math.floor(Math.log10(paso0))
  const paso = [1, 2, 5, 10].map((m) => m * potencia).find((p) => p >= paso0) ?? paso0
  const inicio = Math.floor(minimo / paso) * paso
  const valores = []
  for (let v = inicio; v <= maximo + paso * 0.5; v += paso) valores.push(Number(v.toFixed(6)))
  return valores
}

function fechaEje(ms: number): string {
  return new Date(ms).toLocaleDateString('es-CL', { day: '2-digit', month: '2-digit' })
}

export function GraficoLineas({ series, formato, referencia, alto = 260, etiqueta }: {
  series: Serie[]
  formato: (v: number) => string
  referencia?: { valor: number; etiqueta: string }
  alto?: number
  etiqueta: string
}) {
  const contenedor = useRef<HTMLDivElement>(null)
  const [ancho, setAncho] = useState(600)
  const [foco, setFoco] = useState<number | null>(null)

  useEffect(() => {
    const elemento = contenedor.current
    if (!elemento) return
    const observador = new ResizeObserver(([entrada]) => setAncho(Math.max(240, entrada.contentRect.width)))
    observador.observe(elemento)
    return () => observador.disconnect()
  }, [])

  const datos = useMemo(() => {
    const fechas = [...new Set(series.flatMap((s) => s.puntos.map((p) => dia(p.fecha))))].sort((a, b) => a - b)
    const valores = series.flatMap((s) => s.puntos.map((p) => p.valor)).filter((v): v is number => v !== null)
    if (referencia) valores.push(referencia.valor)
    if (!fechas.length || !valores.length) return null
    const ticks = marcas(Math.min(...valores), Math.max(...valores))
    return { fechas, ticks, yMin: ticks[0], yMax: ticks[ticks.length - 1] }
  }, [series, referencia])

  const conRotulos = series.length > 1 && series.length <= 4
  const MARGEN = { ...MARGEN_BASE, derecha: conRotulos ? ANCHO_ROTULOS : MARGEN_BASE.derecha }

  if (!datos) {
    return <p className="py-10 text-center text-sm text-tenue">Sin datos para graficar en este período.</p>
  }

  const internoAncho = ancho - MARGEN.izquierda - MARGEN.derecha
  const internoAlto = alto - MARGEN.arriba - MARGEN.abajo
  const xMin = datos.fechas[0]
  const xMax = datos.fechas[datos.fechas.length - 1]
  const x = (ms: number) => MARGEN.izquierda + (xMax === xMin ? internoAncho / 2 : ((ms - xMin) / (xMax - xMin)) * internoAncho)
  const y = (v: number) => MARGEN.arriba + internoAlto - ((v - datos.yMin) / (datos.yMax - datos.yMin || 1)) * internoAlto

  const trazos = series.map((s) => {
    let d = ''
    let abierto = false
    for (const p of [...s.puntos].sort((a, b) => dia(a.fecha) - dia(b.fecha))) {
      if (p.valor === null) {
        abierto = false
        continue
      }
      d += `${abierto ? 'L' : 'M'}${x(dia(p.fecha)).toFixed(1)},${y(p.valor).toFixed(1)}`
      abierto = true
    }
    return d
  })

  // Rótulo al final de cada línea (hasta cuatro series), separados para que no se pisen.
  const rotulos = conRotulos
    ? series
      .map((s, i) => {
        const ultimo = [...s.puntos].filter((p) => p.valor !== null).sort((a, b) => dia(a.fecha) - dia(b.fecha)).pop()
        return ultimo ? { i, yy: y(ultimo.valor!), xx: x(dia(ultimo.fecha)) } : null
      })
      .filter((r): r is { i: number; yy: number; xx: number } => r !== null)
      .sort((a, b) => a.yy - b.yy)
      .map((r, k, todos) => {
        if (k > 0 && r.yy - todos[k - 1].yy < 12) r.yy = todos[k - 1].yy + 12
        return r
      })
    : []

  const alMover = (evento: PointerEvent<SVGRectElement>) => {
    const caja = evento.currentTarget.getBoundingClientRect()
    const px = evento.clientX - caja.left + MARGEN.izquierda
    let cercana = datos.fechas[0]
    for (const f of datos.fechas) if (Math.abs(x(f) - px) < Math.abs(x(cercana) - px)) cercana = f
    setFoco(cercana)
  }

  const enFoco = foco === null ? [] : series
    .map((s, i) => ({ s, i, p: s.puntos.find((p) => dia(p.fecha) === foco) }))
    .filter((f) => f.p && f.p.valor !== null)
  const tooltipIzquierda = foco !== null && x(foco) > ancho * 0.6

  return (
    <div className="space-y-2">
      {series.length > 1 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-suave" aria-label={`Leyenda: ${etiqueta}`}>
          {series.map((s, i) => (
            <li key={s.nombre} className="flex items-center gap-1.5">
              <span className="h-0.5 w-3.5 rounded" style={{ background: colorSerie(i) }} />
              {s.nombre}
            </li>
          ))}
        </ul>
      )}
      <div ref={contenedor} className="relative">
        {/* max-w-full: sin él, el ancho inicial (600) fija el mínimo de la columna que lo contiene
            y el gráfico nunca se achica en el celular (el observador mide 600 para siempre). */}
        <svg width={ancho} height={alto} role="img" aria-label={etiqueta} className="block max-w-full">
          {datos.ticks.map((t) => (
            <g key={t}>
              <line x1={MARGEN.izquierda} x2={ancho - MARGEN.derecha} y1={y(t)} y2={y(t)} stroke="var(--borde)" strokeWidth={1} />
              <text x={MARGEN.izquierda - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fill-tenue text-[11px]">
                {formato(t)}
              </text>
            </g>
          ))}
          {[xMin, ...(xMax !== xMin ? [(xMin + xMax) / 2, xMax] : [])].map((t) => (
            <text key={t} x={x(t)} y={alto - 6} textAnchor="middle" className="fill-tenue text-[11px]">{fechaEje(t)}</text>
          ))}
          {referencia && (
            <g>
              <line
                x1={MARGEN.izquierda} x2={ancho - MARGEN.derecha} y1={y(referencia.valor)} y2={y(referencia.valor)}
                stroke="var(--suave)" strokeWidth={1} strokeDasharray="4 4"
              />
              <text
                x={ancho - MARGEN.derecha} y={y(referencia.valor) - 5} textAnchor="end"
                stroke="var(--superficie)" strokeWidth={4} paintOrder="stroke" className="fill-suave text-[11px]"
              >
                {referencia.etiqueta}
              </text>
            </g>
          )}
          {trazos.map((d, i) => (
            <path key={series[i].nombre} d={d} fill="none" stroke={colorSerie(i)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {series.map((s, i) =>
            s.puntos.length === 1 && s.puntos[0].valor !== null ? (
              <circle key={s.nombre} cx={x(dia(s.puntos[0].fecha))} cy={y(s.puntos[0].valor)} r={4} fill={colorSerie(i)} stroke="var(--superficie)" strokeWidth={2} />
            ) : null,
          )}
          {rotulos.map((r) => (
            <text key={r.i} x={r.xx + 8} y={r.yy} dy="0.32em" className="fill-suave text-[11px]">
              {series[r.i].nombre.length > 18 ? `${series[r.i].nombre.slice(0, 17)}…` : series[r.i].nombre}
            </text>
          ))}
          {foco !== null && (
            <g>
              <line x1={x(foco)} x2={x(foco)} y1={MARGEN.arriba} y2={MARGEN.arriba + internoAlto} stroke="var(--tenue)" strokeWidth={1} />
              {enFoco.map(({ i, p }) => (
                <circle key={i} cx={x(foco)} cy={y(p!.valor!)} r={4} fill={colorSerie(i)} stroke="var(--superficie)" strokeWidth={2} />
              ))}
            </g>
          )}
          <rect
            x={MARGEN.izquierda} y={MARGEN.arriba} width={internoAncho} height={internoAlto} fill="transparent"
            onPointerMove={alMover} onPointerLeave={() => setFoco(null)}
          />
        </svg>
        {foco !== null && enFoco.length > 0 && (
          <div
            className="pointer-events-none absolute top-2 z-10 min-w-40 rounded-lg border border-borde bg-superficie px-3 py-2 text-xs shadow-lg"
            style={tooltipIzquierda ? { right: ancho - x(foco) + 10 } : { left: x(foco) + 10 }}
          >
            <p className="mb-1 text-tenue">{new Date(foco).toLocaleDateString('es-CL', { day: '2-digit', month: 'long' })}</p>
            {enFoco.map(({ s, i, p }) => (
              <p key={s.nombre} className="flex items-center gap-2">
                <span className="h-0.5 w-3 shrink-0 rounded" style={{ background: colorSerie(i) }} />
                <span className="cifra font-semibold text-texto">{formato(p!.valor!)}</span>
                <span className="truncate text-suave">{s.nombre}</span>
              </p>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

/** Línea mínima sin ejes, para una tabla: la forma de la tendencia y nada más. */
export function Minilinea({ valores, ancho = 96, alto = 24 }: { valores: (number | null)[]; ancho?: number; alto?: number }) {
  const presentes = valores.filter((v): v is number => v !== null)
  if (presentes.length < 2) return <span className="text-xs text-tenue">—</span>
  const minimo = Math.min(...presentes)
  const maximo = Math.max(...presentes)
  const paso = ancho / (valores.length - 1)
  let d = ''
  let abierto = false
  valores.forEach((v, i) => {
    if (v === null) {
      abierto = false
      return
    }
    const yy = alto - 2 - ((v - minimo) / (maximo - minimo || 1)) * (alto - 4)
    d += `${abierto ? 'L' : 'M'}${(i * paso).toFixed(1)},${yy.toFixed(1)}`
    abierto = true
  })
  return (
    <svg width={ancho} height={alto} aria-hidden="true" className="inline-block">
      <path d={d} fill="none" stroke="var(--serie-1)" strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  )
}
