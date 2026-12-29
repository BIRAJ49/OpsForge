import { useEffect, useId, useRef } from 'react'
import { X } from 'lucide-react'
import { Button } from './Button'
import { closeOutside } from './closeOutside'

/* A form starts at its first field. On a phone that would open the keyboard over it. */
function startWriting(dialog) {
  if (!window.matchMedia('(hover: hover)').matches) return
  dialog.querySelector('form :is(input, select, textarea):not(:disabled)')?.focus()
}

/** `drawer` is for things to look at, at the side of the page. Forms open in the middle. */
export function Modal({ open, title, description, action, children, onClose, drawer = false }) {
  const dialog = useRef(null)
  const titleId = useId()

  useEffect(() => {
    const current = dialog.current
    if (open && !current.open) {
      current.showModal()
      startWriting(current)
    }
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
      {...(drawer && closeOutside())}
      aria-labelledby={titleId}
      className={`forge-dialog ${drawer ? 'forge-dialog-drawer' : 'forge-dialog-centered'}`}
    >
      {open && (
        <div className="forge-dialog-layout">
          <div className={`flex shrink-0 justify-between gap-3 border-b border-slate-800 px-5 py-3 ${description ? 'items-start' : 'items-center'}`}>
            <div className="min-w-0">
              <h2 id={titleId} className="page-section-title">{title}</h2>
              {description && <p className="mt-1 wrap-anywhere font-mono text-[.8125rem] text-slate-400">{description}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {action}
              <Button size="icon" variant="ghost" type="button" onClick={onClose} autoFocus aria-label="Close dialog" icon={X} />
            </div>
          </div>
          <div className="custom-scrollbar min-h-0 overflow-y-auto overscroll-contain p-5">{children}</div>
        </div>
      )}
    </dialog>
  )
}
