import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useConfirm } from '../components/ConfirmDialog'
import { IconAlert, IconBan, IconBox, IconCalendar, IconCart, IconClock, IconEdit, IconGift, IconNote, IconWallet } from '../components/icons'
import { Avatar, EmptyState, MethodIcon, PageHeader, SyncBadge, StatusPill } from '../components/ui'
import { fdate, money, num } from '../format'

export default function InvoiceView() {
  const { id } = useParams()
  const [invoice, setInvoice] = useState(null)
  const [error, setError] = useState('')
  const [dialog, confirm] = useConfirm()

  const load = useCallback(() => {
    api(`/invoices/${id}`).then(setInvoice).catch((e) => setError(e.message))
  }, [id])

  useEffect(() => {
    load()
  }, [load])

  const run = async (path, opts) => {
    if (!(await confirm(opts))) return
    try {
      setError('')
      await api(path, { method: 'POST' })
      load()
    } catch (e) {
      setError(e.message)
    }
  }

  if (!invoice) {
    return error ? <div className="alert"><IconAlert width={18} height={18} /> {error}</div> : <div className="page-loading"><span className="spinner spinner-dark" /></div>
  }

  const cancelled = invoice.status === 'cancelled'
  const hasPayments = invoice.paid_total > 0
  const isSynced = invoice.migration_status === 'migrated'
  // Formas de pago elegidas al facturar (contado y crédito). Sin saldo ni estado de pago: el recaudo no está en la web
  const cash = invoice.payments.filter((p) => !p.is_voided)
  const methods = [
    ...cash.map((p) => ({ key: `p${p.id}`, name: p.payment_method.name, amount: p.amount, hint: p.reference ? `Contado · Ref. ${p.reference}` : 'Contado' })),
    ...(invoice.credit_parts?.length
      ? invoice.credit_parts.map((c) => ({ key: `c${c.method_id}`, name: c.name, amount: c.amount, hint: 'Crédito' }))
      : invoice.credit_method
        ? [{ key: 'credit', name: invoice.credit_method.name, amount: invoice.total - cash.reduce((sum, p) => sum + Number(p.amount), 0), hint: 'Crédito' }]
        : []),
  ]

  return (
    <>
      {dialog}
      <PageHeader
        back={{ to: '/invoices', label: 'Facturas' }}
        title={`Factura ${invoice.number}`}
        subtitle={`Creada el ${fdate(invoice.created_at)}`}
        actions={
          !cancelled && !hasPayments && !isSynced && (
            <>
              <Link className="btn btn-soft" to={`/invoices/${invoice.id}/edit`}><IconEdit width={18} height={18} /> Editar</Link>
              <button
                className="btn btn-danger-soft"
                onClick={() => run(`/invoices/${invoice.id}/cancel`, {
                  title: `¿Anular la factura ${invoice.number}?`,
                  text: 'La factura quedará anulada y no se podrá modificar.',
                  confirmText: 'Sí, anular',
                  danger: true,
                })}
              >
                <IconBan width={18} height={18} /> Anular
              </button>
            </>
          )
        }
      />

      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}
      {invoice.migration_status === 'error' && invoice.migration_error && (
        <div className="alert alert-warn"><IconAlert width={18} height={18} /> <span>No se ha podido sincronizar: {invoice.migration_error}</span></div>
      )}

      <section className={`inv-hero ${cancelled ? 'is-cancelled' : ''}`}>
        <div className="ih-left">
          <div className="ih-pills">
            <StatusPill status={invoice.status} />
            <SyncBadge invoice={invoice} />
          </div>
          <div className="ih-client">
            <Avatar name={invoice.third_party.name} size="lg" />
            <div>
              <strong>{invoice.third_party.name}</strong>
              <span>NIT / CC {invoice.third_party.identification}</span>
            </div>
          </div>
          <div className="ih-meta">
            <span><IconCalendar width={16} height={16} /> Emisión <b>{fdate(invoice.issue_date)}</b></span>
            <span><IconClock width={16} height={16} /> Vence <b>{fdate(invoice.due_date)}</b></span>
            <span><IconBox width={16} height={16} /> <b>{invoice.details.length}</b> {invoice.details.length === 1 ? 'ítem' : 'ítems'}</span>
            {invoice.order && (
              <span><IconCart width={16} height={16} /> Pedido <Link to={`/orders/${invoice.order.id}`}><b>{invoice.order.number}</b></Link>{invoice.order.migration_ref ? ` · Doc. ${invoice.order.migration_ref}` : ''}</span>
            )}
            {invoice.doc_type && <span><IconNote width={16} height={16} /> Tipo <b>{invoice.doc_type}</b></span>}
            {invoice.warehouse && <span><IconBox width={16} height={16} /> Bodega <b>{invoice.warehouse}</b></span>}
          </div>
        </div>
        <div className="ih-right">
          <span className="ih-label">{cancelled ? 'Total anulado' : 'Total de la factura'}</span>
          <strong className="ih-balance">{money(invoice.total)}</strong>
        </div>
      </section>

      <div className="view-layout">
        <div className="view-main">
          <section className="section">
            <div className="section-head">
              <span className="section-icon"><IconBox /></span>
              <div><h2>Detalle</h2><p>Ítems facturados</p></div>
            </div>

            <table className="dt dt-flat only-desktop">
              <thead>
                <tr>
                  <th>#</th><th>Ítem</th><th className="num">Cant.</th><th className="num">Precio</th>
                  <th className="num">Dto</th><th className="num">IVA</th><th className="num">Total</th>
                </tr>
              </thead>
              <tbody>
                {invoice.details.map((d) => (
                  <tr key={d.id}>
                    <td className="muted">{d.line}</td>
                    <td>
                      <strong className="block">{d.description}</strong>
                      <span className="muted small">{d.item.code}</span>
                    </td>
                    <td className="num">{num(d.quantity)}</td>
                    <td className="num">
                      {money(d.unit_price)}
                      {d.price_list && <span className="muted small block">{d.item.price_lists?.find((p) => p.code === d.price_list)?.name ?? d.price_list}</span>}
                    </td>
                    <td className="num">{d.discount_rate > 0 ? `${d.discount_rate}%` : '—'}</td>
                    <td className="num">{money(d.tax_amount)}<span className="muted small block">{d.tax_rate}%</span></td>
                    <td className="num strong">{d.is_bonus ? <span className="bonus-tag" title={`Valor ${money(d.bonus_value)}`}><IconGift width={14} height={14} /> Cambio</span> : money(d.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <ul className="detail-cards only-mobile">
              {invoice.details.map((d) => (
                <li key={d.id}>
                  <div className="dc-top">
                    <strong>{d.description}</strong>
                    <strong>{money(d.total)}</strong>
                  </div>
                  <span className="muted small">
                    {d.item.code} · {num(d.quantity)} × {money(d.unit_price)}
                    {d.discount_rate > 0 && ` · dto ${d.discount_rate}%`} · IVA {d.tax_rate}%
                  </span>
                </li>
              ))}
            </ul>

            <dl className="sum-rows sum-inline">
              <div><dt>Subtotal</dt><dd>{money(invoice.subtotal)}</dd></div>
              <div><dt>Descuento</dt><dd>-{money(invoice.discount_total)}</dd></div>
              <div><dt>IVA</dt><dd>{money(invoice.tax_total)}</dd></div>
              <div className="sum-grand"><dt>Total</dt><dd>{money(invoice.total)}</dd></div>
            </dl>
          </section>

          {invoice.notes && (
            <section className="section">
              <div className="section-head">
                <span className="section-icon"><IconNote /></span>
                <div><h2>Observaciones</h2></div>
              </div>
              <p className="notes">{invoice.notes}</p>
            </section>
          )}
        </div>

        <aside className="view-aside">
          <section className="section">
            <div className="section-head">
              <span className="section-icon"><IconWallet /></span>
              <div><h2>Formas de pago</h2><p>Las elegidas al hacer la factura</p></div>
            </div>
            {methods.length === 0 ? (
              <EmptyState icon={<IconWallet width={22} height={22} />} title="Sin forma de pago" />
            ) : (
              <ul className="timeline">
                {methods.map((m) => (
                  <li key={m.key}>
                    <span className="tl-icon"><MethodIcon name={m.name} /></span>
                    <div className="tl-body">
                      <div className="tl-top">
                        <strong>{m.name}</strong>
                        <strong className="tl-amount">{money(m.amount)}</strong>
                      </div>
                      <span className="muted small">{m.hint}</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </>
  )
}
