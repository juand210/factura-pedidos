import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { useTenant } from '../tenant'
import { Logo } from './icons'

const EVENT = 'company-updated'
const MAX_SIDE = 256 // el logo se guarda reducido (px del lado mayor)

/** Datos de la empresa (los trae el migrador) y logo (lo sube el administrador) */
export function useCompany() {
  const [company, setCompany] = useState(null)
  useEffect(() => {
    const load = () => api('/company').then(setCompany).catch(() => setCompany({}))
    load()
    window.addEventListener(EVENT, load)
    return () => window.removeEventListener(EVENT, load)
  }, [])
  return company
}

// Imagen -> PNG reducido como data URL (pesa poco y se ve nítido en el menú)
function toDataUrl(file) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    const url = URL.createObjectURL(file)
    img.onload = () => {
      const scale = Math.min(1, MAX_SIDE / Math.max(img.width, img.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(img.width * scale))
      canvas.height = Math.max(1, Math.round(img.height * scale))
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height)
      URL.revokeObjectURL(url)
      resolve(canvas.toDataURL('image/png'))
    }
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('No se pudo leer la imagen')) }
    img.src = url
  })
}

/** Logo + nombre de la empresa. Solo el administrador cambia o quita el logo (clic en el logo). */
export default function CompanyBrand({ size = 36, compact = false }) {
  const { user } = useAuth()
  const tenant = useTenant()
  const company = useCompany()
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
  const admin = !!user?.is_admin
  const name = company?.name || tenant?.name || 'App Facturas'
  const sub = [company?.nit && `NIT ${company.nit}`, company?.city].filter(Boolean).join(' · ') || tenant?.name || ''

  const save = async (logo) => {
    setBusy(true)
    try {
      await api('/company/logo', { method: 'PUT', body: { logo } })
      window.dispatchEvent(new Event(EVENT))
    } catch (e) {
      alert(e.message)
    } finally {
      setBusy(false)
    }
  }
  const pick = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (!file.type.startsWith('image/')) return alert('Elige una imagen (PNG, JPG, WEBP o GIF)')
    try {
      await save(await toDataUrl(file))
    } catch (err) {
      alert(err.message)
    }
  }

  const img = company?.logo
    ? <img src={company.logo} alt={`Logo de ${name}`} className="brand-logo-img" style={{ width: size, height: size }} />
    : <Logo size={size} />

  return (
    <div className={`company-brand ${compact ? 'compact' : ''}`}>
      {admin ? (
        <span className="brand-logo-wrap">
          <button type="button" className="brand-logo-btn" onClick={() => input.current?.click()} disabled={busy}
            title={company?.logo ? 'Cambiar el logo de la empresa' : 'Subir el logo de la empresa'}>
            {img}
            <span className="brand-logo-edit" aria-hidden>✎</span>
          </button>
          {company?.logo && !compact && (
            <button type="button" className="brand-logo-del" onClick={() => confirm('¿Quitar el logo de la empresa?') && save(null)}
              title="Quitar el logo" aria-label="Quitar el logo" disabled={busy}>×</button>
          )}
          <input ref={input} type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden onChange={pick} />
        </span>
      ) : img}
      <div className="brand-text">
        <strong title={name}>{name}</strong>
        {!compact && sub && <span title={sub}>{sub}</span>}
      </div>
    </div>
  )
}
