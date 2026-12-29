import { Fragment } from 'react'

/** The path of a file. A long one breaks after a folder, not in the middle of a name. */
export function Path({ children }) {
  const parts = children.split('/')
  return parts.map((part, index) => (
    <Fragment key={parts.slice(0, index + 1).join('/')}>{index > 0 && <>/<wbr /></>}{part}</Fragment>
  ))
}
