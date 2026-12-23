import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { DocTypeSelect, useSelectedDocType } from '../components/DocOptions'
import { IconAlert, IconCalendar, IconCart, IconChevronRight, IconClock, IconPlus, IconSearch, IconTrend, IconX } from '../components/icons'
import { Avatar, EmptyState, Kpi, PageHeader, Pager, SyncBadge, SkeletonRows, StatusPill } from '../components/ui'
import { ORDER_STATUS, fdate, money, moneyCompact } from '../format'

const PAGE = 20
const CHIPS = [['', 'Todos'], ...Object.entries(ORDER_STATUS).map(([k, s]) => [k, s.label])]

export default function OrderList() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [dates, setDates] = useState({ date_from: '', date_to: '' })
  const [page, setPage] = useState(0)
  const [data, setData] = useState({ items: [], total: 0 })
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  // Tipo de documento elegido aquí: filtra el listado y es con el que se crean los nuevos
  const sel = useSelectedDocType('order')
  const docType = sel.selected

  useEffect(() => {
    setLoading(true)
    const t = setTimeout(() => {
      if (!sel.loaded) return
      api('/orders', { params: { search, status, ...dates, doc_type: docType, skip: page * PAGE, limit: PAGE } })
        .then((d) => {
          setData(d)
          setError('')
        })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false))
    }, 250)
    return () => clearTimeout(t)
  }, [search, status, dates, page, docType, sel.loaded]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const t = setTimeout(() => {
      if (!sel.loaded) return
      api('/orders/summary', { params: { search, ...dates, doc_type: docType } }).then(setSummary).catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [search, dates, docType, sel.loaded]) // eslint-disable-line react-hooks/exhaustive-deps

  const reset = (fn) => (v) => {
    fn(v)
    setPage(0)
  }
  const pages = Math.max(1, Math.ceil(data.total / PAGE))
  const hasFilters = search || status || dates.date_from || dates.date_to
  const pendingSync = summary ? (summary.by_sync.pending || 0) + (summary.by_sync.error || 0) : 0

  return (
    <>
      <PageHeader
        title="Pedidos"
        subtitle="Toma pedidos de tus clientes; cuando se sincronizan se pueden facturar"
        actions={
          <div className="list-actions">
            <DocTypeSelect kind="order" sel={sel} />
            <Link className="btn btn-primary hide-mobile" to="/orders/new">
              <IconPlus width={18} height={18} /> Nuevo pedido
            </Link>
          </div>
        }
      />

      <section className="kpis">
        <Kpi icon={<IconClock />} tone="green" label="Mis pedidos de hoy" value={moneyCompact(summary?.today_amount)}
          sub={summary ? `${summary.today_count} ${summary.today_count === 1 ? 'pedido' : 'pedidos'}` : ' '} loading={!summary} />
        <Kpi icon={<IconCart />} tone="blue" label="Pedidos" value={summary?.count ?? 0}
          sub={summary ? `${summary.by_status.cancelled} ${summary.by_status.cancelled === 1 ? 'anulado' : 'anulados'}` : ' '} loading={!summary} />
        <Kpi icon={<IconTrend />} tone="sky" label="Total pedido" value={moneyCompact(summary?.amount)}
          sub="Sin incluir anulados" loading={!summary} />
        <Kpi icon={<IconAlert />} tone="amber" label="Por sincronizar" value={pendingSync}
          sub={summary ? `${summary.by_status.open + summary.by_status.partial} por facturar` : ' '} loading={!summary} />
      </section>

      <section className="toolbar">
        <div className="search">
          <IconSearch width={18} height={18} />
          <input
            value={search}
            onChange={(e) => reset(setSearch)(e.target.value)}
            placeholder="Buscar por número, cliente o NIT…"
            aria-label="Buscar pedidos"
          />
          {search && (
            <button className="search-clear" onClick={() => reset(setSearch)('')} aria-label="Limpiar búsqueda">
              <IconX width={16} height={16} />
            </button>
          )}
        </div>
        <div className="date-range">
          <IconCalendar width={18} height={18} />
          <input type="date" value={dates.date_from} max={dates.date_to || undefined}
            onChange={(e) => reset(setDates)({ ...dates, date_from: e.target.value })} aria-label="Desde" />
          <span className="muted">—</span>
          <input type="date" value={dates.date_to} min={dates.date_from || undefined}
            onChange={(e) => reset(setDates)({ ...dates, date_to: e.target.value })} aria-label="Hasta" />
        </div>
        <div className="chips" role="tablist">
          {CHIPS.map(([key, label]) => (
            <button
              key={key || 'all'}
              role="tab"
              aria-selected={status === key}
              className={`chip ${status === key ? 'active' : ''}`}
              onClick={() => reset(setStatus)(key)}
            >
              {label}
              {summary && <span className="chip-count">{key ? summary.by_status[key] : summary.count}</span>}
            </button>
          ))}
        </div>
      </section>

      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}

      <section className="panel">
        {loading && data.items.length === 0 ? (
          <SkeletonRows />
        ) : data.items.length === 0 ? (
          <EmptyState
            icon={<IconCart width={26} height={26} />}
            title={hasFilters ? 'Sin resultados' : 'Aún no hay pedidos'}
            text={hasFilters ? 'Prueba con otros filtros o limpia la búsqueda.' : 'Crea el primer pedido de un cliente.'}
            action={!hasFilters && <Link className="btn btn-primary" to="/orders/new"><IconPlus width={18} height={18} /> Nuevo pedido</Link>}
          />
        ) : (
          <>
            <table className="dt only-desktop">
              <thead>
                <tr>
                  <th>Pedido</th>
                  <th>Cliente</th>
                  <th>Fecha</th>
                  <th>Entrega</th>
                  <th>Vendedor</th>
                  <th className="num">Total</th>
                  <th>Estado</th>
                  <th aria-label="Abrir" />
                </tr>
              </thead>
              <tbody className={loading ? 'is-loading' : ''}>
                {data.items.map((o) => (
                  <tr key={o.id} className="clickable" onClick={() => navigate(`/orders/${o.id}`)}>
                    <td>
                      <span className="doc-number block">{o.number}</span>
                      <SyncBadge invoice={o} compact noun="Pedido" />
                    </td>
                    <td>
                      <div className="party">
                        <Avatar name={o.third_party.name} size="sm" />
                        <div>
                          <strong>{o.third_party.name}</strong>
                          <span>{o.third_party.identification}{o.branch_code ? ` · Suc. ${o.branch_code}` : ''}</span>
                        </div>
                      </div>
                    </td>
                    <td className="nowrap">{fdate(o.order_date)}</td>
                    <td className="nowrap muted">{fdate(o.delivery_date)}</td>
                    <td className="muted">{o.created_by.full_name || o.created_by.username}</td>
                    <td className="num strong">{money(o.total)}</td>
                    <td><StatusPill status={o.status} kind="order" /></td>
                    <td className="row-go"><IconChevronRight width={18} height={18} /></td>
                  </tr>
                ))}
              </tbody>
            </table>

            <ul className={`m-list only-mobile ${loading ? 'is-loading' : ''}`}>
              {data.items.map((o) => (
                <li key={o.id}>
                  <Link to={`/orders/${o.id}`} className="m-card">
                    <div className="m-top">
                      <span className="doc-number">{o.number} <SyncBadge invoice={o} compact noun="Pedido" /></span>
                      <StatusPill status={o.status} kind="order" />
                    </div>
                    <div className="party">
                      <Avatar name={o.third_party.name} size="sm" />
                      <div>
                        <strong>{o.third_party.name}</strong>
                        <span>{fdate(o.order_date)}</span>
                      </div>
                    </div>
                    <div className="m-amounts">
                      <div><span>Total</span><strong>{money(o.total)}</strong></div>
                      <div className="right"><span>Entrega</span><strong>{fdate(o.delivery_date)}</strong></div>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <Pager page={page} pages={pages} total={data.total} noun="pedidos" onPage={setPage} />
    </>
  )
}
