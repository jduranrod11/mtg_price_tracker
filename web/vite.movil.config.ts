import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// La foto para el móvil (`src/movil/`): un segundo punto de entrada, compilado
// aparte a `dist-movil/`, que `src/movil.py` sube a Cloudflare Pages junto con
// `datos.json`. Rutas relativas (`base: './'`) porque no la sirve la app de Python.
export default defineConfig({
  root: 'movil',
  base: './',
  publicDir: 'publico',
  plugins: [react(), tailwindcss()],
  build: {
    outDir: '../dist-movil',
    emptyOutDir: true,
  },
})
