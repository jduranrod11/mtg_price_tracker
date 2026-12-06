// Acceso a la API. Un error HTTP se convierte en `ErrorApi` con el `detail`
// que manda FastAPI, que ya viene escrito para mostrárselo al usuario.

export class ErrorApi extends Error {
  readonly estado: number

  constructor(estado: number, mensaje: string) {
    super(mensaje)
    this.estado = estado
  }
}

type Valor = string | number | boolean | null | undefined | string[]

export function construirConsulta(parametros: Record<string, Valor>): string {
  const consulta = new URLSearchParams()
  for (const [clave, valor] of Object.entries(parametros)) {
    if (valor === null || valor === undefined || valor === '') continue
    if (Array.isArray(valor)) valor.forEach((v) => consulta.append(clave, v))
    else consulta.append(clave, String(valor))
  }
  const texto = consulta.toString()
  return texto ? `?${texto}` : ''
}

/** Un 401 de la API (la sesión venció, o la persona ya no tiene acceso): la app vuelve a la entrada
 * (`lib/sesion.tsx`). El login mismo no avisa: su 401 es la respuesta esperada. */
export const EVENTO_SESION_VENCIDA = 'mtg:sesion-vencida'

async function pedir<T>(ruta: string, opciones?: RequestInit): Promise<T> {
  const respuesta = await fetch(ruta, {
    ...opciones,
    headers: { 'Content-Type': 'application/json', ...(opciones?.headers ?? {}) },
  })
  if (!respuesta.ok) {
    let mensaje = `Error ${respuesta.status}`
    try {
      const cuerpo = await respuesta.json()
      if (typeof cuerpo?.detail === 'string') mensaje = cuerpo.detail
    } catch {
      // Sin cuerpo JSON: queda el código.
    }
    if (respuesta.status === 401 && !ruta.startsWith('/api/sesion') && typeof window !== 'undefined') {
      window.dispatchEvent(new Event(EVENTO_SESION_VENCIDA))
    }
    throw new ErrorApi(respuesta.status, mensaje)
  }
  return respuesta.json() as Promise<T>
}

export const api = {
  get: <T>(ruta: string) => pedir<T>(ruta),
  post: <T>(ruta: string, cuerpo?: unknown) =>
    pedir<T>(ruta, { method: 'POST', body: JSON.stringify(cuerpo ?? {}) }),
  delete: <T>(ruta: string) => pedir<T>(ruta, { method: 'DELETE' }),
  enviar: <T>(metodo: string, ruta: string, cuerpo?: unknown) =>
    pedir<T>(ruta, { method: metodo, body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo) }),
}

type ResolverImagen = (carta: string, edicion: string | null | undefined, version: 'small' | 'normal') => string

let resolverImagen: ResolverImagen | null = null

/** La app del móvil no tiene `/api/imagen` detrás: trae las URLs ya resueltas en la foto. */
export function usarResolverImagen(resolver: ResolverImagen | null) {
  resolverImagen = resolver
}

/** La impresión exacta de una carta (la de un mazo): su id de Scryfall, o número e idioma. */
export interface ImpresionImagen {
  id?: string | null
  numero?: string | null
  idioma?: string | null
}

export function urlImagen(carta: string, edicion?: string | null, version: 'small' | 'normal' | 'art_crop' = 'normal',
                          impresion?: ImpresionImagen | null): string {
  // El resolvedor del móvil solo conoce carta chica y normal de su foto. El recorte del arte va a
  // /api/imagen, que el móvil no tiene: funciona solo en la app de escritorio (el móvil no muestra mazos).
  if (resolverImagen && version !== 'art_crop') return resolverImagen(carta, edicion, version)
  return `/api/imagen${construirConsulta({ carta, edicion, version, id: impresion?.id, numero: impresion?.numero, idioma: impresion?.idioma })}`
}
