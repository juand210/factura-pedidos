import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { IconAlert } from './icons'

/**
 * Diálogo de confirmación.
 *   const [dialog, confirm] = useConfirm()
 *   if (await confirm({ title, text, confirmText, danger: true })) { ... }
 *   ... {dialog}
 */
export function useConfirm() {
  const [state, setState] = useState(null)
  const resolver = useRef(null)

  const confirm = useCallback(
    (opts) =>
      new Promise((resolve) => {
        resolver.current = resolve
        setState(opts)
      }),
    [],
  )

  const close = (value) => {
    resolver.current?.(value)
    resolver.current = null
    setState(null)
  }

  // Portal al body: queda por encima de la barra inferior y de cualquier contexto de apilamiento
  const dialog = state ? createPortal(<Dialog {...state} onClose={close} />, document.body) : null
  return [dialog, confirm]
}

function Dialog({ title, text, confirmText = 'Confirmar', danger, onClose }) {
  const btnRef = useRef(null)
  useEffect(() => {
    btnRef.current?.focus()
    const onKey = (e) => e.key === 'Escape' && onClose(false)
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose(false)}>
      <div className="modal" role="alertdialog" aria-modal="true" aria-labelledby="dlg-title">
        <span className={`modal-icon ${danger ? 'tone-rose' : 'tone-blue'}`}><IconAlert /></span>
        <h3 id="dlg-title">{title}</h3>
        {text && <p>{text}</p>}
        <div className="modal-actions">
          <button className="btn btn-soft" onClick={() => onClose(false)}>Cancelar</button>
          <button ref={btnRef} className={`btn ${danger ? 'btn-danger' : 'btn-primary'}`} onClick={() => onClose(true)}>
            {confirmText}
          </button>
        </div>
      </div>
    </div>
  )
}
