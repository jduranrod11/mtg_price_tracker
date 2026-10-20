// Optimizador de pedido: el carrito elige carta por carta y después suma los
// despachos; esto resuelve el conjunto (programación entera exacta, Reglas #7).
// A veces conviene pagar un poco más por una carta en otro pedido si con eso
// ese pedido alcanza el envío gratis o se evita abrir uno nuevo.

import { Download, ExternalLink } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'

import { useOptimizador } from '../api/consultas'
import type { Optimizacion, ParametrosCarrito } from '../api/tipos'
import { clp, tiendaCorta } from '../lib/formato'
import { Aviso, Cargando, PanelLateral, Tarjeta } from './ui/base'

function descargarCsv(resultado: Optimizacion) {
  const encabezado = ['Pedido', 'Carta', 'Edicion', 'Idioma', 'Estado', 'Acabado', 'Precio', 'Cambio', 'URL']
  const escapar = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const filas = resultado.asignacion.map((a) =>
    [a.pedido, a.carta, a.edicion, a.idioma, a.estado, a.acabado, Math.round(a.precio_efectivo), a.cambio ? 'sí' : '', a.url]
      .map(escapar).join(','),
  )
  // BOM para que Excel lea bien los acentos.
  const blob = new Blob(['﻿' + [encabezado.join(','), ...filas].join('\n')], { type: 'text/csv;charset=utf-8' })
  const enlace = document.createElement('a')
  enlace.href = URL.createObjectURL(blob)
  enlace.download = `lista_compra_${new Date().toISOString().slice(0, 10)}.csv`
  enlace.click()
  URL.revokeObjectURL(enlace.href)
}

function Metrica({ etiqueta, valor, detalle }: { etiqueta: string; valor: string; detalle?: string }) {
  return (
    <Tarjeta className="px-4 py-3">
      <p className="text-xs text-tenue">{etiqueta}</p>
      <p className="cifra text-lg font-semibold">{valor}</p>
      {detalle && <p className="cifra text-xs text-suave">{detalle}</p>}
    </Tarjeta>
  )
}

export function Optimizador({ abierto, alCerrar, parametros }: {
  abierto: boolean; alCerrar: () => void; parametros: ParametrosCarrito
}) {
  const [tope, setTope] = useState<number | null>(null)
  const [topeVisible, setTopeVisible] = useState<number | null>(null)
  const { data, isFetching, error } = useOptimizador(parametros, tope, abierto)

  // El slider se mueve libre y el cálculo se pide al soltarlo: cada posición
  // es medio segundo de solver.
  useEffect(() => setTopeVisible(tope), [tope])
  const posibles = data?.pedidos_posibles ?? 0
  const valorSlider = topeVisible ?? posibles

  return (
    <PanelLateral
      abierto={abierto}
      alCerrar={alCerrar}
      ancho="max-w-4xl"
      titulo={
        <div>
          <h2 className="text-lg font-semibold">Optimizador de pedido</h2>
          <p className="text-sm text-suave">En qué pedidos comprar qué para pagar lo menos posible, despachos incluidos.</p>
        </div>
      }
    >
      {error && <Aviso tono="malo" titulo="No se pudo optimizar">{error.message}</Aviso>}
      {!data && isFetching && <Cargando texto="Resolviendo…" />}
      {data && (
        <div className={isFetching ? 'opacity-60 transition' : 'transition'}>
          <ResultadoOptimizacion data={data} tope={tope} control={
            <div className="mt-5">
              <label className="flex items-center justify-between text-sm">
                <span>Máximo de pedidos distintos</span>
                <span className="cifra font-medium">{valorSlider >= posibles ? 'sin tope' : valorSlider}</span>
              </label>
              <input
                type="range" min={1} max={Math.max(posibles, 1)} value={valorSlider}
                onChange={(e) => setTopeVisible(Number(e.target.value))}
                onPointerUp={() => setTope(topeVisible !== null && topeVisible < posibles ? topeVisible : null)}
                onKeyUp={() => setTope(topeVisible !== null && topeVisible < posibles ? topeVisible : null)}
                className="mt-2 w-full accent-[var(--acento)]"
              />
              <p className="text-xs text-tenue">Coordinar con veinte vendedores no es gratis aunque el despacho lo sea: bajar el tope muestra cuánto cuesta la comodidad.</p>
            </div>
          } />
        </div>
      )}
    </PanelLateral>
  )
}

/** El resultado del solver, sin pedirlo: lo comparten la app y la foto del móvil. */
export function ResultadoOptimizacion({ data, tope, control }: {
  data: Optimizacion; tope: number | null; control?: ReactNode
}) {
  return (
    <>
      {!data.factible ? (
        <Aviso tono="medio" titulo={`No se pueden comprar todas en ${tope} pedidos`}>Sube el tope.</Aviso>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Metrica
              etiqueta="Total optimizado" valor={clp(data.total)}
              detalle={data.ahorro ? `ahorras ${clp(data.ahorro)}` : 'igual que carta por carta'}
            />
            <Metrica etiqueta="Carta por carta" valor={clp(data.total_ranking)} />
            <Metrica etiqueta="Pedidos" valor={String(data.pedidos.length)} />
            <Metrica etiqueta="Cartas que cambian" valor={String(data.cambios)} />
          </div>
          {!data.optimo && (
            <p className="mt-2 text-xs text-medio">El solver no cerró con óptimo probado; es la mejor asignación encontrada.</p>
          )}
        </>
      )}


      {control}

      {data.factible && (
        <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_1.4fr]">
          <section>
            <h3 className="mb-2 font-semibold">Pedidos</h3>
            <ul className="divide-y divide-borde/70 text-sm">
              {data.pedidos.map((p) => (
                <li key={p.pedido} className="flex justify-between gap-3 py-1.5">
                  <span className="truncate">{tiendaCorta(p.pedido)} <span className="text-tenue">· {p.cartas}</span></span>
                  <span className="cifra">{clp(p.total)}</span>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="mb-2 font-semibold">Qué cambia respecto del carrito</h3>
            {data.cambios === 0 ? (
              <p className="text-sm text-bueno">Nada: el carrito carta por carta ya es el óptimo.</p>
            ) : (
              <ul className="divide-y divide-borde/70 text-sm">
                {data.asignacion.filter((a) => a.cambio).map((a) => (
                  <li key={a.carta} className="py-1.5">
                    <p className="flex justify-between gap-2">
                      <span className="truncate font-medium">{a.carta}</span>
                      <span className="cifra">{clp(a.precio_efectivo)}</span>
                    </p>
                    <p className="text-xs text-suave">
                      {tiendaCorta(a.pedido_ranking ?? '—')} → <span className="text-texto">{tiendaCorta(a.pedido)}</span>
                      {a.sobreprecio ? <span className="text-medio"> · paga {clp(a.sobreprecio)} más</span> : null}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {data.factible && (
        <section className="mt-6">
          <div className="mb-2 flex items-center justify-between">
            <h3 className="font-semibold">Lista de compra</h3>
            <button
              type="button" onClick={() => descargarCsv(data)}
              className="inline-flex items-center gap-1.5 text-sm text-acento hover:underline"
            >
              <Download className="size-4" /> Descargar CSV
            </button>
          </div>
          <table className="w-full text-sm">
            <tbody>
              {data.asignacion.map((a) => (
                <tr key={a.carta} className="border-b border-borde/70 last:border-0">
                  <td className="py-1.5 pr-2 text-suave">{tiendaCorta(a.pedido)}</td>
                  <td className="py-1.5 pr-2">{a.carta}</td>
                  <td className="py-1.5 pr-2 text-xs text-suave">{a.idioma}/{a.estado}</td>
                  <td className="cifra py-1.5 pr-2 text-right">{clp(a.precio_efectivo)}</td>
                  <td className="py-1.5 text-right">
                    {a.url && (
                      <a href={a.url} target="_blank" rel="noreferrer" className="text-suave hover:text-acento">
                        <ExternalLink className="inline size-4" />
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  )
}
