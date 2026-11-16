import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

// Solo el nombre de la barra usa Cinzel, y solo en mayúsculas: basta el subconjunto latino en 700.
import '@fontsource/cinzel/latin-700.css'
// Títulos en Spectral (600) y el resto en IBM Plex Sans; solo el subconjunto latino, que trae
// los acentos del castellano y de los nombres de cartas (Lim-Dûl, Jötun).
import '@fontsource/spectral/latin-600.css'
import '@fontsource/ibm-plex-sans/latin-400.css'
import '@fontsource/ibm-plex-sans/latin-500.css'
import '@fontsource/ibm-plex-sans/latin-600.css'

import '../index.css'
import { AppMovil } from './AppMovil'

const clienteConsultas = new QueryClient()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={clienteConsultas}>
      <AppMovil />
    </QueryClientProvider>
  </StrictMode>,
)

// Red primero y, sin red, la última foto guardada (`movil/publico/sw.js`).
if ('serviceWorker' in navigator && import.meta.env.PROD) {
  navigator.serviceWorker.register('./sw.js').catch(() => {
    // Sin service worker la app funciona igual, solo que no abre sin conexión.
  })
}
