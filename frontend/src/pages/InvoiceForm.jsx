import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import DocInfo, { LineWarehouse, useSelectedDocType, PricePicker, defaultWarehouse, priceFor, useDocOptions, userPriceList } from '../components/DocOptions'
import SearchSelect from '../components/SearchSelect'
import { CreditLimit, StockTag, expandByWarehouse, lineStock } from '../components/ItemStock'
import {
  IconAlert, IconBox, IconCalendar, IconCart, IconCheck, IconChevronLeft, IconChevronRight, IconGift, IconPlus, IconTrash, IconUser,
  IconWallet, IconX,
} from '../components/icons'
import { Avatar, PageHeader, StatusPill } from '../components/ui'
import { fdate, lineTotals, money, num, r2, today } from '../format'
import { MOBILE_QUERY, useMediaQuery } from '../useMediaQuery'

const emptyLine = () => ({
  key: crypto.randomUUID(),
  item: null,
  price_list: null,
  description: '',
  quantity: 1,
  unit_price: 0,
  discount_rate: 0,
  tax_rate: 0,
  order_detail_id: null, // línea de un pedido cargado
  is_bonus: false,
  max_qty: null,         // pendiente del pedido
  warehouse: '',         // bodega de la línea (por defecto la del usuario / su usuario de facturación)
})

// Línea del pedido -> línea de factura (por defecto, todo lo pendiente)
const orderLine = (d, extra = 0) => ({
  ...emptyLine(),
  item: d.item,
  price_list: d.price_list || null,
  description: d.description,
  quantity: Number(d.pending_qty) + extra,
  unit_price: d.unit_price,
  discount_rate: d.discount_rate,
  tax_rate: d.tax_rate,
  order_detail_id: d.id,
  is_bonus: d.is_bonus,
  max_qty: Number(d.pending_qty) + extra,
  warehouse: d.warehouse || '',
})
// "Para cambio": se entrega sin cobro, no suma a la factura
const lineAmounts = (l) => (l.is_bonus ? { subtotal: 0, discount: 0, tax: 0, total: 0 } : lineTotals(l))

// Forma de pago de la factura con su valor. auto = sigue el total mientras sea la única
const newPart = (methodId, amount = '', auto = false) => ({
  key: crypto.randomUUID(),
  method_id: methodId,
  amount,
  reference: '',
  auto,
})

const fetchThirdParties = (search) => api('/third-parties', { params: { search, limit: 20 } })
const fetchItems = (search) => api('/items', { params: { search, limit: 20 } }).then(expandByWarehouse)
const tpLabel = (t) => `${t.identification} · ${t.name}`
const itemLabel = (i) => `${i.code} · ${i.name}`
// Existencias en la lista del buscador (solo ítems de inventario, una opción por bodega)
const itemStock = (i) => <StockTag item={i} />

function addDays(iso, days) {
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(y, m - 1, d + days)
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`
}

const STEPS = [
  { n: 1, title: 'Cliente', hint: 'Cliente, fechas y observaciones' },
  { n: 2, title: 'Ítems', hint: 'Productos, cantidades y precios' },
  { n: 3, title: 'Pagos', hint: 'Pagos y confirmación' },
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

export default function InvoiceForm() {
  const { id } = useParams()
  const editing = !!id
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const orderParam = searchParams.get('order')
  const [order, setOrder] = useState(null)          // pedido cargado en la factura
  const [orders, setOrders] = useState(null)        // pedidos del cliente que se pueden facturar

  const [thirdParty, setThirdParty] = useState(null)
  const [issueDate, setIssueDate] = useState(today())
  const [dueDate, setDueDate] = useState('')
  const [notes, setNotes] = useState('')
  const [lines, setLines] = useState([emptyLine()])
  const { user: me } = useAuth()
  const docOptions = useDocOptions('invoice')
  // Tipo elegido en el listado (nuevo documento); al editar, el que tiene guardado
  const selectedType = useSelectedDocType('invoice').selected
  // Salen del usuario (Usuarios) y de su usuario de facturación de SAI; no se cambian en la factura.
  // Al editar se conservan los que tiene guardados la factura.
  const [docType, setDocType] = useState('')     // '' = PREFIJO del usuario de facturación
  const [warehouse, setWarehouse] = useState('') // '' = la del pedido / la del usuario de facturación
  const [parts, setParts] = useState([])     // formas de pago elegidas, cada una con su valor
  const [methods, setMethods] = useState([])
  const methodOf = (p) => methods.find((m) => m.id === p.method_id)
  const [number, setNumber] = useState('')
  const [error, setError] = useState('')
  const [locked, setLocked] = useState('')
  const [saving, setSaving] = useState(false)
  const [step, setStep] = useState(1)
  const [maxStep, setMaxStep] = useState(editing ? 3 : 1)
  // Facturación por pasos solo en celular; en escritorio todo va en una sola pantalla
  const wizard = useMediaQuery(MOBILE_QUERY)
  const show = (n) => !wizard || step === n

  useEffect(() => {
    api('/payment-methods').then(setMethods).catch(() => {})
  }, [])

  useEffect(() => {
    if (!editing) return
    api(`/invoices/${id}`)
      .then((inv) => {
        if (inv.status === 'cancelled') setLocked('La factura está anulada y no se puede modificar.')
        else if (inv.paid_total > 0) setLocked('La factura tiene pagos registrados y no se puede modificar.')
        setNumber(inv.number)
        setThirdParty(inv.third_party)
        setIssueDate(inv.issue_date)
        setDueDate(inv.due_date || '')
        setNotes(inv.notes || '')
        if (inv.credit_parts?.length) {
          setParts(inv.credit_parts.map((c) => newPart(c.method_id, Number(c.amount))))
        } else if (inv.credit_method) {
          setParts([newPart(inv.credit_method.id, Number(inv.total) - Number(inv.paid_total), true)])
        }
        setDocType(inv.doc_type || '')
        setWarehouse(inv.warehouse || '')
        const base = inv.details.map((d) => ({
          ...emptyLine(),
          item: d.item,
          price_list: d.price_list,
          description: d.description,
          quantity: d.quantity,
          // la línea "para cambio" se guarda en 0: se muestra el precio del pedido
          unit_price: d.is_bonus && d.quantity > 0 ? r2(d.bonus_value / d.quantity / (1 - d.discount_rate / 100 || 1)) : d.unit_price,
          discount_rate: d.discount_rate,
          tax_rate: d.tax_rate,
          order_detail_id: d.order_detail_id,
          is_bonus: d.is_bonus,
          warehouse: d.warehouse || '',
        }))
        setLines(base)
        if (inv.order) {
          // Lo pendiente del pedido + lo que ya tiene esta factura (se libera al guardar)
          api(`/orders/${inv.order.id}`).then((o) => {
            setOrder(o)
            const pend = Object.fromEntries(o.details.map((d) => [d.id, Number(d.pending_qty)]))
            setLines((ls) => ls.map((l) => (l.order_detail_id ? { ...l, max_qty: (pend[l.order_detail_id] ?? 0) + Number(l.quantity) } : l)))
          }).catch(() => setOrder(inv.order))
        }
      })
      .catch((e) => setError(e.message))
  }, [id, editing])

  // Facturar un pedido desde su detalle (/invoices/new?order=ID)
  useEffect(() => {
    if (editing || !orderParam) return
    api(`/orders/${orderParam}`)
      .then((o) => {
        setThirdParty(o.third_party)
        loadOrder(o)
      })
      .catch((e) => setError(e.message))
  }, [orderParam, editing]) // eslint-disable-line react-hooks/exhaustive-deps

  // Pedidos del cliente listos para facturar (ya sincronizados con SAI)
  useEffect(() => {
    setOrders(null)
    if (!thirdParty || editing) return
    api('/orders/invoiceable', { params: { third_party_id: thirdParty.id } }).then(setOrders).catch(() => setOrders([]))
  }, [thirdParty?.id, editing]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadOrder = (o) => {
    const pending = o.details.filter((d) => Number(d.pending_qty) > 0)
    if (pending.length === 0) return setError(`El pedido ${o.number} no tiene cantidades pendientes por facturar`)
    setError('')
    setOrder(o)
    // Las líneas sueltas que ya se habían agregado se conservan
    setLines((ls) => [...pending.map((d) => orderLine(d)), ...ls.filter((l) => l.item && !l.order_detail_id)])
    if (o.payment_method) setParts([newPart(o.payment_method.id, '', true)])
    if (o.notes && !notes) setNotes(o.notes)
  }
  const unloadOrder = () => {
    setOrder(null)
    setLines((ls) => {
      const rest = ls.filter((l) => !l.order_detail_id)
      return rest.length ? rest : [emptyLine()]
    })
  }
  const chooseClient = (tp) => {
    if (order && tp.id !== thirdParty?.id) unloadOrder()
    setThirdParty(tp)
  }

  // Cartera y límite de crédito del cliente: si el saldo supera el cupo no se le puede facturar
  const [cartera, setCartera] = useState(null)
  useEffect(() => {
    setCartera(null)
    if (!thirdParty) return
    api(`/third-parties/${thirdParty.id}/receivables`).then(setCartera).catch(() => {})
  }, [thirdParty?.id])

  const updateLine = (key, patch) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const removeLine = (key) => setLines((ls) => (ls.length > 1 ? ls.filter((l) => l.key !== key) : [emptyLine()]))

  const totals = useMemo(() => {
    const t = { subtotal: 0, discount: 0, tax: 0, total: 0 }
    for (const l of lines) {
      if (!l.item) continue
      const lt = lineAmounts(l)
      t.subtotal += lt.subtotal
      t.discount += lt.discount
      t.tax += lt.tax
      t.total += lt.total
    }
    return Object.fromEntries(Object.entries(t).map(([k, v]) => [k, r2(v)]))
  }, [lines])
  const filled = lines.filter((l) => l.item).length

  // Formas de pago: las de contado se registran como pagos; las de crédito quedan como saldo
  const updatePart = (key, patch) => setParts((ps) => ps.map((p) => (p.key === key ? { ...p, ...patch } : p)))
  const removePart = (key) => setParts((ps) => ps.filter((p) => p.key !== key))
  const sumOf = (ps) => r2(ps.reduce((sum, p) => sum + (Number(p.amount) || 0), 0))
  const assigned = sumOf(parts)
  const remaining = r2(totals.total - assigned)
  const paid = sumOf(parts.filter((p) => methodOf(p)?.kind !== 'credit'))
  const onCredit = r2(assigned - paid)
  const previewStatus = paid <= 0 ? 'open' : paid >= totals.total ? 'paid' : 'partial'
  const toggleMethod = (m) => {
    const sel = parts.find((p) => p.method_id === m.id)
    if (sel) return removePart(sel.key)
    // La nueva forma de pago toma lo que falta; la que seguía el total deja de hacerlo
    setParts((ps) => [...ps.map((p) => ({ ...p, auto: false })), newPart(m.id, remaining > 0 ? remaining : '')])
    if (m.kind === 'credit' && m.days > 0 && !dueDate) setDueDate(addDays(issueDate, m.days))
  }

  // La única forma de pago propuesta (la del cliente o la del pedido) sigue el total de la factura
  useEffect(() => {
    if (parts.length === 1 && parts[0].auto && Number(parts[0].amount) !== totals.total) {
      setParts([{ ...parts[0], amount: totals.total }])
    }
  }, [parts, totals.total])

  // Factura nueva: se propone la forma de pago del cliente en SAI
  useEffect(() => {
    if (editing || !thirdParty || !methods.length || order) return
    const m = methods.find((x) => x.code === thirdParty.payment_method_code)
    setParts(m ? [newPart(m.id, '', true)] : [])
  }, [thirdParty?.id, methods]) // eslint-disable-line react-hooks/exhaustive-deps

  const valid = lines.filter((l) => l.item)

  // Mensaje de error de un paso ('' si está completo)
  const stepError = (n) => {
    if (n === 1) {
      if (!thirdParty) return 'Selecciona el cliente'
      if (cartera?.credit_blocked) return `No es posible hacer la factura: el saldo de cartera del cliente (${money(cartera.total)}) supera su límite de crédito (${money(cartera.credit_limit)})`
      if (!issueDate) return 'Indica la fecha de la factura'
      if (dueDate && dueDate < issueDate) return 'El vencimiento no puede ser anterior a la fecha de la factura'
    }
    if (n === 2) {
      if (valid.length === 0) return 'Agrega al menos un ítem'
      if (valid.some((l) => !(Number(l.quantity) > 0))) return 'Las cantidades deben ser mayores a cero'
      const over = valid.find((l) => l.max_qty !== null && Number(l.quantity) > l.max_qty + 1e-9)
      if (over) return `${over.item.code}: la cantidad supera lo pendiente del pedido (${num(over.max_qty)})`
      if (order && !valid.some((l) => l.order_detail_id)) return `La factura no tiene líneas del pedido ${order.number}`
      if (valid.some((l) => Number(l.unit_price) < 0)) return 'Los precios no pueden ser negativos'
      if (valid.some((l) => Number(l.discount_rate) < 0 || Number(l.discount_rate) > 100)) return 'El descuento debe estar entre 0 y 100%'
      // Solo la factura mueve inventario: no se factura más de lo disponible (ítems de inventario)
      // Por bodega: lo de todas las líneas del mismo ítem y bodega contra el disponible de esa bodega
      const pedir = {}
      const k = (l) => `${l.item.id}@${l.warehouse || ''}`
      for (const l of valid) if (l.item.is_inventory) pedir[k(l)] = (pedir[k(l)] || 0) + Number(l.quantity)
      const sin = valid.find((l) => l.item.is_inventory && pedir[k(l)] > lineStock(l.item, l.warehouse) + 1e-9)
      if (sin) return `No es posible facturar por existencias del producto ${sin.item.code} · ${sin.item.name}${sin.warehouse ? ` en la bodega ${sin.warehouse}` : ''} (disponible ${num(Math.max(lineStock(sin.item, sin.warehouse), 0))})`
    }
    if (n === 3) {
      if (parts.length === 0) return 'Selecciona la forma de pago de la factura'
      if (parts.some((p) => !(Number(p.amount) > 0))) return 'Escribe el valor de cada forma de pago'
      if (remaining > 0) return `Las formas de pago no cubren el total: faltan ${money(remaining)}`
      if (remaining < 0) return `Las formas de pago superan el total en ${money(-remaining)}`
    }
    return ''
  }

  // Ir a un paso: hacia atrás siempre; hacia adelante solo si los pasos previos están completos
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
    return parts.length ? parts.map((p) => methodOf(p)?.name).filter(Boolean).join(', ') : 'Sin forma de pago'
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
      issue_date: issueDate,
      due_date: dueDate || null,
      notes: notes.trim() || null,
      order_id: order?.id ?? null,
      doc_type: (editing ? docType : selectedType) || null,
      warehouse: warehouse || null,
      details: valid.map((l) => ({
        item_id: l.item.id,
        price_list: l.price_list || null,
        warehouse: l.warehouse || null,
        description: l.description,
        quantity: Number(l.quantity),
        unit_price: r2(l.unit_price),
        discount_rate: r2(l.discount_rate),
        order_detail_id: l.order_detail_id,
        is_bonus: !!l.is_bonus,
      })),
      credit_method_id: null,
      payments: parts.filter((p) => methodOf(p)?.kind !== 'credit').map((p) => ({
        payment_method_id: p.method_id,
        payment_date: issueDate,
        amount: r2(p.amount),
        reference: p.reference.trim() || null,
      })),
      credits: parts.filter((p) => methodOf(p)?.kind === 'credit').map((p) => ({
        payment_method_id: p.method_id,
        amount: r2(p.amount),
      })),
    }
    setSaving(true)
    try {
      const inv = editing
        ? await api(`/invoices/${id}`, { method: 'PUT', body })
        : await api('/invoices', { method: 'POST', body })
      navigate(`/invoices/${inv.id}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const disabled = !!locked

  return (
    <>
      <PageHeader
        back={editing ? { to: `/invoices/${id}`, label: `Volver a ${number || 'la factura'}` } : { to: '/invoices', label: 'Facturas' }}
        title={editing ? `Editar ${number}` : 'Nueva factura'}
        subtitle={editing ? 'Modifica el cliente, los ítems o registra pagos' : wizard ? 'Factura en 3 pasos: cliente, ítems y pagos' : 'Completa los datos, agrega los ítems y registra los pagos'}
      />

      <DocInfo kind="invoice" options={docOptions} user={me} docType={editing ? docType : selectedType} />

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
          {/* Cliente */}
          <section className="section">
            <SectionHead icon={<IconUser />} title="Cliente" subtitle="¿A quién le vas a facturar?" />
            <label className="field">
              <span>Buscar cliente</span>
              <SearchSelect
                value={thirdParty}
                onChange={chooseClient}
                fetcher={fetchThirdParties}
                renderOption={tpLabel}
                placeholder="Escribe el NIT o el nombre…"
                disabled={disabled}
              />
            </label>
            {thirdParty && (
              <div className="client-card">
                <Avatar name={thirdParty.name} />
                <div>
                  <strong>{thirdParty.name}</strong>
                  <span>NIT / CC {thirdParty.identification}{thirdParty.email ? ` · ${thirdParty.email}` : ''}</span>
                </div>
                <span className="client-ok"><IconCheck width={16} height={16} /></span>
              </div>
            )}
            {thirdParty && <CreditLimit data={cartera} doc="la factura" />}
          </section>

          {/* Pedido */}
          {thirdParty && (order || (orders && orders.length > 0)) && (
            <section className="section">
              <SectionHead
                icon={<IconCart />}
                title="Pedido"
                subtitle={order ? 'Se facturan las cantidades pendientes del pedido' : 'El cliente tiene pedidos en SAI pendientes por facturar'}
                action={order && !disabled && !editing && (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={unloadOrder}><IconX width={16} height={16} /> Quitar</button>
                )}
              />
              {order ? (
                <div className="client-card">
                  <span className="section-icon tone-sky"><IconCart /></span>
                  <div>
                    <strong>Pedido {order.number}{order.migration_ref ? ` · SAI ${order.migration_ref}` : ''}</strong>
                    <span>{order.order_date ? fdate(order.order_date) : ''}{order.total !== undefined ? ` · ${money(order.total)}` : ''}</span>
                  </div>
                  <span className="client-ok"><IconCheck width={16} height={16} /></span>
                </div>
              ) : (
                <div className="order-pick">
                  {orders.map((o) => (
                    <button type="button" key={o.id} className="method order-opt" onClick={() => loadOrder(o)} disabled={disabled}>
                      <strong>{o.number}</strong>
                      <span className="muted small">SAI {o.migration_ref} · {fdate(o.order_date)}</span>
                      <span className="order-opt-total">{money(o.total)}</span>
                      <span className="chip chip-sm">Cargar</span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}


          {/* Fechas */}
          <section className="section">
            <SectionHead icon={<IconCalendar />} title="Fechas y observaciones" />
            <div className="fields">
              <label className="field">
                <span>Fecha de la factura</span>
                <input type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} required disabled={disabled} />
              </label>
              <label className="field">
                <span>Vencimiento</span>
                <input type="date" value={dueDate} min={issueDate} onChange={(e) => setDueDate(e.target.value)} disabled={disabled} />
              </label>
              <label className="field span-2">
                <span>Observaciones</span>
                <textarea rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} disabled={disabled}
                  placeholder="Opcional: condiciones de pago, número de orden de compra…" />
              </label>
            </div>
          </section>
          </>)}

          {/* Ítems */}
          {show(2) && (
          <section className="section">
            <SectionHead
              icon={<IconBox />}
              title="Ítems"
              subtitle={`${filled} ${filled === 1 ? 'línea' : 'líneas'} · el IVA se toma del ítem`}
            />
            <div className="lines">
              <div className="line-head">
                <span>#</span><span>Ítem</span><span>Descripción</span><span className="num">Cant.</span>
                <span className="num">Precio</span><span className="num">% Dto</span><span className="num">IVA</span>
                <span className="num">Total</span><span />
              </div>
              {lines.map((l, idx) => (
                <div className={`line-row ${l.is_bonus ? 'is-bonus' : ''}`} key={l.key}>
                  <span className="lc lc-num" title={l.order_detail_id ? 'Línea del pedido' : undefined}>{l.order_detail_id ? <IconCart width={14} height={14} /> : idx + 1}</span>
                  <div className="lc lc-item">
                    <span className="lc-label">Ítem</span>
                    <SearchSelect
                      value={l.item}
                      onChange={(item) => {
                        const list = userPriceList(me, thirdParty)
                        updateLine(l.key, {
                          item, description: item.name, tax_rate: item.tax_rate,
                          unit_price: priceFor(item, list), price_list: list || null,
                          // La bodega solo aplica a ítems de inventario (TIPO = 'I')
                          // Se eligió el ítem en una bodega: la línea sale de esa bodega
                          warehouse: item.is_inventory ? (item.wh || l.warehouse || defaultWarehouse(me, docOptions)) : '',
                        })
                      }}
                      fetcher={fetchItems}
                      renderOption={itemLabel}
                      renderExtra={itemStock}
                      placeholder="Buscar ítem…"
                      disabled={disabled || !!l.order_detail_id}
                    />
                    {l.max_qty !== null && (
                      <span className={`stock-hint ${Number(l.quantity) > l.max_qty ? 'low' : ''}`}>Pendiente del pedido: {num(l.max_qty)}</span>
                    )}
                    {l.item?.is_inventory && (
                      <span className={`stock-hint ${Number(l.quantity) > lineStock(l.item, l.warehouse) ? 'low' : ''}`}
                        title={l.warehouse ? `Existencias en SAI en la bodega ${l.warehouse}` : 'Existencias en SAI (ITEMACT)'}>
                        Disponible{l.warehouse ? ` en ${l.warehouse}` : ''}: {num(lineStock(l.item, l.warehouse))}
                      </span>
                    )}
                    {l.item?.is_inventory && (
                      <LineWarehouse value={l.warehouse} warehouses={docOptions.warehouses} disabled={disabled}
                        onChange={(w) => updateLine(l.key, { warehouse: w })} />
                    )}
                  </div>
                  <label className="lc lc-desc">
                    <span className="lc-label">Descripción</span>
                    {/* La descripción es la del ítem en SAI: no se modifica */}
                    <input value={l.description} readOnly tabIndex={-1} className="input-readonly" title="Descripción del ítem en SAI" disabled={disabled} />
                  </label>
                  <label className="lc lc-qty">
                    <span className="lc-label">Cantidad</span>
                    <input type="number" className="num" min="0" max={l.max_qty ?? undefined} step="any" inputMode="decimal" value={l.quantity}
                      onChange={(e) => updateLine(l.key, { quantity: e.target.value })} disabled={disabled} />
                  </label>
                  <div className="lc lc-price">
                    <span className="lc-label">Precio</span>
                    {/* Precio de la lista de la línea (la del usuario); clic en la lista para elegir otra */}
                    <PricePicker item={l.item} list={l.price_list} disabled={disabled || !!l.order_detail_id}
                      onPick={(code, price) => updateLine(l.key, { price_list: code, unit_price: price })}>
                      <input type="number" className="num" min="0" step="0.01" inputMode="decimal" value={l.unit_price} aria-label="Precio"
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
            {!disabled && (
              <button type="button" className="add-line" onClick={() => setLines([...lines, emptyLine()])}>
                <IconPlus width={18} height={18} /> Agregar línea
              </button>
            )}
          </section>
          )}

          {/* Pagos */}
          {wizard && step === 3 && disabled && (
            <section className="section">
              <SectionHead icon={<IconWallet />} title="Pagos" subtitle="Esta factura no admite cambios." />
            </section>
          )}
          {show(3) && !disabled && (
            <section className="section">
              <SectionHead
                icon={<IconWallet />}
                title="Formas de pago"
                subtitle="Obligatorio: elige una o varias formas de pago de SAI y el valor de cada una."
              />
              <div className="method-grid">
                {methods.map((m) => {
                  const on = parts.some((p) => p.method_id === m.id)
                  return (
                    <button type="button" key={m.id} className={`method ${on ? 'active' : ''}`} onClick={() => toggleMethod(m)}
                      aria-pressed={on}>
                      <span className="method-days">{m.kind === 'credit' ? (m.days ? `${m.days} ${m.days === 1 ? 'día' : 'días'}` : 'Crédito') : 'Contado'}</span>
                      <span>{m.name}</span>
                    </button>
                  )
                })}
              </div>
              {methods.length === 0 && <p className="muted small">No hay formas de pago: se cargan desde SAI con el migrador.</p>}

              {parts.length > 0 && (
                <div className="fp-rows">
                  {parts.map((p) => {
                    const m = methodOf(p)
                    return (
                      <div className="fp-row" key={p.key}>
                        <div className="fp-name">
                          <strong>{m?.name ?? 'Forma de pago'}</strong>
                          <small className="muted">{m?.kind === 'credit' ? 'Crédito: queda como saldo' : 'Contado: se registra como pagado'}</small>
                        </div>
                        <div className="input-prefix fp-amount">
                          <span>$</span>
                          <input type="number" min="0.01" step="0.01" inputMode="decimal" value={p.amount} aria-label={`Valor ${m?.name ?? ''}`}
                            onChange={(e) => updatePart(p.key, { amount: e.target.value, auto: false })} />
                        </div>
                        {m?.kind !== 'credit' ? (
                          <input className="fp-ref" value={p.reference} maxLength={100} placeholder="Referencia (opcional)"
                            onChange={(e) => updatePart(p.key, { reference: e.target.value })} />
                        ) : <span className="fp-ref" />}
                        <button type="button" className="btn btn-ghost btn-icon danger-hover" aria-label="Quitar forma de pago" onClick={() => removePart(p.key)}>
                          <IconTrash width={18} height={18} />
                        </button>
                      </div>
                    )
                  })}
                  <div className="fp-foot">
                    <span>Total formas de pago: <strong>{money(assigned)}</strong></span>
                    {remaining !== 0 && (
                      <span className={remaining > 0 ? 'text-warn' : 'text-danger'}>
                        {remaining > 0 ? `Faltan ${money(remaining)}` : `Sobran ${money(-remaining)}`}
                      </span>
                    )}
                    {remaining > 0 && (
                      <button type="button" className="chip chip-sm" onClick={() => {
                        const last = parts[parts.length - 1]
                        updatePart(last.key, { amount: r2((Number(last.amount) || 0) + remaining), auto: false })
                      }}>
                        Completar en la última ({money(remaining)})
                      </button>
                    )}
                  </div>
                </div>
              )}
            </section>
          )}

          {wizard && error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}

          {wizard && (
          <div className="wizard-nav">
            {step > 1 ? (
              <button type="button" className="btn btn-soft btn-lg" onClick={() => goTo(step - 1)}>
                <IconChevronLeft width={18} height={18} /> Anterior
              </button>
            ) : (
              <Link className="btn btn-ghost btn-lg" to={editing ? `/invoices/${id}` : '/invoices'}>Cancelar</Link>
            )}
            {step < 3 ? (
              <button type="submit" className="btn btn-primary btn-lg">
                Siguiente: {STEPS[step].title} <IconChevronRight width={18} height={18} />
              </button>
            ) : (
              !disabled && (
                <button type="submit" className="btn btn-primary btn-lg" disabled={saving}>
                  {saving ? <><span className="spinner" /> Guardando…</> : <><IconCheck width={18} height={18} /> {editing ? 'Guardar cambios' : 'Crear factura'}</>}
                </button>
              )
            )}
          </div>
          )}
        </div>

        {/* Resumen */}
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
            <dl className="sum-rows">
              <div><dt>Subtotal</dt><dd>{money(totals.subtotal)}</dd></div>
              <div><dt>Descuento</dt><dd className={totals.discount ? 'text-danger' : ''}>-{money(totals.discount)}</dd></div>
              <div><dt>IVA</dt><dd>{money(totals.tax)}</dd></div>
            </dl>
            <div className="sum-total">
              <span>Total a facturar</span>
              <strong>{money(totals.total)}</strong>
            </div>
            {!disabled && (
              <dl className="sum-rows">
                <div><dt>Contado</dt><dd className={paid > 0 ? 'amount-in' : ''}>{money(paid)}</dd></div>
                <div><dt>Crédito</dt><dd className={onCredit > 0 ? 'text-warn' : ''}>{money(onCredit)}</dd></div>
                {remaining !== 0 && (
                  <div><dt>{remaining > 0 ? 'Sin forma de pago' : 'Sobra'}</dt><dd className="text-danger">{money(Math.abs(remaining))}</dd></div>
                )}
                <div><dt>Quedará</dt><dd><StatusPill status={previewStatus} /></dd></div>
              </dl>
            )}

            {wizard ? (
              <p className="sum-hint muted small">Paso {step} de 3 · {STEPS[step - 1].hint}</p>
            ) : (
              <>
                {error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}
                {!disabled && (
                  <button className="btn btn-primary btn-block btn-lg" disabled={saving}>
                    {saving ? <><span className="spinner" /> Guardando…</> : <><IconCheck width={18} height={18} /> {editing ? 'Guardar cambios' : 'Crear factura'}</>}
                  </button>
                )}
                <Link className="btn btn-ghost btn-block" to={editing ? `/invoices/${id}` : '/invoices'}>Cancelar</Link>
              </>
            )}
          </div>
        </aside>
      </form>
    </>
  )
}
