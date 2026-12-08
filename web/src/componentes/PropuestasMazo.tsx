// Compartir un mazo con un amigo, ronda 2 (2026-12-08). Dos lados de lo mismo:
// * quien mira el mazo de otro puede **ofrecerle** las cartas que le faltan y él tiene («yo la
//   tengo», si el dueño lo pidió) y **sugerirle un cambio** («saca esta, pon esta»);
// * el dueño ve lo que le propusieron y lo acepta (un cambio aceptado se aplica al mazo) o lo descarta.
// El servidor valida (`src/api/rutas/mazos.py`): aquí solo se pregunta y se muestra.

import { ArrowRightLeft, Check, Gift, MessageSquarePlus, X } from 'lucide-react'
import { useState } from 'react'

import { useProponer, useResponderPropuesta } from '../api/consultas'
import type { DetalleMazo, PropuestaMazo } from '../api/tipos'
import { hace } from '../lib/formato'
import { BuscadorDeCarta } from './BuscadorDeCarta'
import { Boton, Insignia, Tarjeta } from './ui/base'

const claseEntrada = 'h-9 rounded-lg border border-borde bg-superficie px-3 text-sm outline-none focus:border-acento'
// Las resueltas se ven un tiempo, para que el dueño sepa qué ya respondió; no todas.
const RESUELTAS_VISIBLES = 4

function QueDice({ p, paraElDueno }: { p: PropuestaMazo; paraElDueno: boolean }) {
  const quien = paraElDueno ? p.autor : 'Tú'
  if (p.tipo === 'tengo') {
    return <>{quien} {paraElDueno ? 'tiene' : 'ofreciste'} <strong className="font-medium">{p.pon}</strong>{paraElDueno ? ' y te la ofrece' : ''}</>
  }
  if (p.saca && p.pon) {
    return <>{quien} {paraElDueno ? 'sugiere' : 'sugeriste'} sacar <strong className="font-medium">{p.saca}</strong> y
      poner <strong className="font-medium">{p.pon}</strong></>
  }
  return p.pon
    ? <>{quien} {paraElDueno ? 'sugiere' : 'sugeriste'} agregar <strong className="font-medium">{p.pon}</strong></>
    : <>{quien} {paraElDueno ? 'sugiere' : 'sugeriste'} sacar <strong className="font-medium">{p.saca}</strong></>
}

function Estado({ p }: { p: PropuestaMazo }) {
  if (p.estado === 'pendiente') return <Insignia tono="medio">esperando</Insignia>
  return p.estado === 'aceptada' ? <Insignia tono="bueno">aceptada</Insignia> : <Insignia>descartada</Insignia>
}

function Fila({ p, paraElDueno, acciones }: { p: PropuestaMazo; paraElDueno: boolean; acciones?: React.ReactNode }) {
  return (
    <li className="flex flex-wrap items-start gap-x-3 gap-y-2 py-2.5">
      <span className="mt-0.5 text-acento" aria-hidden>
        {p.tipo === 'tengo' ? <Gift className="size-4" /> : <ArrowRightLeft className="size-4" />}
      </span>
      <div className="min-w-0 flex-1 text-sm">
        <p><QueDice p={p} paraElDueno={paraElDueno} /></p>
        {p.nota && <p className="mt-0.5 text-suave">«{p.nota}»</p>}
        <p className="mt-0.5 text-xs text-tenue">{hace(p.creada_utc)}</p>
      </div>
      {acciones ?? <Estado p={p} />}
    </li>
  )
}

/** Lo que le propusieron al dueño. */
export function PropuestasParaElDueno({ mazo }: { mazo: DetalleMazo }) {
  const responder = useResponderPropuesta(mazo.id)
  const [verTodas, setVerTodas] = useState(false)
  const pendientes = mazo.propuestas.filter((p) => p.estado === 'pendiente')
  const resueltas = mazo.propuestas.filter((p) => p.estado !== 'pendiente')
  if (mazo.propuestas.length === 0) return null
  const visibles = verTodas ? resueltas : resueltas.slice(0, RESUELTAS_VISIBLES)
  const desdeMoxfield = mazo.fuente_url?.includes('moxfield') || mazo.fuente_url?.includes('archidekt')
  return (
    <Tarjeta className="p-4">
      <h2 className="flex items-center gap-2 font-medium">
        <MessageSquarePlus className="size-4 text-acento" /> Lo que te proponen
        {pendientes.length > 0 && <Insignia tono="acento">{pendientes.length}</Insignia>}
      </h2>
      {pendientes.some((p) => p.tipo === 'cambio') && desdeMoxfield && (
        <p className="mt-1 text-xs text-suave">
          Un cambio aceptado se aplica aquí; anótalo también en tu fuente, porque «Volver a importar» trae la lista de allá.
        </p>
      )}
      <ul className="mt-1 divide-y divide-borde">
        {pendientes.map((p) => (
          <Fila key={p.id} p={p} paraElDueno acciones={
            <div className="flex gap-2">
              <Boton tamano="sm" icono={<Check className="size-4" />}
                     cargando={responder.isPending && responder.variables?.id === p.id && responder.variables.estado === 'aceptada'}
                     onClick={() => responder.mutate({ id: p.id, estado: 'aceptada' })}>
                {p.tipo === 'cambio' ? 'Aplicar el cambio' : 'Aceptar'}
              </Boton>
              <Boton tamano="sm" variante="fantasma" icono={<X className="size-4" />}
                     cargando={responder.isPending && responder.variables?.id === p.id && responder.variables.estado === 'descartada'}
                     onClick={() => responder.mutate({ id: p.id, estado: 'descartada' })}>
                Descartar
              </Boton>
            </div>
          } />
        ))}
        {visibles.map((p) => <Fila key={p.id} p={p} paraElDueno />)}
      </ul>
      {resueltas.length > RESUELTAS_VISIBLES && (
        <button type="button" className="mt-1 text-sm text-acento hover:underline" onClick={() => setVerTodas((v) => !v)}>
          {verTodas ? 'Ver menos' : `Ver las ${resueltas.length} respondidas`}
        </button>
      )}
      {responder.error && <p className="mt-2 text-sm text-malo">{responder.error.message}</p>}
    </Tarjeta>
  )
}

/** Quien mira el mazo de otro: ofrecerle lo que le falta y sugerirle cambios. */
export function AyudarAlDueno({ mazo }: { mazo: DetalleMazo }) {
  const proponer = useProponer(mazo.id)
  const [nota, setNota] = useState('')
  const [saca, setSaca] = useState('')
  const [pon, setPon] = useState('')
  const ofrecidas = new Set(mazo.propuestas.filter((p) => p.tipo === 'tengo' && p.estado === 'pendiente').map((p) => p.pon))
  // Solo del principal: sacar del maybeboard no cambia lo que se juega.
  const sacables = [...new Set(mazo.entradas.filter((e) => e.seccion === 'mainboard').map((e) => e.carta_nombre))].sort()
  const enviarCambio = () => proponer.mutate(
    { tipo: 'cambio', saca: saca || null, pon: pon.trim() || null, nota: nota.trim() || null },
    { onSuccess: () => { setSaca(''); setPon(''); setNota('') } })

  return (
    <Tarjeta className="space-y-4 p-4">
      <h2 className="flex items-center gap-2 font-medium"><MessageSquarePlus className="size-4 text-acento" /> Ayúdale con su mazo</h2>
      <label className="block text-sm text-suave">
        Mensaje para {mazo.dueno} (opcional): va con lo que le ofrezcas o sugieras
        <input value={nota} onChange={(e) => setNota(e.target.value)} maxLength={280}
               placeholder="Te la presto el sábado" className={`${claseEntrada} mt-1 block w-full`} />
      </label>

      {mazo.pide_ofertas && (
        <section className="space-y-2">
          <h3 className="text-sm font-medium">Tienes cartas que le faltan</h3>
          {mazo.puedes_ofrecer.length === 0
            ? <p className="text-sm text-suave">{mazo.dueno} pidió que le ofrezcan lo que le falta, pero no tienes ninguna de esas cartas.</p>
            : (
              <>
                <p className="text-sm text-suave">
                  {mazo.dueno} pidió que le ofrezcan lo que le falta. Ofrécele una para prestársela, cambiarla o vendérsela.
                </p>
                <ul className="flex flex-wrap gap-2">
                  {mazo.puedes_ofrecer.map((carta) => (
                    <li key={carta} className="flex items-center gap-2 rounded-lg border border-borde bg-superficie py-1 pr-1 pl-3 text-sm">
                      {carta}
                      {ofrecidas.has(carta)
                        ? <Insignia tono="bueno">ofrecida</Insignia>
                        : <Boton tamano="sm" variante="fantasma" icono={<Gift className="size-4" />}
                                 cargando={proponer.isPending && proponer.variables?.pon === carta}
                                 onClick={() => proponer.mutate({ tipo: 'tengo', pon: carta, nota: nota.trim() || null })}>
                            Ofrecer
                          </Boton>}
                    </li>
                  ))}
                </ul>
              </>
            )}
        </section>
      )}

      <section className="space-y-2">
        <h3 className="text-sm font-medium">Sugerirle un cambio</h3>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <label className="text-sm text-suave">
            Sacar
            <select value={saca} onChange={(e) => setSaca(e.target.value)} className={`${claseEntrada} mt-1 block w-full max-w-full`}>
              <option value="">Nada</option>
              {sacables.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <div className="text-sm text-suave">
            Poner
            <div className="mt-1"><BuscadorDeCarta valor={pon} alCambiar={setPon} alElegir={setPon} placeholder="Nombre de la carta" /></div>
          </div>
        </div>
        <Boton tamano="sm" icono={<ArrowRightLeft className="size-4" />} disabled={!saca && !pon.trim()}
               cargando={proponer.isPending && proponer.variables?.tipo === 'cambio'} onClick={enviarCambio}>
          Enviar sugerencia
        </Boton>
      </section>
      {proponer.error && <p className="text-sm text-malo">{proponer.error.message}</p>}

      {mazo.propuestas.length > 0 && (
        <section>
          <h3 className="text-sm font-medium">Lo que le propusiste</h3>
          <ul className="divide-y divide-borde">{mazo.propuestas.map((p) => <Fila key={p.id} p={p} paraElDueno={false} />)}</ul>
        </section>
      )}
    </Tarjeta>
  )
}
