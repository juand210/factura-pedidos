import { useEffect, useState } from 'react'

/** true mientras la media query se cumpla (se actualiza al girar o redimensionar) */
export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const mql = window.matchMedia(query)
    const onChange = () => setMatches(mql.matches)
    onChange()
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [query])
  return matches
}

// Mismo corte que el CSS de celular (styles.css: max-width 900px)
export const MOBILE_QUERY = '(max-width: 900px)'
