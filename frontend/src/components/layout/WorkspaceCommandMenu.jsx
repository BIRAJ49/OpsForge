import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, CornerDownLeft, Search, X } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { closeOutside } from '../ui/closeOutside'

const shortcutLabel = navigator.userAgent.includes('Mac') ? '⌘K' : 'Ctrl K'

export function WorkspaceCommandMenu({ items }) {
  const dialog = useRef(null)
  const search = useRef(null)
  const id = useId()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [open, setOpen] = useState(false)
  const matches = items.filter((item) => (item.name + ' ' + (item.group || '') + ' ' + item.path).toLowerCase().includes(query.trim().toLowerCase()))
  const selected = matches.length ? Math.min(active, matches.length - 1) : -1

  // With the shortcut the menu is simply there. An animation would hold up the typing.
  const openMenu = useCallback((instantly) => {
    if (!dialog.current || dialog.current.open) return
    dialog.current.toggleAttribute('data-instant', instantly)
    setQuery('')
    setActive(0)
    dialog.current.showModal()
    setOpen(true)
    search.current?.focus()
  }, [])

  useEffect(() => {
    function shortcut(event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        if (dialog.current?.open) dialog.current.close()
        else openMenu(true)
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [openMenu])

  function choose(item) {
    if (!item) return
    dialog.current?.close()
    setOpen(false)
    void navigate(item.path)
  }

  function onKeyDown(event) {
    if (!matches.length) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((selected + (event.key === 'ArrowDown' ? 1 : -1) + matches.length) % matches.length)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      choose(matches[selected])
    }
  }

  useEffect(() => {
    if (open && selected >= 0) document.getElementById(id + '-item-' + selected)?.scrollIntoView?.({ block: 'nearest' })
  }, [open, selected, id])

  return (
    <>
      <button className="workspace-command-trigger" type="button" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K" onClick={() => openMenu(false)}>
        <Search size={17} aria-hidden="true" /><span className="max-[72rem]:sr-only">Search workspace</span><kbd aria-hidden="true">{shortcutLabel}</kbd>
      </button>
      <dialog ref={dialog} className="workspace-command" aria-label="Search workspace" onClose={() => setOpen(false)} {...closeOutside()}>
        <div className="workspace-command-search">
          <Search size={21} aria-hidden="true" />
          <input ref={search} role="combobox" aria-label="Find a page or action" aria-autocomplete="list" aria-expanded={open} aria-controls={id} aria-activedescendant={selected >= 0 ? id + '-item-' + selected : undefined} value={query} onChange={(event) => { setQuery(event.target.value); setActive(0) }} onKeyDown={onKeyDown} placeholder="Find a page or action…" />
          <button type="button" className="workspace-command-close" aria-label="Close search" onClick={() => dialog.current?.close()}><X size={19} aria-hidden="true" /></button>
        </div>
        <div className="workspace-command-results custom-scrollbar" id={id} role="listbox" aria-label="Workspace destinations">
          {matches.map((item, index) => (
            <button type="button" tabIndex={-1} id={id + '-item-' + index} key={item.path} role="option" aria-selected={selected === index} onClick={() => choose(item)} onPointerMove={() => setActive(index)}>
              <item.icon size={18} strokeWidth={1.8} aria-hidden="true" /><span><strong>{item.name}</strong><small>{item.group}</small></span>{selected === index && <CornerDownLeft size={16} aria-hidden="true" />}
            </button>
          ))}
        </div>
        {!matches.length && <p className="workspace-command-empty">No matching pages</p>}
        <div className="workspace-command-footer"><span><ArrowUp size={13} /><ArrowDown size={13} /> Navigate</span><span><CornerDownLeft size={14} /> Open</span><span><kbd>Esc</kbd> Close</span></div>
      </dialog>
    </>
  )
}
