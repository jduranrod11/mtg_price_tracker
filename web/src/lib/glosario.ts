// Lo que la app da por sabido y un amigo no (Fase 3, 2026-12-08: «¿Qué es costo real?»).
// Una sola fuente para que el mismo concepto se explique igual en todas las páginas. Las
// cifras del cálculo no se repiten acá: viven en `src/analytics/dolar_efectivo.py` (Reglas #4)
// y una copia se desactualizaría.

export type Termino =
  | 'costo_real'
  | 'dolar_efectivo'
  | 'card_kingdom'
  | 'aprox'
  | 'minimo_30'
  | 'canasta'
  | 'costo_completar'
  | 'referencia_ck'
  | 'bracket'
  | 'lista_coleccion'

export const GLOSARIO: Record<Termino, { titulo: string; texto: string }> = {
  costo_real: {
    titulo: 'Costo real',
    texto: 'Lo que pagas de verdad por la carta: el precio de la tienda menos su descuento, más la comisión que cobra '
      + 'la tienda o el marketplace y la parte del envío que le toca. Las ofertas se comparan por este número, '
      + 'porque la más barata en la vitrina no siempre es la más barata al pagar.',
  },
  dolar_efectivo: {
    titulo: 'Dólar Efectivo',
    texto: 'Cuántos pesos pagas por cada dólar que la carta vale en Card Kingdom. Menos es mejor. Verde es '
      + 'conveniente, ámbar es precio de mercado y rojo es sobreprecio.',
  },
  card_kingdom: {
    titulo: 'Card Kingdom',
    texto: 'Tienda de Estados Unidos que usamos como precio de mercado: la misma carta, con el mismo acabado y '
      + 'estado (y el mismo marco, si la tienda lo dice). Es solo la vara de medir; no se le suman envíos ni impuestos.',
  },
  aprox: {
    titulo: 'Comparación aproximada',
    texto: 'Card Kingdom no tiene esta carta con el mismo acabado, estado, marco o idioma, o no numera la impresión '
      + 'elegida, así que se compara con la más parecida. El Dólar Efectivo sirve de guía, no es exacto.',
  },
  minimo_30: {
    titulo: 'Mínimo de 30 días',
    texto: 'El costo real más bajo que tuvo la carta en las tiendas el último mes. Si hoy está en su mínimo, es buen '
      + 'momento para comprarla.',
  },
  canasta: {
    titulo: 'Cartas por pedido',
    texto: 'Cuántas cartas supones comprar juntas en una tienda. El envío se reparte entre ellas: con más cartas, '
      + 'cada una carga menos envío y su costo real baja. En el marketplace cada vendedor envía aparte, así que ahí '
      + 'no se reparte.',
  },
  costo_completar: {
    titulo: 'Costo para completar',
    texto: 'Lo que cuesta comprar lo que le falta al mazo: las mejores ofertas de las tiendas chilenas, con el envío '
      + 'cobrado una vez por pedido, y el precio de Card Kingdom en pesos para lo que no hay en Chile.',
  },
  referencia_ck: {
    titulo: 'Referencia de Card Kingdom',
    texto: 'Cartas que ninguna tienda chilena tiene hoy: se estima su costo con el precio de Card Kingdom por la '
      + 'tasa de referencia. Es una referencia, no un pedido que puedas hacer acá.',
  },
  bracket: {
    titulo: 'Bracket',
    texto: 'La escala oficial de poder de Commander, de 1 (lo más casual) a 5 (competitivo). Sirve para jugar con '
      + 'mazos de un poder parecido.',
  },
  lista_coleccion: {
    titulo: 'Lista',
    texto: 'El nombre de este grupo de cartas en tu colección (por ejemplo, «Carpeta roja»). Volver a importar con el '
      + 'mismo nombre la reemplaza entera: lo que vendiste o sacaste desaparece solo.',
  },
}
