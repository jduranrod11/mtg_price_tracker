// La entrada a la app cuando tiene login (`cuentas.md`): con la cuenta de Google, por Firebase
// Authentication. Firebase se carga recién acá (import dinámico): la app local, sin login, no lo baja.
// El servidor verifica el token con Google y solo deja entrar a los correos registrados.

import { LogIn } from 'lucide-react'
import { useState } from 'react'

import { ErrorApi } from '../api/cliente'
import { type ConfigFirebase, useSesion } from '../lib/sesion'
import { Boton } from './ui/base'

async function tokenDeGoogle(config: ConfigFirebase): Promise<string> {
  const [{ initializeApp, getApps }, { getAuth, GoogleAuthProvider, signInWithPopup }] = await Promise.all([
    import('firebase/app'), import('firebase/auth'),
  ])
  const app = getApps()[0] ?? initializeApp(config)
  const proveedor = new GoogleAuthProvider()
  proveedor.setCustomParameters({ prompt: 'select_account' })   // que se pueda elegir otra cuenta
  const credencial = await signInWithPopup(getAuth(app), proveedor)
  return credencial.user.getIdToken()
}

export function Entrar({ firebase }: { firebase: ConfigFirebase }) {
  const { entrar } = useSesion()
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const alEntrar = async () => {
    setOcupado(true)
    setError(null)
    try {
      await entrar(await tokenDeGoogle(firebase))
    } catch (e) {
      // El 403 trae el correo que no tiene acceso; cerrar la ventana de Google no es un error.
      const codigo = (e as { code?: string })?.code
      if (codigo === 'auth/popup-closed-by-user' || codigo === 'auth/cancelled-popup-request') setError(null)
      else setError(e instanceof ErrorApi || e instanceof Error ? e.message : String(e))
    } finally {
      setOcupado(false)
    }
  }

  return (
    <main className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm space-y-6 text-center">
        <img src="/sello.svg" alt="" className="mx-auto size-16" />
        <div className="space-y-2">
          <h1 className="font-marca text-xl font-bold tracking-[0.08em] uppercase">
            MTG <span className="text-marca">Price</span> Tracker
          </h1>
          <p className="text-sm text-suave">Precios de cartas en tiendas chilenas, tus mazos y tu colección.</p>
        </div>
        <Boton variante="primario" className="w-full" cargando={ocupado} icono={<LogIn className="size-4" />}
               onClick={alEntrar}>
          Entrar con Google
        </Boton>
        {error && <p role="alert" className="text-sm text-malo">{error}</p>}
        <p className="text-xs text-tenue">Solo entran las cuentas que el administrador invitó.</p>
      </div>
    </main>
  )
}
