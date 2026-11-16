// Los símbolos de maná reales (los SVG de Scryfall, guardados en `src/assets/mana/` para no
// depender de la red): blanco, azul, negro, rojo, verde e incoloro. Pedido del usuario
// (2026-11-15): las letras en círculos de color no se leían como Magic.

import B from '../assets/mana/B.svg'
import C from '../assets/mana/C.svg'
import G from '../assets/mana/G.svg'
import R from '../assets/mana/R.svg'
import U from '../assets/mana/U.svg'
import W from '../assets/mana/W.svg'

const SIMBOLOS: Record<string, { src: string; nombre: string }> = {
  W: { src: W, nombre: 'Blanco' },
  U: { src: U, nombre: 'Azul' },
  B: { src: B, nombre: 'Negro' },
  R: { src: R, nombre: 'Rojo' },
  G: { src: G, nombre: 'Verde' },
  C: { src: C, nombre: 'Incoloro' },
}

export function SimboloMana({ color, tamano = 'size-5' }: { color: string; tamano?: string }) {
  const simbolo = SIMBOLOS[color]
  if (!simbolo) return <span className="text-xs">{color}</span>
  // La sombra corrida abajo a la izquierda es la de los símbolos en Scryfall: sin ella, los
  // círculos claros (blanco, negro, incoloro) se pierden sobre el fondo claro.
  return <img src={simbolo.src} alt={simbolo.nombre} title={simbolo.nombre}
              className={`${tamano} inline-block rounded-full shadow-[-1px_1px_0_rgba(0,0,0,0.8)]`} />
}

/** La identidad de color en WUBRG; "" es incolora (el símbolo C) y null, que no se sabe. */
export function Identidad({ colores, tamano }: { colores: string | null; tamano?: string }) {
  if (colores === null) return null
  const lista = colores ? colores.split('') : ['C']
  return (
    <span className="inline-flex gap-0.5" aria-label={`Identidad: ${lista.map((c) => SIMBOLOS[c]?.nombre ?? c).join(', ')}`}>
      {lista.map((c) => <SimboloMana key={c} color={c} tamano={tamano} />)}
    </span>
  )
}
