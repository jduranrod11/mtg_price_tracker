// Compras: lo registrado con «La compré» (`compras.md`), con lo que valía cada cosa el día de la
// compra. Cuánto se gastó, cuánto habría costado en Card Kingdom, el ahorro y el Dólar Efectivo
// de lo pagado, por tienda, por mes y por persona. Los números vienen del servidor
// (`src/analytics/compras.py`): acá solo se muestran.

import clsx from 'clsx'
import { ShoppingBag, Undo2 } from 'lucide-react'
import { useState } from 'react'

import { useAnularCompra, useCompras, usePersonas } from '../api/consultas'
import type { Compra, GrupoCompras } from '../api/tipos'
import { Impresion } from '../componentes/TablaCarrito'
import { Aviso, Boton, Cargando, Segmentado, Tarjeta } from '../componentes/ui/base'
import { clp, entero, tiendaCorta } from '../lib/formato'
import { Kpi } from './Comprar'

const TODOS = '__todos__'
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']

function nombreMes(clave: string): string {
  const [anio, mes] = clave.split('-')
  return `${MESES[Number(mes) - 1] ?? mes} ${anio}`
}

/** Un monto con signo: «−$148» y no «$-148». */
function conSigno(monto: number): string {
  return monto < 0 ? `−${clp(-monto)}` : clp(monto)
}

function fecha(iso: string): string {
  return new Date(iso).toLocaleDateString('es-CL', { day: 'numeric', month: 'short', year: 'numeric' })
}

function TablaGrupos({ titulo, grupos, etiqueta, destacada }: {
  titulo: string; grupos: GrupoCompras[]; etiqueta: (clave: string) => string; destacada?: string | null
}) {
  if (!grupos.length) return null
  return (
    <Tarjeta className="overflow-x-auto p-4">
      <h3 className="mb-2 font-semibold">{titulo}</h3>
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-tenue">
          <tr className="border-b border-borde">
            <th className="py-1.5 pr-3 font-medium" />
            <th className="py-1.5 pr-3 text-right font-medium">Compras</th>
            <th className="py-1.5 pr-3 text-right font-medium">Gastado</th>
            <th className="py-1.5 pr-3 text-right font-medium">Ahorro vs. CK</th>
            <th className="py-1.5 text-right font-medium" title="Pesos pagados por cada dólar de valor de mercado">Dólar efectivo</th>
          </tr>
        </thead>
        <tbody className="cifra">
          {grupos.map((g) => (
            <tr key={g.clave} className="border-b border-borde/70 last:border-0">
              <td className="py-1.5 pr-3 font-sans">
                {etiqueta(g.clave)}
                {destacada === g.clave && <span className="ml-1.5 text-xs text-bueno">la que mejor te vende</span>}
              </td>
              <td className="py-1.5 pr-3 text-right">{entero(g.compras)}</td>
              <td className="py-1.5 pr-3 text-right">{clp(g.gastado)}</td>
              <td className={clsx('py-1.5 pr-3 text-right', g.ahorro > 0 ? 'text-bueno' : g.ahorro < 0 && 'text-malo')}>
                {g.valor_ck ? conSigno(g.ahorro) : '—'}
              </td>
              <td className="py-1.5 text-right">{g.dolar_efectivo !== null ? `$${entero(g.dolar_efectivo)}` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Tarjeta>
  )
}

function FilaCompra({ compra }: { compra: Compra }) {
  const anular = useAnularCompra()
  const [confirmar, setConfirmar] = useState(false)
  const anulada = compra.anulada !== null
  return (
    <tr className={clsx('border-b border-borde/70 last:border-0', anulada && 'text-tenue line-through decoration-tenue/60')}>
      <td className="py-2 pr-3 text-xs whitespace-nowrap text-suave">{fecha(compra.comprada)}</td>
      <td className="py-2 pr-3">
        <p className="font-medium">{compra.carta}</p>
        <Impresion edicion={compra.edicion} idioma={compra.idioma ?? ''} estado={compra.estado ?? ''} acabado={compra.acabado ?? ''} />
      </td>
      <td className="py-2 pr-3 text-sm">{compra.persona}</td>
      <td className="py-2 pr-3 text-sm [overflow-wrap:anywhere]">{tiendaCorta(compra.pedido)}</td>
      <td className="cifra py-2 pr-3 text-right">
        {compra.cantidad > 1 && <span className="text-xs text-tenue">{entero(compra.cantidad)} × </span>}
        {clp(compra.pagado)}
        {Math.round(compra.pagado) !== Math.round(compra.costo_real) && (
          <p className="text-xs text-tenue">costo real {clp(compra.costo_real)}</p>
        )}
      </td>
      <td className="cifra py-2 pr-3 text-right">{compra.dolar_efectivo !== null ? `$${entero(compra.dolar_efectivo)}` : '—'}</td>
      <td className="py-2 text-right">
        {anulada ? (
          <span className="text-xs no-underline">anulada</span>
        ) : confirmar ? (
          <Boton tamano="sm" variante="peligro" cargando={anular.isPending} onClick={() => anular.mutate(compra.id)}>
            Anular
          </Boton>
        ) : (
          <button type="button" title="La registré por error: anularla (sale de la colección)"
                  onClick={() => setConfirmar(true)}
                  className="rounded-md p-1.5 text-suave hover:bg-malo-suave hover:text-malo">
            <Undo2 className="size-4" />
          </button>
        )}
      </td>
    </tr>
  )
}

export function VistaCompras() {
  const [persona, setPersona] = useState<string>(TODOS)
  const { data: personas } = usePersonas()
  const { data, isLoading, error } = useCompras(persona === TODOS ? null : persona)

  const opciones = [{ valor: TODOS, etiqueta: 'Todos' }, ...(personas?.personas ?? []).map((p) => ({ valor: p.nombre, etiqueta: p.nombre }))]
  return (
    <div className="space-y-5">
      <Segmentado etiqueta="De quién" valor={persona} alCambiar={setPersona} opciones={opciones} />
      {isLoading ? (
        <Cargando texto="Cargando las compras…" />
      ) : error ? (
        <Aviso tono="malo" titulo="No se pudieron cargar las compras">{error.message}</Aviso>
      ) : !data || data.compras.length === 0 ? (
        <Aviso tono="info" icono={<ShoppingBag className="size-5" />} titulo="Todavía no hay compras registradas">
          En <strong>Comprar</strong>, abre una carta y marca la bolsa de la oferta que compraste: queda registrada con
          su precio y entra a la colección.
        </Aviso>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kpi etiqueta="Gastado" valor={clp(data.totales.gastado)}
                 detalle={`${entero(data.totales.cartas)} carta(s) en ${entero(data.totales.compras)} compra(s)`} />
            <Kpi etiqueta="Ahorro contra Card Kingdom" valor={conSigno(data.totales.ahorro)}
                 tono={data.totales.ahorro > 0 ? 'bueno' : undefined}
                 detalle={data.totales.valor_ck ? `allá habría costado ${clp(data.totales.valor_ck)}` : 'sin referencia'} />
            <Kpi etiqueta="Dólar efectivo pagado"
                 valor={data.totales.dolar_efectivo !== null ? `$${entero(data.totales.dolar_efectivo)}` : '—'}
                 detalle={data.totales.sin_referencia ? `${entero(data.totales.sin_referencia)} sin referencia` : 'por cada dólar de mercado'} />
            <Kpi etiqueta="Mejor tienda" valor={data.mejor_tienda ? tiendaCorta(data.mejor_tienda) : '—'}
                 detalle={data.mejor_tienda ? 'menor dólar efectivo (3+ compras)' : 'hace falta 3 compras en una tienda'} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <TablaGrupos titulo="Por tienda" grupos={data.por_tienda} etiqueta={tiendaCorta} destacada={data.mejor_tienda} />
            <TablaGrupos titulo="Por mes" grupos={data.por_mes} etiqueta={nombreMes} />
          </div>
          {persona === TODOS && data.por_persona.length > 1 && (
            <TablaGrupos titulo="Por persona" grupos={data.por_persona} etiqueta={(c) => c} />
          )}
          <Tarjeta className="overflow-x-auto p-4">
            <h3 className="mb-2 font-semibold">Compras</h3>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-tenue">
                <tr className="border-b border-borde">
                  <th className="py-1.5 pr-3 font-medium">Fecha</th>
                  <th className="py-1.5 pr-3 font-medium">Carta</th>
                  <th className="py-1.5 pr-3 font-medium">Quién</th>
                  <th className="py-1.5 pr-3 font-medium">Dónde</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Pagado</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Dólar efectivo</th>
                  <th className="py-1.5" />
                </tr>
              </thead>
              <tbody>
                {data.compras.map((c) => <FilaCompra key={c.id} compra={c} />)}
              </tbody>
            </table>
          </Tarjeta>
        </>
      )}
    </div>
  )
}
