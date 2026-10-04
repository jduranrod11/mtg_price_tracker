// Tiendas y cómo llega la carta. La comisión, el descuento y la entrega
// preferida entran al costo real (Reglas #7) y, como son configuración y no
// historial, cambiarlos re-evalúa también las corridas ya cargadas.

import { AlertTriangle, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Aviso, Boton, Interruptor } from '../../componentes/ui/base'
import { tiendaCorta } from '../../lib/formato'
import { Bloque, CampoNumero, CampoTexto, Resultado, claseEntrada } from './comun'

interface FilaTienda {
  id: number
  nombre: string
  url_base: string
  activa: boolean
  comision_pct: number
  descuento_pct: number
  descuento_nota: string
}

interface FilaEntrega {
  id: number
  tienda_id: number
  tienda: string
  modalidad: string
  costo: number
  gratis_desde: number | null
  plazo_dias: number | null
  comuna: string
  preferida: boolean
}

interface DatosEntregas {
  entregas: FilaEntrega[]
  modalidades: Record<string, string>
  sin_entrega: string[]
}

function TablaTiendas() {
  const { data: tiendas } = useAjuste<FilaTienda[]>('tiendas')
  const escribir = useEscribirAjuste()
  const guardar = (id: number, cuerpo: Partial<FilaTienda>) => escribir.mutate({ metodo: 'PATCH', ruta: `tiendas/${id}`, cuerpo })

  return (
    <Bloque
      titulo="Tiendas"
      descripcion={<>Desactivar una tienda la saca de todas las corridas sin borrar sus precios. Para saltarla una sola vez, usa la selección de <strong>Actualizar</strong>. Sumar una tienda nueva necesita además su extractor en el código.</>}
    >
      <Resultado error={escribir.error} />
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Tienda</th>
              <th className="py-2 pr-2 font-medium">Se consulta</th>
              <th className="py-2 pr-2 font-medium" title="Lo que paga el comprador SOBRE el precio publicado">Comisión</th>
              <th className="py-2 pr-2 font-medium" title="Promoción vigente, antes de la comisión. Vuelve a 0 cuando termina.">Descuento</th>
              <th className="py-2 pr-2 font-medium">Código / nota</th>
            </tr>
          </thead>
          <tbody>
            {tiendas?.map((t) => (
              <tr key={t.id} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 pr-2">
                  <a href={t.url_base} target="_blank" rel="noreferrer" className={t.activa ? 'hover:text-acento' : 'text-tenue'}>{tiendaCorta(t.nombre)}</a>
                </td>
                <td className="py-1.5 pr-2">
                  <Interruptor activo={t.activa} etiqueta={t.activa ? 'Dejar de consultarla' : 'Volver a consultarla'} alCambiar={(activa) => guardar(t.id, { activa })} />
                </td>
                <td className="py-1.5 pr-2">
                  <CampoNumero valor={t.comision_pct} etiqueta={`Comisión de ${t.nombre}`} sufijo="%" ancho="w-20" paso={0.5} alGuardar={(v) => guardar(t.id, { comision_pct: v ?? 0 })} />
                </td>
                <td className="py-1.5 pr-2">
                  <CampoNumero valor={t.descuento_pct} etiqueta={`Descuento de ${t.nombre}`} sufijo="%" ancho="w-20" paso={0.5} alGuardar={(v) => guardar(t.id, { descuento_pct: v ?? 0 })} />
                </td>
                <td className="py-1.5 pr-2">
                  <CampoTexto valor={t.descuento_nota} etiqueta={`Nota del descuento de ${t.nombre}`} placeholder="Código o hasta cuándo" alGuardar={(v) => guardar(t.id, { descuento_nota: v })} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Bloque>
  )
}

function AltaEntrega({ tiendas, modalidades }: { tiendas: FilaTienda[]; modalidades: Record<string, string> }) {
  const [tiendaId, setTiendaId] = useState('')
  const [modalidad, setModalidad] = useState(Object.keys(modalidades)[0] ?? '')
  const [costo, setCosto] = useState('0')
  const [gratis, setGratis] = useState('')
  const [comuna, setComuna] = useState('')
  const [preferida, setPreferida] = useState(false)
  const escribir = useEscribirAjuste()

  const enviar = (e: FormEvent) => {
    e.preventDefault()
    escribir.mutate({
      metodo: 'POST', ruta: 'entregas',
      cuerpo: { tienda_id: Number(tiendaId), modalidad, costo: Number(costo) || 0, gratis_desde: gratis ? Number(gratis) : null, comuna, preferida },
    })
  }
  return (
    <form onSubmit={enviar} className="mt-3 space-y-2 rounded-lg border border-borde bg-superficie-2 p-3">
      <p className="text-sm font-medium">Agregar o actualizar una modalidad</p>
      <div className="flex flex-wrap items-center gap-2">
        <select required value={tiendaId} onChange={(e) => setTiendaId(e.target.value)} aria-label="Tienda" className={claseEntrada}>
          <option value="">Tienda…</option>
          {tiendas.filter((t) => !t.nombre.includes('cardkingdom')).map((t) => <option key={t.id} value={t.id}>{tiendaCorta(t.nombre)}</option>)}
        </select>
        <select value={modalidad} onChange={(e) => setModalidad(e.target.value)} aria-label="Modalidad" className={claseEntrada}>
          {Object.entries(modalidades).map(([clave, etiqueta]) => <option key={clave} value={clave}>{etiqueta}</option>)}
        </select>
        <input type="number" min={0} step={500} value={costo} onChange={(e) => setCosto(e.target.value)} aria-label="Costo" placeholder="Costo" className={`${claseEntrada} w-28`} />
        <input type="number" min={0} step={1000} value={gratis} onChange={(e) => setGratis(e.target.value)} aria-label="Gratis desde" placeholder="Gratis desde" className={`${claseEntrada} w-32`} />
        <input value={comuna} onChange={(e) => setComuna(e.target.value)} aria-label="Comuna" placeholder="Comuna" className={`${claseEntrada} w-36`} />
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={preferida} onChange={(e) => setPreferida(e.target.checked)} className="accent-[var(--acento)]" /> Preferida
        </label>
        <Boton type="submit" icono={<Plus className="size-4" />} cargando={escribir.isPending} disabled={!tiendaId}>Guardar</Boton>
      </div>
      <Resultado error={escribir.error} exito={escribir.isSuccess ? 'Modalidad guardada: el costo real ya la usa.' : null} />
    </form>
  )
}

function TablaEntregas() {
  const { data } = useAjuste<DatosEntregas>('entregas')
  const { data: tiendas } = useAjuste<FilaTienda[]>('tiendas')
  const escribir = useEscribirAjuste()
  const guardar = (id: number, cuerpo: Partial<FilaEntrega>) => escribir.mutate({ metodo: 'PATCH', ruta: `entregas/${id}`, cuerpo })
  const ordenadas = [...(data?.entregas ?? [])].sort((a, b) => a.tienda.localeCompare(b.tienda))

  return (
    <Bloque
      titulo="Cómo llega la carta"
      descripcion="Cada forma de recibir la carta es una fila. La preferida es la que usa el costo real; si ninguna lo está, gana la más barata. El costo es por pedido y se reparte entre las cartas de la canasta. «Gratis desde» vacío significa que nunca es gratis."
    >
      {data && data.sin_entrega.length > 0 && (
        <div className="mb-3">
          <Aviso tono="medio" icono={<AlertTriangle className="size-4" />} titulo={`Sin modalidad declarada: ${data.sin_entrega.map(tiendaCorta).join(', ')}`}>
            Se comparan como si la entrega fuera gratis y quedan favorecidas en el ranking.
          </Aviso>
        </div>
      )}
      <Resultado error={escribir.error} />
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Tienda</th>
              <th className="py-2 pr-2 font-medium">Modalidad</th>
              <th className="py-2 pr-2 font-medium">Costo</th>
              <th className="py-2 pr-2 font-medium">Gratis desde</th>
              <th className="py-2 pr-2 font-medium">Plazo</th>
              <th className="py-2 pr-2 font-medium">Comuna</th>
              <th className="py-2 pr-2 font-medium">Preferida</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {ordenadas.map((e) => (
              <tr key={e.id} className="border-b border-borde/70 last:border-0">
                <td className="py-1.5 pr-2">{tiendaCorta(e.tienda)}</td>
                <td className="py-1.5 pr-2 text-suave">{data?.modalidades[e.modalidad] ?? e.modalidad}</td>
                <td className="py-1.5 pr-2"><CampoNumero valor={e.costo} etiqueta="Costo" prefijo="$" paso={500} alGuardar={(v) => guardar(e.id, { costo: v ?? 0 })} /></td>
                <td className="py-1.5 pr-2"><CampoNumero valor={e.gratis_desde} etiqueta="Gratis desde" prefijo="$" paso={1000} ancho="w-28" alGuardar={(v) => guardar(e.id, { gratis_desde: v })} /></td>
                <td className="py-1.5 pr-2"><CampoNumero valor={e.plazo_dias} etiqueta="Plazo en días" sufijo="d" ancho="w-16" alGuardar={(v) => guardar(e.id, { plazo_dias: v })} /></td>
                <td className="py-1.5 pr-2"><CampoTexto valor={e.comuna} etiqueta="Comuna" ancho="w-32" alGuardar={(v) => guardar(e.id, { comuna: v })} /></td>
                <td className="py-1.5 pr-2">
                  <input
                    type="radio" name={`preferida-${e.tienda_id}`} checked={e.preferida} aria-label="Preferida"
                    onChange={() => guardar(e.id, { preferida: true })} className="accent-[var(--acento)]"
                  />
                </td>
                <td className="py-1.5 text-right">
                  <button
                    type="button" title="Quitar esta modalidad" onClick={() => escribir.mutate({ metodo: 'DELETE', ruta: `entregas/${e.id}` })}
                    className="rounded-md p-1.5 text-suave hover:bg-malo-suave hover:text-malo"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data && tiendas && <AltaEntrega tiendas={tiendas} modalidades={data.modalidades} />}
    </Bloque>
  )
}

export function Tiendas() {
  return (
    <div className="space-y-5">
      <TablaTiendas />
      <TablaEntregas />
    </div>
  )
}
