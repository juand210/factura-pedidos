import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, Navigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { IconAlert, IconBadge, IconCheck, IconEdit, IconPlus, IconSearch, IconTrash, IconUsers } from '../components/icons'
import { Avatar, EmptyState, PageHeader, SkeletonRows } from '../components/ui'
import { MOBILE_QUERY } from '../useMediaQuery'
import { ActivePill, SettingsTabs, Switch } from './Users'

const blank = { code: '', name: '', phone: '', identification: '', is_active: true }

/** Estado de sincronización del vendedor */
function SyncState({ s }) {
  if (s.sync_status === 'pending') {
    return s.sync_error
      ? <span className="pill pill-cancelled" title={s.sync_error}><span className="pill-dot" />Error al sincronizar</span>
      : <span className="pill pill-open"><span className="pill-dot" />{s.synced ? 'Cambio pendiente' : 'Pendiente de crear'}</span>
  }
  return <span className="pill pill-paid"><span className="pill-dot" />Sincronizado</span>
}

/** Alta / edición de un vendedor */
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
            <span>Código</span>
            <input type="number" inputMode="numeric" min={1} max={32767} value={f.code} onChange={(e) => set('code')(e.target.value)} disabled={editing} required />
          </label>
          <label className="field">
            <span>Identificación (NIT / cédula)</span>
            <input value={f.identification} onChange={(e) => set('identification')(e.target.value)} maxLength={30} />
          </label>
          <label className="field span-2">
            <span>Nombre</span>
            <input value={f.name} onChange={(e) => set('name')(e.target.value)} required maxLength={30}
              autoFocus={!window.matchMedia(MOBILE_QUERY).matches /* en celular abriría el teclado sobre el formulario */} />
            <small className="muted">Máximo 30 caracteres.</small>
          </label>
          <label className="field">
            <span>Teléfono</span>
            <input type="tel" value={f.phone} onChange={(e) => set('phone')(e.target.value)} maxLength={16} />
          </label>
          <div className="field switches" style={{ alignSelf: 'end' }}>
            <Switch checked={f.is_active} onChange={set('is_active')}>Activo</Switch>
          </div>
        </div>
        {editing && salesman.sync_error && (
          <div className="alert"><IconAlert width={18} height={18} /> <span>Último intento de sincronizar: {salesman.sync_error}</span></div>
        )}
        {error && <div className="alert"><IconAlert width={18} height={18} /> <span>{error}</span></div>}
        <div className="modal-actions">
          {editing && !salesman.synced && (
            <button type="button" className="btn btn-soft btn-remove" onClick={remove}><IconTrash width={18} height={18} /> Eliminar</button>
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
  const pending = (rows || []).filter((s) => s.sync_status === 'pending').length

  return (
    <>
      <PageHeader
        title="Vendedores"
        subtitle="Los que se crean o cambian aquí los sincroniza el migrador en su siguiente ciclo"
        actions={<>
          <Link className="btn btn-soft only-desktop" to="/settings/users"><IconUsers width={18} height={18} /> Usuarios</Link>
          <button className="btn btn-primary" onClick={() => setEditing({})}><IconPlus width={18} height={18} /> Nuevo vendedor</button>
        </>}
      />
      <SettingsTabs />
      {error && <div className="alert"><IconAlert width={18} height={18} /> {error}</div>}
      {pending > 0 && (
        <div className="alert alert-warn">
          <IconAlert width={18} height={18} />
          <span>{pending} {pending === 1 ? 'vendedor pendiente' : 'vendedores pendientes'} de sincronizar. Se sincronizan cuando el migrador
            ejecute su ciclo con la sincronización de vendedores activa.</span>
        </div>
      )}

      <section className="toolbar">
        <div className="search">
          <IconSearch width={18} height={18} />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Código, nombre o NIT" aria-label="Buscar vendedor" />
        </div>
        <Switch checked={showInactive} onChange={setShowInactive}>Ver inactivos</Switch>
      </section>

      <section className="panel">
        {!rows ? (
          <SkeletonRows />
        ) : visible.length === 0 ? (
          <EmptyState icon={<IconBadge width={26} height={26} />} title="Sin vendedores"
            text={rows.length ? 'Ningún vendedor coincide con la búsqueda' : 'Los trae el migrador, o créelos aquí'} />
        ) : (
          <>
          <table className="dt dt-wrap only-desktop">
            <thead>
              <tr><th>Vendedor</th><th>Identificación</th><th>Teléfono</th><th>Estado</th><th>Sincronización</th><th aria-label="Editar" /></tr>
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
                  <td>{s.identification || <span className="muted">—</span>}</td>
                  <td>{s.phone || <span className="muted">—</span>}</td>
                  <td><ActivePill active={s.is_active} /></td>
                  <td><SyncState s={s} /></td>
                  <td className="row-go"><IconEdit width={18} height={18} /></td>
                </tr>
              ))}
            </tbody>
          </table>

          <ul className="m-list only-mobile">
            {visible.map((s) => (
              <li key={s.code}>
                <button type="button" className={`m-card m-edit ${s.is_active ? '' : 'is-off'}`} onClick={() => setEditing(s)} aria-label={`Editar vendedor ${s.code}`}>
                  <div className="m-top">
                    <div className="party">
                      <Avatar name={s.name} size="sm" />
                      <div>
                        <strong>{s.name}</strong>
                        <span>Código {s.code}</span>
                      </div>
                    </div>
                    <ActivePill active={s.is_active} />
                  </div>
                  {(s.identification || s.phone) && (
                    <dl className="m-facts">
                      <div><dt>Identificación</dt><dd>{s.identification || '—'}</dd></div>
                      <div><dt>Teléfono</dt><dd>{s.phone || '—'}</dd></div>
                    </dl>
                  )}
                  {s.sync_status === 'pending' && <div className="m-sync"><SyncState s={s} />{s.sync_error && <small>{s.sync_error}</small>}</div>}
                </button>
              </li>
            ))}
          </ul>
          </>
        )}
      </section>

      {editing && (
        <SalesmanDialog salesman={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load() }} />
      )}
    </>
  )
}
