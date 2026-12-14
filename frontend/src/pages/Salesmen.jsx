import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, Navigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { IconAlert, IconBadge, IconCheck, IconEdit, IconPlus, IconSearch, IconTrash, IconUsers } from '../components/icons'
import { Avatar, EmptyState, PageHeader, SkeletonRows } from '../components/ui'
import { Switch } from './Users'

const blank = { code: '', name: '', phone: '', identification: '', is_active: true }

/** Estado del vendedor frente a SAI */
function SaiState({ s }) {
  if (s.sai_status === 'pending') {
    return s.sai_error
      ? <span className="pill pill-cancelled" title={s.sai_error}><span className="pill-dot" />Error al grabar en SAI</span>
      : <span className="pill pill-open"><span className="pill-dot" />{s.in_sai ? 'Cambio pendiente' : 'Pendiente de crear'}</span>
  }
  return <span className="pill pill-paid"><span className="pill-dot" />En SAI</span>
}

/** Alta / edición de un vendedor (VENDEDOR de SAI) */
function SalesmanDialog({ salesman, onClose, onSaved }) {
  const editing = salesman.code !== undefined && salesman.code !== ''
  const [f, setF] = useState({ ...blank, ...salesman, phone: salesman.phone ?? '', identification: salesman.identification ?? '' })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }))

  useEffect(() => {
    if (!editing) api('/salesmen/next-code').then((r) => setF((x) => (x.code === '' ? { ...x, code: String(r.code) } : x))).catch(() => {})
  }, [editing])

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    const body = {
      code: f.code === '' ? null : Number(f.code),
      name: f.name.trim(),
      phone: f.phone.trim() || null,
      identification: f.identification.trim() || null,
      is_active: f.is_active,
    }
    setSaving(true)
    try {
      await api(editing ? `/salesmen/${salesman.code}` : '/salesmen', { method: editing ? 'PUT' : 'POST', body })
      onSaved()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!window.confirm(`¿Eliminar el vendedor ${salesman.code} · ${salesman.name}?`)) return
    setError('')
    try {
      await api(`/salesmen/${salesman.code}`, { method: 'DELETE' })
      onSaved()
    } catch (err) {
      setError(err.message)
    }
  }

  return createPortal(
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal modal-form" onSubmit={submit} role="dialog" aria-modal="true" aria-labelledby="ven-title">
        <h3 id="ven-title">{editing ? `Editar vendedor ${salesman.code}` : 'Nuevo vendedor'}</h3>
        <div className="fields">
          <label className="field">
            <span>Código (IDVEND)</span>
            <input type="number" min={1} max={32767} value={f.code} onChange={(e) => set('code')(e.target.value)} disabled={editing} required />
          </label>
          <label className="field">
            <span>Identificación (NIT / cédula)</span>
            <input value={f.identification} onChange={(e) => set('identification')(e.target.value)} maxLength={30} />
          </label>
          <label className="field span-2">
            <span>Nombre</span>
            <input value={f.name} onChange={(e) => set('name')(e.target.value)} required maxLength={30} autoFocus />
            <small className="muted">Máximo 30 caracteres (así lo guarda SAI).</small>
          </label>
          <label className="field">
            <span>Teléfono</span>
            <input value={f.phone} onChange={(e) => set('phone')(e.target.value)} maxLength={16} />
          </label>
          <div className="field switches" style={{ alignSelf: 'end' }}>
            <Switch checked={f.is_active} onChange={set('is_active')}>Activo</Switch>
          </div>
        </div>
        {editing && salesman.sai_error && (
          <div className="alert"><IconAlert width={18} height={18} /> <span>Último intento en SAI: {salesman.sai_error}</span></div>
        )}
        {error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}
        <div className="modal-actions">
          {editing && !salesman.in_sai && (
            <button type="button" className="btn btn-soft" onClick={remove}><IconTrash width={18} height={18} /> Eliminar</button>
          )}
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

export default function Salesmen() {
  const { user: me } = useAuth()
  const [rows, setRows] = useState(null)
  const [editing, setEditing] = useState(null)
  const [search, setSearch] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api('/salesmen').then(setRows).catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    if (me?.is_admin) load()
  }, [load, me?.is_admin])

  if (!me?.is_admin) return <Navigate to="/orders" replace />

  const q = search.trim().toLowerCase()
  const visible = (rows || [])
    .filter((s) => showInactive || s.is_active)
    .filter((s) => !q || String(s.code).includes(q) || s.name.toLowerCase().includes(q) || (s.identification || '').includes(q))
    .sort((a, b) => a.code - b.code)
  const pending = (rows || []).filter((s) => s.sai_status === 'pending').length

  return (
    <>
      <PageHeader
        title="Vendedores"
        subtitle="Vendedores de SAI: los que se crean o cambian aquí los graba el migrador en SAI en su siguiente ciclo"
        actions={<>
          <Link className="btn btn-soft" to="/settings/users"><IconUsers width={18} height={18} /> Usuarios</Link>
          <button className="btn btn-primary" onClick={() => setEditing({})}><IconPlus width={18} height={18} /> Nuevo vendedor</button>
        </>}
      />
      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}
      {pending > 0 && (
        <div className="alert alert-warn">
          <IconAlert width={18} height={18} />
          <span>{pending} {pending === 1 ? 'vendedor pendiente' : 'vendedores pendientes'} de grabar en SAI. Se graban cuando el migrador
            ejecute su ciclo con la sincronización de vendedores activa.</span>
        </div>
      )}

      <section className="toolbar">
        <div className="search">
          <IconSearch width={18} height={18} />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Buscar por código, nombre o identificación" />
        </div>
        <Switch checked={showInactive} onChange={setShowInactive}>Ver inactivos</Switch>
      </section>

      <section className="panel">
        {!rows ? (
          <SkeletonRows />
        ) : visible.length === 0 ? (
          <EmptyState icon={<IconBadge width={26} height={26} />} title="Sin vendedores"
            text={rows.length ? 'Ningún vendedor coincide con la búsqueda' : 'Llegan de SAI con el migrador, o créelos aquí'} />
        ) : (
          <table className="dt">
            <thead>
              <tr><th>Vendedor</th><th className="hide-mobile">Identificación</th><th className="hide-mobile">Teléfono</th><th>Estado</th><th>SAI</th><th aria-label="Editar" /></tr>
            </thead>
            <tbody>
              {visible.map((s) => (
                <tr key={s.code} className="clickable" onClick={() => setEditing(s)}>
                  <td>
                    <div className="party">
                      <Avatar name={s.name} size="sm" />
                      <div>
                        <strong>{s.name}</strong>
                        <span>Código {s.code}</span>
                      </div>
                    </div>
                  </td>
                  <td className="hide-mobile">{s.identification || <span className="muted">—</span>}</td>
                  <td className="hide-mobile">{s.phone || <span className="muted">—</span>}</td>
                  <td>{s.is_active ? <span className="pill pill-paid"><span className="pill-dot" />Activo</span> : <span className="pill pill-cancelled"><span className="pill-dot" />Inactivo</span>}</td>
                  <td><SaiState s={s} /></td>
                  <td className="row-go"><IconEdit width={18} height={18} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {editing && (
        <SalesmanDialog salesman={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load() }} />
      )}
    </>
  )
}
