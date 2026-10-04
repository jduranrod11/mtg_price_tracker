// Ajustes: lo que alimenta al pipeline. Cada subsección tiene su ruta, así se
// puede enlazar y recargar sin perder dónde estabas.

import clsx from 'clsx'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { Rechazos, Tasa } from './Otros'
import { Tiendas } from './Tiendas'
import { Tokens } from './Tokens'
import { Vendedores } from './Vendedores'
import { Wishlist } from './Wishlist'

const SECCIONES = [
  { ruta: 'wishlist', etiqueta: 'Wishlist' },
  { ruta: 'tokens', etiqueta: 'Tokens' },
  { ruta: 'tiendas', etiqueta: 'Tiendas y entregas' },
  { ruta: 'vendedores', etiqueta: 'Vendedores' },
  { ruta: 'rechazos', etiqueta: 'Ofertas rechazadas' },
  { ruta: 'tasa', etiqueta: 'Tasa de cambio' },
]

export function Ajustes() {
  return (
    <div className="grid gap-5 lg:grid-cols-[200px_1fr]">
      <nav className="flex gap-1 overflow-x-auto lg:flex-col" aria-label="Secciones de ajustes">
        {SECCIONES.map((s) => (
          <NavLink
            key={s.ruta}
            to={`/ajustes/${s.ruta}`}
            className={({ isActive }) =>
              clsx(
                'rounded-lg px-3 py-2 text-sm whitespace-nowrap transition',
                isActive ? 'bg-acento-suave font-medium text-acento' : 'text-suave hover:bg-superficie hover:text-texto',
              )
            }
          >
            {s.etiqueta}
          </NavLink>
        ))}
        <p className="mt-3 hidden px-3 text-xs text-tenue lg:block">
          Los cambios se aplican al instante sobre el carrito y la historia; los precios nuevos llegan con la próxima corrida.
        </p>
      </nav>
      <div className="min-w-0">
        <Routes>
          <Route index element={<Navigate to="/ajustes/wishlist" replace />} />
          <Route path="wishlist" element={<Wishlist />} />
          <Route path="tokens" element={<Tokens />} />
          <Route path="tiendas" element={<Tiendas />} />
          <Route path="vendedores" element={<Vendedores />} />
          <Route path="rechazos" element={<Rechazos />} />
          <Route path="tasa" element={<Tasa />} />
        </Routes>
      </div>
    </div>
  )
}
