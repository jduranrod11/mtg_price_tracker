// Las solicitudes de acceso en el menú del administrador (2026-12-07, `cuentas.md`): quien entró con
// Google sin cuenta espera aquí. Se aprueba eligiendo con qué nombre queda (si es el de un dueño de
// mazo sin cuenta, como Adriano antes, ve lo que ya tenía) o se rechaza.

import { Check, KeyRound, X } from 'lucide-react'
import { useState } from 'react'

import { type SolicitudAcceso, usePersonas, useResolverSolicitud } from '../api/consultas'
import { Boton } from './ui/base'

function Solicitud({ s }: { s: SolicitudAcceso }) {
  // El primer nombre de la cuenta de Google como sugerencia: el nombre de la app es corto.
  const [nombre, setNombre] = useState(s.nombre_google?.split(' ')[0] ?? '')
  const resolver = useResolverSolicitud()
  // El nombre sugerido lo trae Google (lo controla quien pide): si coincide con alguien que ya
  // existe, aprobar le entrega lo suyo. Se dice antes del clic, no después.
  const { data: personas } = usePersonas()
  const existente = personas?.personas.find((p) => p.nombre.toLowerCase() === nombre.trim().toLowerCase())
  return (
    <li className="space-y-1.5 rounded-md bg-superficie-2/60 p-2">
      <p className="truncate text-sm" title={s.correo}>
        {s.nombre_google ?? s.correo}
        {s.nombre_google && <span className="block truncate text-xs text-tenue">{s.correo}</span>}
        {s.estado === 'rechazada' && <span className="block text-xs text-tenue">La rechazaste</span>}
      </p>
      <div className="flex gap-1.5">
        <input
          value={nombre} onChange={(e) => setNombre(e.target.value)} maxLength={40} placeholder="Su nombre en la app"
          aria-label={`Nombre en la app para ${s.correo}`}
          className="h-8 min-w-0 flex-1 rounded-md border border-borde bg-fondo px-2 text-sm"
        />
        <Boton tamano="sm" variante="primario" icono={<Check className="size-4" />} cargando={resolver.isPending}
               disabled={!nombre.trim() || !!existente?.correo} title={`Darle acceso como ${nombre.trim() || '…'}`}
               onClick={() => resolver.mutate({ id: s.id, nombre: nombre.trim() })}>
          Aprobar
        </Boton>
        {s.estado === 'pendiente' && (
          <Boton tamano="sm" variante="secundario" icono={<X className="size-4" />} title="No darle acceso"
                 aria-label={`Rechazar a ${s.correo}`} onClick={() => resolver.mutate({ id: s.id, nombre: null })} />
        )}
      </div>
      {existente && (
        <p className="text-xs text-medio">
          {existente.correo
            ? `${existente.nombre} ya tiene su cuenta: elige otro nombre.`
            : `${existente.nombre} ya existe: esta cuenta verá y editará sus mazos y su colección.`}
        </p>
      )}
      {resolver.error && <p role="alert" className="text-xs text-malo">{resolver.error.message}</p>}
    </li>
  )
}

export function Solicitudes({ solicitudes }: { solicitudes: SolicitudAcceso[] }) {
  if (solicitudes.length === 0) return null
  return (
    <div className="mb-2 border-b border-borde px-1 pb-2">
      <p className="flex items-center gap-1.5 px-1 pb-1 text-xs text-tenue">
        <KeyRound className="size-3.5" /> Piden entrar
      </p>
      <ul className="space-y-1.5">
        {solicitudes.map((s) => <Solicitud key={s.id} s={s} />)}
      </ul>
    </div>
  )
}
