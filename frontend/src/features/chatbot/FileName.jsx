import { Paperclip } from 'lucide-react'

/** A long name loses its middle, not its ending: that says what kind of file it is. */
export function FileName({ name }) {
  const ending = Math.max(name.lastIndexOf('.'), name.length - 12, 0)
  return (
    <span className="opsmind-file" title={name}>
      <Paperclip size={14} aria-hidden="true" />
      <span className="sr-only">Attached file: </span>
      <span>{name.slice(0, ending)}</span>{name.slice(ending)}
    </span>
  )
}
