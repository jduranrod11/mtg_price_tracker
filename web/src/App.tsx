import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Route, Routes } from 'react-router-dom'

import { Layout } from './componentes/Layout'
import { ProveedorParametros } from './lib/parametros'
import { Actualizar } from './paginas/Actualizar'
import { Comprar } from './paginas/Comprar'
import { Pendiente } from './paginas/Pendiente'

export function crearClienteConsultas() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // La API ya invalida su caché cuando la base cambia: del lado del
        // navegador basta con no repetir pedidos dentro del mismo minuto.
        staleTime: 30_000,
        refetchOnWindowFocus: true,
        retry: 1,
      },
    },
  })
}

const clienteConsultas = crearClienteConsultas()

export function Rutas() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Comprar />} />
        <Route path="actualizar" element={<Actualizar />} />
        <Route
          path="buscar"
          element={<Pendiente titulo="Buscar una carta" descripcion="El precio de hoy de cualquier carta en todas las tiendas, sin agregarla a la wishlist." />}
        />
        <Route
          path="evolucion"
          element={<Pendiente titulo="Evolución de precios" descripcion="Movimientos, curvas por carta, mínimos del período y salud de las tiendas." />}
        />
        <Route
          path="ajustes"
          element={<Pendiente titulo="Ajustes" descripcion="Wishlist, tokens, tiendas, entregas, vendedores, ofertas rechazadas y tasa de cambio." />}
        />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={clienteConsultas}>
      <ProveedorParametros>
        <BrowserRouter>
          <Rutas />
        </BrowserRouter>
      </ProveedorParametros>
    </QueryClientProvider>
  )
}
