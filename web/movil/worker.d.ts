// Tipos de `worker.js` para las pruebas: el Worker se sube tal cual, en JS.

export interface EntornoWorker {
  /** Secret del Worker: la contraseña del sitio. */
  CLAVE?: string
  /** Los archivos estáticos (`assets.binding` en la configuración que arma `src/movil.py`). */
  ASSETS: { fetch(peticion: Request): Promise<Response> }
}

export function claveDe(peticion: Request): string | null

declare const worker: { fetch(peticion: Request, env: EntornoWorker): Promise<Response> }
export default worker
