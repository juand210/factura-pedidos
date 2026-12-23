import { useEffect, useRef, useState } from 'react'

/**
 * Buscador con lista desplegable.
 * fetcher(texto) -> Promise<array>; renderOption(obj) -> texto a mostrar.
 * renderRow(obj) -> fila con columnas para la lista (p.ej. bodega y disponible); head = sus títulos.
 */
export default function SearchSelect({ value, onChange, fetcher, renderOption, renderRow, head, placeholder, disabled }) {
  const [text, setText] = useState('')
  const [options, setOptions] = useState([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [loading, setLoading] = useState(false)
  const boxRef = useRef(null)
  const reqId = useRef(0)

  useEffect(() => {
    setText(value ? renderOption(value) : '')
  }, [value]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return
    setLoading(true)
    const id = ++reqId.current
    const t = setTimeout(() => {
      fetcher(text && value && text === renderOption(value) ? '' : text)
        .then((rows) => {
          if (id !== reqId.current) return // respuesta vieja: ya se escribió otra búsqueda
          setOptions(rows)
          setActive(0)
        })
        .catch(() => id === reqId.current && setOptions([]))
        .finally(() => id === reqId.current && setLoading(false))
    }, 250)
    return () => clearTimeout(t)
  }, [text, open]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onClick = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) {
        setOpen(false)
        setText(value ? renderOption(value) : '')
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [value]) // eslint-disable-line react-hooks/exhaustive-deps

  const select = (opt) => {
    onChange(opt)
    setText(renderOption(opt))
    setOpen(false)
  }

  const onKeyDown = (e) => {
    if (!open) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(a + 1, options.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(a - 1, 0))
    } else if (e.key === 'Enter' && loading) {
      // Enter antes de que lleguen los resultados: busca ya y toma el primero,
      // aunque el usuario pase de inmediato a otro campo
      e.preventDefault()
      reqId.current++
      fetcher(text).then((rows) => rows.length && select(rows[0])).catch(() => {})
    } else if (e.key === 'Enter' && options[active]) {
      e.preventDefault()
      select(options[active])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  return (
    <div className="search-select" ref={boxRef}>
      <input
        value={text}
        placeholder={placeholder}
        disabled={disabled}
        onFocus={(e) => {
          setOpen(true)
          e.target.select()
        }}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
        }}
        onKeyDown={onKeyDown}
        onBlur={(e) => {
          // Cierra la lista al pasar a otro campo con Tab
          if (!boxRef.current?.contains(e.relatedTarget)) {
            setOpen(false)
            setText(value ? renderOption(value) : '')
          }
        }}
      />
      {open && (
        <ul className={`options ${renderRow ? 'options-table' : ''}`}>
          {head && options.length > 0 && <li className="opt-head" onMouseDown={(e) => e.preventDefault()}>{head}</li>}
          {loading && options.length === 0 && <li className="muted">Buscando…</li>}
          {!loading && options.length === 0 && <li className="muted">Sin resultados</li>}
          {options.map((o, i) => (
            <li
              key={o.key ?? o.id}
              className={i === active ? 'active' : ''}
              onMouseDown={(e) => {
                e.preventDefault()
                select(o)
              }}
            >
              {renderRow ? renderRow(o) : <span className="opt-text">{renderOption(o)}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
