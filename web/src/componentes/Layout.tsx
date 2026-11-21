// Armazón de la app: barra superior con la navegación y el estado del
// benchmark siempre a la vista.

import clsx from 'clsx'
import { RefreshCw } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'

import { useEstado } from '../api/consultas'
import { clp } from '../lib/formato'
import { SelectorPersona } from './SelectorPersona'

const SECCIONES = [
  { ruta: '/', etiqueta: 'Comprar' },
  { ruta: '/actualizar', etiqueta: 'Actualizar' },
  { ruta: '/buscar', etiqueta: 'Buscar carta' },
  { ruta: '/sondeos', etiqueta: 'Sondear set' },
  { ruta: '/evolucion', etiqueta: 'Evolución' },
  { ruta: '/whatsapp', etiqueta: 'WhatsApp' },
  { ruta: '/mazos', etiqueta: 'Mazos' },
  { ruta: '/coleccion', etiqueta: 'Colección' },
  { ruta: '/ajustes', etiqueta: 'Ajustes' },
]

// El sello (Urza con la Mightstone y la Weakstone por ojos) es el mismo archivo
// que el favicon; el medallón completo vive en `marca/`.
function Logo() {
  return <img src="/sello.svg" alt="" className="size-8 shrink-0" />
}

export function Layout() {
  const { data: estado } = useEstado()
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
          <nav className="-mb-px flex h-full items-stretch gap-1 overflow-x-auto">
            {SECCIONES.map((s) => (
              <NavLink
                key={s.ruta}
                to={s.ruta}
                end={s.ruta === '/'}
                className={({ isActive }) =>
                  clsx(
                    'flex items-center border-b-2 px-3 text-sm whitespace-nowrap transition',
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
      </header>
      <main className="mx-auto max-w-[1500px] px-4 py-5">
        <Outlet />
      </main>
    </div>
  )
}
