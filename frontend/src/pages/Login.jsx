import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { getTenant } from '../api'
import { useAuth } from '../auth'
import { useTenant } from '../tenant'
import EnvBadge from '../components/EnvBadge'
import ThemeToggle from '../components/ThemeToggle'
import {
  IconAlert,
  IconArrowRight,
  IconCheck,
  IconEye,
  IconEyeOff,
  IconInvoice,
  IconLock,
  IconShield,
  IconUser,
  IconWallet,
  Logo,
} from '../components/icons'
import './login.css'

// El usuario recordado es por empresa
const rememberKey = () => `facturas_last_user:${getTenant()}`

function readRemembered() {
  try {
    return localStorage.getItem(rememberKey()) || ''
  } catch {
    return ''
  }
}

function HeroPreview() {
  // Tarjetas ilustrativas del panel de marca (no son datos reales)
  return (
    <div className="hero-preview" aria-hidden="true">
      <div className="glass card-invoice">
        <div className="ci-head">
          <span className="ci-icon"><IconInvoice width={18} height={18} /></span>
          <div>
            <strong>FV-000128</strong>
            <small>Comercializadora Andina</small>
          </div>
          <span className="ci-pill">Pagada</span>
        </div>
        <div className="ci-lines">
          <div><span /><b /></div>
          <div><span /><b /></div>
          <div><span className="short" /><b /></div>
        </div>
        <div className="ci-total">
          <small>Total</small>
          <strong>$ 2.380.000</strong>
        </div>
      </div>
      <div className="glass card-stats">
        <small>Recaudo del mes</small>
        <strong>$ 12,4 M</strong>
        <div className="bars">
          {[38, 52, 45, 66, 58, 80, 72].map((h, i) => (
            <span key={i} style={{ height: `${h}%` }} />
          ))}
        </div>
        <em>▲ 18% vs. mes anterior</em>
      </div>
    </div>
  )
}

export default function Login() {
  const { user, login } = useAuth()
  const tenant = useTenant()
  // Marca de la empresa (datos de SAI y logo del administrador); sin ellos, lo genérico
  const companyName = tenant?.company_name || 'App Facturas'
  const companySub = tenant?.city || ''  // sin NIT en el login
  const navigate = useNavigate()
  const location = useLocation()

  const remembered = readRemembered()
  const [username, setUsername] = useState(remembered)
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(!!remembered)
  const [showPw, setShowPw] = useState(false)
  const [capsLock, setCapsLock] = useState(false)
  const [error, setError] = useState('')
  const [errorKey, setErrorKey] = useState(0)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const name = username.trim()
      await login(name, password)
      try {
        if (remember) localStorage.setItem(rememberKey(), name)
        else localStorage.removeItem(rememberKey())
      } catch {
        /* sin almacenamiento: no se recuerda el usuario */
      }
      navigate(location.state?.from?.pathname || '/', { replace: true })
    } catch (err) {
      setError(err.message === 'Failed to fetch' ? 'No se pudo conectar con el servidor' : err.message)
      setErrorKey((k) => k + 1)
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  const onPwKey = (e) => setCapsLock(e.getModifierState?.('CapsLock') ?? false)

  return (
    <div className="auth">
      <aside className="auth-hero">
        <div className="blob b1" />
        <div className="blob b2" />
        <div className="blob b3" />
        <div className="hero-grid" />

        <div className="hero-inner">
          <div className="brand-row">
            {tenant?.logo
              ? <img className="brand-logo-login" src={tenant.logo} alt={`Logo de ${companyName}`} />
              : <Logo size={42} />}
            <div className="brand-text">
              <strong>{companyName}</strong>
              <span>{companySub || 'Gestión de facturación'}</span>
            </div>
          </div>

          <div className="hero-copy">
            <span className="eyebrow">Pedidos · Facturación · Cartera</span>
            <h1>
              Factura, cobra y controla tus pagos <span className="grad">en un solo lugar.</span>
            </h1>
            <p>Crea pedidos y facturas en segundos y conoce la cartera de cada cliente directo de SAI.</p>
          </div>

          <HeroPreview />

          <ul className="hero-features">
            <li><span><IconInvoice width={18} height={18} /></span>Facturas con cálculo automático de IVA y descuentos</li>
            <li><span><IconWallet width={18} height={18} /></span>Saldos y cartera sincronizados con SAI</li>
            <li><span><IconShield width={18} height={18} /></span>Acceso seguro con token y bloqueo por intentos</li>
          </ul>
        </div>

        <footer className="hero-foot">© {new Date().getFullYear()} {companyName}{tenant?.company_name ? ' · App Facturas' : ''}</footer>
      </aside>

      <main className="auth-main">
        <div className="auth-top">
          <EnvBadge />
          <ThemeToggle />
        </div>

        <div className="auth-card">
          <div className="card-head">
            {tenant?.logo
              ? <img className="card-logo-img" src={tenant.logo} alt={`Logo de ${companyName}`} />
              : <span className="card-logo"><Logo size={48} /></span>}
            <h2>{tenant?.company_name || tenant?.name || 'Bienvenido de nuevo'}</h2>
            {companySub && <p className="card-sub">{companySub}</p>}
            <p>Ingresa tus credenciales para continuar</p>
          </div>

          <form onSubmit={submit} noValidate>
            <div className="field">
              <label htmlFor="username">Usuario</label>
              <div className="input-wrap">
                <IconUser className="input-icon" />
                <input
                  id="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Tu usuario"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  autoFocus={!remembered}
                  required
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="password">Contraseña</label>
              <div className="input-wrap">
                <IconLock className="input-icon" />
                <input
                  id="password"
                  type={showPw ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  onKeyUp={onPwKey}
                  onKeyDown={onPwKey}
                  placeholder="••••••••"
                  autoComplete="current-password"
                  autoFocus={!!remembered}
                  required
                />
                <button
                  type="button"
                  className="pw-toggle"
                  onClick={() => setShowPw((s) => !s)}
                  aria-label={showPw ? 'Ocultar contraseña' : 'Mostrar contraseña'}
                >
                  {showPw ? <IconEyeOff width={19} height={19} /> : <IconEye width={19} height={19} />}
                </button>
              </div>
              {capsLock && <span className="hint-warn">Bloq Mayús está activado</span>}
            </div>

            <label className="remember">
              <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
              <span className="check"><IconCheck width={14} height={14} /></span>
              Recordar mi usuario
            </label>

            {error && (
              <div className="auth-error" key={errorKey} role="alert">
                <IconAlert width={18} height={18} />
                <span>{error}</span>
              </div>
            )}

            <button className="auth-submit" disabled={busy || !username.trim() || !password}>
              {busy ? (
                <>
                  <span className="spinner" /> Ingresando…
                </>
              ) : (
                <>
                  Ingresar <IconArrowRight width={18} height={18} />
                </>
              )}
            </button>
          </form>

          <p className="auth-help">¿Olvidaste tu contraseña? Pídele al administrador que la restablezca.</p>
          <p className="auth-help auth-switch">
            ¿No es tu empresa? <a href="/?elegir=1">Cambiar de empresa</a>
          </p>
        </div>
      </main>
    </div>
  )
}
