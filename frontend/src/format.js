const moneyFmt = new Intl.NumberFormat('es-CO', {
  style: 'currency',
  currency: 'COP',
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
})
const compactFmt = new Intl.NumberFormat('es-CO', {
  style: 'currency',
  currency: 'COP',
  notation: 'compact',
  maximumFractionDigits: 1,
})
const numFmt = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 4 })
const dateFmt = new Intl.DateTimeFormat('es-CO', { day: 'numeric', month: 'short', year: 'numeric' })

export const money = (v) => moneyFmt.format(Number(v) || 0)
export const moneyCompact = (v) => (Math.abs(Number(v) || 0) >= 10_000_000 ? compactFmt.format(Number(v)) : money(v))
export const num = (v) => numFmt.format(Number(v) || 0)

/** 'YYYY-MM-DD' -> '7 oct 2026' (sin corrimiento por zona horaria) */
export function fdate(iso) {
  if (!iso) return '—'
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return dateFmt.format(new Date(y, m - 1, d)).replace('.', '')
}

// Mismo redondeo que el backend (2 decimales, mitad hacia arriba)
export const r2 = (n) => Math.round((Number(n) + Number.EPSILON) * 100) / 100

export function today() {
  const d = new Date()
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset())
  return d.toISOString().slice(0, 10)
}

export const STATUS = {
  open: { label: 'Pendiente', cls: 'pill-open' },
  partial: { label: 'Abonada', cls: 'pill-partial' },
  paid: { label: 'Pagada', cls: 'pill-paid' },
  cancelled: { label: 'Anulada', cls: 'pill-cancelled' },
}

export const ORDER_STATUS = {
  open: { label: 'Por facturar', cls: 'pill-open' },
  partial: { label: 'Facturado parcial', cls: 'pill-partial' },
  invoiced: { label: 'Facturado', cls: 'pill-paid' },
  cancelled: { label: 'Anulado', cls: 'pill-cancelled' },
}

// Listas de precios del vendedor (FATIPDOC.LISTA_PRECIOS de la app de pedidos)
export const PRICE_LISTS = [
  ['', 'Precio de venta del ítem'],
  ['C', 'Según el nivel del cliente'],
  ['PRICE', 'PRICE (lista 1)'],
  ['PRICE1', 'PRICE1 (lista 2)'],
  ['PRICE2', 'PRICE2 (lista 3)'],
  ['PRICE3', 'PRICE3 (lista 4)'],
  ['PRICE4', 'PRICE4 (lista 5)'],
  ['PRICE5', 'PRICE5 (lista 6)'],
]

export function initials(name = '') {
  const parts = name.trim().split(/\s+/).filter((p) => /[\p{L}\d]/u.test(p[0] || ''))
  return ((parts[0]?.[0] || '') + (parts[1]?.[0] || '')).toUpperCase() || '?'
}

/** Índice de color estable (0-5) a partir de un texto */
export function hue(text = '') {
  // FNV-1a: reparte bien los colores aunque los nombres sean largos
  let h = 2166136261
  for (const ch of text) {
    h ^= ch.charCodeAt(0)
    h = Math.imul(h, 16777619)
  }
  return (h >>> 0) % 6
}

export function lineTotals(line) {
  const qty = Number(line.quantity) || 0
  const price = Number(line.unit_price) || 0
  const disc = Number(line.discount_rate) || 0
  const tax = Number(line.tax_rate) || 0
  const subtotal = r2(qty * price)
  const discount = r2((subtotal * disc) / 100)
  const taxAmount = r2(((subtotal - discount) * tax) / 100)
  return { subtotal, discount, tax: taxAmount, total: r2(subtotal - discount + taxAmount) }
}
