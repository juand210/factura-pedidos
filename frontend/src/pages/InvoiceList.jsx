import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { DocTypeSelect, useSelectedDocType } from '../components/DocOptions'
import { IconAlert, IconCalendar, IconChevronRight, IconInvoice, IconPlus, IconSearch, IconTrend, IconWallet, IconX } from '../components/icons'
import { Avatar, EmptyState, Kpi, PageHeader, Pager, SaiBadge, SkeletonRows, StatusPill } from '../components/ui'
import { STATUS, fdate, money, moneyCompact } from '../format'

const PAGE = 20
const CHIPS = [['', 'Todas'], ...Object.entries(STATUS).map(([k, s]) => [k, s.label])]

export default function InvoiceList() {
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
  const sel = useSelectedDocType('invoice')
  const docType = sel.selected

  // Listado (con estado y paginación)
  useEffect(() => {
    setLoading(true)
    const t = setTimeout(() => {
      if (!sel.loaded) return
      api('/invoices', { params: { search, status, ...dates, doc_type: docType, skip: page * PAGE, limit: PAGE } })
        .then((d) => {
          setData(d)
          setError('')
        })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false))
    }, 250)
    return () => clearTimeout(t)
  }, [search, status, dates, page, docType, sel.loaded]) // eslint-disable-line react-hooks/exhaustive-deps

  // Resumen (mismos filtros, sin estado: alimenta tarjetas y contadores)
  useEffect(() => {
    const t = setTimeout(() => {
      if (!sel.loaded) return
      api('/invoices/summary', { params: { search, ...dates, doc_type: docType } }).then(setSummary).catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [search, dates, docType, sel.loaded]) // eslint-disable-line react-hooks/exhaustive-deps

  const reset = (fn) => (v) => {
    fn(v)
    setPage(0)
  }
  const pages = Math.max(1, Math.ceil(data.total / PAGE))
  const hasFilters = search || status || dates.date_from || dates.date_to
  const pct = summary && summary.billed > 0 ? Math.round((summary.paid / summary.billed) * 100) : 0

  return (
    <>
      <PageHeader
        title="Facturas"
        subtitle="Consulta, filtra y gestiona tus facturas de venta"
        actions={
          <div className="list-actions">
            <DocTypeSelect kind="invoice" sel={sel} />
            <Link className="btn btn-primary hide-mobile" to="/invoices/new">
              <IconPlus width={18} height={18} /> Nueva factura
            </Link>
          </div>
        }
      />

      <section className="kpis">
        <Kpi icon={<IconInvoice />} tone="blue" label="Facturas" value={summary?.count ?? 0}
          sub={summary ? `${summary.by_status.cancelled} ${summary.by_status.cancelled === 1 ? 'anulada' : 'anuladas'}` : ' '} loading={!summary} />
        <Kpi icon={<IconTrend />} tone="sky" label="Total facturado" value={moneyCompact(summary?.billed)}
          sub="Sin incluir anuladas" loading={!summary} />
        <Kpi icon={<IconWallet />} tone="green" label="Recaudado" value={moneyCompact(summary?.paid)}
          sub={`${pct}% del total facturado`} loading={!summary} />
        <Kpi icon={<IconAlert />} tone="amber" label="Saldo pendiente" value={moneyCompact(summary?.balance)}
          sub={summary ? `${summary.by_status.open + summary.by_status.partial} por cobrar` : ' '} loading={!summary} />
      </section>

      <section className="toolbar">
        <div className="search">
          <IconSearch width={18} height={18} />
          <input
            value={search}
            onChange={(e) => reset(setSearch)(e.target.value)}
            placeholder="Buscar por número, cliente o NIT…"
            aria-label="Buscar facturas"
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
            icon={<IconInvoice width={26} height={26} />}
            title={hasFilters ? 'Sin resultados' : 'Aún no hay facturas'}
            text={hasFilters ? 'Prueba con otros filtros o limpia la búsqueda.' : 'Crea tu primera factura para empezar a facturar.'}
            action={!hasFilters && <Link className="btn btn-primary" to="/invoices/new"><IconPlus width={18} height={18} /> Nueva factura</Link>}
          />
        ) : (
          <>
            {/* Escritorio: tabla */}
            <table className="dt only-desktop">
              <thead>
                <tr>
                  <th>Factura</th>
                  <th>Cliente</th>
                  <th>Fecha</th>
                  <th>Vence</th>
                  <th className="num">Total</th>
                  <th className="num">Saldo</th>
                  <th>Estado</th>
                  <th aria-label="Abrir" />
                </tr>
              </thead>
              <tbody className={loading ? 'is-loading' : ''}>
                {data.items.map((inv) => (
                  <tr key={inv.id} className="clickable" onClick={() => navigate(`/invoices/${inv.id}`)}>
                    <td>
                      <span className="doc-number block">{inv.number}</span>
                      <SaiBadge invoice={inv} compact />
                    </td>
                    <td>
                      <div className="party">
                        <Avatar name={inv.third_party.name} size="sm" />
                        <div>
                          <strong>{inv.third_party.name}</strong>
                          <span>{inv.third_party.identification}</span>
                        </div>
                      </div>
                    </td>
                    <td className="nowrap">{fdate(inv.issue_date)}</td>
                    <td className="nowrap muted">{fdate(inv.due_date)}</td>
                    <td className="num strong">{money(inv.total)}</td>
                    <td className={`num ${inv.balance > 0 && inv.status !== 'cancelled' ? 'text-warn' : 'muted'}`}>{money(inv.balance)}</td>
                    <td><StatusPill status={inv.status} /></td>
                    <td className="row-go"><IconChevronRight width={18} height={18} /></td>
                  </tr>
                ))}
              </tbody>
            </table>

            {/* Celular: tarjetas */}
            <ul className={`m-list only-mobile ${loading ? 'is-loading' : ''}`}>
              {data.items.map((inv) => (
                <li key={inv.id}>
                  <Link to={`/invoices/${inv.id}`} className="m-card">
                    <div className="m-top">
                      <span className="doc-number">{inv.number} <SaiBadge invoice={inv} compact /></span>
                      <StatusPill status={inv.status} />
                    </div>
                    <div className="party">
                      <Avatar name={inv.third_party.name} size="sm" />
                      <div>
                        <strong>{inv.third_party.name}</strong>
                        <span>{fdate(inv.issue_date)}</span>
                      </div>
                    </div>
                    <div className="m-amounts">
                      <div><span>Total</span><strong>{money(inv.total)}</strong></div>
                      <div className="right"><span>Saldo</span><strong className={inv.balance > 0 && inv.status !== 'cancelled' ? 'text-warn' : ''}>{money(inv.balance)}</strong></div>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <Pager page={page} pages={pages} total={data.total} noun="facturas" onPage={setPage} />
    </>
  )
}
