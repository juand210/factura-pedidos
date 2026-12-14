import { useTenant } from '../tenant'

/** Indica si la empresa es de demostración o de producción */
export default function EnvBadge() {
  const tenant = useTenant()
  if (!tenant) return null
  return (
    <span className={`env-badge ${tenant.is_demo ? 'env-test' : 'env-prod'}`}>
      <span className="dot" />
      {tenant.is_demo ? 'Demostración' : 'Producción'}
    </span>
  )
}
