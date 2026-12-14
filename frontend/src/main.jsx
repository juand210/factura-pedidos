import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { setTenant } from './api'
import { AuthProvider } from './auth'
import { TenantGate, TenantPicker, tenantFromPath } from './tenant'
import './styles.css'

// La empresa es el primer segmento de la URL (/fragancias/invoices). Toda la app corre bajo
// ese prefijo (basename), así los enlaces internos (/invoices, /login) no cambian.
const tenant = tenantFromPath(window.location.pathname)
if (tenant) setTenant(tenant)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {tenant ? (
      <BrowserRouter basename={`/${window.location.pathname.split('/')[1]}`}>
        <TenantGate code={tenant}>
          <AuthProvider>
            <App />
          </AuthProvider>
        </TenantGate>
      </BrowserRouter>
    ) : (
      <TenantPicker />
    )}
  </StrictMode>,
)
