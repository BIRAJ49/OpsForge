import { useEffect, useId, useRef } from 'react'
import { X } from 'lucide-react'
import { Button } from './Button'

export function Modal({ open, title, description, action, children, onClose, drawer = false }) {
  const dialog = useRef(null)
  const titleId = useId()

  useEffect(() => {
    const current = dialog.current
    if (open && !current.open) current.showModal()
    if (!open && current.open) current.close()
    return () => {
      if (current.open) current.close()
    }
  }, [open])

  function cancel(event) {
    event.preventDefault()
    onClose()
  }

  return (
    <dialog
      ref={dialog}
      onCancel={cancel}
      aria-labelledby={titleId}
      className={`forge-dialog ${drawer ? 'forge-dialog-drawer' : 'forge-dialog-centered'}`}
    >
      {open && (
        <div className="forge-dialog-layout">
          <div className="flex shrink-0 items-center justify-between gap-3 border-b border-slate-800 px-5 py-3">
            <div className="min-w-0">
              <h2 id={titleId} className="page-section-title">{title}</h2>
              {description && <p className="mt-1 break-all font-mono text-xs text-slate-400">{description}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {action}
              <Button size="icon" variant="ghost" type="button" onClick={onClose} autoFocus aria-label="Close dialog" icon={X} />
            </div>
          </div>
          <div className="custom-scrollbar min-h-0 overflow-y-auto p-5">{children}</div>
        </div>
      )}
    </dialog>
  )
}
