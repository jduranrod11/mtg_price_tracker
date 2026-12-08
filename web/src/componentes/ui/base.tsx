// Piezas de interfaz mínimas y sin dependencias: botón, tarjeta, insignia,
// barra de progreso, panel lateral. Todo con los tokens de `index.css`.

import clsx from 'clsx'
import { Loader2, X } from 'lucide-react'
import { useEffect, type ButtonHTMLAttributes, type ReactNode } from 'react'

type Variante = 'primario' | 'secundario' | 'fantasma' | 'peligro'

const VARIANTES: Record<Variante, string> = {
  primario: 'bg-acento text-acento-texto hover:brightness-110 shadow-sm',
  secundario: 'bg-superficie text-texto border border-borde hover:bg-superficie-2',
  fantasma: 'text-suave hover:text-texto hover:bg-superficie-2',
  peligro: 'bg-superficie text-malo border border-borde hover:bg-malo-suave',
}

interface PropsBoton extends ButtonHTMLAttributes<HTMLButtonElement> {
  variante?: Variante
  cargando?: boolean
  icono?: ReactNode
  tamano?: 'sm' | 'md'
}

export function Boton({
  variante = 'secundario', cargando, icono, tamano = 'md', className, children, disabled, ...resto
}: PropsBoton) {
  return (
    <button
      type="button"
      className={clsx(
        'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition',
        'disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-acento',
        tamano === 'sm' ? 'h-8 px-3 text-sm' : 'h-10 px-4 text-sm',
        VARIANTES[variante],
        className,
      )}
      disabled={disabled || cargando}
      {...resto}
    >
      {cargando ? <Loader2 className="size-4 animate-spin" /> : icono}
      {children}
    </button>
  )
}

/** Un enlace externo con aspecto de botón (un botón dentro de un enlace no es HTML válido). */
export function EnlaceBoton({ href, variante = 'secundario', icono, className, children }: {
  href: string; variante?: Variante; icono?: ReactNode; className?: string; children: ReactNode
}) {
  return (
    <a
      href={href} target="_blank" rel="noreferrer"
      className={clsx(
        'inline-flex h-10 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium transition',
        VARIANTES[variante], className,
      )}
    >
      {icono}
      {children}
    </a>
  )
}

export function Tarjeta({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <section className={clsx('rounded-xl border border-borde bg-superficie', className)}>{children}</section>
  )
}

type Tono = 'bueno' | 'medio' | 'malo' | 'neutro' | 'acento' | 'info'

const TONOS: Record<Tono, string> = {
  bueno: 'bg-bueno-suave text-bueno',
  medio: 'bg-medio-suave text-medio',
  malo: 'bg-malo-suave text-malo',
  neutro: 'bg-superficie-2 text-suave border border-borde',
  acento: 'bg-acento-suave text-acento',
  info: 'bg-info-suave text-info',
}

export function Insignia({ tono = 'neutro', className, children, title }: {
  tono?: Tono; className?: string; children: ReactNode; title?: string
}) {
  return (
    <span
      title={title}
      className={clsx('inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium', TONOS[tono], className)}
    >
      {children}
    </span>
  )
}

export function Progreso({ fraccion, tono = 'acento', className }: {
  fraccion: number; tono?: 'acento' | 'bueno' | 'medio'; className?: string
}) {
  const color = { acento: 'bg-acento', bueno: 'bg-bueno', medio: 'bg-medio' }[tono]
  return (
    <div className={clsx('h-1.5 w-full overflow-hidden rounded-full bg-superficie-2', className)}>
      <div
        className={clsx('h-full rounded-full transition-[width] duration-500', color)}
        style={{ width: `${Math.max(0, Math.min(1, fraccion)) * 100}%` }}
      />
    </div>
  )
}

export function Cargando({ texto = 'Cargando…' }: { texto?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-sm text-suave">
      <Loader2 className="size-4 animate-spin" /> {texto}
    </div>
  )
}

export function Aviso({ tono = 'info', icono, titulo, children, accion }: {
  tono?: 'info' | 'medio' | 'malo' | 'bueno'; icono?: ReactNode; titulo?: ReactNode; children?: ReactNode; accion?: ReactNode
}) {
  const estilos = {
    info: 'border-info/25 bg-info-suave',
    medio: 'border-medio/30 bg-medio-suave',
    malo: 'border-malo/30 bg-malo-suave',
    bueno: 'border-bueno/30 bg-bueno-suave',
  }[tono]
  const colorIcono = { info: 'text-info', medio: 'text-medio', malo: 'text-malo', bueno: 'text-bueno' }[tono]
  return (
    // En el teléfono la acción baja bajo el texto: al lado aplastaba el texto a una palabra por
    // línea y sus botones se salían de la pantalla, que quedaba más ancha que el teléfono
    // (al alejar el zoom todo se veía corrido; 2026-12-08).
    <div className={clsx('flex flex-wrap items-start gap-x-3 gap-y-2 rounded-xl border px-4 py-3 text-sm sm:flex-nowrap', estilos)}>
      {icono && <span className={clsx('mt-0.5 shrink-0', colorIcono)}>{icono}</span>}
      <div className="min-w-0 flex-1">
        {titulo && <p className="font-medium">{titulo}</p>}
        {children && <div className="text-suave">{children}</div>}
      </div>
      {accion && <div className="max-w-full max-sm:w-full max-sm:pl-8 sm:shrink-0">{accion}</div>}
    </div>
  )
}

/** Panel lateral que entra desde la derecha. Se cierra con Esc o tocando afuera. */
export function PanelLateral({ abierto, alCerrar, titulo, children, ancho = 'max-w-2xl' }: {
  abierto: boolean; alCerrar: () => void; titulo: ReactNode; children: ReactNode; ancho?: string
}) {
  useEffect(() => {
    if (!abierto) return
    const alTeclear = (e: KeyboardEvent) => e.key === 'Escape' && alCerrar()
    window.addEventListener('keydown', alTeclear)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', alTeclear)
      document.body.style.overflow = overflow
    }
  }, [abierto, alCerrar])

  if (!abierto) return null
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-[1px]" onClick={alCerrar} />
      <aside className={clsx('relative flex h-full w-full flex-col bg-superficie shadow-2xl', ancho)}>
        <header className="flex items-start justify-between gap-4 border-b border-borde px-5 py-4">
          <div className="min-w-0">{titulo}</div>
          <button
            type="button" onClick={alCerrar} aria-label="Cerrar"
            className="rounded-lg p-1.5 text-suave hover:bg-superficie-2 hover:text-texto"
          >
            <X className="size-5" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
      </aside>
    </div>
  )
}

/** Selector de opciones excluyentes, como pestañas chicas. */
export function Segmentado<T extends string>({ opciones, valor, alCambiar, etiqueta }: {
  opciones: { valor: T; etiqueta: string }[]; valor: T; alCambiar: (v: T) => void; etiqueta: string
}) {
  return (
    // `max-w-full` y scroll: con muchas opciones (la curva tiene cinco) no ensancha la página del teléfono.
    <div role="radiogroup" aria-label={etiqueta} className="inline-flex max-w-full overflow-x-auto rounded-lg border border-borde bg-superficie p-0.5">
      {opciones.map((opcion) => (
        <button
          key={opcion.valor}
          type="button"
          role="radio"
          aria-checked={opcion.valor === valor}
          onClick={() => alCambiar(opcion.valor)}
          className={clsx(
            'shrink-0 rounded-md px-3 py-1.5 text-sm whitespace-nowrap transition',
            opcion.valor === valor ? 'bg-acento-suave font-medium text-acento' : 'text-suave hover:text-texto',
          )}
        >
          {opcion.etiqueta}
        </button>
      ))}
    </div>
  )
}

/** Interruptor encendido/apagado. */
export function Interruptor({ activo, alCambiar, etiqueta, deshabilitado }: {
  activo: boolean; alCambiar: (v: boolean) => void; etiqueta: string; deshabilitado?: boolean
}) {
  return (
    <button
      type="button" role="switch" aria-checked={activo} aria-label={etiqueta} title={etiqueta}
      disabled={deshabilitado}
      onClick={() => alCambiar(!activo)}
      className={clsx(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition disabled:opacity-50',
        activo ? 'bg-acento' : 'bg-borde',
      )}
    >
      <span className={clsx('inline-block size-4 rounded-full bg-white shadow transition', activo ? 'translate-x-4.5' : 'translate-x-0.5')} />
    </button>
  )
}
