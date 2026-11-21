// «La compré» de una oferta (`compras.md`): quién la compró (por defecto, «quién soy»), qué
// impresión es (la que calza con la edición de la tienda, si el catálogo la conoce), cuántas y
// cuánto se pagó (por defecto, el costo real). El servidor vuelve a medir la oferta: el Dólar
// Efectivo no se calcula acá (Reglas #4). La carta se ve en la impresión elegida y cambia con ella:
// la validación visual de que es la que se compró (pedido del usuario, 2026-11-21).

import { Check, Undo2 } from 'lucide-react'
import { useState } from 'react'

import { urlImagen } from '../api/cliente'
import { useAnularCompra, useImpresionesOferta, usePersonas, useRegistrarCompra } from '../api/consultas'
import type { Compra, ImpresionOferta, Oferta } from '../api/tipos'
import { clp, entero } from '../lib/formato'
import { usePersonaActiva } from '../lib/persona'
import { Boton } from './ui/base'

const CAMPO = 'h-8 rounded-md border border-borde bg-superficie px-2 text-sm'

/** El acabado de Scryfall que corresponde al de la tienda ("Foil" / "Normal"). */
export function acabadoDeCopia(acabado: string): string {
  return acabado.toLowerCase() === 'foil' ? 'foil' : acabado.toLowerCase() === 'etched' ? 'etched' : 'nonfoil'
}

/** La impresión que se propone: entre las que calzan con la edición de la tienda (o todas, si
 * ninguna calza), la primera que existe en el acabado de la oferta. */
export function impresionPropuesta(impresiones: ImpresionOferta[], calzan: number, acabado: string): ImpresionOferta | null {
  const grupo = calzan > 0 ? impresiones.slice(0, calzan) : impresiones
  const necesita = acabadoDeCopia(acabado)
  return grupo.find((i) => !i.acabados.length || i.acabados.includes(necesita)) ?? grupo[0] ?? null
}

const DESTINOS: Record<Compra['destino'], (c: Compra) => string> = {
  copia: (c) => `Entra a la lista «Compras» de ${c.persona} (${(c.set_code ?? '').toUpperCase()} #${c.numero}).`,
  marca: (c) => `Queda como «ya la tengo» de ${c.persona}: el catálogo no conoce su impresión.`,
  ya_la_tenia: (c) => `${c.persona} ya la tenía marcada: solo se registra el gasto.`,
}

export function FormularioCompra({ oferta, carta, canasta, alCerrar }: {
  oferta: Oferta; carta: string; canasta: number; alCerrar: () => void
}) {
  const { data: personas } = usePersonas()
  const nombres = personas?.personas.map((p) => p.nombre)
  const activa = usePersonaActiva(nombres)
  const [persona, setPersona] = useState<string | null>(null)
  const { data: impresiones, isLoading } = useImpresionesOferta(carta, oferta.edicion, true)
  const [scryfallId, setScryfallId] = useState<string | null>(null)
  const [cantidad, setCantidad] = useState(1)
  const [pagado, setPagado] = useState(String(Math.round(oferta.precio_total)))
  const registrar = useRegistrarCompra()
  const anular = useAnularCompra()
  const [hecha, setHecha] = useState<Compra | null>(null)

  const quien = persona ?? activa
  const lista = impresiones?.impresiones ?? []
  const propuesta = impresiones ? impresionPropuesta(lista, impresiones.calzan, oferta.acabado) : null
  const elegida = scryfallId ?? propuesta?.scryfall_id ?? null
  const impresionElegida = lista.find((i) => i.scryfall_id === elegida) ?? null
  // Con la impresión, su imagen exacta (Reglas #5: la resuelve el servidor, del catálogo local); sin
  // catálogo, la de la edición que publicó la tienda.
  const imagen = impresionElegida
    ? urlImagen(carta, impresionElegida.set_code, 'normal', { id: impresionElegida.scryfall_id, numero: impresionElegida.numero })
    : urlImagen(carta, oferta.edicion, 'normal')
  const rotulo = impresionElegida ? `${impresionElegida.set_code.toUpperCase()} #${impresionElegida.numero}` : (oferta.edicion ?? '')
  const montoPagado = Number(pagado.replace(/\./g, '').replace(',', '.'))
  const valido = !!quien && cantidad >= 1 && Number.isFinite(montoPagado) && montoPagado >= 0

  if (hecha) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-bueno/40 bg-bueno-suave px-3 py-2 text-sm">
        <Check className="size-4 shrink-0 text-bueno" />
        <p className="min-w-0 flex-1">
          <span className="font-medium">Compra registrada:</span> {entero(hecha.cantidad)} × {clp(hecha.pagado)}.{' '}
          {hecha.anulada ? 'Anulada: salió de la colección.' : DESTINOS[hecha.destino](hecha)}
        </p>
        {!hecha.anulada && (
          <Boton tamano="sm" icono={<Undo2 className="size-4" />} cargando={anular.isPending}
                 onClick={() => anular.mutate(hecha.id, { onSuccess: setHecha })}>
            Deshacer
          </Boton>
        )}
        <Boton tamano="sm" variante="fantasma" onClick={alCerrar}>Cerrar</Boton>
      </div>
    )
  }

  return (
    <div className="flex items-start gap-3 pt-1">
    <figure className="w-24 shrink-0">
      {/* La key reinicia la imagen al cambiar de impresión: sin ella seguía la anterior hasta cargar. */}
      <img key={imagen} src={imagen} alt={`${carta}, ${rotulo}`} loading="lazy"
           className="aspect-[488/680] w-24 rounded-[5px] bg-superficie-2 object-cover shadow" />
      <figcaption className="cifra mt-1 truncate text-center text-xs text-suave">{rotulo}</figcaption>
    </figure>
    <form
      className="flex min-w-0 flex-1 flex-wrap items-end gap-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault()
        if (!valido || !quien) return
        registrar.mutate({
          persona: quien, carta, tienda: oferta.tienda, url: oferta.url, edicion: oferta.edicion,
          idioma: oferta.idioma, estado: oferta.estado, acabado: oferta.acabado, precio: oferta.precio, canasta,
          cantidad, pagado: Math.round(montoPagado) === Math.round(oferta.precio_total) ? null : montoPagado,
          scryfall_id: elegida,
        }, { onSuccess: setHecha })
      }}
    >
      <label className="flex flex-col gap-1">
        <span className="text-xs text-tenue">Quién la compró</span>
        <select value={quien ?? ''} onChange={(e) => setPersona(e.target.value)} className={CAMPO}>
          {nombres?.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <label className="flex min-w-0 flex-col gap-1">
        <span className="text-xs text-tenue">
          Impresión{impresiones && impresiones.calzan === 0 && lista.length > 0 && ' (la tienda no dice cuál: elígela)'}
        </span>
        {isLoading ? (
          <span className="h-8 text-xs leading-8 text-tenue">Buscando en el catálogo…</span>
        ) : lista.length ? (
          <select value={elegida ?? ''} onChange={(e) => setScryfallId(e.target.value)} className={`${CAMPO} max-w-64`}>
            {lista.map((i, n) => (
              <option key={i.scryfall_id} value={i.scryfall_id}>
                {n < (impresiones?.calzan ?? 0) ? '★ ' : ''}{i.set_code.toUpperCase()} #{i.numero} · {i.set_nombre}
              </option>
            ))}
          </select>
        ) : (
          <span className="h-8 text-xs leading-8 text-tenue">Sin catálogo: quedará como «ya la tengo»</span>
        )}
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-tenue">Cantidad</span>
        <input type="number" min={1} max={99} value={cantidad} className={`${CAMPO} w-16`}
               onChange={(e) => setCantidad(Math.max(1, Math.min(99, Number(e.target.value) || 1)))} />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-tenue">Pagué c/u (CLP)</span>
        <input inputMode="numeric" value={pagado} onChange={(e) => setPagado(e.target.value)} className={`${CAMPO} cifra w-24`} />
      </label>
      <Boton type="submit" tamano="sm" variante="primario" cargando={registrar.isPending} disabled={!valido}>
        Registrar compra
      </Boton>
      {registrar.error && <p className="w-full text-xs text-malo">{registrar.error.message}</p>}
    </form>
    </div>
  )
}
