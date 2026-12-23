import { Link } from 'react-router-dom'
import { ORDER_STATUS, STATUS, hue, initials } from '../format'
import { IconBank, IconCard, IconCash, IconChevronLeft, IconChevronRight, IconWallet } from './icons'

export function PageHeader({ title, subtitle, back, actions }) {
  return (
    <div className="ph">
      <div className="ph-text">
        {back && (
          <Link to={back.to} className="ph-back">
            <IconChevronLeft width={16} height={16} /> {back.label}
          </Link>
        )}
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="ph-actions">{actions}</div>}
    </div>
  )
}

export function Kpi({ icon, tone = 'blue', label, value, sub, loading }) {
  return (
    <div className="kpi">
      <span className={`kpi-icon tone-${tone}`}>{icon}</span>
      <div className="kpi-body">
        <span className="kpi-label">{label}</span>
        {loading ? <span className="sk sk-value" /> : <strong className="kpi-value">{value}</strong>}
        {sub && <span className="kpi-sub">{sub}</span>}
      </div>
    </div>
  )
}

export function StatusPill({ status, kind = 'invoice' }) {
  const s = (kind === 'order' ? ORDER_STATUS : STATUS)[status]
  if (!s) return null
  return (
    <span className={`pill ${s.cls}`}>
      <span className="pill-dot" />
      {s.label}
    </span>
  )
}

/** Estado de sincronización de la factura (o del pedido) */
export function SyncBadge({ invoice, compact = false, noun = 'Factura' }) {
  if (invoice.status === 'cancelled' && invoice.migration_status !== 'migrated') return null
  if (invoice.migration_status === 'migrated') {
    return <span className="sync sync-ok" title={noun === 'Pedido' ? 'Pedido sincronizado' : 'Factura sincronizada'}>{compact ? '' : `${noun === 'Pedido' ? 'Sincronizado' : 'Sincronizada'} · `}{invoice.migration_ref}</span>
  }
  if (invoice.migration_status === 'error') {
    return <span className="sync sync-error" title="El último intento de sincronizar falló">{compact ? 'Error sinc.' : 'Error al sincronizar'}</span>
  }
  return <span className="sync sync-pending" title="Aún no se ha sincronizado">{compact ? 'Por sincronizar' : 'Pendiente de sincronizar'}</span>
}

export function Avatar({ name, size = 'md' }) {
  return <span className={`avatar av-${size} av-${hue(name)}`}>{initials(name)}</span>
}

export function EmptyState({ icon, title, text, action }) {
  return (
    <div className="empty">
      <span className="empty-icon">{icon}</span>
      <strong>{title}</strong>
      {text && <p>{text}</p>}
      {action}
    </div>
  )
}

export function Pager({ page, pages, total, noun, onPage }) {
  if (total === 0) return null
  return (
    <div className="pager">
      <span className="muted">
        {total} {noun} · página {page + 1} de {pages}
      </span>
      <div className="pager-btns">
        <button className="btn btn-soft btn-icon" disabled={page === 0} onClick={() => onPage(page - 1)} aria-label="Página anterior">
          <IconChevronLeft width={18} height={18} />
        </button>
        <button className="btn btn-soft btn-icon" disabled={page + 1 >= pages} onClick={() => onPage(page + 1)} aria-label="Página siguiente">
          <IconChevronRight width={18} height={18} />
        </button>
      </div>
    </div>
  )
}

export function SkeletonRows({ rows = 5 }) {
  return (
    <div className="sk-list">
      {Array.from({ length: rows }, (_, i) => (
        <div className="sk-row" key={i}>
          <span className="sk sk-circle" />
          <span className="sk sk-line" style={{ width: `${55 - (i % 3) * 10}%` }} />
          <span className="sk sk-line sk-short" />
        </div>
      ))}
    </div>
  )
}

/** Ícono según el nombre del método de pago */
export function MethodIcon({ name = '', size = 18 }) {
  const n = name.toLowerCase()
  const Icon = n.includes('efectivo') ? IconCash : n.includes('tarjeta') ? IconCard : n.includes('transfer') ? IconBank : IconWallet
  return <Icon width={size} height={size} />
}
