import { IconAlert } from './icons'
import { money, num } from '../format'

// Existencias por bodega (las trae el migrador).
// En el buscador un ítem de inventario sale una vez por cada bodega con existencias; al elegirlo
// la línea queda con esa bodega. Primero sale la bodega por defecto del usuario (preferred).
// Las bodegas en 0 no salen; al facturar, /items?in_stock ya excluye los
// ítems sin existencias (en pedidos sí se pueden pedir y salen con 0).
export function expandByWarehouse(items, preferred = '') {
  const out = []
  for (const item of items) {
    const sbw = item.stock_by_warehouse
    if (!item.is_inventory || !sbw) {
      out.push(item)
      continue
    }
    const whs = Object.entries(sbw).filter(([, q]) => Number(q) > 0)
      .sort(([a], [b]) => (b === preferred) - (a === preferred) || a.localeCompare(b))
    if (whs.length === 0) {
      out.push({ ...item, key: `${item.id}@`, wh: '', wh_stock: 0 })
      continue
    }
    for (const [wh, q] of whs) out.push({ ...item, key: `${item.id}@${wh}`, wh, wh_stock: Number(q) })
  }
  return out
}

// Disponible de la línea: el de su bodega si el ítem ya tiene existencias por bodega; si no, el total
export function lineStock(item, warehouse) {
  if (!item?.is_inventory) return null
  const sbw = item.stock_by_warehouse
  if (sbw && warehouse) return Number(sbw[warehouse] ?? 0)
  return Number(item.stock ?? 0)
}

// Consulta de ítems (lista del buscador): código, descripción, bodega, disponible y precio
export const ITEM_HEAD = (
  <>
    <span>Código</span><span>Descripción</span><span>Bodega</span><span className="num">Disponible</span><span className="num">Precio</span>
  </>
)

export function ItemRow({ item, price, warehouses }) {
  const wh = item.wh && warehouses.find((w) => w.code === item.wh)
  const whName = wh && wh.name !== wh.code && wh.name !== `Bodega ${wh.code}` ? wh.name : ''
  const qty = item.wh !== undefined ? item.wh_stock : Number(item.stock)
  return (
    <>
      <span className="oi-code">{item.code}</span>
      <span className="oi-name">{item.name}</span>
      <span className="oi-wh">
        {item.wh ? <><small className="oi-label">Bodega </small><b>{item.wh}</b>{whName && ` · ${whName}`}</> : <span className="muted">{item.is_inventory ? '—' : 'Servicio'}</span>}
      </span>
      <span className={`oi-qty num ${qty <= 0 ? 'none' : ''}`}>
        {item.is_inventory ? <><small className="oi-label">Disponible </small>{num(qty)}</> : <span className="muted">—</span>}
      </span>
      <span className="oi-price num">{Number(price) > 0 ? money(price) : '—'}</span>
    </>
  )
}

// Límite de crédito del cliente: si el saldo de cartera lo supera no se le vende.
// data = respuesta de /third-parties/{id}/receivables
export function CreditLimit({ data, doc }) {
  if (!data) return null
  const limit = Number(data.credit_limit || 0)
  if (!(limit > 0)) return <small className="muted credit-line">Sin límite de crédito</small>
  if (data.credit_blocked) {
    return (
      <div className="alert credit-alert">
        <IconAlert width={18} height={18} />
        <span>
          No es posible hacer {doc}: el saldo de cartera del cliente ({money(data.total)}) supera su límite de crédito ({money(limit)}).
        </span>
      </div>
    )
  }
  return (
    <small className="muted credit-line">
      Límite de crédito {money(limit)} · disponible {money(Math.max(limit - Number(data.total || 0), 0))}
    </small>
  )
}
