import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, clearToken, getTenant, getToken, setToken } from './api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(!!getToken())

  const logout = useCallback(() => {
    clearToken()
    setUser(null)
  }, [])

  useEffect(() => {
    if (getToken()) {
      api('/auth/me')
        .then(setUser)
        .catch(() => logout())
        .finally(() => setLoading(false))
    }
    window.addEventListener('auth:logout', logout)
    return () => window.removeEventListener('auth:logout', logout)
  }, [logout])

  const login = async (username, password) => {
    const { access_token } = await api('/auth/login', { method: 'POST', form: { username, password, tenant: getTenant() } })
    setToken(access_token)
    setUser(await api('/auth/me'))
  }

  // Vuelve a leer el usuario: su bodega, lista de precios o usuario de facturación pudieron cambiar en Usuarios
  const refresh = useCallback(() => api('/auth/me').then(setUser).catch(() => {}), [])

  return <AuthContext.Provider value={{ user, loading, login, logout, refresh }}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

/** Usuario en sesión con su configuración al día (se vuelve a leer al abrir el formulario) */
export function useFreshUser() {
  const { user, refresh } = useAuth()
  useEffect(() => { refresh() }, [refresh])
  return user
}
