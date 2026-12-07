// Quién usa la app (`cuentas.md`). Sin login configurado en el servidor (`/api/auth/config`
// dice `activo: false`) es el administrador local, como siempre. Con login, la sesión sale de
// `/api/sesion`; un 401 en cualquier pedido la da por vencida y vuelve a la pantalla de entrada.

import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from 'react'

import { api, ErrorApi, EVENTO_SESION_VENCIDA } from '../api/cliente'

export interface ConfigFirebase {
  apiKey: string
  authDomain: string
  projectId: string
}

export interface Usuario {
  persona: string | null
  correo: string | null
  admin: boolean
  /** El administrador viendo la app como `persona` («Ver como»): sin sus permisos, hasta que vuelva. */
  viendo_como?: boolean
}

type Estado =
  | { fase: 'cargando' }
  | { fase: 'fuera'; firebase: ConfigFirebase }
  | { fase: 'dentro'; usuario: Usuario; firebase: ConfigFirebase | null }
  | { fase: 'error'; mensaje: string }

interface ValorSesion {
  estado: Estado
  /** Con login configurado (para mostrar «Salir»). */
  conLogin: boolean
  usuario: Usuario | null
  entrar: (token: string) => Promise<void>
  salir: () => Promise<void>
  /** Ver la app como la ve `persona` (solo el administrador); `null` vuelve a la vista propia. */
  verComo: (persona: string | null) => Promise<void>
  recargar: () => void
}

const Contexto = createContext<ValorSesion | null>(null)

// La sesión y «ver como» son cookies: valen para todas las pestañas a la vez. Una pestaña que no se
// enteró del cambio seguiría mostrando la vista anterior y escribiendo a nombre de otra persona (lo
// encontró `revisor-reglas`), así que el cambio se avisa a las demás y cada una se revisa al volver.
const CANAL = 'mtg-sesion'

function avisarCambio(): void {
  try {
    const canal = new BroadcastChannel(CANAL)
    canal.postMessage('cambio')
    canal.close()
  } catch {
    // Sin BroadcastChannel queda la revisión al volver a la pestaña.
  }
}

function mismaIdentidad(a: Usuario, b: Usuario): boolean {
  return a.persona === b.persona && a.admin === b.admin && Boolean(a.viendo_como) === Boolean(b.viendo_como)
}


export function ProveedorSesion({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<Estado>({ fase: 'cargando' })
  const [vuelta, setVuelta] = useState(0)

  useEffect(() => {
    let vivo = true
    ;(async () => {
      try {
        const config = await api.get<{ activo: boolean; firebase?: ConfigFirebase }>('/api/auth/config')
        if (!config.activo || !config.firebase) {
          const usuario = await api.get<Usuario>('/api/sesion')
          if (vivo) setEstado({ fase: 'dentro', usuario, firebase: null })
          return
        }
        try {
          const usuario = await api.get<Usuario>('/api/sesion')
          if (vivo) setEstado({ fase: 'dentro', usuario, firebase: config.firebase })
        } catch (e) {
          if (!vivo) return
          if (e instanceof ErrorApi && e.estado === 401) setEstado({ fase: 'fuera', firebase: config.firebase })
          else throw e
        }
      } catch (e) {
        if (vivo) setEstado({ fase: 'error', mensaje: e instanceof Error ? e.message : String(e) })
      }
    })()
    return () => { vivo = false }
  }, [vuelta])

  useEffect(() => {
    const vencida = () => setVuelta((v) => v + 1)
    window.addEventListener(EVENTO_SESION_VENCIDA, vencida)
    return () => window.removeEventListener(EVENTO_SESION_VENCIDA, vencida)
  }, [])

  const actual = useRef<Usuario | null>(null)
  actual.current = estado.fase === 'dentro' ? estado.usuario : null
  useEffect(() => {
    let canal: BroadcastChannel | null = null
    try {
      canal = new BroadcastChannel(CANAL)
      canal.onmessage = () => window.location.reload()
    } catch {
      canal = null
    }
    const revisar = async () => {
      if (document.visibilityState !== 'visible' || !actual.current) return
      try {
        const ahora = await api.get<Usuario>('/api/sesion')
        if (actual.current && !mismaIdentidad(actual.current, ahora)) window.location.reload()
      } catch (e) {
        if (e instanceof ErrorApi && e.estado === 401) window.location.reload()
      }
    }
    document.addEventListener('visibilitychange', revisar)
    window.addEventListener('focus', revisar)
    return () => {
      canal?.close()
      document.removeEventListener('visibilitychange', revisar)
      window.removeEventListener('focus', revisar)
    }
  }, [])

  const recargar = useCallback(() => setVuelta((v) => v + 1), [])
  // Entrar y salir recargan la página entera: así no queda nada de otra sesión en el caché de las
  // consultas (lo encontró `revisor-reglas`).
  const entrar = useCallback(async (token: string) => {
    await api.post<Usuario>('/api/sesion', { token })
    avisarCambio()
    window.location.assign('/')
  }, [])
  const salir = useCallback(async () => {
    await api.delete('/api/sesion')
    avisarCambio()
    try {
      // También la sesión de Google en Firebase, si se cargó: el próximo «Entrar» vuelve a preguntar.
      const [{ getApps }, { getAuth, signOut }] = await Promise.all([import('firebase/app'), import('firebase/auth')])
      if (getApps().length) await signOut(getAuth(getApps()[0]))
    } catch {
      // Sin Firebase cargado no hay nada que cerrar.
    }
    window.location.assign('/')
  }, [])

  // Como entrar y salir, recarga: cada vista parte con el caché de consultas vacío.
  const verComo = useCallback(async (persona: string | null) => {
    if (persona) await api.post<Usuario>('/api/sesion/ver-como', { persona })
    else await api.delete('/api/sesion/ver-como')
    avisarCambio()
    window.location.assign('/')
  }, [])

  const usuario = estado.fase === 'dentro' ? estado.usuario : null
  const conLogin = estado.fase === 'fuera' || (estado.fase === 'dentro' && estado.firebase !== null)
  return (
    <Contexto.Provider value={{ estado, conLogin, usuario, entrar, salir, verComo, recargar }}>
      {children}
    </Contexto.Provider>
  )
}

export function useSesion(): ValorSesion {
  const valor = useContext(Contexto)
  if (!valor) throw new Error('useSesion fuera de ProveedorSesion')
  return valor
}

/** El administrador (o la app local sin login). Sin proveedor (pruebas de un componente suelto), sí. */
export function useEsAdmin(): boolean {
  const valor = useContext(Contexto)
  return valor?.usuario?.admin ?? true
}

/** La sesión, o null fuera del proveedor (un componente suelto en las pruebas). */
export function useSesionSiHay(): ValorSesion | null {
  return useContext(Contexto)
}
