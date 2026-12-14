const BASE = import.meta.env.VITE_API_URL || '/api'

// Empresa actual (primer segmento de la URL: /<empresa>/invoices). Cada empresa guarda su propio token,
// así se pueden tener dos empresas abiertas en pestañas distintas.
let tenant = null
const tokenKey = () => `facturas_token:${tenant}`

export function setTenant(code) {
  tenant = code
}

export function getTenant() {
  return tenant
}

export function getToken() {
  if (!tenant) return null
  try {
    const token = localStorage.getItem(tokenKey())
    if (!token) return null
    // Descarta el token si ya expiró (el backend igual lo valida)
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    if (payload.exp && payload.exp * 1000 < Date.now()) {
      localStorage.removeItem(tokenKey())
      return null
    }
    return token
  } catch {
    return null
  }
}

export function setToken(token) {
  localStorage.setItem(tokenKey(), token)
}

export function clearToken() {
  localStorage.removeItem(tokenKey())
}

function formatError(data, status) {
  const detail = data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((e) => {
        const field = (e.loc || []).filter((p) => p !== 'body').join(' › ')
        return field ? `${field}: ${e.msg}` : e.msg
      })
      .join('\n')
  }
  return `Error ${status}`
}

export async function api(path, { method = 'GET', body, form, params } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`

  let payload
  if (form) {
    payload = new URLSearchParams(form)
    headers['Content-Type'] = 'application/x-www-form-urlencoded'
  } else if (body !== undefined) {
    payload = JSON.stringify(body)
    headers['Content-Type'] = 'application/json'
  }

  let url = BASE + path
  if (params) {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''),
    ).toString()
    if (qs) url += `?${qs}`
  }

  const res = await fetch(url, { method, headers, body: payload })
  const data = res.status === 204 ? null : await res.json().catch(() => null)

  if (res.status === 401 && path !== '/auth/login') {
    clearToken()
    window.dispatchEvent(new Event('auth:logout'))
  }
  if (!res.ok) throw new Error(formatError(data, res.status))
  return data
}
