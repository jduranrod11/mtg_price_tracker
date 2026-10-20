// El detalle de una carta: cómo se arma su Dólar Efectivo y todas sus ofertas,
// también las que no pueden ganar (con el motivo), con el «No es esta» para
// rechazar a mano la que no corresponde (Reglas #4).

import clsx from 'clsx'
import { Ban, ExternalLink } from 'lucide-react'
import { useState } from 'react'

import { urlImagen } from '../api/cliente'
import { useOfertas, useRechazarOferta } from '../api/consultas'
import type { CartaCarrito, Oferta, OfertasCarta } from '../api/tipos'
import { clp, entero, tiendaCorta, usd } from '../lib/formato'
import { ETIQUETA_EVALUACION, Impresion, TONO_EVALUACION } from './TablaCarrito'
import { Boton, Cargando, EnlaceBoton, Insignia, PanelLateral } from './ui/base'

const MOTIVOS: Record<string, string> = {
  'otra impresión': 'Otra impresión',
  'impresión sin declarar': 'Impresión sin declarar',
  'puede ser la carta homónima': 'Puede ser la carta homónima',
  'rechazada a mano': 'Rechazada por ti',
}

function Desglose({ carta, canasta }: { carta: CartaCarrito; canasta: number }) {
  const partes = [
    { etiqueta: 'Precio publicado', valor: carta.precio },
    carta.descuento ? { etiqueta: 'Descuento de la tienda', valor: -carta.descuento } : null,
    carta.comision ? { etiqueta: 'Comisión', valor: carta.comision } : null,
    carta.entrega_prorrateada
      ? { etiqueta: `Entrega repartida entre ${carta.tienda.includes('marketplace.scry.cl') ? 1 : canasta}`, valor: carta.entrega_prorrateada }
      : null,
  ].filter(Boolean) as { etiqueta: string; valor: number }[]

  return (
    <dl className="cifra space-y-1 text-sm">
      {partes.map((p) => (
        <div key={p.etiqueta} className="flex justify-between text-suave">
          <dt>{p.etiqueta}</dt>
          <dd>{p.valor < 0 ? `−${clp(-p.valor)}` : clp(p.valor)}</dd>
        </div>
      ))}
      <div className="flex justify-between border-t border-borde pt-1 font-medium">
        <dt>Costo real</dt>
        <dd>{clp(carta.precio_total)}</dd>
      </div>
      <div className="flex justify-between text-suave">
        <dt>Card Kingdom (misma impresión)</dt>
        <dd>{usd(carta.ck_usd)}{carta.precio_ck_clp !== null && ` · ${clp(carta.precio_ck_clp)}`}</dd>
      </div>
    </dl>
  )
}

function FilaOferta({ oferta, carta, ganadora, rechazable }: {
  oferta: Oferta; carta: string; ganadora: boolean; rechazable: boolean
}) {
  const rechazar = useRechazarOferta()
  const [confirmar, setConfirmar] = useState(false)

  return (
    <tr className={clsx('border-b border-borde/70 last:border-0', !oferta.elegible && 'text-tenue')}>
      <td className="py-2 pr-2 [overflow-wrap:anywhere]">
        <p className="flex items-center gap-1.5">
          {tiendaCorta(oferta.pedido)}
          {ganadora && <Insignia tono="acento">elegida</Insignia>}
        </p>
        <Impresion edicion={oferta.edicion} idioma={oferta.idioma} estado={oferta.estado} acabado={oferta.acabado} />
        {!oferta.elegible && (
          <p className="text-xs text-medio">{MOTIVOS[oferta.motivo_descarte] ?? oferta.motivo_descarte}</p>
        )}
      </td>
      <td className="cifra py-2 pr-2 text-right">
        <p className={clsx(oferta.elegible && 'font-medium text-texto')}>{clp(oferta.precio_total)}</p>
        {Math.round(oferta.precio_total) !== Math.round(oferta.precio) && (
          <p className="text-xs text-tenue">{clp(oferta.precio)}</p>
        )}
      </td>
      <td className="cifra py-2 pr-2 text-right text-xs text-suave">{oferta.stock ?? '—'}</td>
      <td className="py-2 text-right">
        <div className="flex items-center justify-end gap-1">
          {oferta.url && (
            <a
              href={oferta.url} target="_blank" rel="noreferrer" title="Abrir la oferta"
              className="rounded-md p-1.5 text-suave hover:bg-superficie-2 hover:text-texto"
            >
              <ExternalLink className="size-4" />
            </a>
          )}
          {rechazable && oferta.elegible && !confirmar && (
            <button
              type="button" title="No es esta carta: sacarla del ranking"
              onClick={() => setConfirmar(true)}
              className="rounded-md p-1.5 text-suave hover:bg-malo-suave hover:text-malo"
            >
              <Ban className="size-4" />
            </button>
          )}
          {confirmar && (
            <Boton
              tamano="sm" variante="peligro" cargando={rechazar.isPending}
              onClick={() =>
                rechazar.mutate({
                  carta, tienda: oferta.tienda, url: oferta.url, edicion: oferta.edicion,
                  idioma: oferta.idioma, estado: oferta.estado, precio: oferta.precio,
                })
              }
            >
              No es esta
            </Boton>
          )}
        </div>
      </td>
    </tr>
  )
}

export function DetalleCarta({ carta, canasta, alCerrar }: {
  carta: CartaCarrito | null; canasta: number; alCerrar: () => void
}) {
  const { data, isLoading } = useOfertas(carta?.carta ?? null, canasta)
  if (!carta) return null
  return <FichaCarta carta={carta} canasta={canasta} datos={data} cargando={isLoading} alCerrar={alCerrar} rechazable />
}

/** El panel en sí, con las ofertas ya en la mano: lo comparten la app y la foto del móvil. */
export function FichaCarta({ carta, canasta, datos: data, cargando: isLoading, alCerrar, rechazable }: {
  carta: CartaCarrito; canasta: number; datos: OfertasCarta | undefined; cargando: boolean
  alCerrar: () => void; rechazable: boolean
}) {

  const locales = data?.ofertas.filter((o) => !o.es_benchmark) ?? []
  const referencia = data?.ofertas.filter((o) => o.es_benchmark) ?? []
  const esGanadora = (o: Oferta) =>
    o.pedido === carta.pedido && o.edicion === carta.edicion && o.idioma === carta.idioma &&
    o.estado === carta.estado && o.acabado === carta.acabado && Math.round(o.precio) === Math.round(carta.precio)

  return (
    <PanelLateral
      abierto
      alCerrar={alCerrar}
      titulo={
        <div>
          <h2 className="text-lg font-semibold">{carta.carta}</h2>
          <p className="text-sm text-suave">{carta.ficha || carta.mazo || carta.generado_por}</p>
        </div>
      }
    >
      <div className="grid gap-5 sm:grid-cols-[200px_1fr]">
        <img
          src={urlImagen(carta.carta, carta.edicion, 'normal')}
          alt={carta.carta}
          className="mx-auto w-[200px] rounded-[10px] shadow-lg"
        />
        <div className="space-y-4">
          <div className="flex items-center gap-2">
            <Insignia tono={TONO_EVALUACION[carta.evaluacion]} className="text-base">
              {carta.dolar_efectivo !== null ? `$${entero(carta.dolar_efectivo)}` : '—'}
            </Insignia>
            <span className="text-sm text-suave">
              {ETIQUETA_EVALUACION[carta.evaluacion]} · por cada dólar de valor de mercado
            </span>
          </div>
          <Desglose carta={carta} canasta={canasta} />
          {carta.comparabilidad !== 'exacta' && (
            <p className="text-xs text-medio">
              Comparación {carta.comparabilidad}: el pricelist de Card Kingdom es solo en inglés o no
              tiene la impresión equivalente.
            </p>
          )}
          {carta.url && (
            <EnlaceBoton href={carta.url} variante="primario" icono={<ExternalLink className="size-4" />} className="w-full">
              Comprar en {tiendaCorta(carta.pedido)}
            </EnlaceBoton>
          )}
        </div>
      </div>

      <h3 className="mt-6 mb-2 font-semibold">
        Ofertas en tiendas {data && <span className="font-normal text-tenue">({locales.length})</span>}
      </h3>
      {isLoading ? (
        <Cargando />
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Tienda e impresión</th>
              <th className="py-2 pr-2 text-right font-medium">Costo real</th>
              <th className="py-2 pr-2 text-right font-medium">Stock</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {locales.map((o, i) => (
              <FilaOferta
                key={`${o.pedido}-${o.url}-${i}`} oferta={o} carta={carta.carta}
                ganadora={esGanadora(o)} rechazable={rechazable}
              />
            ))}
          </tbody>
        </table>
      )}

      {referencia.length > 0 && (
        <>
          <h3 className="mt-6 mb-2 font-semibold">Referencia Card Kingdom</h3>
          <ul className="space-y-1 text-sm">
            {referencia.map((o, i) => (
              <li key={i} className={clsx('flex justify-between gap-3', !o.elegible && 'text-tenue')}>
                <Impresion edicion={o.edicion} idioma={o.idioma} estado={o.estado} acabado={o.acabado} />
                <span className="cifra shrink-0">
                  {data?.tasa ? usd(o.precio / data.tasa) : clp(o.precio)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </PanelLateral>
  )
}
