import { useTheme } from '../theme'
import { IconMoon, IconSun } from './icons'

export default function ThemeToggle({ className = '' }) {
  const [theme, toggle] = useTheme()
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      className={`theme-toggle ${className}`}
      onClick={toggle}
      aria-label={dark ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
      title={dark ? 'Modo claro' : 'Modo oscuro'}
    >
      <span className={`tt-icon ${dark ? '' : 'on'}`}><IconSun width={18} height={18} /></span>
      <span className={`tt-icon ${dark ? 'on' : ''}`}><IconMoon width={18} height={18} /></span>
    </button>
  )
}
