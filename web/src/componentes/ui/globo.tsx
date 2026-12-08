// Un globo que flota junto a lo que lo abrió (Fase 3, 2026-12-08): explica un concepto o
// muestra las cartas de una barra de la curva. Con mouse se abre al pasar y se queda mientras
// el puntero esté en el elemento o en el globo; con el dedo se abre y se cierra tocando. En el
// teléfono, lo que es largo sale como hoja desde abajo (`hoja`): un globo flotante de 20
// cartas no cabe junto a una barra de 390 px.
// Va en un portal con posición fija, como `CartaAsomada`: las tarjetas y tablas con scroll lo
// recortarían.

import clsx from 'clsx'
import { X } from 'lucide-react'
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

const MARGEN = 8
// La barra de la app (h-14, fija): el globo no se mete debajo de ella.
const TOPE_ARRIBA = 64
const SEPARACION = 6
// Bajo este ancho, un globo con `hoja` sale desde abajo (el `sm` de Tailwind).
const ANCHO_TELEFONO = 640
const ESPERA_CIERRE = 140

/** El puntero de este dispositivo es un dedo: sin hover, se abre y se cierra tocando. */
function esTactil(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(hover: none)').matches
}

export interface ControlGlobo {
  abierto: boolean
  ancla: HTMLElement | null
  /** Para el elemento que lo abre: hover, foco y toque. */
  disparador: {
    onMouseEnter: (e: React.MouseEvent<HTMLElement>) => void
    onMouseLeave: () => void
    onFocus: (e: React.FocusEvent<HTMLElement>) => void
    onBlur: (e: React.FocusEvent<HTMLElement>) => void
    onClick: (e: React.MouseEvent<HTMLElement>) => void
    'aria-expanded': boolean
    'aria-controls': string
  }
  /** Para el globo: mantenerlo abierto mientras el puntero esté encima. */
  sobreGlobo: { onMouseEnter: () => void; onMouseLeave: () => void }
  abrir: (ancla: HTMLElement) => void
  cerrar: () => void
  /** Cierra y devuelve el foco a lo que lo abrió, sin que ese foco lo vuelva a abrir. */
  cerrarYVolver: () => void
  id: string
}

/** El estado de un globo. Un mismo control sirve para varios disparadores (cada barra de la
 *  curva): el último que lo abrió es el ancla. */
export function useGlobo(): ControlGlobo {
  const id = useId()
  const [ancla, setAncla] = useState<HTMLElement | null>(null)
  const temporizador = useRef<number | null>(null)
  const ignorarFoco = useRef(false)
  const cancelarCierre = () => {
    if (temporizador.current !== null) window.clearTimeout(temporizador.current)
    temporizador.current = null
  }
  const abrir = useCallback((el: HTMLElement) => { cancelarCierre(); setAncla(el) }, [])
  const cerrar = useCallback(() => { cancelarCierre(); setAncla(null) }, [])
  const cerrarYVolver = useCallback(() => {
    cancelarCierre()
    setAncla((actual) => {
      if (actual && document.activeElement !== actual) { ignorarFoco.current = true; actual.focus() }
      return null
    })
  }, [])
  // Un respiro al salir: el puntero cruza el hueco entre el elemento y el globo.
  const cerrarLuego = () => {
    cancelarCierre()
    temporizador.current = window.setTimeout(() => setAncla(null), ESPERA_CIERRE)
  }
  useEffect(() => cancelarCierre, [])

  return {
    abierto: ancla !== null,
    ancla,
    id,
    abrir,
    cerrar,
    cerrarYVolver,
    disparador: {
      onMouseEnter: (e) => { if (!esTactil()) abrir(e.currentTarget) },
      onMouseLeave: () => { if (!esTactil()) cerrarLuego() },
      onFocus: (e) => {
        if (ignorarFoco.current) { ignorarFoco.current = false; return }
        if (!esTactil()) abrir(e.currentTarget)
      },
      onBlur: (e) => {
        // Con el dedo se cierra tocando afuera o la X: el navegador del teléfono mueve el foco
        // al tocar (medido en Chrome móvil, se cerraba solo al medio segundo).
        if (esTactil()) return
        // Si el foco pasa al globo (su botón de cerrar, una lista con scroll), sigue abierto.
        const destino = e.relatedTarget as Node | null
        if (destino && document.getElementById(id)?.contains(destino)) return
        cerrarLuego()
      },
      onClick: (e) => {
        // No abre también la fila que lo contiene (el carrito abre el detalle al tocar la fila).
        e.stopPropagation()
        const el = e.currentTarget
        // Con mouse el hover ya lo abrió: un clic no lo cierra. Con el dedo, alterna.
        if (!esTactil()) { abrir(el); return }
        setAncla((actual) => (actual === el ? null : el))
      },
      'aria-expanded': ancla !== null,
      'aria-controls': id,
    },
    sobreGlobo: { onMouseEnter: cancelarCierre, onMouseLeave: () => { if (!esTactil()) cerrarLuego() } },
  }
}

export function Globo({ control, titulo, hoja = false, ancho = 'w-72', children }: {
  control: ControlGlobo
  /** Título visible en la hoja del teléfono y nombre accesible del globo. */
  titulo: ReactNode
  /** En el teléfono, sale como hoja desde abajo (para contenido largo). */
  hoja?: boolean
  ancho?: string
  children: ReactNode
}) {
  const { abierto, ancla, cerrar, cerrarYVolver, id, sobreGlobo } = control
  const caja = useRef<HTMLDivElement>(null)
  const [lugar, setLugar] = useState<{ left: number; top: number } | null>(null)
  // Solo con el dedo: con mouse en una ventana angosta la hoja tapaba la barra, el `mouseleave`
  // la cerraba y volvía a abrirse (parpadeo).
  const comoHoja = hoja && typeof window !== 'undefined' && window.innerWidth < ANCHO_TELEFONO && esTactil()
  const cerrarHoja = useRef<HTMLButtonElement>(null)

  // Debajo del elemento si cabe; si no, encima; si no cabe en ninguno, donde haya más lugar,
  // corrido para que entre. Nunca fuera de la pantalla ni bajo la barra de la app.
  useLayoutEffect(() => {
    if (!abierto || !ancla || comoHoja || !caja.current) { setLugar(null); return }
    const a = ancla.getBoundingClientRect()
    const { width, height } = caja.current.getBoundingClientRect()
    const left = Math.min(Math.max(a.left + a.width / 2 - width / 2, MARGEN), window.innerWidth - width - MARGEN)
    const abajo = window.innerHeight - MARGEN - (a.bottom + SEPARACION)
    const arriba = a.top - SEPARACION - TOPE_ARRIBA
    const deseado = height <= abajo ? a.bottom + SEPARACION
      : height <= arriba ? a.top - SEPARACION - height
      : abajo >= arriba ? a.bottom + SEPARACION : a.top - SEPARACION - height
    const top = Math.min(Math.max(deseado, TOPE_ARRIBA), window.innerHeight - height - MARGEN)
    setLugar({ left, top: Math.max(top, TOPE_ARRIBA) })
  }, [abierto, ancla, comoHoja, children])

  // Escape y tocar afuera cierran; también el scroll de la página, que dejaría el globo lejos
  // de su barra (el scroll dentro del globo no).
  useEffect(() => {
    if (!abierto) return
    // En captura y sin propagar: el Escape que cierra el globo no cierra también el panel de la
    // carta ni el desplegable de Supuestos que lo contienen.
    const tecla = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      cerrarYVolver()
    }
    const afuera = (e: PointerEvent) => {
      const t = e.target as Node
      if (!caja.current?.contains(t) && !ancla?.contains(t)) cerrar()
    }
    const desplazar = (e: Event) => {
      if (!comoHoja && !caja.current?.contains(e.target as Node)) cerrar()
    }
    window.addEventListener('keydown', tecla, true)
    document.addEventListener('pointerdown', afuera)
    window.addEventListener('scroll', desplazar, true)
    return () => {
      window.removeEventListener('keydown', tecla, true)
      document.removeEventListener('pointerdown', afuera)
      window.removeEventListener('scroll', desplazar, true)
    }
  }, [abierto, ancla, cerrar, cerrarYVolver, comoHoja])

  // La hoja cubre la página: el foco entra a ella (su botón de cerrar) para que el teclado y
  // VoiceOver la alcancen sin recorrer todo lo de atrás.
  useEffect(() => { if (abierto && comoHoja) cerrarHoja.current?.focus() }, [abierto, comoHoja])

  if (!abierto) return null
  return createPortal(
    comoHoja ? (
      <div className="fixed inset-0 z-50 flex items-end bg-black/40" onPointerDown={(e) => { if (e.target === e.currentTarget) cerrar() }}>
        <div ref={caja} id={id} role="dialog" aria-modal="true" aria-label={typeof titulo === 'string' ? titulo : undefined}
             data-globo className="animate-aparecer max-h-[75vh] w-full overflow-y-auto rounded-t-2xl border-t border-borde bg-superficie px-4 pt-3 pb-[calc(1rem+env(safe-area-inset-bottom))] shadow-2xl">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="text-sm font-medium">{titulo}</div>
            <button ref={cerrarHoja} type="button" onClick={cerrarYVolver} aria-label="Cerrar"
                    className="rounded-md p-1.5 text-suave hover:bg-superficie-2 hover:text-texto">
              <X className="size-4" />
            </button>
          </div>
          {children}
        </div>
      </div>
    ) : (
      <div ref={caja} id={id} role="dialog" aria-label={typeof titulo === 'string' ? titulo : undefined}
           data-globo {...sobreGlobo}
           className={clsx('animate-aparecer fixed z-50 max-w-[calc(100vw-16px)] rounded-xl border border-borde bg-superficie p-3 text-sm shadow-xl',
                           ancho, !lugar && 'invisible')}
           style={lugar ?? { left: 0, top: 0 }}>
        {children}
      </div>
    ),
    document.body,
  )
}
