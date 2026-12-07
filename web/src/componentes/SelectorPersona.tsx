// «Quién soy», en la barra: la persona a la que van por defecto «La compré» y la colección
// (`compras.md`). Deja agregar una persona nueva (nombre y, si se quiere, el correo con que
// entrará cuando la app tenga cuentas).

import clsx from 'clsx'
import { Check, ChevronDown, Eye, LogOut, ShieldCheck, Truck, UserRound, UserRoundPlus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { useCrearPersona, usePersonas, useSolicitudes } from '../api/consultas'
import { elegirPersona, usePersonaActiva } from '../lib/persona'
import { useSesionSiHay } from '../lib/sesion'
import { Solicitudes } from './Solicitudes'
import { Boton } from './ui/base'

export function SelectorPersona() {
  const { data } = usePersonas()
  const nombres = data?.personas.map((p) => p.nombre)
  const activa = usePersonaActiva(nombres)
  const [abierto, setAbierto] = useState(false)
  const [nombre, setNombre] = useState('')
  const [correo, setCorreo] = useState('')
  const crear = useCrearPersona()
  const caja = useRef<HTMLDivElement>(null)
  const sesion = useSesionSiHay()
  const conLogin = sesion?.conLogin ?? false
  const usuario = sesion?.usuario ?? null
  // Un amigo (`cuentas.md`) es siempre él: ni elige persona ni agrega otras.
  const admin = usuario?.admin ?? true
  const viendoComo = usuario?.viendo_como ?? false
  // Quién pide entrar (2026-12-07): solo con login y solo el administrador de verdad.
  const { data: solicitudes } = useSolicitudes(conLogin && admin)
  const pendientes = solicitudes?.solicitudes?.filter((s) => s.estado === 'pendiente').length ?? 0
  const [errorVista, setErrorVista] = useState<string | null>(null)
  const cambiarVista = (persona: string | null) => {
    setErrorVista(null)
    sesion?.verComo(persona).catch((e: unknown) => setErrorVista(e instanceof Error ? e.message : String(e)))
  }

  useEffect(() => {
    if (!abierto) return
    const cerrar = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !caja.current?.contains(e.target as Node)) setAbierto(false)
    }
    document.addEventListener('mousedown', cerrar)
    document.addEventListener('keydown', cerrar)
    return () => {
      document.removeEventListener('mousedown', cerrar)
      document.removeEventListener('keydown', cerrar)
    }
  }, [abierto])

  if (!activa) return null
  const agregar = () =>
    crear.mutate({ nombre: nombre.trim(), correo: correo.trim() || null }, {
      onSuccess: (p) => {
        elegirPersona(p.nombre)
        setNombre('')
        setCorreo('')
        setAbierto(false)
      },
    })

  return (
    <div ref={caja} className="relative shrink-0">
      <button
        type="button" onClick={() => setAbierto((a) => !a)} aria-expanded={abierto} aria-haspopup="menu"
        title="Quién está usando la app: a esta persona van tus compras"
        className="flex h-8 items-center gap-1.5 rounded-lg border border-borde px-2.5 text-sm hover:bg-superficie-2"
      >
        <UserRound className="size-4 text-suave" />
        {/* En el teléfono, solo el ícono: la barra se queda para la navegación. */}
        <span className="sr-only sm:not-sr-only sm:max-w-[9rem] sm:truncate">{activa}</span>
        <ChevronDown className="hidden size-3.5 text-tenue sm:block" />
        {pendientes > 0 && (
          <span className="grid size-5 place-items-center rounded-full bg-acento text-xs font-medium text-acento-texto"
                title={`${pendientes} ${pendientes === 1 ? 'persona pide' : 'personas piden'} entrar`}>
            {pendientes}
          </span>
        )}
      </button>
      {abierto && (
        <div role="menu" className="absolute right-0 z-30 mt-1 w-64 rounded-xl border border-borde bg-superficie p-2 shadow-lg">
          {solicitudes?.solicitudes && <Solicitudes solicitudes={solicitudes.solicitudes} />}
          <p className="px-2 pb-1 text-xs text-tenue">
            {admin ? 'Quién soy' : viendoComo ? `Viendo la app como ${usuario?.persona}` : usuario?.correo}
          </p>
          {admin && data?.personas.map((p) => (
            <button
              key={p.nombre} type="button" role="menuitemradio" aria-checked={p.nombre === activa}
              onClick={() => { elegirPersona(p.nombre); setAbierto(false) }}
              className={clsx('flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm hover:bg-superficie-2',
                p.nombre === activa && 'font-medium')}
            >
              <span className="truncate">
                {p.nombre}
                {p.correo && <span className="ml-1.5 text-xs text-tenue">{p.correo}</span>}
              </span>
              {p.nombre === activa && <Check className="size-4 shrink-0 text-acento" />}
            </button>
          ))}
          {admin && sesion && (
            <div className="mt-2 border-t border-borde px-1 pt-2">
              <p className="flex items-center gap-1.5 px-1 pb-1 text-xs text-tenue">
                <Eye className="size-3.5" /> Ver la app como la ve…
              </p>
              {data?.personas.map((p) => (
                <button
                  key={p.nombre} type="button" role="menuitem" onClick={() => cambiarVista(p.nombre)}
                  title={`La app tal como la ve ${p.nombre}, sin tus permisos de administrador`}
                  className="flex w-full items-center rounded-md px-2 py-1.5 text-left text-sm hover:bg-superficie-2"
                >
                  <span className="truncate">{p.nombre}</span>
                </button>
              ))}
            </div>
          )}
          {viendoComo && sesion && (
            <button type="button" role="menuitem" onClick={() => cambiarVista(null)}
                    className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-superficie-2">
              <ShieldCheck className="size-4 text-acento" /> Volver a administrador
            </button>
          )}
          {errorVista && <p role="alert" className="px-2 pt-1 text-xs text-malo">{errorVista}</p>}
          {admin && <form
            className="mt-2 space-y-1.5 border-t border-borde px-1 pt-2"
            onSubmit={(e) => { e.preventDefault(); if (nombre.trim()) agregar() }}
          >
            <p className="flex items-center gap-1.5 px-1 text-xs text-tenue"><UserRoundPlus className="size-3.5" /> Agregar persona</p>
            <input
              value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder="Nombre" aria-label="Nombre"
              maxLength={40} className="h-8 w-full rounded-md border border-borde bg-fondo px-2 text-sm"
            />
            <input
              value={correo} onChange={(e) => setCorreo(e.target.value)} placeholder="Correo (opcional, para su cuenta)"
              aria-label="Correo" type="email" maxLength={120}
              className="h-8 w-full rounded-md border border-borde bg-fondo px-2 text-sm"
            />
            {crear.error && <p className="px-1 text-xs text-malo">{crear.error.message}</p>}
            <Boton tamano="sm" variante="primario" className="w-full" cargando={crear.isPending}
                   disabled={!nombre.trim()} onClick={() => nombre.trim() && agregar()}>
              Agregar
            </Boton>
          </form>}
          <Link to="/entregas" role="menuitem" onClick={() => setAbierto(false)}
                className="mt-2 flex w-full items-center gap-2 rounded-md border-t border-borde px-2 pt-2 pb-1.5 text-left text-sm hover:bg-superficie-2">
            <Truck className="size-4 text-suave" /> Cómo recibo de cada tienda
          </Link>
          {conLogin && (
            <button type="button" role="menuitem" onClick={() => void sesion?.salir()}
                    className="mt-2 flex w-full items-center gap-2 rounded-md border-t border-borde px-2 pt-2 pb-1.5 text-left text-sm text-suave hover:text-texto">
              <LogOut className="size-4" /> Salir
            </button>
          )}
        </div>
      )}
    </div>
  )
}
