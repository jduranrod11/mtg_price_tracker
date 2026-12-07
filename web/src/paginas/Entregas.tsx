// Cómo recibe cada persona de cada tienda (2026-12-07). Retiro o envío es de cada uno: el
// usuario no quiso decidir por sus amigos qué les conviene. Lo que ofrece cada tienda y cuánto
// cuesta lo configura el administrador en Ajustes; aquí solo se elige, y los totales de Comprar
// y de los mazos se recalculan con esa elección (también con los precios ya cargados).

import { Truck } from 'lucide-react'

import { type EntregaTienda, type OpcionEntrega, useElegirEntrega, useEntregas } from '../api/consultas'
import { Aviso, Cargando, Insignia, Segmentado, Tarjeta } from '../componentes/ui/base'
import { clp } from '../lib/formato'

function detalle(o: OpcionEntrega): string {
  const partes = [o.costo === 0 ? 'gratis' : clp(o.costo)]
  if (o.gratis_desde != null && o.costo > 0) partes.push(`gratis desde ${clp(o.gratis_desde)}`)
  if (o.comuna) partes.push(o.comuna)
  if (o.plazo_dias != null) partes.push(o.plazo_dias === 0 ? 'el mismo día' : `${o.plazo_dias} días`)
  return partes.join(', ')
}

function Tienda({ tienda }: { tienda: EntregaTienda }) {
  const elegir = useElegirEntrega()
  const elegida = tienda.opciones.find((o) => o.modalidad === tienda.elegida)
  return (
    <Tarjeta className="space-y-2 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">{tienda.tienda}</h2>
        {tienda.por_defecto && <Insignia title="No lo has elegido: se supone envío a domicilio">sin elegir</Insignia>}
      </div>
      {tienda.opciones.length > 1 ? (
        <Segmentado
          etiqueta={`Cómo recibes de ${tienda.tienda}`}
          valor={tienda.elegida ?? ''}
          opciones={tienda.opciones.map((o) => ({ valor: o.modalidad, etiqueta: o.etiqueta }))}
          alCambiar={(modalidad) => elegir.mutate({ tienda_id: tienda.tienda_id, modalidad })}
        />
      ) : (
        <p className="text-sm">{tienda.opciones[0]?.etiqueta} <span className="text-tenue">(la única que ofrece)</span></p>
      )}
      {elegida && <p className="text-sm text-suave">{detalle(elegida)}</p>}
      {elegir.error && <p role="alert" className="text-sm text-malo">{elegir.error.message}</p>}
    </Tarjeta>
  )
}

export function Entregas() {
  const { data, isLoading, error } = useEntregas()
  if (isLoading) return <Cargando />
  if (error) return <Aviso tono="malo" titulo="No se pudo cargar cómo recibes">{error.message}</Aviso>
  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 font-titulo text-2xl"><Truck className="size-5 text-acento" /> Cómo recibo de cada tienda</h1>
        <p className="max-w-prose text-sm text-suave">
          Con esto se calcula el total de cada compra en Comprar y en tus mazos. Si no eliges, se supone
          envío a domicilio. El retiro solo te conviene si la tienda te queda cerca.
        </p>
      </div>
      {data && data.length === 0 && <Aviso titulo="Ninguna tienda tiene condiciones de entrega todavía" />}
      <div className="grid gap-3 sm:grid-cols-2">
        {data?.map((t) => <Tienda key={t.tienda_id} tienda={t} />)}
      </div>
    </div>
  )
}
