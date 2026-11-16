// Cómo se reparte una pila de cartas en columnas (PilaDeCartas.tsx): a lo más `POR_COLUMNA`
// por columna, y parejas (44 artefactos son 15, 15 y 14, no 16, 16 y 12).

export const POR_COLUMNA = 16

export function repartirEnColumnas<T>(cartas: T[], porColumna: number = POR_COLUMNA): T[][] {
  if (!cartas.length) return []
  const columnas = Math.ceil(cartas.length / porColumna)
  const parejas = Math.ceil(cartas.length / columnas)
  return Array.from({ length: columnas }, (_, i) => cartas.slice(i * parejas, (i + 1) * parejas))
}

/** El índice al que lleva una tecla en una pila de `total` cartas (o null si no es de moverse). */
export function moverEn(actual: number, total: number, tecla: string): number | null {
  if (tecla === 'ArrowDown' || tecla === 'ArrowRight') return Math.min(actual + 1, total - 1)
  if (tecla === 'ArrowUp' || tecla === 'ArrowLeft') return Math.max(actual - 1, 0)
  if (tecla === 'Home') return 0
  if (tecla === 'End') return total - 1
  return null
}
