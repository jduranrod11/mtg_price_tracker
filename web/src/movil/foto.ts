// La foto que publica `src/movil.py`: el carrito de la última corrida, con una
// vista precalculada por mazo. El móvil no tiene la API detrás, así que todo lo
// que muestra viene de este archivo.

import type { Carrito, Estado, OfertasCarta, Optimizacion, Whatsapp } from '../api/tipos'

// Tiene que coincidir con `VERSION_FOTO` de `src/movil.py`.
export const VERSION_FOTO = 1

export interface VistaFoto {
  id: string
  etiqueta: string
  carrito: Carrito
  optimizador: Optimizacion
}

export interface Foto {
  version: number
  generada: string
  tasa: number
  canasta: number
  tolerancia: number
  frescura: Estado['frescura']
  promociones: Estado['promociones']
  vistas: VistaFoto[]
  ofertas: Record<string, OfertasCarta>
  imagenes: Record<string, string>
  /** Sin autor, contacto ni texto del mensaje. Ausente en fotos anteriores a WhatsApp. */
  whatsapp?: Whatsapp | null
}

export interface FotoDescargada {
  foto: Foto
  /** True si no hubo red (o la sesión venció) y es la copia que guardó el service worker. */
  guardada: boolean
}

export class ErrorFoto extends Error {}

export async function descargarFoto(ruta = './datos.json'): Promise<FotoDescargada> {
  let respuesta: Response
  try {
    respuesta = await fetch(ruta, { cache: 'no-cache' })
  } catch {
    // Sin red y sin copia guardada.
    throw new ErrorFoto('No se pudo bajar la foto. Revisa la conexión y vuelve a intentarlo.')
  }
  if (respuesta.status === 401) {
    // El navegador olvidó la contraseña (`movil/worker.js`): al recargar la vuelve a pedir.
    throw new ErrorFoto('Hace falta la contraseña de nuevo: recarga la página.')
  }
  if (!respuesta.ok) throw new ErrorFoto(`No se pudo bajar la foto (error ${respuesta.status}).`)
  if (!(respuesta.headers.get('Content-Type') ?? '').includes('json')) {
    throw new ErrorFoto('La respuesta no es la foto: recarga la página.')
  }
  const foto = (await respuesta.json()) as Foto
  if (foto.version !== VERSION_FOTO) {
    throw new ErrorFoto('La foto es de otra versión de la app: recarga la página.')
  }
  return { foto, guardada: respuesta.headers.get('X-Foto-Guardada') === '1' }
}

/** URL de la imagen desde las que trae la foto. Solo viene la `normal`; la `small` es la misma con otro segmento. */
export function resolverImagenes(imagenes: Record<string, string>) {
  return (carta: string, edicion: string | null | undefined, version: 'small' | 'normal'): string => {
    const normal =
      imagenes[`${carta}|${edicion ?? ''}`] ??
      `https://api.scryfall.com/cards/named?exact=${encodeURIComponent(carta)}&format=image&version=normal`
    return version === 'normal' ? normal : normal.replace('/normal/', '/small/').replace('version=normal', 'version=small')
  }
}

/** Horas desde una marca ISO hasta `ahora`. */
export function horasDesde(iso: string, ahora: Date = new Date()): number {
  return (ahora.getTime() - new Date(iso).getTime()) / 3_600_000
}

/**
 * El mazo por el nombre de su comandante hasta la coma ("Zhulodok, Void Gorger" → "Zhulodok"):
 * con el nombre completo cabían dos chips a la vista.
 */
export function nombreCorto(mazo: string): string {
  return mazo.split(',')[0].trim()
}
