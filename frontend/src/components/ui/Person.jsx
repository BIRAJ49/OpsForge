import { Fragment } from 'react'

/** Where an email address does not fit in one line, it breaks before the @. */
export function Email({ children }) {
  return children.split(/(?=@)/).map((part) => <Fragment key={part}><wbr />{part}</Fragment>)
}

/** Whose record it is: the name with the email address below it, or the id of an account that is not known. */
export function Person({ id, people }) {
  const person = people.get(id)
  if (!person) return `User ${id}`
  return (
    <>
      <span className="block font-medium text-slate-100">{person.name}</span>
      <span className="wrap-anywhere text-slate-400"><Email>{person.email}</Email></span>
    </>
  )
}
