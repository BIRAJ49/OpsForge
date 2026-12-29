import { useEffect, useState } from 'react'

/** The value once it has stayed the same for a moment, so that typing does not ask the server for every letter. */
export function useSettled(value, wait = 300) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), wait)
    return () => window.clearTimeout(timer)
  }, [value, wait])
  return settled
}
