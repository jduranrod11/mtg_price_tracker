// La entrada a la app cuando tiene login (`cuentas.md`): con la cuenta de Google, por Firebase
// Authentication. Firebase se carga recién acá (import dinámico): la app local, sin login, no lo baja.
// El servidor verifica el token con Google y solo deja entrar a los correos registrados.
//
// Primero la ventana emergente de Google; si el navegador la bloquea (Safari en el iPhone, los
// navegadores dentro de Telegram o WhatsApp), la redirección: la página va a Google y vuelve, y al
// volver `getRedirectResult` termina de entrar. Las dos funcionan porque el `authDomain` es el
// dominio de la app (el servidor reenvía `/__/auth/` a Firebase).

import { LogIn } from 'lucide-react'
import { useEffect, useState } from 'react'

import { ErrorApi } from '../api/cliente'
import { type ConfigFirebase, useSesion } from '../lib/sesion'
import { Boton } from './ui/base'

async function firebase(config: ConfigFirebase) {
  const [{ initializeApp, getApps }, auth] = await Promise.all([import('firebase/app'), import('firebase/auth')])
  const app = getApps()[0] ?? initializeApp(config)
  const proveedor = new auth.GoogleAuthProvider()
  proveedor.setCustomParameters({ prompt: 'select_account' })   // que se pueda elegir otra cuenta
  return { auth, instancia: auth.getAuth(app), proveedor }
}

// Los códigos con que la ventana emergente no puede abrirse o no vuelve: se pasa a la redirección.
const SIN_VENTANA = new Set(['auth/popup-blocked', 'auth/operation-not-supported-in-this-environment',
                             'auth/web-storage-unsupported'])
const CANCELADA = new Set(['auth/popup-closed-by-user', 'auth/cancelled-popup-request'])

function mensajeDe(e: unknown): string {
  return e instanceof ErrorApi || e instanceof Error ? e.message : String(e)
}

export function Entrar({ firebase: config }: { firebase: ConfigFirebase }) {
  const { entrar } = useSesion()
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Un 403 no es una falla: quedó pidiendo acceso (o el administrador no se lo dio). Va sin rojo.
  const [esAviso, setEsAviso] = useState(false)

  // Al volver de Google por redirección: el resultado espera en la página.
  useEffect(() => {
    let vivo = true
    ;(async () => {
      try {
        const { auth, instancia } = await firebase(config)
        const resultado = await auth.getRedirectResult(instancia)
        if (resultado && vivo) {
          setOcupado(true)
          await entrar(await resultado.user.getIdToken())
        }
      } catch (e) {
        // Un navegador que no admite el almacenamiento de Firebase no tiene nada pendiente: sin aviso.
        const codigo = (e as { code?: string })?.code ?? ''
        if (vivo && !SIN_VENTANA.has(codigo)) {
          setEsAviso(e instanceof ErrorApi && e.estado === 403)
          setError(mensajeDe(e))
        }
      } finally {
        if (vivo) setOcupado(false)
      }
    })()
    return () => { vivo = false }
  }, [config, entrar])

  const alEntrar = async () => {
    setOcupado(true)
    setError(null)
    try {
      const { auth, instancia, proveedor } = await firebase(config)
      try {
        const credencial = await auth.signInWithPopup(instancia, proveedor)
        await entrar(await credencial.user.getIdToken())
      } catch (e) {
        const codigo = (e as { code?: string })?.code ?? ''
        if (SIN_VENTANA.has(codigo)) {
          await auth.signInWithRedirect(instancia, proveedor)   // la página se va a Google
          return
        }
        throw e
      }
    } catch (e) {
      const codigo = (e as { code?: string })?.code ?? ''
      // El 403 trae el correo que no tiene acceso; cerrar la ventana de Google no es un error.
      setEsAviso(e instanceof ErrorApi && e.estado === 403)
      setError(CANCELADA.has(codigo) ? null : mensajeDe(e))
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
        {/* Pedir acceso no es un error: se dice con el tono de un aviso, no en rojo. */}
        {error && <p role="alert" className={esAviso ? 'text-sm text-texto' : 'text-sm text-malo'}>{error}</p>}
        <p className="text-xs text-tenue">
          ¿Primera vez? Entra con tu cuenta de Google: quedas pidiendo acceso y el administrador te aprueba.
        </p>
      </div>
    </main>
  )
}
