import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'

import { Entrar } from './componentes/Entrar'
import { Layout } from './componentes/Layout'
import { Aviso, Cargando } from './componentes/ui/base'
import { ProveedorParametros } from './lib/parametros'
import { ProveedorSesion, useEsAdmin, useSesion } from './lib/sesion'
import { Actualizar } from './paginas/Actualizar'
import { Ajustes } from './paginas/ajustes/Ajustes'
import { Buscar } from './paginas/Buscar'
import { Coleccion } from './paginas/Coleccion'
import { Mazo, Mazos } from './paginas/Mazos'
import { Comprar } from './paginas/Comprar'
import { Entregas } from './paginas/Entregas'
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
  // Un amigo (`cuentas.md`) usa Comprar, Buscar carta, Mazos y Colección; el resto es del
  // administrador y el servidor también lo rechaza.
  const admin = useEsAdmin()
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Comprar />} />
        <Route path="buscar" element={<Buscar />} />
        <Route path="mazos" element={<Mazos />} />
        <Route path="mazos/:id" element={<Mazo />} />
        <Route path="coleccion" element={<Coleccion />} />
        <Route path="entregas" element={<Entregas />} />
        {admin && (
          <>
            <Route path="actualizar" element={<Actualizar />} />
            <Route path="sondeos" element={<Sondeos />} />
            <Route path="evolucion" element={<Evolucion />} />
            <Route path="whatsapp" element={<WhatsApp />} />
            <Route path="ajustes/*" element={<Ajustes />} />
          </>
        )}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

/** Sin sesión, la entrada con Google; con ella (o sin login, en la app local), la app. */
export function Puerta() {
  const { estado } = useSesion()
  if (estado.fase === 'cargando') return <Cargando texto="Cargando…" />
  if (estado.fase === 'error') {
    return (
      <div className="mx-auto max-w-lg p-6">
        <Aviso tono="malo" titulo="No se pudo abrir la app">{estado.mensaje}</Aviso>
      </div>
    )
  }
  if (estado.fase === 'fuera') return <Entrar firebase={estado.firebase} />
  return <Rutas />
}

export default function App() {
  return (
    <QueryClientProvider client={clienteConsultas}>
      <ProveedorParametros>
        <ProveedorSesion>
          <BrowserRouter>
            <Puerta />
          </BrowserRouter>
        </ProveedorSesion>
      </ProveedorParametros>
    </QueryClientProvider>
  )
}
