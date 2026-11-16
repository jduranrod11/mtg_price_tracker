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

import App from './App'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
