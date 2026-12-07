// Armazón de la app: barra superior con la navegación y el estado del
// benchmark siempre a la vista.

import clsx from 'clsx'
import { BookOpen, Eye, Layers, RefreshCw, Search, ShoppingCart, type LucideIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'

import { useEstado } from '../api/consultas'
import { clp } from '../lib/formato'
import { useEsAdmin, useSesionSiHay } from '../lib/sesion'
import { SelectorPersona } from './SelectorPersona'

// `admin`: solo el administrador la ve (`cuentas.md`); a un amigo el servidor también se la niega.
// `icono`: va también en la barra de abajo del teléfono (Fase 2, 2026-12-07): los amigos entran desde
// ahí y la barra de arriba cortaba las secciones.
const SECCIONES: { ruta: string; etiqueta: string; admin?: boolean; icono?: LucideIcon; corta?: string }[] = [
  { ruta: '/', etiqueta: 'Comprar', icono: ShoppingCart },
  { ruta: '/actualizar', etiqueta: 'Actualizar', admin: true },
  { ruta: '/buscar', etiqueta: 'Buscar carta', icono: Search, corta: 'Buscar' },
  { ruta: '/sondeos', etiqueta: 'Sondear set', admin: true },
  { ruta: '/evolucion', etiqueta: 'Evolución', admin: true },
  { ruta: '/whatsapp', etiqueta: 'WhatsApp', admin: true },
  { ruta: '/mazos', etiqueta: 'Mazos', icono: Layers },
  { ruta: '/coleccion', etiqueta: 'Colección', icono: BookOpen },
  { ruta: '/ajustes', etiqueta: 'Ajustes', admin: true },
]

// El sello (Urza con la Mightstone y la Weakstone por ojos) es el mismo archivo
// que el favicon; el medallón completo vive en `marca/`.
function Logo() {
  return <img src="/sello.svg" alt="" className="size-8 shrink-0" />
}

export function Layout() {
  const { data: estado } = useEstado()
  const admin = useEsAdmin()
  const sesion = useSesionSiHay()
  const viendoComo = sesion?.usuario?.viendo_como ? sesion.usuario.persona : null
  const corriendo = estado && (estado.corrida.corriendo || estado.corrida_externa || estado.renovacion.corriendo)
  // Un grupo de WhatsApp por exportar: sus mensajes se borran a los 7 días.
  const exportar = (estado?.whatsapp?.length ?? 0) > 0

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-borde bg-superficie/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1500px] items-center gap-6 px-4">
          <NavLink to="/" className="flex shrink-0 items-center gap-2.5">
            <Logo />
            <span className="hidden font-marca text-[15px] font-bold tracking-[0.08em] uppercase sm:inline">
              MTG <span className="text-marca">Price</span> Tracker
            </span>
          </NavLink>
          <nav className="-mb-px flex h-full min-w-0 items-stretch gap-1 overflow-x-auto">
            {SECCIONES.filter((s) => admin || !s.admin).map((s) => (
              <NavLink
                key={s.ruta}
                to={s.ruta}
                end={s.ruta === '/'}
                className={({ isActive }) =>
                  clsx(
                    // En el teléfono las que tienen ícono van en la barra de abajo.
                    'items-center border-b-2 px-3 text-sm whitespace-nowrap transition',
                    s.icono ? 'hidden sm:flex' : 'flex',
                    isActive ? 'border-acento font-medium text-texto' : 'border-transparent text-suave hover:text-texto',
                  )
                }
              >
                {s.etiqueta}
                {s.ruta === '/actualizar' && corriendo && <RefreshCw className="ml-1.5 size-3.5 animate-spin text-acento" />}
                {s.ruta === '/whatsapp' && exportar && (
                  <span className="ml-1.5 size-1.5 rounded-full bg-medio" title="Hay chats por exportar" />
                )}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex shrink-0 items-center gap-3">
            {estado?.tasa && (
              <span className="cifra hidden text-xs text-tenue md:inline" title="Tasa CLP/USD vigente">
                US$1 = {clp(estado.tasa)}
              </span>
            )}
            <SelectorPersona />
          </div>
        </div>
        {/* «Ver como» (`cuentas.md`): siempre a la vista, para no olvidar que lo que se hace queda a su nombre. */}
        {viendoComo && (
          <div role="status" className="border-t border-medio/40 bg-medio-suave">
            <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-3 gap-y-1 px-4 py-1.5 text-sm">
              <Eye className="size-4 shrink-0 text-medio" />
              <span>
                Estás viendo la app como la ve <strong>{viendoComo}</strong>. Lo que hagas queda a su nombre.
              </span>
              <button type="button" onClick={() => sesion?.verComo(null).catch(() => window.location.reload())}
                      className="ml-auto rounded-md border border-borde bg-superficie px-2.5 py-0.5 text-sm font-medium hover:bg-superficie-2">
                Volver a administrador
              </button>
            </div>
          </div>
        )}
      </header>
      <main className="mx-auto max-w-[1500px] px-4 pt-5 pb-24 sm:pb-5">
        <Outlet />
      </main>
      {/* Pestañas del teléfono, al alcance del pulgar. */}
      <nav
        aria-label="Secciones"
        className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-4 border-t border-borde bg-superficie/95 pb-[env(safe-area-inset-bottom)] backdrop-blur sm:hidden"
      >
        {SECCIONES.filter((s) => s.icono && (admin || !s.admin)).map((s) => {
          const Icono = s.icono!
          return (
            <NavLink
              key={s.ruta} to={s.ruta} end={s.ruta === '/'}
              className={({ isActive }) => clsx(
                'flex h-14 flex-col items-center justify-center gap-0.5 text-[11px]',
                isActive ? 'font-medium text-acento' : 'text-suave',
              )}
            >
              <Icono className="size-5" aria-hidden />
              {s.corta ?? s.etiqueta}
            </NavLink>
          )
        })}
      </nav>
    </div>
  )
}
