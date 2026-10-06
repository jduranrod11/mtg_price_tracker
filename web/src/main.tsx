import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

// Solo el nombre de la barra usa Cinzel, y solo en mayúsculas: basta el subconjunto latino en 700.
import '@fontsource/cinzel/latin-700.css'

import App from './App'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
