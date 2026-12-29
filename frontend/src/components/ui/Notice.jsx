import { X } from 'lucide-react'

const tones = {
  success: 'border-emerald-400/35 bg-emerald-400/8 text-emerald-200',
  error: 'border-rose-400/40 bg-rose-400/8 text-rose-200',
  warning: 'border-amber-400/40 bg-amber-400/8 text-amber-200',
  info: 'border-cyan-400/35 bg-cyan-400/8 text-cyan-200',
}

/**
 * What came of an action. Screen readers hear an error at once and everything else when they are idle.
 * With `onClose` it stays in view above a long page until it is dismissed.
 */
export function Notice({ tone = 'info', className = '', onClose, children }) {
  const look = `notice block rounded-md border p-3 text-sm wrap-anywhere ${tones[tone]} ${onClose ? 'notice-floating' : ''} ${className}`.trim()
  const content = onClose
    ? <><span>{children}</span><button type="button" aria-label="Dismiss" onClick={onClose}><X size={16} aria-hidden="true" /></button></>
    : children
  return tone === 'error'
    ? <p role="alert" className={look}>{content}</p>
    : <output className={look}>{content}</output>
}
