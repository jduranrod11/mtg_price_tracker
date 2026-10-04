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

export function urlImagen(carta: string, edicion?: string | null, version: 'small' | 'normal' = 'normal'): string {
  return `/api/imagen${construirConsulta({ carta, edicion, version })}`
}
