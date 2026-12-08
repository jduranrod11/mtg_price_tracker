// Las secciones chicas de Ajustes: ofertas rechazadas y tasa de cambio.

import { Save } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Boton, Interruptor } from '../../componentes/ui/base'
import { clp, fechaCorta, tiendaCorta } from '../../lib/formato'
import { Bloque, Resultado, claseEntrada } from './comun'

interface FilaRechazo {
  id: number
  carta_nombre: string
  tienda: string
  etiqueta: string
  motivo: string
  activa: boolean
}

export function Rechazos() {
  const { data } = useAjuste<FilaRechazo[]>('rechazos')
  const escribir = useEscribirAjuste()
  return (
    <Bloque
      titulo="Ofertas rechazadas"
      descripcion={<>Lo que marcaste como «no es esta» en el detalle de una carta de <Link to="/" className="text-acento hover:underline">Comprar</Link>. Apágalo para que la oferta vuelva a competir, también en las corridas ya cargadas.</>}
    >
      <Resultado error={escribir.error} />
      {data && data.length === 0 ? (
        <p className="text-sm text-tenue">Todavía no rechazaste ninguna oferta.</p>
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Carta</th>
              <th className="hidden py-2 pr-2 font-medium sm:table-cell">Tienda</th>
              <th className="hidden py-2 pr-2 font-medium sm:table-cell">Oferta (cuando la rechazaste)</th>
              <th className="py-2 pr-2 text-right font-medium">Rechazada</th>
            </tr>
          </thead>
          <tbody>
            {data?.map((r) => (
              <tr key={r.id} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 pr-2">
                  {r.carta_nombre}
                  {/* En el teléfono la tienda y la oferta van bajo la carta: cuatro columnas no caben en 360 px. */}
                  <span className="block text-xs text-suave sm:hidden">{tiendaCorta(r.tienda)} · {r.etiqueta}</span>
                </td>
                <td className="hidden py-1.5 pr-2 text-suave sm:table-cell">{tiendaCorta(r.tienda)}</td>
                <td className="hidden py-1.5 pr-2 text-suave sm:table-cell">{r.etiqueta}</td>
                <td className="py-1.5 pr-2 text-right">
                  <Interruptor
                    activo={r.activa} etiqueta={r.activa ? 'Que vuelva a competir' : 'Volver a rechazarla'}
                    alCambiar={(activa) => escribir.mutate({ metodo: 'PATCH', ruta: `rechazos/${r.id}`, cuerpo: { activa } })}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Bloque>
  )
}

interface DatosTasa {
  vigente: number | null
  hoy: string
  hay_de_hoy: boolean
  historial: { fecha: string; valor: number }[]
}

export function Tasa() {
  const { data } = useAjuste<DatosTasa>('tasa')
  const escribir = useEscribirAjuste<{ fecha: string; valor: number }>()
  const [valor, setValor] = useState('')

  const enviar = (e: FormEvent) => {
    e.preventDefault()
    escribir.mutate({ metodo: 'POST', ruta: 'tasa', cuerpo: { valor: Number(valor) } }, { onSuccess: () => setValor('') })
  }
  return (
    <Bloque
      titulo="Tasa de cambio CLP/USD"
      descripcion="Con esta tasa el pipeline convierte a pesos el benchmark de Card Kingdom. Cada valor queda con su fecha de vigencia y lo ya cargado conserva la tasa con que se convirtió."
    >
      <div className="flex flex-wrap items-end gap-6">
        <div>
          <p className="text-xs text-tenue">Vigente hoy</p>
          <p className="cifra text-2xl font-semibold">{data?.vigente ? clp(data.vigente) : 'sin tasa'}</p>
          {data && !data.vigente && <p className="text-xs text-malo">El pipeline aborta hasta que registres una.</p>}
        </div>
        <form onSubmit={enviar} className="flex items-end gap-2">
          <label>
            <span className="text-xs text-tenue">Registrar la de hoy ({data ? fechaCorta(data.hoy) : '…'}, UTC)</span>
            <input
              type="number" min={1} max={10000} step="0.01" required value={valor} onChange={(e) => setValor(e.target.value)}
              placeholder={data?.vigente ? String(data.vigente) : '950'} className={`${claseEntrada} block w-36`}
            />
          </label>
          <Boton type="submit" variante="primario" icono={<Save className="size-4" />} cargando={escribir.isPending} disabled={!valor}>
            Guardar
          </Boton>
        </form>
      </div>
      {data?.hay_de_hoy && <p className="mt-2 text-xs text-medio">Ya hay una tasa registrada para hoy: guardar la corrige en vez de duplicarla.</p>}
      <div className="mt-2"><Resultado error={escribir.error} exito={escribir.data && `Tasa ${clp(escribir.data.valor)} vigente desde el ${fechaCorta(escribir.data.fecha)}.`} /></div>
      {data && data.historial.length > 0 && (
        <table className="mt-4 w-full max-w-sm text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde"><th className="py-2 font-medium">Vigente desde</th><th className="py-2 text-right font-medium">CLP por dólar</th></tr>
          </thead>
          <tbody>
            {data.historial.map((h) => (
              <tr key={h.fecha} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 text-suave">{fechaCorta(h.fecha)}</td>
                <td className="cifra py-1.5 text-right">{clp(h.valor)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Bloque>
  )
}
