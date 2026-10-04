// Armazón de la app: barra superior con la navegación y el estado del
// benchmark siempre a la vista.

import clsx from 'clsx'
import { RefreshCw } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'

import { useEstado } from '../api/consultas'
import { clp } from '../lib/formato'

const SECCIONES = [
  { ruta: '/', etiqueta: 'Comprar' },
  { ruta: '/actualizar', etiqueta: 'Actualizar' },
  { ruta: '/buscar', etiqueta: 'Buscar carta' },
  { ruta: '/evolucion', etiqueta: 'Evolución' },
  { ruta: '/ajustes', etiqueta: 'Ajustes' },
]

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="size-7" aria-hidden="true">
      <rect width="32" height="32" rx="7" className="fill-acento" />
      <path d="M16 5l3.2 7.3 7.8.7-5.9 5.2 1.8 7.8L16 22l-6.9 4 1.8-7.8L5 13l7.8-.7z" fill="#fde68a" />
    </svg>
  )
}

export function Layout() {
  const { data: estado } = useEstado()
  const corriendo = estado && (estado.corrida.corriendo || estado.corrida_externa || estado.renovacion.corriendo)

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-borde bg-superficie/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1500px] items-center gap-6 px-4">
          <NavLink to="/" className="flex shrink-0 items-center gap-2 font-semibold">
            <Logo />
            <span className="hidden sm:inline">MTG Price Tracker</span>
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
              </NavLink>
            ))}
          </nav>
          {estado?.tasa && (
            <span className="cifra ml-auto hidden shrink-0 text-xs text-tenue md:inline" title="Tasa CLP/USD vigente">
              US$1 = {clp(estado.tasa)}
            </span>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-[1500px] px-4 py-5">
        <Outlet />
      </main>
    </div>
  )
}
