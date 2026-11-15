import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Route, Routes } from 'react-router-dom'

import { Layout } from './componentes/Layout'
import { ProveedorParametros } from './lib/parametros'
import { Actualizar } from './paginas/Actualizar'
import { Ajustes } from './paginas/ajustes/Ajustes'
import { Buscar } from './paginas/Buscar'
import { Coleccion } from './paginas/Coleccion'
import { Mazo, Mazos } from './paginas/Mazos'
import { Comprar } from './paginas/Comprar'
import { Evolucion } from './paginas/Evolucion'
import { Sondeos } from './paginas/Sondeos'
import { WhatsApp } from './paginas/WhatsApp'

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
        <Route path="buscar" element={<Buscar />} />
        <Route path="sondeos" element={<Sondeos />} />
        <Route path="evolucion" element={<Evolucion />} />
        <Route path="whatsapp" element={<WhatsApp />} />
        <Route path="mazos" element={<Mazos />} />
        <Route path="mazos/:id" element={<Mazo />} />
        <Route path="coleccion" element={<Coleccion />} />
        <Route path="ajustes/*" element={<Ajustes />} />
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
