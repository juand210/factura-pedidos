import { useEffect, useRef, useState } from 'react'
import { money } from '../format'
import { api, getTenant } from '../api'

/**
 * Tipo de documento (TIPDOC), bodega y lista de precios de un pedido o una factura.
 * No se eligen en el documento: salen de la configuración del usuario (Usuarios) y de su usuario de
 * facturación de SAI (FATIPDOC: PREFIJO / TIPO_PE y BODEGA). Aquí solo se muestran.
 */
export function useDocOptions(kind) {
  const [types, setTypes] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [priceLists, setPriceLists] = useState([])
  const [billingUsers, setBillingUsers] = useState([])
  useEffect(() => {
    api('/document-types', { params: { kind } }).then(setTypes).catch(() => {})
    api('/warehouses').then(setWarehouses).catch(() => {})
    api('/price-lists').then(setPriceLists).catch(() => {})
    api('/billing-users').then(setBillingUsers).catch(() => {})
  }, [kind])
  return { types, warehouses, priceLists, billingUsers }
}

// ── Tipo de documento elegido en el listado (pedidos / facturas) ──
// Se elige afuera, en el listado; el formulario lo toma y solo lo muestra. Se recuerda por empresa.
const SEL_EVENT = 'doc-type-selected'
const selKey = (kind) => `facturas_doctype:${getTenant() || ''}:${kind}`
const readSel = (kind) => { try { return localStorage.getItem(selKey(kind)) || '' } catch { return '' } }

export function useSelectedDocType(kind) {
  const [types, setTypes] = useState(null)
  const [stored, setStored] = useState(() => readSel(kind))
  useEffect(() => {
    api('/document-types', { params: { kind } }).then(setTypes).catch(() => setTypes([]))
    const sync = () => setStored(readSel(kind))
    window.addEventListener(SEL_EVENT, sync)
    return () => window.removeEventListener(SEL_EVENT, sync)
  }, [kind])
  const list = types || []
  // El guardado si sigue existiendo; si no, el del usuario de facturación (por defecto)
  const selected = list.some((t) => t.code === stored) ? stored : (list.find((t) => t.is_default)?.code || list[0]?.code || '')
  const setSelected = (code) => {
    try { localStorage.setItem(selKey(kind), code) } catch { /* sin almacenamiento */ }
    setStored(code)
    window.dispatchEvent(new Event(SEL_EVENT))
  }
  return { types: list, loaded: types !== null, selected, setSelected }
}

/** Combo del tipo de documento en el listado */
export function DocTypeSelect({ kind, sel }) {
  const noun = kind === 'invoice' ? 'factura' : 'pedido'
  if (!sel.types.length) return null
  return (
    <label className="doc-type-select" title={`Tipo de ${noun} con que se hacen los nuevos y que se muestra en el listado`}>
      <span>Tipo de {noun}</span>
      <select value={sel.selected} onChange={(e) => sel.setSelected(e.target.value)} aria-label={`Tipo de ${noun}`}>
        {sel.types.map((t) => (
          <option key={t.code} value={t.code}>{t.code} · {t.name}</option>
        ))}
      </select>
    </label>
  )
}

/** Precio del ítem en una lista ('' o sin precio en esa lista = precio de venta del ítem) */
export function priceIn(item, list) {
  if (!item) return 0
  const pl = list ? item.price_lists?.find((p) => p.code === list) : null
  return pl ? Number(pl.price) : Number(item.unit_price ?? 0)
}

// Nivel del cliente en SAI (CUST.NIVEL) -> lista de precios (igual que el backend)
const LEVEL_TO_LIST = { 1: 'PRICE', 2: 'PRICE1', 3: 'PRICE2', 4: 'PRICE3', 5: 'PRICE4', 6: 'PRICE5' }

/** Lista de precios del usuario: la fija de su configuración o, con "C", la del nivel del cliente */
export function userPriceList(user, thirdParty) {
  const code = (user?.price_list || '').trim().toUpperCase()
  if (code !== 'C') return code
  const level = String(thirdParty?.price_level || '').trim().toUpperCase()
  return LEVEL_TO_LIST[level] || (Object.values(LEVEL_TO_LIST).includes(level) ? level : '')
}

/** Precio del ítem en la lista elegida; sin lista (o sin precio en esa lista) = 0 */
export function priceFor(item, list) {
  if (!item || !list) return 0
  const pl = item.price_lists?.find((p) => p.code === list)
  return pl ? Number(pl.price) : 0
}

/** Bodega que se propone en cada ítem: la del usuario o la de su usuario de facturación */
export function defaultWarehouse(user, options) {
  return user?.warehouse || options.billingUsers.find((b) => b.code === user?.sai_user)?.warehouse || ''
}

const whLabel = (w) => (w.name && w.name !== w.code ? `${w.code} · ${w.name}` : w.code)

/** Bodega de la línea */
export function LineWarehouse({ value, onChange, warehouses, disabled }) {
  return (
    <select className="line-wh" value={value || ''} onChange={(e) => onChange(e.target.value)} disabled={disabled}
      title="Bodega de este ítem" aria-label="Bodega">
      <option value="">Bodega del documento</option>
      {value && !warehouses.some((w) => w.code === value) && <option value={value}>{value}</option>}
      {warehouses.map((w) => <option key={w.code} value={w.code}>{whLabel(w)}</option>)}
    </select>
  )
}

/**
 * Precio de la línea con su lista. Clic (o doble clic) muestra las listas de precios del ítem
 * con su valor para elegir otra. children = el precio (texto o campo editable).
 */
export function PricePicker({ item, list, onPick, disabled, children }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const lists = item?.price_lists || []
  const can = !!item && !disabled
  return (
    <div className="price-picker" ref={ref} onDoubleClick={() => can && setOpen(true)}>
      {children}
      <button type="button" className="price-list-btn" disabled={!can} onClick={() => setOpen((o) => !o)}
        title="Elegir la lista de precios de este ítem">
        {list || 'Sin lista'} <span aria-hidden>▾</span>
      </button>
      {open && (
        <ul className="price-list-pop" role="listbox">
          {lists.length === 0 && <li className="muted">El ítem no tiene listas de precios</li>}
          {lists.map((p) => (
            <li key={p.code} role="option" aria-selected={p.code === list}
              className={p.code === list ? 'active' : ''} onClick={() => { onPick(p.code, Number(p.price)); setOpen(false) }}>
              <span>{p.code}{p.name && p.name !== p.code ? ` · ${p.name}` : ''}</span>
              <strong>{money(p.price)}</strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Info({ label, value, hint }) {
  return (
    <span className="doc-info-item" title={hint}>
      <span>{label}</span>
      <strong>{value}</strong>
    </span>
  )
}

/**
 * Tipo de documento de SAI (combo con todos los tipos disponibles: TIPDOC con TIPO 'FA' o 'PE').
 * Por defecto el del usuario de facturación; el documento se graba en SAI con el que quede elegido.
 * El usuario de facturación solo lo asocia en SAI (bodega, sucursal, usuario).
 */
export default function DocInfo({ kind, options, user, docType, onDocType, disabled }) {
  const { types } = options
  const typeCode = docType || types.find((t) => t.is_default)?.code || ''
  const type = types.find((t) => t.code === typeCode)
  const noun = kind === 'invoice' ? 'factura' : 'pedido'
  return (
    <div className="doc-info" aria-label={`Datos del ${noun} en SAI`}>
      {onDocType && types.length > 0 ? (
        <label className="doc-info-item doc-type-pick">
          <span>Tipo de {noun}</span>
          <select value={typeCode} onChange={(e) => onDocType(e.target.value)} disabled={disabled}
            aria-label={`Tipo de ${noun} en SAI`}>
            {typeCode && !type && <option value={typeCode}>{typeCode}</option>}
            {types.map((t) => (
              <option key={t.code} value={t.code}>{t.code} · {t.name}{t.is_default ? ' (por defecto)' : ''}</option>
            ))}
          </select>
        </label>
      ) : (
        <Info label={`Tipo de ${noun}`} value={type ? `${type.code} · ${type.name}` : (typeCode || 'El de SAI')} />
      )}
      <Info label="Usuario SAI" value={user?.sai_user || 'El del tipo'}
        hint="Usuario de facturación de SAI (FATIPDOC) asignado en Usuarios" />
    </div>
  )
}
