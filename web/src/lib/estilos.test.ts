import css from '../index.css?raw'

// El minificador de CSS de Vite reescribe un atajo `animation:` sin nombre de keyframes como
// `animation:none` y bota la duración: la hoja de la carpeta dejó de girar así (2026-12-06).
// Una animación cuyo nombre va en otra regla se escribe con propiedades por separado.
describe('index.css', () => {
  it('ningún atajo animation: empieza sin el nombre de sus keyframes', () => {
    const sinNombre = css.split('\n').filter((linea: string) => /^\s*animation:\s*[\d.]+m?s\b/.test(linea))
    expect(sinNombre).toEqual([])
  })
})
