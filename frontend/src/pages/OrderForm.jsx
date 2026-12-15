import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { useFreshUser } from '../auth'
import DocInfo, { LineWarehouse, useSelectedDocType, PricePicker, defaultWarehouse, priceFor, useDocOptions, userPriceList } from '../components/DocOptions'
import SearchSelect from '../components/SearchSelect'
import { CreditLimit, StockTag, expandByWarehouse, lineStock } from '../components/ItemStock'
import {
  IconAlert, IconBox, IconCalendar, IconCheck, IconChevronLeft, IconChevronRight, IconGift, IconPin, IconPlus, IconTrash,
  IconUser, IconWallet,
} from '../components/icons'
import { Avatar, PageHeader } from '../components/ui'
import { fdate, lineTotals, money, num, r2, today } from '../format'
import { MOBILE_QUERY, useMediaQuery } from '../useMediaQuery'

const emptyLine = () => ({
  key: crypto.randomUUID(),
  item: null,
  quantity: 1,
  unit_price: 0,
  discount_rate: 0,
  tax_rate: 0,
  is_bonus: false,
  notes: '',
  price_list: '',  // lista de precios de la línea (por defecto la del usuario)
  warehouse: '',   // bodega de la línea (por defecto la del usuario / su usuario de facturación)
})

// Solo los clientes del vendedor si el usuario está configurado así (TERCEROS_VENDEDOR)
const fetchThirdParties = (search) => api('/third-parties', { params: { search, limit: 20, mine: true } })
const tpLabel = (t) => `${t.identification} · ${t.name}`
const itemLabel = (i) => `${i.code} · ${i.name}`
const itemExtra = (i) => (
  <>
    <span className="opt-price">{money(i.unit_price)}</span>
    <StockTag item={i} />
  </>
)

const STEPS = [
  { n: 1, title: 'Cliente', hint: 'Cliente, sucursal y cartera' },
  { n: 2, title: 'Ítems', hint: 'Productos y cantidades' },
  { n: 3, title: 'Entrega', hint: 'Entrega, pago y confirmación' },
]

function SectionHead({ icon, title, subtitle, action }) {
  return (
    <div className="section-head">
      <span className="section-icon">{icon}</span>
      <div>
        <h2>{title}</h2>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {action && <div className="section-action">{action}</div>}
    </div>
  )
}

/** Cartera del cliente en SAI: total, vencido y documentos con saldo */
function Cartera({ data }) {
  const [open, setOpen] = useState(false)
  if (!data) return <div className="cartera"><span className="sk sk-line" style={{ width: '60%' }} /></div>
  if (data.items.length === 0) {
    return <div className="cartera cartera-ok"><IconCheck width={16} height={16} /> El cliente no tiene cartera pendiente en SAI</div>
  }
  const now = today()
  return (
    <div className={`cartera ${data.overdue > 0 ? 'cartera-due' : ''}`}>
      <div className="cartera-head">
        <div>
          <span>Cartera</span>
          <strong>{money(data.total)}</strong>
        </div>
        <div>
          <span>Vencido</span>
          <strong className={data.overdue > 0 ? 'text-danger' : ''}>{money(data.overdue)}</strong>
        </div>
        <button type="button" className="chip chip-sm" onClick={() => setOpen(!open)}>
          {open ? 'Ocultar' : `Ver ${data.items.length} ${data.items.length === 1 ? 'documento' : 'documentos'}`}
        </button>
      </div>
      {data.overdue > 0 && (
        <p className="cartera-warn"><IconAlert width={16} height={16} /> {data.overdue_count} {data.overdue_count === 1 ? 'documento vencido' : 'documentos vencidos'}: revisa con el cliente antes de tomar el pedido.</p>
      )}
      {open && (
        <table className="dt cartera-table">
          <thead>
            <tr><th>Documento</th><th>Cuota</th><th>Vence</th><th className="num">Saldo</th></tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={`${r.doc_type}-${r.doc_number}-${r.installment}-${r.branch_code}`}>
                <td className="nowrap">{r.doc_type}-{r.doc_number}</td>
                <td>{r.installment}</td>
                <td className={`nowrap ${r.due_date && r.due_date < now ? 'text-danger' : 'muted'}`}>{fdate(r.due_date)}</td>
                <td className="num">{money(r.balance)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data.updated_at && <small className="muted">Actualizada desde SAI: {new Date(data.updated_at).toLocaleString('es-CO')}</small>}
    </div>
  )
}

export default function OrderForm() {
  const { id } = useParams()
  const editing = !!id
  const navigate = useNavigate()

  const [thirdParty, setThirdParty] = useState(null)
  const [branches, setBranches] = useState([])
  const [branchCode, setBranchCode] = useState(0)
  const [cartera, setCartera] = useState(null)
  const [orderDate, setOrderDate] = useState(today())
  const [deliveryDate, setDeliveryDate] = useState('')
  const [notes, setNotes] = useState('')
  const [customerPo, setCustomerPo] = useState('')
  const [methods, setMethods] = useState([])
  const [methodId, setMethodId] = useState(null)
  const [lines, setLines] = useState([emptyLine()])
  const me = useFreshUser()
  const docOptions = useDocOptions('order')
  // Tipo elegido en el listado (nuevo documento); al editar, el que tiene guardado
  const selectedType = useSelectedDocType('order').selected
  // Salen del usuario (Usuarios) y de su usuario de facturación de SAI; no se cambian en el pedido.
  // Al editar se conservan los que tiene guardados el pedido.
  const [docType, setDocType] = useState('')     // '' = PREFIJO/TIPO_PE del usuario de facturación
  const [warehouse, setWarehouse] = useState('') // '' = la del usuario / la de su usuario de facturación
  const [priceList, setPriceList] = useState('') // '' = la del usuario / nivel del cliente
  const [number, setNumber] = useState('')
  const [error, setError] = useState('')
  const [locked, setLocked] = useState('')
  const [saving, setSaving] = useState(false)
  const [step, setStep] = useState(1)
  const [maxStep, setMaxStep] = useState(editing ? 3 : 1)
  const wizard = useMediaQuery(MOBILE_QUERY)
  const show = (n) => !wizard || step === n

  useEffect(() => {
    api('/payment-methods').then(setMethods).catch(() => {})
  }, [])

  // Pedido a editar
  useEffect(() => {
    if (!editing) return
    api(`/orders/${id}`)
      .then((o) => {
        if (o.status === 'cancelled') setLocked('El pedido está anulado y no se puede modificar.')
        else if (o.migration_status === 'migrated') setLocked(`El pedido ya está en SAI (${o.migration_ref}) y no se puede modificar.`)
        else if (o.status !== 'open') setLocked('El pedido ya tiene cantidades facturadas y no se puede modificar.')
        setNumber(o.number)
        setThirdParty(o.third_party)
        setBranchCode(o.branch_code)
        setOrderDate(o.order_date)
        setDeliveryDate(o.delivery_date || '')
        setNotes(o.notes || '')
        setCustomerPo(o.customer_po || '')
        setMethodId(o.payment_method?.id ?? null)
        setDocType(o.doc_type || '')
        setWarehouse(o.warehouse || '')
        setPriceList(o.details[0]?.price_list || '')
        setLines(o.details.map((d) => ({
          key: crypto.randomUUID(),
          item: d.item,
          quantity: d.quantity,
          unit_price: d.unit_price,
          discount_rate: d.discount_rate,
          tax_rate: d.tax_rate,
          is_bonus: d.is_bonus,
          notes: d.notes || '',
          price_list: d.price_list || '',
          warehouse: d.warehouse || '',
        })))
      })
      .catch((e) => setError(e.message))
  }, [id, editing])

  // Sucursales y cartera del cliente elegido
  useEffect(() => {
    setBranches([])
    setCartera(null)
    if (!thirdParty) return
    api(`/third-parties/${thirdParty.id}/branches`).then((bs) => {
      setBranches(bs)
      setBranchCode((cur) => (bs.some((b) => b.code === cur) ? cur : bs[0]?.code ?? 0))
    }).catch(() => {})
    api(`/third-parties/${thirdParty.id}/receivables`).then(setCartera).catch(() => setCartera({ items: [], total: 0, overdue: 0, overdue_count: 0 }))
  }, [thirdParty?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // Forma de pago por defecto: la del cliente en SAI
  useEffect(() => {
    if (editing || !thirdParty || !methods.length) return
    const m = methods.find((x) => x.code === thirdParty.payment_method_code)
    setMethodId(m ? m.id : null)
  }, [thirdParty?.id, methods]) // eslint-disable-line react-hooks/exhaustive-deps

  const chooseClient = (tp) => {
    // Los precios dependen del cliente (lista por nivel): al cambiarlo se reinician los ítems
    if (thirdParty && tp.id !== thirdParty.id && lines.some((l) => l.item)) setLines([emptyLine()])
    setThirdParty(tp)
  }
  const fetchItems = (search) => api('/order-items', { params: { third_party_id: thirdParty?.id, search, limit: 50, price_list: priceList || undefined } })
    .then((rows) => expandByWarehouse(rows, defaultWarehouse(me, docOptions)))

  const updateLine = (key, patch) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const removeLine = (key) => setLines((ls) => (ls.length > 1 ? ls.filter((l) => l.key !== key) : [emptyLine()]))

  const totals = useMemo(() => {
    const t = { subtotal: 0, discount: 0, tax: 0, total: 0, bonus: 0 }
    for (const l of lines) {
      if (!l.item) continue
      const lt = lineTotals(l)
      if (l.is_bonus) {
        t.bonus += lt.subtotal - lt.discount // "para cambio": no suma al pedido
        continue
      }
      t.subtotal += lt.subtotal
      t.discount += lt.discount
      t.tax += lt.tax
      t.total += lt.total
    }
    return Object.fromEntries(Object.entries(t).map(([k, v]) => [k, r2(v)]))
  }, [lines])
  const valid = lines.filter((l) => l.item)
  const filled = valid.length
  const branch = branches.find((b) => b.code === branchCode)

  // Validaciones de la app de pedidos: precio ≠ 0, cantidad ≠ 0, descuento 0-100
  const stepError = (n) => {
    if (n === 1) {
      if (!thirdParty) return 'Selecciona el cliente'
      if (cartera?.credit_blocked) return `No es posible hacer el pedido: el saldo de cartera del cliente (${money(cartera.total)}) supera su límite de crédito (${money(cartera.credit_limit)})`
      if (!orderDate) return 'Indica la fecha del pedido'
    }
    if (n === 2) {
      if (valid.length === 0) return 'Agrega al menos un ítem'
      const noPrice = valid.find((l) => !(Number(l.unit_price) > 0))
      if (noPrice) return `El ítem ${noPrice.item.code} tiene precio 0: escribe el precio o elige su lista de precios`
      if (valid.some((l) => !(Number(l.quantity) > 0))) return 'Las cantidades deben ser mayores a cero'
      if (valid.some((l) => Number(l.discount_rate) < 0 || Number(l.discount_rate) > 100)) return 'El descuento debe estar entre 0 y 100%'
    }
    if (n === 3) {
      if (deliveryDate && deliveryDate < orderDate) return 'La entrega no puede ser anterior a la fecha del pedido'
      if (!methodId) return 'Selecciona la forma de pago del pedido'
    }
    return ''
  }

  const goTo = (n) => {
    setError('')
    if (n > step) {
      for (let k = step; k < n; k++) {
        const msg = stepError(k)
        if (msg) {
          setStep(k)
          setError(msg)
          return false
        }
      }
    }
    setStep(n)
    setMaxStep((m) => Math.max(m, n))
    return true
  }

  useEffect(() => {
    if (wizard) window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [step]) // eslint-disable-line react-hooks/exhaustive-deps

  const stepSummary = (n) => {
    if (n === 1) return thirdParty ? thirdParty.name : 'Sin seleccionar'
    if (n === 2) return filled ? `${filled} ${filled === 1 ? 'ítem' : 'ítems'} · ${money(totals.total)}` : 'Sin ítems'
    return deliveryDate ? `Entrega ${fdate(deliveryDate)}` : 'Sin fecha de entrega'
  }

  const submit = async (e) => {
    e.preventDefault()
    if (wizard && step < 3) return goTo(step + 1)
    setError('')
    for (const n of [1, 2, 3]) {
      const msg = stepError(n)
      if (msg) {
        if (wizard) setStep(n)
        return setError(msg)
      }
    }
    const body = {
      third_party_id: thirdParty.id,
      branch_code: branchCode || 0,
      order_date: orderDate,
      delivery_date: deliveryDate || null,
      notes: notes.trim() || null,
      customer_po: customerPo.trim() || null,
      payment_method_id: methodId,
      doc_type: (editing ? docType : selectedType) || null,
      warehouse: warehouse || null,
      price_list: priceList || null,
      details: valid.map((l) => ({
        item_id: l.item.id,
        price_list: l.price_list || null,
        warehouse: l.warehouse || null,
        unit_price: Number(l.unit_price) > 0 ? r2(l.unit_price) : null,
        quantity: Number(l.quantity),
        discount_rate: r2(l.discount_rate),
        is_bonus: l.is_bonus,
        notes: l.notes.trim() || null,
      })),
    }
    setSaving(true)
    try {
      const o = editing
        ? await api(`/orders/${id}`, { method: 'PUT', body })
        : await api('/orders', { method: 'POST', body })
      navigate(`/orders/${o.id}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const disabled = !!locked
  const saveLabel = editing ? 'Guardar cambios' : 'Crear pedido'

  return (
    <>
      <PageHeader
        back={editing ? { to: `/orders/${id}`, label: `Volver a ${number || 'el pedido'}` } : { to: '/orders', label: 'Pedidos' }}
        title={editing ? `Editar ${number}` : 'Nuevo pedido'}
        subtitle={editing ? 'Se puede modificar mientras no haya pasado a SAI' : wizard ? 'Pedido en 3 pasos: cliente, ítems y entrega' : 'Elige el cliente, agrega los ítems y confirma la entrega'}
      />

      <DocInfo kind="order" options={docOptions} user={me} docType={editing ? docType : selectedType} />

      {locked && <div className="alert alert-warn"><IconAlert width={18} height={18} /> {locked}</div>}

      {wizard && (
        <ol className="stepper">
          {STEPS.map((st) => {
            const state = st.n === step ? 'current' : st.n <= maxStep && !stepError(st.n) ? 'done' : 'todo'
            return (
              <li key={st.n} className={`step ${state}`}>
                <button type="button" onClick={() => goTo(st.n)} disabled={st.n > maxStep + 1} aria-current={st.n === step ? 'step' : undefined}>
                  <span className="step-num">{state === 'done' ? <IconCheck width={18} height={18} /> : st.n}</span>
                  <span className="step-text">
                    <small>Paso {st.n} · {st.hint}</small>
                    <strong>{st.title}</strong>
                    <em>{stepSummary(st.n)}</em>
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      )}

      <form className="form-layout" onSubmit={submit}>
        <div className="form-main">
          {show(1) && (<>
            <section className="section">
              <SectionHead icon={<IconUser />} title="Cliente" subtitle="¿Quién hace el pedido?" />
              <label className="field">
                <span>Buscar cliente</span>
                <SearchSelect
                  value={thirdParty}
                  onChange={chooseClient}
                  fetcher={fetchThirdParties}
                  renderOption={tpLabel}
                  placeholder="Escribe el NIT o el nombre…"
                  disabled={disabled || editing}
                />
              </label>
              {thirdParty && (
                <div className="client-card">
                  <Avatar name={thirdParty.name} />
                  <div>
                    <strong>{thirdParty.name}</strong>
                    <span>
                      NIT / CC {thirdParty.identification}
                      {thirdParty.price_level ? ` · Nivel de precio ${thirdParty.price_level}` : ''}
                      {thirdParty.phone ? ` · ${thirdParty.phone}` : ''}
                    </span>
                  </div>
                  <span className="client-ok"><IconCheck width={16} height={16} /></span>
                </div>
              )}
              {thirdParty && <Cartera data={cartera} />}
              {thirdParty && <CreditLimit data={cartera} doc="el pedido" />}
            </section>

            {thirdParty && (
              <section className="section">
                <SectionHead icon={<IconPin />} title="Dirección de envío" subtitle="Sucursal del cliente a la que se despacha" />
                <div className="branch-grid">
                  {branches.map((b) => (
                    <button type="button" key={b.code} disabled={disabled}
                      className={`method branch ${branchCode === b.code ? 'active' : ''}`} onClick={() => setBranchCode(b.code)}>
                      <span className="branch-code">{b.code === 0 ? 'Principal' : `Sucursal ${b.code}`}</span>
                      <strong>{b.name || thirdParty.name}</strong>
                      <span className="muted small">{[b.address, b.city].filter(Boolean).join(' · ') || 'Sin dirección'}</span>
                    </button>
                  ))}
                </div>
              </section>
            )}

          </>)}

          {show(2) && (
            <section className="section">
              <SectionHead
                icon={<IconBox />}
                title="Ítems"
                subtitle={thirdParty ? `${filled} ${filled === 1 ? 'línea' : 'líneas'} · precio según la lista de precios elegida` : 'Primero elige el cliente'}
              />
              <div className="lines">
                <div className="line-head">
                  <span>#</span><span>Ítem</span><span>Comentario</span><span className="num">Cant.</span>
                  <span className="num">Precio</span><span className="num">% Dto</span><span className="num">IVA</span>
                  <span className="num">Total</span><span />
                </div>
                {lines.map((l, idx) => (
                  <div className={`line-row ${l.is_bonus ? 'is-bonus' : ''}`} key={l.key}>
                    <span className="lc lc-num">{idx + 1}</span>
                    <div className="lc lc-item">
                      <span className="lc-label">Ítem</span>
                      <SearchSelect
                        value={l.item}
                        onChange={(item) => {
                          const list = userPriceList(me, thirdParty)
                          updateLine(l.key, {
                            item, tax_rate: item.tax_rate, price_list: list, unit_price: priceFor(item, list),
                            // La bodega solo aplica a ítems de inventario (TIPO = 'I')
                          // Se eligió el ítem en una bodega: la línea sale de esa bodega
                          warehouse: item.is_inventory ? (item.wh || l.warehouse || defaultWarehouse(me, docOptions)) : '',
                          })
                        }}
                        fetcher={fetchItems}
                        renderOption={itemLabel}
                        renderExtra={itemExtra}
                        placeholder={thirdParty ? 'Buscar ítem…' : 'Elige el cliente'}
                        disabled={disabled || !thirdParty}
                      />
                      {l.item?.is_inventory && (
                        <span className={`stock-hint ${Number(l.quantity) > lineStock(l.item, l.warehouse) ? 'low' : ''}`}
                          title={l.warehouse ? `Existencias en SAI en la bodega ${l.warehouse}` : 'Existencias en SAI'}>
                          Disponible{l.warehouse ? ` en ${l.warehouse}` : ''}: {num(lineStock(l.item, l.warehouse))}
                        </span>
                      )}
                      {l.item?.is_inventory && (
                        <LineWarehouse value={l.warehouse} warehouses={docOptions.warehouses} disabled={disabled}
                          onChange={(w) => updateLine(l.key, { warehouse: w })} />
                      )}
                    </div>
                    <label className="lc lc-desc">
                      <span className="lc-label">Comentario</span>
                      <input value={l.notes} maxLength={250} placeholder="Opcional" onChange={(e) => updateLine(l.key, { notes: e.target.value })} disabled={disabled} />
                    </label>
                    <label className="lc lc-qty">
                      <span className="lc-label">Cantidad</span>
                      <input type="number" className="num" min="0" step="any" inputMode="decimal" value={l.quantity}
                        onChange={(e) => updateLine(l.key, { quantity: e.target.value })} disabled={disabled} />
                    </label>
                    <div className="lc lc-price">
                      <span className="lc-label">Precio</span>
                      {/* Precio de la lista de la línea (clic en la lista para elegir otra); se puede escribir */}
                      <PricePicker item={l.item} list={l.price_list} disabled={disabled}
                        onPick={(code, price) => updateLine(l.key, { price_list: code, unit_price: price })}>
                        <input type="number" className={`num ${l.item && !(Number(l.unit_price) > 0) ? 'text-danger' : ''}`}
                          min="0" step="0.01" inputMode="decimal" value={l.unit_price} aria-label="Precio"
                          onChange={(e) => updateLine(l.key, { unit_price: e.target.value })} disabled={disabled || !l.item} />
                      </PricePicker>
                    </div>
                    <label className="lc lc-disc">
                      <span className="lc-label">% Descuento</span>
                      <input type="number" className="num" min="0" max="100" step="0.01" inputMode="decimal" value={l.discount_rate}
                        onChange={(e) => updateLine(l.key, { discount_rate: e.target.value })} disabled={disabled} />
                    </label>
                    <div className="lc lc-tax">
                      <span className="lc-label">IVA</span>
                      <span className="tax-chip">{Number(l.tax_rate)}%</span>
                    </div>
                    <div className="lc lc-total">
                      <span className="lc-label">Total línea</span>
                      <strong>{!l.item ? '—' : l.is_bonus ? <span className="muted"><IconGift width={14} height={14} /> Cambio</span> : money(lineTotals(l).total)}</strong>
                    </div>
                    <div className="lc lc-del">
                      {!disabled && (
                        <button type="button" className="btn btn-ghost btn-icon danger-hover" title="Quitar línea" aria-label="Quitar línea" onClick={() => removeLine(l.key)}>
                          <IconTrash width={18} height={18} />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
              {!disabled && thirdParty && (
                <button type="button" className="add-line" onClick={() => setLines([...lines, emptyLine()])}>
                  <IconPlus width={18} height={18} /> Agregar línea
                </button>
              )}
            </section>
          )}

          {show(3) && (<>
            <section className="section">
              <SectionHead icon={<IconCalendar />} title="Entrega y observaciones" />
              <div className="fields">
                <label className="field">
                  <span>Fecha del pedido</span>
                  <input type="date" value={orderDate} onChange={(e) => setOrderDate(e.target.value)} required disabled={disabled} />
                </label>
                <label className="field">
                  <span>Fecha de entrega</span>
                  <input type="date" value={deliveryDate} min={orderDate} onChange={(e) => setDeliveryDate(e.target.value)} disabled={disabled} />
                </label>
                <label className="field">
                  <span>Orden de compra del cliente</span>
                  <input value={customerPo} maxLength={40} placeholder="Opcional" onChange={(e) => setCustomerPo(e.target.value)} disabled={disabled} />
                </label>
                <label className="field span-2">
                  <span>Nota del pedido</span>
                  <textarea rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} disabled={disabled}
                    placeholder="Opcional: indicaciones de despacho, horario de entrega…" />
                </label>
              </div>
            </section>

            <section className="section">
              <SectionHead icon={<IconWallet />} title="Forma de pago" subtitle="Obligatoria · por defecto la del cliente en SAI" />
              <div className="method-grid">
                {methods.map((m) => (
                  <button type="button" key={m.id} disabled={disabled}
                    className={`method ${methodId === m.id ? 'active' : ''}`} onClick={() => setMethodId(m.id)}>
                    <span className="method-days">{m.kind === 'credit' ? (m.days ? `${m.days} días` : 'Crédito') : 'Contado'}</span>
                    <span>{m.name}</span>
                  </button>
                ))}
              </div>
              {methods.length === 0 && <p className="muted small">No hay formas de pago: se cargan desde SAI con el migrador.</p>}
            </section>
          </>)}

          {wizard && error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}

          {wizard && (
            <div className="wizard-nav">
              {step > 1 ? (
                <button type="button" className="btn btn-soft btn-lg" onClick={() => goTo(step - 1)}>
                  <IconChevronLeft width={18} height={18} /> Anterior
                </button>
              ) : (
                <Link className="btn btn-ghost btn-lg" to={editing ? `/orders/${id}` : '/orders'}>Cancelar</Link>
              )}
              {step < 3 ? (
                <button type="submit" className="btn btn-primary btn-lg">
                  Siguiente: {STEPS[step].title} <IconChevronRight width={18} height={18} />
                </button>
              ) : (
                !disabled && (
                  <button type="submit" className="btn btn-primary btn-lg" disabled={saving}>
                    {saving ? <><span className="spinner" /> Guardando…</> : <><IconCheck width={18} height={18} /> {saveLabel}</>}
                  </button>
                )
              )}
            </div>
          )}
        </div>

        <aside className="form-aside">
          <div className="summary">
            <h3>Resumen</h3>
            {thirdParty ? (
              <div className="summary-client">
                <Avatar name={thirdParty.name} size="sm" />
                <span>{thirdParty.name}</span>
              </div>
            ) : (
              <p className="muted small">Sin cliente seleccionado</p>
            )}
            {branch && branch.code !== 0 && <p className="muted small"><IconPin width={14} height={14} /> {branch.name || `Sucursal ${branch.code}`}</p>}
            <dl className="sum-rows">
              <div><dt>Subtotal</dt><dd>{money(totals.subtotal)}</dd></div>
              <div><dt>Descuento</dt><dd className={totals.discount ? 'text-danger' : ''}>-{money(totals.discount)}</dd></div>
              <div><dt>IVA</dt><dd>{money(totals.tax)}</dd></div>
            </dl>
            <div className="sum-total">
              <span>Total del pedido</span>
              <strong>{money(totals.total)}</strong>
            </div>
            <dl className="sum-rows">
              <div><dt>Ítems</dt><dd>{filled}</dd></div>
              {totals.bonus > 0 && <div><dt>Para cambio (no suma)</dt><dd>{money(totals.bonus)}</dd></div>}
              <div><dt>Forma de pago</dt><dd>{methods.find((m) => m.id === methodId)?.name ?? <span className="text-danger">Sin elegir</span>}</dd></div>
            </dl>

            {wizard ? (
              <p className="sum-hint muted small">Paso {step} de 3 · {STEPS[step - 1].hint}</p>
            ) : (
              <>
                {error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}
                {!disabled && (
                  <button className="btn btn-primary btn-block btn-lg" disabled={saving}>
                    {saving ? <><span className="spinner" /> Guardando…</> : <><IconCheck width={18} height={18} /> {saveLabel}</>}
                  </button>
                )}
                <Link className="btn btn-ghost btn-block" to={editing ? `/orders/${id}` : '/orders'}>Cancelar</Link>
              </>
            )}
          </div>
        </aside>
      </form>
    </>
  )
}
