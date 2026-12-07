// El campo de Buscar carta con sugerencias del catálogo local (Fase 2, 2026-12-07). Un amigo:
// «si no te sabes el nombre exacto de la carta, no creo que la encuentre». Las sugerencias son
// nombres de Oracle (`/api/coleccion/buscar`, sin red); lo escrito igual se puede buscar tal cual,
// porque Scryfall acepta errores de tipeo y el nombre alternativo de una impresión.

import clsx from 'clsx'
import { Search } from 'lucide-react'
import { useEffect, useId, useState, type KeyboardEvent } from 'react'

import { useBuscarCartas } from '../api/consultas'

const ESPERA_MS = 200
const MAXIMO = 8

export function BuscadorDeCarta({ valor, alCambiar, alElegir, placeholder }: {
  valor: string
  alCambiar: (texto: string) => void
  // Elegir una sugerencia la busca de inmediato: en el teléfono ahorra un toque.
  alElegir: (nombre: string) => void
  placeholder?: string
}) {
  const id = useId()
  const [texto, setTexto] = useState(valor)
  const [abierto, setAbierto] = useState(false)
  const [activa, setActiva] = useState(-1)

  // Se pregunta al servidor cuando se deja de escribir, no en cada tecla.
  useEffect(() => {
    const t = setTimeout(() => setTexto(valor), ESPERA_MS)
    return () => clearTimeout(t)
  }, [valor])
  const { data } = useBuscarCartas(texto)
  const sugerencias = (data?.cartas ?? [])
    .filter((n) => n.toLowerCase() !== valor.trim().toLowerCase())
    .slice(0, MAXIMO)
  const visible = abierto && valor.trim().length >= 2 && sugerencias.length > 0

  useEffect(() => setActiva(-1), [texto])

  const elegir = (nombre: string) => {
    alCambiar(nombre)
    setAbierto(false)
    alElegir(nombre)
  }

  const alTeclear = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!visible) {
      if (e.key === 'ArrowDown' && sugerencias.length) setAbierto(true)
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActiva((a) => (a + 1) % sugerencias.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiva((a) => (a <= 0 ? sugerencias.length - 1 : a - 1))
    } else if (e.key === 'Enter' && activa >= 0) {
      e.preventDefault()
      elegir(sugerencias[activa])
    } else if (e.key === 'Escape') {
      setAbierto(false)
    }
  }

  return (
    <div className="relative min-w-0 flex-1 basis-60">
      <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" />
      <input
        autoFocus value={valor}
        onChange={(e) => { alCambiar(e.target.value); setAbierto(true) }}
        onFocus={() => setAbierto(true)}
        // Al salir del campo se cierra después del clic en una sugerencia, no antes.
        onBlur={() => setTimeout(() => setAbierto(false), 120)}
        onKeyDown={alTeclear}
        placeholder={placeholder}
        aria-label="Nombre de la carta"
        role="combobox" aria-autocomplete="list" aria-expanded={visible} aria-controls={`${id}-lista`}
        aria-activedescendant={visible && activa >= 0 ? `${id}-${activa}` : undefined}
        autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} enterKeyHint="search"
        className="h-11 w-full rounded-lg border border-borde bg-superficie pr-3 pl-9 text-base outline-none focus:border-acento sm:h-10 sm:text-sm"
      />
      {visible && (
        <ul
          id={`${id}-lista`} role="listbox" aria-label="Cartas que calzan"
          className="absolute inset-x-0 top-full z-30 mt-1 max-h-80 overflow-y-auto rounded-lg border border-borde bg-superficie py-1 shadow-lg"
        >
          {sugerencias.map((nombre, i) => (
            <li
              key={nombre} id={`${id}-${i}`} role="option" aria-selected={i === activa}
              // `onMouseDown` y no `onClick`: el clic llegaría después del `blur` que cierra la lista.
              onMouseDown={(e) => { e.preventDefault(); elegir(nombre) }}
              onMouseEnter={() => setActiva(i)}
              className={clsx('cursor-pointer px-3 py-2.5 text-sm sm:py-1.5', i === activa && 'bg-acento-suave text-acento')}
            >
              <Resaltado texto={nombre} buscado={valor.trim()} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** El nombre con lo escrito en negrita: se ve por qué calzó. */
function Resaltado({ texto, buscado }: { texto: string; buscado: string }) {
  const i = buscado ? texto.toLowerCase().indexOf(buscado.toLowerCase()) : -1
  if (i < 0) return <>{texto}</>
  return (
    <>
      {texto.slice(0, i)}<strong className="font-semibold">{texto.slice(i, i + buscado.length)}</strong>{texto.slice(i + buscado.length)}
    </>
  )
}
