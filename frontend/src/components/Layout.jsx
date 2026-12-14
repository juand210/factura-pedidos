import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth'
import CompanyBrand from './CompanyBrand'
import EnvBadge from './EnvBadge'
import ThemeToggle from './ThemeToggle'
import { Avatar } from './ui'
import { IconBadge, IconCart, IconInvoice, IconLogout, IconPlus, IconSettings, IconUsers } from './icons'

const NAV = [
  { to: '/orders', label: 'Pedidos', icon: IconCart },
  { to: '/invoices', label: 'Facturas', icon: IconInvoice },
]
const ADMIN_NAV = [
  { to: '/settings/users', label: 'Usuarios', icon: IconUsers },
  { to: '/settings/salesmen', label: 'Vendedores', icon: IconBadge },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const { pathname } = useLocation()
  const name = user?.full_name || user?.username || ''
  // El listado se marca activo también en el detalle, no en "nuevo"
  const sectionActive = (to) => pathname.startsWith(to) && pathname !== `${to}/new`
  const navClass = (item) => () => 'nav-link' + (sectionActive(item.to) ? ' active' : '')
  // En pedidos el botón principal crea un pedido; en el resto, una factura
  const inOrders = pathname.startsWith('/orders')
  const cta = inOrders ? { to: '/orders/new', label: 'Nuevo pedido' } : { to: '/invoices/new', label: 'Nueva factura' }

  return (
    <div className="shell">
      {/* ── Barra lateral (escritorio) ── */}
      <aside className="sidebar">
        <div className="sb-brand">
          <CompanyBrand size={36} />
        </div>

        <NavLink to={cta.to} className="btn btn-primary btn-block sb-cta">
          <IconPlus width={18} height={18} /> {cta.label}
        </NavLink>

        <nav className="sb-nav">
          <span className="sb-label">Menú</span>
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={navClass(item)}>
              <item.icon width={19} height={19} />
              {item.label}
            </NavLink>
          ))}
          {user?.is_admin && (
            <>
              <span className="sb-label">Configuración</span>
              {ADMIN_NAV.map((item) => (
                <NavLink key={item.to} to={item.to} className={navClass(item)}>
                  <item.icon width={19} height={19} />
                  {item.label}
                </NavLink>
              ))}
            </>
          )}
        </nav>

        <div className="sb-foot">
          <div className="sb-row">
            <EnvBadge />
            <ThemeToggle />
          </div>
          <div className="sb-user">
            <Avatar name={name} />
            <div className="sb-user-text">
              <strong>{name}</strong>
              <span>{user?.is_admin ? 'Administrador' : 'Usuario'}</span>
            </div>
            <button className="btn btn-ghost btn-icon" onClick={logout} title="Cerrar sesión" aria-label="Cerrar sesión">
              <IconLogout width={18} height={18} />
            </button>
          </div>
        </div>
      </aside>

      {/* ── Barra superior (celular) ── */}
      <header className="appbar">
        <div className="appbar-brand">
          <CompanyBrand size={30} compact />
        </div>
        <div className="appbar-actions">
          <EnvBadge />
          <ThemeToggle />
        </div>
      </header>

      <main className="main">
        <div className="main-inner">
          <Outlet />
        </div>
      </main>

      {/* ── Barra de pestañas (celular) ── */}
      <nav className="tabbar">
        <NavLink to="/orders" className={navClass(NAV[0])}>
          <IconCart width={22} height={22} />
          <span>Pedidos</span>
        </NavLink>
        <NavLink to="/invoices" className={navClass(NAV[1])}>
          <IconInvoice width={22} height={22} />
          <span>Facturas</span>
        </NavLink>
        <NavLink to={cta.to} className="tab-fab" aria-label={cta.label}>
          <IconPlus width={26} height={26} />
        </NavLink>
        {user?.is_admin ? (
          <NavLink to="/settings/users" className={() => 'nav-link' + (pathname.startsWith('/settings') ? ' active' : '')}>
            <IconSettings width={22} height={22} />
            <span>Ajustes</span>
          </NavLink>
        ) : <span />}
        <button type="button" className="nav-link" onClick={logout}>
          <IconLogout width={22} height={22} />
          <span>Salir</span>
        </button>
      </nav>
    </div>
  )
}
