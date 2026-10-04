// Vendedores del marketplace: cada uno es un pedido aparte y la fila de la
// tienda es el peor caso ($4.000 por vendedor). Se afina vendedor por
// vendedor a medida que se les compra (Reglas #7).

import { RotateCcw, Save } from 'lucide-react'
import { useState } from 'react'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Boton, Insignia } from '../../componentes/ui/base'
import { Bloque, Resultado, claseEntrada } from './comun'

interface FilaVendedor {
  id: number | null
  tienda_id: number
  tienda: string
  vendedor: string
  modalidad: string | null
  costo: number
  gratis_desde: number | null
  plazo_dias: number | null
  comuna: string
  nota: string
  cartas: number
  propia: boolean
}

const MODALIDADES: Record<string, string> = {
  envio_domicilio: 'Envío a domicilio',
  retiro_tienda: 'Retiro en tienda',
  punto_despacho: 'Punto de despacho',
}

function Fila({ fila }: { fila: FilaVendedor }) {
  const [borrador, setBorrador] = useState({
    modalidad: fila.modalidad ?? 'envio_domicilio',
    costo: String(fila.costo ?? 0),
    gratis_desde: fila.gratis_desde === null ? '' : String(fila.gratis_desde),
    comuna: fila.comuna,
    nota: fila.nota,
  })
  const escribir = useEscribirAjuste()
  const cambiado =
    borrador.modalidad !== (fila.modalidad ?? 'envio_domicilio') || Number(borrador.costo) !== fila.costo ||
    borrador.gratis_desde !== (fila.gratis_desde === null ? '' : String(fila.gratis_desde)) ||
    borrador.comuna !== fila.comuna || borrador.nota !== fila.nota

  return (
    <tr className="border-b border-borde/70 last:border-0">
      <td className="py-1.5 pr-2">
        <p className="font-medium">{fila.vendedor}</p>
        <p className="text-xs text-tenue">{fila.cartas} carta(s) hoy {fila.propia && <Insignia tono="acento" className="ml-1">propia</Insignia>}</p>
      </td>
      <td className="py-1.5 pr-2">
        <select value={borrador.modalidad} onChange={(e) => setBorrador({ ...borrador, modalidad: e.target.value })} aria-label="Modalidad" className={`${claseEntrada} h-8`}>
          {Object.entries(MODALIDADES).map(([clave, etiqueta]) => <option key={clave} value={clave}>{etiqueta}</option>)}
        </select>
      </td>
      <td className="py-1.5 pr-2"><input type="number" min={0} step={500} value={borrador.costo} onChange={(e) => setBorrador({ ...borrador, costo: e.target.value })} aria-label="Costo" className={`${claseEntrada} h-8 w-24`} /></td>
      <td className="py-1.5 pr-2"><input type="number" min={0} step={1000} value={borrador.gratis_desde} onChange={(e) => setBorrador({ ...borrador, gratis_desde: e.target.value })} aria-label="Gratis desde" className={`${claseEntrada} h-8 w-28`} /></td>
      <td className="py-1.5 pr-2"><input value={borrador.comuna} onChange={(e) => setBorrador({ ...borrador, comuna: e.target.value })} aria-label="Comuna" className={`${claseEntrada} h-8 w-28`} /></td>
      <td className="py-1.5 pr-2"><input value={borrador.nota} onChange={(e) => setBorrador({ ...borrador, nota: e.target.value })} aria-label="Nota" title="Cómo se coordina: «entrega en PiedraBruja los sábados»" className={`${claseEntrada} h-8 w-48`} /></td>
      <td className="py-1.5 text-right whitespace-nowrap">
        <Boton
          tamano="sm" variante={cambiado ? 'primario' : 'fantasma'} disabled={!cambiado} icono={<Save className="size-3.5" />} cargando={escribir.isPending}
          onClick={() => escribir.mutate({
            metodo: 'PUT', ruta: 'vendedores',
            cuerpo: {
              tienda_id: fila.tienda_id, vendedor: fila.vendedor, modalidad: borrador.modalidad, costo: Number(borrador.costo) || 0,
              gratis_desde: borrador.gratis_desde ? Number(borrador.gratis_desde) : null, comuna: borrador.comuna, nota: borrador.nota,
            },
          })}
        >
          Guardar
        </Boton>
        {fila.propia && (
          <Boton
            tamano="sm" variante="fantasma" icono={<RotateCcw className="size-3.5" />} title="Volver a la condición de la tienda"
            onClick={() => escribir.mutate({ metodo: 'DELETE', ruta: `vendedores/${fila.tienda_id}/${encodeURIComponent(fila.vendedor)}` })}
          >
            Quitar
          </Boton>
        )}
        {escribir.error && <div className="mt-1 text-left"><Resultado error={escribir.error} /></div>}
      </td>
    </tr>
  )
}

export function Vendedores() {
  const { data } = useAjuste<FilaVendedor[]>('vendedores')
  const propios = data?.filter((v) => v.propia).length ?? 0
  return (
    <Bloque
      titulo="Vendedores del marketplace"
      descripcion={`Edita la fila de un vendedor visto para darle condición propia; «Quitar» lo devuelve al peor caso de la tienda. ${data ? `${data.length} vendedores vistos · ${propios} con condición propia.` : ''}`}
    >
      <div className="max-h-[65vh] overflow-auto">
        <table className="w-full min-w-[900px] text-sm">
          <thead className="sticky top-0 bg-superficie text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Vendedor</th>
              <th className="py-2 pr-2 font-medium">Modalidad</th>
              <th className="py-2 pr-2 font-medium">Costo</th>
              <th className="py-2 pr-2 font-medium">Gratis desde</th>
              <th className="py-2 pr-2 font-medium">Comuna</th>
              <th className="py-2 pr-2 font-medium">Nota</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {data?.map((v) => <Fila key={`${v.tienda_id}-${v.vendedor}-${v.propia}`} fila={v} />)}
          </tbody>
        </table>
        {data && data.length === 0 && <p className="py-6 text-center text-sm text-tenue">Todavía no hay vendedores del marketplace en el snapshot vigente.</p>}
      </div>
    </Bloque>
  )
}
