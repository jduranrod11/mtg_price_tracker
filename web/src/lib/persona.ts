// Quién está usando la app («quién soy», en la barra): la persona a la que van por defecto
// «La compré» y la colección. Se recuerda en el navegador, como la vista de la carpeta: no es
// configuración del sistema, y cada equipo (o cada cuenta, en la etapa en la nube) tiene la suya.

import { useSyncExternalStore } from 'react'

const CLAVE = 'persona.activa'
const oyentes = new Set<() => void>()

function leer(): string | null {
  try { return localStorage.getItem(CLAVE) } catch { return null }
}

let actual: string | null = leer()

export function elegirPersona(nombre: string): void {
  actual = nombre
  try { localStorage.setItem(CLAVE, nombre) } catch { /* sin almacenamiento: dura lo que la pestaña */ }
  oyentes.forEach((o) => o())
}

function suscribir(oyente: () => void): () => void {
  oyentes.add(oyente)
  return () => oyentes.delete(oyente)
}

/** La persona elegida, o la primera de `personas` si no hay una (o la elegida ya no existe). */
export function usePersonaActiva(personas: string[] | undefined): string | null {
  const elegida = useSyncExternalStore(suscribir, () => actual, () => actual)
  if (!personas?.length) return elegida
  return elegida && personas.includes(elegida) ? elegida : personas[0]
}
