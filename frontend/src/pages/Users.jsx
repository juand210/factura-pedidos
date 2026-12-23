import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, NavLink, Navigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { IconAlert, IconBadge, IconCheck, IconEdit, IconPlus, IconUsers } from '../components/icons'
import { Avatar, EmptyState, PageHeader, SkeletonRows } from '../components/ui'
import { PRICE_LISTS } from '../format'

const blank = {
  username: '', full_name: '', password: '', is_admin: false, is_active: true,
  salesman_code: '', warehouse: '', price_list: '', billing_user: '', own_customers_only: false,
}
const priceListName = (code) => PRICE_LISTS.find(([c]) => c === (code || ''))?.[1] ?? code

export function Switch({ checked, onChange, children }) {
  return (
    <label className="switch">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="switch-track"><span className="switch-thumb" /></span>
      {children}
    </label>
  )
}

/** Celular: pestañas para pasar entre Usuarios y Vendedores */
export function SettingsTabs() {
  return (
    <nav className="seg-tabs only-mobile" aria-label="Configuración">
      <NavLink to="/settings/users"><IconUsers width={18} height={18} /> Usuarios</NavLink>
      <NavLink to="/settings/salesmen"><IconBadge width={18} height={18} /> Vendedores</NavLink>
    </nav>
  )
}

export function ActivePill({ active }) {
  return <span className={`pill ${active ? 'pill-paid' : 'pill-cancelled'}`}><span className="pill-dot" />{active ? 'Activo' : 'Inactivo'}</span>
}

/** Alta / edición de usuario con su configuración de vendedor */
function UserDialog({ user, salesmen, warehouses, billingUsers, onClose, onSaved }) {
  const editing = !!user.id
  const [f, setF] = useState({
    ...blank,
    ...user,
    password: '',
    salesman_code: user.salesman_code ?? '',
    warehouse: user.warehouse ?? '',
    price_list: user.price_list ?? '',
    billing_user: user.billing_user ?? '',
  })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }))

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    if (f.own_customers_only && f.salesman_code === '') return setError('Para ver solo sus clientes, el usuario debe tener un vendedor')
    const seller = {
      salesman_code: f.salesman_code === '' ? null : Number(f.salesman_code),
      warehouse: f.warehouse.trim() || null,
      price_list: f.price_list || null,
      billing_user: f.billing_user || null,
      own_customers_only: f.own_customers_only,
    }
    const body = editing
      ? { full_name: f.full_name, is_active: f.is_active, is_admin: f.is_admin, ...seller, ...(f.password ? { password: f.password } : {}) }
      : { username: f.username.trim(), full_name: f.full_name, password: f.password, is_admin: f.is_admin, ...seller }
    setSaving(true)
    try {
      await api(editing ? `/users/${user.id}` : '/users', { method: editing ? 'PATCH' : 'POST', body })
      onSaved()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal modal-form" onSubmit={submit} role="dialog" aria-modal="true" aria-labelledby="usr-title">
        <h3 id="usr-title">{editing ? `Editar ${user.username}` : 'Nuevo usuario'}</h3>
        <div className="fields">
          <label className="field">
            <span>Usuario</span>
            <input value={f.username} onChange={(e) => set('username')(e.target.value)} disabled={editing} required minLength={3} maxLength={50}
              pattern="[A-Za-z0-9._\-]+" autoComplete="off" autoCapitalize="none" spellCheck={false} />
          </label>
          <label className="field">
            <span>Nombre</span>
            <input value={f.full_name} onChange={(e) => set('full_name')(e.target.value)} maxLength={150} />
          </label>
          <label className="field span-2">
            <span>{editing ? 'Nueva contraseña' : 'Contraseña'}</span>
            <input type="password" value={f.password} onChange={(e) => set('password')(e.target.value)} minLength={8}
              required={!editing} placeholder={editing ? 'Dejar vacío para conservarla' : 'Mínimo 8 caracteres'} autoComplete="new-password" />
          </label>
        </div>

        <h4 className="modal-sub">Facturación</h4>
        <div className="fields">
          <label className="field span-2">
            <span>Usuario de facturación</span>
            <select value={f.billing_user} onChange={(e) => set('billing_user')(e.target.value)}>
              <option value="">Sin asignar (usa el tipo de la configuración)</option>
              {f.billing_user && !billingUsers.some((b) => b.code === f.billing_user) && <option value={f.billing_user}>{f.billing_user} (no existe)</option>}
              {billingUsers.map((b) => (
                <option key={b.code} value={b.code}>
                  {b.code}{b.name && b.name !== `Usuario ${b.code}` ? ` · ${b.name}` : ''}
                  {b.invoice_type ? ` — factura ${b.invoice_type}` : ''}{b.order_type ? `, pedido ${b.order_type}` : ''}{b.warehouse ? `, bodega ${b.warehouse}` : ''}
                </option>
              ))}
            </select>
            <small className="muted">Con este usuario se graban sus facturas y pedidos. Sus facturas salen siempre con el tipo de factura de este usuario; el tipo de pedido sí se puede elegir.</small>
          </label>
        </div>

        <h4 className="modal-sub">Pedidos</h4>
        <div className="fields">
          <label className="field">
            <span>Vendedor</span>
            <select value={f.salesman_code} onChange={(e) => set('salesman_code')(e.target.value)}>
              <option value="">Sin vendedor</option>
              {salesmen.map((s) => <option key={s.code} value={s.code}>{s.code} · {s.name}{s.is_active ? '' : ' (inactivo)'}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Bodega</span>
            <select value={f.warehouse} onChange={(e) => set('warehouse')(e.target.value)}>
              <option value="">La del tipo de pedido</option>
              {f.warehouse && !warehouses.some((w) => w.code === f.warehouse) && <option value={f.warehouse}>{f.warehouse}</option>}
              {warehouses.map((w) => <option key={w.code} value={w.code}>{w.name && w.name !== w.code ? `${w.code} · ${w.name}` : w.code}</option>)}
            </select>
          </label>
          <label className="field span-2">
            <span>Lista de precios</span>
            <select value={f.price_list} onChange={(e) => set('price_list')(e.target.value)}>
              {PRICE_LISTS.map(([c, n]) => <option key={c || 'def'} value={c}>{n}</option>)}
            </select>
          </label>
          <div className="span-2 switches">
            <Switch checked={f.own_customers_only} onChange={set('own_customers_only')}>Solo ve y hace pedidos a sus clientes</Switch>
            <Switch checked={f.is_admin} onChange={set('is_admin')}>Administrador</Switch>
            {editing && <Switch checked={f.is_active} onChange={set('is_active')}>Activo</Switch>}
          </div>
        </div>

        {error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}
        <div className="modal-actions">
          <button type="button" className="btn btn-soft" onClick={onClose}>Cancelar</button>
          <button className="btn btn-primary" disabled={saving}>
            {saving ? <><span className="spinner" /> Guardando…</> : <><IconCheck width={18} height={18} /> Guardar</>}
          </button>
        </div>
      </form>
    </div>,
    document.body,
  )
}

export default function Users() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState(null)
  const [salesmen, setSalesmen] = useState([])
  const [warehouses, setWarehouses] = useState([])
  const [billingUsers, setBillingUsers] = useState([])
  const [editing, setEditing] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api('/users').then(setUsers).catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!me?.is_admin) return
    load()
    api('/salesmen').then(setSalesmen).catch(() => {})
    api('/warehouses').then(setWarehouses).catch(() => {})
    api('/billing-users').then(setBillingUsers).catch(() => {})
  }, [load, me?.is_admin])

  if (!me?.is_admin) return <Navigate to="/orders" replace />
  const salesmanName = (code) => salesmen.find((s) => s.code === code)?.name
  const salesmanLabel = (code) => (code == null ? null : [code, salesmanName(code)].filter((x) => x != null).join(' · '))

  return (
    <>
      <PageHeader
        title="Usuarios"
        subtitle="Accesos y configuración de vendedores para pedidos"
        actions={<>
          <Link className="btn btn-soft only-desktop" to="/settings/salesmen"><IconUsers width={18} height={18} /> Vendedores</Link>
          <button className="btn btn-primary" onClick={() => setEditing({})}><IconPlus width={18} height={18} /> Nuevo usuario</button>
        </>}
      />
      <SettingsTabs />
      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}

      <section className="panel">
        {!users ? (
          <SkeletonRows />
        ) : users.length === 0 ? (
          <EmptyState icon={<IconUsers width={26} height={26} />} title="Sin usuarios" />
        ) : (
          <>
          <table className="dt dt-wrap only-desktop">
            <thead>
              <tr><th>Usuario</th><th>Usuario de facturación</th><th>Vendedor</th><th className="hide-tablet">Lista de precios</th><th className="hide-tablet">Bodega</th><th>Estado</th><th aria-label="Editar" /></tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="clickable" onClick={() => setEditing(u)}>
                  <td>
                    <div className="party">
                      <Avatar name={u.full_name || u.username} size="sm" />
                      <div>
                        <strong>{u.full_name || u.username}</strong>
                        <span>{u.username}{u.is_admin ? ' · Administrador' : ''}</span>
                      </div>
                    </div>
                  </td>
                  <td>{u.billing_user || <span className="muted">—</span>}</td>
                  <td>
                    {salesmanLabel(u.salesman_code) ?? <span className="muted">—</span>}
                    {u.own_customers_only && <span className="muted small block">Solo sus clientes</span>}
                  </td>
                  <td className="hide-tablet">{priceListName(u.price_list)}</td>
                  <td className="hide-tablet">{u.warehouse || <span className="muted">—</span>}</td>
                  <td><ActivePill active={u.is_active} /></td>
                  <td className="row-go"><IconEdit width={18} height={18} /></td>
                </tr>
              ))}
            </tbody>
          </table>

          <ul className="m-list only-mobile">
            {users.map((u) => (
              <li key={u.id}>
                <button type="button" className={`m-card m-edit ${u.is_active ? '' : 'is-off'}`} onClick={() => setEditing(u)} aria-label={`Editar ${u.username}`}>
                  <div className="m-top">
                    <div className="party">
                      <Avatar name={u.full_name || u.username} size="sm" />
                      <div>
                        <strong>{u.full_name || u.username}</strong>
                        <span>{u.username}{u.is_admin ? ' · Administrador' : ''}</span>
                      </div>
                    </div>
                    <ActivePill active={u.is_active} />
                  </div>
                  <dl className="m-facts">
                    <div><dt>Vendedor</dt><dd>{salesmanLabel(u.salesman_code) ?? 'Sin vendedor'}{u.own_customers_only && <small>Solo sus clientes</small>}</dd></div>
                    <div><dt>Usuario de facturación</dt><dd>{u.billing_user || 'Sin asignar'}</dd></div>
                    <div><dt>Bodega</dt><dd>{u.warehouse || 'La del tipo'}</dd></div>
                    <div><dt>Lista de precios</dt><dd>{priceListName(u.price_list)}</dd></div>
                  </dl>
                </button>
              </li>
            ))}
          </ul>
          </>
        )}
      </section>

      {editing && (
        <UserDialog user={editing} salesmen={salesmen} warehouses={warehouses} billingUsers={billingUsers} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load() }} />
      )}
    </>
  )
}
