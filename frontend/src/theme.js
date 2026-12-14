import { useEffect, useState } from 'react'

const KEY = 'facturas_theme'
const THEME_COLOR = { light: '#2563eb', dark: '#0b1020' }

function initialTheme() {
  const current = document.documentElement.dataset.theme
  if (current === 'light' || current === 'dark') return current
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

/** Tema claro / oscuro. Se guarda en el navegador; la primera vez sigue al sistema. */
export function useTheme() {
  const [theme, setTheme] = useState(initialTheme)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLOR[theme])
    try {
      localStorage.setItem(KEY, theme)
    } catch {
      /* almacenamiento no disponible: el tema solo dura esta visita */
    }
  }, [theme])

  const toggle = () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))
  return [theme, toggle]
}
