import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useConfirm } from '../components/ConfirmDialog'
import {
  IconAlert, IconBan, IconBox, IconCalendar, IconClock, IconEdit, IconGift, IconInvoice, IconNote, IconPin, IconPrinter,
  IconUser, IconWallet,
} from '../components/icons'
import { Avatar, EmptyState, PageHeader, SyncBadge, StatusPill } from '../components/ui'
import { STATUS, fdate, money, num } from '../format'

const OP_TONE = { 'Creación': 'tone-green', 'Modificación': 'tone-blue', 'Anulación': 'tone-rose', 'Facturación': 'tone-sky', 'Sincronizado': 'tone-amber' }

function AuditEntry({ a }) {
  const lines = a.changes?.lines || []
  const header = a.changes?.header
  return (
    <li>
      <span className={`tl-icon ${OP_TONE[a.operation] || ''}`}><IconClock width={16} height={16} /></span>
      <div className="tl-body">
        <div className="tl-top">
          <strong>{a.operation}</strong>
          <span className="muted small">{new Date(a.created_at).toLocaleString('es-CO', { dateStyle: 'medium', timeStyle: 'short' })}</span>
        </div>
        <span className="muted small">{a.username || 'Sistema'}{a.changes?.invoice ? ` · Factura ${a.changes.invoice}` : ''}{a.changes?.ref ? ` · ${a.changes.ref}` : ''}</span>
        {header?.total?.before !== undefined && a.operation === 'Modificación' && (
          <span className="muted small">Total {money(header.total.before)} → {money(header.total.after)}</span>
        )}
        {lines.length > 0 && (
          <ul className="audit-lines">
            {lines.map((l, i) => (
              <li key={i}>
                {l.op && <b>{l.op}: </b>}{l.item}{l.quantity !== undefined && ` × ${num(l.quantity)}`}
                {l.before && l.before.quantity !== l.quantity && ` (antes ${num(l.before.quantity)})`}
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}

export default function OrderView() {
  const { id } = useParams()
  const [order, setOrder] = useState(null)
  const [audit, setAudit] = useState([])
  const [error, setError] = useState('')
  const [dialog, confirm] = useConfirm()

  const load = useCallback(() => {
    api(`/orders/${id}`).then(setOrder).catch((e) => setError(e.message))
    api(`/orders/${id}/audit`).then(setAudit).catch(() => {})
  }, [id])

  useEffect(() => {
    load()
  }, [load])

  const cancel = async () => {
    const ok = await confirm({
      title: `¿Anular el pedido ${order.number}?`,
      text: 'El pedido quedará anulado y no se podrá facturar.',
      confirmText: 'Sí, anular',
      danger: true,
    })
    if (!ok) return
    try {
      setError('')
      await api(`/orders/${order.id}/cancel`, { method: 'POST' })
      load()
    } catch (e) {
      setError(e.message)
    }
  }

  if (!order) {
    return error ? <div className="alert"><IconAlert width={18} height={18} /> {error}</div> : <div className="page-loading"><span className="spinner spinner-dark" /></div>
  }

  const cancelled = order.status === 'cancelled'
  const isSynced = order.migration_status === 'migrated'
  const editable = !cancelled && !isSynced && order.status === 'open'
  const invoiceable = isSynced && (order.status === 'open' || order.status === 'partial')
  const qtyTotal = order.details.reduce((s, d) => s + Number(d.quantity), 0)
  const qtyInvoiced = order.details.reduce((s, d) => s + Number(d.invoiced_qty), 0)
  const pct = qtyTotal > 0 ? Math.min(100, Math.round((qtyInvoiced / qtyTotal) * 100)) : 0
  const branch = order.branch

  return (
    <>
      {dialog}
      <PageHeader
        back={{ to: '/orders', label: 'Pedidos' }}
        title={`Pedido ${order.number}`}
        subtitle={`Creado el ${fdate(order.created_at)} por ${order.created_by.full_name || order.created_by.username}`}
        actions={
          <>
            <button className="btn btn-soft" onClick={() => window.print()}><IconPrinter width={18} height={18} /> Imprimir / PDF</button>
            {invoiceable && (
              <Link className="btn btn-primary" to={`/invoices/new?order=${order.id}`}><IconInvoice width={18} height={18} /> Facturar</Link>
            )}
            {editable && (
              <>
                <Link className="btn btn-soft" to={`/orders/${order.id}/edit`}><IconEdit width={18} height={18} /> Editar</Link>
                <button className="btn btn-danger-soft" onClick={cancel}><IconBan width={18} height={18} /> Anular</button>
              </>
            )}
          </>
        }
      />

      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}
      {order.migration_status === 'error' && order.migration_error && (
        <div className="alert alert-warn"><IconAlert width={18} height={18} /> <span>No se ha podido sincronizar: {order.migration_error}</span></div>
      )}
      {!cancelled && !isSynced && order.migration_status !== 'error' && (
        <div className="alert alert-info no-print">
          <IconClock width={18} height={18} />
          <span>El pedido se puede facturar cuando el migrador lo sincronice. Mientras tanto aún se puede modificar.</span>
        </div>
      )}

      {/* Encabezado solo para impresión */}
      <div className="print-only print-head">
        <h1>Pedido {order.number}{order.migration_ref ? ` · Doc. ${order.migration_ref}` : ''}</h1>
        <p>{fdate(order.order_date)} · Vendedor: {order.created_by.full_name || order.created_by.username}{order.salesman_code ? ` (${order.salesman_code})` : ''}</p>
      </div>

      <section className={`inv-hero ${cancelled ? 'is-cancelled' : ''}`}>
        <div className="ih-left">
          <div className="ih-pills">
            <StatusPill status={order.status} kind="order" />
            <SyncBadge invoice={order} noun="Pedido" />
          </div>
          <div className="ih-client">
            <Avatar name={order.third_party.name} size="lg" />
            <div>
              <strong>{order.third_party.name}</strong>
              <span>NIT / CC {order.third_party.identification}</span>
            </div>
          </div>
          <div className="ih-meta">
            <span><IconCalendar width={16} height={16} /> Pedido <b>{fdate(order.order_date)}</b></span>
            <span><IconClock width={16} height={16} /> Entrega <b>{fdate(order.delivery_date)}</b></span>
            <span><IconPin width={16} height={16} /> {branch ? <><b>{branch.code === 0 ? 'Principal' : `Suc. ${branch.code}`}</b>{branch.address ? ` · ${branch.address}` : ''}</> : <b>Principal</b>}</span>
            {order.payment_method && <span><IconWallet width={16} height={16} /> <b>{order.payment_method.name}</b></span>}
            {order.customer_po && <span><IconNote width={16} height={16} /> OC <b>{order.customer_po}</b></span>}
            {order.doc_type && <span><IconNote width={16} height={16} /> Tipo <b>{order.doc_type}</b></span>}
            {order.warehouse && <span><IconBox width={16} height={16} /> Bodega <b>{order.warehouse}</b></span>}
          </div>
        </div>
        <div className="ih-right">
          <span className="ih-label">{cancelled ? 'Total anulado' : 'Total del pedido'}</span>
          <strong className="ih-balance">{money(order.total)}</strong>
          {!cancelled && (
            <>
              <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                <span style={{ width: `${pct}%` }} />
              </div>
              <span className="ih-sub">Facturado {num(qtyInvoiced)} de {num(qtyTotal)} unidades · {pct}%</span>
            </>
          )}
        </div>
      </section>

      <div className="view-layout">
        <div className="view-main">
          <section className="section">
            <div className="section-head">
              <span className="section-icon"><IconBox /></span>
              <div><h2>Detalle</h2><p>{order.details.length} {order.details.length === 1 ? 'ítem' : 'ítems'}</p></div>
            </div>

            <table className="dt dt-flat only-desktop">
              <thead>
                <tr>
                  <th>#</th><th>Ítem</th><th className="num">Cant.</th><th className="num">Facturado</th><th className="num">Precio</th>
                  <th className="num">Dto</th><th className="num">IVA</th><th className="num">Total</th>
                </tr>
              </thead>
              <tbody>
                {order.details.map((d) => (
                  <tr key={d.id} className={d.is_bonus ? 'row-bonus' : ''}>
                    <td className="muted">{d.line}</td>
                    <td>
                      <strong className="block">{d.description}</strong>
                      <span className="muted small">{d.item.code}{d.notes ? ` · ${d.notes}` : ''}</span>
                    </td>
                    <td className="num">{num(d.quantity)}</td>
                    <td className={`num ${Number(d.pending_qty) > 0 ? 'muted' : ''}`}>{num(d.invoiced_qty)}</td>
                    <td className="num">{money(d.unit_price)}</td>
                    <td className="num">{d.discount_rate > 0 ? `${d.discount_rate}%` : '—'}</td>
                    <td className="num">{d.is_bonus ? '—' : <>{money(d.tax_amount)}<span className="muted small block">{d.tax_rate}%</span></>}</td>
                    <td className="num strong">{d.is_bonus ? <span className="bonus-tag"><IconGift width={14} height={14} /> Cambio</span> : money(d.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <ul className="detail-cards only-mobile">
              {order.details.map((d) => (
                <li key={d.id}>
                  <div className="dc-top">
                    <strong>{d.description}</strong>
                    <strong>{d.is_bonus ? 'Cambio' : money(d.total)}</strong>
                  </div>
                  <span className="muted small">
                    {d.item.code} · {num(d.quantity)} × {money(d.unit_price)}
                    {d.discount_rate > 0 && ` · dto ${d.discount_rate}%`} · facturado {num(d.invoiced_qty)}
                  </span>
                  {d.notes && <span className="muted small">{d.notes}</span>}
                </li>
              ))}
            </ul>

            <dl className="sum-rows sum-inline">
              <div><dt>Subtotal</dt><dd>{money(order.subtotal)}</dd></div>
              <div><dt>Descuento</dt><dd>-{money(order.discount_total)}</dd></div>
              <div><dt>IVA</dt><dd>{money(order.tax_total)}</dd></div>
              {order.bonus_total > 0 && <div><dt>Para cambio (no suma)</dt><dd>{money(order.bonus_total)}</dd></div>}
              <div className="sum-grand"><dt>Total</dt><dd>{money(order.total)}</dd></div>
            </dl>
          </section>

          {order.notes && (
            <section className="section">
              <div className="section-head">
                <span className="section-icon"><IconNote /></span>
                <div><h2>Nota del pedido</h2></div>
              </div>
              <p className="notes">{order.notes}</p>
            </section>
          )}
        </div>

        <aside className="view-aside no-print">
          <section className="section">
            <div className="section-head">
              <span className="section-icon"><IconInvoice /></span>
              <div><h2>Facturas</h2><p>Facturas de la web que cargaron este pedido</p></div>
            </div>
            {order.invoices.length === 0 ? (
              <EmptyState icon={<IconInvoice width={22} height={22} />} title="Sin facturar"
                text={isSynced ? 'Usa "Facturar" o carga el pedido desde una factura nueva.' : 'Se podrá facturar cuando esté sincronizado.'} />
            ) : (
              <ul className="timeline">
                {order.invoices.map((inv) => (
                  <li key={inv.id}>
                    <span className="tl-icon"><IconInvoice width={16} height={16} /></span>
                    <div className="tl-body">
                      <div className="tl-top">
                        <Link to={`/invoices/${inv.id}`}><strong>{inv.number}</strong></Link>
                        <strong className="tl-amount">{money(inv.total)}</strong>
                      </div>
                      <span className="muted small">{[STATUS[inv.status]?.label, inv.migration_ref && `Doc. ${inv.migration_ref}`].filter(Boolean).join(' · ')}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="section">
            <div className="section-head">
              <span className="section-icon"><IconUser /></span>
              <div><h2>Bitácora</h2><p>Quién creó, modificó o facturó el pedido</p></div>
            </div>
            {audit.length === 0 ? (
              <EmptyState icon={<IconClock width={22} height={22} />} title="Sin movimientos" />
            ) : (
              <ul className="timeline">
                {audit.map((a) => <AuditEntry key={a.id} a={a} />)}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </>
  )
}
