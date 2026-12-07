// Cambiar el comandante de un mazo ya cargado (2026-12-07): el de Matías se pegó sin la línea
// «Commander» y quedó sin comandante, y también sirve para probar otra carta. Primero la vista
// previa con lo que no calza (un comandante ilegal, cartas fuera de su identidad, el tamaño) y
// después el cambio; con avisos, el botón dice «Cambiar igual» y el servidor exige aceptarlos.

import { Crown, Plus, Search, X } from 'lucide-react'
import { useState } from 'react'

import { urlImagen } from '../api/cliente'
import { useCambiarComandante, useComandantes } from '../api/consultas'
import type { AvisoComandante, DetalleMazo } from '../api/tipos'
import { Aviso, Boton, Tarjeta } from './ui/base'

export function ListaAvisos({ avisos }: { avisos: AvisoComandante[] }) {
  return (
    <ul className="space-y-1">
      {avisos.map((a) => (
        <li key={a.codigo + a.mensaje} className={a.gravedad === 'error' ? 'text-malo' : 'text-medio'}>{a.mensaje}</li>
      ))}
    </ul>
  )
}

export function CambiarComandante({ mazo, alCerrar }: { mazo: DetalleMazo; alCerrar: () => void }) {
  const actuales = mazo.comandantes
  const [elegidos, setElegidos] = useState<string[]>(actuales.length ? actuales : [])
  const [texto, setTexto] = useState('')
  const [quitar, setQuitar] = useState(false)
  const cambiar = useCambiarComandante(mazo.id)
  // Con uno elegido, el buscador ofrece también los Background: van de segundo comandante.
  const sugerencias = useComandantes(texto, elegidos.length === 1)
  const previa = cambiar.data && !cambiar.data.guardado ? cambiar.data : null

  const elegir = (nombre: string) => {
    cambiar.reset()
    setTexto('')
    // Un segundo comandante solo como compañero: el primero se reemplaza si ya hay dos.
    setElegidos((e) => (e.includes(nombre) ? e : e.length >= 2 ? [e[0], nombre] : [...e, nombre]))
  }
  const sacar = (nombre: string) => { cambiar.reset(); setElegidos((e) => e.filter((n) => n !== nombre)) }
  const reemplazar = (nombre: string) => { cambiar.reset(); setTexto(''); setElegidos([nombre]) }
  const pedido = { comandantes: elegidos, quitar_anteriores: quitar }
  const sinCambio = elegidos.length === actuales.length && elegidos.every((n) => actuales.includes(n))
  const delMazo = mazo.posibles_comandantes.filter((n) => !elegidos.includes(n))

  return (
    <Tarjeta className="space-y-4 p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-medium"><Crown className="size-4 text-acento" /> Comandante</h2>
        <button type="button" onClick={alCerrar} aria-label="Cerrar" className="rounded p-1 text-tenue hover:text-texto">
          <X className="size-4" />
        </button>
      </div>

      {/* Lo elegido, con su carta: se ve de inmediato si es la que se quería. */}
      {elegidos.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {elegidos.map((n) => (
            <figure key={n} className="w-32 space-y-1">
              <img src={urlImagen(n, null, 'normal')} alt={n} className="aspect-[488/680] w-full rounded-lg bg-superficie-2 object-cover" />
              <figcaption className="flex items-start justify-between gap-1 text-xs">
                <span className="line-clamp-2">{n}</span>
                <button type="button" onClick={() => sacar(n)} aria-label={`Sacar a ${n}`} className="text-tenue hover:text-malo">
                  <X className="size-3.5" />
                </button>
              </figcaption>
            </figure>
          ))}
        </div>
      )}

      {delMazo.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs text-tenue">Del mazo, pueden ser comandante:</p>
          <div className="flex flex-wrap gap-1.5">
            {delMazo.map((n) => (
              <button key={n} type="button" onClick={() => reemplazar(n)}
                      className="rounded-full border border-borde px-2.5 py-1 text-sm hover:border-acento">{n}</button>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-1.5">
        <label className="relative block">
          <span className="sr-only">Buscar otra carta</span>
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-tenue" />
          <input value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Buscar otra carta (o un compañero)"
                 className="h-10 w-full rounded-md border border-borde bg-fondo pr-3 pl-8 text-sm" />
        </label>
        {(sugerencias.data?.comandantes.length ?? 0) > 0 && (
          <ul className="max-h-56 overflow-y-auto rounded-md border border-borde">
            {sugerencias.data!.comandantes.map((n) => (
              <li key={n} className="flex items-center justify-between gap-2 border-b border-borde px-3 py-2 text-sm last:border-0">
                <button type="button" className="text-left hover:text-acento" onClick={() => reemplazar(n)}>{n}</button>
                {elegidos.length === 1 && !elegidos.includes(n) && (
                  <button type="button" onClick={() => elegir(n)} title="Agregarlo como compañero"
                          className="inline-flex shrink-0 items-center gap-1 text-xs text-tenue hover:text-acento">
                    <Plus className="size-3.5" /> compañero
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {actuales.length > 0 && !sinCambio && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={quitar} onChange={(e) => { cambiar.reset(); setQuitar(e.target.checked) }} />
          Sacar del mazo a {actuales.join(' y ')} (si no, pasa al mazo principal)
        </label>
      )}

      {previa && (previa.avisos.length > 0
        ? <Aviso tono={previa.avisos.some((a) => a.gravedad === 'error') ? 'malo' : 'medio'} titulo="Antes de cambiarlo">
            <ListaAvisos avisos={previa.avisos} />
          </Aviso>
        : <Aviso tono="bueno" titulo="Todo en orden">Es legal y el mazo calza con su identidad.</Aviso>)}
      {cambiar.error && <Aviso tono="malo" titulo="No se pudo">{cambiar.error.message}</Aviso>}

      <div className="flex flex-wrap gap-2">
        {!previa ? (
          <Boton variante="primario" disabled={!elegidos.length || sinCambio} cargando={cambiar.isPending}
                 onClick={() => cambiar.mutate({ ...pedido, guardar: false })}>
            Revisar
          </Boton>
        ) : (
          <Boton variante="primario" cargando={cambiar.isPending}
                 onClick={() => cambiar.mutate({ ...pedido, guardar: true, aceptar_avisos: previa.avisos.length > 0 },
                                               { onSuccess: alCerrar })}>
            {previa.avisos.length ? 'Cambiar igual' : 'Cambiar comandante'}
          </Boton>
        )}
        <Boton variante="fantasma" onClick={alCerrar}>Cancelar</Boton>
      </div>
    </Tarjeta>
  )
}
