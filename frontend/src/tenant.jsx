import { createContext, useContext, useEffect, useState } from 'react'
import { api } from './api'
import ThemeToggle from './components/ThemeToggle'
import { IconAlert, IconArrowRight, IconBox, Logo } from './components/icons'
import './pages/login.css'

const LAST_KEY = 'facturas_last_tenant'
const CODE_RE = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/
// Rutas que no son código de empresa (enlaces viejos sin empresa: /login, /invoices…)
const RESERVED = new Set(['api', 'admin', 'assets', 'login', 'docs', 'static', 'invoices', 'orders', 'settings', 'health'])

/** Empresa del primer segmento de la URL (/fragancias/invoices -> fragancias), o null. */
export function tenantFromPath(pathname) {
  const first = decodeURIComponent(pathname.split('/')[1] || '').toLowerCase()
  return CODE_RE.test(first) && !RESERVED.has(first) ? first : null
}

function lastTenant() {
  try {
    return localStorage.getItem(LAST_KEY) || ''
  } catch {
    return ''
  }
}

function rememberTenant(code) {
  try {
    localStorage.setItem(LAST_KEY, code)
  } catch {
    /* sin almacenamiento */
  }
}

const TenantContext = createContext(null)
export const useTenant = () => useContext(TenantContext)

function Screen({ children }) {
  return (
    <div className="auth auth-solo">
      <main className="auth-main">
        <div className="auth-top"><ThemeToggle /></div>
        <div className="auth-card">{children}</div>
      </main>
    </div>
  )
}

/** Carga la empresa de la URL; si no existe o está inactiva muestra un aviso. */
export function TenantGate({ code, children }) {
  const [state, setState] = useState({ loading: true })

  useEffect(() => {
    api(`/tenants/${encodeURIComponent(code)}`)
      .then((tenant) => {
        rememberTenant(tenant.code)
        document.title = `${tenant.company_name || tenant.name} · Facturación`
        setState({ tenant })
      })
      .catch((err) => setState({ error: err.message === 'Failed to fetch' ? 'No se pudo conectar con el servidor' : err.message }))
  }, [code])

  if (state.loading) return <div className="center muted">Cargando…</div>
  if (state.error) {
    return (
      <Screen>
        <div className="card-head">
          <span className="card-logo"><Logo size={48} /></span>
          <h2>Empresa no encontrada</h2>
          <p>
            No existe una empresa activa con el código <b>{code}</b>.
          </p>
        </div>
        <a className="auth-submit" href="/?elegir=1">
          Elegir empresa <IconArrowRight width={18} height={18} />
        </a>
      </Screen>
    )
  }
  return <TenantContext.Provider value={state.tenant}>{children}</TenantContext.Provider>
}

/** Raíz del sitio: pide el código de la empresa (o lleva a la última usada). */
export function TenantPicker() {
  const params = new URLSearchParams(window.location.search)
  const last = lastTenant()
  const [code, setCode] = useState(last)
  const [error, setError] = useState('')

  useEffect(() => {
    // Enlaces viejos o raíz: si ya se usó una empresa, se va directo a ella
    if (last && !params.has('elegir')) window.location.replace(`/${last}${window.location.pathname === '/' ? '' : window.location.pathname}`)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  if (last && !params.has('elegir')) return <div className="center muted">Cargando…</div>

  const submit = (e) => {
    e.preventDefault()
    const c = code.trim().toLowerCase()
    if (!tenantFromPath(`/${c}`)) {
      setError('Código inválido: use letras minúsculas, números y guiones')
      return
    }
    window.location.assign(`/${c}/login`)
  }

  return (
    <Screen>
      <div className="card-head">
        <span className="card-logo"><Logo size={48} /></span>
        <h2>¿A qué empresa vas a ingresar?</h2>
        <p>Escribe el código de tu empresa. Lo encuentras en el enlace que te compartieron.</p>
      </div>
      <form onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="tenant">Código de la empresa</label>
          <div className="input-wrap">
            <IconBox className="input-icon" />
            <input
              id="tenant"
              value={code}
              onChange={(e) => { setCode(e.target.value); setError('') }}
              placeholder="ej. fragancias"
              autoCapitalize="none"
              autoComplete="organization"
              spellCheck={false}
              autoFocus
            />
          </div>
        </div>
        {error && (
          <div className="auth-error" role="alert">
            <IconAlert width={18} height={18} />
            <span>{error}</span>
          </div>
        )}
        <button className="auth-submit" disabled={!code.trim()}>
          Continuar <IconArrowRight width={18} height={18} />
        </button>
      </form>
    </Screen>
  )
}
