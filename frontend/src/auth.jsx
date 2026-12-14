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

  return <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)
