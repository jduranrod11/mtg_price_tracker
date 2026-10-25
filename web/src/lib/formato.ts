// Formatos de presentación, en chileno: punto de miles, sin decimales en pesos.

const pesos = new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 })
const dolares = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function clp(valor: number | null | undefined): string {
  return valor === null || valor === undefined ? '—' : `$${pesos.format(Math.round(valor))}`
}

export function usd(valor: number | null | undefined): string {
  return valor === null || valor === undefined ? '—' : `US$${dolares.format(valor)}`
}

export function entero(valor: number | null | undefined): string {
  return valor === null || valor === undefined ? '—' : pesos.format(Math.round(valor))
}

export function porcentaje(fraccion: number | null | undefined, conSigno = true): string {
  if (fraccion === null || fraccion === undefined) return '—'
  const valor = Math.round(fraccion * 100)
  return `${conSigno && valor > 0 ? '+' : ''}${valor}%`
}

/** "hace 3 h", "hace 2 días": la antigüedad es lo que importa, no la hora exacta. */
export function haceHoras(horas: number | null | undefined): string {
  if (horas === null || horas === undefined) return 'nunca'
  if (horas < 1) return `hace ${Math.max(1, Math.round(horas * 60))} min`
  if (horas < 36) return `hace ${Math.round(horas)} h`
  return `hace ${Math.round(horas / 24)} días`
}

/** "hace 2 días" desde una marca ISO: la frescura de una publicación. */
export function hace(iso: string | null | undefined, ahora: Date = new Date()): string {
  if (!iso) return 'nunca'
  return haceHoras((ahora.getTime() - new Date(iso).getTime()) / 3_600_000)
}

export function fechaCorta(iso: string | null | undefined): string {
  if (!iso) return '—'
  // Una fecha sola ("2026-10-04") es un día, no una marca UTC: no se convierte.
  const soloDia = /^\d{4}-\d{2}-\d{2}$/.test(iso)
  const fecha = soloDia ? new Date(`${iso}T12:00:00`) : new Date(iso)
  return fecha.toLocaleDateString('es-CL', { day: '2-digit', month: '2-digit', year: 'numeric' })
}

export function fechaHora(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('es-CL', {
    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

export function duracion(segundos: number): string {
  const minutos = Math.floor(segundos / 60)
  const resto = Math.floor(segundos % 60)
  return minutos ? `${minutos}m ${String(resto).padStart(2, '0')}s` : `${resto}s`
}

/** El dominio sin "www." ni protocolo, para mostrar una tienda. */
export function tiendaCorta(tienda: string): string {
  return tienda.replace(/^https?:\/\//, '').replace(/^www\./, '')
}
