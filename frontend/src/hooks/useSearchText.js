import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

/** The text of a search field. It is part of the address, so Back and a reload show the same results. */
export function useSearchText() {
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState(params.get('search') ?? '')

  function search(value) {
    setText(value)
    setParams(value ? { search: value } : {}, { replace: true })
  }

  return [text, search]
}
